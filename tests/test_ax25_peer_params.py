"""
Peer parameters, measured passively (doc/protokolle/AX25_GEGENSTATION_PARAMETER.md, ax25/ax25_l3/peer_params.py,
KOORDINATION>AX25-59). Spec section 10, unit tests with a virtual clock (items 1, 3-11; item 2, t1_adaptive, is
computed by DEV-UserDB from the stored ring) and the wiring: AX25Conn feeds the meter, hands the record over at the
link end, the core tasker writes it with put_link.
"""
import json
import unittest
from types import SimpleNamespace

from ax25.ax25_l3 import peer_params as pp
from ax25.ax25_ports.ax25Port import AX25Port
from log_assert import assert_no_logs
from tests.test_ax25_l2_two_station_sim import Sim, _data

WALL0 = 1_800_000_000


class Meter:
    """ LinkMeter on a virtual clock; heard = frames the port heard (every frame of the peer and third stations) """

    def __init__(self, **kw):
        self.t = 0.0
        self.heard = 0
        kw.setdefault('heard', lambda: self.heard)
        self.m = pp.LinkMeter('MD2XYZ', 1, clock=lambda: self.t, wall=lambda: WALL0 + self.t, **kw)

    def at(self, t):
        self.t = float(t)
        return self

    def rx(self, flag, cmd=False, pf=False, **kw):
        self.heard += 1
        self.m.rx(flag, cmd, pf, **kw)

    def third(self):
        self.heard += 1             # a frame of another station on the channel

    def tx(self, flag, cmd=False, pf=False, **kw):
        self.m.tx(flag, cmd, pf, **kw)

    def values(self, param):
        return [s[0] for s in self.m.samples[param]]


class TestT1BusyPolls(unittest.TestCase):
    """ spec 10.1 / 3.1 a """

    def _polls(self, mt, times, third_after=None):
        for i, t in enumerate(times):
            mt.at(t).rx('RR', cmd=True, pf=True, nr=0, vr=0, busy=True)
            mt.at(t + 0.2).tx('RNR', cmd=False, pf=True, nr=0)
            if third_after == i:
                mt.third()

    def test_every_4_s(self):
        mt = Meter()
        self._polls(mt, [0, 4, 8, 12])
        self.assertEqual(mt.values('t1'), [4.0, 4.0, 4.0])

    def test_third_station_between_drops_that_sample(self):
        mt = Meter()
        self._polls(mt, [0, 4, 8, 12], third_after=1)
        self.assertEqual(mt.values('t1'), [4.0, 4.0])

    def test_ip_port_has_no_third_station_rule(self):
        mt = Meter(radio=False)
        self._polls(mt, [0, 4, 8], third_after=0)
        self.assertEqual(mt.values('t1'), [4.0, 4.0])

    def test_unanswered_poll_gives_no_double_sample(self):
        mt = Meter()
        mt.at(0).rx('RR', cmd=True, pf=True, nr=0, vr=0, busy=True)
        mt.at(0.2).tx('RNR', pf=True, nr=0)
        mt.at(4).rx('RR', cmd=True, pf=True, nr=0, vr=0, busy=True)       # our answer not sent
        mt.at(8).rx('RR', cmd=True, pf=True, nr=0, vr=0, busy=True)
        self.assertEqual(mt.values('t1'), [4.0])

    def test_not_busy_no_t1(self):
        mt = Meter()
        for t in (0, 4, 8):
            mt.at(t).rx('RR', cmd=True, pf=True, nr=0, vr=0, busy=False)
            mt.at(t + 0.2).tx('RR', pf=True, nr=0)
        self.assertEqual(mt.values('t1'), [])

    def test_our_other_frame_between_drops(self):
        mt = Meter()
        mt.at(0).rx('RR', cmd=True, pf=True, nr=0, vr=0, busy=True)
        mt.at(0.2).tx('RNR', pf=True, nr=0)
        mt.at(1).tx('UI')
        mt.at(4).rx('RR', cmd=True, pf=True, nr=0, vr=0, busy=True)
        self.assertEqual(mt.values('t1'), [])


class TestResponseTime(unittest.TestCase):
    """ spec 10.3 / 3.2 """

    def test_without_ptt_marked_half(self):
        mt = Meter()
        mt.at(0).tx('I', cmd=True, ns=0, nr=0)
        mt.at(1.5).rx('RR', nr=1)
        self.assertEqual(mt.m.samples['resp'][0][:2], [1.5, 0.5])

    def test_with_ptt_from_end_of_transmission(self):
        mt = Meter()
        frame = SimpleNamespace(tx_frame_id=None)
        mt.at(0).tx('I', cmd=True, ns=3, nr=0, frame=frame)
        frame.tx_frame_id = 17                          # the driver numbers it after it went to the TNC
        mt.m.tx_end(17, WALL0 + 0.6)                    # end of transmission 0.6 s later (wall time base)
        mt.at(1.5).rx('I', cmd=True, ns=0, nr=4, vr=0, info=b'x')
        self.assertEqual(mt.m.samples['resp'][0][:2], [0.9, 1.0])

    def test_poll_and_not_acknowledging_frames_no_sample(self):
        mt = Meter()
        mt.at(0).tx('I', cmd=True, pf=True, ns=0, nr=0)         # with P: immediate answer, not T2
        mt.at(0.5).rx('RR', pf=True, nr=1)
        mt.at(1).tx('I', cmd=True, ns=1, nr=0)
        mt.at(2).rx('RR', nr=1)                                  # does not acknowledge N(S) 1
        mt.at(3).rx('RR', nr=2)                                  # not the first frame after it
        self.assertEqual(mt.values('resp'), [])

    def test_only_when_it_was_our_last_frame_and_channel_quiet(self):
        mt = Meter()
        mt.at(0).tx('I', cmd=True, ns=0, nr=0)
        mt.at(0.1).tx('I', cmd=True, ns=1, nr=0)
        mt.at(1).rx('RR', nr=2)
        mt.at(2).tx('I', cmd=True, ns=2, nr=0)
        mt.third()
        mt.at(3).rx('RR', nr=3)
        self.assertEqual(mt.values('resp'), [0.9])

    def test_modulo_128_wrap(self):
        mt = Meter(modulo=128)
        mt.at(0).tx('I', cmd=True, ns=127, nr=0)
        mt.at(2).rx('RR', nr=0)
        self.assertEqual(mt.values('resp'), [2.0])


class TestT3(unittest.TestCase):
    """ spec 10.4 / 3.3 """

    def test_idle_poll_after_180_s(self):
        mt = Meter()
        mt.at(0).rx('I', cmd=True, ns=0, nr=0, vr=0, info=b'hello')
        mt.at(1).tx('RR', nr=1)
        mt.at(181).rx('RR', cmd=True, pf=True, nr=0, vr=1)
        self.assertEqual(mt.values('t3'), [180.0])

    def test_our_frame_outstanding_no_t3(self):
        """ our I frame not acknowledged yet: its poll is a T1 poll (ours_open) """
        mt = Meter()
        mt.at(0).tx('I', cmd=True, ns=0, nr=0)
        mt.at(100).rx('RR', cmd=True, pf=True, nr=0, vr=0, ours_open=True)
        self.assertEqual(mt.values('t3'), [])

    def test_its_frame_not_acknowledged_no_t3(self):
        mt = Meter()
        mt.at(0).rx('I', cmd=True, ns=0, nr=0, vr=0, info=b'x')
        mt.at(100).rx('RR', cmd=True, pf=True, nr=0, vr=1)        # we never sent N(R) 1
        self.assertEqual(mt.values('t3'), [])

    def test_repeat_of_its_own_poll_no_t3(self):
        mt = Meter()
        mt.at(0).tx('RR', nr=0)
        mt.at(180).rx('RR', cmd=True, pf=True, nr=0, vr=0)
        mt.at(195).rx('RR', cmd=True, pf=True, nr=0, vr=0)        # our answer lost: its T1 repeat
        self.assertEqual(mt.values('t3'), [180.0])

    def test_third_station_between_drops(self):
        mt = Meter()
        mt.at(0).tx('RR', nr=0)
        mt.third()
        mt.at(180).rx('RR', cmd=True, pf=True, nr=0, vr=0)
        self.assertEqual(mt.values('t3'), [])


class TestN2(unittest.TestCase):
    """ spec 10.5 / 3.4 """

    def test_gives_up_after_10_polls(self):
        mt = Meter()
        mt.at(0).rx('I', cmd=True, ns=0, nr=0, vr=0, info=b'x')
        for i in range(10):
            mt.at(10 + 5 * i).rx('RR', cmd=True, pf=True, nr=0, vr=1)
        mt.at(60).rx('DISC', cmd=True, pf=True)
        self.assertEqual(mt.values('n2'), [10])

    def test_busy_run_answered_with_rnr_f_no_sample(self):
        """ PP>AX25-66 MUSS: we answered its polls with RNR F - it got our final, ending is its busy limit """
        mt = Meter()
        for i in range(10):
            mt.at(5 * i).rx('RR', cmd=True, pf=True, nr=0, vr=0, busy=True)
            mt.at(5 * i + 0.2).tx('RNR', pf=True, nr=0)
        mt.at(50).rx('DISC', cmd=True, pf=True)
        self.assertEqual(mt.values('n2'), [])

    def test_after_our_disc_no_sample(self):
        mt = Meter()
        for i in range(5):
            mt.at(5 * i).rx('RR', cmd=True, pf=True, nr=0, vr=0)
        mt.at(21).tx('DISC', cmd=True, pf=True)
        for i in range(4):
            mt.at(25 + 5 * i).rx('RR', cmd=True, pf=True, nr=0, vr=0)       # its polls go on, timer spaced
        mt.at(45).rx('DM', pf=True)
        self.assertEqual(mt.values('n2'), [])

    def test_link_just_quiet_no_sample(self):
        mt = Meter()
        for i in range(10):
            mt.at(10 + 5 * i).rx('RR', cmd=True, pf=True, nr=0, vr=0)
        self.assertEqual(mt.values('n2'), [])

    def test_user_disc_after_idle_polls_no_sample(self):
        """ T3 polls answered, then a DISC of the user: no N2 """
        mt = Meter()
        for t in (180, 360, 540):
            mt.at(t).rx('RR', cmd=True, pf=True, nr=0, vr=0)
            mt.at(t + 0.3).tx('RR', pf=True, nr=0)
        mt.at(600).rx('DISC', cmd=True, pf=True)
        self.assertEqual(mt.values('n2'), [])

    def test_disc_long_after_the_last_poll_no_sample(self):
        mt = Meter()
        for i in range(5):
            mt.at(5 * i).rx('RR', cmd=True, pf=True, nr=0, vr=0)
        mt.at(100).rx('DISC', cmd=True, pf=True)
        self.assertEqual(mt.values('n2'), [])


class TestBounds(unittest.TestCase):
    """ spec 10.6 / 3.5 """

    def test_maxframe_and_paclen_modulo_8(self):
        mt = Meter()
        mt.tx('RR', nr=6)
        for ns, size in ((6, 100), (7, 236), (0, 50), (1, 236)):
            mt.rx('I', cmd=True, ns=ns, nr=0, vr=ns, info=b'x' * size)
        self.assertEqual((mt.m.maxframe_min, mt.m.paclen_min), (4, 236))

    def test_modulo_128_wrap(self):
        mt = Meter(modulo=128)
        mt.tx('RR', nr=126)
        for ns in (126, 127, 0, 1, 2):
            mt.rx('I', cmd=True, ns=ns, nr=0, vr=ns, info=b'y')
        self.assertEqual(mt.m.maxframe_min, 5)

    def test_out_of_sequence_and_repeats_not_counted(self):
        mt = Meter()
        mt.tx('RR', nr=3)
        mt.rx('I', cmd=True, ns=2, nr=0, vr=3, info=b'z')       # repeat of an acknowledged frame
        mt.rx('I', cmd=True, ns=6, nr=0, vr=3, info=b'z')       # ahead of V(R)
        self.assertIsNone(mt.m.maxframe_min)


class TestIdentifiers(unittest.TestCase):
    """ spec 10.7 / 3.6 """

    def _sw(self, text):
        mt = Meter()
        mt.rx('I', cmd=True, ns=0, nr=0, vr=0, info=text)
        return mt.m.sw

    def test_station_id_sid_banner(self):
        self.assertEqual(self._sw(b'Hello\r{PoPT-2.127-B}\rWelcome'), 'PoPT-2.127-B')
        self.assertEqual(self._sw(b'[FBB-7.0.10-AB1FHMR$]\r'), 'FBB-7.0.10-AB1FHMR$')
        self.assertEqual(self._sw(b'MD7TNN:MD7NOD> TNN1.79cb53 (Linux)\r'), 'TNN 1.79cb53')
        self.assertEqual(self._sw(b'just chat, no software here\r'), '')

    def test_qso_text_not_stored(self):
        mt = Meter()
        mt.rx('I', cmd=True, ns=0, nr=0, vr=0, info=b'SECRETWORD in the qso\r{PoPT-2.127-B}\r')
        mt.rx('I', cmd=True, ns=1, nr=0, vr=1, info=b'ANOTHERSECRET')
        dump = json.dumps(mt.m.take())
        self.assertNotIn('SECRET', dump)
        self.assertIn('PoPT-2.127-B', dump)

    def test_dama_and_modulo(self):
        mt = Meter(modulo=128)
        mt.rx('RR', nr=0, dama=False)
        self.assertIs(mt.m.dama, False)
        mt.rx('RR', nr=0, dama=True)
        mt.rx('RR', nr=0, dama=False)
        rec = mt.m.take()
        self.assertEqual((rec['dama'], rec['modulo']), (True, 128))


class TestXidRangesRecord(unittest.TestCase):
    """ spec 10.8, 10.9, 10.10, 10.11 """

    def test_xid_kept(self):
        mt = Meter()
        mt.rx('RR', nr=0)
        rec = mt.m.take(xid={'t1_ms': 3000, 'n2': 10, 'k_rx': 32, 'unknown': {'x': 1}})
        self.assertEqual(rec['xid'], {'t1_ms': 3000, 'n2': 10, 'k_rx': 32})

    def test_digipeated_no_timer_samples_bounds_kept(self):
        mt = Meter(direct=False)
        mt.at(0).tx('I', cmd=True, ns=0, nr=0)
        mt.at(1).rx('I', cmd=True, ns=0, nr=1, vr=0, info=b'q' * 80)
        for t in (100, 104, 108):
            mt.at(t).rx('RR', cmd=True, pf=True, nr=1, vr=1, busy=True)
            mt.at(t + 0.1).tx('RNR', pf=True, nr=1)
        self.assertEqual({p: mt.values(p) for p in pp.PARAMS}, {p: [] for p in pp.PARAMS})
        self.assertEqual((mt.m.paclen_min, mt.m.maxframe_min), (80, 1))

    def test_plausible_ranges(self):
        mt = Meter()
        mt.at(0).tx('I', cmd=True, ns=0, nr=0)
        mt.at(40).rx('RR', nr=1)                                  # resp 40 s > 30 s
        mt.at(41).tx('RR', nr=0)
        mt.at(46).rx('RR', cmd=True, pf=True, nr=1, vr=0)         # t3 5 s < 10 s
        self.assertEqual((mt.values('resp'), mt.values('t3'), mt.m.rejected), ([], [], 2))

    def test_record_link_then_parts(self):
        mt = Meter()
        self.assertIsNone(mt.m.take())                            # no frame of the peer: nothing to write
        mt.at(0).tx('I', cmd=True, ns=0, nr=0)
        mt.at(1).rx('RR', nr=1)
        self.assertFalse(mt.m.due())
        mt.at(1 + pp.WRITE_EVERY_S).tx('RR', nr=0)
        self.assertTrue(mt.m.due())
        first = mt.m.take()
        self.assertEqual((first['ver'], first['call'], first['port'], first['links']), (1, 'MD2XYZ', 1, 1))
        self.assertEqual(first['samples']['resp'][0][2:], [WALL0 + 1, 0])
        self.assertFalse(mt.m.due())
        part = mt.m.take(final=True)
        self.assertEqual((part['links'], part['samples']['resp']), (0, []))

    def test_cost_no_write_per_frame(self):
        pp._OUTBOX.clear()
        mt = Meter()
        for i in range(500):
            mt.rx('I', cmd=True, ns=i % 8, nr=0, vr=i % 8, info=b'a')
            mt.tx('RR', nr=(i + 1) % 8)
        self.assertEqual(pp.pending(), 0)
        self.assertEqual(len(mt.m.samples['resp']), 0)

    def test_ring_of_32(self):
        mt = Meter(radio=False)
        for i in range(40):
            mt.at(10 * i).rx('RR', cmd=True, pf=True, nr=0, vr=0, busy=True)
            mt.at(10 * i + 0.1).tx('RNR', pf=True, nr=0)
        self.assertEqual(len(mt.m.samples['t1']), pp.RING_LEN)

    def test_never_raises(self):
        mt = Meter(heard=lambda: 1 / 0)
        with assert_no_logs(self, 'PoPT', level='WARNING'):
            mt.rx('I', cmd=True, ns='x', nr=None, vr=0, info=None)
            mt.tx('I', cmd=True, ns=None, nr='y')
            mt.m.tx_end(None, 'bad')


class _Store:
    def __init__(self, closed=False):
        self.recs = []
        self.closed = closed

    def put_link(self, rec):
        self.recs.append(rec)
        return rec


class TestOutbox(unittest.TestCase):
    def setUp(self):
        pp._OUTBOX.clear()
        self.addCleanup(pp._OUTBOX.clear)

    def test_drain_to_store(self):
        pp.submit({'call': 'MD2XYZ'})
        pp.submit(None)
        store = _Store()
        self.assertEqual(pp.drain(store), 1)
        self.assertEqual(store.recs, [{'call': 'MD2XYZ'}])

    def test_without_store_dropped(self):
        for _ in range(3):
            pp.submit({'call': 'MD2XYZ'})
        self.assertEqual(pp.drain(None), 3)
        pp.submit({'call': 'MD2XYZ'})
        self.assertEqual(pp.drain(_Store(closed=True)), 1)
        self.assertEqual(pp.pending(), 0)

    def test_bounded_and_store_error(self):
        for _ in range(pp.OUTBOX_MAX + 10):
            pp.submit({'call': 'MD2XYZ'})
        self.assertEqual(pp.pending(), pp.OUTBOX_MAX)

        class Broken:
            def put_link(self, rec):
                raise RuntimeError('db gone')
        with self.assertLogs('PoPT', level='WARNING'):
            self.assertEqual(pp.drain(Broken(), limit=2), 2)

    def test_time_budget(self):
        """ CORE>AX25-39 SOLL: a slow store (locked DB) does not hold the core tasker; the rest waits """
        t = [0.0]

        class Slow:
            def put_link(self, rec):
                t[0] += 0.15
        for _ in range(5):
            pp.submit({'call': 'MD2XYZ'})
        self.assertEqual(pp.drain(Slow(), clock=lambda: t[0]), 2)
        self.assertEqual(pp.pending(), 3)

    def test_core_tasker_task(self):
        from core.core_tasker import PoPTCoreTasker as CoreTasker
        store = _Store()
        tasker = CoreTasker.__new__(CoreTasker)
        tasker._popt_handler = SimpleNamespace(get_peer_params=lambda: store)
        pp.submit({'call': 'MD2XYZ'})
        tasker._peer_params_task()
        self.assertEqual(len(store.recs), 1)
        tasker._popt_handler = SimpleNamespace()                  # core without the store (UserDB not there)
        pp.submit({'call': 'MD2XYZ'})
        tasker._peer_params_task()
        self.assertEqual(pp.pending(), 0)


class TestOwnFramesNotHeard(unittest.TestCase):
    """ PP>AX25-66 SOLL: our own frames heard back (TX echo, digipeated copy) never count as a third station """

    def _port(self):
        import time
        port = AX25Port.__new__(AX25Port)
        port.port_id = 0
        port._quiet_own_calls = (time.monotonic(), frozenset({'MD1AAA'}))
        return port

    @staticmethod
    def _frame(call):
        return SimpleNamespace(from_call=SimpleNamespace(call_str=call))

    def test_echo_not_counted_t1_sample_stays(self):
        port = self._port()
        t = [0.0]
        m = pp.LinkMeter('MD2XYZ', 0, clock=lambda: t[0], wall=lambda: WALL0 + t[0],
                         heard=lambda: getattr(port, 'heard_seq', 0))
        for poll_t in (0, 4, 8):
            t[0] = poll_t
            port._note_heard(self._frame('MD2XYZ'))             # the peer's poll
            m.rx('RR', True, True, nr=0, vr=0, busy=True)
            t[0] = poll_t + 0.2
            m.tx('RNR', False, True, nr=0)
            port._note_heard(self._frame('MD1AAA'))             # our RNR heard back (TX echo)
        self.assertEqual([s[0] for s in m.samples['t1']], [4.0, 4.0])
        port._note_heard(self._frame('MD3CCC'))                 # a third station
        t[0] = 12
        port._note_heard(self._frame('MD2XYZ'))
        m.rx('RR', True, True, nr=0, vr=0, busy=True)
        self.assertEqual(len(m.samples['t1']), 2)
        self.assertEqual(port.heard_seq, 5)


class TestSwitch(unittest.TestCase):
    """ spec 5: switch peer_params (db_maint_cfg.peer_params, default on) """

    def setUp(self):
        pp._OUTBOX.clear()
        self.addCleanup(pp._OUTBOX.clear)

    def test_default_on_and_unreadable_on(self):
        from unittest import mock
        from cfg.popt_config import POPT_CFG
        with mock.patch.object(POPT_CFG, 'get_db_maint_cfg', return_value={}):
            self.assertTrue(pp.enabled())
        with mock.patch.object(POPT_CFG, 'get_db_maint_cfg', side_effect=RuntimeError('x')):
            self.assertTrue(pp.enabled())
        with mock.patch.object(POPT_CFG, 'get_db_maint_cfg', return_value={'peer_params': False}):
            self.assertFalse(pp.enabled())

    def test_off_no_meter_and_nothing_written(self):
        from unittest import mock
        with mock.patch.object(pp, 'enabled', return_value=False), _PortSim() as sim:
            self.assertTrue(sim.run_until(lambda: sim.b is not None and sim.a.l3_state_id == 5))
            sim.run_until(lambda: False, max_ticks=sim.tick + 20)
            self.assertIsNone(sim.a.__dict__.get('_peer_meter'))
            pp.submit({'call': 'MD2XYZ'})                      # a link that measured before the switch went off
            store = _Store()
            pp.drain(store)
            self.assertEqual((store.recs, pp.pending()), ([], 0))


class _PortSim(Sim):
    """ like the real port: N(R) = V(R) at transmission and the frame passes the link's TX hook """

    def _port_tx(self, src, conn, dst):
        if self.clock.now < conn.t2:
            return
        snd_buf = list(conn.tx_buf_ctl) + list(conn.tx_buf_2send)
        conn.tx_buf_ctl = []
        conn.tx_buf_2send = []
        conn.REJ_is_set = False
        for frame in snd_buf:
            AX25Port._nr_at_tx(conn, frame)
            frame.encode_ax25frame()
            self.chan.send(self.tick, src, dst, frame)


class TestLinkWiring(unittest.TestCase):
    def setUp(self):
        pp._OUTBOX.clear()
        self.addCleanup(pp._OUTBOX.clear)

    def test_link_hands_its_record_over_at_the_end(self):
        data = _data(1000, 3)
        with _PortSim(maxframe=4, paclen=100) as sim:
            self.assertTrue(sim.run_until(lambda: sim.b is not None and sim.a.l3_state_id == 5
                                          and sim.b.l3_state_id == 5))
            sim.b.tx_raw += data
            self.assertTrue(sim.run_until(lambda: len(sim.a.rx_data) == len(data) and not sim.b.tx_buf_unACK))
            meter = sim.a.__dict__.get('_peer_meter')
            self.assertIsNotNone(meter)
            self.assertEqual(pp.pending(), 0)                     # nothing per frame
            sim.a._pp_flush(final=True)                           # what conn_cleanup does
        store = _Store()
        pp.drain(store)
        self.assertEqual(len(store.recs), 1)
        rec = store.recs[0]
        self.assertEqual((rec['call'], rec['port'], rec['links'], rec['modulo']), ('MD2BBB', 0, 1, 8))
        self.assertEqual(rec['paclen_min'], 100)
        self.assertGreaterEqual(rec['maxframe_min'], 2)
        self.assertLessEqual(rec['maxframe_min'], 4)              # never above the peer's real MaxFrame

    def test_digi_pass_not_measured(self):
        with _PortSim() as sim:
            sim.a.digi_call = 'MD5DIG'
            self.assertTrue(sim.run_until(lambda: sim.b is not None and sim.a.l3_state_id == 5))
            sim.run_until(lambda: False, max_ticks=sim.tick + 20)
            self.assertIsNone(sim.a.__dict__.get('_peer_meter'))

    def test_conn_cleanup_flushes_once(self):
        from unittest.mock import MagicMock
        from ax25.ax25_l3.ax25Connection import AX25Conn
        conn = AX25Conn.__new__(AX25Conn)
        for name in ('cli', 'own_port', '_popt_handler', '_link_cleanup', '_bbsFwd_disc', '_l3_link_event'):
            setattr(conn, name, MagicMock())
        conn.uid = 'MD1AAA:MD2BBB'
        conn.tx_buf_ctl = []
        conn.rx_tx_buf_guiData = SimpleNamespace(is_empty=True)
        meter = Meter().m
        meter.rx('RR', False, False, nr=0)
        conn._peer_meter = meter
        conn.conn_cleanup()
        conn.conn_cleanup()
        self.assertEqual(pp.pending(), 1)
        self.assertEqual(pp._OUTBOX[0]['links'], 1)


if __name__ == '__main__':
    unittest.main()
