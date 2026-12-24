"""
Two-station simulation of the AX.25 link layer: two real AX25Conn objects (state machine, N(S)/N(R),
unACK buffer, T1/T2/T3, REJ, RNR) talk over a simulated radio channel with a virtual clock.
Frames are really encoded and decoded (ax25dec_enc). No PoPT core, no threads, no GUI.

SimConn only replaces what is outside layer 2: construction (config, user DB, CLI, PRP), the
application side of received data, and the lifecycle hooks of the connection manager.

The tests pin today's behaviour (characterization, ai-dev 2.127.24), including the number of frames
on the channel. A later change of the L2 behaviour (round X4, findings L1-L11 of
DEV-AX25/berichte/BERICHT_AX25_ANALYSE.md) changes these numbers on purpose and says so.
"""
import logging
import unittest
from collections import deque
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: import order (circular imports in PoPT)
from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_l3 import ax25Connection, ax25_L3_StateTab, ax25RTT
from ax25.ax25_l3.ax25Connection import AX25Conn
from ax25.ax25_l3.ax25RTT import RTT
from ax25.ax25_l3.ax25_L3_StateTab import S1Frei, S2Aufbau
from fnc.ax25_fnc import reverse_uid

TICK = 0.1          # virtual seconds per simulation step
DELAY_TICKS = 2     # channel delay (air time) in steps


class Clock:
    def __init__(self):
        self.now = 1000.0

    def time(self):
        return self.now


class SimConn(AX25Conn):
    """ AX25Conn without PoPT core: only the layer 2 attributes of AX25Conn.__init__ """

    def __init__(self, my_call, to_call, incoming, paclen=128, maxframe=3, n2=20, baud=1200):
        self.own_port = SimpleNamespace(port_id=0)
        self.port_id = 0
        self._port_cfg = {'parm_T2_auto': True, 'parm_PortTyp': 'KISSSER'}   # a radio port (R50-T2-2)
        self.port_name = 'SIM'
        self.parm_PacLen = paclen
        self.parm_MaxFrame = maxframe
        self.parm_MaxFrameAuto = True
        self._parm_TXD = 400
        self._parm_Kiss_TXD = 35
        self._parm_Kiss_Tail = 15
        self._parm_T2 = 2888
        self._parm_T3 = 180
        self.parm_N2 = n2
        self._parm_baud = baud
        self.axip_add = ('', 0)
        self._incoming_conn = incoming
        self.uid = f'{my_call}:{to_call}' if not incoming else f'{to_call}:{my_call}'
        self.to_call_str_add = self.to_call_str = to_call
        self.my_call_str_add = self.my_call_str = self.my_call = my_call
        self.via_calls = []
        self.digi_call = ''
        self.tx_buf_ctl = []
        self.tx_buf_2send = []
        self.tx_buf_unACK = {}
        self._tx_buf_l3 = deque()
        self._rx_pid = 0xF0
        self.l3_link = None
        self.l2_end_reason = ''
        self.is_link = False
        self.is_link_remote = False
        self.LINK_Connection = None
        self.vs = self.vr = 0
        self._nr = self._ns = -1
        self._frame_payload = bytearray()
        self.t1 = self.t2 = self.t3 = 0
        self.n2 = 0
        self._await_disco = False
        self.REJ_is_set = False
        self.is_RNR = False
        self._MaxFrameCFG = 0
        self._autoMaxFrameScore = 0
        self._is_resented = False
        self.IRTT = 0
        self.calc_irtt()
        self.RTT_Timer = RTT(self)
        self.tx_byte_count = self.rx_byte_count = self.tx_pack_count = self.rx_pack_count = 0
        self.ft_obj = None
        self.bbs_connection = None
        # simulation side
        self.tx_raw = bytearray()       # application data to send
        self.rx_data = bytearray()      # application data received
        self.events = []
        self.closed = False
        self._is_tx_buffer = lambda: bool(self.tx_raw) or bool(self._tx_buf_l3)
        self._l3_state_exec = S1Frei(self) if incoming else S2Aufbau(self)

    # --- application side
    def _process_recv_data(self, data: bytearray):
        self.rx_byte_count += len(data)
        self.rx_pack_count += 1
        self.rx_data += data

    def _get_payload_fm_tx_buffer(self):
        data = bytes(self.tx_raw[:self.parm_PacLen])
        del self.tx_raw[:self.parm_PacLen]
        return data

    def _app_cron(self):
        return True

    def clear_tx_buff(self):
        self.tx_raw.clear()

    # --- lifecycle hooks of the connection manager / GUI
    def _event(self, name):
        self.events.append(name)

    def insert_new_connection(self):
        self._event('insert')

    def accept_connection(self):
        self._event('accept')

    def exec_cli(self, inp=b''):
        return False

    def send_sys_Msg_to_gui(self, data: str):
        self._event(f'sys:{data.strip()}')

    def send_to_link(self, inp: b''):
        pass

    def end_connection(self, reconn=True):
        self._event('end')
        self.set_T1()
        self.vr = self.vs = 0

    def conn_cleanup(self):
        self._event('cleanup')
        self.closed = True

    def handle_N2_fail(self):
        self.l2_end_reason = 'failed'
        self._event('n2_fail')
        self.send_DISC_ctlBuf()

    def _bbsFwd_disc(self):
        return False


class Channel:
    """ Both directions of the radio channel. drop(src, frame_conf, n) -> True drops the frame """

    def __init__(self, drop=None):
        self.drop = drop or (lambda src, conf, n: False)
        self.queue = []         # (deliver_tick, dst, raw)
        self.log = []           # (tick, src, monitor string, dropped)
        self.count = {}

    def send(self, tick, src, dst, frame):
        raw = bytes(frame.data_bytes)
        conf = AX25Frame()
        conf.decode_ax25frame(raw)
        conf = conf.get_frame_conf()
        n = self.count.get(src, 0)
        self.count[src] = n + 1
        dropped = bool(self.drop(src, conf, n))
        self.log.append((tick, src, conf['ctl_mon_str'], dropped))
        if not dropped and dst is not None:
            self.queue.append((tick + DELAY_TICKS, dst, raw))

    def due(self, tick):
        now = [q for q in self.queue if q[0] <= tick]
        self.queue = [q for q in self.queue if q[0] > tick]
        return now

    def mon(self, src=None):
        return [m for _t, s, m, d in self.log if src is None or s == src]


class Sim:
    def __init__(self, drop=None, with_b=True, renew_b=False, **conn_kw):
        self.clock = Clock()
        self.chan = Channel(drop)
        self.a = SimConn('MD1AAA', 'MD2BBB', incoming=False, **conn_kw)
        self.b = None               # created by the first received frame, like AX25Conn(rx=True)
        self._with_b = with_b
        self._renew_b = renew_b     # like the port: a frame to an ended link object makes a new one (S1)
        self._conn_kw = conn_kw
        self.tick = 0
        self.rx_hook = None         # rx_hook(dst_name, frame, raw) -> False drops the frame before L2 (e.g. AXIP port)
        self._patches = [mock.patch.object(m, 'time', SimpleNamespace(time=self.clock.time))
                         for m in (ax25Connection, ax25_L3_StateTab, ax25RTT)]

    def __enter__(self):
        for p in self._patches:
            p.start()
        logging.disable(logging.WARNING)
        return self

    def __exit__(self, *exc):
        for p in self._patches:
            p.stop()
        logging.disable(logging.NOTSET)
        return False

    def _port_tx(self, src, conn, dst):
        """ like AX25Port._tx_connection_buf for one connection """
        if self.clock.now < conn.t2:
            return
        snd_buf = list(conn.tx_buf_ctl) + list(conn.tx_buf_2send)
        if not snd_buf:
            return
        conn.tx_buf_ctl = []
        conn.tx_buf_2send = []
        conn.REJ_is_set = False
        for frame in snd_buf:
            frame.encode_ax25frame()
            self.chan.send(self.tick, src, dst, frame)

    def step(self):
        for dst_name, raw in [(d, r) for _t, d, r in self.chan.due(self.tick)]:
            frame = AX25Frame()
            frame.decode_ax25frame(raw)
            if self.rx_hook is not None and not self.rx_hook(dst_name, frame, raw):
                continue
            if dst_name == 'B' and (self.b is None or (self._renew_b and (self.b.closed or self.b.l3_state_id == 0))):
                if not self._with_b:
                    continue
                # AX25Conn.__init__(rx=True): set_T1(), set_T3(), state S1, handle_rx(first frame)
                self.b = SimConn('MD2BBB', 'MD1AAA', incoming=True, **self._conn_kw)
                self.b.set_T1()
                self.b.set_T3()
                self.b.handle_rx(frame)
                continue
            conn = self.a if dst_name == 'A' else self.b
            if conn is None or conn.closed:
                continue
            conn.handle_rx(frame)
        for name, conn, dst in (('A', self.a, 'B'), ('B', self.b, 'A')):
            if conn is None or conn.closed:
                continue
            conn.exec_cron()
            self._port_tx(name, conn, dst if self._with_b else None)
        self.tick += 1
        self.clock.now += TICK

    def run_until(self, cond, max_ticks=20000):
        while not cond():
            if self.tick >= max_ticks:
                return False
            self.step()
        return True


def _data(n, seed=0):
    return bytes((i * 7 + seed) % 251 for i in range(n))


class TestConnect(unittest.TestCase):
    def test_connect(self):
        with Sim() as sim:
            self.assertTrue(sim.run_until(lambda: sim.b is not None and sim.a.l3_state_id == 5 and sim.b.l3_state_id == 5))
            self.assertEqual(sim.chan.mon(), ['SABM+', 'UA+'])
            self.assertEqual(sim.a.events, ['accept'])
            self.assertEqual(sim.b.events, ['insert', 'accept'])

    def test_no_answer_n2(self):
        """ Nobody answers: SABM is repeated, after N2 the connection fails """
        with Sim(with_b=False, n2=4) as sim:
            self.assertTrue(sim.run_until(lambda: sim.a.closed))
            self.assertEqual(sim.a.l2_end_reason, 'failed')
            mon = sim.chan.mon('A')
            self.assertEqual(mon.count('SABM+'), 4)
            self.assertEqual(mon[-1], 'DISC+')

    def test_busy_dm(self):
        """ DM on SABM: connection ends as 'busy' """
        with Sim() as sim:
            orig = SimConn.handle_rx

            def busy(conn, frame):
                if conn.is_incoming_conn:           # B answers every frame with DM, like a busy station
                    conn._l3_state_exec = SimpleNamespace(cron=lambda: None, stat_index=1)
                    conn.send_DM()
                    return
                orig(conn, frame)
            with mock.patch.object(SimConn, 'handle_rx', busy):
                self.assertTrue(sim.run_until(lambda: sim.a.closed, max_ticks=2000))
            self.assertEqual(sim.a.l2_end_reason, 'busy')
            self.assertEqual(sim.chan.mon('B'), ['DM+'])


class TestDataTransfer(unittest.TestCase):
    def _connect(self, sim):
        self.assertTrue(sim.run_until(lambda: sim.b is not None and sim.a.l3_state_id == 5 and sim.b.l3_state_id == 5))

    def test_bidirectional_clean_channel(self):
        data_a, data_b = _data(2000, 1), _data(700, 2)
        with Sim() as sim:
            self._connect(sim)
            sim.a.tx_raw += data_a
            sim.b.tx_raw += data_b
            done = lambda: (len(sim.b.rx_data) == len(data_a) and len(sim.a.rx_data) == len(data_b)
                            and not sim.a.tx_buf_unACK and not sim.b.tx_buf_unACK)
            self.assertTrue(sim.run_until(done))
            self.assertEqual(bytes(sim.b.rx_data), data_a)
            self.assertEqual(bytes(sim.a.rx_data), data_b)
            self.assertEqual((sim.a.l3_state_id, sim.b.l3_state_id), (5, 5))
            self.assertEqual(sim.a.tx_pack_count, 16)            # 2000 / 128
            self.assertEqual(sim.b.tx_pack_count, 6)
            self.assertNotIn('REJ', ' '.join(sim.chan.mon()))
            self.characterize(sim, 'clean')

    def test_l12_first_data_of_caller_goes_after_ua(self):
        """ L12, R41c (AX.25 2.2): S2 stops T1 with the UA, both sides send their first I frame at once.
        Before the caller waited for T1 of the SABM (3 x IRTT, here 8.8 s at 1200 Bd). """
        with Sim() as sim:
            self._connect(sim)
            sim.a.tx_raw += b'x'
            sim.b.tx_raw += b'y'
            self.assertTrue(sim.run_until(lambda: sim.a.rx_data and sim.b.rx_data))
            first_i = {src: tick for tick, src, mon, _d in reversed(sim.chan.log) if mon.startswith('I')}
            self.assertLess(first_i['B'], 10)
            self.assertLess(first_i['A'], 10)

    def test_rej_repeats_from_nr(self):
        """ L3: after REJ every open frame from its N(R) is repeated at once (go back N, AX.25 2.0 2.4.4.6 / 2.2;
        R41b AX-S4 - before only the rejected frame, the one after it followed after the next RR) """
        lost = []

        def drop(src, conf, n):
            if src == 'A' and conf['ctl_flag'] == 'I' and conf['ctl_ns'] == 1 and not lost:
                lost.append(n)
                return True
            return False
        with Sim(drop=drop) as sim:
            self._connect(sim)
            sim.a.tx_raw += _data(1000, 3)
            self.assertTrue(sim.run_until(lambda: len(sim.b.rx_data) == 1000 and not sim.a.tx_buf_unACK))
            self.assertEqual(sim.chan.mon()[2:10],
                             ['I00-', 'I01-', 'I02-', 'REJ1-', 'I01-', 'I02-', 'RR3-', 'I03-'])

    def test_lost_i_frame_is_repeated(self):
        """ The 2nd I frame of A is lost once: B rejects, A repeats; data arrives complete and in order """
        lost = []

        def drop(src, conf, n):
            if src == 'A' and conf['ctl_flag'] == 'I' and conf['ctl_ns'] == 1 and not lost:
                lost.append(n)
                return True
            return False
        data_a = _data(1000, 3)
        with Sim(drop=drop) as sim:
            self._connect(sim)
            sim.a.tx_raw += data_a
            self.assertTrue(sim.run_until(lambda: len(sim.b.rx_data) == len(data_a) and not sim.a.tx_buf_unACK))
            self.assertEqual(bytes(sim.b.rx_data), data_a)
            self.assertEqual(len(lost), 1)
            self.assertIn('REJ', ' '.join(sim.chan.mon('B')))
            self.characterize(sim, 'lost_i')

    def test_lost_ack_recovered_by_t1(self):
        """ The first RR of B is lost: A waits for T1 and polls/repeats; no data is doubled """
        lost = []

        def drop(src, conf, n):
            if src == 'B' and conf['ctl_flag'] == 'RR' and not lost:
                lost.append(n)
                return True
            return False
        data_a = _data(300, 4)
        with Sim(drop=drop) as sim:
            self._connect(sim)
            sim.a.tx_raw += data_a
            self.assertTrue(sim.run_until(lambda: len(sim.b.rx_data) >= len(data_a) and not sim.a.tx_buf_unACK))
            self.assertEqual(bytes(sim.b.rx_data), data_a)
            self.assertEqual(len(lost), 1)
            self.characterize(sim, 'lost_rr')

    def test_every_7th_frame_lost(self):
        data_a, data_b = _data(3000, 5), _data(1000, 6)
        with Sim(drop=lambda src, conf, n: n % 7 == 6) as sim:
            self._connect(sim)
            sim.a.tx_raw += data_a
            sim.b.tx_raw += data_b
            done = lambda: (len(sim.b.rx_data) == len(data_a) and len(sim.a.rx_data) == len(data_b)
                            and not sim.a.tx_buf_unACK and not sim.b.tx_buf_unACK)
            ok = sim.run_until(done, max_ticks=60000)
            self.characterize(sim, 'loss7')
            self.assertTrue(ok, f'stalled: A {sim.a.l3_state_id} B {sim.b.l3_state_id}, '
                                f'rx {len(sim.b.rx_data)}/{len(data_a)} {len(sim.a.rx_data)}/{len(data_b)}')
            self.assertEqual(bytes(sim.b.rx_data), data_a)
            self.assertEqual(bytes(sim.a.rx_data), data_b)

    # frames on the channel and virtual time of each scenario: ai-dev 2.127.24; lost_rr and loss7 since R41
    # (T1 expiry polls with RR P instead of sending the window again): lost_rr from (7, 3, 196), loss7 from
    # (40, 37, 966) - one poll more per loss, the I frames only once. R50 (T2 with reserve for the peer's keying,
    # 1200 Bd 1.5 -> 2.0 s): the same frames, longer turn-arounds - clean 120 -> 156, lost_i 101 -> 131, loss7 627 -> 693
    EXPECTED = {
        'clean':   (19, 13, 156),     # R41c: first data right after the UA (R41b: 203); R50 T2: 120 -> 156
        'lost_i':  (11, 6, 131),      # R41b: REJ go back N (R41: 11, 8, 222); R41c 184 -> 101; R50 T2: 131
        'lost_rr': (5, 3, 108),       # R41c (R41b: 181); R42 T1 random part (factory 30 %): 98 -> 108
        'loss7':   (44, 32, 693),     # R41b (R41: 44, 41, 967); R41c 758 -> 583; R42 T1 random part: 627; R50 T2: 693
    }

    def characterize(self, sim, name):
        """ Pins the number of frames per side and the ticks; see EXPECTED """
        got = (sim.chan.count.get('A', 0), sim.chan.count.get('B', 0), sim.tick)
        self.assertEqual(got, self.EXPECTED[name], name)


class TestDisconnect(unittest.TestCase):
    def test_disc_from_a(self):
        with Sim() as sim:
            self.assertTrue(sim.run_until(lambda: sim.b is not None and sim.a.l3_state_id == 5 and sim.b.l3_state_id == 5))
            sim.a.conn_disco()
            self.assertTrue(sim.run_until(lambda: sim.a.closed and sim.b.closed, max_ticks=5000))
            self.assertEqual(sim.chan.mon(), ['SABM+', 'UA+', 'DISC+', 'UA+'])
            self.assertEqual(sim.a.events[-2:], ['end', 'cleanup'])
            self.assertEqual(sim.b.events[-2:], ['end', 'cleanup'])

    def test_disc_waits_for_tx_buffer(self):
        """ conn_disco with data still to send: data first, then DISC """
        data_a = _data(500, 7)
        with Sim() as sim:
            self.assertTrue(sim.run_until(lambda: sim.b is not None and sim.a.l3_state_id == 5 and sim.b.l3_state_id == 5))
            sim.a.tx_raw += data_a
            sim.a.conn_disco()
            self.assertTrue(sim.a._await_disco)
            self.assertTrue(sim.run_until(lambda: sim.a.closed and sim.b.closed, max_ticks=5000))
            self.assertEqual(bytes(sim.b.rx_data), data_a)
            self.assertEqual(sim.chan.mon('A')[-1], 'DISC+')

    def test_second_disco_is_hard(self):
        """ 2nd conn_disco in state 4 (ABBAU): DISC to the control buffer, link ends at once """
        with Sim() as sim:
            self.assertTrue(sim.run_until(lambda: sim.b is not None and sim.a.l3_state_id == 5 and sim.b.l3_state_id == 5))
            sim.a.conn_disco()
            self.assertEqual(sim.a.l3_state_id, 4)
            sim.a.conn_disco()
            self.assertEqual(sim.a.l3_state_id, 1)
            self.assertEqual([f.ctl_byte.flag for f in sim.a.tx_buf_ctl], ['DISC'])


if __name__ == '__main__':
    unittest.main()
