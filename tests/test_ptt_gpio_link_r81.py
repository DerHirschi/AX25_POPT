"""
R81 (KOORDINATION>DIREWOLF-57): the TX confirmation from the radio's PTT line on a GPIO input (R79 S2, sources
'gpio' / 'gpio_poll') reaches the link. Before, AX25Conn.on_frame_transmitted took 'ptt' only and dropped them:
T1 stayed as from the queueing, no answer time sample, peer_params saw no end. Rules as for 'ptt'
(doc/protokolle/TX_BESTAETIGUNG.md sections 5 / 7b).

  * the link: 'gpio' and 'gpio_poll' move T1 to the end of transmission, give the answer time sample, tell the peer
    meter; the counter test: 'none', another or no source and a missing end change nothing
  * end to end: GpioTxConfirm (fake PTT input, time.monotonic() base) -> the port part (TxConfirmPortMixin
    _txc_note / _txc_deliver, converts once to time.time()) -> the real link state machine on the virtual clock;
    counter tests: PTT only on, nothing confirmed; a t_end not converted would not move T1
  * 'gpio_poll' gives the sample too (DEV-Core (2)): its end comes at most POLL_S late, the sample is that much
    shorter - far below the T1 floor
Fake input, no hardware, nothing on the air. Calls MD<n>xxx.
"""
import itertools
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order)
from ax25.ax25_l3 import ax25Connection
from ax25.ax25_ports import tx_confirm_port
from ax25.ax25_ports.tx_confirm_port import TxConfirmPortMixin
from poptGPIO import gpio_edges
from poptGPIO.ptt_confirm import GpioTxConfirm, SOURCE_GPIO, SOURCE_GPIO_POLL
from tests.test_ax25_fbb_live_2212 import _Link, _frame, setUpModule, tearDownModule  # noqa: F401
from tests.test_ax25_tx_confirm_r41 import _ConfLink, TICK_TOL


class _Meter:
    """ peer_params meter stand-in: records tx_end """
    def __init__(self):
        self.ends = []

    def tx_end(self, frame_id, t_end):
        self.ends.append((frame_id, t_end))


def _burst(case, link_cls=_ConfLink, **kw):
    link = link_cls(**kw)
    case.addCleanup(link.stop)
    link.connect_and_send(360)
    link.run(0.1)
    return link


class TestLinkTakesGpio(unittest.TestCase):
    def test_constant(self):
        self.assertEqual(ax25Connection.TX_END_SOURCES, {'ptt', SOURCE_GPIO, SOURCE_GPIO_POLL})

    def test_gpio_moves_t1_like_ptt(self):
        """ rule 2 for both GPIO sources: T1 = t_end + the duration set_T1 computed """
        for source in (SOURCE_GPIO, SOURCE_GPIO_POLL, 'ptt'):
            with self.subTest(source=source):
                link = _burst(self)
                fid = link.ids('I')[-1]
                link.c.on_frame_transmitted(fid, link.clock.now + 2.5, source)
                self.assertAlmostEqual(link.c.t1, link.clock.now + 2.5 + link.c._t1_dur, places=6)

    def test_gpio_gives_the_answer_time_sample(self):
        """ the answer time from the GPIO end of transmission: T1 of the next start 3 x of it; 'gpio_poll' too
            (DEV-Core (2), decided R81: its end is at most POLL_S late, the sample that much shorter) """
        for source in (SOURCE_GPIO, SOURCE_GPIO_POLL):
            with self.subTest(source=source):
                link = _burst(self)
                link.c.on_frame_transmitted(link.ids('I')[-1], link.clock.now + 0.2, source)
                link.run(1.6, [(1.5, _frame('RR', nr=3))])
                self.assertAlmostEqual(link.c._srtt_end, 1.2, delta=TICK_TOL)
                self.assertAlmostEqual(link.c._t1_from_end_s(), 3 * link.c._srtt_end, delta=1e-9)

    def test_poll_latency_small_against_the_floor(self):
        """ the decision for 'gpio_poll' rests on this: 3 x POLL_S (T1 = 3 x SRTT) at most 1 % of the factory floor
            of T1 (parm_T1_min 3000 ms) - a longer poll period needs the decision again """
        self.assertLessEqual(3 * gpio_edges.POLL_S, 0.01 * ax25Connection.T1_MIN_MS_DEFAULT / 1000.0 + 1e-9)

    def test_peer_meter_gets_the_end(self):
        link = _burst(self)
        meter = _Meter()
        link.c.__dict__['_peer_meter'] = meter
        fid = link.ids('I')[-1]
        link.c.on_frame_transmitted(fid, link.clock.now + 0.4, SOURCE_GPIO_POLL)
        self.assertEqual(meter.ends, [(fid, link.clock.now + 0.4)])

    def test_counter_other_sources_change_nothing(self):
        """ counter test: 'none', an unknown or empty source, a GPIO source without an end - T1 as from the
            queueing, no sample, the meter hears nothing """
        for source, t_after in (('none', None), ('queue_calc', 2.5), ('GPIO', 2.5), ('', 2.5), (None, 2.5),
                                (SOURCE_GPIO, None)):
            with self.subTest(source=source, t_after=t_after):
                link = _burst(self)
                meter = _Meter()
                link.c.__dict__['_peer_meter'] = meter
                t1 = link.c.t1
                t_end = None if t_after is None else link.clock.now + t_after
                link.c.on_frame_transmitted(link.ids('I')[-1], t_end, source)
                self.assertEqual(link.c.t1, t1)
                self.assertEqual(link.c.__dict__.get('_tx_end') or {}, {})
                self.assertEqual(meter.ends, [])


# ====================================================================== end to end
MONO_BEHIND_S = 5000.0      # time.monotonic() this far behind time.time() (a boot long after the epoch: any offset)


class _GpioPort(TxConfirmPortMixin):
    """ the port part only: a GPIO tracker on a scripted PTT input, the frame -> link map """
    port_id = 1

    def __init__(self, mono):
        self.hist = []
        self._txc = GpioTxConfirm(self._read, name='md1aaa', clock=mono)
        self._txc_map = {}
        self._txc_ids = itertools.count(1)
        self._txc.pop_confirms()            # the first read only takes the count

    def _read(self, since):
        return self.hist[since:], len(self.hist), False, SOURCE_GPIO

    def edge(self, on, t):
        """ t: time.monotonic() base, as edge_service gives the kernel's time stamp """
        self.hist.append((on, t))


class _GpioLink(_Link):
    """ the link; every frame it hands over goes through the port part's _txc_note (frame id, tracker) """

    def __init__(self, **kw):
        super().__init__(**kw)
        self.port = _GpioPort(self.mono)
        # DEV-Core (1): the GPIO path is on the monotonic base, the link on time.time(); the two differ here by
        # MONO_BEHIND_S, the port converts once (_txc_deliver)
        self._p_time = mock.patch.object(tx_confirm_port, 'time',
                                         SimpleNamespace(time=self.clock.time, monotonic=self.mono))
        self._p_time.start()
        self.taken = []

    def mono(self):
        return self.clock.now - MONO_BEHIND_S

    def stop(self):
        self._p_time.stop()
        super().stop()

    def _flush(self):
        c = self.c
        if not c.closed and self.clock.now >= c.t2:
            for f in list(c.tx_buf_ctl) + list(c.tx_buf_2send):
                f.tx_conn = c
                f.encode_ax25frame()
                self.port._txc_note(f, 0)
                if f.tx_frame_id is not None:
                    self.taken.append((f.tx_frame_id, f.ctl_byte.flag))
        super()._flush()


class TestEndToEnd(unittest.TestCase):
    def test_gpio_edges_reach_the_link(self):
        """ PTT on, PTT off on the GPIO input -> the tracker confirms the burst with 'gpio' -> the port delivers ->
            T1 from the end, the RR gives the answer time sample, the meter has the end """
        link = _burst(self, _GpioLink)
        i_ids = [fid for fid, flag in link.taken if flag == 'I']
        self.assertEqual(len(i_ids), 3)
        meter = _Meter()
        link.c.__dict__['_peer_meter'] = meter
        t_off = link.clock.now + 0.2                     # time.time() base of the link
        link.port.edge(True, link.mono() + 0.05)
        link.port.edge(False, link.mono() + 0.2)
        link.port._txc_deliver()
        self.assertAlmostEqual(link.c.t1, t_off + link.c._t1_dur, places=6)
        self.assertIn(i_ids[-1], [fid for fid, _t in meter.ends])     # each confirmed frame; the meter keeps its last
        for _fid, t in meter.ends:
            self.assertAlmostEqual(t, t_off, places=6)
        self.assertEqual(link.port._txc_map, {}, 'every confirmed frame left the map')
        link.run(1.6, [(1.5, _frame('RR', nr=3))])
        self.assertAlmostEqual(link.c._srtt_end, link.t0 + 1.5 - t_off, delta=TICK_TOL)

    def test_counter_without_conversion_t1_would_not_move(self):
        """ DEV-Core (1): a t_end left on the monotonic base lies MONO_BEHIND_S in the past - T1 would be set
            there; the conversion of the port is what makes the confirmation count """
        link = _burst(self, _GpioLink)
        i_last = [fid for fid, flag in link.taken if flag == 'I'][-1]
        link.c.on_frame_transmitted(i_last, link.mono() + 0.2, SOURCE_GPIO)
        self.assertLess(link.c.t1, link.clock.now)

    def test_counter_ptt_only_on_confirms_nothing(self):
        """ counter test: the line went on but not off yet - nothing confirmed, T1 as from the queueing """
        link = _burst(self, _GpioLink)
        t1 = link.c.t1
        link.port.edge(True, link.mono() + 0.05)
        link.port._txc_deliver()
        self.assertEqual(link.c.t1, t1)
        self.assertIsNone(link.c._srtt_end)
        self.assertTrue(link.port._txc_map)


if __name__ == '__main__':
    unittest.main()
