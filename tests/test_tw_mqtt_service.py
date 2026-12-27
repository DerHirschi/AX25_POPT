"""
Testwache PRIO 107 part 2: blind tests against mqtt.md appendix A (behaviour) and B (entry points), 82cecf1ce.
MqttService(threaded=False) with a fake adapter instead of paho/broker, a fake clock, fake security, fire, notify;
CommandGate pure. Topic tree, discovery, clean-up, last will, states incl. the stop after 3 auth refusals,
commands rule / notify with limits and flood, no address and no password anywhere. Broker name of RFC 2606,
addresses RFC 5737, calls MD<n>xxx.
"""
import cli  # noqa: F401
import importlib.util
import json
import shutil
import tempfile
import unittest

HOST = 'broker.example.org'
PASS = 'tw-geheim-mqtt-77'
CALL = 'MD1ABC-2'
P = 'popt/md1abc'
NODE = 'popt_md1abc'


def there():
    return importlib.util.find_spec('mqtt_client.service') is not None


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class FakeAdapter:
    def __init__(self, owner, client_id):
        self.owner, self.client_id = owner, client_id
        self.connects, self.pubs, self.subs, self.inbox = [], [], [], []
        self.alive, self.disconnected = True, False

    def connect(self, host, port, tls, tls_ca, user, password, will_topic, clock=None):
        self.connects.append(dict(host=host, port=port, user=user, password=password, will=will_topic))
        res = self.owner.results.pop(0) if self.owner.results else ('connected', 0)
        self.alive = res[0] == 'connected'
        return res

    def peer_ip(self):
        return '192.0.2.10'

    def loop(self, timeout):
        return self.alive

    def publish(self, topic, payload, qos=0, retain=False):
        self.pubs.append((topic, payload if isinstance(payload, (bytes, str)) else str(payload), qos, retain))
        self.owner.log.append(('pub', topic, payload, qos, retain))
        return True

    def subscribe(self, topic):
        self.subs.append(topic)
        return True

    def messages(self):
        out, self.inbox = self.inbox, []
        return out

    def take_dropped(self):
        return 0

    def disconnect(self):
        self.disconnected = True
        self.owner.log.append(('disconnect',))


class Sec:
    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        if name.startswith('_'):
            raise AttributeError(name)
        return lambda *a, **k: self.calls.append((name, a, k))


@unittest.skipUnless(there(), 'mqtt_client not built')
class Base(unittest.TestCase):
    commands = False

    def setUp(self):
        from mqtt_client.service import MqttService
        from cfg.mqtt_cfg import getNew_mqtt_cfg
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.cfg = getNew_mqtt_cfg()
        self.cfg.update(enabled=True, host=HOST, port=1883, user='md1abc', mqtt_pass=PASS, commands=self.commands)
        self.clock, self.sec, self.results, self.log, self.adapters = Clock(), Sec(), [], [], []
        self.fired, self.notes = [], []
        self.fire_ok = True
        self.snap = {'version': '2.127.88', 'uptime_s': 3600, 'connections': 2,
                     'ports': [{'id': 1, 'name': 'Funk 198.51.100.7', 'up': True, 'connections': 1}],
                     'sensors': [{'name': 'Ping 198.51.100.7', 'kind': 'duration', 'value': 0.25}],
                     'alarms': {'dx': False, 'conn': True}, 'notices_open': 1}
        self.svc = self.make(MqttService)

    def make(self, cls):
        def factory(client_id):
            a = FakeAdapter(self, client_id)
            self.adapters.append(a)
            return a
        svc = cls(lambda: dict(self.cfg), security=self.sec, call_getter=lambda: CALL, adapter_factory=factory,
                  paho_state_fn=lambda: 'ok', clock=self.clock, rand=lambda: 0.5, threaded=False,
                  collect_fn=lambda: self.snap, version='2.127.88', data_dir=self.dir,
                  fire_fn=lambda kind, key: self.fired.append((kind, key)) or self.fire_ok,
                  notify_fn=self.notes.append)
        self.addCleanup(svc.stop)
        return svc

    def turns(self, n=4, step=2.5):
        for _ in range(n):
            self.svc.run_once()
            self.clock.t += step

    def pubs(self):
        return [p for a in self.adapters for p in a.pubs]

    def state(self):
        return self.svc.status().get('state')


class Connect(Base):
    def test_will_online_first_and_no_subscription_without_commands(self):
        self.svc.start()
        self.turns()
        self.assertEqual(self.state(), 'connected')
        c = self.adapters[0].connects[0]
        self.assertEqual(c['will'], f'{P}/availability')
        self.assertEqual(self.pubs()[0], (f'{P}/availability', 'online', 1, True) if isinstance(self.pubs()[0][1], str)
                         else (f'{P}/availability', b'online', 1, True))
        self.assertEqual(self.adapters[0].subs, [], 'subscribes to nothing without commands')

    def test_discovery_configs(self):
        self.svc.start()
        self.turns()
        cfgs = {t: p for t, p, _q, r in self.pubs() if t.endswith('/config')}
        self.assertTrue(cfgs)
        for topic, payload in cfgs.items():
            with self.subTest(topic=topic):
                self.assertTrue(topic.startswith(f'homeassistant/') and f'/{NODE}/' in topic, topic)
                body = payload.decode() if isinstance(payload, bytes) else payload
                d = json.loads(body)
                self.assertEqual(list(d), sorted(d), 'sorted keys')
                self.assertTrue(d['unique_id'].startswith(NODE + '_'))
                self.assertEqual(d['availability_topic'], f'{P}/availability')
        self.assertTrue(all(r for t, _p, _q, r in self.pubs() if t.endswith('/config')), 'configs retained')
        topics = set(cfgs)
        self.assertIn(f'homeassistant/binary_sensor/{NODE}/status_online/config', topics)
        self.assertIn(f'homeassistant/sensor/{NODE}/ports_port1/config', topics)

    def test_no_address_no_password_anywhere(self):
        self.svc.start()
        self.turns(6)
        blob = json.dumps([[t, p.decode() if isinstance(p, bytes) else p] for t, p, _q, _r in self.pubs()])
        for bad in ('198.51.100.7', '192.0.2.10', HOST, 'example.org', PASS):
            self.assertNotIn(bad, blob)
        st = json.dumps(self.svc.status(), default=str)
        self.assertNotIn(PASS, st)
        self.assertNotIn(HOST, st)
        self.assertNotIn(PASS, json.dumps(self.sec.calls, default=str))

    def test_security_service_line(self):
        self.svc.start()
        self.turns()
        names = [(n, a[:1]) for n, a, _k in self.sec.calls]
        self.assertIn(('register_service', ('mqtt',)), names)
        self.assertTrue(any(n == 'set_service_state' and a[1:] == ('connected',) for n, a, _k in self.sec.calls))


class Off(Base):
    def test_switch_off_cleanup_then_offline_then_disconnect(self):
        self.svc.start()
        self.turns()
        n = len(self.log)
        self.cfg['enabled'] = False
        self.svc.reload()
        self.turns(3)
        tail = self.log[n:]
        kinds = [(e[0], e[1] if len(e) > 1 else '', e[2] if len(e) > 2 else None) for e in tail]
        clears = [i for i, e in enumerate(kinds) if e[0] == 'pub' and e[1].endswith('/config') and e[2] in ('', b'')]
        offline = [i for i, e in enumerate(kinds) if e[1] == f'{P}/availability' and e[2] in ('offline', b'offline')]
        disc = [i for i, e in enumerate(kinds) if e[0] == 'disconnect']
        self.assertTrue(clears and offline and disc, tail)
        self.assertLess(max(clears), offline[0])
        self.assertLess(offline[0], disc[0])

    def test_cleanup_of_an_old_sensor_on_the_next_connect(self):
        self.svc.start()
        self.turns()
        old = [t for t, *_ in self.pubs() if '/sensors_s' in t]
        self.assertTrue(old)
        self.svc.stop()
        from mqtt_client.service import MqttService
        self.snap['sensors'] = [{'name': 'Andere', 'kind': 'percent', 'value': 5}]
        self.adapters.clear()
        self.svc = self.make(MqttService)
        self.svc.start()
        self.turns()
        cleared = [t for t, p, _q, r in self.pubs() if t in old and p in ('', b'') and r]
        self.assertEqual(sorted(cleared), sorted(old), 'the old own config cleared')


class Auth(Base):
    def test_three_refusals_then_stop_until_change(self):
        self.results = [('auth', 5)] * 10
        self.svc.start()
        for _ in range(12):
            self.svc.run_once()
            self.clock.t += 301
        tries = sum(len(a.connects) for a in self.adapters)
        self.assertEqual(tries, 3, 'stop after 3 refusals in a row')
        self.assertEqual(self.state(), 'auth_failed')
        self.assertTrue(any(n == 'report' and 'mqtt_auth_fail' in a for n, a, _k in self.sec.calls))
        self.svc.reconnect()
        self.results = []
        self.turns(3)
        self.assertEqual(self.state(), 'connected', 'reconnect tries again')

    def test_wait_300_s_between(self):
        self.results = [('auth', 4)] * 3
        self.svc.start()
        self.svc.run_once()
        self.svc.run_once()
        n = sum(len(a.connects) for a in self.adapters)
        self.clock.t += 290
        self.svc.run_once()
        self.svc.run_once()
        self.assertEqual(sum(len(a.connects) for a in self.adapters), n, 'not before 300 s')

    def test_tls_failed_state(self):
        self.results = [('tls', 0)] * 5
        self.svc.start()
        seen = []
        for _ in range(4):
            self.svc.run_once()
            seen.append(self.state())
            self.clock.t += 1
        states = [a[1:] for n, a, _k in self.sec.calls if n == 'set_service_state']
        self.assertIn('tls_failed', seen, (seen, states))
        self.assertIn(('tls_failed',), states)
        n = sum(len(a.connects) for a in self.adapters)
        self.clock.t += 50
        self.svc.run_once()
        self.assertEqual(sum(len(a.connects) for a in self.adapters), n, 'at least 60 s before the next try')
        self.assertTrue(any(n == 'report' and 'mqtt_tls_fail' in a for n, a, _k in self.sec.calls))


class Commands(Base):
    commands = True

    def setUp(self):
        super().setUp()
        # SECURITY>KOORDINATION-540 SOLL 7 (DEV-Web, R72): cmd/notify only with the group notify on
        self.cfg['entities'] = dict(self.cfg['entities'], notify=True)

    def test_subscribe_and_paths(self):
        self.svc.start()
        self.turns()
        self.assertEqual(self.adapters[0].subs, [f'{P}/cmd/#'])
        a = self.adapters[0]
        a.inbox += [(f'{P}/cmd/notify', 'Tür\noffen\x1b'.encode(), False),
                    (f'{P}/cmd/rule/door_open', b'x', False),
                    (f'{P}/cmd/rule/door_open2', b'x', True)]
        self.turns(2)
        self.assertEqual(self.notes, ['MQTT: Tür offen␛'])
        self.assertEqual(self.fired, [('mqtt', f'{P}/cmd/rule/door_open')], 'retained one dropped')

    def test_commands_off_nothing_runs(self):
        self.cfg['commands'] = False
        self.svc.reload()
        self.turns()
        for a in self.adapters:
            a.inbox.append((f'{P}/cmd/notify', b'x', False))
        self.turns(2)
        self.assertEqual(self.notes, [])


@unittest.skipUnless(importlib.util.find_spec('mqtt_client.commands') is not None, 'mqtt_client not built')
class Gate(unittest.TestCase):
    def setUp(self):
        from mqtt_client.commands import CommandGate
        self.clock = Clock()
        self.fired, self.notes, self.reports = [], [], []
        self.fire_ok = True
        self.g = CommandGate(P, self.clock, lambda kind, key: self.fired.append(key) or self.fire_ok,
                             self.notes.append, lambda kind, detail: self.reports.append((kind, dict(detail))),
                             None)

    def h(self, sub, payload=b'x', retain=False):
        return self.g.handle(f'{P}/cmd/{sub}' if not sub.startswith('/') else sub[1:], payload, retain)

    def test_order_of_checks(self):
        self.assertEqual(self.h('notify', b'x' * 300, retain=True), 'retain')
        self.assertEqual(self.h('notify', b'x' * 257), 'size')
        self.assertEqual(self.h('rule/' + 'a' * 130), 'size')
        self.assertEqual(self.h('/popt/other/cmd/notify'), 'denied')
        self.assertEqual(self.h('rule/bad name'), 'denied')
        self.assertEqual(self.h('rule/' + 'a' * 33), 'denied')
        self.assertEqual(self.h('switch/1'), 'denied')
        self.assertEqual(self.h('notify', b'   '), 'denied')
        self.assertEqual(self.notes, [])
        self.assertEqual(self.fired, [])

    def test_rule_fire_and_busy(self):
        self.assertEqual(self.h('rule/door_open'), 'done')
        self.assertEqual(self.fired, [f'{P}/cmd/rule/door_open'])
        self.fire_ok = False
        self.clock.t += 1.1
        self.assertEqual(self.h('rule/door_open'), 'busy')

    def test_rate_limits(self):
        self.assertEqual(self.h('rule/a'), 'done')
        self.assertEqual(self.h('rule/a'), 'flood', '1 per second per topic')
        self.clock.t += 1.01
        self.assertEqual(self.h('rule/a'), 'done')
        got = [self.h(f'rule/r{i}') for i in range(12)]
        self.assertEqual(got.count('done'), 9, '10 per second in all (one already in this second)')
        self.assertEqual(got[-1], 'flood')

    def test_minute_limit_and_refused_do_not_count(self):
        n = 0
        for i in range(200):            # 5 per second: only the minute limit can bite
            self.clock.t += 0.2
            if self.h(f'rule/m{i}') == 'done':
                n += 1
            self.h('/popt/other/cmd/x')     # refused at step 3, must not count
        self.assertEqual(n, 120, '120 per minute; refused messages do not count')

    def test_notify_text(self):
        from mqtt_client.commands import visible_text
        self.assertEqual(visible_text('a\n\tb   c ', 200), 'a b c')
        self.assertEqual(visible_text('x\x1by', 200), 'x␛y')
        self.assertEqual(visible_text('x\x07y\x7f\x85', 200), 'x\\x07y\\x7f\\x85')
        self.assertEqual(visible_text('x‮y', 200), 'x\\u202ey')
        long = visible_text('a' * 250, 200)
        self.assertEqual((len(long), long[-1]), (200, '…'))
        self.assertEqual(self.h('notify', b'\xff\xfeok'), 'done')
        self.assertTrue(self.notes[-1].startswith('MQTT: '))
        self.assertIn('�', self.notes[-1])

    def test_flush_sums_without_topic_or_payload(self):
        self.clock.t += 61
        self.h('rule/a')
        self.h('rule/a')
        self.h('switch/x', b'geheim-payload')
        self.g.flush()
        kinds = [k for k, _d in self.reports]
        self.assertEqual(kinds, ['mqtt_flood', 'mqtt_cmd_denied'])
        self.assertEqual(self.reports[0][1], {'dropped': 1, 'limit': 120})
        self.assertEqual(self.reports[1][1], {'dropped': 1})
        self.assertNotIn('geheim', json.dumps(self.reports))
        self.reports.clear()
        self.h('switch/y')
        self.g.flush()
        self.assertEqual(self.reports, [], 'at most once per 60 s')
        self.clock.t += 61
        self.g.flush()
        self.assertEqual([k for k, _d in self.reports], ['mqtt_cmd_denied'])


if __name__ == '__main__':
    unittest.main()
