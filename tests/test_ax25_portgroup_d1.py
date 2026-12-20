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

    def test_queue_drained_when_group_ends(self):
        self.group()
        self.ports[3]._rx_dualPort_handler(frame('MD9DST'))
        self.ports[1].reset_dualPort()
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
        with self.assertLogs(port_mod.logger, level='INFO') as logs:
            self.ports[1].reset_dualPort()
        self.assertIn('1 waiting frames dropped', ' '.join(logs.output))
        self.assertFalse(self.ports[2].is_dualPort())
        self.assertEqual(len(self.ports[2]._group_hold), 0)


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
