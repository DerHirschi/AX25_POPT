"""
R79 S2 (KOORDINATION>DIREWOLF-34, SECURITY>DIREWOLF-33): TX confirmation from the radio's PTT line on a GPIO input
(parm_tx_confirm 'gpio'): edge history and flood guard (gpio_edges), PTT inputs in edge_service, the time matcher
(poptGPIO/ptt_confirm.py), the port part, the port settings and the texts. Fake inputs, no hardware, MD<n>xxx.
"""
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from poptGPIO import edge_service as es
from poptGPIO import gpio_edges as ge
from poptGPIO.ptt_confirm import GpioTxConfirm, SOURCE_GPIO, SOURCE_GPIO_POLL
from core.ext_process.tx_confirm import SOURCE_NONE

PIN, DCD_PIN = 22, 27


class FakeInputs:
    """ edge inputs with scripted PTT changes (on, t) per pin """
    def __init__(self, refuse=()):
        self.added, self.removed, self.refuse = [], [], set(refuse)
        self.hist = {}
        self.flooded = {}
        self.source = 'gpio'
        self.last_error = None

    def add(self, pin, active_low, debounce_ms, hold_ms):
        self.added.append((pin, active_low, debounce_ms, hold_ms))
        if pin in self.refuse:
            self.last_error = 'EBUSY'
            return None
        self.hist.setdefault(pin, [])
        return self.source

    def remove(self, pin, timeout=1.0):
        self.removed.append(pin)
        self.hist.pop(pin, None)
        return True

    def start(self):
        pass

    def stop(self, timeout=2.0):
        return True

    def busy_s(self, pin):
        return None

    def changes(self, pin, since=0):
        if pin not in self.hist:
            return None
        hist = self.hist[pin]
        return hist[since:], len(hist), False, self.source


def ptt_port(pin=PIN, **kw):
    cfg = dict(parm_tx_confirm='gpio', parm_ptt_gpio_pin=pin)
    cfg.update(kw)
    return cfg


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


# ------------------------------------------------------------------ gpio_edges
class EdgeHistory(unittest.TestCase):
    def test_changes_in_order_and_lost(self):
        tr = ge.EdgeTracker(active_low=False, debounce_s=0.0, hold_s=0.0)
        tr.seed(0, 0.0)
        for i in range(1, ge.CHANGES_MAX + 11):
            tr.feed(i % 2, float(i))
            tr.state(float(i))
        got, edges, lost = tr.changes_since(0)
        self.assertEqual(edges, ge.CHANGES_MAX + 10)
        self.assertTrue(lost)
        self.assertEqual(len(got), ge.CHANGES_MAX)
        got, _e, lost = tr.changes_since(edges - 2)
        self.assertEqual((got, lost), ([(False, float(edges - 1)), (True, float(edges))], False)
                         if edges % 2 else ([(True, float(edges - 1)), (False, float(edges))], False))
        self.assertEqual(tr.changes_since(edges), ([], edges, False))

    def test_flood_after_five_hot_seconds(self):
        tr = ge.EdgeTracker()
        t, level = 0.0, 0
        for _i in range((ge.FLOOD_PER_S + 10) * (ge.FLOOD_S + 1)):
            level ^= 1
            tr.feed(level, t)
            t += 1.0 / (ge.FLOOD_PER_S + 10)
        self.assertTrue(tr.flooded)

    def test_no_flood_below_the_limit_or_with_a_pause(self):
        tr = ge.EdgeTracker()
        t, level = 0.0, 0
        for _i in range(40 * 20):                    # 40 changes per second, 20 s
            level ^= 1
            tr.feed(level, t)
            t += 1.0 / 40
        self.assertFalse(tr.flooded)
        tr = ge.EdgeTracker()
        t = 0.0
        for burst in range(ge.FLOOD_S + 2):          # hot seconds with a quiet second between them
            for _i in range(ge.FLOOD_PER_S + 10):
                level ^= 1
                tr.feed(level, t)
                t += 1.0 / (ge.FLOOD_PER_S + 10)
            t += 1.5
        self.assertFalse(tr.flooded)

    def test_polled_line_without_change_is_no_flood(self):
        tr = ge.EdgeTracker()
        for i in range(100 * 10):                    # polled every 10 ms, level stands
            tr.feed(1, i * 0.01)
        self.assertFalse(tr.flooded)

    def test_flooded_line_is_closed(self):
        closed = []
        inputs = ge.EdgeInputs(chip=('/dev/null', 'x'), opener=lambda *_a: 3, ioctl=lambda *_a: 0,
                               closer=closed.append, clock=lambda: 7.0)
        ln = ge._Line(PIN, 42, ge.EdgeTracker(), 'gpio')
        ln.tracker.flooded = True
        inputs._lines[PIN] = ln
        with self.assertLogs(level='WARNING'):
            inputs._check_flood(ln)
        self.assertEqual(closed, [42])
        self.assertEqual(inputs.flooded, {PIN: 7.0})
        self.assertIsNone(inputs.changes(PIN))
        self.assertIsNone(inputs.state(PIN))

    def test_changes_of_an_input(self):
        clock = Clock()
        inputs = ge.EdgeInputs(chip=('/dev/null', 'x'), opener=lambda *_a: 3, ioctl=lambda *_a: 0,
                               closer=lambda _fd: None, clock=clock)
        ln = ge._Line(PIN, 42, ge.EdgeTracker(debounce_s=0.005, hold_s=0.0), 'gpio_poll')
        ln.tracker.seed(0, 100.0)
        inputs._lines[PIN] = ln
        ln.tracker.feed(1, 100.1)
        clock.t = 100.2
        self.assertEqual(inputs.changes(PIN, 0), ([(True, 100.1)], 1, False, 'gpio_poll'))


# ------------------------------------------------------------------ edge_service
class Service(unittest.TestCase):
    def tearDown(self):
        es.stop_edge_inputs(0.1)

    def test_cfg_and_bounds(self):
        self.assertEqual(es.ptt_gpio_cfg(ptt_port()), dict(pin=PIN, active_low=True, debounce_ms=5))
        self.assertIsNone(es.ptt_gpio_cfg({}))                                  # old config: as before
        self.assertIsNone(es.ptt_gpio_cfg(ptt_port(parm_tx_confirm='ptt')))
        for bad in (-1, 512, 'x', True, None):
            self.assertIsNone(es.ptt_gpio_cfg(ptt_port(bad)), bad)                # never another line
        for bad in (-1, 1001, 2.5, True, '5'):
            self.assertIsNone(es.ptt_gpio_cfg(ptt_port(parm_ptt_gpio_debounce_ms=bad)), bad)
        self.assertEqual(es.ptt_gpio_cfg(ptt_port('GPIO22', parm_ptt_gpio_active_low=False))['active_low'],
                         False)

    def test_pin_problems(self):
        ports = {1: dict(ptt_port(), parm_dcd_source='gpio', parm_dcd_gpio_pin=DCD_PIN), 2: ptt_port(23)}
        self.assertEqual(es.ptt_pin_problems(1, PIN, ports), [])                  # its own pin
        self.assertEqual(es.ptt_pin_problems(1, DCD_PIN, ports), ['port 1'])      # its own DCD input
        self.assertEqual(es.ptt_pin_problems(1, 23, ports), ['port 2 PTT'])
        self.assertEqual(es.dcd_pin_problems(3, PIN, ports), ['port 1 PTT'])
        self.assertEqual(es.ptt_pin_problems(3, 17, {}, dw_pins=[17]), ['dire_wolf'])
        self.assertIn('bus', es.ptt_pin_problems(3, 2, {}))
        self.assertEqual(es.ptt_pin_problems(3, -1, {}), ['pin'])
        self.assertEqual(es.dcd_users(PIN, ports), ['port 1 PTT'])
        self.assertEqual(es.dcd_users(DCD_PIN, ports), ['port 1'])
        self.assertIn('port 2 PTT', es.remote_conflicts(23, port_cfgs=ports))

    def test_start_takes_the_ptt_input_without_hold(self):
        fake = FakeInputs()
        svc = es.start_edge_inputs({1: ptt_port(parm_ptt_gpio_debounce_ms=8)}, make_inputs=lambda: fake)
        self.assertIsNotNone(svc)
        self.assertEqual(fake.added, [(PIN, True, 8, 0)])
        self.assertEqual(svc.ptt_ports(), {1: PIN})
        self.assertEqual(es.ptt_source(dict(ptt_port(), parm_PortNr=1)), 'gpio')
        fake.hist[PIN] += [(True, 1.0), (False, 2.0)]
        self.assertEqual(es.edge_ptt_changes(1, 1), ([(False, 2.0)], 2, False, 'gpio'))
        self.assertIsNone(es.edge_ptt_changes(2, 0))

    def test_refused_ptt_input_falls_back_to_off(self):
        fake = FakeInputs()
        ports = {1: dict(ptt_port(DCD_PIN), parm_PortNr=1),
                 2: dict(parm_PortNr=2, parm_dcd_source='gpio', parm_dcd_gpio_pin=DCD_PIN)}
        with self.assertLogs(level='WARNING') as cm:
            es.start_edge_inputs(ports, make_inputs=lambda: fake)
        self.assertIn('PTT GPIO 27 not used (port 2)', '\n'.join(cm.output))
        self.assertEqual(es.ptt_source(ports[1]), 'off')
        self.assertIn(1, es.ptt_fallbacks())
        self.assertIn(2, es.dcd_fallbacks())                 # both refused: each names the other
        with mock.patch('core.security.setup_check.hint', side_effect=lambda *a, **k: a[2]):
            hints = es.setup_hints()
        self.assertTrue(any('PTT input 27' in h and 'without TX confirmation' in h for h in hints), hints)

    def test_kernel_refusal_and_flood(self):
        fake = FakeInputs(refuse={PIN})
        ports = {1: dict(ptt_port(), parm_PortNr=1)}
        with self.assertLogs(level='WARNING'):
            self.assertIsNone(es.start_edge_inputs(ports, make_inputs=lambda: fake))
        self.assertEqual(es.ptt_fallbacks()[1]['why'], ['busy'])
        fake = FakeInputs()
        es.start_edge_inputs(ports, make_inputs=lambda: fake)
        fake.flooded[PIN] = 1.0
        with self.assertLogs(level='WARNING'):
            self.assertIsNone(es.edge_ptt_changes(1, 0))
        self.assertEqual(es.ptt_fallbacks()[1]['why'], ['flood'])
        self.assertEqual(es.ptt_source(ports[1]), 'off')

    def test_dcd_flood_falls_back_to_dw_lines(self):
        fake = FakeInputs()
        ports = {1: dict(parm_PortNr=1, parm_dcd_source='gpio', parm_dcd_gpio_pin=DCD_PIN)}
        es.start_edge_inputs(ports, make_inputs=lambda: fake)
        fake.flooded[DCD_PIN] = 1.0
        with self.assertLogs(level='WARNING'):
            self.assertIsNone(es.edge_busy_s(1))
        self.assertEqual(es.dcd_source(ports[1]), 'dw_lines')

    def test_automation_takes_the_ptt_pin(self):
        fake = FakeInputs()
        ports = {1: dict(ptt_port(), parm_PortNr=1)}
        es.start_edge_inputs(ports, make_inputs=lambda: fake)
        with self.assertLogs(level='WARNING'):
            self.assertEqual(es.yield_pins([PIN]), [1])
        self.assertEqual(fake.removed, [PIN])
        self.assertEqual(es.ptt_source(ports[1]), 'off')

    def test_dire_wolf_keys_ptt_gpio(self):
        ext = [dict(name='dw1', profile='direwolf', conf_mode='popt', gen=dict(ptt_type='gpio', ptt_gpio=25)),
               dict(name='dw2', profile='direwolf', conf_mode='own', gen=dict(ptt_type='gpio', ptt_gpio=24)),
               dict(name='dw3', profile='direwolf', conf_mode='popt', gen=dict(ptt_type='serial'))]
        self.assertTrue(es.dw_keys_ptt_gpio('dw1', ext))
        self.assertFalse(es.dw_keys_ptt_gpio('dw2', ext))       # own conf: the pin check of its pins decides
        self.assertFalse(es.dw_keys_ptt_gpio('dw3', ext))
        self.assertFalse(es.dw_keys_ptt_gpio('', ext))


# ------------------------------------------------------------------ ptt_confirm
class Tracker(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.hist = []
        self.src = 'gpio'
        self.gone = False
        self.tc = GpioTxConfirm(self.reader, name='t', clock=self.clock)
        self.tc.pop_confirms()                       # first read: takes the count

    def reader(self, since):
        if self.gone:
            return None
        return self.hist[since:], len(self.hist), False, self.src

    def edge(self, on, dt=0.0):
        self.clock.t += dt
        self.hist.append((on, self.clock.t))

    def test_one_transmission(self):
        self.assertTrue(self.tc.expect(1, b'x', airtime_s=0.5))
        self.assertTrue(self.tc.expect(2, b'x', airtime_s=0.5))
        self.assertIs(self.tc.is_waiting(1), True)
        self.edge(True, 0.3)
        self.assertEqual(self.tc.pop_confirms(), [])
        self.assertIs(self.tc.is_waiting(1), False)              # on the air
        self.edge(False, 1.0)
        t_end = self.clock.t
        self.assertEqual([tuple(c) for c in self.tc.pop_confirms()], [(1, t_end, SOURCE_GPIO),
                                                                      (2, t_end, SOURCE_GPIO)])
        self.assertEqual(self.tc.pending(), 0)

    def test_poll_source_is_named(self):
        self.src = 'gpio_poll'
        self.tc.expect(1, b'x')
        self.edge(True, 0.1)
        self.edge(False, 0.5)
        self.assertEqual(self.tc.pop_confirms()[0].source, SOURCE_GPIO_POLL)

    def test_frame_written_while_on_gets_none(self):
        self.tc.expect(1, b'x')
        self.edge(True, 0.1)
        self.tc.pop_confirms()
        self.clock.t += 0.1
        self.tc.expect(2, b'x')                                  # PTT already on
        self.edge(False, 0.5)
        got = {c.frame_id: c.source for c in self.tc.pop_confirms()}
        self.assertEqual(got, {1: SOURCE_GPIO, 2: SOURCE_NONE})
        self.assertEqual(self.tc.stats['during'], 1)

    def test_written_after_the_end_waits_for_the_next(self):
        self.edge(True, 0.1)
        self.edge(False, 0.5)                                    # another source (beacon): nothing of ours
        self.clock.t += 0.1
        self.tc.expect(1, b'x')
        self.assertEqual(self.tc.pop_confirms(), [])
        self.edge(True, 0.1)
        self.edge(False, 0.5)
        self.assertEqual([c.frame_id for c in self.tc.pop_confirms()], [1])

    def test_too_short_transmission_and_switch_off(self):
        for i in range(3):
            self.tc.expect(i, b'x', airtime_s=2.0)
            self.edge(True, 0.1)
            self.edge(False, 0.2)                               # 0.2 s for 2 s of frames: not ours
            self.assertEqual([c.source for c in self.tc.pop_confirms()], [SOURCE_NONE])
        self.assertFalse(self.tc.enabled)
        self.assertFalse(self.tc.expect(9, b'x'))
        self.assertEqual(self.tc.stats['short'], 3)

    def test_time_limit_and_stuck_line(self):
        self.tc.expect(1, b'x')
        self.clock.t += 10.0
        self.assertEqual([c.source for c in self.tc.pop_confirms()], [SOURCE_NONE])
        self.assertTrue(self.tc.enabled)                         # never on the air: no failure
        self.tc.expect(2, b'x')
        self.edge(True, 0.1)
        self.clock.t += 10.0                                     # PTT never goes off
        self.assertEqual([c.source for c in self.tc.pop_confirms()], [SOURCE_NONE])
        self.assertEqual(self.tc._fails, 1)

    def test_input_gone_switches_off(self):
        self.tc.expect(1, b'x')
        self.gone = True
        with self.assertLogs(level='INFO'):
            self.assertEqual([c.source for c in self.tc.pop_confirms()], [SOURCE_NONE])
        self.assertIsNone(self.tc.is_waiting(1))

    def test_lost_changes_end_the_transmission(self):
        tc = GpioTxConfirm(lambda since: ([(False, self.clock.t)], since + 5, True, 'gpio'), clock=self.clock)
        tc.pop_confirms()
        tc.expect(1, b'x')
        tc._on_t = self.clock.t - 1.0
        tc._pending[0].on_air = True
        self.assertEqual([c.source for c in tc.pop_confirms()], [SOURCE_NONE])
        self.assertGreaterEqual(tc.stats['lost'], 1)     # every read here says lost

    def test_old_changes_before_the_start_do_not_count(self):
        hist = [(True, 1.0), (False, 2.0)]
        tc = GpioTxConfirm(lambda since: (hist[since:], len(hist), False, 'gpio'), clock=self.clock)
        tc.expect(1, b'x')
        self.assertEqual(tc.pop_confirms(), [])
        self.assertIs(tc.is_waiting(1), True)

    def test_reset(self):
        self.tc.expect(1, b'x')
        self.tc.reset()
        self.assertEqual(self.tc.pending(), 0)
        self.assertTrue(self.tc.enabled)


# ------------------------------------------------------------------ port part
class Port(unittest.TestCase):
    def setUp(self):
        from tests.test_tx_confirm_port import TestTxConfirmPort
        self.h = TestTxConfirmPort('test_ptt_end_reaches_the_link')
        self.h.setUp()
        self.addCleanup(self.h.doCleanups)
        self.addCleanup(es.stop_edge_inputs, 0.1)

    def test_gpio_source_without_instance(self):
        from tests.test_tx_confirm_port import FakeConn, fr, I0
        fake = FakeInputs()
        es.start_edge_inputs({1: dict(ptt_port(), parm_PortNr=1)}, make_inputs=lambda: fake)
        with mock.patch('cfg.popt_config.POPT_CFG', SimpleNamespace(get_ext_process_cfg=lambda: [])):
            port = self.h.start(parm_tx_confirm='gpio', parm_ext_instance='', parm_ptt_gpio_pin=PIN)
        self.assertIsInstance(port._txc, GpioTxConfirm)
        conn = FakeConn()
        frame = fr(I0, conn)
        port._tx_device(frame, 0)
        self.assertEqual(frame.tx_frame_id, 1)
        import time
        now = time.monotonic()
        fake.hist[PIN] += [(True, now + 0.01), (False, now + 0.5)]
        port._txc_deliver()
        self.assertEqual([(fid, src) for fid, _t, src in conn.calls], [(1, 'gpio')])

    def test_refused_when_dire_wolf_keys_gpio(self):
        fake = FakeInputs()
        es.start_edge_inputs({1: dict(ptt_port(), parm_PortNr=1)}, make_inputs=lambda: fake)
        ext = [dict(name='dw', profile='direwolf', conf_mode='popt', gen=dict(ptt_type='gpio', ptt_gpio=25))]
        with mock.patch('cfg.popt_config.POPT_CFG', SimpleNamespace(get_ext_process_cfg=lambda: ext)), \
                self.assertLogs(level='WARNING'):
            port = self.h.start(parm_tx_confirm='gpio', parm_ext_instance='dw', parm_ptt_gpio_pin=PIN)
        self.assertIsNone(port._txc)

    def test_no_service_no_tracker(self):
        port = self.h.start(parm_tx_confirm='gpio', parm_ext_instance='', parm_ptt_gpio_pin=-1)
        self.assertIsNone(port._txc)


# ------------------------------------------------------------------ remote (SECURITY>DIREWOLF-33 MUSS 1)
class RemoteDevice(unittest.TestCase):
    """ parm_ptt_gpio_pin is a device field like parm_dcd_gpio_pin: a change from the net needs remote_system """
    def setUp(self):
        from tests.test_rights_port_devices_r71 import TestPortDevicesFromTheNet
        self.h = TestPortDevicesFromTheNet('test_gpio_dcd_input')
        self.h.setUp()
        self.addCleanup(self.h.doCleanups)

    def test_ptt_pin_needs_remote_system(self):
        from core.ui_port import net_admin
        from core.ui_port.leaks import REDACTED
        h = self.h
        self.assertEqual(net_admin.port_devices(dict(ptt_port(), parm_PortTyp='KISSTCP')),
                         {'parm_ptt_gpio_pin': str(PIN)})
        h.assertRemoteSystem(lambda v: v[0].update(parm_tx_confirm='gpio', parm_ptt_gpio_pin=PIN))
        h.stored[0].update(parm_tx_confirm='gpio', parm_ptt_gpio_pin=PIN)
        h.assertRemoteSystem(lambda v: v[0].update(parm_ptt_gpio_pin=23))                    # another pin
        h.assertRemoteSystem(lambda v: v[1].update(parm_tx_confirm='gpio', parm_ptt_gpio_pin=PIN))  # other port
        for change in (lambda v: v[0].update(parm_tx_confirm='off'),                          # off: always
                       lambda v: v[0].update(parm_ptt_gpio_pin=-1),                           # emptied
                       lambda v: v[0].update(parm_ptt_gpio_pin=PIN),                          # the same value
                       lambda v: v[0].update(parm_ptt_gpio_pin=REDACTED),                     # '***' kept
                       lambda v: v[0].update(parm_ptt_gpio_debounce_ms=9),
                       lambda v: v[1].update(parm_ptt_gpio_pin=23)):                          # source not gpio
            with self.subTest():
                self.assertEqual(h.refused(change), '')


# ------------------------------------------------------------------ settings
class Settings(unittest.TestCase):
    def pm(self):
        from gui.settings.port_settings import protocol_model
        return protocol_model

    def test_pin_switches_tx_confirm(self):
        pm = self.pm()
        cfg = {'parm_tx_confirm': 'ptt'}
        form = pm.form_of(cfg)
        self.assertEqual(form['ptt_pin'], '-1')
        new = {}
        pm.apply_ptt(new, cfg, dict(form, ptt_pin='22'))
        self.assertEqual(new, {'parm_tx_confirm': 'gpio'})
        new = {}
        pm.apply_ptt(new, dict(cfg, parm_tx_confirm='gpio', parm_ptt_gpio_pin=22), dict(form, ptt_pin='-1'))
        self.assertEqual(new, {'parm_tx_confirm': 'off'})
        new = {}
        pm.apply_ptt(new, cfg, dict(form, ptt_pin='-1'))                  # unchanged: the Dire Wolf tab decides
        self.assertEqual(new, {})

    def test_dire_wolf_tab_does_not_undo_the_pin(self):
        from gui.settings.port_settings import model
        new = {'parm_tx_confirm': 'gpio'}
        model._collect_tx_confirm({'parm_tx_confirm': 'ptt'}, {'direwolf': {'port_tx_confirm': 'ptt'}}, new)
        self.assertEqual(new, {'parm_tx_confirm': 'gpio'})
        new = {'parm_tx_confirm': 'gpio'}
        model._collect_tx_confirm({'parm_tx_confirm': 'ptt'}, {'direwolf': {'port_tx_confirm': 'off'}}, new)
        self.assertEqual(new, {'parm_tx_confirm': 'off'})               # changed there: that wins
        self.assertIn('gpio', model.tx_confirm_choices({'parm_tx_confirm': 'gpio'}))

    def test_pin_errors(self):
        pm = self.pm()
        cfg = {'parm_PortNr': 1}
        ports = {2: ptt_port(23)}
        texts = {'t2e_ptt_why_port': 'PTT of {}', 't2e_err_dcd_pin': '{}: {}'}

        def get(key):
            return texts.get(key, key)
        form = dict(pm.form_of(cfg), ptt_pin='23')
        self.assertEqual(pm.ptt_pin_errors(1, form, cfg, ports, get=get), [('ptt_pin', 't2e_err_dcd_pin',
                                                                            ('23', 'PTT of 2'))])
        self.assertEqual(pm.ptt_pin_errors(1, dict(form, ptt_pin='24'), cfg, ports, get=get), [])
        self.assertEqual(pm.ptt_pin_errors(1, dict(form, ptt_pin='-1'), cfg, ports, get=get), [])
        ext = [dict(name='dw', profile='direwolf', conf_mode='popt', gen=dict(ptt_type='gpio', ptt_gpio=25))]
        self.assertEqual(pm.ptt_pin_errors(1, dict(form, ptt_pin='24'), dict(cfg, parm_ext_instance='dw'), ports,
                                           ext_cfgs=ext, get=get), [('ptt_pin', 't2e_err_ptt_dw', ())])
        stored = dict(cfg, parm_tx_confirm='gpio', parm_ptt_gpio_pin=23)
        self.assertEqual(pm.ptt_pin_errors(1, form, stored, ports, get=get), [])       # unchanged: no block

    def test_defaults_and_schema(self):
        from cfg.default_config import getNew_port_cfg
        from cfg.schema.ax25 import ENTRIES
        from ax25.ax25_ports.port_limits import PORT_LIMITS
        cfg = getNew_port_cfg()
        self.assertEqual((cfg['parm_ptt_gpio_pin'], cfg['parm_ptt_gpio_active_low'],
                          cfg['parm_ptt_gpio_debounce_ms']), (-1, True, 5))
        self.assertEqual(PORT_LIMITS['parm_ptt_gpio_pin'], (-1, 511))
        self.assertEqual(PORT_LIMITS['parm_ptt_gpio_debounce_ms'], (0, 1000))
        txc = [e for e in ENTRIES if str(e.get('key', e.get('path', ''))).endswith('parm_tx_confirm')]
        self.assertTrue(txc and any('gpio' in str(e) for e in txc))

    def test_texts_in_eleven_languages(self):
        from cfg.string_tab_direwolf import STR_TABLE_DIREWOLF as T
        for key in ('dw_txc_gpio', 't2e_ptt_pin', 't2e_ptt_pin_tip', 't2e_ptt_active_low',
                    't2e_ptt_active_low_tip', 't2e_ptt_debounce', 't2e_ptt_debounce_tip', 't2e_err_ptt_dw',
                    't2e_ptt_why_port'):
            self.assertEqual(len(T[key]), 11, key)
            self.assertTrue(all(T[key]), key)
        self.assertTrue(all('{}' in text for text in T['t2e_ptt_why_port']))


if __name__ == '__main__':
    unittest.main()
