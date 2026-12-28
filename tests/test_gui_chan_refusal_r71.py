"""
R71 (KOORDINATION, after the reading of a68ed1a2f): the main window's channel commands show a refusal of the core
(gui/guiMain/chan_refusal.py) in the QSO of the channel, translated, at most once per REPEAT_S, no dialog:
- set_rnr on a connection of admin / forward / sysop: job_done ok False (SECURITY>CORE-86/88) -> rcon_chan_write_denied;
  with chan_call's waiter only this line, not a second one in the monitor (TkUiCollector._show_refusal);
- send, disconnect, linkholder, cli_remote below admin: since PRIO 108 they reach the net too and are refused when
  they run like set_rnr (rcon_chan_write_denied); rcon_chan_local_only stays for a command still local only;
- the side frame's check box goes back on a refusal (undo).
Real NetClient with role operator against the real gui listener over loopback (tests/test_gui_net_client_r71.Base).
Calls MD<n>xxx, port 0, addresses RFC 5737.
"""
import unittest
from types import SimpleNamespace
from unittest import mock

import test_gui_net_client_r71 as _net
from fnc.str_fnc import get_strTab
from gui.guiMain import chan_refusal
from gui.guiMain.ui_events_tk import TkUiCollector
from test_chan_write_guard_r71 import Conn

EN = 1


class _Main:
    """ the parts of the main window chan_call uses: ui_client, ui_collector, channel_index, sysMsg_to_qso """

    def __init__(self, client, ch=3):
        self.ui_client, self.channel_index, self.lines, self.monitor = client, ch, [], []
        self.ui_collector = TkUiCollector(self, client) if client is not None else None

    def sysMsg_to_qso(self, text, ch):
        self.lines.append((ch, text))

    def sysMsg_to_monitor(self, text):
        self.monitor.append(text)           # TkUiCollector._show_refusal (a68ed1a2f): must stay empty here


class TestOperatorOverTheNet(_net.Base):

    def setUp(self):
        super().setUp()
        self.core.conns = {3: Conn(), 2: Conn(incoming=True)}     # 3: built by admin / CLI, 2: incoming
        # PRIO 108 (net_chan): 2 is incoming to the operator's account call on port 0, the peer a plain user
        self.core.conns[2].my_call_str = _net.CALL
        self.core.api = SimpleNamespace(get_stat_calls_fm_port=lambda port_id: [_net.CALL])
        peer = mock.patch('core.ui_port.net_chan._peer_level', return_value='basic')
        peer.start()
        self.addCleanup(peer.stop)
        from core.ui_port import net_chan
        net_chan.reset_for_tests()
        sec = mock.patch('core.security.get_security', return_value=mock.Mock())
        sec.start()
        self.addCleanup(sec.stop)
        lang = mock.patch.object(chan_refusal, '_lang', return_value=EN)
        lang.start()
        self.addCleanup(lang.stop)
        chan_refusal._LAST.clear()
        from core.ui_port import commands
        commands._WRITE_THROTTLE._last.clear()
        commands._WRITE_THROTTLE_AUDIT._last.clear()
        self.c, _events, (_ok, _err, info, _n) = self.logged_in()
        self.assertEqual(info['role'], 'operator')
        self.main = _Main(self.c)
        self.addCleanup(self.main.ui_collector.close)

    def pump(self, cond, timeout=5.0):
        def step():
            self.main.ui_collector.drain()
            return cond()
        return _net.wait_for(self, self.c, step, timeout)

    def test_rnr_on_an_admin_connection_shows_the_translated_refusal(self):
        job = chan_refusal.chan_call(self.main, 'chan.set_rnr', ch_id=3, on=True)
        self.assertGreater(job, 0)                          # taken: the core refuses it when it runs
        self.pump(lambda: self.main.lines)
        self.assertEqual(self.main.lines, [(3, '*** ' + get_strTab('rcon_chan_write_denied', EN))])
        self.assertIsNone(self.core.conns[3].rnr)
        self.assertEqual(self.main.monitor, [])             # one line, not a second one by a68ed1a2f

    def test_refused_box_goes_back(self):
        """ KANN 2: the check box shows the core's state again after a refusal (job_done and at once) """
        box = []
        chan_refusal.chan_call(self.main, 'chan.set_rnr', ch_id=3, on=True, undo=lambda: box.append('rnr'))
        self.pump(lambda: box)
        self.assertEqual(box, ['rnr'])
        chan_refusal.chan_call(self.main, 'chan.cli_remote', ch_id=3, on=False, undo=lambda: box.append('cli'))
        self.pump(lambda: len(box) == 2)                    # PRIO 108: taken, the core refuses it when it runs
        self.assertEqual(box, ['rnr', 'cli'])
        ok = []
        chan_refusal.chan_call(self.main, 'chan.set_rnr', ch_id=2, on=True, undo=lambda: ok.append('x'))
        self.pump(lambda: self.core.conns[2].rnr is True)
        for _ in range(20):
            self.c.poll()
            self.main.ui_collector.drain()
        self.assertEqual(ok, [])                            # taken: the box stays

    def test_the_same_refusal_once_per_repeat(self):
        for _ in range(3):
            chan_refusal.chan_call(self.main, 'chan.set_rnr', ch_id=3, on=True)
        self.pump(lambda: self.main.lines)
        for _ in range(20):                                 # the other two job_done arrive as well
            self.c.poll()
            self.main.ui_collector.drain()
        self.assertEqual(len(self.main.lines), 1, self.main.lines)

    def test_incoming_connection_runs_without_a_line(self):
        done = []
        job = chan_refusal.chan_call(self.main, 'chan.set_rnr', ch_id=2, on=True)
        self.assertGreater(job, 0)
        self.pump(lambda: self.core.conns[2].rnr is True or done)
        for _ in range(20):
            self.c.poll()
            self.main.ui_collector.drain()
        self.assertTrue(self.core.conns[2].rnr)
        self.assertEqual(self.main.lines, [])

    def test_send_on_a_foreign_connection_says_the_reason(self):
        """ PRIO 108: chan.send reaches the net; on a connection of admin the core refuses it when it runs - translated
        in the QSO, once; on the incoming connection to the account call it goes out, disconnect too """
        self.assertGreater(chan_refusal.chan_call(self.main, 'chan.send', ch_id=3, text='hi', encoding='',
                                                  use_prp=False), 0)
        self.pump(lambda: self.main.lines)
        self.assertEqual(self.main.lines, [(3, '*** ' + get_strTab('rcon_chan_write_denied', EN))])
        self.assertEqual(self.core.conns[3].sent, [])
        self.assertGreater(chan_refusal.chan_call(self.main, 'chan.send', ch_id=2, text='hi', encoding='',
                                                  use_prp=False), 0)
        self.pump(lambda: self.core.conns[2].sent)
        self.assertEqual(self.core.conns[2].sent, [b'hi'])
        chan_refusal.chan_call(self.main, 'chan.disconnect', ch_id=2)
        self.pump(lambda: self.core.conns[2].disco)
        self.assertEqual(len(self.main.lines), 1, self.main.lines)

    def test_disconnect_all_uses_the_window_channel(self):
        """ without ch_id the line goes to the channel the main window shows """
        self.main.channel_index = 2
        chan_refusal._show(self.main, 'chan.disconnect_all', None, 'only admin: connection of admin/forward/sysop')
        self.assertEqual(self.main.lines, [(2, '*** ' + get_strTab('rcon_chan_write_denied', EN))])


class TestWithoutConnection(unittest.TestCase):

    def test_no_client_no_line(self):
        chan_refusal._LAST.clear()
        main = SimpleNamespace(ui_client=None, channel_index=1, lines=[])
        main.sysMsg_to_qso = lambda text, ch: main.lines.append((ch, text))
        self.assertEqual(chan_refusal.chan_call(main, 'chan.set_rnr', ch_id=1, on=True), 0)
        self.assertEqual(main.lines, [])                    # as before: only the log line of ui_access

    def test_texts(self):
        de = chan_refusal.refusal_text('chan.send', 'JobFailed: only admin: connection of admin/forward/sysop', 0)
        self.assertEqual(de, '*** ' + get_strTab('rcon_chan_write_denied', 0))
        self.assertIn('admin', de)
        self.assertEqual(chan_refusal.refusal_text('chan.send', 'no such channel', EN),
                         '*** chan.send: no such channel')
        self.assertEqual(chan_refusal.refusal_text('chan.send', '', EN), '*** chan.send: refused')
        self.assertEqual(chan_refusal.refusal_text('chan.send', 'chan.send: only from the local user interface', 0),
                         '*** ' + get_strTab('rcon_chan_local_only', 0))
        for lang in range(11):
            self.assertTrue(get_strTab('rcon_chan_local_only', lang).strip())


class TestCallSites(unittest.TestCase):

    def test_guarded_commands_go_over_chan_call(self):
        """ every GUI call of the commands the core guards (check_writable) goes over chan_call """
        import os
        import re
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        names = ('chan.send', 'chan.disconnect', 'chan.disconnect_all', 'chan.set_rnr', 'chan.linkholder',
                 'chan.cli_remote')
        pat = re.compile(r"(\w+)\([^()]*'(" + '|'.join(re.escape(n) for n in names) + r")'")
        bad = []
        for folder, _dirs, files in os.walk(os.path.join(root, 'gui')):
            for name in files:
                if not name.endswith('.py'):
                    continue
                path = os.path.join(folder, name)
                with open(path, encoding='utf-8') as fh:
                    for no, line in enumerate(fh, 1):
                        for fnc, cmd in pat.findall(line):
                            # format: a text naming it; show_refusal: only the line why (PRIO 108 d, not sent)
                            if fnc not in ('chan_call', 'format', 'show_refusal'):
                                bad.append(f'{os.path.relpath(path, root)}:{no} {fnc} {cmd}')
        self.assertEqual(bad, [])

    def test_side_frame_boxes_go_back(self):
        """ KANN 2: the three check boxes of the side frame give chan_call their undo """
        import inspect
        from gui.guiMain.frames import guiMain_TabbedSideFrame as side
        cls = next(c for _n, c in inspect.getmembers(side, inspect.isclass) if hasattr(c, '_chk_rnr'))
        for meth, var in (('_chk_rnr', '_rnr_var'), ('_chk_link_holder', 'var'), ('_chk_cliRemote', '_cliRemote_var')):
            src = inspect.getsource(getattr(cls, meth))
            self.assertIn('undo=undo_on(self._root_class, ch_id, lambda:', src, meth)   # P151-7: its channel
            self.assertIn(f'{var}.set(not on)', src, meth)


if __name__ == '__main__':
    unittest.main()
