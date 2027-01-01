import cli  # noqa: F401  (import order: avoids circular imports)
""" A12 remote monitor, GUI part (KOORDINATION>GUI-2-178; core 2281a4adb: query 'monitor' and mon_new admin only over
the net, AXIP masked '***' below TLS / loopback). The remote GUI shows the admin the monitor as the local GUI does;
operator and viewer have it locked with the reason 'admin only' - nothing asked (before: one refusal per round, an
empty monitor without a word); ring losses ('dropped') are a monitor line, no error; the monitor tree of the remote
GUI waits for no userdb.distance per update. Counter-check (old ui_streams_tk): the locked login asked every round,
mon_locked / mon_lost did not exist. Calls MD<n>xxx, addresses RFC 5737, ports 10093+n. """
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

from gui.guiMain import ui_access
from gui.guiMain import ui_streams_tk as us
from tests.log_assert import assert_no_logs

FRAME = bytes.fromhex('9a88629a8a90e09a886482868aa161')


class _Col:
    def __init__(self):
        self.mon_pending = False
        self.streams_lost = False


class _Reader(unittest.TestCase):
    """ a StreamReader whose async queries are kept (answered by the test) and a remote login's query list """

    def setUp(self):
        self.gui = SimpleNamespace(ui_collector=_Col())
        self.reader = us.StreamReader(self.gui)
        self.sent = []
        p = mock.patch.object(us, 'core_query_async', self._async)
        p.start()
        self.addCleanup(p.stop)
        self.login(None)

    def _async(self, owner, name, done, **args):
        self.sent.append((name, args, done))
        return len(self.sent)

    def login(self, names):
        """ names: the remote login's query list (None: local GUI - no list) """
        client = SimpleNamespace(query_names=None if names is None else frozenset(names))
        p = mock.patch.object(ui_access, '_MAIN_CLIENT', [client])
        p.start()
        self.addCleanup(p.stop)

    def answer(self, ok=True, why='', res=None):
        name, args, done = self.sent[-1]
        done(ok, why, res)


class TestLocked(_Reader):
    def test_operator_viewer_locked_nothing_asked(self):
        self.login({'qso', 'channels'})                         # the core's list without 'monitor'
        for _ in range(5):
            self.gui.ui_collector.mon_pending = True            # mon_new would not come, but even so
            self.assertEqual(self.reader.monitor_confs(), [])
        self.assertEqual(self.sent, [])
        self.assertEqual(self.reader.mon_locked, us.MON_ADMIN_ONLY)
        self.assertFalse(self.gui.ui_collector.mon_pending)

    def test_lasting_refusal_locks_once(self):
        self.login({'monitor'})                                 # listed, but the core refuses (role changed)
        self.reader.monitor_confs()
        self.answer(False, "monitor: needs role 'admin'")
        for _ in range(4):
            self.gui.ui_collector.mon_pending = True
            self.reader.monitor_confs()
        self.assertEqual(len(self.sent), 1)                     # not asked again
        self.assertEqual(self.reader.mon_locked, us.MON_ADMIN_ONLY)

    def test_timeout_is_asked_again(self):
        self.login({'monitor'})
        self.reader.monitor_confs()
        self.answer(False, 'timeout')
        self.reader.monitor_confs()                             # asked again at once (a timeout does not stay)
        self.assertEqual(self.reader.mon_locked, '')
        self.assertEqual(len(self.sent), 2)

    def test_new_login_with_monitor_opens_again(self):
        self.login({'qso'})
        self.reader.monitor_confs()
        self.assertEqual(self.reader.mon_locked, us.MON_ADMIN_ONLY)
        self.login({'qso', 'monitor'})                          # logged in again, now as admin
        self.reader.monitor_confs()
        self.assertEqual(self.reader.mon_locked, '')
        self.assertEqual([s[0] for s in self.sent], ['monitor'])
        self.assertEqual(self.sent[-1][1], {'since': 0})        # from the start of the ring

    def test_local_gui_never_locked(self):
        self.reader.monitor_confs()                             # no query list: local
        self.assertEqual(self.reader.mon_locked, '')
        self.assertEqual(len(self.sent), 1)


class TestAdminStream(_Reader):
    def entry(self, port):
        return {'port': port, 'tx': False, 'raw': FRAME.hex(), 'axip': '***'}

    def test_admin_reads_and_masked_axip_does_not_break(self):
        self.login({'monitor'})
        self.reader.monitor_confs()
        self.answer(res={'seq': 2, 'entries': [self.entry(1), self.entry(2)], 'dropped': 0, 'more': False})
        confs = self.reader.monitor_confs()
        self.assertEqual([c['port'] for c in confs], [1, 2])
        self.assertTrue(all(c.get('from_call_str') for c in confs))
        self.assertEqual(self.reader.mon_locked, '')

    def test_ring_loss_counted_not_an_error(self):
        self.login({'monitor'})
        self.reader.monitor_confs()
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            self.answer(res={'seq': 9, 'entries': [self.entry(1)], 'dropped': 7, 'more': False})
            self.reader.monitor_confs()
        self.assertEqual(self.reader.mon_lost, 7)
        self.assertEqual(self.reader.mon_locked, '')


class TestTaskerState(unittest.TestCase):
    def test_shown_once_per_change_and_losses(self):
        from gui.guiMain.guiMain_Tasker import GuiTasker as GUITasker
        calls = []
        root = SimpleNamespace(monitor_locked=lambda on: calls.append(('locked', on)),
                               monitor_lost=lambda n: calls.append(('lost', n)))
        tasker = SimpleNamespace(_gui_root=root, _guarded=lambda name, fnc, *a: fnc(*a))
        reader = SimpleNamespace(mon_locked='', mon_lost=0)
        state = GUITasker._monitor_state
        state(tasker, reader)
        reader.mon_locked = us.MON_ADMIN_ONLY
        state(tasker, reader)
        state(tasker, reader)
        reader.mon_lost = 3
        state(tasker, reader)
        reader.mon_locked = ''
        state(tasker, reader)
        self.assertEqual(calls, [('locked', True), ('lost', 3), ('locked', False)])
        self.assertEqual(reader.mon_lost, 0)


class TestWindow(unittest.TestCase):
    def test_main_window_line_side_and_station_monitors(self):
        from gui.guiMain.guiMain import PoPT_GUI_Main
        lines, sides, wins = [], [], []
        win = SimpleNamespace(show_monitor_locked=lambda on: wins.append(on))
        fake = SimpleNamespace(sysMsg_to_monitor=lines.append, _update_mon_filter_views=lambda: sides.append(1),
                               toplevel_manager=SimpleNamespace(station_monitors={'MD2XYZ': win}))
        PoPT_GUI_Main.monitor_locked(fake, True)
        self.assertTrue(fake.mon_locked)
        self.assertEqual(len(lines), 1)
        self.assertIn('admin', lines[0])
        PoPT_GUI_Main.monitor_locked(fake, False)
        self.assertEqual((len(lines), sides, wins), (1, [1, 1], [True, False]))
        PoPT_GUI_Main.monitor_lost(fake, 12)
        self.assertIn('12', lines[-1])

    def test_side_tab_filter_line_says_admin_only(self):
        from gui.guiMain.frames.guiMain_TabbedSideFrame import SideTabbedFrame
        from fnc.str_fnc import get_strTab
        info, tip = [], []
        fake = SimpleNamespace(
            _root_class=SimpleNamespace(mon_filter=SimpleNamespace(cfg={'enabled': False}), mon_locked=True),
            _mon_filter_on_var=SimpleNamespace(set=lambda v: None),
            _mon_filter_info_var=SimpleNamespace(set=info.append),
            _mon_filter_tip=SimpleNamespace(set_text=tip.append), _getTabStr=lambda k: get_strTab(k, 0))
        with mock.patch('gui.guiMain.frames.guiMain_TabbedSideFrame.describe', lambda *a: 'filter'):
            SideTabbedFrame.update_mon_filter_info(fake)
        self.assertEqual(info, [get_strTab('mon_locked_short', 0)])
        self.assertEqual(tip, [get_strTab('mon_admin_only', 0)])


class TestTreeNoWait(unittest.TestCase):
    def test_remote_takes_the_entries_distances(self):
        from gui.guiMain.frames import guiMain_MonTreeFrame as mt
        asked = []
        with mock.patch.object(mt, 'remote', return_value=True), \
                mock.patch.object(mt, 'core_query', lambda *a, **k: asked.append(a) or {}), \
                mock.patch.object(mt, 'snapshot', return_value=()):
            dist, _dx = mt.batch_lookups(None, ['MD2XYZ', 'MD3XYZ'], [{'mon_dist': {'MD2XYZ': 12.5}}])
        self.assertEqual((dist, asked), ({'MD2XYZ': 12.5}, []))


class TestStrings(unittest.TestCase):
    def test_eleven_languages(self):
        from cfg.string_tab_mon_remote import _FULL_MON_REMOTE
        from cfg.string_tab import STR_TABLE
        for key, row in _FULL_MON_REMOTE.items():
            self.assertEqual(len(row), 11, key)
            self.assertTrue(all(row), key)
            self.assertIs(STR_TABLE[key], row)
        self.assertTrue(all('{}' in t for t in _FULL_MON_REMOTE['mon_ring_lost']))
        self.assertTrue(all(len(t) <= 24 for t in _FULL_MON_REMOTE['mon_locked_short']))   # the side line's room


class LocalAgainstRemote(unittest.TestCase):
    """ the real query 'monitor' (fake_core): the remote admin's monitor lines are the local GUI's; operator and
    viewer are refused with the reason the reader locks on """

    def setUp(self):
        from tests.test_ui_port_s2_facade import fake_core
        from core.ui_port.client import LocalClient, NetSession
        from core.ui_port import net_chan as N
        from core.ui_port import streams as S
        self.core = fake_core()
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.core.ui_tasker_thread = threading.current_thread()
        p = mock.patch.object(N, '_peer_level', return_value='basic')
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch('core.security.get_security', return_value=SimpleNamespace(audit=lambda *a, **k: None))
        p.start()
        self.addCleanup(p.stop)
        self.local = LocalClient(self.core)
        self.admin = NetSession(self.core, 'admin', 'MD3ADM')
        self.op = NetSession(self.core, 'operator', 'MD2OPS')
        self.viewer = NetSession(self.core, 'viewer', 'MD4VIE')
        self.local.query('monitor')
        st = S.streams(self.core)
        st.feed_monitor({'port': 1, 'tx': False, 'ax25_raw': FRAME, 'axip_add': ('192.0.2.9', 10093)})
        st.feed_monitor({'port': 2, 'tx': True, 'ax25_raw': FRAME})

    def lines(self, client):
        from ax25.ax25_util.ax25monitor import monitor_frame_inp
        reader = us.StreamReader(SimpleNamespace(ui_collector=None))
        with mock.patch.object(reader, '_port_conf', lambda port_id: {'parm_PortNr': port_id}):
            confs = reader._confs(client.query('monitor', since=0)['entries'])
        cfg = {'port_name': 'P', 'distance': True, 'aprs_dec': True, 'nr_dec': True, 'hex_out': True}
        return [(c['port'], c['tx'], monitor_frame_inp(c, cfg)) for c in confs]

    def test_admin_same_lines_as_local(self):
        local = self.lines(self.local)
        self.assertEqual(len(local), 2)
        self.assertEqual(self.lines(self.admin), local)         # AXIP masked: the lines do not show it anyway

    def test_operator_viewer_refusal_locks(self):
        from core.ui_port.queries import QueryRefused
        for who in (self.op, self.viewer):
            with self.subTest(role=who.role if hasattr(who, 'role') else who):
                with self.assertRaises(QueryRefused) as cm:
                    who.query('monitor', since=0)
                self.assertTrue(us._closes(str(cm.exception)))


if __name__ == '__main__':
    unittest.main()
