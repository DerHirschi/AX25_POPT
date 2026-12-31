import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
R83 N3 (KOORDINATION, sketch DEV-Direwolf/planung/SKIZZE_N3_DAUERTRAEGER.md): carrier protection - a port whose PTT
stays on longer than parm_carrier_max_s is stopped (ax25/ax25_ports/carrier_guard, carrier_port). With counter-checks
(Gegenproben). No hardware: a fake clock, fake managers, a fake Dire Wolf process (tests/ext_process_fake.py, real
subprocess, loopback only), a fake GPIO source and a fake 6PACK serial line. No GPIO output is switched: a PTT output
of PoPT is a fake function in carrier_guard.PTT_OUTPUTS. Ports from 10093, calls MD<n>xxx.
"""
import os
import re
import sys
import threading
import time
import unittest
from unittest import mock

from ax25.ax25_l2 import ax25_6pack
from ax25.ax25_ports import carrier_guard as cg, carrier_port, port_events
from ax25.ax25_ports.ax25Port_6PACK import SixPackSerial
from ax25.ax25_ports.ax25Port_KISS import KISSSerial, KissTCP
from ax25.ax25_ports.carrier_port import CarrierPortMixin
from cfg.default_config import getNew_port_cfg
from core.ext_process import ext_ui_port
from core.ext_process.manager import ExtProcessManager, ExtProcessSpec
from core.ui_port import COMMANDS, QUERIES
from core.ui_port.jobs import JobFailed
from gui.settings.port_settings import carrier_model as cm, protocol_model

FAKE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'ext_process_fake.py')


class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t

    def monotonic(self):
        return self.t

    def add(self, s):
        self.t += s


def actions(guard):
    return [a for a, _d in guard.round()]


# ---------------------------------------------------------------------- the pure guard
class TestGuard(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.g = cg.CarrierGuard(60, self.clock)

    def test_exactly_n_does_not_trip_n_plus_1ms_does(self):
        self.g.ptt(True)
        self.clock.add(60.0)
        self.assertEqual(actions(self.g), [])               # Gegenprobe: N s exactly
        self.clock.add(0.001)
        self.assertEqual(actions(self.g), ['trip'])
        self.assertFalse(self.g.may_send())

    def test_zero_is_off(self):
        g = cg.CarrierGuard(0, self.clock)
        g.ptt(True)
        self.clock.add(10000)
        self.assertEqual(actions(g), [])
        self.assertTrue(g.may_send())
        self.assertEqual(g.state()['state'], cg.ST_OFF)

    def test_no_source_never_trips(self):
        g = cg.CarrierGuard(60, self.clock, has_source=False)
        g.ptt(True)
        self.clock.add(1000)
        self.assertEqual(actions(g), [])
        self.assertEqual(g.state()['state'], cg.ST_NO_SOURCE)

    def test_short_bursts_never_trip(self):
        for _ in range(100):
            self.g.ptt(True)
            self.clock.add(30)
            self.g.ptt(False)
            self.clock.add(0.1)
            self.assertEqual(actions(self.g), [])

    def test_released_after_stage1(self):
        self.g.ptt(True)
        self.clock.add(61)
        self.assertEqual(actions(self.g), ['trip'])
        self.clock.add(1.0)
        self.g.ptt(False)
        self.assertEqual(self.g.round(), [('released', {'stage': 1})])
        self.assertEqual(self.g.state()['state'], cg.ST_PAUSE)
        self.assertFalse(self.g.may_send())
        self.clock.add(cg.PAUSE_S - 1.0)
        self.assertTrue(self.g.may_send())                  # 60 s after the trip
        self.assertEqual(self.g.last['result'], 'released')

    def test_stage2_then_released_then_failed(self):
        self.g.ptt(True)
        self.clock.add(61)
        actions(self.g)
        self.clock.add(cg.CHECK_S - 0.01)
        self.assertEqual(actions(self.g), [])               # Gegenprobe: not before CHECK_S
        self.clock.add(0.02)
        self.assertEqual(actions(self.g), ['stage2'])
        self.g.ptt(False)
        self.assertEqual(self.g.round(), [('released', {'stage': 2})])
        # a second carrier during the pause: counted from its own start
        self.g.ptt(True)
        self.clock.add(61)
        self.assertEqual(actions(self.g), ['trip'])
        self.clock.add(cg.CHECK_S)
        self.assertEqual(actions(self.g), ['stage2'])
        self.clock.add(cg.CHECK_S)
        self.assertEqual(actions(self.g), ['failed'])
        self.assertEqual(self.g.last, dict(self.g.last, stages=2, result='failed'))
        self.assertEqual(self.g.stats['failed'], 1)
        self.clock.add(100)
        self.assertEqual(actions(self.g), [])               # one ERROR, no loop

    def test_ptt_off_during_pause_restarts_the_count(self):
        self.g.ptt(True)
        self.clock.add(61)
        actions(self.g)
        self.g.ptt(False)
        actions(self.g)
        self.g.ptt(True)
        self.clock.add(30)
        self.g.ptt(False)
        self.g.ptt(True)
        self.clock.add(59)
        self.assertEqual(actions(self.g), [])               # 89 s of PTT, but 59 s in one go

    def test_three_trips_in_600s_lock_release_unlocks(self):
        for n in range(1, 4):
            self.g.ptt(True)
            self.clock.add(61)
            self.assertEqual(actions(self.g), ['trip'])
            self.g.ptt(False)
            got = actions(self.g)
            self.assertEqual(got, ['released'] + (['locked'] if n == 3 else []))
            self.clock.add(100)
        self.assertEqual(self.g.state()['state'], cg.ST_LOCKED)
        self.clock.add(10000)
        self.assertFalse(self.g.may_send())                 # no time ends a lock
        self.assertTrue(self.g.release())
        self.assertTrue(self.g.may_send())
        self.assertFalse(self.g.release())                  # Gegenprobe: not locked any more
        self.assertEqual(self.g.state()['trips'], 0)

    def test_trips_older_than_the_window_do_not_count(self):
        for _ in range(5):
            self.g.ptt(True)
            self.clock.add(61)
            actions(self.g)
            self.g.ptt(False)
            self.assertNotIn('locked', actions(self.g))
            self.clock.add(cg.TRIPS_WINDOW_S / 2)           # 2 trips in any 600 s at most
        self.assertNotEqual(self.g.state()['state'], cg.ST_LOCKED)

    def test_stuck_trips_at_once_and_not_twice(self):
        self.assertTrue(self.g.stuck(60.5))
        self.assertEqual(actions(self.g), ['trip'])
        self.assertFalse(self.g.stuck(61))                  # already in its check
        self.assertFalse(cg.CarrierGuard(0, self.clock).stuck(61))

    def test_carrier_max_s(self):
        f = cg.carrier_max_s
        self.assertEqual(f({}), 60)
        self.assertEqual(f({'parm_carrier_max_s': 0}), 0)
        self.assertEqual(f({'parm_carrier_max_s': -3}), 0)
        self.assertEqual(f({'parm_carrier_max_s': 2}), 5)
        self.assertEqual(f({'parm_carrier_max_s': 9999}), 600)
        self.assertEqual(f({'parm_carrier_max_s': 'x'}), 60)
        self.assertEqual(f({'parm_carrier_max_s': True}), 60)   # a broken value never switches it off
        self.assertEqual(getNew_port_cfg()['parm_carrier_max_s'], 60)

    def test_state_is_plain(self):
        self.g.ptt(True)
        self.clock.add(61)
        actions(self.g)
        state = self.g.state()
        self.assertEqual(set(state), {'state', 'max_s', 'source', 'dropped', 'trips', 'pause_s', 'ptt_s', 'last'})
        self.assertEqual(state['state'], cg.ST_CHECK)
        self.assertEqual(state['last']['held_s'], 61.0)


# ---------------------------------------------------------------------- the port part
class FakeInst:
    def __init__(self, name='dw1', own=True, argv=('direwolf', '-d', 'o')):
        self.name = name
        self.own = own
        self.spec = mock.Mock(argv=list(argv))

    def is_own(self):
        return self.own


class FakeManager:
    def __init__(self, inst):
        self.inst = inst
        self.log_listeners, self.state_listeners, self.restarts = [], [], []

    def get_instance(self, name):
        return self.inst if self.inst is not None and self.inst.name == name else None

    def add_log_listener(self, cb):
        self.log_listeners.append(cb)

    def remove_log_listener(self, cb):
        self.log_listeners.remove(cb)

    def add_state_listener(self, cb):
        self.state_listeners.append(cb)

    def remove_state_listener(self, cb):
        self.state_listeners.remove(cb)

    def restart(self, name, timeout=None):
        self.restarts.append((name, timeout))

    def line(self, text):
        for cb in list(self.log_listeners):
            cb(self.inst.name, text)


class Port(CarrierPortMixin):
    """ just the mixin, as a KISS port uses it """
    def __init__(self, manager, port_id=10093 - 10000, **cfg):
        self.port_id = port_id
        self._port_cfg = dict(parm_ext_instance='dw1', parm_kiss_channel=0, **cfg)
        self._popt_handler = mock.Mock(get_ext_process=lambda: manager)
        self._txc = None


class _PortBase(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        patcher = mock.patch.object(carrier_port, 'time', self.clock)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.sec = mock.MagicMock()
        patcher = mock.patch('core.security.get_security', return_value=self.sec)
        patcher.start()
        self.addCleanup(patcher.stop)
        port_events.clear()
        self.addCleanup(port_events.clear)
        self.addCleanup(cg.GUARDS.clear)
        self.addCleanup(cg.PTT_OUTPUTS.clear)

    def audits(self):
        return [c[0][1] for c in self.sec.audit.call_args_list]

    def kinds(self):
        return [e[2] for e in port_events.entries(0, time.time() + 10)]


class TestKissDireWolf(_PortBase):
    def port(self, own=True, argv=('direwolf', '-d', 'o')):
        self.mgr = FakeManager(FakeInst(own=own, argv=argv))
        port = Port(self.mgr)
        with mock.patch('poptGPIO.edge_service.ptt_source', return_value='off'):
            port._cg_start()
        return port

    def test_dw_lines_trip_stage2_restarts_own_instance(self):
        port = self.port()
        self.assertEqual(port._cg.source, 'dw')
        self.assertIs(cg.guard_of(port.port_id), port._cg)
        self.mgr.line('PTT 1 = 1')                          # Gegenprobe: another channel of the instance
        self.clock.add(100)
        port._cg_round()
        self.assertTrue(port._cg.may_send())
        self.mgr.line('PTT 0 = 1')
        self.clock.add(61)
        with self.assertLogs('PoPT', 'WARNING') as logs:
            port._cg_round()
        self.assertTrue(any('stage 1' in line for line in logs.output))
        frame = mock.Mock()
        self.assertTrue(port._cg_hold(frame))
        self.assertIsNone(frame.tx_frame_id)                # no confirmation comes: the link keeps T1
        self.assertEqual(port._cg.dropped, 1)
        self.clock.add(cg.CHECK_S)
        with mock.patch('cfg.popt_config.POPT_CFG.get_port_CFGs', return_value={}):
            port._cg_round()
        port._cg_worker.join(2)
        self.assertEqual(self.mgr.restarts, [('dw1', cg.CHECK_S / 2)])
        for cb in self.mgr.state_listeners:                 # the process ended: it holds no PTT
            cb('dw1', 'stopped')
        port._cg_round()
        self.assertEqual(port._cg.last['result'], 'released')
        self.assertEqual(self.audits(), ['carrier_trip', 'carrier_released'])
        self.assertEqual(self.kinds(), [port_events.CARRIER_TRIP, port_events.CARRIER_END])
        self.clock.add(cg.PAUSE_S)
        self.assertFalse(port._cg_hold(mock.Mock()))        # after the pause the port delivers again

    def test_stopping_is_no_ptt_off(self):
        port = self.port()
        self.mgr.line('PTT 0 = 1')
        for cb in self.mgr.state_listeners:
            cb('dw1', 'stopping')                           # SIGTERM sent, the process may still hold the PTT
        self.clock.add(61)
        port._cg_round()
        self.assertEqual(port._cg.state()['state'], cg.ST_CHECK)

    def test_foreign_instance_is_never_stopped(self):
        port = self.port(own=False)
        self.mgr.line('PTT 0 = 1')
        self.clock.add(61)
        port._cg_round()
        self.clock.add(cg.CHECK_S)
        with self.assertLogs('PoPT', 'ERROR') as logs:
            port._cg_round()
        self.assertEqual(self.mgr.restarts, [])
        self.assertIsNone(port._cg_worker)
        self.assertTrue(any('foreign' in line for line in logs.output))
        self.assertIn('carrier_cannot', self.audits())

    def test_text_of_a_packet_is_no_ptt_line(self):
        port = self.port()
        for text in ('[0L] MD1ABC>MD2ABC:PTT 0 = 1', 'PTT 0 = 1 x', ' PTT 0 = 1x', 'PTT 0 = 2'):
            self.mgr.line(text)
        self.clock.add(1000)
        port._cg_round()
        self.assertIsNone(port._cg.state()['ptt_s'])

    def test_no_tx_lines_no_source(self):
        with self.assertLogs('PoPT', 'WARNING') as logs:
            port = self.port(argv=('direwolf', '-c', 'x.conf'))
        self.assertEqual(port._cg.state()['state'], cg.ST_NO_SOURCE)
        self.assertTrue(any('no PTT source' in line for line in logs.output))
        self.assertEqual(self.mgr.log_listeners, [])
        self.clock.add(1000)
        port._cg_round()
        self.assertEqual(self.mgr.restarts, [])

    def test_no_source_warns_only_where_popt_could_watch(self):
        """ DIREWOLF-75: own Dire Wolf without '-d o' -> WARNING (add '-d o'); a foreign instance or a KISS port
            without instance (foreign TNC, replay) -> INFO; a device restart with the same state says nothing """
        def levels(**kw):
            with self.assertLogs('PoPT', 'DEBUG') as logs:
                port = self.port(**kw)
                with mock.patch('poptGPIO.edge_service.ptt_source', return_value='off'):
                    port._cg_start()                        # device restart: the same state
            return [r.levelname for r in logs.records if 'no PTT source' in r.getMessage()]
        self.assertEqual(levels(argv=('direwolf', '-c', 'x.conf')), ['WARNING'])
        self.assertEqual(levels(own=False, argv=('direwolf', '-c', 'x.conf')), ['INFO'])
        self.mgr = FakeManager(None)
        port = Port(self.mgr)
        with self.assertLogs('PoPT', 'DEBUG') as logs, \
                mock.patch('poptGPIO.edge_service.ptt_source', return_value='off'):
            port._cg_start()
            port._cg_start()
        self.assertEqual([r.levelname for r in logs.records if 'no PTT source' in r.getMessage()], ['INFO'])
        self.assertEqual(port._cg.state()['state'], cg.ST_NO_SOURCE)

    def test_restart_keeps_the_guard_and_hooks_once(self):
        port = self.port()
        guard = port._cg
        self.mgr.line('PTT 0 = 1')
        self.clock.add(61)
        port._cg_round()
        with mock.patch('poptGPIO.edge_service.ptt_source', return_value='off'):
            port._cg_start()                                # device reopened
        self.assertIs(port._cg, guard)
        self.assertFalse(guard.may_send())                  # the trip outlives the reopen
        self.assertEqual(len(self.mgr.log_listeners), 1)
        port._cg_stop()
        self.assertEqual(self.mgr.log_listeners, [])
        self.assertIsNone(cg.guard_of(port.port_id))

    def test_zero_is_off(self):
        self.mgr = FakeManager(FakeInst())
        port = Port(self.mgr, parm_carrier_max_s=0)
        port._cg_start()
        self.assertEqual(self.mgr.log_listeners, [])
        self.assertEqual(port._cg.state()['state'], cg.ST_OFF)

    def test_ptt_output_of_popt_is_released_in_stage1(self):
        port = self.port()
        gpio = mock.Mock()                                  # a fake GPIO output - no real pin
        cg.register_ptt_output(port.port_id, gpio.release)
        cg.register_ptt_output(port.port_id + 1, gpio.other)
        self.mgr.line('PTT 0 = 1')
        self.clock.add(60)
        port._cg_round()
        gpio.release.assert_not_called()                    # Gegenprobe: not before the trip
        self.clock.add(1)
        port._cg_round()
        gpio.release.assert_called_once_with()
        gpio.other.assert_not_called()

    def test_waiting_tx_confirmations_get_none(self):
        port = self.port()
        port._txc = object()
        port._txc_flush_none = mock.Mock()
        self.mgr.line('PTT 0 = 1')
        self.clock.add(61)
        port._cg_round()
        port._txc_flush_none.assert_called_once_with()


class TestKissGpio(_PortBase):
    def test_gpio_edges_trip_kiss_cannot(self):
        mgr = FakeManager(None)
        port = Port(mgr)
        port._port_cfg['parm_ext_instance'] = ''
        edges = [[(True, self.clock.t)], 1, 0, 'gpio']
        with mock.patch('poptGPIO.edge_service.ptt_source', return_value='gpio'), \
                mock.patch('poptGPIO.edge_service.edge_ptt_changes', side_effect=lambda p, since: edges) as ask:
            port._cg_start()
            self.assertEqual(port._cg.source, 'gpio')
            self.clock.add(61)
            port._cg_round()
            self.assertEqual(ask.call_args[0], (port.port_id, 0))
            self.assertEqual(port._cg.state()['state'], cg.ST_CHECK)
            self.clock.add(cg.CHECK_S)
            with self.assertLogs('PoPT', 'ERROR') as logs:
                port._cg_round()
            self.assertTrue(any('KISS has no abort' in line for line in logs.output))
            self.clock.add(cg.CHECK_S)
            with self.assertLogs('PoPT', 'ERROR'):
                port._cg_round()
        self.assertEqual(port._cg.last['result'], 'failed')
        self.assertEqual(self.audits(), ['carrier_trip', 'carrier_cannot', 'carrier_failed'])
        self.assertEqual(mgr.restarts, [])


class TestKissDriver(_PortBase):
    def test_kiss_classes_use_the_guard(self):
        for cls in (KISSSerial, KissTCP, SixPackSerial):
            self.assertTrue(issubclass(cls, CarrierPortMixin), cls)

    def test_tx_device_drops_while_tripped(self):
        port = KISSSerial.__new__(KISSSerial)
        port.port_id = 7
        port.device = mock.Mock()
        port.tnc_protocol = mock.Mock(encode_tnc=lambda data, ch: b'K' + data)
        port._txc = None
        port._cg = cg.CarrierGuard(60, self.clock)
        frame = mock.Mock(data_bytes=b'x')
        port._tx_device(frame, 0)
        port.device.write.assert_called_once_with(b'Kx')    # Gegenprobe: free
        port._cg.stuck(61)
        port._cg.round()
        port._tx_device(frame, 0)
        port.device.write.assert_called_once_with(b'Kx')    # dropped, nothing written


# ---------------------------------------------------------------------- 6PACK
class FakeSerial:
    def __init__(self):
        self.writes = []
        self.in_waiting = 0
        self.closed = False

    def write(self, data):
        self.writes.append(bytes(data))

    def read(self, n):
        return b''

    def close(self):
        self.closed = True


class TestSixPack(_PortBase):
    def port(self, **cfg):
        port = SixPackSerial.__new__(SixPackSerial)
        port.port_id = 5
        port._port_cfg = dict(getNew_port_cfg(), **cfg)
        port._popt_handler = mock.Mock()
        port.tnc_channel = 0
        port._init_sixpack()
        port.sixpack._clock = self.clock
        port.device = FakeSerial()
        port.device_is_running = True
        port._loop_is_running = True
        port._sixpack_rx.clear()
        return port

    def test_tx_stuck_follows_the_port(self):
        self.assertEqual(ax25_6pack.TX_STUCK_S, 60.0)                  # unchanged
        self.assertEqual(ax25_6pack.SixPackLink().tx_stuck_s, 60.0)
        self.assertEqual(self.port(parm_carrier_max_s=30).sixpack.tx_stuck_s, 30.0)
        self.assertEqual(self.port(parm_carrier_max_s=0).sixpack.tx_stuck_s, 60.0)    # bookkeeping only

    def stuck(self, port):
        """ a frame on air whose TX counter never comes back; a second one waits (channel busy) """
        port._cg_start()
        self.assertEqual(port._cg.source, '6pack')
        port.sixpack._rng = mock.Mock(randrange=lambda n: 0)      # p-persistence: always now
        port.sixpack.synced, port.sixpack._last_prio = True, self.clock.t   # ring in sync: no resync in poll
        port.sixpack.queue_tx(b'frame1')
        port.device.write(port.sixpack.poll())                   # on air: TX counter 1
        port.sixpack.ch[0].dcd = True                            # busy: the next frame waits in the queue
        port.sixpack.queue_tx(b'frame2')
        self.clock.add(30)
        port._cg_round()
        self.assertTrue(port._cg.may_send())                     # Gegenprobe: 30 s
        self.clock.add(31)
        port.sixpack._last_prio = self.clock.t                   # the TNC answers (DCD), only no TX counter
        port.device.write(port.sixpack.poll())                   # the link's own TX_STUCK_S (= 60 s)
        self.assertEqual(port.sixpack.stats['tx_stuck'], 1)
        port._cg_round()

    def test_silence_resync_port_stays_open(self):
        port = self.port()
        with mock.patch('ax25.ax25_ports.ax25Port_6PACK.time', self.clock):
            self.stuck(port)
            self.assertEqual(port._cg.state()['state'], cg.ST_CHECK)
            self.assertEqual(len(port.sixpack.ch[0].queue), 0)          # stage 1: the queue is dropped
            self.assertGreaterEqual(port._cg.dropped, 1)
            self.clock.add(cg.CHECK_S)
            port._cg_round()                                            # stage 2: silence
            self.assertTrue(port._cg_silent())
            n = len(port.device.writes)
            for _ in range(5):
                port._rx()
                self.clock.add(0.1)
            self.assertEqual(len(port.device.writes), n)                # nothing written, no LED watchdog
            self.clock.add(cg.CHECK_S / 2)
            port._cg_round()                                            # resync
            self.assertEqual(port.device.writes[-1], ax25_6pack.led_cmd(0) + ax25_6pack.addr_cmd(0))
            self.assertFalse(port._cg_silent())
            port.sixpack.rx_bytes(ax25_6pack.addr_cmd(1))               # the ring answers
            port._cg_round()
        self.assertEqual(port._cg.last, dict(port._cg.last, stages=2, result='released'))
        self.assertTrue(port.device_is_running)
        self.assertFalse(port.device.closed)

    def test_no_answer_after_resync_fails(self):
        port = self.port()
        with mock.patch('ax25.ax25_ports.ax25Port_6PACK.time', self.clock):
            self.stuck(port)
            self.clock.add(cg.CHECK_S)
            port._cg_round()
            self.clock.add(cg.CHECK_S / 2)
            port._cg_round()
            self.clock.add(cg.CHECK_S / 2)
            with self.assertLogs('PoPT', 'ERROR'):
                port._cg_round()
        self.assertEqual(port._cg.last['result'], 'failed')
        self.assertTrue(port.device_is_running)

    def test_bookkeeping_reset_is_no_ptt_off(self):
        port = self.port()
        with mock.patch('ax25.ax25_ports.ax25Port_6PACK.time', self.clock):
            self.stuck(port)
            self.assertEqual(port.sixpack.ch[0].tx_pending, 0)          # reset by the link
            self.clock.add(0.5)
            port._cg_round()
        self.assertEqual(port._cg.state()['state'], cg.ST_CHECK)        # still waiting for a real end


# ---------------------------------------------------------------------- the real manager, a fake Dire Wolf
@unittest.skipIf(os.name == 'nt', 'SIGTERM semantics')
class TestFakeDireWolfProcess(unittest.TestCase):
    """ real subprocess (tests/ext_process_fake.py), real clock; CHECK_S shortened """
    def setUp(self):
        self.mgr = ExtProcessManager()
        self.addCleanup(self.mgr.shutdown, 3)
        self.addCleanup(cg.GUARDS.clear)
        patcher = mock.patch('core.security.get_security', return_value=mock.MagicMock())
        patcher.start()
        self.addCleanup(patcher.stop)
        for name, value in (('CHECK_S', 1.0),):
            patcher = mock.patch.object(cg, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def run_case(self, *extra):
        self.mgr.add_instance(ExtProcessSpec(name='dw1', argv=[sys.executable, FAKE, '-d', 'o', '--say', 'PTT 0 = 1',
                                                   '--say-delay', '0.5'] + list(extra), stop_timeout=5))
        self.mgr.start('dw1')
        inst = self.mgr.get_instance('dw1')
        port = Port(self.mgr)
        with mock.patch('poptGPIO.edge_service.ptt_source', return_value='off'):
            port._cg_start()
        port._cg.max_s = 0.3                                # seconds, shorter than parm_carrier_max_s allows
        pid = None
        got = []
        deadline = time.monotonic() + 15
        with mock.patch('cfg.popt_config.POPT_CFG.get_port_CFGs', return_value={}):
            while time.monotonic() < deadline and (port._cg.last is None or not port._cg.last['result']):
                pid = pid or inst.get_pid()
                port._cg_round()
                got.append(port._cg.state()['state'])
                time.sleep(0.02)
        if port._cg_worker is not None:
            port._cg_worker.join(5)
        port._cg_stop()
        return port, inst, pid

    def test_sigterm_ends_the_carrier(self):
        port, inst, pid = self.run_case()
        self.assertEqual(port._cg.last['result'], 'released', port._cg.last)
        self.assertEqual(port._cg.last['stages'], 2)
        self.assertNotEqual(inst.get_pid(), pid)            # started again by the guard
        self.assertNotEqual(inst.snapshot()['last_rc'], -9)

    def test_term_ignored_then_kill(self):
        port, inst, _pid = self.run_case('--ignore-term')
        self.assertEqual(port._cg.last['result'], 'released', port._cg.last)
        self.assertEqual(inst.snapshot()['last_rc'], -9)    # SIGKILL after CHECK_S / 2


# ---------------------------------------------------------------------- facade, model, settings
class TestFacade(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        cg.GUARDS.clear()           # guards of real ports other test modules started (port 0) are not ours
        self.addCleanup(cg.GUARDS.clear)
        port_events.clear()
        self.addCleanup(port_events.clear)
        self.g = cg.CarrierGuard(60, self.clock)
        self.g.source = 'dw'
        cg.register(3, self.g)
        cg.register(4, cg.CarrierGuard(0, self.clock))
        patcher = mock.patch.object(ext_ui_port, '_cfg', return_value=mock.Mock(
            get_port_CFGs=lambda: {3: {'parm_PortName': 'DW-A'}, 4: {'parm_PortName': '6P'}}))
        patcher.start()
        self.addCleanup(patcher.stop)

    def lock(self):
        for _ in range(3):
            self.g.stuck(61)
            self.g.round()
            self.g.ptt(False)
            self.g.round()

    def test_registration(self):
        for name, table in (('ext.carrier', QUERIES), ('ext.carrier_release', COMMANDS)):
            entry = table[name]
            self.assertEqual(entry.role, 'admin')
            self.assertFalse(entry.local_only)

    def test_query(self):
        got = ext_ui_port._carrier(None)
        self.assertEqual([(p['id'], p['name'], p['state']) for p in got['ports']],
                         [(3, 'DW-A', 'ok'), (4, '6P', 'off')])
        self.assertEqual(got['limits']['trips_lock'], 3)

    def test_release(self):
        sec = mock.MagicMock()
        with mock.patch('core.security.get_security', return_value=sec):
            with self.assertRaises(JobFailed):
                ext_ui_port._carrier_release(None, port_id=3, client='net-7')     # Gegenprobe: not locked
            with self.assertRaises(JobFailed):
                ext_ui_port._carrier_release(None, port_id=9, client='net-7')     # no such guard
            sec.audit.assert_not_called()
            self.lock()
            self.assertEqual(ext_ui_port._carrier(None)['ports'][0]['state'], 'locked')
            ext_ui_port._carrier_release(None, port_id=3, client='net-7')
        sec.audit.assert_called_once_with('port', 'carrier_release', port_id=3, by='net-7')
        self.assertTrue(self.g.may_send())
        self.assertEqual([e[2] for e in port_events.entries(0, time.time() + 10)], [port_events.CARRIER_RELEASE])


class TestModel(unittest.TestCase):
    def get(self, key):
        from fnc.str_fnc import get_strTab
        return get_strTab(key, 0)

    def test_rows_and_texts(self):
        rows = cm.rows_of({'ports': [{'id': 4, 'state': 'locked', 'trips': 3, 'max_s': 60, 'source': 'dw',
                                      'last': {'held_s': 61.2, 'age_s': 130, 'result': 'released'}},
                                     {'id': 2, 'name': 'MD1ABC', 'state': 'bogus'}, {'id': True}, 'x']})
        self.assertEqual([r['id'] for r in rows], [2, 4])
        self.assertEqual(rows[0]['state'], 'off')
        self.assertEqual(cm.port_label(rows[0]), '2 MD1ABC')
        tag, text = cm.state_text(self.get, rows[1])
        self.assertEqual(tag, 'down')
        self.assertIn('3', text)
        self.assertIn('61.2', cm.last_text(self.get, rows[1]))
        self.assertIn('2 min', cm.last_text(self.get, rows[1]))
        self.assertEqual(cm.last_text(self.get, rows[0]), '')
        self.assertTrue(cm.can_release(rows[1]))
        self.assertFalse(cm.can_release(rows[0]))
        for state in cm.STATE_TAGS:
            with self.subTest(state):
                tag, text = cm.state_text(self.get, {'id': 1, 'state': state, 'max_s': 60, 'source': '6pack',
                                                     'pause_s': 12.5, 'trips': 1})
                self.assertTrue(text and '{' not in text)

    def test_texts_in_every_language(self):
        from cfg.string_tab_direwolf import STR_TABLE_DIREWOLF
        keys = [k for k in STR_TABLE_DIREWOLF if k.startswith('cg_') or k.startswith('t2e_carrier')
                or k == 't2e_err_carrier']
        self.assertGreaterEqual(len(keys), 25)
        for key in keys:
            with self.subTest(key):
                texts = STR_TABLE_DIREWOLF[key]
                self.assertEqual(len(texts), 11)
                self.assertTrue(all(t.strip() for t in texts))
                self.assertEqual(len({tuple(sorted(re.findall(r'\{[a-z_]*\}', t))) for t in texts}), 1)

    def test_settings_field(self):
        self.assertIn(('carrier_max', 'parm_carrier_max_s'), protocol_model.FIELDS)
        cfg = getNew_port_cfg()
        self.assertEqual(protocol_model.form_of(cfg)['carrier_max'], '60')
        for text, want, bad in (('0', 0, False), ('5', 5, False), ('600', 600, False), ('4', None, True),
                                ('601', None, True), ('x', None, True), ('60', None, False)):
            with self.subTest(text):
                new, errors = {}, []
                protocol_model.apply_to_cfg(new, cfg, dict(protocol_model.form_of(cfg), carrier_max=text), errors)
                self.assertEqual(bool(errors), bad)
                self.assertEqual(new.get('parm_carrier_max_s'), want)
        self.assertEqual(protocol_model.range_of('carrier_max'), (0, 600))

    def test_schema(self):
        from cfg.schema.lookup import find_in
        from cfg.schema.ax25 import ENTRIES
        entry = find_in(ENTRIES, 'port_cfgs.0.parm_carrier_max_s')
        self.assertEqual(entry['range'], (0, 600))
        self.assertTrue(entry['restart'])


class TestThreads(unittest.TestCase):
    def test_no_thread_without_stage2(self):
        before = {t.name for t in threading.enumerate()}
        port = Port(FakeManager(FakeInst()))
        with mock.patch('poptGPIO.edge_service.ptt_source', return_value='off'):
            port._cg_start()
        for _ in range(10):
            port._cg_round()
        self.assertFalse({t.name for t in threading.enumerate()} - before)
        port._cg_stop()


if __name__ == '__main__':
    unittest.main()
