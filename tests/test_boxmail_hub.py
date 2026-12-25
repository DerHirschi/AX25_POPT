"""R62b BBS-146: the box mail hub of the core (core/boxmail/hub.py) and its facade (core/boxmail/boxmail_ui_port.py).

Checks (KOORDINATION>BBS R62b C): with the switch off the tap only checks a flag and no file is made; an error in the
hub never reaches the RX/TX path (throttled log); stored as before (same files, existing boxes are read: upgrade);
boxmail_changed carries own and box only and comes at most once per CHANGED_GAP_S per box; the facade names are
operator, slow, local only and check their calls. No Tk, temporary folders, MD<n>xxx only.
"""
import json
import os
import shutil
import tempfile
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from core.boxmail import hub as hub_mod
from core.boxmail.store import BoxMailStore
from core.ui_port import COMMANDS, QUERIES
from test_boxmail_core import ROWS, popt_list, popt_read
from ui_port_area_check import AreaContract


port = None        # core.boxmail.boxmail_ui_port, imported only while this file runs (see tearDownModule)


def setUpModule():
    global port
    import importlib
    port = importlib.import_module('core.boxmail.boxmail_ui_port')


def tearDownModule():
    """ the facade names leave the tables again: other test files see no core hub (gui/boxmail/hook feeds there) """
    import sys
    for table in (QUERIES, COMMANDS):
        for name in [n for n in table if n.startswith('boxmail.')]:
            del table[name]
    sys.modules.pop('core.boxmail.boxmail_ui_port', None)


class FakeConn:
    def __init__(self, own='MD1USR', box='MD1BBS', ch=1, incoming=False):
        self.my_call_str, self.to_call_str, self.ch_index = own, box, ch
        self.user_db_ent = NS(Encoding='CP437')
        self.is_incoming_conn = incoming


class _Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.on = [True]
        self.now = [100.0]
        self.events = []
        self.hub = hub_mod.BoxMailHub(enabled=lambda: self.on[0], clock=lambda: self.now[0],
                                      publish=lambda kind, **f: self.events.append((kind, f)),
                                      store_for=self._store)
        hub_mod.attach(None, self.hub)
        self.addCleanup(hub_mod.detach)

    def tap(self, conn, kind, data):
        """ the RX/TX path, then the queue's turn in the core tasker """
        hub_mod.boxmail_tap(conn, kind, data)
        self.hub._drain()

    def _store(self, own):
        return BoxMailStore(os.path.join(self.dir, own, 'boxmail')) if own == 'MD1USR' else None

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def files(self):
        return sorted(os.path.relpath(os.path.join(r, f), self.dir) for r, _d, fs in os.walk(self.dir) for f in fs)


class TestTap(_Base):
    def test_list_is_stored_as_before(self):
        self.tap(FakeConn(), 'RX', popt_list(ROWS).encode('CP437'))
        self.assertEqual(self.files(), [os.path.join('MD1USR', 'boxmail', 'MD1BBS', 'index.json')])
        rows, unstored = self.hub.rows('MD1USR', 'MD1BBS')
        self.assertEqual((sorted(rows), unstored), ([11, 12, 123456], False))

    def test_off_makes_no_file_and_does_not_feed(self):
        self.on[0] = False
        self.hub.tick()
        with mock.patch.object(self.hub, 'feed', wraps=self.hub.feed) as feed:
            hub_mod.boxmail_tap(FakeConn(), 'RX', popt_list(ROWS).encode('CP437'))
        feed.assert_not_called()                    # off: only the flag check
        self.assertEqual(self.files(), [])

    def test_switch_follows_in_tick(self):
        self.on[0] = False
        self.hub.tick()
        self.assertFalse(self.hub.on)
        self.on[0] = True
        self.hub.tick()
        self.assertTrue(self.hub.on)

    def test_not_attached_does_nothing(self):
        hub_mod.detach()
        self.tap(FakeConn(), 'RX', popt_list(ROWS).encode('CP437'))
        hub_mod.tick()
        self.assertEqual(self.files(), [])

    def test_error_never_reaches_the_path(self):
        with mock.patch.object(self.hub, 'feed', side_effect=RuntimeError('boom')), \
                mock.patch.object(hub_mod, 'log_throttled') as log:      # throttled: patched, order-free
            hub_mod.boxmail_tap(FakeConn(), 'RX', b'x\r')
        self.assertIn('Box mail: observer failed', log.call_args[0][3])
        hub_mod.boxmail_tap(NS(user_db_ent=None), 'RX', b'x\r')     # no calls at all: caught too

    def test_incoming_is_no_box(self):
        hub_mod.boxmail_tap(FakeConn(incoming=True), 'RX', popt_list(ROWS).encode('CP437'))
        self.assertEqual(self.files(), [])

    def test_read_settles_in_tick(self):
        hub_mod.boxmail_tap(FakeConn(), 'TX', b'R 12\r')
        self.tap(FakeConn(), 'RX', popt_read(12).encode())
        self.hub.observer._clock = lambda: 1e12
        hub_mod.tick()
        self.assertTrue(self.hub.rows('MD1USR', 'MD1BBS')[0][12]['complete'])
        self.assertIn('Hello', self.hub.read('MD1USR', 'MD1BBS', 12))


class TestQueue(_Base):
    def test_big_block_returns_at_once_and_fills_in_tick(self):
        big = popt_list(ROWS).encode('CP437') * 200
        with mock.patch.object(self.hub.observer, 'feed_rx') as parse:
            hub_mod.boxmail_tap(FakeConn(), 'RX', big)
            parse.assert_not_called()                   # nothing decoded or parsed in the RX/TX thread
        self.assertEqual(self.files(), [])
        hub_mod.tick()
        rows, _u = self.hub.rows('MD1USR', 'MD1BBS')
        self.assertEqual(sorted(rows), [11, 12, 123456])

    def test_order_per_connection_kept(self):
        seen = []
        self.hub.observer.feed_rx = lambda key, own, box, text: seen.append(('RX', key, text))
        self.hub.observer.feed_tx = lambda key, own, box, text: seen.append(('TX', key, text))
        for i in range(5):
            hub_mod.boxmail_tap(FakeConn(ch=1), 'TX', f'a{i}'.encode())
            hub_mod.boxmail_tap(FakeConn(ch=2), 'RX', f'b{i}'.encode())
        hub_mod.tick()
        self.assertEqual([t for d, k, t in seen if k == 1], [f'a{i}' for i in range(5)])
        self.assertEqual([t for d, k, t in seen if k == 2], [f'b{i}' for i in range(5)])

    def test_byte_limit_counts_and_logs(self):
        with mock.patch.object(hub_mod, 'Q_BYTES_MAX', 10), mock.patch.object(hub_mod, 'log_throttled') as log:
            hub_mod.boxmail_tap(FakeConn(), 'RX', b'12345678')
            hub_mod.boxmail_tap(FakeConn(), 'RX', b'123')          # 11 bytes: over the limit, dropped
            hub_mod.boxmail_tap(FakeConn(), 'RX', b'12')           # 10: fits
        self.assertEqual((len(self.hub._q), self.hub._q_bytes, self.hub.dropped), (2, 10, 1))
        self.assertIn('queue full', log.call_args[0][3])
        hub_mod.tick()
        self.assertEqual(self.hub._q_bytes, 0)

    def test_full_queue_counts_and_logs(self):
        with mock.patch.object(hub_mod, 'Q_MAX', 3), mock.patch.object(hub_mod, 'log_throttled') as log:
            for _ in range(5):
                hub_mod.boxmail_tap(FakeConn(), 'RX', b'x\r')
        self.assertEqual((len(self.hub._q), self.hub.dropped), (3, 2))
        self.assertIn('queue full', log.call_args[0][3])

    def test_each_message_once_in_the_box(self):
        from gui.boxmail import hook
        calls = []
        orig = BoxMailStore.save_msg
        with mock.patch.object(BoxMailStore, 'save_msg', autospec=True,
                               side_effect=lambda st, *a, **k: calls.append(a[:2]) or orig(st, *a, **k)):
            for kind, data in (('TX', b'R 12\r'), ('RX', popt_read(12).encode())):
                hook.feed(NS(), FakeConn(), kind, data)         # the QSO window: feeds nothing
                hub_mod.boxmail_tap(FakeConn(), kind, data)     # the core
            hub_mod.tick()                                  # parsed in the core tasker
            self.hub.observer._clock = lambda: 1e12
            hub_mod.tick()                                  # settled in the core
            hook.tick(NS())
        self.assertEqual([c for c in calls if c == ('MD1BBS', 12)], [('MD1BBS', 12)])


class TestChanged(_Base):
    def test_once_per_gap_own_and_box_only(self):
        self.tap(FakeConn(), 'RX', popt_list(ROWS[:1]).encode('CP437'))
        self.hub.tick()
        self.assertEqual(self.events, [('boxmail_changed', {'own': 'MD1USR', 'box': 'MD1BBS'})])
        self.tap(FakeConn(), 'RX', popt_list(ROWS[1:2]).encode('CP437'))
        self.now[0] += hub_mod.CHANGED_GAP_S / 2
        self.hub.tick()
        self.assertEqual(len(self.events), 1)               # within the gap: waits
        self.now[0] += hub_mod.CHANGED_GAP_S
        self.hub.tick()
        self.assertEqual(len(self.events), 2)
        self.hub.tick()
        self.assertEqual(len(self.events), 2)               # nothing new: nothing sent

    def test_publish_error_is_caught(self):
        self.hub._publish = mock.Mock(side_effect=RuntimeError('gone'))
        self.tap(FakeConn(), 'RX', popt_list(ROWS[:1]).encode('CP437'))
        with self.assertLogs('PoPT', 'WARNING'):
            hub_mod.tick()


class TestNoDoubleFeed(_Base):
    def test_gui_hook_feeds_nothing(self):
        from gui.boxmail import hook
        data = popt_list(ROWS).encode('CP437')
        with mock.patch.object(self.hub.observer, 'feed_rx', wraps=self.hub.observer.feed_rx) as core_feed:
            hook.feed(NS(), FakeConn(), 'RX', data)         # the QSO window's path: nothing
            hub_mod.boxmail_tap(FakeConn(), 'RX', data)     # the core's path
            self.hub._drain()
        self.assertEqual(core_feed.call_count, 1)


class TestUpgrade(_Base):
    def test_existing_boxes_are_read(self):
        # a box list stored by the GUI hook before R62b: same folder, same index.json
        old = BoxMailStore(os.path.join(self.dir, 'MD1USR', 'boxmail'))
        hub_old = hub_mod.BoxMailHub(enabled=lambda: True, store_for=lambda own: old)
        hub_old.feed(FakeConn(), 'RX', popt_list(ROWS).encode('CP437'))
        hub_old._drain()
        with open(os.path.join(self.dir, 'MD1USR', 'boxmail', 'MD1BBS', 'index.json'), encoding='utf-8') as f:
            self.assertIn('rows', json.load(f))
        self.assertEqual(hub_mod.known_boxes(self.dir), [('MD1USR', 'MD1BBS')])
        rows, _u = self.hub.rows('MD1USR', 'MD1BBS')
        self.assertEqual(sorted(rows), [11, 12, 123456])


class TestBoxmailUiPortContract(AreaContract, unittest.TestCase):
    MODULE = 'core.boxmail.boxmail_ui_port'
    AREA = 'boxmail'
    SAMPLE_ARGS = {'own': 'MD1USR', 'box': 'MD1BBS', 'nr': 1}


class TestFacade(_Base):
    def test_registered(self):
        for name in ('boxmail.boxes', 'boxmail.list', 'boxmail.read'):
            q = QUERIES[name]
            self.assertEqual((q.role, q.slow, q.local_only), ('operator', True, True), name)
        c = COMMANDS['boxmail.delete']
        self.assertEqual((c.role, c.slow, c.result, c.local_only), ('admin', True, True, True))

    def test_reads(self):
        self.tap(FakeConn(), 'RX', popt_list(ROWS).encode('CP437'))
        with mock.patch.object(hub_mod, 'known_boxes', return_value=[('MD1USR', 'MD1BBS')]):
            self.assertEqual(port._boxes(None), [['MD1USR', 'MD1BBS']])
        out = port._list(None, 'md1usr', 'MD1BBS-0')
        self.assertEqual((sorted(out['rows']), out['unstored']), (['11', '12', '123456'], False))
        self.assertEqual(port._read(None, 'MD1USR', 'MD1BBS', 12), {'text': '', 'cut': False})
        self.assertTrue(port._delete(None, 'MD1USR', 'MD1BBS', 12))

    def test_delete_audit_and_changed(self):
        self.tap(FakeConn(), 'RX', popt_list(ROWS).encode('CP437'))
        self.hub.tick()
        self.events.clear()
        sec = mock.Mock()
        with mock.patch('core.security.get_security', return_value=sec):
            self.assertTrue(port._delete(None, 'MD1USR', 'MD1BBS', 12))
        sec.audit.assert_called_once_with('ui', 'boxmail_delete', own='MD1USR', box='MD1BBS', nr=12)
        self.now[0] += hub_mod.CHANGED_GAP_S
        self.hub.tick()
        self.assertEqual(self.events, [('boxmail_changed', {'own': 'MD1USR', 'box': 'MD1BBS'})])

    def test_delete_refuses_paths(self):
        for own, box in (('../MD1USR', 'MD1BBS'), ('MD1USR', '../MD1BBS'), ('MD1USR', 'MD1BBS/..'), ('..', 'x')):
            with self.subTest(own=own, box=box), self.assertRaises(ValueError):
                port._delete(None, own, box, 1)
        self.assertEqual(self.files(), [])

    def test_delete_refused_below_admin(self):
        from test_ui_port_s2_facade import fake_core
        from core.ui_port import LocalClient
        from core.ui_port.commands import CommandRefused
        client = LocalClient(fake_core(), role='operator')
        with self.assertRaises(CommandRefused):
            client.call('boxmail.delete', own='MD1USR', box='MD1BBS', nr=1)

    def test_big_mail_is_cut(self):
        # the store keeps at most MAX_MSG_BYTES per mail today; the facade holds its own limit anyway
        with mock.patch.object(self.hub, 'read', return_value='ä' * port.TEXT_MAX_BYTES):   # 2 bytes each
            out = port._read(None, 'MD1USR', 'MD1BBS', 7)
        self.assertTrue(out['cut'])
        self.assertLessEqual(len(out['text'].encode('utf-8')), port.TEXT_MAX_BYTES)
        self.assertGreater(len(out['text'].encode('utf-8')), port.TEXT_MAX_BYTES - 2)
        with mock.patch.object(self.hub, 'read', return_value='kurz'):
            self.assertEqual(port._read(None, 'MD1USR', 'MD1BBS', 7), {'text': 'kurz', 'cut': False})

    def test_long_list_is_cut_newest_first(self):
        rows = {nr: {'flag': 'B', 'frm': 'MD2ABC', 'title': 'x' * 100} for nr in range(1, 3001)}
        with mock.patch.object(self.hub, 'rows', return_value=(rows, False)):
            out = port._list(None, 'MD1USR', 'MD1BBS')
        self.assertTrue(out['cut'])
        self.assertIn('3000', out['rows'])
        self.assertNotIn('1', out['rows'])
        import json
        self.assertLessEqual(len(json.dumps(out).encode()), port.LIST_BUDGET + 8 * len(out['rows']) + 64)
        with mock.patch.object(self.hub, 'rows', return_value=({1: {'flag': 'B'}}, False)):
            self.assertFalse(port._list(None, 'MD1USR', 'MD1BBS')['cut'])

    def test_limits(self):
        for bad in ('', '../x', 'A' * 13, 'MD1/USR'):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                port._list(None, bad, 'MD1BBS')
        for nr in (-1, port.NR_MAX + 1, True):
            with self.subTest(nr=nr), self.assertRaises(ValueError):
                port._read(None, 'MD1USR', 'MD1BBS', nr)

    def test_without_hub(self):
        hub_mod.detach()
        self.assertEqual(port._boxes(None), [])
        self.assertEqual(port._list(None, 'MD1USR', 'MD1BBS'), {'rows': {}, 'unstored': False, 'cut': False})
        self.assertEqual(port._read(None, 'MD1USR', 'MD1BBS', 1), {'text': '', 'cut': False})
        self.assertFalse(port._delete(None, 'MD1USR', 'MD1BBS', 1))


if __name__ == '__main__':
    unittest.main()
