"""TW-243 (blind): AX.25 2.2 connection collisions, modulo 128 with big windows, modulo 8 overflow with REJ.

Measure: AX.25 2.2 (1998) - 4.3.3 / 6.3 link setup (SABM and SABME, collision of two setup commands: both answer UA
and enter information transfer with the modulus they agreed on), 4.2.2 / 6.4 sequence numbers modulo 8 and 128
(window k at most 7 resp. 127, N(S) never reused while unacknowledged), 6.4.4 REJ recovery (go back N from N(R)).
Target values said in our own words:
- a collision (SABME/SABME, SABM/SABME) must not leave a half-open link or two sides with a different modulus;
  data then flows both ways complete and in order;
- modulo 128 with k = 32 or 63 uses the window and survives losses without a link reset, FRMR or data loss;
- a receiver on a modulo-128 link takes up to 127 open I frames of the peer (2.2 allows k up to 127);
- modulo 8 with a full window: REJ across the 7 -> 0 overflow repeats from the right N(S).
Real AX25Conn objects (tests/test_ax25_l2_two_station_sim, tests/tw243_ax25_helpers). The product code was only read
to drive the harness (port keys parm_eax_mode / parm_eax_maxframe). Calls MD<n>xxx.
"""
import unittest
from unittest import mock

from ax25.ax25_l3.eax_config import eax_peers_clear
from tests.test_ax25_l2_two_station_sim import Sim, SimConn, _data
from tests.tw243_ax25_helpers import TapLink, raw_frame


def _port(test, axip=False, **cfg):
    """ port type and port keys of every SimConn made while the test runs (A and B) """
    orig = SimConn.__init__

    def init(conn, *a, **k):
        orig(conn, *a, **k)
        conn.own_port.port_typ = 'AXIP' if axip else 'KISS'
        conn._port_cfg.update(cfg)
        conn.calc_irtt()
    patch = mock.patch.object(SimConn, '__init__', init)
    patch.start()
    test.addCleanup(patch.stop)


class CollisionSim(Sim):
    """ both stations call at the same moment: B is an outgoing link too (S2), its SABM(E) crosses A's """

    def __init__(self, b_cfg=None, **kw):
        super().__init__(**kw)
        self.b = SimConn('MD2BBB', 'MD1AAA', incoming=False, **kw)
        self.b._port_cfg.update(b_cfg or {})


def _both_connected(sim):
    return sim.a.l3_state_id == 5 and sim.b is not None and sim.b.l3_state_id == 5


def _exchange(test, sim, n_a=3000, n_b=2000, ticks=200000):
    data_a, data_b = _data(n_a, 11), _data(n_b, 12)
    sim.a.tx_raw += data_a
    sim.b.tx_raw += data_b
    done = lambda: (len(sim.b.rx_data) >= n_a and len(sim.a.rx_data) >= n_b and not sim.a.tx_buf_unACK
                    and not sim.b.tx_buf_unACK)
    ok = sim.run_until(done, max_ticks=sim.tick + ticks)
    test.assertTrue(ok, f'stalled: A {sim.a.l3_state_id} B {sim.b.l3_state_id} rx {len(sim.b.rx_data)}/{n_a} '
                        f'{len(sim.a.rx_data)}/{n_b}')
    test.assertEqual(bytes(sim.b.rx_data), data_a)
    test.assertEqual(bytes(sim.a.rx_data), data_b)


class TestSetupCollision(unittest.TestCase):
    def setUp(self):
        eax_peers_clear()
        self.addCleanup(eax_peers_clear)

    def _collide(self, a_mode, b_mode, axip):
        _port(self, axip=axip)
        sim = CollisionSim(b_cfg={'parm_eax_mode': b_mode}, maxframe=3)
        sim.a._port_cfg['parm_eax_mode'] = a_mode
        with sim:
            sim.step()
            first = sim.chan.mon()
            ok = sim.run_until(lambda: _both_connected(sim), max_ticks=1200)       # 120 s
            self.assertTrue(ok, f'no link: A {sim.a.l3_state_id} B {sim.b.l3_state_id} {sim.chan.mon()[:30]}')
            sim.run_until(lambda: False, max_ticks=sim.tick + 30)
            self.assertTrue(_both_connected(sim), (sim.a.l3_state_id, sim.b.l3_state_id, sim.chan.mon()[:30]))
            self.assertEqual(sim.a.modulo, sim.b.modulo, sim.chan.mon()[:30])
            _exchange(self, sim)
            return sim, first

    def test_sabme_sabme(self):
        """ both call with SABME at once: both answer UA, the link is modulo 128 on both sides """
        for axip in (False, True):
            with self.subTest(axip=axip):
                sim, first = self._collide('try', 'try', axip)
                self.assertEqual(first.count('SABME+'), 2, first)
                self.assertEqual((sim.a.modulo, sim.b.modulo), (128, 128), sim.chan.mon()[:20])

    def test_sabm_sabme(self):
        """ A calls with SABME, B with SABM at once (and the other way round): one link, one modulus """
        for axip in (False, True):
            for a_mode, b_mode in (('try', 'accept'), ('accept', 'try')):
                with self.subTest(axip=axip, a=a_mode, b=b_mode):
                    sim, first = self._collide(a_mode, b_mode, axip)
                    self.assertEqual(sorted(first), ['SABM+', 'SABME+'], first)


class _Window:
    """ max. number of own I frames outstanding (unacknowledged) per step, and the N(S) values reused in flight """

    def __init__(self, sim):
        self.max_a = 0
        orig = sim.step

        def step():
            orig()
            self.max_a = max(self.max_a, len(sim.a.tx_buf_unACK))
        sim.step = step


class TestMod128BigWindow(unittest.TestCase):
    def setUp(self):
        eax_peers_clear()
        self.addCleanup(eax_peers_clear)

    def _run(self, k, drop=None, frames=400):
        _port(self, axip=True, parm_eax_maxframe=k)
        sim = Sim(drop=drop, maxframe=7)
        sim.a._port_cfg['parm_eax_mode'] = 'try'
        with sim:
            self.assertTrue(sim.run_until(lambda: _both_connected(sim), max_ticks=600))
            self.assertEqual((sim.a.modulo, sim.b.modulo), (128, 128))
            sim.a.parm_MaxFrameAuto = False
            sim.a.parm_MaxFrame = k
            win = _Window(sim)
            n_setup = len(sim.chan.log)
            data = _data(128 * frames, 13)
            sim.a.tx_raw += data
            ok = sim.run_until(lambda: len(sim.b.rx_data) >= len(data) and not sim.a.tx_buf_unACK, max_ticks=400000)
            self.assertTrue(ok, f'stalled at {len(sim.b.rx_data)}/{len(data)}, A {sim.a.l3_state_id} '
                                f'B {sim.b.l3_state_id}')
            self.assertEqual(bytes(sim.b.rx_data), data)
            sim.run_until(lambda: (sim.a.l3_state_id, sim.b.l3_state_id) == (5, 5), max_ticks=sim.tick + 1200)
            later = [m for _t, _s, m, _d in sim.chan.log[n_setup:]]
            for bad in ('SABM', 'SABME', 'FRMR', 'DM', 'DISC'):
                self.assertFalse([m for m in later if m.startswith(bad)], f'{bad} during transfer')
            self.assertEqual((sim.a.l3_state_id, sim.b.l3_state_id), (5, 5))
            self.assertLessEqual(win.max_a, k)
            return win, sim

    def test_window_32_and_63_used(self):
        for k in (32, 63):
            with self.subTest(k=k):
                win, _sim = self._run(k)
                self.assertEqual(win.max_a, k)

    def test_window_with_scattered_losses(self):
        for k in (32, 63):
            with self.subTest(k=k):
                self._run(k, drop=lambda src, conf, n: n > 3 and (n % 11 == 0 if src == 'A' else n % 5 == 0))

    def test_window_63_with_burst_loss(self):
        """ 20 I frames of one window lost in a row, later the acknowledgement of the repetition once """
        seen = {'A': 0}

        def drop(src, conf, n):
            if src == 'A' and conf['ctl_mon_str'].startswith('I'):
                seen['A'] += 1
                return 40 <= seen['A'] < 60
            return src == 'B' and n == 30
        self._run(63, drop=drop)


class TestReceive127Open(unittest.TestCase):
    """ the scripted peer has 127 I frames open (k = 127, AX.25 2.2); A receives on a modulo-128 link """

    def _link(self):
        eax_peers_clear()
        self.addCleanup(eax_peers_clear)
        link = TapLink(axip=True, baud=1200)
        self.addCleanup(link.close)
        link.connect()
        link.a.set_modulo(128)
        return link

    @staticmethod
    def _payload(ns):
        return bytes([0x41 + ns % 26]) * 8 + b'%03d\r' % ns

    def _send(self, link, numbers, poll_last=True):
        numbers = list(numbers)
        for i, ns in enumerate(numbers):
            link.send_raw(raw_frame('I', ns=ns, nr=0, pf=poll_last and i == len(numbers) - 1,
                                    payload=self._payload(ns), modulo=128), delay_ticks=1 + i // 4)

    def _no_reset(self, link, mark):
        kinds = [c['flag'] for _t, c in link.rsent(mark)]
        for bad in ('FRMR', 'SABM', 'SABME', 'DM', 'DISC'):
            self.assertNotIn(bad, kinds, kinds[-20:])
        self.assertFalse(link.ended())

    def test_127_in_sequence(self):
        link = self._link()
        m = link.rmark()
        self._send(link, range(127))
        self.assertTrue(link.until(lambda: link.a.vr == 127, 60), link.a.vr)
        self.assertEqual(bytes(link.a.rx_data), b''.join(self._payload(ns) for ns in range(127)))
        self.assertTrue(link.until(lambda: any(c['pf'] and not c['cmd'] and c['nr'] == 127
                                                for _t, c in link.rsent(m)), 10),
                        [(c['flag'], c['nr'], c['pf']) for _t, c in link.rsent(m)][-10:])
        self._no_reset(link, m)

    def test_127_with_one_lost_rej(self):
        """ N(S) 5 lost: A sends REJ 5 (2.2 6.4.4.2 with REJ; doc/protokolle/foreign_protocols_ax25.md 'SREJ':
            on its own gaps PoPT sends REJ), the peer goes back to 5, all data once and in order """
        link = self._link()
        m = link.rmark()
        self._send(link, [ns for ns in range(127) if ns != 5])
        self.assertTrue(link.until(lambda: any(c['flag'] == 'REJ' for _t, c in link.rsent(m)), 20),
                        [(c['flag'], c['nr'], c['pf']) for _t, c in link.rsent(m)])
        rej = [c for _t, c in link.rsent(m) if c['flag'] == 'REJ']
        self.assertEqual(rej[0]['nr'], 5)
        link.run(3)
        self._send(link, range(int(link.a.vr), 127))
        self.assertTrue(link.until(lambda: link.a.vr == 127, 60), link.a.vr)
        self.assertEqual(bytes(link.a.rx_data), b''.join(self._payload(ns) for ns in range(127)))
        self.assertLessEqual(len([c for _t, c in link.rsent(m) if c['flag'] == 'REJ']), 2)
        self._no_reset(link, m)

    def test_127_with_one_lost_poll_recovers(self):
        """ N(S) 5 lost, the peer polls (T1 recovery, RR command with P): A answers with F and N(R) 5; the peer
            repeats from 5, all data once and in order (with or without resequencing) """
        link = self._link()
        m = link.rmark()
        self._send(link, [ns for ns in range(127) if ns != 5], poll_last=False)
        link.run(20)
        p = link.rmark()
        link.send_raw(raw_frame('RR', nr=0, pf=True, cmd=True, modulo=128))
        self.assertTrue(link.until(lambda: any(c['pf'] and not c['cmd'] for _t, c in link.rsent(p)), 10),
                        [(c['flag'], c['nr'], c['pf']) for _t, c in link.rsent(p)])
        fin = [c for _t, c in link.rsent(p) if c['pf'] and not c['cmd']][0]
        self.assertEqual(fin['nr'], 5, fin)
        self._send(link, range(5, 127))
        self.assertTrue(link.until(lambda: link.a.vr == 127, 60), link.a.vr)
        self.assertEqual(bytes(link.a.rx_data), b''.join(self._payload(ns) for ns in range(127)))
        self._no_reset(link, m)


class TestMod8OverflowRej(unittest.TestCase):
    """ modulo 8, full window (k = 7): a loss right at the overflow 7 -> 0 """

    def _run(self, lose_ns, nth_round, lose_rej=False):
        count = {'i': 0, 'lost': [], 'rej': 0}

        def drop(src, conf, n):
            if src == 'A' and conf['ctl_flag'] == 'I':
                count['i'] += 1
                if not count['lost'] and count['i'] > 8 * nth_round and conf['ctl_ns'] == lose_ns:
                    count['lost'].append(count['i'])
                    return True
            if lose_rej and src == 'B' and conf['ctl_flag'] == 'REJ' and not count['rej']:
                count['rej'] += 1
                return True
            return False
        _port(self, axip=False, parm_T2_auto=True)
        with Sim(drop=drop, maxframe=7, baud=9600) as sim:
            self.assertTrue(sim.run_until(lambda: _both_connected(sim)))
            sim.a.parm_MaxFrameAuto = False
            win = _Window(sim)
            data = _data(128 * 60, 14)
            sim.a.tx_raw += data
            ok = sim.run_until(lambda: len(sim.b.rx_data) >= len(data) and not sim.a.tx_buf_unACK, max_ticks=200000)
            self.assertTrue(ok, (len(sim.b.rx_data), sim.a.l3_state_id, sim.b.l3_state_id))
            self.assertEqual(bytes(sim.b.rx_data), data)
            self.assertEqual(len(count['lost']), 1)
            self.assertLessEqual(win.max_a, 7)
            self.assertEqual(win.max_a, 7)
            return sim

    def _after_loss(self, sim, lose_ns):
        """ B's first REJ names the lost N(S); A's next I frames start there (go back N) """
        log = sim.chan.log
        rej = [i for i, (_t, s, m, _d) in enumerate(log) if s == 'B' and m.startswith('REJ')]
        self.assertTrue(rej, [m for _t, _s, m, _d in log][-40:])
        self.assertTrue(log[rej[0]][2].startswith(f'REJ{lose_ns}'), log[rej[0]][2])
        nxt = [m for _t, s, m, _d in log[rej[0] + 1:] if s == 'A' and m.startswith('I')]
        self.assertTrue(nxt and nxt[0][2] == str(lose_ns), nxt[:3])

    def test_lost_ns0_after_overflow(self):
        sim = self._run(lose_ns=0, nth_round=1)
        self._after_loss(sim, 0)

    def test_lost_ns7_before_overflow(self):
        sim = self._run(lose_ns=7, nth_round=1)
        self._after_loss(sim, 7)

    def test_lost_ns6_and_rej_lost(self):
        """ the REJ itself is lost: T1 recovery, still complete and in order """
        self._run(lose_ns=6, nth_round=2, lose_rej=True)


if __name__ == '__main__':
    unittest.main()
