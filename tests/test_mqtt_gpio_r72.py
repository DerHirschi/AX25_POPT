"""
PRIO 107 step 5, MQTT side: GPIO pins for Home Assistant against a stand-in of poptGPIO.mqtt_gate that follows
DEV-Direwolf's interface exactly (DIREWOLF>WEB-1/-2): pins(core) -> [{pin, name, out, switchable, value, why}],
set(core, pin, on) -> (ok, reason) with the fixed reasons, waiting up to 2 s. Failure cases: refused for ALT,
'unknown', taken (conflict), no answer in 2 s (busy), a full worker queue (refused at once, never blocking).
The real module is checked with skipUnless once DEV-Direwolf has built it.
"""
import importlib
import json
import threading
import time
import unittest

from cfg import log_helpers
from cfg.mqtt_cfg import getNew_mqtt_cfg
from mqtt_client import commands as K
from mqtt_client import gpio_bridge as G
from mqtt_client import ha_discovery as H
from mqtt_client import service as S
from mqtt_client.paho_check import PAHO_OK
from tests.test_mqtt_commands_r72 import CmdAdapter, CmdMqtt
from tests.test_mqtt_service_r72 import Clock, FakeSecurity, Fresh

PREFIX = 'popt/md1abc'
GPIO_ON = {'status': False, 'ports': False, 'sensors': False, 'alarms': False, 'gpio_in': True, 'gpio_out': True}


class StandInGate:
    """ poptGPIO.mqtt_gate as DEV-Direwolf will build it: the checks happen here (in the real one: remote_gpio) """
    def __init__(self):
        self.pins_list = [
            {'pin': 17, 'name': 'Fan', 'out': True, 'switchable': True, 'value': 0, 'on': False, 'why': []},
            {'pin': 18, 'name': 'PCM clock', 'out': True, 'switchable': False, 'value': 0, 'on': False,
             'why': ['alt']},
            {'pin': 22, 'name': 'Relay 192.0.2.8', 'out': True, 'switchable': False, 'value': None, 'on': None,
             'why': ['unknown']},
            {'pin': 23, 'name': 'Heater', 'out': True, 'switchable': True, 'value': 0, 'on': True,
             'why': []},                                           # rest value 1 (active low): level 0 is 'on'
            {'pin': 4, 'name': 'Door', 'out': False, 'switchable': False, 'value': 1, 'on': None, 'why': []},
        ]
        self.answers = {17: (True, 'ok'), 23: (False, 'conflict')}
        self.calls = []
        self.hold = None                    # an Event: set() waits on it (the read-back in the hardware thread)
        self.pins_calls = 0

    def pins(self):
        self.pins_calls += 1
        return [dict(p) if isinstance(p, dict) else p for p in self.pins_list]

    def set(self, pin, on):
        self.calls.append((pin, on))
        if self.hold is not None and not self.hold.wait(2.0):
            return False, 'busy'            # no answer within 2 s
        ok, reason = self.answers.get(pin, (False, 'not_allowed'))
        if ok:
            for item in self.pins_list:
                if item['pin'] == pin:
                    item['on'] = bool(on)
                    item['value'] = 1 if on else 0
        return ok, reason


def bridge(gate, audit=None, threaded=False, clock=None):
    return G.GpioBridge(gate.pins, gate.set, audit=audit, clock=clock or Clock(), threaded=threaded)


class TestBridge(Fresh):
    def test_pin_list_cleaned_and_cached(self):
        gate = StandInGate()
        gate.pins_list += [{'pin': 99, 'out': True}, {'pin': True}, 'x', {'pin': 17, 'name': 'twice'},
                           {'pin': 5, 'out': 1, 'switchable': 1, 'value': True}]
        b = bridge(gate)
        self.assertEqual(b.snapshot(), [])                      # nothing before the worker read it
        b.run_once()
        pins = {p['pin']: p for p in b.snapshot()}
        self.assertEqual(sorted(pins), [4, 5, 17, 18, 22, 23])
        self.assertEqual(pins[17]['name'], 'Fan')                # the first entry of a pin counts
        self.assertEqual((pins[5]['out'], pins[5]['switchable'], pins[5]['value'], pins[5]['on']),
                         (False, False, None, None))
        self.assertEqual((pins[23]['value'], pins[23]['on']), (0, True))
        b.run_once()
        self.assertEqual(gate.pins_calls, 1)                     # cached until REFRESH_S

    def test_every_attempt_audited_with_its_reason(self):
        gate, audits = StandInGate(), []
        b = bridge(gate, audit=lambda **d: audits.append(d))
        b.run_once()
        for pin, on in ((17, True), (23, True), (18, False)):
            self.assertTrue(b.submit(pin, on))
        b.run_once()
        self.assertEqual(audits, [{'pin': 17, 'value': 1, 'result': 'ok'},
                                  {'pin': 23, 'value': 1, 'result': 'conflict'},
                                  {'pin': 18, 'value': 0, 'result': 'not_allowed'}])
        self.assertEqual(b.take_results(), [(17, True, 'ok'), (23, True, 'conflict'), (18, False, 'not_allowed')])
        self.assertEqual(b.take_results(), [])
        self.assertEqual(b.pin(17)['value'], 1)                  # read again after a job

    def test_odd_answers_become_hw_error(self):
        gate = StandInGate()
        gate.answers = {17: (False, 'strange'), 23: 'nope', 18: (False, 'ok')}
        b = bridge(gate)

        def boom(pin, on):
            raise OSError('gpio')
        for pin in (17, 23, 18):
            b.submit(pin, True)
        b.run_once()
        b._set_fn = boom
        b.submit(4, True)
        with self.assertLogs('mqtt_client.gpio_bridge', 'ERROR'):
            b.run_once()
        self.assertEqual([r[2] for r in b.take_results()], ['hw_error'] * 4)

    def test_queue_full_refused_at_once(self):
        b = bridge(StandInGate())
        self.assertEqual([b.submit(17, True) for _ in range(G.QUEUE_MAX + 2)], [True] * G.QUEUE_MAX + [False] * 2)
        b.stop()
        self.assertFalse(b.submit(17, True))                     # stopped: refused

    def test_broken_pins_keep_the_last_list(self):
        gate, clock = StandInGate(), Clock()
        b = bridge(gate, clock=clock)
        b.run_once()
        b._pins_fn = lambda: 1 / 0
        clock.t += G.REFRESH_S
        with self.assertLogs('mqtt_client.gpio_bridge', 'WARNING'):
            b.run_once()
        self.assertEqual(len(b.snapshot()), 5)

    def test_core_gate_without_the_module(self):
        try:
            importlib.import_module('poptGPIO.mqtt_gate')
            self.skipTest('poptGPIO.mqtt_gate exists: TestRealGate checks it')
        except ImportError:
            pass
        pins, set_pin, release = G.core_gate(object())
        self.assertEqual((pins(), set_pin(17, True), release()), ([], (False, 'not_set_up'), []))


class TestNeverBlocks(Fresh):
    """ a gate that waits (up to 2 s) never holds the MQTT network thread: jobs queue, a full queue refuses """
    def test_waiting_gate_full_queue_busy(self):
        gate = StandInGate()
        gate.hold = threading.Event()
        b = G.GpioBridge(gate.pins, gate.set, threaded=True)
        b.start()
        self.addCleanup(b.stop)
        took = time.monotonic()
        self.assertTrue(b.submit(17, True))
        for _ in range(100):                                     # the worker took the first job and waits in set()
            if gate.calls:
                break
            time.sleep(0.01)
        self.assertEqual(gate.calls, [(17, True)])
        accepted = [b.submit(17, False) for _ in range(G.QUEUE_MAX + 3)]
        self.assertEqual(accepted, [True] * G.QUEUE_MAX + [False] * 3)
        self.assertLess(time.monotonic() - took, 1.0)            # nothing here waited for the gate
        time.sleep(2.2)                                          # the gate gives up: busy
        gate.hold.set()
        for _ in range(200):
            if b.queued() == 0 and len(gate.calls) == 1 + G.QUEUE_MAX:
                break
            time.sleep(0.01)
        results = b.take_results()
        self.assertEqual(results[0], (17, True, 'busy'))
        self.assertEqual(len(results), 1 + G.QUEUE_MAX)
        b.stop()
        self.assertFalse([t for t in threading.enumerate() if t.name == G.THREAD_NAME])


class TestGate(Fresh):
    def setUp(self):
        super().setUp()
        for why in ('denied', 'flood', 'size', 'retain', 'busy', 'inbox'):
            log_helpers._THROTTLE.reset(('mqtt', 'cmd_drop', why))
        self.clock, self.reports = Clock(), []
        self.gate = StandInGate()
        self.bridge = bridge(self.gate)
        self.bridge.run_once()
        self.cmd = K.CommandGate(PREFIX, self.clock, report=lambda k, d: self.reports.append((k, d)),
                                 gpio=self.bridge)

    def send(self, pin, payload):
        self.clock.t += 1.1
        return self.cmd.handle('{}/cmd/gpio_out/{}'.format(PREFIX, pin), payload)

    def test_on_off_queued(self):
        self.assertEqual((self.send(17, b'ON'), self.send(17, b'OFF')), (K.DONE, K.DONE))
        self.bridge.run_once()
        self.assertEqual(self.gate.calls, [(17, True), (17, False)])

    def test_only_exact_on_off(self):
        """ Testwache (test/tw-r72-mqtt-gate): exactly ON / OFF, nothing stripped or folded """
        for bad in (b' ON', b'ON ', b'ON\n', b'\nON', b'ON\r\n', b'\tOFF', b'on', b'On', b'off', b'Off',
                    b'\xef\xbb\xbfON', b'\xef\xbb\xbfOFF', b'ON\x00', b'', b'ONOFF'):
            self.assertEqual(self.send(17, bad), K.DROP_DENIED, bad)
        self.assertEqual(self.bridge.queued(), 0)
        self.assertEqual((self.send(17, b'ON'), self.send(17, b'OFF')), (K.DONE, K.DONE))
        self.clock.t += 61
        self.cmd.flush()
        self.assertIn(('mqtt_cmd_denied', {'dropped': 15, 'pin': 17, 'err': 'bad_value'}), self.reports)

    def test_refused_before_the_queue(self):
        self.assertEqual(self.send(17, b'on'), K.DROP_DENIED)           # only ON / OFF
        self.assertEqual(self.send(17, b'1'), K.DROP_DENIED)
        self.assertEqual(self.send(18, b'ON'), K.DROP_DENIED)           # ALT: not switchable
        self.assertEqual(self.send(22, b'ON'), K.DROP_DENIED)           # unknown
        self.assertEqual(self.send(4, b'ON'), K.DROP_DENIED)            # an input
        self.assertEqual(self.send(5, b'ON'), K.DROP_DENIED)            # not in the list
        self.assertEqual(self.send('x1', b'ON'), K.DROP_DENIED)
        self.assertEqual(self.send(123, b'ON'), K.DROP_DENIED)
        self.assertEqual(self.bridge.queued(), 0)
        self.clock.t += 61
        self.cmd.flush()
        self.assertEqual(self.reports, [
            ('mqtt_cmd_denied', {'dropped': 2}),                          # pin text not a pin: only the sum
            ('mqtt_cmd_denied', {'dropped': 1, 'pin': 4, 'err': 'not_allowed'}),
            ('mqtt_cmd_denied', {'dropped': 1, 'pin': 5, 'err': 'not_allowed'}),
            ('mqtt_cmd_denied', {'dropped': 2, 'pin': 17, 'err': 'bad_value'}),
            ('mqtt_cmd_denied', {'dropped': 1, 'pin': 18, 'err': 'not_allowed'}),
            ('mqtt_cmd_denied', {'dropped': 1, 'pin': 22, 'err': 'not_allowed'})])

    def test_off_of_an_output_goes_to_the_gate(self):
        """ SECURITY>WEB-62 KANN 2: OFF of an output that is not switchable (any more) reaches the gate, which decides """
        self.assertEqual(self.send(18, b'OFF'), K.DONE)
        self.assertEqual(self.send(22, b'OFF'), K.DONE)
        self.assertEqual(self.send(4, b'OFF'), K.DROP_DENIED)            # an input: never
        self.assertEqual(self.send(5, b'OFF'), K.DROP_DENIED)            # not in the list: never
        self.bridge.run_once()
        self.assertEqual(self.gate.calls, [(18, False), (22, False)])
        self.assertEqual([r[2] for r in self.bridge.take_results()], ['not_allowed', 'not_allowed'])

    def test_queue_full_is_flood_never_waits(self):
        results = [self.send(17 if i % 2 else 23, b'ON') for i in range(G.QUEUE_MAX + 2)]
        self.assertEqual(results, [K.DONE] * G.QUEUE_MAX + [K.DROP_FLOOD] * 2)
        self.clock.t += 61
        self.cmd.flush()
        self.assertIn(('mqtt_flood', {'dropped': 2, 'limit': K.PER_MINUTE}), self.reports)

    def test_gate_refusals_reported_per_pin_busy_as_flood(self):
        self.gate.answers[17] = (False, 'busy')
        self.send(17, b'ON')
        self.send(23, b'ON')                                              # conflict in the gate
        self.bridge.run_once()
        self.clock.t += 61
        self.cmd.flush()
        self.assertEqual(self.reports, [('mqtt_flood', {'dropped': 1, 'limit': K.PER_MINUTE}),
                                        ('mqtt_cmd_denied', {'dropped': 1, 'pin': 23, 'err': 'conflict'})])

    def test_per_pin_lines_capped(self):
        for pin in range(10):
            self.cmd._pin_denied[(pin, 'not_allowed')] = 1
        self.clock.t += 61
        self.cmd.flush()
        self.assertEqual(self.reports[0], ('mqtt_cmd_denied', {'dropped': 2}))
        self.assertEqual(len(self.reports), 1 + K.PIN_REPORTS_MAX)

    def test_without_bridge_gpio_denied(self):
        cmd = K.CommandGate(PREFIX, self.clock)
        self.assertEqual(cmd.handle(PREFIX + '/cmd/gpio_out/17', b'ON'), K.DROP_DENIED)


def cfg(**over):
    d = dict(getNew_mqtt_cfg(), enabled=True, host='192.0.2.10', commands=True, entities=dict(GPIO_ON))
    d.update(over)
    return d


def snap(gate):
    return {'gpio': [G._clean_pin(p) for p in gate.pins()]}


class TestDiscovery(unittest.TestCase):
    def test_switch_only_switchable_inputs_as_binary_sensor(self):
        conf = {t: json.loads(p) for t, p in H.configs(snap(StandInGate()), cfg(), 'MD1ABC', '').items()}
        self.assertEqual(sorted(conf), [
            'homeassistant/binary_sensor/popt_md1abc/gpio_in_pin4/config',
            'homeassistant/switch/popt_md1abc/gpio_out_pin17/config',
            'homeassistant/switch/popt_md1abc/gpio_out_pin23/config'])
        fan = conf['homeassistant/switch/popt_md1abc/gpio_out_pin17/config']
        self.assertEqual((fan['command_topic'], fan['state_topic'], fan['name']),
                         (PREFIX + '/cmd/gpio_out/17', PREFIX + '/gpio_out/pin17', 'Fan'))
        st = H.states(snap(StandInGate()), cfg())
        # the switch state is 'on' (away from rest), not the level: Heater has level 0 and is ON (DIREWOLF>WEB-4)
        self.assertEqual((st['gpio_out/pin17'], st['gpio_out/pin23'], st['gpio_in/pin4']), ('OFF', 'ON', 'ON'))
        self.assertTrue(H.at_once('gpio_out/pin17') and H.at_once('gpio_in/pin4'))

    def test_switches_only_with_commands(self):
        conf = H.configs(snap(StandInGate()), cfg(commands=False), 'MD1ABC', '')
        self.assertEqual([t for t in conf if '/switch/' in t], [])
        self.assertEqual(len(conf), 1)                                       # the input stays

    def test_names_cleaned_unknown_value_left_out(self):
        gate = StandInGate()
        gate.pins_list[2].update(switchable=True)                             # 'Relay 192.0.2.8', value None
        conf = {t: json.loads(p) for t, p in H.configs(snap(gate), cfg(), 'MD1ABC', '').items()}
        self.assertEqual(conf['homeassistant/switch/popt_md1abc/gpio_out_pin22/config']['name'], 'Relay …')
        self.assertNotIn('gpio_out/pin22', H.states(snap(gate), cfg()))
        gate.pins_list[1]['name'] = ''
        gate.pins_list[1]['switchable'] = True
        conf = {t: json.loads(p) for t, p in H.configs(snap(gate), cfg(), 'MD1ABC', '').items()}
        self.assertEqual(conf['homeassistant/switch/popt_md1abc/gpio_out_pin18/config']['name'], 'GPIO 18')


class TestService(Fresh):
    def make(self, fake, gate=None, **over):
        CmdAdapter.inbox[:] = []
        self.store = {'c': cfg(**over)}
        self.sec, self.clock = FakeSecurity(), Clock()
        self.audits = []
        self.sec.audit = lambda service, action, **d: self.audits.append((service, action, d))
        self.gate = gate or StandInGate()
        svc = S.MqttService(lambda: self.store['c'], self.sec, call_getter=lambda: 'MD1ABC', adapter_factory=fake,
                            paho_state_fn=lambda: PAHO_OK, clock=self.clock, rand=lambda: 0.5, threaded=False,
                            gpio_fns=(self.gate.pins, self.gate.set))
        svc.start()
        self.addCleanup(svc.stop)
        return svc

    def test_need(self):
        self.assertEqual(S.gpio_need(cfg()), 'switch')
        self.assertEqual(S.gpio_need(cfg(commands=False)), 'read')
        self.assertEqual(S.gpio_need(cfg(entities=dict(GPIO_ON, gpio_in=False), commands=False)), '')
        self.assertEqual(S.gpio_need(cfg(entities={'gpio_out': 1, 'gpio_in': 'yes'})), '')

    def test_switch_end_to_end(self):
        fake = CmdMqtt()
        svc = self.make(fake)
        svc.run_once()
        svc._gpio.run_once()                                   # the worker reads the pins
        for _ in range(2):                                     # the publisher builds, the link sends
            self.clock.t += 2.5
            svc.run_once()
        pubs = [c[1:] for c in fake.calls('publish')]
        self.assertIn('homeassistant/switch/popt_md1abc/gpio_out_pin17/config', [p[0] for p in pubs])
        self.assertIn((PREFIX + '/gpio_out/pin17', 'OFF', 0, True), pubs)
        CmdAdapter.inbox.append((PREFIX + '/cmd/gpio_out/17', b'ON', False))
        svc.run_once()
        self.assertEqual(self.gate.calls, [])                  # nothing switched in the network thread
        svc._gpio.run_once()
        self.assertEqual(self.gate.calls, [(17, True)])
        self.assertEqual(self.audits, [('mqtt', 'gpio_set', {'pin': 17, 'value': 1, 'result': 'ok'})])
        for _ in range(2):
            self.clock.t += 2.5
            svc.run_once()
        self.assertIn((PREFIX + '/gpio_out/pin17', 'ON', 0, True), [c[1:] for c in fake.calls('publish')])

    def test_refused_in_the_gate_reaches_security(self):
        fake = CmdMqtt()
        svc = self.make(fake)
        svc.run_once()
        svc._gpio.run_once()
        CmdAdapter.inbox.append((PREFIX + '/cmd/gpio_out/23', b'ON', False))
        svc.run_once()
        svc._gpio.run_once()
        self.clock.t += 61
        svc.run_once()
        self.assertIn(('report', 'mqtt', '', 'mqtt_cmd_denied', {'dropped': 1, 'pin': 23, 'err': 'conflict'}),
                      self.sec.calls)
        self.assertEqual(self.audits[-1][2]['result'], 'conflict')

    def test_group_change_rebuilds_without_gpio_no_bridge(self):
        fake = CmdMqtt()
        svc = self.make(fake, entities=dict(GPIO_ON, gpio_in=False, gpio_out=False))
        svc.run_once()
        self.assertIsNone(svc._gpio)
        self.store['c'] = cfg()
        svc.reload()
        svc.run_once()
        self.assertIsNotNone(svc._gpio)
        self.assertEqual(len(fake.calls('connect')), 2)

    def test_no_gate_functions_no_bridge(self):
        svc = S.MqttService(lambda: cfg(), FakeSecurity(), call_getter=lambda: 'MD1ABC', adapter_factory=CmdMqtt(),
                            paho_state_fn=lambda: PAHO_OK, clock=Clock(), threaded=False)
        svc.start()
        self.addCleanup(svc.stop)
        svc.run_once()
        self.assertIsNone(svc._gpio)

    def test_threaded_worker_ends_with_the_link(self):
        fake = CmdMqtt()
        svc = S.MqttService(lambda: cfg(), FakeSecurity(), call_getter=lambda: 'MD1ABC', adapter_factory=fake,
                            paho_state_fn=lambda: PAHO_OK, threaded=True, gpio_fns=(StandInGate().pins,
                                                                                   StandInGate().set))
        svc.start()
        for _ in range(100):
            if any(t.name == G.THREAD_NAME for t in threading.enumerate()):
                break
            time.sleep(0.02)
        self.assertTrue(any(t.name == G.THREAD_NAME for t in threading.enumerate()))
        svc.stop()
        for _ in range(100):
            if not any(t.name in (G.THREAD_NAME, 'popt-mqtt') for t in threading.enumerate()):
                break
            time.sleep(0.02)
        self.assertFalse([t.name for t in threading.enumerate() if t.name in (G.THREAD_NAME, 'popt-mqtt')])


def _real_gate():
    try:
        return importlib.import_module('poptGPIO.mqtt_gate')
    except ImportError:
        return None


@unittest.skipUnless(_real_gate(), 'poptGPIO.mqtt_gate not built yet (DEV-Direwolf, step 5)')
class TestRealGate(unittest.TestCase):
    """ the real module keeps the interface of the stand-in """
    def test_interface(self):
        import inspect
        gate = _real_gate()
        self.assertEqual(list(inspect.signature(gate.pins).parameters), ['core'])
        self.assertEqual(list(inspect.signature(gate.set).parameters)[:3], ['core', 'pin', 'on'])
        result = gate.set(object(), 17, True)                  # a core without GPIO: refused, never raises
        self.assertEqual(len(result), 2)
        self.assertFalse(result[0])
        self.assertIn(result[1], G.REASONS)
        self.assertIsInstance(gate.pins(object()), list)
        self.assertEqual(set(gate.REASONS), set(G.REASONS))     # the same fixed words on both sides


if __name__ == '__main__':
    unittest.main()
