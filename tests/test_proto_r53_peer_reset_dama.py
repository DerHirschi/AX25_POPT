"""
DEV-Testwache R53, against doc/protokolle/AX25_PEER_RESET.md 2.5 and Koordination decision 4 (85d0e724d):
DAMA slave (the port has an active DAMA master, own_port._dama_master() gives its call): after the peer's reset one
I frame WITHOUT P, no further I frame until it is acknowledged, then the normal window; the slave sends no command
with P of its own. Counter case: no active master (None) -> the I frame with P as on any other port.

Two levels:
- the link alone with a stand-in port whose _dama_master() answers a call or None (what _dama_slave_now asks);
- the link behind the real DamaSlavePortMixin (ax25/ax25_ports/dama_slave.py, the port hook AX25Port uses): our
  frames go only right after a poll of the master (SABM/SABME/DISC by CSMA), held frames push T1 on. The master is
  the peer node MD1BBB (DAMA bit on its frames), we are MD1AAA.
Not taken over from tests/test_ax25_peer_reset_r53.py (DEV-AX25); only the hook name _dama_master is the same.
"""
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_ports import dama_slave
from ax25.ax25_ports.dama_slave import DamaSlavePortMixin
from tests.test_ax25_fbb_live_2212 import ME, PEER
from tests.test_proto_r53_peer_reset_burst import (BAUD, Link, flags, i_frames, loaded, mk, reset, settle,  # noqa: F401
                                                   sabm, setUpModule, tearDownModule)

MASTER = PEER


def own_frames_with_p(link, since=0):
    """ commands with P we sent (a slave never polls) """
    return [o for o in link.out[since:] if o[5] and o[4]]


# ---------------------------------------------------------------- the link alone, stand-in port
class _StandIn(unittest.TestCase):
    master = 'MD9DAM'

    def slave(self, link, master=None):
        answer = self.master if master is None else master
        link.c.own_port = SimpleNamespace(port_id=0, port_typ='KISSSER', _dama_master=lambda: answer)


class TestSlaveStandIn(_StandIn):

    def test_one_i_frame_without_p(self):
        link, k = loaded(self)
        self.assertEqual(k, 7)
        self.slave(link)
        n = reset(link)
        out = link.out[n:]
        self.assertEqual([o[1] for o in out], ['UA', 'I'], out)
        self.assertTrue(out[0][4], 'the UA still answers the P of the SABM with F')
        self.assertEqual((out[1][2], out[1][4], out[1][5]), (0, False, True), 'N(S) 0, no P, a command')

    def test_no_second_i_frame_before_t1(self):
        link, _k = loaded(self)
        self.slave(link)
        n = reset(link)
        t1_left = link.c.t1 - link.clock.now
        self.assertGreater(t1_left, 1.0)
        link.after(t1_left - 0.2)
        self.assertEqual(flags(link, n), ['UA', 'I'], 'nothing more until the acknowledgement')
        self.assertEqual(own_frames_with_p(link, n), [])
        self.assertEqual(link.c.k_max(), 1)

    def test_poll_of_the_master_acknowledges_full_window(self):
        """ the master's RR poll with N(R) 1 acknowledges our frame: F answer, then the normal window (7), all
            without P """
        link, k = loaded(self)
        self.slave(link)
        reset(link)
        n = len(link.out)
        link.after(1.0, [(0.1, mk('RR', nr=1, pf=True, cmd=True))])
        out = link.out[n:]
        self.assertEqual(out[0][1], 'RR')
        self.assertEqual((out[0][4], out[0][5]), (True, False), 'a response with F to the poll')
        new = i_frames(link, n)
        self.assertEqual([o[2] for o in new], list(range(1, 1 + k)))
        self.assertFalse(any(o[4] for o in new))
        self.assertEqual(link.c.k_max(), k)

    def test_poll_without_progress_keeps_one(self):
        link, _k = loaded(self)
        self.slave(link)
        reset(link)
        n = len(link.out)
        link.after(1.0, [(0.1, mk('RR', nr=0, pf=True, cmd=True))])
        self.assertEqual(flags(link, n), ['RR'])
        self.assertEqual(i_frames(link, n), [])
        self.assertEqual(link.c.k_max(), 1)

    def test_sabme_modulo_128(self):
        link, k = loaded(self, modulo=128, paclen=128)
        self.assertGreater(k, 1)
        self.slave(link)
        n = reset(link, modulo=128)
        self.assertEqual(flags(link, n), ['UA', 'I'])
        self.assertFalse(link.out[n + 1][4])


class TestNoMaster(_StandIn):
    """ counter case: the port is DAMA capable but has no active master: with P as on any other port """

    def test_master_none_with_p(self):
        link, _k = loaded(self)
        link.c.own_port = SimpleNamespace(port_id=0, port_typ='KISSSER', _dama_master=lambda: None)
        n = reset(link)
        self.assertEqual(flags(link, n), ['UA', 'I'])
        self.assertTrue(link.out[n + 1][4])

    def test_port_without_the_hook_with_p(self):
        link, _k = loaded(self)
        link.c.own_port = SimpleNamespace(port_id=0, port_typ='KISSSER')
        n = reset(link)
        self.assertTrue(link.out[n + 1][4])

    def test_hook_error_counts_as_no_master(self):
        def broken():
            raise RuntimeError('stand-in')
        link, _k = loaded(self)
        link.c.own_port = SimpleNamespace(port_id=0, port_typ='KISSSER', _dama_master=broken)
        n = reset(link)
        self.assertEqual(flags(link, n), ['UA', 'I'])
        self.assertTrue(link.out[n + 1][4])


# ---------------------------------------------------------------- behind the real DAMA slave port hook
class _DamaPort(DamaSlavePortMixin):
    def __init__(self, clock):
        self.port_id = 0
        self.port_typ = 'KISSSER'
        self._port_cfg = dict(parm_dama_slave_mode='fixed', parm_dama_masters=[MASTER], parm_dama_min_frames=1)
        self._dama_init(own_calls=(ME,))
        self._dama._clock = clock
        self.connections = {}


class DamaLink(Link):
    """ Link whose frames pass the real _dama_may_send (held until the master's poll, T1 pushed on) """

    def __init__(self, **kw):
        super().__init__(port_typ='KISSSER', baud=BAUD, vias=0, paclen=256, **kw)
        p = mock.patch.object(dama_slave, 'time', SimpleNamespace(time=self.clock.time, monotonic=self.clock.time))
        p.start()
        self._patches.append(p)
        self.port = _DamaPort(self.clock.time)
        self.c.own_port = self.port
        self.port.connections[self.c.uid] = self.c
        self.held = 0
        rx = self.c.handle_rx

        def handle_rx(frame):
            self.port._dama_rx(frame)
            rx(frame)
        self.c.handle_rx = handle_rx

    def _flush(self):
        c = self.c
        if c.closed or self.clock.now < c.t2:
            return
        frames = list(c.tx_buf_ctl) + list(c.tx_buf_2send)
        if frames and not self.port._dama_may_send(c, frames):
            self.held += 1
            return
        super()._flush()


def dm(kind, **kw):
    """ a frame of the master (DAMA bit) """
    frame = mk(kind, **kw)
    frame.dama_hint = True
    return frame


def poll(nr):
    return dm('RR', nr=nr, pf=True, cmd=True)


class TestSlaveRealPortHook(unittest.TestCase):

    def setup_link(self):
        link = DamaLink()
        self.addCleanup(link.stop)
        link.run(0.01, [(0.0, dm('SABM', pf=True, cmd=True))])
        settle(link)                    # the reset SABM of the tests comes later than 3 s (spec 2a)
        self.assertEqual(link.c.l3_state_id, 5)
        self.assertEqual(link.port._dama_master(), MASTER, 'the peer node is our DAMA master')
        link.c.parm_MaxFrame = 7
        link.c.parm_N2 = 1000
        link.c.tx_raw += b'x' * 256 * 30
        link.after(0.5)
        self.assertEqual(i_frames(link), [], 'held until the master polls')
        link.after(1.0, [(0.1, poll(0))])
        self.assertEqual(len(i_frames(link)), 7)
        return link

    def test_one_i_without_p_at_the_next_poll(self):
        link = self.setup_link()
        n = len(link.out)
        link.after(1.0, [(0.1, dm('SABM', pf=True, cmd=True))])
        self.assertEqual(flags(link, n), ['UA'], 'the UA (SABM = poll); the I frame waits for the next poll')
        m = len(link.out)
        link.after(1.0, [(0.1, poll(0))])
        out = link.out[m:]
        self.assertEqual([o[1] for o in out], ['RR', 'I'], out)
        self.assertEqual((out[0][4], out[0][5]), (True, False))
        self.assertEqual((out[1][2], out[1][4]), (0, False), 'N(S) 0 without P')
        m = len(link.out)
        link.after(1.0, [(0.1, poll(0))])                       # not yet acknowledged
        self.assertEqual(i_frames(link, m), [], 'no further I frame before the acknowledgement')
        self.assertEqual(own_frames_with_p(link, n), [])

    def test_full_window_after_the_acknowledging_poll(self):
        link = self.setup_link()
        n = len(link.out)
        link.after(1.0, [(0.1, dm('SABM', pf=True, cmd=True))])
        link.after(1.0, [(0.1, poll(0))])                       # UA, then RR F + I 0
        link.after(1.0, [(0.1, poll(1))])                       # acknowledges I 0
        link.after(1.0, [(0.1, poll(1))])
        new = [o for o in i_frames(link, n) if o[2] != 0]
        self.assertEqual([o[2] for o in new], list(range(1, 8)), 'the normal window (7) after the acknowledgement')
        self.assertEqual(own_frames_with_p(link, n), [])

    def test_quiet_master_no_own_poll(self):
        """ the master stays quiet for 30 s after our I frame (no acknowledgement): when it polls again, what we
            send is no command with P (DAMA: the slave never polls; spec 2.5 'the slave waits for the master's
            poll as always') """
        link = self.setup_link()
        n = len(link.out)
        link.after(1.0, [(0.1, dm('SABM', pf=True, cmd=True))])
        link.after(1.0, [(0.1, poll(0))])
        link.after(30.0)
        link.after(1.0, [(0.1, poll(0))])
        self.assertEqual(own_frames_with_p(link, n), [])
        self.assertEqual({o[2] for o in i_frames(link, n)}, {0})


if __name__ == '__main__':
    unittest.main()
