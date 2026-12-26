"""R63 (DEV-TNC): facade meshchat.* of the mesh chat window (core/mesh_chat_ui_port.py) and the window's Tk free
model (gui/mesh/chat_model.py). Conditions: (1) the feed of meshchat.since is bounded in entries and bytes, a stale
cursor answers from the oldest entry with gap=True, no error; (2) meshchat.send bounded in text length and rate per
client, operator, one audit line without text or call; (3) no callback from another thread into the window's model;
local only; the old names of ax25/ax25_ports/mesh/chat_model.py stay the same objects.
"""
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_ports.mesh import chat_model as core_model, mesh_chat_const as const
from ax25.ax25_ports.mesh.text_bridge import MeshChatLog
from core import mesh_chat_ui_port as mp
from core.ui_port.client import LocalClient
from core.ui_port.commands import LOCAL_ONLY_PREFIXES, CommandRefused
from core.ui_port.queries import QueryRefused, run_query
from gui.mesh import chat_model as gui_model
from tests.test_ui_port_s2_facade import cid, fake_core
from test_mesh_chat_model import CALL, PHONE, FakePort
from ui_port_area_check import AreaContract


def window_client(test, ports, log):
    """ R63: the window's client over a fake core with these mesh ports and this chat log (patched for test) """
    core = fake_core()
    core.get_all_ports = lambda: dict(ports)
    core.ui_tasker_thread = threading.current_thread()
    for patcher in (mock.patch.object(mp, '_chat_log', lambda: log),
                    mock.patch('core.security.get_security', return_value=mock.Mock())):
        patcher.start()
        test.addCleanup(patcher.stop)
    return core, LocalClient(core)


def _log_with(n, text='x'):
    log = MeshChatLog(maxlen=1000)
    for i in range(n):
        log.add(3, 'rx', PHONE, CALL, f'{text}{i}', False)
    return log


class TestFeed(unittest.TestCase):
    def test_bounded_in_entries(self):
        feed = mp.Feed(_log_with(30), maxlen=10)
        self.assertEqual(feed.stats()[0], 10)
        entries, cursor, gap, more = feed.since(0)
        self.assertEqual([e['text'] for e in entries], [f'x{i}' for i in range(20, 30)])
        self.assertEqual((cursor, gap, more), (30, False, False))

    def test_bounded_in_bytes(self):
        feed = mp.Feed(_log_with(10, 'y' * 1000), maxlen=100, max_bytes=3 * (1002 + mp.ENTRY_COST))
        count, size, _seq = feed.stats()
        self.assertEqual(count, 3)
        self.assertLessEqual(size, 3 * (1002 + mp.ENTRY_COST))

    def test_stale_cursor_gap_from_oldest(self):
        log = _log_with(5)
        feed = mp.Feed(log, maxlen=10)
        for i in range(20):
            log.add(3, 'rx', PHONE, CALL, f'n{i}', False)            # listener: the ring moves on
        entries, cursor, gap, _more = feed.since(3)
        self.assertTrue(gap)
        self.assertEqual(entries[0]['text'], 'n10')
        self.assertEqual(cursor, 25)
        entries, cursor, gap, _more = feed.since(cursor)
        self.assertEqual((entries, cursor, gap), ([], 25, False))

    def test_cursor_from_before_restart_is_gap(self):
        feed = mp.Feed(_log_with(3))
        entries, cursor, gap, _more = feed.since(99)
        self.assertTrue(gap)
        self.assertEqual(len(entries), 3)
        self.assertEqual(cursor, 3)

    def test_limit_and_more(self):
        feed = mp.Feed(_log_with(5))
        entries, cursor, _gap, more = feed.since(0, limit=2)
        self.assertEqual((len(entries), cursor, more), (2, 2, True))
        entries, cursor, _gap, more = feed.since(cursor, limit=2)
        self.assertEqual(([e['text'] for e in entries], more), (['x2', 'x3'], True))


class FacadeCase(unittest.TestCase):
    def setUp(self):
        self.log = MeshChatLog()
        self.port = FakePort(3, log=self.log)
        self.core = fake_core()
        self.core.get_all_ports = lambda: {3: self.port}
        self.core.ui_tasker_thread = threading.current_thread()
        self.sec = mock.Mock()
        self.now = [1000.0]
        for patcher in (mock.patch.object(mp, '_chat_log', lambda: self.log),
                        mock.patch.object(mp, '_clock', lambda: self.now[0]),
                        mock.patch.object(mp, '_rate', mp._Rate()),
                        mock.patch('core.security.get_security', return_value=self.sec)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.ui = LocalClient(self.core)
        self.results = []
        self.ui.subscribe(lambda kind, f: self.results.append(f.get('result')), kinds={'job_done'})

    def send(self, ui=None, **args):
        (ui or self.ui).call('meshchat.send', **args)
        self.core.ui_jobs.run_fast()
        for sub in list((ui or self.ui)._subs):
            sub.drain()
        return self.results[-1] if self.results else None

    def audits(self):
        return [c.kwargs for c in self.sec.audit.call_args_list]


class TestQueries(FacadeCase):
    def test_ports_and_calls(self):
        self.assertEqual(self.ui.query('meshchat.ports'), [[3, 'Mesh3', True, True]])
        self.assertEqual(self.ui.query('meshchat.dest_calls', port_id=3), [CALL])
        self.assertEqual(self.ui.query('meshchat.chunk_info', port_id=3, text='hallo welt!'), [11, 2, 10])

    def test_since_resolves_peer(self):
        self.log.add(3, 'rx', PHONE, '', 'hi', True)
        self.log.add(3, 'tx', PHONE, '', 'du', True)
        answer = self.ui.query('meshchat.since', cursor=0)
        self.assertFalse(answer['gap'])
        self.assertEqual([(e['dir'], e['peer'], e['text']) for e in answer['entries']][-2:],
                         [('rx', CALL, 'hi'), ('tx', CALL, 'du')])

    def test_since_strips_control_and_bounds_peer(self):
        self.log.add(3, 'rx', 'n', 'MD1\x1b[2JLANGERNAME' + 'X' * 30, 'a\x07b\nc\x9bd' + 'z' * 2000, False)
        entry = self.ui.query('meshchat.since', cursor=0)['entries'][-1]
        self.assertEqual(len(entry['peer']), mp.PEER_MAX)
        self.assertNotIn('\x1b', entry['peer'])
        self.assertTrue(entry['text'].startswith('ab cd'))
        self.assertEqual(len(entry['text']), mp.ENTRY_TEXT_MAX)

    def test_local_only(self):
        self.assertIn('meshchat.', LOCAL_ONLY_PREFIXES)
        with self.assertRaises(QueryRefused):
            run_query(self.core, 'net', 'operator', 'meshchat.since', {}, client=cid(self.core, 'net', 'operator'))


class TestSend(FacadeCase):
    def test_send_reaches_port_audit_without_text(self):
        self.assertEqual(self.send(port_id=3, text='hallo', dest_call=CALL), const.SEND_OK)
        self.assertEqual(self.port.sent[-1], (b'hallo', PHONE))
        self.assertEqual(self.audits(), [dict(port=3, to='direct', size=5, result='ok')])
        self.assertNotIn('hallo', repr(self.sec.audit.call_args_list))
        self.assertNotIn(CALL, repr(self.sec.audit.call_args_list))

    def test_send_error_still_audited(self):
        def boom(*_a):
            raise RuntimeError('kaputt')
        with mock.patch.object(mp, '_model', lambda core: SimpleNamespace(send=boom)):
            self.ui.call('meshchat.send', port_id=3, text='hallo')
            self.core.ui_jobs.run_fast()
        self.assertEqual(self.audits(), [dict(port=3, to='channel', size=5, result='error')])

    def test_too_long_never_reaches_port(self):
        self.assertEqual(self.send(port_id=3, text='ä' * (const.TEXT_MAX // 2 + 1)), const.SEND_TOO_LONG)
        self.assertEqual(self.port.sent, [])

    def test_rate_per_client(self):
        self.port.mesh_send_text = lambda text, dest: self.port.sent.append((text, dest)) or True  # no bridge limit
        for i in range(const.SEND_RATE_N):
            self.assertEqual(self.send(port_id=3, text=f't{i}'), const.SEND_OK)
        self.assertEqual(self.send(port_id=3, text='zuviel'), const.SEND_RATE)
        self.assertEqual(len(self.port.sent), const.SEND_RATE_N)
        other = LocalClient(self.core)
        other.subscribe(lambda kind, f: self.results.append(f.get('result')), kinds={'job_done'})
        self.assertEqual(self.send(ui=other, port_id=3, text='anderer'), const.SEND_OK)
        self.now[0] += const.SEND_RATE_S + 1
        self.assertEqual(self.send(port_id=3, text='wieder'), const.SEND_OK)

    def test_viewer_may_not_send(self):
        viewer = LocalClient(self.core, role='viewer')
        with self.assertRaises(CommandRefused):
            viewer.call('meshchat.send', port_id=3, text='x')
        self.assertEqual(viewer.query('meshchat.ports'), [[3, 'Mesh3', True, True]])


class TestGuiModel(FacadeCase):
    def test_history_new_and_send(self):
        self.log.add(3, 'rx', PHONE, CALL, 'alt', False)
        model = gui_model.MeshChatModel(self.ui)
        self.assertEqual([e['text'] for e in model.attach()], ['alt'])
        self.log.add(3, 'rx', PHONE, CALL, 'neu', True)
        new = model.take_new()
        self.assertEqual(model.format_line(new[0]).split(' ', 1)[1], f'P3 {CALL} * neu')
        self.assertEqual(model.send(3, 'hallo', CALL), '')
        self.core.ui_jobs.run_fast()
        self.assertEqual(model.take_results(), [const.SEND_OK])
        self.assertEqual(model.send(3, '  '), const.SEND_EMPTY)
        model.detach()

    def test_gap_entry(self):
        model = gui_model.MeshChatModel(self.ui)
        model.attach()
        mp.feed_of(self.log)._maxlen = 3                         # a small ring
        for i in range(6):
            self.log.add(3, 'rx', PHONE, CALL, f'm{i}', False)
        model._cursor = 1                                         # read long ago
        new = model.take_new()
        self.assertTrue(new[0].get('gap'))
        self.assertEqual(model.format_entry(new[0])[4], gui_model.GAP)
        self.assertEqual(model.format_line(new[0], gap_text='LUECKE').split(' ', 1)[1], 'LUECKE')
        self.assertEqual([e['text'] for e in new[1:]], ['m3', 'm4', 'm5'])

    def test_no_callback_from_port_thread(self):
        model = gui_model.MeshChatModel(self.ui)
        model.attach()
        calls = []
        model._on_event = lambda *a: calls.append(threading.current_thread())
        worker = threading.Thread(target=lambda: self.log.add(3, 'rx', PHONE, CALL, 'fremd', False))
        worker.start()
        worker.join()
        self.assertEqual(calls, [])
        for listener in self.log._listeners:                     # only the core's feed listens
            self.assertIsInstance(getattr(listener, '__self__', None), mp.Feed)
        self.assertEqual([e['text'] for e in model.take_new()], ['fremd'])
        model.detach()


class TestOldNames(unittest.TestCase):
    def test_same_objects(self):
        for name in ('INBOX_MAX', 'CLI_LINES', 'SEND_OK', 'SEND_EMPTY', 'SEND_NO_PORT', 'SEND_BRIDGE_OFF',
                     'SEND_OFFLINE', 'SEND_UNKNOWN_DEST', 'SEND_LIMIT', 'SEND_FAILED'):
            self.assertIs(getattr(core_model, name), getattr(const, name), name)
        self.assertIs(gui_model.SEND_OK, const.SEND_OK)


class TestMeshChatContract(AreaContract, unittest.TestCase):
    MODULE = 'core.mesh_chat_ui_port'
    AREA = 'meshchat'
    SAMPLE_ARGS = {'port_id': 3, 'text': 'x', 'cursor': 0, 'limit': 10, 'dest_call': ''}

    def make_core(self):
        core = fake_core()
        core.get_all_ports = lambda: {3: FakePort(3)}
        return core


if __name__ == '__main__':
    unittest.main()
