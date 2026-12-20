"""
Port group D1-3: AX25Port and port_manager run on PortGroup (ANALYSE_DUALPORT.md §2.3, user decision N35).
Real AX25Port methods on port objects without device/thread (object.__new__), virtual clock for the group.
TX only through the fixed TX lock: frames held back are not lost, keep their order, members never overlap.
"""
import unittest
from collections import deque
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: import order (circular imports in PoPT)
from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_ports import ax25Port as port_mod
from ax25.ax25_ports.ax25Port import AX25Port
from ax25.ax25_ports.port_group import estimate_airtime
from core import port_manager as pm_mod
from core.port_manager import PortManager


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def make_port(pid, typ='KISSTCP', log=None):
    p = object.__new__(AX25Port)
    p.port_id = pid
    p.port_typ = typ
    p._logTag = ''
    p.dualPort_primaryPort = p.dualPort_secondaryPort = None
    p.dualPort_cfg = {}
    p.dualPort_monitor_buf = []
    p.dualPort_monitor_lock = __import__('threading').Lock()
    p.port_group = None
    p.portGroup_ports = {}
    p._group_hold = deque()
    p._group_rx_queue = deque()
    p.tnc_channel = 0
    p.is_multi_ch_slave = lambda: False
    p._port_cfg = {'parm_TXD': 400, 'parm_baud': 1200, 'parm_kiss_TXD': 30, 'parm_kiss_Tail': 15}
    p._parm_digi_TXD = 1600
    p._TXD = p._digi_TXD = 0.0
    p.handled = []
    p._mh_input = lambda conf, tx, copy=False: None
    p._update_monitor = lambda **kw: None
    p.rx_handler = lambda frame, p=p: p.handled.append(bytes(frame.data_bytes))
    p.sent = []
    p.air_log = log if log is not None else []
    return p


def frame(dst, n=0):
    f = AX25Frame()
    f.from_call.call = 'MD1ABC'
    f.to_call.call = dst
    f.ctl_byte.cmd = True
    f.ctl_byte.UIcByte()
    f.payload = b'x' * n
    f.encode_ax25frame()
    out = AX25Frame()
    out.decode_ax25frame(bytes(f.data_bytes))
    return out


def manager(ports: dict, groups: dict):
    pm = object.__new__(PortManager)
    pm.ax25_ports = ports
    cfg = SimpleNamespace(get_portGroup_CFG=lambda: groups)
    with mock.patch.object(pm_mod, 'POPT_CFG', cfg):
        active = pm.set_portGroup_fm_cfg()
    return pm, active


class GroupWiring(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        patch = mock.patch.object(port_mod, 'time', SimpleNamespace(time=self.clock, monotonic=self.clock))
        patch.start()
        self.addCleanup(patch.stop)
        self.log = []
        self.ports = {p: make_port(p, log=self.log) for p in (1, 2, 3, 4)}
        for port in self.ports.values():
            port.tx_out = (lambda fr, ch=0, port=port:
                           self._on_air(port, fr))

    def _on_air(self, port, fr):
        air = port._group_airtime(fr)
        start = max([e for (m, _s, e, _r) in self.log if m == port.port_id] + [self.clock.now])
        self.log.append((port.port_id, start, start + air, bytes(fr.data_bytes)))

    def group(self, **cfg):
        cfg = dict(dict(primary=1, members=[1, 2, 3]), **cfg)
        _pm, active = manager(self.ports, {1: cfg})
        self.assertEqual(list(active), [1])
        self.ports[1].port_group._clock = self.clock
        return self.ports[1].port_group

    def tick(self, seconds=0.01):
        self.clock.now += seconds
        for port in self.ports.values():
            port._group_drain_hold()


class TestManager(GroupWiring):
    def test_three_members_wired(self):
        self.group()
        for p in (1, 2, 3):
            self.assertIs(self.ports[p].get_dualPort_primary(), self.ports[1])
            self.assertTrue(self.ports[p].is_dualPort())
        self.assertTrue(self.ports[1].is_dualPort_primary())
        self.assertFalse(self.ports[4].is_dualPort())
        self.assertEqual(self.ports[2].dualPort_cfg['primary_port_id'], 1)     # MH / monitor keys

    def test_get_port_groups(self):
        self.group()
        pm, _active = manager(self.ports, {1: dict(primary=1, members=[1, 2, 3]), 4: dict(primary=4, members=[4])})
        groups = pm.get_port_groups()
        self.assertEqual(list(groups), [1])
        self.assertEqual(groups[1].snapshot()['primary'], 1)

    def test_invalid_group_not_active(self):
        self.ports[3].port_typ = 'TELNET'
        with self.assertLogs(level='WARNING'):
            _pm, active = manager(self.ports, {1: dict(primary=1, members=[1, 2, 3])})
        self.assertEqual(active, {})
        self.assertFalse(self.ports[1].is_dualPort())

    def test_reload_resets_old_group(self):
        self.group()
        _pm, active = manager(self.ports, {2: dict(primary=2, members=[2, 4])})
        self.assertFalse(self.ports[1].is_dualPort())
        self.assertIs(self.ports[4].get_dualPort_primary(), self.ports[2])

    def test_rx_copy_on_third_member_dropped(self):
        self.group()
        a = frame('MD9DST')
        self.ports[2]._rx_dualPort_handler(a)
        self.clock.now += 0.4
        self.ports[3]._rx_dualPort_handler(a)
        self.ports[1]._rx_dualPort_handler(a)
        self.ports[1]._group_rx_drain()
        self.assertEqual(len(self.ports[1].handled), 1)


class TestOneL2Thread(GroupWiring):
    """ B4: L2 work of the group only in the primary's thread """
    def test_member_frames_processed_in_primary_thread(self):
        import threading
        self.group()
        seen = []
        self.ports[1].rx_handler = lambda fr: seen.append(threading.current_thread().name)
        member = threading.Thread(target=self.ports[2]._rx_dualPort_handler, args=(frame('MD9DST'),), name='port-2')
        member.start()
        member.join()
        self.assertEqual(seen, [])                                  # nothing in the member's thread
        self.ports[1]._task_connections = lambda: None
        self.ports[1]._digi_task = lambda: None
        self.ports[1].multi_ch_tnc = SimpleNamespace(multi_ch_slave_tasks=lambda: None)
        self.ports[1]._task_Port()                                  # primary loop
        self.assertEqual(seen, [threading.current_thread().name])

    def test_primary_own_frames_direct(self):
        self.group()
        self.ports[1]._rx_dualPort_handler(frame('MD9DST'))
        self.assertEqual(len(self.ports[1].handled), 1)

    def test_queue_kept_when_group_ends(self):
        """ accepted frames are not lost; since review R16 S2 the primary's own loop processes them,
        not the thread that dissolves the group """
        self.group()
        self.ports[3]._rx_dualPort_handler(frame('MD9DST'))
        self.ports[1].reset_dualPort()
        self.assertEqual(len(self.ports[1].handled), 0)
        self.ports[1]._group_rx_drain()                        # its own loop (_task_Port)
        self.assertEqual(len(self.ports[1].handled), 1)


class TestMonitorBuffer(GroupWiring):
    """ B10: port group monitor buffer: bounded without a copy per frame, safe between threads """
    def test_copy_joins_the_entry_of_the_other_member(self):
        self.group()
        a = frame('MD9DST')
        self.ports[2]._rx_dualPort_handler(a)
        self.clock.now += 0.2
        self.ports[1]._rx_dualPort_handler(a)
        entries = self.ports[1].dualPort_monitor_take()
        self.assertEqual(len(entries), 1)
        self.assertTrue(entries[0][0] and entries[0][1])
        self.assertEqual(self.ports[1].dualPort_monitor_take(), [])

    def test_bounded(self):
        self.group()
        from ax25.ax25_ports.ax25Port import GROUP_MON_MAX, GROUP_MON_SLACK
        data = dict(frame_rawData=b'x')
        for _ in range(GROUP_MON_MAX + 3 * GROUP_MON_SLACK):
            self.ports[2]._dualPort_monitor_insert(data)
        self.assertLessEqual(len(self.ports[1].dualPort_monitor_buf), GROUP_MON_MAX + GROUP_MON_SLACK)

    def test_threads_lose_nothing(self):
        import threading
        self.group()
        data = dict(frame_rawData=b'x')
        taken = []
        stop = threading.Event()

        def window():
            while not stop.is_set():
                taken.extend(self.ports[1].dualPort_monitor_take())

        def member(port):
            for _ in range(3000):
                port._dualPort_monitor_insert(data)
        reader = threading.Thread(target=window)
        reader.start()
        members = [threading.Thread(target=member, args=(self.ports[p],)) for p in (1, 2, 3)]
        for th in members:
            th.start()
        for th in members:
            th.join()
        stop.set()
        reader.join()
        taken.extend(self.ports[1].dualPort_monitor_take())
        self.assertEqual(len(taken), 9000)


class TestTxThroughLock(GroupWiring):
    def test_tx_mode_fixed_and_rx_only(self):
        self.group(tx_mode='fixed', tx_fixed=3)
        self.ports[2].tx(frame('MD9DST'))
        self.assertEqual([m for m, *_ in self.log], [3])
        self.log.clear()
        self.group(tx_mode='fixed', tx_fixed=3, rx_only=[3])        # rx_only can not be the fixed TX port
        self.clock.now += 5
        self.ports[2].tx(frame('MD9DST'))
        self.assertEqual([m for m, *_ in self.log], [1])

    def test_held_frames_kept_in_order_never_overlapping(self):
        g = self.group(tx_mode='fixed', tx_fixed=2)
        self.ports[1].port_group.cfg['tx_mode'] = 'primary'
        # member 1 sends a burst, then member 2 gets frames while 1 is on air
        sent = [frame('MD9DST', 40) for _ in range(3)]
        for f in sent:
            self.ports[1].tx(f)
        g.cfg['tx_mode'] = 'fixed'
        later = [frame('MD8DST', i) for i in range(4)]
        for f in later:
            self.ports[1].tx(f)
        self.assertEqual(len(self.ports[2]._group_hold), 4)          # held, not lost
        for _ in range(1000):
            self.tick()
        self.assertEqual(len(self.ports[2]._group_hold), 0)
        on_2 = [raw for m, _s, _e, raw in self.log if m == 2]
        self.assertEqual(on_2, [bytes(f.data_bytes) for f in later])  # order kept
        air = sorted(self.log, key=lambda e: e[1])
        for i, (m, s, e, _r) in enumerate(air):
            for m2, s2, _e2, _r2 in air[i + 1:]:
                if s2 >= e:
                    break
                self.assertEqual(m, m2, 'two members on air together')

    def test_airtime_from_port_cfg(self):
        f = frame('MD9DST', 100)
        self.assertAlmostEqual(self.ports[1]._group_airtime(f),
                               estimate_airtime(len(f.data_bytes), 1200, txd_ms=300, tail_ms=150))

    def test_leaving_the_group_drops_held_frames_with_a_log_line(self):
        g = self.group()
        self.ports[1].tx(frame('MD9DST'))                  # member 1 on air
        g.cfg.update(tx_mode='fixed', tx_fixed=2)
        self.ports[1].tx(frame('MD8DST', 5))               # other station: member 2, must wait
        self.assertEqual(len(self.ports[2]._group_hold), 1)
        self.ports[1].reset_dualPort()                     # any thread: takes no member lock (R17 S-A)
        self.assertFalse(self.ports[2].is_dualPort())
        with self.assertLogs(port_mod.logger, level='INFO') as logs:
            self.ports[2]._group_drain_hold()              # member 2's own loop drops them
        self.assertIn('1 waiting frames dropped', ' '.join(logs.output))
        self.assertEqual(len(self.ports[2]._group_hold), 0)
        self.assertEqual([m for m, *_ in self.log], [1])


if __name__ == '__main__':
    unittest.main()


class TestNextHopAndBusy(GroupWiring):
    """ D2 in the port: B8 reference station = next hop; busy link keeps its member """
    def via_frame(self, dst, vias, repeated=()):
        f = AX25Frame()
        f.from_call.call = f.from_call.call_str = 'MD1ABC'
        f.to_call.call = f.to_call.call_str = dst
        f.ctl_byte.cmd = True
        f.ctl_byte.UIcByte()
        for v in vias:
            c = __import__('ax25.ax25_l2.ax25dec_enc', fromlist=['Call']).Call(v)
            c.c_bit = v in repeated
            f.via_calls.append(c)
        return f

    def test_next_hop(self):
        f = self.via_frame('MD9DST', ['MD5DIG', 'MD6DIG'], repeated=['MD5DIG'])
        self.assertEqual(AX25Port._group_next_hop(f), 'MD6DIG')
        self.assertEqual(AX25Port._group_heard_call(f), 'MD5DIG')
        f = self.via_frame('MD9DST', [])
        self.assertEqual(AX25Port._group_next_hop(f), 'MD9DST')
        self.assertEqual(AX25Port._group_heard_call(f), 'MD1ABC')

    def test_station_tx_through_port(self):
        self.group(station_tx={'MD5DIG': 2})
        self.ports[1].tx(self.via_frame('MD9DST', ['MD5DIG']))
        self.assertEqual([m for m, *_ in self.log], [2])

    def test_busy_link(self):
        self.group()
        self.ports[1].connections = {'u': SimpleNamespace(to_call_str='MD9DST', tx_buf_unACK={1: b''},
                                                          tx_buf_2send=[])}
        self.assertTrue(self.ports[2]._group_link_busy('MD9DST'))
        self.assertFalse(self.ports[2]._group_link_busy('MD8DST'))

    def test_busy_link_via_digi(self):
        """ review R16 nit: a link over a digi is held by its next hop, as its frames are """
        self.group()
        self.ports[1].connections = {'u': SimpleNamespace(to_call_str='MD9DST', via_calls=['MD5DIG', 'MD6DIG'],
                                                          tx_buf_unACK={}, tx_buf_2send=[b'x'])}
        self.assertTrue(self.ports[2]._group_link_busy('MD5DIG'))
        self.assertFalse(self.ports[2]._group_link_busy('MD9DST'))


class TestReinitAndMissingMembers(GroupWiring):
    """ Review R16 M1/M2/S1/S2/S7: the TX lock holds when members close, restart or are missing """
    def no_overlap(self):
        air = sorted(self.log, key=lambda e: e[1])
        for i, (m, s, e, _r) in enumerate(air):
            for m2, s2, _e2, _r2 in air[i + 1:]:
                if s2 >= e:
                    break
                self.assertEqual(m, m2, f"members {m} and {m2} on air together")

    def close(self, port_id):
        port = self.ports[port_id]
        port._loop_is_running = False
        port._group_member_lost()
        return port

    def test_member_closes_others_stay_one_group(self):
        g = self.group()
        self.close(3)
        self.assertIsNone(self.ports[3].port_group)
        for p in (1, 2):
            self.assertIs(self.ports[p].port_group, g)
            self.assertNotIn(3, self.ports[p].portGroup_ports)
        self.assertEqual(g.members, [1, 2])
        self.ports[2].tx(frame('MD9DST', 100))
        self.ports[1].tx(frame('MD8DST', 5))
        for _ in range(300):
            self.tick()
        self.assertEqual(len(self.log), 2)
        self.no_overlap()

    def test_primary_closes_first_sender_stands_in(self):
        g = self.group(rx_only=[2])
        self.close(1)
        self.assertIs(self.ports[3].get_dualPort_primary(), self.ports[3])
        self.assertIs(self.ports[2].port_group, g)
        self.assertEqual(g.primary, 3)
        self.assertEqual(g.cfg_primary, 1)

    def test_too_few_left_group_ends(self):
        self.group(members=[1, 2])
        self.close(2)
        self.assertIsNone(self.ports[1].port_group)

    def test_reinit_new_object_joins_with_lock_state(self):
        """ M1 + S1: port 3 restarts (new object) while member 2 is on air """
        g = self.group()
        self.ports[2].tx(frame('MD9DST', 200))                 # tx_mode primary -> port 1
        self.assertEqual(self.log[-1][0], 1)
        on_air_until = self.log[-1][2]
        self.close(3)
        new3 = make_port(3, log=self.log)
        new3.tx_out = lambda fr, ch=0, port=new3: self._on_air(port, fr)
        self.ports[3] = new3
        _pm, active = manager(self.ports, {1: dict(primary=1, members=[1, 2, 3], tx_mode='fixed', tx_fixed=3)})
        self.assertIs(new3.port_group, g)                      # same object: lock state kept
        self.assertEqual(g.members, [1, 2, 3])
        self.ports[1].tx(frame('MD8DST', 5))                   # other station -> member 3, must wait
        self.assertEqual(len(self.log), 1)
        while self.clock.now < on_air_until + 1:
            self.tick()
        self.assertEqual([m for m, *_ in self.log], [1, 3])
        self.no_overlap()

    def test_saving_during_tx_keeps_the_lock(self):
        """ S1: a new config while member 1 is on air: member 2 must not key at once """
        self.group()
        self.ports[1].tx(frame('MD9DST', 200))
        manager(self.ports, {1: dict(primary=1, members=[1, 2, 3], tx_mode='fixed', tx_fixed=2)})
        self.ports[1].tx(frame('MD8DST', 5))                   # other station (MD9DST stays held on 1)
        self.assertEqual(len(self.log), 1)
        for _ in range(500):
            self.tick()
        self.assertEqual([m for m, *_ in self.log], [1, 2])
        self.no_overlap()

    def test_missing_member_rest_is_a_group(self):
        """ M2: port 3 does not run: 1 + 2 stay a group (before: no group, no lock) """
        del self.ports[3]
        with self.assertLogs(pm_mod.logger, 'WARNING') as logs:
            _pm, active = manager(self.ports, {1: dict(primary=1, members=[1, 2, 3])})
        self.assertEqual(list(active), [1])
        self.assertEqual(self.ports[1].port_group.members, [1, 2])
        self.assertIn('port 3 not running', '\n'.join(logs.output))

    def test_missing_primary_stands_in(self):
        del self.ports[1]
        _pm, active = manager(self.ports, {1: dict(primary=1, members=[1, 2, 3])})
        self.assertEqual(list(active), [1])
        self.assertIs(self.ports[3].get_dualPort_primary(), self.ports[2])

    def test_closed_object_not_counted_as_running(self):
        self.ports[3].ende = True
        _pm, active = manager(self.ports, {1: dict(primary=1, members=[1, 2, 3])})
        self.assertEqual(active[1]['members'], [1, 2])

    def test_group_without_primary_does_not_stop_the_start(self):
        """ S7: before KeyError -> start aborted """
        _pm, active = manager(self.ports, {1: dict(members=[1, 2])})
        self.assertEqual(active, {})
        pm = object.__new__(PortManager)
        pm.ax25_ports = self.ports
        broken = SimpleNamespace(get_portGroup_CFG=lambda: 1 / 0)
        with mock.patch.object(pm_mod, 'POPT_CFG', broken), self.assertLogs(pm_mod.logger, 'ERROR'):
            self.assertEqual(pm.set_portGroup_fm_cfg(), {})

    def test_group_left_by_config_others_ungrouped(self):
        self.group()
        manager(self.ports, {1: dict(primary=1, members=[1, 2])})
        self.assertIsNone(self.ports[3].port_group)
        self.assertEqual(self.ports[1].port_group.members, [1, 2])

    def test_leaving_from_another_thread_does_no_l2_work(self):
        """ S2: frames already queued for the primary are processed by ITS loop, not by the caller """
        self.group()
        self.ports[1]._group_rx_queue.append(frame('MD7DST', 3))
        manager(self.ports, {})                                # dissolved (settings window thread)
        self.assertEqual(self.ports[1].handled, [])
        self.assertEqual(len(self.ports[1]._group_rx_queue), 1)
        self.ports[1]._group_rx_drain()                        # the primary's own loop
        self.assertEqual(len(self.ports[1].handled), 1)


class TestHoldQueueThreads(unittest.TestCase):
    """ S2: drain in the port thread, dissolve/regroup in another thread: no IndexError """
    def test_drain_and_leave_race(self):
        import threading
        ports = {p: make_port(p) for p in (1, 2)}
        for port in ports.values():
            port.tx_out = lambda fr, ch=0: None
        errors, stop = [], threading.Event()

        def drain():
            while not stop.is_set():
                try:
                    ports[2]._group_drain_hold()
                except Exception as ex:          # noqa
                    errors.append(ex)
                    return

        th = threading.Thread(target=drain)
        th.start()
        try:
            for _ in range(300):
                manager(ports, {1: dict(primary=1, members=[1, 2], tx_mode='fixed', tx_fixed=2)})
                for n in range(5):
                    ports[2]._group_hold.append(frame('MD9DST', n))
                manager(ports, {})
        finally:
            stop.set()
            th.join(5)
        self.assertEqual(errors, [])


class TestPortLoopSurvivesTxError(unittest.TestCase):
    """ S2: an exception in the TX handler no longer ends the port thread silently """
    def test_loop_goes_on(self):
        p = object.__new__(AX25Port)
        p.port_id, p._loop_is_running, p._TXD = 9, True, 0.0
        p._rx = lambda: None
        p._task_Port = lambda: None
        calls = []

        def tx():
            calls.append(1)
            if len(calls) == 1:
                raise IndexError('pop from an empty deque')
            p._loop_is_running = False
        p._tx_handler = tx
        with self.assertLogs(port_mod.logger, 'ERROR'):
            p._port_loop()
        self.assertEqual(len(calls), 2)


class TestRxEchoInGroup(GroupWiring):
    """ Review R16 S8 / §2.7: copies and own echoes are not forwarded, no RX-Echo inside a group """
    def rx_buf(self, port_id, fr):
        port = self.ports[port_id]
        port._set_rx_TXD = lambda: None
        port._mcast_server = None
        port.echoed = getattr(port, 'echoed', [])
        port._rx_echo = lambda ax25_frame, port=port: port.echoed.append(bytes(ax25_frame.data_bytes))
        port._process_rx_buf(SimpleNamespace(tnc_channel=0, raw_data=bytes(fr.data_bytes), axip_add=('', 0),
                                             kiss_frame=b''))

    def test_copy_not_echoed(self):
        self.group()
        f = frame('MD9DST', 3)
        self.rx_buf(2, f)
        self.rx_buf(3, f)
        self.assertEqual(len(self.ports[2].echoed), 1)
        self.assertEqual(getattr(self.ports[3], 'echoed', []), [])

    def test_no_rx_echo_between_members(self):
        self.group()
        pm = object.__new__(PortManager)
        pm.ax25_ports = self.ports
        pm.rx_echo = {p: pm_mod.RxEchoVars(p) for p in (1, 2, 4)}
        pm.rx_echo[1].rx_ports = {2: []}
        pm.rx_echo[4].rx_ports = {2: []}
        with self.assertLogs(pm_mod.logger, 'WARNING'):
            pm.rx_echo_input(frame('MD9DST'), 2)
        self.assertEqual(pm.rx_echo[1].tx_buff, [])
        self.assertEqual(len(pm.rx_echo[4].tx_buff), 1)                # port 4 is no member


class TestR17Locks(unittest.TestCase):
    """ Review R17 S-A: two members fail at the same time (same TNC host) -> no deadlock of the port
    threads; S-C: a member whose TX hangs does not freeze the thread that changes the groups """
    def make(self, pid, barrier):
        from ax25.ax25Error import AX25DeviceERROR
        p = make_port(pid)
        del p.handled
        p._port_cfg = dict(p._port_cfg, parm_baud=10 ** 9, parm_kiss_TXD=0, parm_kiss_Tail=0)
        p._loop_is_running, p.ende = True, False
        p._mh = SimpleNamespace(count_port_bytes=lambda *a, **k: None)
        p._mcast_server = None
        p.multi_ch_tnc = SimpleNamespace(multi_ch_close_slaves=lambda: True)
        p.close_device = lambda: None

        def tx_device(frame, tnc_channel=0):
            barrier.wait(3)                             # both members inside tx_out, each holds its lock
            raise AX25DeviceERROR('TNC host gone')
        p._tx_device = tx_device
        return p

    def test_two_members_fail_together(self):
        import threading
        barrier = threading.Barrier(2)
        ports = {p: self.make(p, barrier) for p in (1, 2)}
        manager(ports, {1: dict(primary=1, members=[1, 2], tx_guard_ms=0)})
        errors = []

        def run(port):
            port._group_hold.append(frame('MD9DST', 1))
            try:
                while port._loop_is_running:
                    port._group_drain_hold()
            except Exception as ex:          # noqa
                errors.append(ex)

        threads = [threading.Thread(target=run, args=(ports[p],), daemon=True) for p in (1, 2)]
        with self.assertLogs(port_mod.logger, 'ERROR'):
            for th in threads:
                th.start()
            for th in threads:
                th.join(5)
        self.assertEqual([th.is_alive() for th in threads], [False, False], 'port threads hang (deadlock)')
        self.assertEqual(errors, [])
        self.assertIsNone(ports[1].port_group)
        self.assertIsNone(ports[2].port_group)

    def test_regroup_does_not_wait_for_a_hanging_member(self):
        import threading
        ports = {p: make_port(p) for p in (1, 2)}
        manager(ports, {1: dict(primary=1, members=[1, 2])})
        hold = threading.Event()
        holder = threading.Thread(target=lambda: (ports[2]._group_guard().acquire(), hold.wait(5),
                                                  ports[2]._group_guard().release()), daemon=True)
        holder.start()
        done = threading.Event()
        worker = threading.Thread(target=lambda: (manager(ports, {}), done.set()), daemon=True)
        worker.start()
        self.assertTrue(done.wait(2), 'regroup waits for the TX lock of a hanging member')
        hold.set()
        holder.join(5)


class TestR17HandBack(GroupWiring):
    """ Review R17 S-B: the configured primary comes back while links run on the stand-in """
    def test_stand_in_keeps_its_links(self):
        del self.ports[1]
        manager(self.ports, {1: dict(primary=1, members=[1, 2, 3])})
        g = self.ports[2].port_group
        g._clock = self.clock
        self.assertEqual(g.primary, 2)
        self.ports[2].connections = {'MD2BBB': object()}
        self.ports[2]._digi_connections = {}
        self.ports[1] = make_port(1)
        with self.assertLogs(pm_mod.logger, 'INFO') as logs:
            manager(self.ports, {1: dict(primary=1, members=[1, 2, 3])})
        self.assertIn('stays primary', '\n'.join(logs.output))
        self.assertIs(self.ports[1].get_dualPort_primary(), self.ports[2])
        self.assertIs(self.ports[1].port_group, g)
        self.ports[2]._group_hand_back()                         # links still there
        self.assertEqual(g.primary, 2)
        self.ports[2].connections = {}
        self.clock.now += 10
        self.ports[2]._group_hand_back()
        self.assertEqual(g.primary, 1)
        for p in (1, 2, 3):
            self.assertIs(self.ports[p].get_dualPort_primary(), self.ports[1])

    def test_without_links_back_at_once(self):
        del self.ports[1]
        manager(self.ports, {1: dict(primary=1, members=[1, 2, 3])})
        self.ports[2].connections, self.ports[2]._digi_connections = {}, {}
        self.ports[1] = make_port(1)
        manager(self.ports, {1: dict(primary=1, members=[1, 2, 3])})
        self.assertIs(self.ports[3].get_dualPort_primary(), self.ports[1])


class TestR17Nits(GroupWiring):
    def test_member_leaves_while_its_frame_is_in_the_window(self):
        """ before: KeyError in rx_in -> port thread ended without close() """
        g = self.group()
        g.rx_in(b'only-on-3', 3, call='MD1ABC')
        manager(self.ports, {1: dict(primary=1, members=[1, 2])})
        g.reset_counters()
        self.clock.now += 10
        g.rx_in(b'next', 1, call='MD1ABC')                    # the old entry leaves the window here

    def test_closing_primary_is_no_tx_target(self):
        self.group()
        self.ports[1]._loop_is_running = False
        self.ports[2].port_group.cfg.update(tx_mode='fixed', tx_fixed=3)
        self.ports[3]._loop_is_running = False
        self.assertIs(self.ports[2].get_dualPort_txPort('MD9DST'), self.ports[2])
