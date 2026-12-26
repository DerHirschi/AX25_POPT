"""GUI-177: side frame, alarm mixin and alarm frame of the main window without direct core access.

Through the real area modules (ports, port_calls, connections, mh_recent, mh.conn_hist, aprs.state,
aprs.tracer_send, aprs.tracer_active, aprs.auto_tracer(_duration), security.icon, routing.health) and a real
LocalClient over the fake core of the S2 facade tests; the core's tasker is turned by hand. The window's root has
a get_PH_mainGUI that fails the test. Tk-free; calls MD<n>xxx only.
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import datetime
import threading
import unittest
from types import SimpleNamespace
from unittest import mock
from unittest.mock import MagicMock

import ax25.ax25_util.mh_ui_port  # noqa: F401  (registers mh.*)
import ax25aprs.aprs_ui_port  # noqa: F401  (registers aprs.*)
import core.routing.routing_ui_port  # noqa: F401  (registers routing.health)
import core.security.security_ui_port  # noqa: F401  (registers security.icon)
import core.ui_port.connections_port  # noqa: F401  (registers connections)
import core.ui_port.mh_port  # noqa: F401  (registers mh_recent)
import core.ui_port.state_port  # noqa: F401  (registers port_calls)
from core.ui_port import LocalClient
from gui.guiMain import service_states as ss
from gui.guiMain.frames.guiMain_AlarmFrame import AlarmIconFrame
from gui.guiMain.frames.guiMain_TabbedSideFrame import SideTabbedFrame
from gui.guiMain.guiMain_AlarmMixin import GuiAlarmMixin, TRACER_HOLD_S
from gui.guiMH.mh_facade import ConnHistSource, FacadeMH, conn_hist_seq
from gui.gui_classes.conn_hist_model import ConnHistFeed
from gui.gui_classes.table_models import connect_rows, side_mh_rows
from test_ui_port_s2_facade import fake_core, tasker_round

SIDE = 'gui.guiMain.frames.guiMain_TabbedSideFrame'


def no_core():
    raise AssertionError('direct core access')


class Var:
    def __init__(self, value=None):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


class FakeMH:
    """ what mh_recent and mh.conn_hist read of MHList """
    def __init__(self):
        self.entries, self.alarm_calls, self.hist, self.gen = [], set(), [], 1

    def output_sort_entr(self, n):
        return self.entries[:n]

    def is_dx_alarm_f_call(self, call):
        return call in self.alarm_calls

    def get_conn_hist_seq(self, since):
        return self.gen, len(self.hist), [dict(e) for e in self.hist[since:]]


class FakeAis:
    """ the tracer part of the APRS station that aprs.state and the tracer commands use """
    def __init__(self):
        self.be_tracer_active, self.be_auto_tracer_active, self.sent, self.auto_set, self.dur = False, False, 0, [], []

    def tracer_tracer_get_active(self):
        return self.be_tracer_active

    def tracer_auto_tracer_get_active(self):
        return self.be_auto_tracer_active

    def tracer_auto_tracer_get_active_timer(self):
        return 0

    def tracer_auto_tracer_get_duration(self):
        return 60

    def tracer_get_last_send(self):
        return 0

    def tracer_traces_get(self):
        return {}

    def get_be_tracer_alarm_hist(self):
        return {}

    def tracer_sendit(self):
        self.sent += 1

    def set_be_tracer_active(self, on):
        self.be_tracer_active = bool(on)

    def tracer_auto_tracer_set(self, on):
        self.auto_set.append(on)
        self.be_auto_tracer_active = bool(on)

    def tracer_auto_tracer_duration_set(self, dur):
        self.dur.append(dur)


class World:
    def __init__(self, test, ais=None, mh=None):
        self.core = fake_core()
        test.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.core.ui_tasker_thread = threading.current_thread()
        self.core.ui_jobs._ensure_worker = lambda *_a: None
        self.ais, self.mh = ais, mh
        self.core.get_aprs_ais = lambda: self.ais
        self.core.get_mh = lambda: self.mh
        self.core.get_routing_engine = lambda: None
        self.core.api.get_stat_calls_fm_port = lambda port_id: ['MD1XYZ', 'MD1XYZ-2'] if port_id == 1 else []
        self.client = LocalClient(self.core, role='admin')
        test.addCleanup(self.client.close)
        self.pump()

    def pump(self):
        tasker_round(self.core)
        tasker_round(self.core)

    def root(self, **more):
        return SimpleNamespace(ui_client=self.client, get_PH_mainGUI=no_core, **more)


class _Tree:
    def __init__(self):
        self.rows = []

    def get_children(self):
        return list(range(len(self.rows)))

    def delete(self, _i):
        self.rows.pop()

    def insert(self, _parent, _where, values, tags=()):
        self.rows.append((tuple(values), tuple(tags)))


def side_frame(root):
    side = SideTabbedFrame.__new__(SideTabbedFrame)
    side._root_class = root
    side._tree, side._tree_data, side._last_mh_key = _Tree(), [], None
    side._mon_call_ent = MagicMock()
    return side


def heard(call, minute, port='AXIP', distance=12.5, pac_n=3, route=()):
    return SimpleNamespace(own_call=call, last_seen=datetime.datetime(2026, 12, 24, 20, minute, 5), distance=distance,
                           port=port, port_id=1, pac_n=pac_n, route=list(route))


class TestSidePorts(unittest.TestCase):
    def test_port_ids_from_the_ports_snapshot(self):
        world = World(self)
        side = side_frame(world.root())
        self.assertEqual(side._port_ids(), ['1'])         # port 2 has no port object (fake core)
        side.update_mon_port_id()
        side._mon_call_ent.configure.assert_called_once_with(values=['1'])

    def test_monitor_calls_of_the_port(self):
        world = World(self)
        root = world.root(mon_port_var=Var('1'), mon_call_var=Var(''))
        side = side_frame(root)
        side._chk_mon_port()
        self.assertEqual(root.mon_call_var.get(), 'MD1XYZ')
        side._mon_call_ent.configure.assert_called_once_with(values=['MD1XYZ', 'MD1XYZ-2'])

    def test_monitor_calls_of_a_port_without_calls(self):
        world = World(self)
        root = world.root(mon_port_var=Var('3'), mon_call_var=Var('MD1XYZ'))
        side = side_frame(root)
        side._chk_mon_port()
        self.assertEqual(root.mon_call_var.get(), 'MD1XYZ')       # kept
        side._mon_call_ent.configure.assert_called_once_with(values=[])

    def test_no_client_no_ports(self):
        side = side_frame(SimpleNamespace(get_PH_mainGUI=no_core, mon_port_var=Var('1'), mon_call_var=Var('')))
        self.assertEqual(side._port_ids(), [])
        side._chk_mon_port()
        side._mon_call_ent.configure.assert_called_once_with(values=[])


class TestSideMH(unittest.TestCase):
    def setUp(self):
        self.mh = FakeMH()
        self.mh.entries = [heard('MD2ABC', 7, route=('MD3DIG',)), heard('MD4DEF', 3, distance=-1)]
        self.mh.alarm_calls = {'MD2ABC'}
        self.world = World(self, mh=self.mh)
        self.root = self.world.root(dx_alarm_on=False)
        self.side = side_frame(self.root)

    def test_rows_as_the_side_bar_shows_them(self):
        self.side._update_side_mh()
        self.assertEqual(self.side._tree.rows, [
            (('20:07:05', 'MD2ABC', '12.5', 'AXIP', '3', 'MD3DIG'), ()),     # alarm station, alarm off: not red
            (('20:03:05', 'MD4DEF', '-1', 'AXIP', '3', ''), ())])

    def test_alarm_on_marks_its_stations(self):
        self.side._update_side_mh()
        self.root.dx_alarm_on = True
        self.side._update_side_mh()                         # same rows, the flag changed: drawn again
        self.assertEqual([tags for _v, tags in self.side._tree.rows], [('dx_alarm',), ()])
        self.root.dx_alarm_on = False
        self.side.reset_dx_alarm()
        self.assertEqual([tags for _v, tags in self.side._tree.rows], [(), ()])

    def test_redrawn_only_on_a_change(self):
        self.side._update_side_mh()
        with mock.patch.object(self.side, '_update_tree') as draw:
            self.side._update_side_mh()
            draw.assert_not_called()
            self.mh.entries[0].pac_n = 4                    # the core updates an entry in place (PRIO 28)
            self.world.core.ui_snapshots.mark_dirty('mh_recent')
            self.world.pump()
            self.side._update_side_mh()
            draw.assert_called_once_with()

    def test_no_answer_keeps_the_table(self):
        side = side_frame(SimpleNamespace(get_PH_mainGUI=no_core))
        side._tree.rows = [(('x',), ())]
        side._update_side_mh()
        self.assertEqual(side._tree.rows, [(('x',), ())])

    def test_side_mh_rows_plain(self):
        self.assertEqual(side_mh_rows([{'call': 'MD5GHI', 'last_seen': 0, 'route': ['A', 'B'], 'dx_alarm': 1}]),
                         [(('', 'MD5GHI', '-1', '', '0', 'A B'), True)])


class TestSideConnHist(unittest.TestCase):
    def test_stream_through_mh_conn_hist(self):
        mh = FakeMH()
        mh.hist = [{'call': 'MD2ABC', 'n': 1}, {'call': 'MD4DEF', 'n': 2}]
        world = World(self, mh=mh)
        owner = world.root()
        from gui.guiMain.ui_access import core_query
        src = ConnHistSource(lambda name, **args: core_query(owner, name, **args))
        feed = ConnHistFeed(500)
        rebuild, entries = feed.poll(src)
        self.assertTrue(rebuild)
        self.assertEqual([e['n'] for e in entries], [1, 2])
        self.assertEqual(feed.poll(src), (False, []))
        mh.hist.append({'call': 'MD6JKL', 'n': 3})
        self.assertEqual(feed.poll(src), (False, [{'call': 'MD6JKL', 'n': 3}]))
        mh.gen, mh.hist = 2, [{'call': 'MD7MNO', 'n': 9}]             # reset in the core
        self.assertEqual(feed.poll(src), (True, [{'call': 'MD7MNO', 'n': 9}]))

    def test_refused_reads_as_empty(self):
        self.assertEqual(conn_hist_seq(lambda name, **args: None, 5), (0, 5, [], None))

    def test_facade_mh_keeps_its_store(self):
        parts = [{'gen': 1, 'seq': 1, 'entries': [{'n': 1}], 'more': True, 'store': {'kept': 1}},
                 {'gen': 1, 'seq': 2, 'entries': [{'n': 2}], 'more': False, 'store': {'kept': 2}}]
        ui = MagicMock()
        ui.query.side_effect = lambda name, **args: parts.pop(0) if name == 'mh.conn_hist' else None
        mh = FacadeMH(ui)
        self.assertEqual(mh.get_conn_hist_seq(0), (1, 2, [{'n': 1}, {'n': 2}]))
        self.assertEqual(mh.conn_hist_store_state(), {'kept': 2})


class TestSideTracer(unittest.TestCase):
    def test_send_is_the_command(self):
        world = World(self, ais=FakeAis())
        side = side_frame(world.root())
        side._tracer_send()
        world.pump()
        self.assertEqual(world.ais.sent, 1)

    def test_without_aprs_the_core_refuses(self):
        world = World(self)
        side = side_frame(world.root())
        side._tracer_send()                                  # no AttributeError, nothing sent
        world.pump()


class _Conn(SimpleNamespace):
    """ hashable as a real connection (the core keys channel 0 rows by the object) """
    __hash__ = object.__hash__
    __eq__ = object.__eq__


def conn(ch, to_call, **more):
    base = dict(ch_index=ch, to_call_str=to_call, my_call_str='MD1XYZ', port_id=1, cli_type='', noty_bell=False,
                is_link=False, pipe=None, time_start=datetime.datetime.now() - datetime.timedelta(minutes=3))
    base.update(more)
    return _Conn(**base)


class TestSideConnects(unittest.TestCase):
    """ the side tab 'Connects' over the snapshot connections (DEV-Core CORE-100): every channel 0 connection """
    def setUp(self):
        self.world = World(self)
        self.up1, self.up2 = conn(0, 'MD2ABC'), conn(0, 'MD3DEF', circuit=object())
        self.user = conn(2, 'MD4GHI', noty_bell=True)
        self.world.core.connection_manager = SimpleNamespace(all_connections=lambda: self.conns)
        self.conns = [self.up1, self.user, self.up2]
        self.world.core.ui_snapshots.mark_dirty('connections')
        self.world.pump()
        self.side = side_frame(self.world.root())
        self.side._connects_tree, self.side._connects_iid_map = MagicMock(), {}
        tree = self.side._connects_tree
        tree.insert.side_effect = lambda *_a, **_k: f'iid{tree.insert.call_count}'
        self.side._conn_typ_icon_tab = {}
        self.side._update_conn_his = lambda: None

    def test_one_row_per_connection(self):
        self.side._update_connects()
        rows = [c[1]['values'] for c in self.side._connects_tree.insert.call_args_list]
        self.assertEqual([(r[0], r[1]) for r in rows], [(0, 'MD2ABC'), (0, 'MD3DEF'), (2, 'MD4GHI')])
        self.assertEqual(rows[0][5][:4], '0:03')                    # three minutes, counted by the window
        self.assertEqual(self.side._connects_tree.insert.call_args_list[2][1]['tags'], ('bell',))
        self.assertEqual(len(self.side._connects_iid_map), 3)
        self.assertIn('2', self.side._connects_iid_map)             # keys are strings, also for channel > 0

    def test_a_gone_connection_leaves_the_table(self):
        self.side._update_connects()
        self.conns = [self.up1, self.user]
        self.world.core.ui_snapshots.mark_dirty('connections')
        self.world.pump()
        self.side._update_connects()
        self.assertEqual(self.side._connects_tree.delete.call_count, 1)
        self.assertEqual(len(self.side._connects_iid_map), 2)
        self.assertEqual(self.side._connects_tree.item.call_count, 2)  # the others updated in place

    def test_no_answer_keeps_the_table(self):
        side = side_frame(SimpleNamespace(get_PH_mainGUI=no_core))
        side._connects_tree, side._connects_iid_map = MagicMock(), {'1': 'iid1'}
        side._update_conn_his = lambda: None
        side._update_connects()
        side._connects_tree.delete.assert_not_called()

    def test_icons(self):
        from gui.guiMain import conn_icons
        rows = connect_rows([{'key': '0:1', 'ch': 0, 'typ': 'BOX', 'link': True},
                             {'key': '3', 'ch': 3, 'typ': 'DIGI MD5JKL', 'digi': True},
                             {'key': '4', 'ch': 4, 'typ': '', 'link': True}], now=100.0)
        self.assertEqual([r[2] for r in rows], ['BOX', conn_icons.side_icon_key('DIGI', False), conn_icons.LINK])
        self.assertEqual(rows[0][1][5], '')                          # no start time: no duration


class Main(GuiAlarmMixin):
    """ the host of the mixin: Tk variables as stand-ins, both side frames """
    def __init__(self, world):
        self.ui_client = world.client
        self.setting_tracer, self.setting_auto_tracer, self.setting_dx_alarm = Var(False), Var(False), Var(True)
        self.tabbed_sideFrame, self.tabbed_sideFrame2 = MagicMock(), MagicMock()

    def get_PH_mainGUI(self):
        no_core()


class TestMixinTracer(unittest.TestCase):
    def setUp(self):
        self.world = World(self, ais=FakeAis())
        self.main = Main(self.world)

    def test_switch_on_goes_to_the_core(self):
        self.main.setting_tracer.set(True)
        self.main.set_tracer()
        self.assertTrue(self.main.get_tracer())
        self.assertTrue(self.main.setting_tracer.get())     # aprs.state still says off: the switch holds
        self.world.pump()
        self.assertTrue(self.world.ais.be_tracer_active)
        self.assertFalse(self.main.setting_auto_tracer.get())   # tracer on: auto tracer off
        self.assertEqual(self.world.ais.auto_set[-1], False)

    def test_switch_follows_the_core_after_the_hold(self):
        self.main.setting_tracer.set(True)
        self.main.set_tracer()
        self.world.pump()
        self.world.ais.be_tracer_active = False             # switched off elsewhere (APRS settings)
        self.world.core.ui_snapshots.mark_dirty('aprs.state')
        self.world.pump()
        self.main.set_tracer_fm_aprs()
        self.assertTrue(self.main.setting_tracer.get())     # within the hold: as switched here
        self.main._tracer_sent_ts -= TRACER_HOLD_S
        self.main.set_tracer_fm_aprs()
        self.assertFalse(self.main.setting_tracer.get())

    def test_without_aprs_everything_goes_off(self):
        self.world.ais = None
        self.world.core.ui_snapshots.mark_dirty('aprs.state')
        self.world.pump()
        self.main.setting_tracer.set(True)
        self.main.setting_auto_tracer.set(True)
        self.main.set_tracer()
        self.assertFalse(self.main.setting_tracer.get())
        self.assertFalse(self.main.setting_auto_tracer.get())
        self.assertFalse(self.main.get_tracer())

    def test_auto_tracer_commands(self):
        self.main.setting_auto_tracer.set(True)
        self.main.set_auto_tracer()
        self.world.pump()
        self.assertEqual(self.world.ais.auto_set, [True])
        self.main.set_auto_tracer_duration(30)
        self.world.pump()
        self.assertEqual(self.world.ais.dur, [30])
        self.main.set_auto_tracer_duration('30')            # not an int: nothing
        self.main.set_auto_tracer_duration(2)               # below 5 minutes: the core refuses it
        self.world.pump()
        self.assertEqual(self.world.ais.dur, [30])

    def test_dx_alarm_flag(self):
        self.main.Alarm_Frame, self.main._GuiTasker = MagicMock(), MagicMock()
        self.main.setting_sound = Var(False)
        self.main.dx_alarm_task()
        self.assertTrue(self.main.dx_alarm_on)
        self.main.reset_dx_alarm_task()
        self.assertFalse(self.main.dx_alarm_on)
        self.main.tabbed_sideFrame.reset_dx_alarm.assert_called_once_with()


def alarm_frame(main_gui=None):
    frame = AlarmIconFrame.__new__(AlarmIconFrame)
    frame._main_gui = main_gui
    frame._service_state, frame._sec_level, frame._router_health = {}, None, None
    return frame


class TestAlarmFrame(unittest.TestCase):
    def test_tracer_icon_from_aprs_state(self):
        world = World(self, ais=FakeAis())
        frame = alarm_frame(world.root())
        with mock.patch.object(frame, 'set_Tracer') as tracer, mock.patch.object(frame, 'set_autoTracer') as auto:
            frame._TracerIcon_tasker()
            tracer.assert_called_once_with(False)
            auto.assert_called_once_with(False)
            world.ais.be_tracer_active = True
            world.core.ui_snapshots.mark_dirty('aprs.state')
            world.pump()
            frame._TracerIcon_tasker()
            tracer.assert_called_with(True)

    def test_tracer_icon_without_aprs_and_without_answer(self):
        world = World(self)
        frame = alarm_frame(world.root())
        with mock.patch.object(frame, 'set_Tracer') as tracer:
            frame._TracerIcon_tasker()
            tracer.assert_called_once_with(False)
            frame._main_gui = None                          # no client: no answer, the icon stays
            frame._TracerIcon_tasker()
            tracer.assert_called_once_with(False)

    def test_security_and_router_over_the_area_modules(self):
        world = World(self)
        state = {'level': 'warn', 'notices_open': 2}
        world.core.get_security = lambda: SimpleNamespace(
            state=lambda: state, snapshot=lambda: {'status': {'running': True, 'enabled': True}})
        status = {'links_up': 1, 'links_total': 3, 'problem': 'neighbour_lost'}
        world.core.get_routing_engine = lambda: SimpleNamespace(
            enabled=True, want_snapshot=lambda *_p: None, latest_snapshot=lambda: {'status': status})
        world.core.ui_snapshots.mark_dirty()
        world.pump()
        frame = alarm_frame(world.root())
        security, level, lock = frame._security_read()
        self.assertEqual((security, level), (True, ('warn', 2)))
        self.assertIn('locked', lock)                       # R62b: the remote lock from security.icon too
        self.assertEqual(frame._router_read(), {'level': 'warn', 'links_up': 1, 'links_total': 3,
                                                'problem': 'neighbour_lost'})

    def test_no_security_no_router(self):
        world = World(self)
        frame = alarm_frame(world.root())
        self.assertEqual(frame._security_read()[:2], (False, ('off', 0)))
        self.assertEqual(frame._router_read()['level'], 'off')

    def test_no_answer_keeps_what_is_shown(self):
        frame = alarm_frame(None)                           # no client: no answer
        frame._service_state['security'], frame._sec_level = True, ('alarm', 1)
        frame._router_health = ('ok', 2, 2, None)
        self.assertEqual(frame._security_read(), (True, ('alarm', 1), {'locked': True, 'error': 'no answer'}))
        frame._remote_lock = (False, 'gui', 5.0, '')        # shown once: stays as shown
        self.assertEqual(frame._security_read()[2], {'locked': False, 'by': 'gui', 'since': 5.0, 'error': ''})
        self.assertEqual(frame._router_read(), {'level': 'ok', 'links_up': 2, 'links_total': 2, 'problem': None})
        frame._router_health = None
        self.assertEqual(frame._router_read(), {'level': 'off'})

    def test_a_failing_read_never_breaks_the_tasker(self):
        world = World(self)
        world.core.get_routing_engine = lambda: SimpleNamespace(enabled=True)      # no want_snapshot: it raises
        frame = alarm_frame(world.root())
        frame._router_health = ('ok', None, None, None)
        # S3.4b: the snapshot routing.health_state keeps the core's last good state (off) when its builder fails
        self.assertEqual(frame._router_read()['level'], 'off')
        with mock.patch('gui.guiMain.frames.guiMain_AlarmFrame.snapshot', side_effect=RuntimeError('boom')):
            self.assertEqual(frame._router_read()['level'], 'ok')                   # a failing read: as shown

    def test_service_icons_tasker_reads_no_core(self):
        world = World(self)
        frame = alarm_frame(world.root())
        frame._status_frame = MagicMock()
        with mock.patch.object(frame, 'show_router_health') as router, \
                mock.patch.object(frame, 'show_security_level') as sec, \
                mock.patch.object(frame, 'show_remote_lock'), mock.patch.object(frame, '_show_web_problems'):
            frame.service_icons_tasker()
        router.assert_called_once()
        sec.assert_called_once_with('off', 0)

    def test_converters(self):
        self.assertEqual(ss.security_of(None), (False, ('off', 0)))
        self.assertEqual(ss.security_of({'active': 1, 'level': 'bogus', 'notices_open': 'x'}), (True, ('off', 0)))
        self.assertEqual(ss.router_health_of({'enabled': False, 'links_up': 3})['level'], 'off')
        self.assertEqual(ss.router_health_of({'enabled': True, 'links_up': True, 'links_total': 2}),
                         {'level': 'ok', 'links_up': None, 'links_total': 2, 'problem': None})


if __name__ == '__main__':
    unittest.main()
