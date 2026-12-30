"""
PRIO 198 test C, "T2 timing trap BPQ" (doc/protokolle/AX25_POLL_BURST_SCHUTZ.md): on a half duplex radio link
(modulo 8, no TX confirmation) PoPT must not poll inside the expected answer time of a peer that waits out a long
TXD and its T2. 1200 Bd, PacLen 256, MaxFrame 7, factory TXD 30 / tail 15; peer TXD 500 ms, T2 3 s.
Before PRIO 198, T1 (3 x IRTT = 13.6 s) ran out inside our own block (~14.7 s on air): a poll right behind the
block while the peer keys up - its TXD restarts, it never sends (deadlock on air).
The other cases keep T1 exactly as before: factory 1200 Bd, AXIP, full duplex, KISS F-duplex, TX confirmation,
modulo 128, a poll in timer recovery, a higher T1 floor.
"""
import cli  # noqa: F401  (import order of the PoPT modules)
import unittest
from types import SimpleNamespace
from unittest import mock

import ax25.ax25_l3.ax25Connection as mod
from ax25.ax25_l3.ax25Connection import AX25Conn, PEER_T2_S, PEER_TXD_MIN_S
from ax25.ax25_ports.port_group import estimate_airtime
from log_assert import assert_no_logs

T0 = 1000.0
PEER_TXD = 0.5
PEER_T2 = 3.0


def frame(flag='I', cmd=False, pf=False):
    return SimpleNamespace(ctl_byte=SimpleNamespace(flag=flag, cmd=cmd, pf=pf))


def conn(paclen=256, frames=7, baud=1200, typ='KISSSER', modulo=8, anchor='I', **cfg):
    port_cfg = dict(parm_PortTyp=typ, parm_kiss_TXD=30, parm_kiss_Tail=15, parm_kiss_Pers=80, parm_kiss_Slot=40,
                    parm_T2_auto=True, parm_T1_min=3000, parm_T1_max=30000, parm_kiss_F_Duplex=0)
    port_cfg.update(cfg)
    c = AX25Conn.__new__(AX25Conn)
    c.__dict__.update(my_call_str='MD1ABC', to_call_str='MD2XYZ', uid='MD2XYZ:MD1ABC', _port_cfg=port_cfg,
                      parm_PacLen=paclen, _parm_baud=baud, _parm_Kiss_TXD=30, _parm_Kiss_Tail=15, via_calls=[],
                      modulo=modulo, n2=0, IRTT=0.0, _parm_T2=0.0, _parm_T1_jitter=0.0,
                      _parm_T1_min=port_cfg['parm_T1_min'] / 1000, diag=None,
                      tx_buf_unACK={n: object() for n in range(frames)}, tx_buf_ctl=[],
                      tx_buf_2send=[frame('I')] if anchor == 'I' else [frame('RR', cmd=True, pf=True)])
    c.own_port = SimpleNamespace(port_id=1, port_typ=typ)
    return c


def t1_after(c):
    with mock.patch.object(mod.time, 'time', lambda: T0):
        c.set_T1()
    return c.t1 - T0


def peer_answer_at(c, frames):
    """ end of our block on air + peer TXD + peer T2 + its RR (from the start of our block) """
    ours = estimate_airtime(frames * (17 + c.parm_PacLen), c._parm_baud, 300, 150)
    return ours + PEER_TXD + PEER_T2 + estimate_airtime(17, c._parm_baud)


class TestTrap(unittest.TestCase):
    def test_no_poll_inside_the_peer_answer(self):
        c = conn()
        with assert_no_logs(self):
            t1 = t1_after(c)
        self.assertGreaterEqual(t1 + 1e-6, peer_answer_at(c, 7))

    def test_constants(self):
        self.assertEqual((PEER_TXD_MIN_S, PEER_T2_S), (0.5, 3.0))


class TestUnchanged(unittest.TestCase):
    """ T1 exactly as without the guard: 3 x IRTT (jitter 0) or the floor """

    def plain(self, c):
        c.calc_irtt()
        return max(3 * c.IRTT / 1000, c._parm_T1_min)

    def assertUnchanged(self, c):
        expect = self.plain(c)
        self.assertAlmostEqual(t1_after(c), expect, places=6)

    def test_factory_1200(self):
        self.assertUnchanged(conn(paclen=160, frames=3))

    def test_axip(self):
        self.assertUnchanged(conn(typ='AXIP'))

    def test_full_duplex(self):
        self.assertUnchanged(conn(parm_full_duplex=True))

    def test_kiss_f_duplex(self):
        self.assertUnchanged(conn(parm_kiss_F_Duplex=1))

    def test_tx_confirmation(self):
        c = conn()
        c.own_port._txc = object()
        self.assertUnchanged(c)

    def test_poll_in_timer_recovery(self):
        self.assertUnchanged(conn(anchor='RR'))

    def test_txd_zero_no_keying(self):
        c = conn()
        c._parm_Kiss_TXD = 0
        self.assertUnchanged(c)

    def test_higher_floor_wins(self):
        c = conn(parm_T1_min=25000)
        self.assertAlmostEqual(t1_after(c), 25.0, places=6)

    def test_modulo_128_keeps_its_rule(self):
        c = conn(modulo=128)
        t1 = t1_after(c)
        c2 = conn(modulo=128)
        c2.calc_irtt()
        self.assertAlmostEqual(t1, max(3 * c2.IRTT / 1000, 3.0, c2._t1_block_s()), places=6)


class TestOtherBaud(unittest.TestCase):
    def test_9600_factory_waits_for_t2(self):
        """ spec section 3: at 9600 Bd the first T1 after a block covers the peer's 3 s T2 (decision 30.12.) """
        c = conn(paclen=160, frames=3, baud=9600)
        self.assertGreaterEqual(t1_after(c) + 1e-6, peer_answer_at(c, 3))


if __name__ == '__main__':
    unittest.main()
