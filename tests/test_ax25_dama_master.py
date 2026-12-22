"""
PLAN_PROTOKOLL P11a: DAMA master poll scheduler (DEV-AX25 8.4). Simulation 1 master + slaves as in 8.5:
one silent, one polls by itself, one multi connect; order, aging, N2 drop, cycle time, pause, poll load.
"""
import time
import unittest
from types import SimpleNamespace

import cli  # noqa: F401  (import order: circular imports in PoPT)
from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_ports.dama_master import (DamaMaster, dama_master_cfg_from_port, normalize_dama_master_cfg)

POLL_AIR = 0.4      # RR command on 1200 Bd incl. TXD/tail (estimate)
ANSWER_AIR = 0.4    # RR response


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


class Slave:
    """ behaviour: 'answer', 'silent', 'self_poll'; data: frames it sends on each poll """

    def __init__(self, uid, call, behaviour='answer', data=0):
        self.uid, self.call, self.behaviour, self.data = uid, call, behaviour, data
        self.polled_at = []


class Sim:
    def __init__(self, slaves, step=0.05, **cfg):
        self.clock = Clock()
        cfg.setdefault('dama_pause_every_s', 0)
        self.master = DamaMaster(cfg, clock=self.clock)
        self.slaves = {s.uid: s for s in slaves}
        for s in slaves:
            self.master.add_link(s.uid, s.call)
        self.step = step
        self.pending = []           # (time, uid, info_frames)
        self.dropped = []
        self.pauses = []
        self.master_data = set()    # uids we have I frames for

    def run(self, seconds):
        end = self.clock.now + seconds
        while self.clock.now < end:
            now = self.clock.now
            for item in [p for p in self.pending if p[0] <= now]:
                self.pending.remove(item)
                self.master.rx(item[1], final=True, info_frames=item[2])
            action = self.master.next_step(has_data=lambda uid: uid in self.master_data)
            if action and action[0] == 'drop':
                self.dropped.append((round(now, 2), action[1]))
                self.master.remove_link(action[1])
                self.slaves.pop(action[1], None)
            elif action and action[0] == 'pause':
                self.pauses.append(round(now, 2))
            elif action and action[0] == 'poll':
                uid, with_data = action[1], action[2]
                slave = self.slaves[uid]
                slave.polled_at.append(now)
                self.master_data.discard(uid)
                self.master.polled(uid, airtime_s=POLL_AIR, with_data=with_data)
                if slave.behaviour in ('answer', 'self_poll'):
                    air = ANSWER_AIR * (1 + slave.data)
                    self.master.channel_busy(now + POLL_AIR + air)
                    self.pending.append((now + POLL_AIR + air, uid, slave.data))
            self.clock.now = round(now + self.step, 6)


def _gaps(times):
    return [round(b - a, 1) for a, b in zip(times, times[1:])]


class TestCfg(unittest.TestCase):
    def test_normalize(self):
        cfg = normalize_dama_master_cfg(dict(dama_tout_s=20, dama_max_prio='x', dama_n2=0, dama_mc_rotation=1))
        self.assertEqual((cfg['dama_tout_s'], cfg['dama_max_prio'], cfg['dama_n2'], cfg['dama_mc_rotation']),
                         (10.0, 15, 1, True))


class TestScheduler(unittest.TestCase):

    def test_order_of_arrival(self):
        sim = Sim([Slave('A', 'MD1AAA'), Slave('B', 'MD2BBB'), Slave('C', 'MD3CCC')])
        sim.run(3)
        first = sorted(sim.slaves.values(), key=lambda s: s.polled_at[0])
        self.assertEqual([s.uid for s in first], ['A', 'B', 'C'])

    def test_window_closes_with_final_else_after_silence(self):
        sim = Sim([Slave('A', 'MD1AAA'), Slave('S', 'MD9SIL', 'silent')], dama_n2=50)
        sim.run(1.0)
        a, s = sim.slaves['A'], sim.slaves['S']
        self.assertAlmostEqual(s.polled_at[0] - a.polled_at[0], POLL_AIR + ANSWER_AIR, delta=0.11)
        sim.master_data.add('A')                    # A has data from now: polled in every round
        sim.run(4.0)
        self.assertAlmostEqual(a.polled_at[-1] - s.polled_at[-1], POLL_AIR + 1.0, delta=0.11)   # tout 1 s

    def test_aging_of_idle_user(self):
        sim = Sim([Slave('A', 'MD1AAA')], dama_max_prio=5)
        sim.run(40)
        gaps = _gaps(sim.slaves['A'].polled_at)
        cycle = POLL_AIR + ANSWER_AIR
        self.assertEqual(gaps[:6], [round(cycle + i, 1) for i in (1, 2, 3, 4, 5, 5)])

    def test_data_keeps_user_at_front(self):
        sim = Sim([Slave('A', 'MD1AAA', data=1), Slave('B', 'MD2BBB')])
        sim.run(30)
        a, b = sim.slaves['A'].polled_at, sim.slaves['B'].polled_at
        self.assertGreater(len(a), 3 * len(b))
        self.assertEqual(sim.master.users['A'].empty_polls, 0)
        self.assertGreater(sim.master.users['B'].empty_polls, 3)

    def test_idle_after(self):
        sim = Sim([Slave('A', 'MD1AAA')], dama_idle_after_s=30, dama_idle_poll_s=60)
        sim.run(200)
        gaps = _gaps(sim.slaves['A'].polled_at)
        self.assertAlmostEqual(gaps[-1], 60 + POLL_AIR + ANSWER_AIR, delta=0.15)
        self.assertEqual(sim.master.users['A'].state, 'inaktiv')

    def test_n2_drop_of_silent_station(self):
        sim = Sim([Slave('A', 'MD1AAA'), Slave('S', 'MD9SIL', 'silent')], dama_n2=4)
        sim.run(30)
        self.assertEqual([uid for _, uid in sim.dropped], ['S'])
        self.assertEqual(len([e for e in sim.master.events if e[1] == 'timeout']), 4)
        self.assertNotIn('S', sim.master.users)

    def test_multi_connect_one_link_per_round(self):
        """ two links of MD5MCX with data: never both in one round, the other station in between """
        sim = Sim([Slave('M1', 'MD5MCX', data=1), Slave('M2', 'MD5MCX', data=1), Slave('B', 'MD2BBB', data=1)])
        order = []
        orig = sim.master.polled

        def polled(uid, **kw):
            order.append(uid)
            orig(uid, **kw)
        sim.master.polled = polled
        sim.run(20)
        self.assertGreater(len(order), 10)
        for a, b in zip(order, order[1:]):
            self.assertFalse(a.startswith('M') and b.startswith('M'), order)

    def test_user_polling_by_itself(self):
        master = DamaMaster(dict(dama_max_poll_violations=2, dama_pause_every_s=0), clock=Clock())
        master.add_link('A', 'MD1AAA')
        self.assertIsNone(master.rx('A', poll=True))
        self.assertEqual(master.rx('A', poll=True), 'drop')
        self.assertEqual(master.users['A'].violations, 2)
        counting = DamaMaster(dict(dama_pause_every_s=0), clock=Clock())
        counting.add_link('A', 'MD1AAA')
        self.assertEqual([counting.rx('A', poll=True) for _ in range(5)], [None] * 5)

    def test_pause_for_new_connects(self):
        sim = Sim([Slave('A', 'MD1AAA', data=1)], dama_pause_every_s=10)
        sim.run(35)
        self.assertEqual(len(sim.pauses), 3)
        for gap in _gaps(sim.pauses):
            self.assertAlmostEqual(gap, 10.0, delta=1.0)        # waits for the open window, keeps the rhythm
        self.assertLess(sim.pauses[-1], 31.0)

    def test_channel_busy_holds_timer(self):
        clock = Clock()
        master = DamaMaster(dict(dama_pause_every_s=0), clock=clock)
        master.add_link('S', 'MD9SIL')
        self.assertEqual(master.next_step(), ('poll', 'S', False))
        master.polled('S', airtime_s=0.4)
        clock.now = 1.0
        master.channel_busy(3.0)                    # someone else talks until 3.0
        clock.now = 3.5
        self.assertIsNone(master.next_step())
        clock.now = 4.05
        master.next_step()
        self.assertEqual(master.users['S'].tries, 1)

    def test_cycle_stats_and_snapshot(self):
        sim = Sim([Slave('A', 'MD1AAA', data=1), Slave('B', 'MD2BBB', data=1)])
        sim.run(20)
        snap = sim.master.snapshot()
        self.assertGreater(snap['cycle_no'], 5)
        self.assertGreater(snap['cycle_time_s']['avg'], 0)
        self.assertEqual([u['call'] for u in snap['users']], ['MD1AAA', 'MD2BBB'])

    def test_poll_load(self):
        """ plan §3.0: 10 idle users polled every 15 s on 1200 Bd ~ 57 % of the channel """
        clock = Clock()
        master = DamaMaster(dict(dama_pause_every_s=0), clock=clock)
        for i in range(10):
            master.add_link(f'U{i}', f'MD{i}U')
            master.users[f'U{i}'].empty_polls = 15
        master._poll_airtime_s = 0.43
        self.assertAlmostEqual(master.poll_load(), 0.573, delta=0.01)
        clock.now = 700                             # idle: every 60 s
        self.assertAlmostEqual(master.poll_load(), 0.143, delta=0.01)


def _addr(call, c=False, last=False):
    return bytes(ord(ch) << 1 for ch in call.ljust(6)) + bytes([(0x80 if c else 0) | 0x60 | (1 if last else 0)])


def _frame(ctl, to='MD2BBB', src='MD1AAA', cmd=True, payload=b''):
    """ a frame as our connection would queue it (src = us) """
    raw = _addr(to, c=cmd) + _addr(src, c=not cmd, last=True) + bytes([ctl])
    if payload:
        raw += b'\xf0' + payload
    frame = AX25Frame()
    frame.decode_ax25frame(raw)
    return frame


class TestEncoderBit(unittest.TestCase):
    """ P11b H1: bit 0x20 of the source SSID cleared in our frames on a master port """

    def test_bits(self):
        frame = _frame(0x01)
        frame.encode_ax25frame()
        self.assertEqual(frame.data_bytes[13] & 0x60, 0x60)
        frame = _frame(0x01)
        frame.dama_master = True
        frame.encode_ax25frame()
        self.assertEqual(frame.data_bytes[13] & 0x60, 0x40)
        self.assertEqual(frame.data_bytes[6] & 0x60, 0x60)        # destination untouched
        frame = _frame(0x01)
        frame.dama_master = True
        frame.modulo = 128
        frame.encode_ax25frame()
        self.assertEqual(frame.data_bytes[13] & 0x60, 0x00)        # EAX + DAMA

    def test_slave_sees_master(self):
        frame = _frame(0x11)
        frame.dama_master = True
        frame.encode_ax25frame()
        heard = AX25Frame()
        heard.decode_ax25frame(bytes(frame.data_bytes))
        self.assertTrue(heard.dama_hint)


class FakeConn:
    """ the parts of AX25Conn the master hook uses; frames are real AX25Frame """

    def __init__(self, uid, state=5, data=0):
        self.uid = uid
        self.to_call_str = uid.split(':')[1]
        self.l3_state_id = state
        self.t1 = time.time() + 0.1
        self.t2 = 0
        self.REJ_is_set = False
        self.digi_call = ''
        self.tx_buf_ctl = []
        self.tx_buf_2send = [_frame(0x00, to=self.to_call_str, payload=b'x' * 10) for _ in range(data)]
        self.tx_buf_unACK = {}
        self.raw = b''              # AX25Conn raw buffer (data not yet cut into I frames)
        self.built = 0
        self.disco = 0

    def _is_tx_buffer(self):
        return bool(self.raw)

    def send_RR(self, pf_bit=False, cmd_bit=False):
        frame = _frame(0x01, to=self.to_call_str)
        frame.ctl_byte.pf, frame.ctl_byte.cmd = pf_bit, cmd_bit
        self.tx_buf_ctl = [frame]

    def build_I_fm_raw_buf(self):
        self.built += 1
        if self.raw:
            self.tx_buf_2send.append(_frame(0x00, to=self.to_call_str, payload=self.raw))
            self.raw = b''

    def resend_unACK_buf(self):
        self.tx_buf_2send += list(self.tx_buf_unACK.values())

    def conn_disco(self):
        self.disco += 1
        self.l3_state_id = 4        # DISC sent, waiting for UA


class TestMasterPortHook(unittest.TestCase):

    def port(self, conns=(), **cfg):
        from ax25.ax25_ports.ax25Port import AX25Port
        port = AX25Port.__new__(AX25Port)
        cfg.setdefault('parm_dama_pause_every_s', 0)
        port._port_cfg = dict(cfg)
        port.port_id = 0
        port._group_hold = []
        port.sent = []

        def tx(frame):
            port.sent.append((frame.to_call.call_str, frame.ctl_byte.flag, frame.ctl_byte.cmd, frame.ctl_byte.pf,
                              frame.data_bytes[13] & 0x20))
        port.tx = tx
        port.others = 0

        def other():
            port.others += 1
            return False
        port._tx_UI_buf = other             # first stage after the links (the old pipe stage is gone, R40)
        port._tx_digi_buf = lambda: False
        port._tx_rxecho_buf = lambda: False
        port.connections = {c.uid: c for c in conns}
        port._dama_init(own_calls=())
        port._dama_master_init()
        if port._dama_m is not None:
            self.clock = Clock()
            self.clock.now = 100.0
            port._dama_m._clock = self.clock
            if port._dama_m._next_pause is not None:
                port._dama_m._next_pause = self.clock.now + port._dama_m.cfg['dama_pause_every_s']
        return port

    def answer(self, port, uid, flag_ctl=0x11):
        """ the user answers: response with F (RR F = 0x11 with cmd False) """
        to, src = uid.split(':')
        port._dama_m_rx(_frame(flag_ctl, to=to, src=src, cmd=False))

    def test_cfg(self):
        cfg = dama_master_cfg_from_port(dict(parm_dama_tout_s=2, parm_dama_n2=4, parm_other=1))
        self.assertEqual((cfg['dama_tout_s'], cfg['dama_n2']), (2.0, 4))

    def test_ranges_cover_port_defaults(self):
        # cfg/schema reads RANGES (DEV-Config SC2): every numeric port key has a range, its default lies inside
        from ax25.ax25_ports import dama_master, dama_slave
        from cfg.default_config import getNew_port_cfg
        defaults = getNew_port_cfg()
        for ranges in (dama_master.RANGES, dama_slave.RANGES):
            for key, (low, high) in ranges.items():
                value = defaults[f'parm_{key}']
                self.assertTrue(low <= value <= high, key)

    def test_off_unchanged(self):
        port = self.port([FakeConn('MD1AAA:MD2BBB', data=2)])
        self.assertIsNone(port._dama_m)
        self.assertTrue(port._tx_handler())
        self.assertEqual([s[1] for s in port.sent], ['I', 'I'])
        self.assertIsNone(port.dama_master_snapshot())

    def test_master_and_slave_set_slave_wins(self):
        with self.assertLogs('ax25.ax25_ports.dama_master', 'WARNING'):
            port = self.port(parm_dama_master=True, parm_dama_slave_mode='fixed')
        self.assertIsNone(port._dama_m)

    def test_poll_without_data(self):
        a, b = FakeConn('MD1AAA:MD2BBB'), FakeConn('MD1AAA:MD3CCC')
        port = self.port([a, b], parm_dama_master=True)
        self.assertTrue(port._tx_handler())
        self.assertEqual(port.sent, [('MD2BBB', 'RR', True, True, 0)])      # RR command with P, bit 0x20 = 0
        self.assertGreater(a.t1, time.time() + 4)                           # T1 rests
        self.assertFalse(port._tx_handler())                                # window open: nobody else
        self.assertEqual(port.others, 0)
        self.answer(port, 'MD1AAA:MD2BBB')
        self.clock.now += 1.0                                               # our poll + his answer on air
        self.assertTrue(port._tx_handler())
        self.assertEqual(port.sent[-1], ('MD3CCC', 'RR', True, True, 0))

    def test_poll_with_data_p_in_last(self):
        a = FakeConn('MD1AAA:MD2BBB', data=3)
        port = self.port([a], parm_dama_master=True)
        self.assertTrue(port._tx_handler())
        self.assertEqual([(s[1], s[3]) for s in port.sent], [('I', False), ('I', False), ('I', True)])
        self.assertEqual(port.dama_master_snapshot()['users'][0]['state'], 'gepollt')

    def test_raw_buffer_only_counts_as_data(self):
        """ DEV-AX25 review SOLL 1: data only in the raw buffer -> I frames are built, P in the last """
        a = FakeConn('MD1AAA:MD2BBB')
        a.raw = b'hello'
        port = self.port([a], parm_dama_master=True)
        self.assertTrue(port._tx_handler())
        self.assertEqual(a.built, 1)
        self.assertEqual([(s[1], s[2], s[3]) for s in port.sent], [('I', True, True)])

    def test_real_conn_raw_buffer(self):
        """ the same with the real AX25Conn methods (SimConn of the two station simulation, link up) """
        from tests.test_ax25_l2_two_station_sim import Sim
        with Sim(maxframe=3, paclen=64) as sim:
            self.assertTrue(sim.run_until(lambda: sim.b is not None and sim.a.l3_state_id == 5
                                          and sim.b.l3_state_id == 5))
            conn = sim.a
            conn.tx_buf_ctl, conn.tx_buf_2send = [], []
            conn.tx_raw += bytes(range(150))                    # 3 I frames at PacLen 64
            port = self.port([conn], parm_dama_master=True)
            self.assertTrue(port._tx_handler())
        self.assertEqual([(s[1], s[3]) for s in port.sent], [('I', False), ('I', False), ('I', True)])
        self.assertTrue(port.sent[-1][2])                       # command
        self.assertEqual({s[4] for s in port.sent}, {0})        # DAMA bit in every frame

    def test_burst_after_final_waits(self):
        """ DEV-AX25 review answer 2: RR F, then more I frames of the user: the next poll only after
            dama_tout_s of silence after the burst """
        a, b = FakeConn('MD1AAA:MD2BBB'), FakeConn('MD1AAA:MD3CCC')
        port = self.port([a, b], parm_dama_master=True, parm_dama_tout_s=1.0)
        port._tx_handler()
        self.assertEqual(port.sent[-1][0], 'MD2BBB')
        self.answer(port, 'MD1AAA:MD2BBB')                      # RR F
        for _ in range(3):                                      # his I frames after the final
            self.clock.now += 0.5
            port._dama_m_rx(_frame(0x00, to='MD1AAA', src='MD2BBB', payload=b'x' * 10))
        self.clock.now += 0.6
        port._tx_handler()
        self.assertEqual(len(port.sent), 1)                     # 0.6 s silence: wait
        self.clock.now += 0.5
        port._tx_handler()
        self.assertEqual(port.sent[-1][0], 'MD3CCC')

    def test_digi_link_polled_not_marked(self):
        """ DEV-AX25 review 3b: digi links (caller as source) are polled without the DAMA bit; a remote
            link with our own call as digi call keeps it """
        a = FakeConn('MD1AAA:MD2BBB')
        a.is_digi, a.digi_call, a.my_call_str = True, 'MD5DIG-1', 'MD1AAA'
        port = self.port([a], parm_dama_master=True)
        port._tx_handler()
        self.assertEqual(port.sent, [('MD2BBB', 'RR', True, True, 0x20)])
        from ax25.ax25_ports.dama_master import _dama_m_marks
        self.assertTrue(_dama_m_marks(SimpleNamespace(is_digi=False, digi_call='MD5DIG-1', my_call_str='MD5DIG-1')))
        self.assertFalse(_dama_m_marks(SimpleNamespace(is_digi=False, digi_call='MD5DIG-1', my_call_str='MD1AAA')))
        self.assertTrue(_dama_m_marks(SimpleNamespace(is_digi=False, digi_call='', my_call_str='MD5DIG')))

    def test_no_eax_on_master_port(self):
        """ DEV-AX25 review SOLL 2 (variant A): modulo 128 would clear both bits ('00') - no EAX links """
        from ax25.ax25_l3.eax_config import normalize_eax_cfg
        self.assertEqual(normalize_eax_cfg({'parm_dama_master': True})['parm_eax_mode'], 'off')
        self.assertEqual(normalize_eax_cfg({'parm_dama_master': True, 'parm_eax_mode': 'only'})['parm_eax_mode'],
                         'off')
        self.assertEqual(normalize_eax_cfg({'parm_dama_master': True,
                                            'parm_dama_slave_mode': 'fixed'})['parm_eax_mode'], 'accept')
        self.assertEqual(normalize_eax_cfg({'parm_dama_master': False})['parm_eax_mode'], 'accept')
        self.assertEqual(normalize_eax_cfg({})['parm_eax_mode'], 'accept')

    def test_others_held_link_setup_goes(self):
        a, b = FakeConn('MD1AAA:MD2BBB'), FakeConn('MD1AAA:MD3CCC', state=2)
        b.tx_buf_ctl = [_frame(0x3F, to='MD3CCC')]                          # SABM by CSMA
        port = self.port([a, b], parm_dama_master=True)
        port._tx_handler()
        port._tx_handler()
        self.assertIn(('MD3CCC', 'SABM', True, True, 0), port.sent)

    def test_n2_drop(self):
        a = FakeConn('MD1AAA:MD2BBB')
        port = self.port([a], parm_dama_master=True, parm_dama_n2=2)
        for _ in range(6):
            port._tx_handler()
            self.clock.now += 3
            a.tx_buf_ctl = []
        self.assertEqual(a.disco, 1)

    def test_pause_lets_ui_go(self):
        a = FakeConn('MD1AAA:MD2BBB', data=1)
        port = self.port([a], parm_dama_master=True, parm_dama_pause_every_s=10)
        port._tx_handler()
        self.assertEqual(port.others, 0)
        self.answer(port, 'MD1AAA:MD2BBB')
        self.clock.now += 11
        port._tx_handler()                                                  # pause instead of the next poll
        self.assertEqual(port.others, 1)

    def test_poppt_slave_follows_poppt_master(self):
        """ end to end: the master port's encoded frames go into the slave hooks of P7 """
        from tests.test_ax25_dama_slave import FakePort as SlavePort
        a = FakeConn('MD1AAA:MD2BBB')
        port = self.port([a], parm_dama_master=True)
        air = []
        port.tx = lambda frame: air.append(bytes(frame.data_bytes))
        slave = SlavePort(parm_dama_slave_mode='fixed', parm_dama_masters=['MD1AAA'])
        slave._dama.own_calls = {'MD2BBB'}
        polls = []
        for _ in range(4):
            port._tx_handler()
            heard = AX25Frame()
            heard.decode_ax25frame(air[-1])
            slave._dama_rx(heard)
            polls.append(slave._dama_others_may_send())
            self.answer(port, 'MD1AAA:MD2BBB')
            self.clock.now += 3
        self.assertEqual(slave._dama_master(), 'MD1AAA')
        self.assertEqual(polls[-1], True)                       # the poll opened the slave's window
        self.assertEqual(len(air), 4)

    def test_repeated_errors_logged_once(self):
        """ DEV-Logs D1 (R26): an exception that comes every port round is logged throttled, not each time """
        class StepBroken(Exception):
            pass

        def broken(*_a, **_kw):
            raise StepBroken('x')
        port = self.port([FakeConn('MD1AAA:MD2BBB')], parm_dama_master=True)
        port._dama_m.next_step = broken
        port._dama_m.heard = broken
        with self.assertLogs('ax25.ax25_ports.dama_master', 'WARNING') as logs:
            for _ in range(20):
                port._tx_handler()
                port._dama_m_rx(_frame(0x11, to='MD1AAA', src='MD2BBB', cmd=False))
        self.assertEqual(len([r for r in logs.output if 'DAMA master step' in r]), 1)
        self.assertEqual(len([r for r in logs.output if 'DAMA master RX' in r]), 1)

    def test_port_group_blocked(self):
        port = self.port([FakeConn('MD1AAA:MD2BBB', data=1)], parm_dama_master=True)
        port.port_group = object()
        self.assertTrue(port._tx_handler())
        self.assertEqual(port.sent[0][4], 0x20)                             # plain CSMA, bit untouched
        self.assertEqual(port.dama_master_snapshot()['blocked'], 'port group (not checked yet)')



class TestTxFeedback(unittest.TestCase):
    """ real end of our transmission (6PACK TX counter, P10) instead of the airtime estimate """

    def master(self, feedback=True):
        self.clock = Clock()
        self.clock.now = 100.0
        m = DamaMaster(dict(dama_tout_s=1.0, dama_pause_every_s=0), clock=self.clock)
        m.tx_feedback = feedback
        m.add_link('MD1AAA:MD2BBB', 'MD2BBB')
        m.add_link('MD1AAA:MD3CCC', 'MD3CCC')
        step = m.next_step()
        self.assertEqual(step[:2], ('poll', 'MD1AAA:MD2BBB'))
        return m

    def at(self, m, t):
        self.clock.now = t
        m.next_step()
        return m.current

    def test_late_tx_end(self):
        """ the TNC sends later than estimated (busy channel, persistence): no timeout while it is on air """
        m = self.master()
        m.polled('MD1AAA:MD2BBB', airtime_s=0.5)
        self.assertEqual(self.at(m, 101.6), 'MD1AAA:MD2BBB')       # estimate + tout over, still sending
        self.clock.now = 102.0
        m.tx_done()
        self.assertEqual(self.at(m, 102.9), 'MD1AAA:MD2BBB')
        self.assertIsNone(self.at(m, 103.1))                       # tout after the real end
        self.assertEqual(m.snapshot()['tx_end_err_s'], dict(last=1.5, avg=1.5, n=1))

    def test_early_tx_end(self):
        m = self.master()
        m.polled('MD1AAA:MD2BBB', airtime_s=2.0)
        self.clock.now = 100.3
        m.tx_done()
        self.assertIsNone(self.at(m, 101.4))                       # not 103.0 as estimated

    def test_never_reported_grace(self):
        from ax25.ax25_ports.dama_master import DAMA_TX_DONE_GRACE_S
        m = self.master()
        m.polled('MD1AAA:MD2BBB', airtime_s=0.5)
        self.assertEqual(self.at(m, 101.5 + DAMA_TX_DONE_GRACE_S - 0.1), 'MD1AAA:MD2BBB')
        self.assertIsNone(self.at(m, 101.5 + DAMA_TX_DONE_GRACE_S + 0.1))

    def test_without_feedback_unchanged(self):
        m = self.master(feedback=False)
        m.polled('MD1AAA:MD2BBB', airtime_s=0.5)
        self.clock.now = 100.2
        m.tx_done()                                                # ignored: the estimate counts
        self.assertEqual(self.at(m, 101.4), 'MD1AAA:MD2BBB')
        self.assertIsNone(self.at(m, 101.6))
        self.assertEqual(m.snapshot()['tx_end_err_s']['n'], 0)

    def test_heard_during_own_tx_kept(self):
        """ someone else heard while we were sending (collision): his silence timer stays """
        m = self.master()
        m.polled('MD1AAA:MD2BBB', airtime_s=0.5)
        self.clock.now = 100.4
        m.heard()
        self.clock.now = 100.5
        m.tx_done()
        self.assertGreaterEqual(m._busy_until, 101.4)


class TestSixPackTxDone(unittest.TestCase):
    """ SixPackSerial: TX counter of the TNC -> DamaMaster.tx_done (only when nothing of ours is left) """

    def port(self, **cfg):
        from ax25.ax25_ports.ax25Port_6PACK import SixPackSerial
        port = SixPackSerial.__new__(SixPackSerial)
        # persistence 255: channel access at once. The link draws p-persistence from random.Random();
        # with the default 80 poll() sends only in ~32 % of the runs (flaky test, R26)
        port._port_cfg = dict(cfg, parm_dama_pause_every_s=0, parm_kiss_Pers=255, parm_kiss_Slot=0)
        port.port_id = 0
        port.tnc_channel = 0
        port._init_sixpack()
        self.assertEqual(port.sixpack.persist, 255)
        port._dama_init(own_calls=())
        port._dama_master_init()
        port.sixpack.start()
        port.sixpack.rx_bytes(b'\xe9')                        # ring of one TNC
        return port

    def test_feedback_on_6pack_only(self):
        port = self.port(parm_dama_master=True)
        self.assertTrue(port._dama_m.tx_feedback)
        self.assertTrue(port.dama_master_snapshot()['tx_feedback'])
        kiss = TestMasterPortHook('test_cfg').port(parm_dama_master=True)
        self.assertFalse(kiss._dama_m.tx_feedback)

    def test_tx_counter_reaches_master(self):
        port = self.port(parm_dama_master=True)
        m = port._dama_m
        m.add_link('MD1AAA:MD2BBB', 'MD2BBB')
        m.next_step()
        m.polled('MD1AAA:MD2BBB', airtime_s=0.5)
        frame = _frame(0x11)
        frame.encode_ax25frame()
        port.sixpack.queue_tx(bytes(frame.data_bytes))
        port.sixpack.queue_tx(bytes(frame.data_bytes))
        self.assertTrue(port.sixpack.poll().startswith(b'\xa0'))
        self.assertEqual(port.sixpack.ch[0].tx_pending, 2)
        port.sixpack.rx_bytes(b'\xa0')                        # first frame on air: one still pending
        self.assertTrue(m._tx_wait)
        port.sixpack.rx_bytes(b'\xa0')                        # last one: the real end
        self.assertFalse(m._tx_wait)
        self.assertEqual(m.snapshot()['tx_end_err_s']['n'], 1)

    def test_other_channel_and_master_off(self):
        port = self.port(parm_dama_master=True)
        port._dama_m._tx_wait = True
        port._sixpack_tx_done(3)
        self.assertTrue(port._dama_m._tx_wait)
        off = self.port()
        self.assertIsNone(off._dama_m)
        off._sixpack_tx_done(0)                               # no master: nothing happens


if __name__ == '__main__':
    unittest.main()
