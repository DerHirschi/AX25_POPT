"""
Testwache PRIO 107 step 5: BLIND tests of DEV-Web's GPIO side against mqtt.md 2.5 / appendix A-B (952056456):
gpio_bridge.GpioBridge (queue of 4, full = refuse at once, audit per set()), CommandGate with a fake gpio object
(not in the list / input / ON to a not switchable output refused before the queue, OFF goes to the gate,
payload other than ON/OFF = bad_value), discovery gpio_in / gpio_out only for switchable pins.
"""
import cli  # noqa: F401
import importlib.util
import json
import unittest

P = 'popt/md1abc'


def there(m):
    return importlib.util.find_spec(m) is not None


PINS = [{'pin': 17, 'name': 'Tor', 'out': True, 'switchable': True, 'value': 0, 'why': []},
        {'pin': 22, 'name': 'Lampe', 'out': True, 'switchable': False, 'value': 1, 'why': ['not_set_up']},
        {'pin': 23, 'name': 'Tuer', 'out': False, 'switchable': False, 'value': 1, 'why': []}]


@unittest.skipUnless(there('mqtt_client.gpio_bridge'), 'gpio_bridge not built')
class Bridge(unittest.TestCase):
    def setUp(self):
        from mqtt_client.gpio_bridge import GpioBridge
        self.calls, self.audits = [], []
        self.answer = (True, 'ok')
        self.b = GpioBridge(lambda: [dict(p) for p in PINS], self.set_fn,
                            audit=lambda *a, **k: self.audits.append((a, k)), clock=lambda: 1000.0,
                            threaded=False)
        self.addCleanup(self.b.stop)
        self.b.run_once()

    def set_fn(self, pin, on):
        self.calls.append((pin, on))
        return self.answer

    def test_queue_of_4_full_refuses(self):
        got = [self.b.submit(17, i % 2 == 0) for i in range(6)]
        self.assertEqual(got[:4], [True] * 4)
        self.assertEqual(got[4:], [False, False], 'a full queue refuses at once')
        self.assertLessEqual(self.b.queued(), 4)

    def test_set_runs_in_run_once_and_is_audited(self):
        self.b.submit(17, True)
        self.assertEqual(self.calls, [], 'not in the network thread')
        self.b.run_once()
        self.assertEqual(self.calls, [(17, True)])
        self.assertTrue(self.audits)
        a, k = self.audits[-1]
        self.assertEqual((k.get('pin'), k.get('value'), k.get('result')), (17, 1, 'ok'))
        res = self.b.take_results()
        self.assertIn((17, True, 'ok'), res)

    def test_refusal_from_the_gate_audited_with_reason(self):
        self.answer = (False, 'not_allowed')
        self.b.submit(22, False)
        self.b.run_once()
        self.assertEqual(self.audits[-1][1].get('result'), 'not_allowed')
        self.assertEqual(self.audits[-1][1].get('value'), 0)

    def test_snapshot(self):
        snap = self.b.snapshot()
        self.assertEqual(sorted(p['pin'] for p in snap), [17, 22, 23])


class FakeGpio:
    def __init__(self):
        self.sub, self.ok = [], True

    def pin(self, n):
        return {p['pin']: p for p in PINS}.get(n)

    def submit(self, pin, on):
        self.sub.append((pin, on))
        return self.ok

    def take_results(self):
        return []


@unittest.skipUnless(there('mqtt_client.commands'), 'commands not built')
class GateGpio(unittest.TestCase):
    def setUp(self):
        from mqtt_client.commands import CommandGate
        self.t = [1000.0]
        self.g = FakeGpio()
        self.reports = []
        self.c = CommandGate(P, lambda: self.t[0], lambda *a: True, lambda t: None,
                             lambda kind, detail: self.reports.append((kind, dict(detail))), self.g)

    def h(self, pin, payload):
        self.t[0] += 1.1
        return self.c.handle(f'{P}/cmd/gpio_out/{pin}', payload, False)

    def test_on_to_switchable_goes_to_queue(self):
        self.assertEqual(self.h(17, b'ON'), 'done')
        self.assertEqual(self.g.sub, [(17, True)])

    def test_before_the_queue(self):
        for pin, pl in ((5, b'ON'), (23, b'ON'), (23, b'OFF'), (22, b'ON')):
            with self.subTest(pin=pin, pl=pl):
                self.assertNotEqual(self.h(pin, pl), 'done')
        self.assertEqual(self.g.sub, [])

    def test_off_of_not_switchable_output_goes_to_gate(self):
        self.assertEqual(self.h(22, b'OFF'), 'done')
        self.assertEqual(self.g.sub, [(22, False)])

    def test_bad_payload_and_pin(self):
        for pin, pl in ((17, b'on'), (17, b'1'), (17, b'ON '), (17, b' ON'), (17, b'ON\n'), (17, b'TOGGLE')):
            with self.subTest(pl=pl):
                self.h(pin, pl)
        for pin in ('abc', '100', '-1'):
            self.assertEqual(self.h(pin, b'ON'), 'denied')
        self.assertEqual(self.g.sub, [])

    def test_full_queue_is_flood(self):
        self.g.ok = False
        self.assertEqual(self.h(17, b'ON'), 'flood')

    def test_flush_lines_per_pin(self):
        self.h(23, b'ON')
        self.h(5, b'ON')
        self.t[0] += 61
        self.c.flush()
        lines = [d for k, d in self.reports if k == 'mqtt_cmd_denied' and 'pin' in d]
        self.assertTrue(lines, self.reports)
        self.assertLessEqual(len(lines), 8)
        for d in lines:
            self.assertIn('err', d)
            self.assertIn('dropped', d)


@unittest.skipUnless(there('mqtt_client.ha_discovery'), 'ha_discovery not built')
class Discovery(unittest.TestCase):
    def test_gpio_entities(self):
        from cfg.mqtt_cfg import getNew_mqtt_cfg
        from mqtt_client.ha_discovery import configs
        cfg = getNew_mqtt_cfg()
        cfg.update(enabled=True, host='broker.example.org', commands=True)
        cfg['entities'] = dict(cfg.get('entities') or {}, gpio_in=True, gpio_out=True)
        snap = {'version': '2.127.88', 'uptime_s': 1, 'connections': 0, 'ports': [], 'sensors': [],
                'alarms': {}, 'notices_open': 0, 'gpio': [dict(p) for p in PINS]}
        out = configs(snap, cfg, 'MD1ABC', '2.127.88')
        sw = [t for t in out if '/switch/' in t]
        self.assertEqual(len(sw), 1, sw)
        self.assertIn('gpio_out_pin17', sw[0])
        d = json.loads(out[sw[0]])
        self.assertEqual(d['command_topic'], f'{P}/cmd/gpio_out/17')
        bs = [t for t in out if '/binary_sensor/' in t and 'gpio_in' in t]
        self.assertTrue(any('pin23' in t for t in bs), bs)

    def test_gpio_out_needs_commands(self):
        from cfg.mqtt_cfg import getNew_mqtt_cfg
        from mqtt_client.ha_discovery import configs
        cfg = getNew_mqtt_cfg()
        cfg.update(enabled=True, host='broker.example.org', commands=False)
        cfg['entities'] = dict(cfg.get('entities') or {}, gpio_in=True, gpio_out=True)
        snap = {'version': '2.127.88', 'uptime_s': 1, 'connections': 0, 'ports': [], 'sensors': [],
                'alarms': {}, 'notices_open': 0, 'gpio': [dict(p) for p in PINS]}
        self.assertEqual([t for t in configs(snap, cfg, 'MD1ABC', '2.127.88') if '/switch/' in t], [])


if __name__ == '__main__':
    unittest.main()
