"""Fern-GUI S2 order 3: the main window prepared for the area modules of the specialists (KOORDINATION, R54):
routing.status (DEV-NetRom), bbs.state / bbs.action (DEV-BBS), aprs.state / aprs.traces (DEV-APRS).
They come in with the R54 merge; until then the window keeps its direct path. Here against a fake facade with
the same names and row forms (feature/netrom-r53-routing-status 07599929b, feature/bbs-r53-7plus-ui f7abce31b,
feature/aprs-r53-s2-facade 111eba279). Tk-free; calls MD<n>xxx only."""
import cli  # noqa: F401  (import order: avoids circular imports)
import time
import unittest
from types import SimpleNamespace
from unittest import mock
from unittest.mock import MagicMock

from core.ui_port.client import UiClient
from gui.guiMain import ui_access
from gui.guiMain.frames.guiMain_TabbedSideFrame import SideTabbedFrame
from gui.gui_classes.table_models import trace_rows

AREA = ('routing.status', 'bbs.state', 'aprs.state', 'aprs.traces')


class _AreaClient(UiClient):
    """ the facade as the area modules give it: answers per name, commands recorded """
    origin, role, client_id = 'local', 'admin', 'local1'

    def __init__(self, answers):
        self.answers, self.calls, self.queries, self.version = dict(answers), [], [], 0

    def snapshot_version(self, name):
        self.version += 1
        return self.version

    def query(self, name, /, **args):
        self.queries.append(name)
        return self.answers.get(name)

    def call(self, name, /, **args):
        self.calls.append((name, args))
        return len(self.calls)


def _registered(*names):
    from core.ui_port.queries import QUERIES
    return mock.patch.dict(QUERIES, {n: object() for n in names})


def side(answers):
    s = SideTabbedFrame.__new__(SideTabbedFrame)
    s._root_class = SimpleNamespace(ui_client=_AreaClient(answers), ui_collector=SimpleNamespace(job_waiters={}),
                                    get_PH_mainGUI=lambda: (_ for _ in ()).throw(AssertionError('direct read')))
    s._routing_status, s._bbs_status = MagicMock(), MagicMock()
    s._trace_tree_data, s._trace_tree_data_old = [], None
    s._update_trace_tree = MagicMock()
    return s


class TestHasQuery(unittest.TestCase):
    def test_registered_names_only(self):
        self.assertFalse(ui_access.has_query('no.such.query'))
        with _registered('aprs.state'):
            self.assertTrue(ui_access.has_query('aprs.state'))
        self.assertTrue(ui_access.has_query('channels'))


class TestRouting(unittest.TestCase):
    SNAP = {'parts': ['circuits', 'peers', 'status'], 'status': {'enabled': True, 'node_call': 'MD1XYZ'},
            'peers': [{'call': 'MD2ABC', 'port': 1, 'quality': [150, 140], 'up': True}], 'circuits': []}

    def test_status_from_the_facade(self):
        s = side({'routing.status': self.SNAP})
        with _registered(*AREA):
            self.assertFalse(s._update_routing_status())
        s._routing_status.update_snapshot.assert_called_once_with(self.SNAP)

    def test_not_published_yet_keeps_the_view(self):
        s = side({'routing.status': None})
        with _registered(*AREA):
            s._update_routing_status()
        s._routing_status.update_snapshot.assert_not_called()

    def test_view_builds_from_plain_data(self):
        """ the facade gives lists for sets/tuples: the view must build the same lines from them """
        from gui.routing import status_view
        view = status_view.RoutingStatusView.__new__(status_view.RoutingStatusView)
        view._getTabStr = lambda k: k
        view._watch, view._show_circuits = status_view.sm.CircuitWatch(), True
        lines = view._build(self.SNAP)
        self.assertIn('MD1XYZ', lines[0][0][0][0])
        self.assertTrue(any('MD2ABC' in part for segments, _t in lines for part, _tag in segments))


class TestBbs(unittest.TestCase):
    def test_state_off_and_on(self):
        s = side({'bbs.state': {'on': False}})
        with _registered(*AREA):
            s._update_bbs_status()
            s._root_class.ui_client.answers['bbs.state'] = {'on': True, 'fwd_on': True, 'h_addr': 'MD1XYZ'}
            s._update_bbs_status()
        self.assertEqual([c.args[0] for c in s._bbs_status.update_snapshot.call_args_list],
                         [None, {'on': True, 'fwd_on': True, 'h_addr': 'MD1XYZ'}])

    def test_no_answer_keeps_the_view(self):
        s = side({'bbs.state': None})
        with _registered(*AREA):
            s._update_bbs_status()
        s._bbs_status.update_snapshot.assert_not_called()

    def test_action_is_a_command_and_the_view_follows(self):
        from gui.bbs_gui.bbs_status_view import ACT_BLOCK
        from gui.guiMain.ui_events_tk import TkUiCollector
        s = side({'bbs.state': {'on': True}})
        with _registered(*AREA):
            s._bbs_action(ACT_BLOCK, 'MD2BBS')
            self.assertEqual(s._root_class.ui_client.calls, [('bbs.action', {'action': 'block', 'call': 'MD2BBS'})])
            s._bbs_status.update_snapshot.assert_not_called()               # runs in the next core round
            TkUiCollector._ev_job_done(s._root_class.ui_collector, {'id': 1, 'ok': False, 'error': 'refused'})
        s._bbs_status.update_snapshot.assert_called_once_with({'on': True})


class TestAprs(unittest.TestCase):
    def test_trace_rows(self):
        now = time.mktime((2026, 12, 24, 16, 0, 0, 0, 0, -1))
        rows = [{'call': 'MD2ABC', 'port_id': '1', 'distance': 12.5, 'path': ['MD3DIG', 'WIDE1'],
                 'rx_time': now - 61},
                {'call': 'MD4OLD', 'port_id': '1', 'distance': 0.0, 'path': [], 'rx_time': now - 2 * 86400},
                {'call': 'MD5XYZ', 'port_id': '2', 'distance': 0.0, 'path': [], 'rx_time': 0.0}]
        self.assertEqual(trace_rows(rows, now), [('15:58:59', 'MD2ABC', '1', 12.5, 'MD3DIG, WIDE1')])
        self.assertEqual(trace_rows(None, now), [])

    def test_no_answer_keeps_the_table(self):
        """ DEV-APRS finding: a missing snapshot (no client, refused) must not empty the table """
        s = side({'aprs.traces': None})
        s._trace_tree_data = [('12:00:00', 'MD2ABC', '1', 1.0, '')]
        with _registered(*AREA):
            s._format_trace_tree_data()
        self.assertEqual(s._trace_tree_data, [('12:00:00', 'MD2ABC', '1', 1.0, '')])
        s._update_trace_tree.assert_not_called()

    def test_side_table_redrawn_only_on_change(self):
        rows = [{'call': 'MD2ABC', 'port_id': '1', 'distance': 1.0, 'path': [], 'rx_time': time.time() - 5}]
        s = side({'aprs.traces': rows})
        with _registered(*AREA):
            s._format_trace_tree_data()
            s._format_trace_tree_data()
        self.assertEqual(s._update_trace_tree.call_count, 1)
        self.assertEqual(s._trace_tree_data[0][1], 'MD2ABC')

    def test_tracer_icon(self):
        from gui.guiMain.frames.guiMain_AlarmFrame import AlarmIconFrame
        client = _AreaClient({'aprs.state': {'available': False}})
        icon = SimpleNamespace(_main_gui=SimpleNamespace(ui_client=client), set_Tracer=MagicMock(),
                               set_autoTracer=MagicMock(),
                               _popt_handler=SimpleNamespace(get_aprs_ais=lambda: self.fail('direct read')))
        with _registered(*AREA):
            client.answers['aprs.state'] = None                              # no answer: icon untouched
            AlarmIconFrame._TracerIcon_tasker(icon)
            icon.set_Tracer.assert_not_called()
            client.answers['aprs.state'] = {'available': False}
            AlarmIconFrame._TracerIcon_tasker(icon)
            icon.set_Tracer.assert_called_once_with(False)
            client.answers['aprs.state'] = {'available': True, 'tracer': True, 'auto_tracer': False}
            AlarmIconFrame._TracerIcon_tasker(icon)
            icon.set_Tracer.assert_called_with(True)
            client.answers['aprs.state'] = {'available': True, 'tracer': False, 'auto_tracer': True}
            AlarmIconFrame._TracerIcon_tasker(icon)
            icon.set_autoTracer.assert_called_with(True)


if __name__ == '__main__':
    unittest.main()


class TestPrp(unittest.TestCase):
    """ PRP admin window and PRP side bar against prp.chan (DEV-PRP, feature/prp-ui-port-queries) as a stand-in:
    the name registered, the answer given here - switched for real with the R54 merge """
    LINK = {'ch_id': 2, 'uid': 'prp-uid-2', 'call': 'MD2ABC', 'station': True, 'state': 'handshake'}
    ROWS = {2: {'ch_id': 2, 'uid': 'conn-uid-2', 'my_call': 'MD1XYZ', 'to_call': 'MD2ABC'}}

    def root(self, answers):
        return SimpleNamespace(channel_index=2, ui_client=_AreaClient(answers),
                               get_conn=lambda *_a: self.fail('direct read'))

    def control(self, answers):
        from gui.prp.guiPRP_control import PRP_ControlFrame
        frame = PRP_ControlFrame.__new__(PRP_ControlFrame)
        frame._main_gui = self.root(answers)
        frame._get_station, frame._station = None, None
        return frame

    def test_admin_window_current_station(self):
        from gui.prp.admin.admin_window import PRPAdminWindow
        win = PRPAdminWindow.__new__(PRPAdminWindow)
        # A15 (N165, R83): from the snapshot prp.station_states (rows with ch_id) - prp.chan is never asked here
        win._gui_root = self.root({'prp.station_states': self.CHAN})
        self.assertEqual(win._current_channel_uid(), 'prp-uid-2')
        win._gui_root = self.root({'prp.station_states': {}})          # no PRP on the channel
        self.assertIsNone(win._current_channel_uid())
        win._gui_root = self.root({'prp.station_states': self.CHAN, 'prp.chan': self.LINK})
        win._gui_root.channel_index = 3
        self.assertIsNone(win._current_channel_uid())

    def test_side_bar_opens_admin_on_the_prp_uid(self):
        with _registered('prp.chan'):
            self.assertEqual(self.control({'channels': self.ROWS, 'prp.chan': self.LINK})._admin_uid(), 'prp-uid-2')
            # a channel without PRP: its connection, as before
            self.assertEqual(self.control({'channels': self.ROWS, 'prp.chan': None})._admin_uid(), 'conn-uid-2')
            self.assertEqual(self.control({'channels': {}, 'prp.chan': self.LINK})._admin_uid(), '')

    CHAN = {'2': {'ch_id': 2, 'uid': 'prp-uid-2', 'inst': 4, 'call': 'MD2ABC', 'listed': False, 'handshake': False,
                  'hs_pending': False, 'rem': {'login_ok': False}, 'own': {'cli_esc': True}, 'pending': [],
                  'login_pending': False, 'rem_mon_wish': {}}}

    def test_side_bar_reads_the_link_of_the_channel(self):
        """ R56 2b: the side bar takes its link from prp.chan_states, starts the handshake with prp.chan_handshake """
        with _registered('prp.chan_states'):
            frame = self.control({'prp.chan_states': self.CHAN})
            prp = frame._get_prp()
            self.assertEqual((prp.uid, prp.listed, prp.is_handshake, prp.is_handshake_pending),
                             ('prp-uid-2', False, False, False))
            self.assertIs(frame._get_prp(), prp, 'the same link: the same proxy')
            self.assertTrue(prp.manual_handshake())
            self.assertEqual(frame._main_gui.ui_client.calls[-1],
                             ('prp.chan_handshake', {'ch_id': 2, 'uid': 'prp-uid-2'}))
            frame._main_gui.ui_client.answers['prp.chan_states'] = {
                '2': dict(self.CHAN['2'], inst=5, hs_pending=None, listed=True)}
            again = frame._get_prp()
            self.assertTrue(again.manual_handshake())
            self.assertEqual(frame._main_gui.ui_client.calls[-1][0], 'prp.handshake',
                             'a listed station: the handshake of the admin window (its auto login as configured)')
            self.assertIsNot(again, prp, 'a new link on the same uid: a new proxy')
            self.assertIsNone(again.is_handshake_pending, 'a failed handshake stays visible')
            frame._main_gui.ui_client.answers['prp.chan_states'] = {}
            self.assertIsNone(frame._get_prp())

    def test_side_bar_own_cli_esc_only(self):
        with _registered('prp.chan_states'):
            frame = self.control({'prp.chan_states': self.CHAN})
            self.assertTrue(frame._get_prp().update_own_states({'cli_esc': False}))
            self.assertEqual(frame._main_gui.ui_client.calls[-1],
                             ('prp.state_update', {'ch_id': 2, 'uid': 'prp-uid-2', 'updates': {'cli_esc': False},
                                                   'own_only': True}))

    def test_side_bar_without_the_module_has_no_station(self):
        from core.ui_port.queries import QUERIES
        # R56: the admin window imports prp/prp_ui_port.py, so prp.chan is registered in this process - take it
        # out here, this test is about a core without the module
        saved = {n: QUERIES.pop(n) for n in [n for n in QUERIES if n.startswith('prp.')]}
        self.addCleanup(QUERIES.update, saved)
        frame = self.control({})
        # R56 2b: no connection object any more - without the PRP module there is no station to open
        self.assertEqual(frame._admin_uid(), '')
        self.assertIsNone(frame._get_prp())
        self.assertEqual(frame._main_gui.ui_client.queries, [])
