"""
R41 TX confirmation, port part (ax25/ax25_ports/tx_confirm_port.py; spec doc/protokolle/TX_BESTAETIGUNG.md §3-§5a).
The real KissTCP driver against a fake KISS TNC, a fake process manager (log listener) and fake links that write
down on_frame_transmitted(). The lines are those of test_tx_confirm.py (Dire Wolf 1.6/1.7, '-d o').
"""
import time
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_ports import ax25Port as port_mod
from ax25.ax25_ports.ax25Port_KISS import KissTCP
from tests.test_kiss_params_live_r41 import FakeTnc, HOST, port_cfg
from tests.log_assert import assert_no_logs
from tests.test_tx_confirm import I0, I1, RR, UI, LINES

INSTANCE = 'dw1'


class FakeManager:
    """ ExtProcessManager as far as the port uses it: get_instance, log listeners """
    def __init__(self, argv=('direwolf', '-t', '0', '-d', 'o')):
        self.inst = SimpleNamespace(name=INSTANCE, spec=SimpleNamespace(argv=list(argv)))
        self.listeners = []

    def get_instance(self, name):
        return self.inst if name == INSTANCE else None

    def add_log_listener(self, cb):
        self.listeners.append(cb)

    def remove_log_listener(self, cb):
        self.listeners.remove(cb)

    def log(self, line, name=INSTANCE):
        for cb in list(self.listeners):
            cb(name, line)


class FakeConn:
    """ a link with the interface of DEV-AX25 (writes the calls down) """
    def __init__(self, modulo=8):
        self.modulo = modulo
        self.calls = []

    def on_frame_transmitted(self, frame_id, t_end, source):
        self.calls.append((frame_id, t_end, source))


class OldConn:
    """ a link before DEV-AX25 built the interface """
    modulo = 8


def fr(raw: bytes, conn=None):
    frame = SimpleNamespace(data_bytes=raw)
    if conn is not None:
        frame.tx_conn = conn
    return frame


class TestTxConfirmPort(unittest.TestCase):
    def setUp(self):
        self.tnc = FakeTnc()
        self.addCleanup(self.tnc.close)
        self.manager = FakeManager()

    def start(self, manager=None, **kw):
        kw.setdefault('parm_tx_confirm', 'ptt')
        kw.setdefault('parm_ext_instance', INSTANCE)
        kw.setdefault('parm_carrier_max_s', 0)      # R83 N3: the carrier protection's own listener is not counted here
        cfg = port_cfg('KISSTCP', (HOST, self.tnc.port), **kw)
        mgr = self.manager if manager is None else manager
        handler = SimpleNamespace(is_running=True, get_MH=None, get_ext_process=lambda: mgr,
                                  port_manager=SimpleNamespace(rx_echo={}, rx_echo_on=False))
        with mock.patch.object(port_mod, 'POPT_CFG', SimpleNamespace(get_port_CFG_fm_id=lambda _pid: cfg)):
            port = KissTCP(1, handler)
        self.addCleanup(port.close_device)
        self.assertTrue(port.device_is_running)
        return port

    def write(self, port, *frames):
        for frame in frames:
            port._tx_device(frame, 0)

    def test_ptt_end_reaches_the_link(self):
        port = self.start()
        self.assertIsNotNone(port._txc)
        conn = FakeConn()
        f0, f1 = fr(I0, conn), fr(I1, conn)
        self.write(port, f0, f1)
        self.assertEqual((f0.tx_frame_id, f1.tx_frame_id), (1, 2))
        self.manager.log('PTT 0 = 1')
        self.manager.log(LINES[I0])
        self.manager.log(LINES[I1])
        before = time.time()
        self.manager.log('PTT 0 = 0')
        port._txc_deliver()
        self.assertEqual([(fid, src) for fid, _t, src in conn.calls], [(1, 'ptt'), (2, 'ptt')])
        t_end = conn.calls[0][1]
        self.assertAlmostEqual(t_end, before, delta=1.0)          # time.time() base, not monotonic
        self.assertEqual(port._txc_map, {})

    def test_repeat_gets_a_new_frame_id(self):
        port = self.start()
        conn = FakeConn()
        frame = fr(I0, conn)
        self.write(port, frame)
        self.write(port, frame)
        self.assertEqual(frame.tx_frame_id, 2)
        self.assertEqual(sorted(port._txc_map), [1, 2])

    def test_link_frames_only_go_to_their_link(self):
        """ UI / digi frames have no link: matched by the tracker (keeps the order), handed to nobody """
        port = self.start()
        a, b = FakeConn(), FakeConn()
        self.write(port, fr(UI), fr(I0, a), fr(RR, b))
        for line in ('PTT 0 = 1', LINES[UI], LINES[I0], LINES[RR], 'PTT 0 = 0'):
            self.manager.log(line)
        port._txc_deliver()
        self.assertEqual([c[0] for c in a.calls], [2])
        self.assertEqual([c[0] for c in b.calls], [3])

    def test_time_limit_gives_none(self):
        port = self.start()
        conn = FakeConn()
        self.write(port, fr(I0, conn))
        port._txc.pop_confirms(now=time.monotonic() + 60)          # the limit ran out (no PTT line came)
        self.assertEqual(conn.calls, [])                            # results are taken by the port loop only
        self.write(port, fr(I1, conn))
        with mock.patch.object(port._txc, '_clock', lambda: time.monotonic() + 60):
            port._txc_deliver()
        self.assertEqual([(fid, t, src) for fid, t, src in conn.calls], [(2, None, 'none')])

    def test_link_without_the_interface(self):
        """ before DEV-AX25 built on_frame_transmitted: nothing is called, no error """
        port = self.start()
        self.write(port, fr(I0, OldConn()))
        for line in ('PTT 0 = 1', LINES[I0], 'PTT 0 = 0'):
            self.manager.log(line)
        with assert_no_logs(self, 'PoPT', level='WARNING'):
            port._txc_deliver()
        self.assertEqual(port._txc_map, {})

    def test_rx_round_delivers(self):
        """ the port loop's _rx() round hands the results on """
        port = self.start()
        conn = FakeConn()
        self.write(port, fr(I0, conn))
        for line in ('PTT 0 = 1', LINES[I0], 'PTT 0 = 0'):
            self.manager.log(line)
        port._rx()
        self.assertEqual([c[2] for c in conn.calls], ['ptt'])

    def test_restart_and_close_give_none(self):
        port = self.start()
        conn = FakeConn()
        self.write(port, fr(I0, conn))
        port._device_reopen()
        self.assertEqual(conn.calls, [(1, None, 'none')])
        self.assertIsNotNone(port._txc)
        self.assertEqual(len(self.manager.listeners), 1)
        self.write(port, fr(I1, conn))
        port.close_device()
        self.assertEqual(conn.calls[-1], (2, None, 'none'))
        self.assertEqual(self.manager.listeners, [])
        self.assertIsNone(port._txc)

    def test_carrier_protection_listens_too(self):
        """ R83 N3: a real KISS TCP port with the factory carrier protection hooks its own listener on the instance
            (once, also after a device restart) and takes it off when the port closes """
        from ax25.ax25_ports import carrier_guard
        self.addCleanup(carrier_guard.GUARDS.clear)
        with mock.patch('poptGPIO.edge_service.ptt_source', return_value='off'):
            port = self.start(parm_carrier_max_s=60)
            self.assertEqual(len(self.manager.listeners), 2)       # TX confirmation + carrier protection
            self.assertEqual(port.carrier_state()['source'], 'dw')
            port._device_reopen()
            self.assertEqual(len(self.manager.listeners), 2)
        self.assertIs(carrier_guard.guard_of(1), port._cg)
        port.close_device()
        self.assertEqual(self.manager.listeners, [])
        self.assertIsNone(carrier_guard.guard_of(1))

    def test_other_channel_not_confirmed(self):
        """ a multi channel slave writes through its master on another KISS channel: no frame_id """
        port = self.start()
        frame = fr(I0, FakeConn())
        port._tx_device(frame, 1)
        self.assertIsNone(frame.tx_frame_id)

    def test_no_id_when_the_tracker_declines(self):
        """ expect() False (tracker off, too many waiting): no id, so the link waits for nothing """
        port = self.start()
        conn = FakeConn()
        frame = fr(I0, conn)
        self.write(port, frame)
        self.assertEqual(frame.tx_frame_id, 1)
        with mock.patch.object(port._txc, 'expect', return_value=False):
            self.write(port, frame)
        self.assertIsNone(frame.tx_frame_id)
        self.assertEqual(sorted(port._txc_map), [1])

    def test_modulo_128_passed(self):
        port = self.start()
        with mock.patch.object(port._txc, 'expect', return_value=True) as expect:
            self.write(port, fr(I0, FakeConn(modulo=128)), fr(UI))
        self.assertEqual([c.args[3] for c in expect.call_args_list], [128, 8])

    def test_not_started(self):
        cases = (
            dict(parm_tx_confirm='off'),
            dict(parm_tx_confirm='queue_calc'),
            dict(parm_ext_instance=''),
            dict(parm_kiss_F_Duplex=1),
            dict(parm_ext_instance='other'),
        )
        for kw in cases:
            with self.subTest(**kw):
                port = self.start(**kw)
                self.assertIsNone(port._txc)
                frame = fr(I0, FakeConn())
                self.write(port, frame)
                self.assertFalse(hasattr(frame, 'tx_frame_id'))
                port.close_device()
        with self.subTest('no -d o'):
            port = self.start(manager=FakeManager(argv=('direwolf', '-t', '0')))
            self.assertIsNone(port._txc)
        with self.subTest('no manager'):
            port = self.start(manager=None)
            # handler returns None for the manager: no confirmation, the port runs
            self.assertTrue(port.device_is_running)

    def test_no_ptt_lines_is_only_debug(self):
        """ R42: 'ptt' is the default, so an instance without -d o must not log at INFO or above """
        port = self.start(manager=FakeManager(argv=('direwolf', '-t', '0')))
        self.assertIsNone(port._txc)
        with assert_no_logs(self, 'PoPT', level='INFO'):
            port._txc_start()
        with self.assertLogs('PoPT', level='DEBUG') as cm:
            port._txc_start()
        self.assertTrue(any('writes no PTT lines' in r.getMessage() and r.levelname == 'DEBUG'
                            for r in cm.records), cm.output)
        self.assertIsNone(port._txc)

    def test_default_is_off(self):
        cfg = port_cfg('KISSTCP', (HOST, self.tnc.port), parm_ext_instance=INSTANCE,
                       parm_carrier_max_s=0)        # R83 N3: the carrier protection's listener is counted elsewhere
        handler = SimpleNamespace(is_running=True, get_MH=None, get_ext_process=lambda: self.manager,
                                  port_manager=SimpleNamespace(rx_echo={}, rx_echo_on=False))
        with mock.patch.object(port_mod, 'POPT_CFG', SimpleNamespace(get_port_CFG_fm_id=lambda _pid: cfg)):
            port = KissTCP(1, handler)
        self.addCleanup(port.close_device)
        self.assertIsNone(port._txc)
        self.assertEqual(self.manager.listeners, [])



class TestIsFramePending(unittest.TestCase):
    """ R41 §7a: the link asks the port when T1 runs out (pull); only True holds T1 """
    setUp = TestTxConfirmPort.setUp
    start = TestTxConfirmPort.start
    write = TestTxConfirmPort.write

    def test_waiting_then_on_air_then_confirmed(self):
        port = self.start()
        conn = FakeConn()
        frame = fr(I0, conn)
        self.write(port, frame)
        fid = frame.tx_frame_id
        self.assertIs(port.is_frame_pending(fid), True)            # at the TNC (busy channel)
        self.manager.log('DCD 0 = 1')
        self.assertIs(port.is_frame_pending(fid), True)
        self.manager.log('DCD 0 = 0')
        self.manager.log('PTT 0 = 1')
        self.manager.log(LINES[I0])
        self.assertIs(port.is_frame_pending(fid), False)           # on air
        self.manager.log('PTT 0 = 0')
        port._txc_deliver()
        self.assertIsNone(port.is_frame_pending(fid))              # confirmed: not known any more
        self.assertEqual([c[2] for c in conn.calls], ['ptt'])

    def test_none_ends_the_wait(self):
        port = self.start()
        frame = fr(I0, FakeConn())
        self.write(port, frame)
        with mock.patch.object(port._txc, '_clock', lambda: time.monotonic() + 200):
            port._txc_deliver()
        self.assertIsNone(port.is_frame_pending(frame.tx_frame_id))

    def test_repeat_old_id_not_pending(self):
        """ the link asks with the current id of its anchor; the old one of a repeat says nothing """
        port = self.start()
        frame = fr(I0, FakeConn())
        self.write(port, frame)
        old = frame.tx_frame_id
        self.manager.log('PTT 0 = 1')
        self.manager.log(LINES[I0])
        self.write(port, frame)
        self.assertIs(port.is_frame_pending(old), False)              # the first write is on the air
        self.assertIs(port.is_frame_pending(frame.tx_frame_id), True)

    def test_unknown_cases_are_none(self):
        port = self.start()
        self.assertIsNone(port.is_frame_pending(None))
        port._txc.enabled = False
        self.assertIsNone(port.is_frame_pending(1))
        port._txc.enabled = True
        with mock.patch.object(port, '_txc', SimpleNamespace(enabled=True)):     # tracker without is_waiting()
            self.assertIsNone(port.is_frame_pending(1))
        with self.subTest('restart'):
            frame = fr(I0, FakeConn())
            self.write(port, frame)
            port._device_reopen()
            self.assertIsNone(port.is_frame_pending(frame.tx_frame_id))

    def test_port_without_tracker(self):
        port = self.start(parm_tx_confirm='off')
        self.assertIsNone(port.is_frame_pending(1))

    def test_error_in_tracker_is_none(self):
        port = self.start()
        with mock.patch.object(port._txc, 'is_waiting', side_effect=RuntimeError('x')):
            self.assertIsNone(port.is_frame_pending(1))

    def test_no_io(self):
        """ only stored state: nothing is written to the TNC """
        port = self.start()
        self.write(port, fr(I0, FakeConn()))
        end = time.monotonic() + 5                                  # the written frame has arrived
        while time.monotonic() < end and I0[:7] not in self.tnc.data(0):
            time.sleep(0.01)
        before = self.tnc.data(0)
        for _ in range(5):
            port.is_frame_pending(1)
        time.sleep(0.05)
        self.assertEqual(self.tnc.data(0), before)



class TestChannelBusy(unittest.TestCase):
    """ spec section 5c (P99 B): the link asks the port how long another station has held the channel (pull) """
    setUp = TestTxConfirmPort.setUp
    start = TestTxConfirmPort.start
    write = TestTxConfirmPort.write

    def test_free_busy_free(self):
        port = self.start()
        self.assertIsNone(port.channel_busy_s())
        now = [time.monotonic()]
        with mock.patch.object(port._txc, '_clock', lambda: now[0]):
            self.manager.log('DCD 0 = 1')
            now[0] += 2.0
            busy = port.channel_busy_s()
            self.assertIsInstance(busy, float)
            self.assertGreaterEqual(busy, 1.9)
            self.manager.log('DCD 0 = 0')
            self.assertIsNone(port.channel_busy_s())

    def test_other_channel_and_own_ptt_are_free(self):
        port = self.start()
        self.manager.log('DCD 1 = 1')
        self.manager.log('PTT 0 = 1')
        self.assertIsNone(port.channel_busy_s())

    def test_other_instance_is_free(self):
        port = self.start()
        self.manager.log('DCD 0 = 1', name='dw2')
        self.assertIsNone(port.channel_busy_s())

    def test_stuck_dcd_is_none(self):
        port = self.start()
        self.manager.log('DCD 0 = 1')
        with mock.patch.object(port._txc, '_clock', lambda: time.monotonic() + 10000):
            self.assertIsNone(port.channel_busy_s())

    def test_restart_and_close_clear_it(self):
        port = self.start()
        self.manager.log('DCD 0 = 1')
        self.assertIsNotNone(port.channel_busy_s())
        port._device_reopen()
        self.assertIsNone(port.channel_busy_s())
        self.manager.log('DCD 0 = 1')
        port.close_device()
        self.assertIsNone(port.channel_busy_s())

    def test_unknown_cases_are_none(self):
        port = self.start()
        self.manager.log('DCD 0 = 1')
        port._txc.enabled = False
        self.assertIsNone(port.channel_busy_s())
        port._txc.enabled = True
        with mock.patch.object(port, '_txc', SimpleNamespace(enabled=True)):     # tracker without channel_busy()
            self.assertIsNone(port.channel_busy_s())
        with mock.patch.object(port._txc, 'channel_busy', side_effect=RuntimeError('x')):
            self.assertIsNone(port.channel_busy_s())

    def test_port_without_tracker(self):
        port = self.start(parm_tx_confirm='off')
        self.manager.log('DCD 0 = 1')
        self.assertIsNone(port.channel_busy_s())

    def test_no_io(self):
        """ only stored state: nothing is written to the TNC """
        port = self.start()
        self.write(port, fr(I0, FakeConn()))
        end = time.monotonic() + 5
        while time.monotonic() < end and I0[:7] not in self.tnc.data(0):
            time.sleep(0.01)
        before = self.tnc.data(0)
        self.manager.log('DCD 0 = 1')
        for _ in range(5):
            port.channel_busy_s()
        time.sleep(0.05)
        self.assertEqual(self.tnc.data(0), before)



class TestDcdSource(unittest.TestCase):
    """ P99 B step 2: parm_dcd_source picks where channel_busy_s() answers from (dw_lines | gpio | off) """
    setUp = TestTxConfirmPort.setUp
    start = TestTxConfirmPort.start
    PIN = 26

    def gpio(self, port, busy=None, port_id=None):
        """ the edge service of DEV-Direwolf with fake inputs (no hardware) for this port """
        from poptGPIO import edge_service as es
        from tests.test_gpio_edge_service_p99 import FakeInputs
        fake = FakeInputs()
        cfg = dict(parm_dcd_source='gpio', parm_dcd_gpio_pin=self.PIN)
        pid = port.port_id if port_id is None else port_id
        self.assertIsNotNone(es.start_edge_inputs({pid: cfg}, make_inputs=lambda: fake))
        self.addCleanup(es.stop_edge_inputs, 0.1)
        fake.busy[self.PIN] = busy
        return fake

    def test_gpio_without_tracker(self):
        """ a hardware KISS TNC: no managed Dire Wolf, the busy answer comes from the GPIO input """
        port = self.start(parm_tx_confirm='off', parm_dcd_source='gpio', parm_dcd_gpio_pin=self.PIN)
        self.assertIsNone(port._txc)
        self.assertIsNone(port.channel_busy_s())                       # no service
        fake = self.gpio(port, busy=1.5)
        self.assertEqual(port.channel_busy_s(), 1.5)
        fake.busy[self.PIN] = None
        self.assertIsNone(port.channel_busy_s())                       # idle

    def test_gpio_ignores_dire_wolf_lines(self):
        port = self.start(parm_dcd_source='gpio', parm_dcd_gpio_pin=self.PIN)
        self.assertIsNotNone(port._txc)
        self.gpio(port, busy=None)
        self.manager.log('DCD 0 = 1')
        self.assertIsNone(port.channel_busy_s())

    def test_gpio_of_another_port_is_none(self):
        port = self.start(parm_tx_confirm='off', parm_dcd_source='gpio', parm_dcd_gpio_pin=self.PIN)
        self.gpio(port, busy=2.0, port_id=port.port_id + 1)
        self.assertIsNone(port.channel_busy_s())

    def test_gpio_stuck_and_error_are_none(self):
        from poptGPIO import edge_service as es
        port = self.start(parm_tx_confirm='off', parm_dcd_source='gpio', parm_dcd_gpio_pin=self.PIN)
        self.gpio(port, busy=es.BUSY_MAX_S + 1)
        self.assertIsNone(port.channel_busy_s())
        with mock.patch.object(es, 'edge_busy_s', side_effect=RuntimeError('x')):
            self.assertIsNone(port.channel_busy_s())

    def test_refused_gpio_falls_back_to_dw_lines(self):
        """ 158a92a6e: the core refused the port's input (here a bus pin): dcd_source() says 'dw_lines' """
        from poptGPIO import edge_service as es
        from poptGPIO.pin_check import BUS_PINS
        from tests.test_gpio_edge_service_p99 import FakeInputs
        pin = sorted(BUS_PINS)[0]
        port = self.start(parm_dcd_source='gpio', parm_dcd_gpio_pin=pin)
        cfg = dict(parm_PortNr=port.port_id, parm_dcd_source='gpio', parm_dcd_gpio_pin=pin)
        es.start_edge_inputs({port.port_id: cfg}, make_inputs=FakeInputs)
        self.addCleanup(es.stop_edge_inputs, 0.1)
        self.assertIn(port.port_id, es.dcd_fallbacks())
        self.assertIsNone(port.channel_busy_s())
        self.manager.log('DCD 0 = 1')
        self.assertIsNotNone(port.channel_busy_s())                     # Dire Wolf's lines answer

    def test_off_is_never_busy(self):
        port = self.start(parm_dcd_source='off')
        self.manager.log('DCD 0 = 1')
        self.assertIsNone(port.channel_busy_s())

    def test_missing_or_unknown_is_dw_lines(self):
        for value in (None, 'squelch'):
            with self.subTest(value=value):
                kw = {} if value is None else dict(parm_dcd_source=value)
                port = self.start(**kw)
                self.manager.log('DCD 0 = 1')
                self.assertIsNotNone(port.channel_busy_s())
                self.manager.log('DCD 0 = 0')
                port.close_device()


if __name__ == '__main__':
    unittest.main()
