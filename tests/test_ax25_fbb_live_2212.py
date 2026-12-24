"""
Live capture 22.12. (DEV-Koordination, anonymised: AGENTS/testdaten/fbb_fwd_live_anon_2212.json; the capture is not in
the repo, the excerpts here are minimal, calls as anonymised there). FBB forward between PoPT stations over a digi.
PoPT (the real state machine, virtual clock) in the place of the captured stations:
* F1 (axip, t~4308): MD1AAA repeated its SID I frame after 0.4 s and 0.8 s; the peer acknowledged after 1.84 s (REJ
  N(R) 1, an answer to the copy). R41: T1 never below the port's parm_T1_min (factory 3 s) on every port type (before:
  only AXIP, 1.5 s; a fast KISS port 0.15 s), and T1 expiry polls (RR P, timer recovery, AX.25 2.2) instead of
  sending the I frames again.
* F2 (axip, t~14956): after the peer's 'FF' MD1AAA sent DISC every 0.4 s; N2 used up within 4 s. The DISC repeat runs
  on the same T1. A DISC while own I frames are open: UA at once in every connected state (R40 did it already).
* F3 (radio, MD1CCC <-> a WinBox over two digis at 1200 Bd): the WinBox acknowledges only on a poll; each repeated I
  frame got a REJ with an N(R) that showed everything had arrived. R41: the poll costs one RR, no copy, no REJ.
* UA with F = P (AX.25 2.2; before always F = 1).
"""
import logging
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order)
from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_l3 import ax25Connection, ax25_L3_StateTab, ax25RTT
from tests.test_ax25_l2_two_station_sim import Clock, SimConn

TICK = 0.05
ME, PEER = 'MD1AAA', 'MD1BBB'


# R53 fix (AX25_PEER_RESET.md 2a): these tests reset the link by SABM right after the connect, with the
# clock standing; a real peer reset comes later than PEER_SABM_REPEAT_S. The repeat rule is off here
# (tested in test_ax25_peer_reset_r53).
_SABM_REPEAT_OFF = mock.patch.object(ax25Connection, 'PEER_SABM_REPEAT_S', 0.0)


def setUpModule():
    logging.disable(logging.CRITICAL)
    _SABM_REPEAT_OFF.start()


def tearDownModule():
    _SABM_REPEAT_OFF.stop()
    logging.disable(logging.NOTSET)


def _frame(kind, nr=0, ns=0, pf=False, cmd=False, data=b''):
    f = AX25Frame(dict(from_call_str=PEER, to_call_str=ME, via_calls=[]))
    getattr(f.ctl_byte, kind + 'cByte')()
    f.ctl_byte.pf, f.ctl_byte.cmd = pf, cmd
    if kind in ('RR', 'REJ', 'I', 'RNR'):
        f.ctl_byte.nr = nr
    if kind == 'I':
        f.ctl_byte.ns = ns
        f.pid_byte.text()
        f.payload = bytearray(data)
    f.encode_ax25frame()
    back = AX25Frame()
    back.decode_ax25frame(bytes(f.data_bytes))
    return back


class _Link:
    """ one PoPT link, incoming (the peer sent SABM at t 0), what it sends: (t, flag, ns, nr, pf, cmd, octets) """

    def __init__(self, port_typ='KISSTCP', baud=115200, vias=1, txd=0, tail=0, paclen=128, **port_cfg):
        self.clock = Clock()
        self.t0 = self.clock.now
        self._patches = [mock.patch.object(m, 'time', SimpleNamespace(time=self.clock.time))
                         for m in (ax25Connection, ax25_L3_StateTab, ax25RTT)]
        for p in self._patches:
            p.start()
        c = SimConn(ME, PEER, incoming=True, baud=baud, paclen=paclen)
        c.own_port = SimpleNamespace(port_id=0, port_typ=port_typ)
        c.via_calls = [f'MD9DG{i}' for i in range(vias)]
        c._parm_Kiss_TXD, c._parm_Kiss_Tail = txd, tail
        c._port_cfg['parm_T1_jitter'] = 0      # the replay times T1 exactly (R42 random part: tests/test_ax25_ht1.py)
        c._port_cfg.update(port_cfg)
        c.calc_irtt()
        c.set_T1()
        c.set_T3()
        self.c = c
        self.out = []
        self.peer = None            # stand-in: peer(link, sent frame) after each sent frame

    def stop(self):
        for p in self._patches:
            p.stop()

    def now(self):
        return round(self.clock.now - self.t0, 2)

    def _flush(self):
        c = self.c
        if c.closed or self.clock.now < c.t2:
            return
        frames = list(c.tx_buf_ctl) + list(c.tx_buf_2send)
        c.tx_buf_ctl, c.tx_buf_2send = [], []
        c.REJ_is_set = False
        for f in frames:
            f.encode_ax25frame()
            b = AX25Frame()
            b.decode_ax25frame(bytes(f.data_bytes))
            k = b.ctl_byte
            sent = (self.now(), k.flag, k.ns if k.flag == 'I' else None,
                    k.nr if k.flag in ('I', 'RR', 'RNR', 'REJ') else None, bool(k.pf), bool(k.cmd),
                    len(f.data_bytes))
            self.out.append(sent)
            if self.peer is not None:
                self.peer(self, sent)

    def run(self, until, events=()):
        """ cron and port TX every tick; events: [(t, frame)] from the peer, in time order """
        events = sorted(events, key=lambda e: e[0])
        while self.clock.now < self.t0 + until:
            while events and self.clock.now >= self.t0 + events[0][0]:
                self.c.handle_rx(events.pop(0)[1])
                self._flush()
            if not self.c.closed:
                self.c.exec_cron()
                self._flush()
            self.clock.now += TICK

    def sent(self, flag):
        return [o for o in self.out if o[1] == flag]

    def connect_and_send(self, nbytes):
        self.run(0.01, [(0, _frame('SABM', pf=True, cmd=True))])
        self.c.tx_raw += b'x' * nbytes


class TestF1T1Floor(unittest.TestCase):
    """ t~4308: SID (45 octets) right after the UA, the peer's answer 2.06 s after its SABM """

    def _replay(self, **link_kw):
        link = _Link(**link_kw)
        self.addCleanup(link.stop)
        link.connect_and_send(45)
        link.run(6, [(2.06, _frame('REJ', nr=1))])
        return link

    def test_fast_kiss_port_no_copy(self):
        link = self._replay(port_typ='KISSTCP', baud=115200)
        self.assertEqual([o[2] for o in link.sent('I')], [0])           # sent once, no copy before the answer
        self.assertEqual(link.sent('RR'), [])

    def test_axip_no_copy(self):
        link = self._replay(port_typ='AXIP', baud=115200)
        self.assertEqual(len(link.sent('I')), 1)

    def test_floor_on_every_port_type(self):
        for typ in ('KISSTCP', 'KISSSER', 'AXIP', 'AX25KERNEL', '6PACK', 'AGWPE-TCP', ''):
            with self.subTest(typ=typ):
                link = _Link(port_typ=typ, baud=1000000)
                self.addCleanup(link.stop)
                self.assertGreaterEqual(round(link.c.t1 - link.clock.now, 3), 3.0)

    def test_parameter_and_limits(self):
        for value, floor in ((1000, 1.0), (8000, 8.0), (100, 0.5), (99999, 30.0), ('x', 3.0), (None, 3.0)):
            with self.subTest(value=value):
                link = _Link(parm_T1_min=value)
                self.addCleanup(link.stop)
                self.assertAlmostEqual(link.c.t1 - link.clock.now, floor, places=3)
                self.assertAlmostEqual(ax25Connection.t1_min_s({'parm_T1_min': value}), floor)

    def test_factory_value_and_schema(self):
        from cfg import cfg_schema
        from cfg.default_config import getNew_port_cfg
        self.assertEqual(getNew_port_cfg()['parm_T1_min'], 3000)
        entry = cfg_schema.find('port_cfgs.0.parm_T1_min')
        self.assertEqual((entry['type'], entry['remote'], entry['range']), ('int', False, (500, 30000)))

    def test_slow_link_keeps_its_longer_t1(self):
        link = _Link(port_typ='KISSSER', baud=1200, vias=2, txd=35, tail=15)
        self.addCleanup(link.stop)
        self.assertGreater(link.c.t1 - link.clock.now, 20)          # 3 x IRTT of 1200 Bd over two digis

    def test_backoff_grows_from_the_floor(self):
        link = _Link()
        self.addCleanup(link.stop)
        gaps = []
        for n2 in range(0, 8):
            link.c.n2 = n2
            link.c.set_T1()
            gaps.append(round(link.c.t1 - link.clock.now, 3))
        self.assertEqual(gaps[:4], [3.0] * 4)
        self.assertEqual(gaps[4:], [3.0 * (n2 + 4) / 3 for n2 in range(4, 8)])

    def test_xid_announces_the_floor(self):
        from ax25.ax25_l2.ax25_xid import decode_xid_info
        link = _Link()
        self.addCleanup(link.stop)
        self.assertEqual(decode_xid_info(link.c._xid_info()).get('t1_ms'), 3000)


class TestPollInsteadOfCopies(unittest.TestCase):
    """ T1 expiry with frames outstanding: RR P (command), S7; again from N(R) of the F response only """

    def _three_out(self, **kw):
        link = _Link(**kw)
        self.addCleanup(link.stop)
        link.connect_and_send(360)
        link.run(0.1)
        self.assertEqual([o[2] for o in link.sent('I')], [0, 1, 2])
        return link

    def test_poll_then_nothing_again_when_all_arrived(self):
        link = self._three_out()
        link.run(3.2)
        self.assertEqual(len(link.sent('I')), 3)                     # no copy
        poll = link.sent('RR')
        self.assertEqual(len(poll), 1)
        self.assertEqual(poll[0][3:6], (0, True, True))             # RR N(R) 0, P, command
        self.assertEqual(link.c.l3_state_id, 7)
        link.run(3.5, [(3.3, _frame('RR', nr=3, pf=True))])          # final: all three arrived
        self.assertEqual(len(link.sent('I')), 3)
        self.assertEqual(link.c.l3_state_id, 5)
        self.assertEqual(link.c.tx_buf_unACK, {})

    def test_only_the_missing_frames_again(self):
        link = self._three_out()
        link.run(3.2)
        link.run(3.6, [(3.3, _frame('RR', nr=1, pf=True))])          # final: only frame 0 arrived
        self.assertEqual([o[2] for o in link.sent('I')], [0, 1, 2, 1, 2])
        self.assertEqual(link.c.l3_state_id, 5)

    def test_poll_repeats_until_n2(self):
        link = self._three_out(parm_T1_min=1000)
        link.c.parm_N2 = 4
        link.run(60)
        self.assertEqual(len(link.sent('I')), 3)
        self.assertEqual(len(link.sent('RR')), 4 + 1)         # n2 > N2 ends it, as every retry count of PoPT
        self.assertTrue(all(o[4] and o[5] for o in link.sent('RR')))

    def test_busy_polls_with_rnr(self):
        link = self._three_out()
        link.c.is_RNR = True
        link.c.change_l3_state(8)
        link.run(3.2)
        self.assertEqual(len(link.sent('RR')), 0)
        self.assertEqual(len(link.sent('I')), 3)
        self.assertEqual([o[4:6] for o in link.sent('RNR')], [(True, True)])
        self.assertEqual(link.c.l3_state_id, 11)

    def test_rej_repeats_from_nr(self):
        """ a REJ repeats every open frame from its N(R) at once, T1 plays no part (slow port, long T1). R41b (AX-S4):
            go back N; R40/R41 repeated only the frame N(R) """
        link = self._three_out(port_typ='KISSSER', baud=9600, txd=35, tail=15)
        link.run(0.5, [(0.2, _frame('REJ', nr=1))])
        self.assertEqual([o[2] for o in link.sent('I')], [0, 1, 2, 1, 2])


class TestF3RadioWinBox(unittest.TestCase):
    """ MD1CCC (1200 Bd, two digis) to a peer that acknowledges only on a poll (2.5 s later, as captured) and answers a
        copy of an I frame it has with REJ N(R) = V(R). Nine I frames of 120 octets. """

    def test_fewer_octets_and_no_rej(self):
        link = _Link(port_typ='KISSSER', baud=1200, vias=2, txd=35, tail=15, paclen=120)
        self.addCleanup(link.stop)
        link.connect_and_send(0)
        link.c.parm_MaxFrame = 3
        link.c.parm_MaxFrameAuto = False
        link.c.tx_raw += b'x' * (9 * 120)
        peer = dict(vr=0, due=[], rej=0)

        def winbox(lk, sent):
            t, flag, ns, _nr, pf, cmd, _n = sent
            if flag == 'I':
                if ns == peer['vr']:
                    peer['vr'] = (peer['vr'] + 1) % 8
                else:
                    peer['rej'] += 1
                    peer['due'].append((t + 4.0, _frame('REJ', nr=peer['vr'])))
            elif flag == 'RR' and pf and cmd:
                peer['due'].append((t + 2.5, _frame('RR', nr=peer['vr'], pf=True)))

        link.peer = winbox
        while link.now() < 600 and (link.c.tx_raw or link.c.tx_buf_unACK):
            due = [e for e in peer['due'] if e[0] <= link.now() + TICK]
            peer['due'] = [e for e in peer['due'] if e[0] > link.now() + TICK]
            link.run(link.now() + TICK, [(link.now(), f) for _t, f in due])
        self.assertFalse(link.c.tx_raw or link.c.tx_buf_unACK)
        self.assertEqual(peer['rej'], 0)
        self.assertEqual(len(link.sent('I')), 9)                    # every frame once
        octets = sum(o[6] for o in link.out if o[1] != 'UA')
        self.assertLessEqual(octets, 9 * (120 + 30) + 3 * 29)       # nine I frames and three polls (header 30 octets)


class TestF2Disc(unittest.TestCase):
    def test_disc_repeat_not_below_the_floor(self):
        link = _Link(port_typ='KISSTCP', baud=115200)
        self.addCleanup(link.stop)
        link.connect_and_send(0)
        link.run(0.2, [(0.1, _frame('I', ns=0, nr=0, data=b'FF\r'))])
        link.c.conn_disco()
        link.run(20)
        t = [o[0] for o in link.sent('DISC')]
        self.assertGreater(len(t), 2)
        self.assertGreaterEqual(min(b - a for a, b in zip(t, t[1:])), 3.0 - TICK)

    def test_disc_with_open_frames_ua_at_once(self):
        """ Gegenprobe (R40 did it already): our 'FF' unacknowledged, the peer's DISC: UA, disconnected """
        for state in range(5, 17):
            for pf in (True, False):
                with self.subTest(state=state, pf=pf):
                    link = _Link()
                    link.connect_and_send(3)
                    link.run(0.1)
                    self.assertEqual(len(link.sent('I')), 1)
                    link.c.change_l3_state(state)
                    link.out = []
                    link.run(0.2, [(0.15, _frame('DISC', pf=pf, cmd=True))])
                    link.stop()
                    self.assertEqual([o[1] for o in link.out], ['UA'])
                    self.assertLessEqual(link.c.l3_state_id, 1)         # disconnected (S1, then cleaned up)


class TestUaFinalIsPoll(unittest.TestCase):
    def _answer(self, kind, pf, state=None):
        link = _Link()
        self.addCleanup(link.stop)
        if state:
            link.c.change_l3_state(state)
        link.run(0.1, [(0.0, _frame(kind, pf=pf, cmd=True))])
        return [(o[1], o[4]) for o in link.out]

    def test_ua_f_equals_p(self):
        self.assertEqual(self._answer('SABM', True), [('UA', True)])
        self.assertEqual(self._answer('SABM', False), [('UA', False)])
        self.assertEqual(self._answer('DISC', False, state=5), [('UA', False)])
        self.assertEqual(self._answer('DISC', True, state=5), [('UA', True)])
        self.assertEqual(self._answer('SABM', False, state=5), [('UA', False)])     # link reset by the peer

    def test_monitor_text_shows_the_f_bit(self):
        """ monitor and log show the F bit that goes out (Plan-Protokoll R41 SOLL: 'UA+' with F = 0 before) """
        link = _Link()
        self.addCleanup(link.stop)
        link.c.send_UA(False)
        link.c.send_UA(True)
        self.assertEqual([f.ctl_byte.mon_str for f in link.c.tx_buf_ctl], ['UA-', 'UA+'])
        link.c.send_XID(cmd=True, pf=False)
        self.assertNotIn('UA', link.c.tx_buf_2send[-1].ctl_byte.mon_str)


if __name__ == '__main__':
    unittest.main()
