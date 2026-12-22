"""
Port group TX lock on a busy channel (level 2 simulation, tests/portgroup_sim.py): a KISS TNC waits while
it hears a carrier (DCD), so a claimed frame can go on air long after the estimate. PortGroup therefore
- moves the holder's TX window back while a foreign frame is heard during it (carrier shift),
- waits for the echo of its frames once the members are known to hear each other (bounded), and ends the
  window early when every frame of it came back,
- lets a busy link leave a member that has not heard the station for HELD_DEAF_S (TNC died silently).
Pure PortGroup with a virtual clock. Calls are free inventions (MD<n>xxx).
"""
import unittest

from ax25.ax25_ports import port_group as pg
from ax25.ax25_ports.port_group import PortGroup, RX_COPY, RX_ECHO, RX_NEW

GUARD = 0.15


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class Case(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.g = PortGroup(dict(primary=1, members=[1, 2, 3], tx_guard_ms=150), clock=self.clock)
        self.t0 = self.clock.now

    def at(self, dt):
        self.clock.now = self.t0 + dt

    def foreign(self, port, n=0, airtime=0.6):
        return self.g.rx_in(b'B' * 20 + bytes([n % 256]), port, call='MD2BBB', airtime_s=airtime)


class TestCarrierShift(Case):
    def test_foreign_frame_during_our_window_pushes_it_back(self):
        self.assertTrue(self.g.tx_claim(1, b'own', 1.0))              # window until t0 + 1.15
        self.at(0.9)
        self.assertEqual(self.foreign(2), RX_NEW)                      # on air t0+0.3 .. t0+0.9
        self.assertAlmostEqual(self.g._air_until, self.t0 + 1.75)
        self.at(1.3)
        self.assertFalse(self.g.tx_claim(2, b'other', 0.5))            # without the shift it would key here
        self.at(1.8)
        self.assertTrue(self.g.tx_claim(2, b'other', 0.5))

    def test_frame_after_our_window_moves_nothing(self):
        self.g.tx_claim(1, b'own', 1.0)
        self.at(2.0)
        self.foreign(2, airtime=0.5)                                   # t0+1.5 .. t0+2.0
        self.assertAlmostEqual(self.g._air_until, self.t0 + 1.15)

    def test_copies_shift_once(self):
        self.g.tx_claim(1, b'own', 1.0)
        self.at(0.9)
        self.assertEqual(self.foreign(2), RX_NEW)
        self.assertEqual(self.foreign(3), RX_COPY)
        self.assertAlmostEqual(self.g._air_until, self.t0 + 1.75)

    def test_rx_only_member_does_not_shift_the_first_sending_member_does(self):
        g = PortGroup(dict(primary=1, members=[1, 2, 3], rx_only=[3], tx_guard_ms=150), clock=self.clock)
        g.tx_claim(1, b'own', 1.0)
        self.at(0.9)
        self.assertEqual(g.rx_in(b'F' * 20, 3, call='MD2BBB', airtime_s=0.6), RX_NEW)   # SDR: no TNC, no DCD
        self.assertAlmostEqual(g._air_until, self.t0 + 1.15)
        self.assertEqual(g.rx_in(b'F' * 20, 2, call='MD2BBB', airtime_s=0.6), RX_COPY)
        self.assertAlmostEqual(g._air_until, self.t0 + 1.75)

    def test_shift_is_capped(self):
        self.g.tx_claim(1, b'own', 1.0)
        for i in range(100):
            self.at(0.9 + i)
            self.foreign(2, n=i, airtime=1.0)
        self.assertLessEqual(self.g._air_until, self.t0 + 1.15 + pg.CARRIER_SHIFT_MAX_S + 1e-9)

    def test_budget_counts_from_the_newest_frame(self):
        """ R41 (simulation S4, both sides sending for minutes): the cap counts from the newest frame the holder
            queued. Before, a window that 30 s of foreign carrier had pushed back moved no more, also for frames
            queued later: their echoes came after the window and went in as new frames """
        self.g.tx_claim(1, b'own', 1.0)
        for i in range(31):                                            # 30 s of foreign carrier: budget used up
            self.at(0.9 + i)
            self.foreign(2, n=i, airtime=1.0)
        self.assertAlmostEqual(self.g._air_shift, pg.CARRIER_SHIFT_MAX_S)        # used up
        self.at(31.0)
        self.assertTrue(self.g.tx_claim(1, b'own2', 1.0))              # queued behind its own frames
        until = self.g._air_until
        self.at(31.9)
        self.foreign(2, n=99, airtime=1.0)
        self.assertAlmostEqual(self.g._air_until, until + 1.0)         # the new frame waits for the carrier too
        self.at(self.g._air_until - self.t0 + self.g.cfg['echo_ms'] / 1000 - 0.5)
        self.assertEqual(self.g.rx_in(b'own2', 2, call='MD1AAA'), RX_ECHO)

    def test_late_echo_after_a_shift_is_still_an_echo(self):
        self.g.tx_claim(1, b'own', 1.0)
        for i in range(6):                                             # B sends a long burst meanwhile
            self.at(0.9 + i)
            self.foreign(2, n=i, airtime=1.0)
        self.at(1.15 + self.g.cfg['echo_ms'] / 1000 + 4)               # long after the plain echo window
        self.assertEqual(self.g.rx_in(b'own', 2, call='MD1AAA'), RX_ECHO)


class TestEchoWait(Case):
    def learn_echo(self):
        """ member 1 sends once, member 2 hears it: from now on member 1's frames are expected back """
        self.g.tx_claim(1, b'first', 0.5)
        self.at(0.5)
        self.assertEqual(self.g.rx_in(b'first', 2, call='MD1AAA'), RX_ECHO)
        self.at(5.0)
        self.t0 = self.clock.now

    def test_lock_waits_for_the_echo(self):
        self.learn_echo()
        self.g.tx_claim(1, b'own', 1.0)
        self.at(3.0)                                                   # estimate over, echo not heard yet
        self.assertFalse(self.g.tx_claim(2, b'other', 0.5))
        self.g.rx_in(b'own', 3, call='MD1AAA')                         # the TNC sent it just now
        self.at(3.0 + GUARD + 0.01)
        self.assertTrue(self.g.tx_claim(2, b'other', 0.5))

    def test_echo_wait_is_bounded(self):
        self.learn_echo()
        self.g.tx_claim(1, b'own', 1.0)
        self.at(1.15 + pg.ECHO_WAIT_MAX_S - 0.1)
        self.assertFalse(self.g.tx_claim(2, b'other', 0.5))
        self.at(1.15 + pg.ECHO_WAIT_MAX_S + 0.1)                       # echo lost (collision): go on
        self.assertTrue(self.g.tx_claim(2, b'other', 0.5))

    def test_no_wait_without_known_echoes(self):
        self.g.tx_claim(1, b'own', 1.0)                                # members never heard each other
        self.at(1.2)
        self.assertTrue(self.g.tx_claim(2, b'other', 0.5))

    def test_all_frames_back_ends_the_window_early(self):
        self.learn_echo()
        self.g.tx_claim(1, b'one', 1.0)
        self.g.tx_claim(1, b'two', 1.0)                                # estimate: t0 + 2.15
        self.at(0.9)
        self.g.rx_in(b'one', 2, call='MD1AAA')
        self.at(1.7)
        self.g.rx_in(b'two', 2, call='MD1AAA')                         # both on air: burst was shorter
        self.at(1.7 + GUARD + 0.01)
        self.assertTrue(self.g.tx_claim(2, b'other', 0.5))

    def test_echo_of_an_older_identical_frame_does_not_end_the_window(self):
        """ L2 repeats RR/I frames byte for byte: the echo of the older one must not count for the new """
        self.learn_echo()
        self.g.tx_claim(1, b'rr', 1.0)
        self.at(1.5)
        self.g.rx_in(b'rr', 2, call='MD1AAA')                          # echo of this window's frame
        self.at(10.0)
        self.t0 = self.clock.now
        self.g.tx_claim(1, b'rr', 1.0)                                 # the same bytes again
        self.at(0.1)
        self.assertEqual(self.g.rx_in(b'rr', 3, call='MD1AAA'), RX_ECHO)   # late copy of the OLD echo
        self.at(0.5)
        self.assertFalse(self.g.tx_claim(2, b'other', 0.5))


class TestHeldDeaf(Case):
    def heard(self, port, n):
        self.g.rx_in(b'S' * 10 + bytes([n % 256]), port, call='MD2BBB')

    def test_busy_link_leaves_a_member_that_no_longer_hears_the_station(self):
        g = PortGroup(dict(primary=1, members=[1, 2, 3], tx_mode='last_rx'), clock=self.clock)
        self.g = g
        self.heard(1, 0)
        self.assertEqual(g.choose_tx('MD2BBB', busy=True)[0], 1)
        for i in range(1, 40):                                         # TNC 1 dead: only member 2 hears B
            self.at(i)
            self.heard(2, i)
            port, reason = g.choose_tx('MD2BBB', busy=True)
            if i < pg.HELD_DEAF_S:
                self.assertEqual((port, reason), (1, 'held'))
        self.assertNotEqual(g.choose_tx('MD2BBB', busy=True)[0], 1)

    def test_held_while_the_member_still_hears(self):
        g = PortGroup(dict(primary=1, members=[1, 2, 3], tx_mode='last_rx'), clock=self.clock)
        self.g = g
        self.heard(1, 0)
        g.choose_tx('MD2BBB', busy=True)
        for i in range(1, 80):
            self.at(i)
            self.heard(2, 2 * i)
            if i % 20 == 0:
                self.heard(1, 2 * i + 1)                               # weak, but member 1 still hears B
            self.assertEqual(g.choose_tx('MD2BBB', busy=True), (1, 'held'))


if __name__ == '__main__':
    unittest.main()
