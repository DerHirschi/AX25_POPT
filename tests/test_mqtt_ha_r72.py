"""
PRIO 107 step 3 (DEV-Web/berichte/SKIZZE_MQTT_HA.md §3): Home Assistant discovery - payloads per group as fixed
values, unique_id/topic scheme, retain flags, clean-up (group/port/discovery/MQTT off, after a restart from
discovery_sent.json, 0600), and SOLL 2: no IPv4/IPv6 address in any payload or state. No paho, no socket.
"""
import json
import os
import re
import stat
import tempfile
import unittest

from cfg.mqtt_cfg import getNew_mqtt_cfg
from mqtt_client import collect as C
from mqtt_client import ha_discovery as H
from mqtt_client import service as S
from mqtt_client.paho_check import PAHO_OK
from mqtt_client.publisher import HaPublisher
from mqtt_client.sent_store import FILE_NAME, SentStore
from tests.test_mqtt_service_r72 import Clock, FakeMqtt, FakeSecurity, Fresh

CALL = 'MD1ABC-2'
IPV4 = re.compile(r'(?<![\d.])\d{1,3}(?:\.\d{1,3}){3}(?![\d.])')
IPV6 = re.compile(r'(?i)(?<![0-9a-z:])(?:[0-9a-f]{0,4}:){2,7}[0-9a-f]{0,4}(?![0-9a-z:])')
ALL_ON = {'status': True, 'ports': True, 'sensors': True, 'alarms': True}


def cfg(**over):
    d = dict(getNew_mqtt_cfg(), enabled=True, host='192.0.2.10')
    d['entities'] = dict(d['entities'], **ALL_ON)
    d.update(over)
    return d


def snap(**over):
    d = {'version': '2.127.88', 'uptime_s': 3600, 'connections': 2,
         'ports': [{'id': 0, 'name': 'VHF', 'up': True, 'connections': 2},
                   {'id': 1, 'name': 'AXIP', 'up': False, 'connections': 0}],
         'sensors': [{'name': 'Temp Shack', 'kind': 'temperature', 'value': 21.456},
                     {'name': 'Last', 'kind': 'load', 'value': 0.5},
                     {'name': 'Var', 'kind': 'text', 'value': 'hallo'},
                     {'name': 'Gone', 'kind': 'humidity', 'value': None}],
         'alarms': {'dx': True, 'pms': False}, 'notices_open': 1}
    d.update(over)
    return d


def payloads(conf):
    return {t: json.loads(p) for t, p in conf.items()}


class TestNames(unittest.TestCase):
    def test_no_address(self):
        for text, want in (('AXIP 192.0.2.5:10093', 'AXIP …:10093'), ('fe80::1%eth0 port', '… port'),
                           ('2001:db8::7', '…'), ('Version 2.127.88', 'Version 2.127.88'),
                           ('a‮b\x00c', 'abc')):
            self.assertEqual(H.no_address(text), want, text)
        self.assertEqual(len(H.no_address('x' * 100)), H.NAME_MAX)

    def test_slug_and_node(self):
        self.assertEqual((H.slug('Temp Shack!'), H.slug(''), H.slug('ÄÖ')), ('temp_shack', 'x', 'x'))
        self.assertEqual((H.node_id(CALL), H.node_id('')), ('popt_md1abc', 'popt_popt'))


class TestPayloads(unittest.TestCase):
    def setUp(self):
        self.conf = payloads(H.configs(snap(), cfg(), CALL, '2.127.88'))

    def test_one_fixed_payload_per_group(self):
        dev = {'identifiers': ['popt_md1abc'], 'manufacturer': 'PoPT', 'model': 'PoPT', 'name': 'PoPT MD1ABC',
               'sw_version': '2.127.88'}
        base = {'availability_topic': 'popt/md1abc/availability', 'payload_available': 'online',
                'payload_not_available': 'offline', 'device': dev}
        want = {
            'homeassistant/binary_sensor/popt_md1abc/status_online/config':
                dict(base, name='Online', unique_id='popt_md1abc_status_online', device_class='connectivity',
                     state_topic='popt/md1abc/status/online'),
            'homeassistant/sensor/popt_md1abc/ports_port0/config':
                dict(base, name='Port 0 VHF', unique_id='popt_md1abc_ports_port0', icon='mdi:antenna',
                     state_topic='popt/md1abc/ports/port0'),
            'homeassistant/sensor/popt_md1abc/sensors_temp_shack/config':
                dict(base, name='Temp Shack', unique_id='popt_md1abc_sensors_temp_shack',
                     device_class='temperature', unit_of_measurement='°C', state_class='measurement',
                     state_topic='popt/md1abc/sensors/temp_shack'),
            'homeassistant/binary_sensor/popt_md1abc/alarms_dx/config':
                dict(base, name='Alarm dx', unique_id='popt_md1abc_alarms_dx',
                     state_topic='popt/md1abc/alarms/dx'),
        }
        for topic, payload in want.items():
            self.assertEqual(self.conf[topic], payload, topic)

    def test_scheme(self):
        for topic, p in self.conf.items():
            self.assertRegex(p['unique_id'], r'^popt_md1abc_(status|ports|sensors|alarms)_[a-z0-9_]+$')
            self.assertRegex(topic, r'^homeassistant/(sensor|binary_sensor)/popt_md1abc/[a-z0-9_]+/config$')
            group, key = p['state_topic'].split('/')[2:]
            self.assertTrue(topic.endswith('/{}_{}/config'.format(group, key)))
        self.assertEqual(len(self.conf), 4 + 4 + 4 + 7)

    def test_states(self):
        st = H.states(snap(), cfg())
        self.assertEqual((st['status/online'], st['status/uptime'], st['ports/port0'], st['ports/port1']),
                         ('ON', '3600', 'up', 'down'))
        self.assertEqual((st['sensors/temp_shack'], st['alarms/dx'], st['alarms/pms'], st['alarms/conn']),
                         ('21.456', 'ON', 'OFF', 'OFF'))
        self.assertNotIn('sensors/gone', st)              # no value: HA keeps 'unknown'

    def test_groups_and_discovery_switch(self):
        off = cfg(entities=dict(ALL_ON, sensors=False, alarms=False))
        self.assertFalse([t for t in H.configs(snap(), off, CALL, '') if '/sensors_' in t or '/alarms_' in t])
        self.assertEqual(H.configs(snap(), cfg(discovery=False), CALL, ''), {})
        never = cfg(entities=dict(ALL_ON, stations=True, gpio_in=True, gpio_out=True, notify=True))
        self.assertEqual(set(H.configs(snap(), never, CALL, '')), set(self.conf))     # later steps, never here

    def test_custom_prefixes(self):
        conf = payloads(H.configs(snap(), cfg(prefix='haus/funk', discovery_prefix='ha'), CALL, ''))
        topic = 'ha/sensor/popt_md1abc/ports_port1/config'
        self.assertEqual(conf[topic]['state_topic'], 'haus/funk/ports/port1')


class TestNoAddressAnywhere(unittest.TestCase):
    """ SOLL 2: addresses in port names, sensor names, text values and the version never reach the broker """
    def test_payloads_and_states(self):
        bad = snap(version='2.1.0.0 192.0.2.99',
                   ports=[{'id': 3, 'name': 'AXIP 192.0.2.5:10093', 'up': True, 'connections': 1},
                          {'id': 4, 'name': 'fe80::1', 'up': True, 'connections': 0},
                          {'id': 5, 'name': '2001:db8:1::5', 'up': True}],
                   sensors=[{'name': 'Ping 198.51.100.7', 'kind': 'text', 'value': 'from 203.0.113.9'},
                            {'name': 'v6', 'kind': 'text', 'value': 'peer 2001:db8::1 ok'}])
        texts = list(H.configs(bad, cfg(), CALL, '2.1.0.0 192.0.2.99').values()) + list(H.states(bad, cfg()).values())
        self.assertTrue(texts)
        for text in texts:
            self.assertIsNone(IPV4.search(text), text)
            self.assertIsNone(IPV6.search(text), text)

    def test_counter_check_the_patterns_find_them(self):
        self.assertTrue(IPV4.search('x 192.0.2.5 y') and IPV6.search('x 2001:db8::1 y'))


class Collected:
    def __init__(self, value):
        self.value = value

    def __call__(self):
        return self.value


class TestPublisher(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.data = Collected(snap())
        self.sent = SentStore('')
        self.pub = HaPublisher(cfg(), CALL, 'v', self.data, self.sent, 'host-abc', self.clock)

    def test_connect_configs_then_states_retain_flags(self):
        msgs = self.pub.on_connected()
        configs = [m for m in msgs if m[0].startswith('homeassistant/')]
        states = [m for m in msgs if m[0].startswith('popt/')]
        self.assertEqual(len(configs), 19)
        self.assertTrue(all(m[2:] == (1, True) for m in configs))
        self.assertTrue(all(m[2:] == (0, True) for m in states))
        self.assertLess(msgs.index(configs[-1]), msgs.index(states[0]))
        self.assertEqual(len(self.sent.topics('host-abc')), 19)

    def test_ports_at_once_sensors_at_the_interval(self):
        self.pub.on_connected()
        self.clock.t += 3
        self.data.value = snap(ports=[{'id': 0, 'name': 'VHF', 'up': False, 'connections': 0}],
                               sensors=[{'name': 'Temp Shack', 'kind': 'temperature', 'value': 22.0}])
        msgs = self.pub.tick()
        subs = {m[0]: m[1] for m in msgs}
        self.assertEqual(subs.get('popt/md1abc/ports/port0'), 'down')
        self.assertNotIn('popt/md1abc/sensors/temp_shack', subs)
        self.assertIn(('homeassistant/sensor/popt_md1abc/ports_port1/config', '', 1, True), msgs)   # port gone
        self.clock.t += 61
        subs = {m[0]: m[1] for m in self.pub.tick()}
        self.assertEqual(subs.get('popt/md1abc/sensors/temp_shack'), '22.0')
        self.clock.t += 3
        self.assertEqual(self.pub.tick(), [])                                # nothing changed

    def test_poll_not_more_often_than_2_s(self):
        self.pub.on_connected()
        self.data.value = snap(alarms={'dx': False})
        self.clock.t += 1
        self.assertEqual(self.pub.tick(), [])
        self.clock.t += 1.5
        self.assertIn(('popt/md1abc/alarms/dx', 'OFF', 0, True), self.pub.tick())

    def test_renamed_port_gets_a_new_config(self):
        self.pub.on_connected()
        self.clock.t += 3
        self.data.value = snap(ports=[{'id': 0, 'name': '2m', 'up': True, 'connections': 2},
                                      {'id': 1, 'name': 'AXIP', 'up': False, 'connections': 0}])
        topics = [m[0] for m in self.pub.tick() if m[1]]
        self.assertIn('homeassistant/sensor/popt_md1abc/ports_port0/config', topics)

    def test_group_or_discovery_off_clears(self):
        self.pub.on_connected()
        self.pub.set_cfg(cfg(entities=dict(ALL_ON, sensors=False)))
        msgs = self.pub.tick()
        cleared = sorted(m[0] for m in msgs if m[1] == '')
        self.assertEqual(len(cleared), 4)
        self.assertTrue(all('/sensors_' in t for t in cleared))
        self.pub.set_cfg(cfg(discovery=False))
        self.assertEqual(len([m for m in self.pub.tick() if m[1] == '']), 15)
        self.assertEqual(self.sent.topics('host-abc'), set())

    def test_restart_cleans_what_is_no_longer_valid(self):
        self.sent.set_topics('host-abc', {'homeassistant/sensor/popt_md1abc/ports_port9/config'})
        msgs = self.pub.on_connected()
        self.assertIn(('homeassistant/sensor/popt_md1abc/ports_port9/config', '', 1, True), msgs)
        self.assertNotIn('homeassistant/sensor/popt_md1abc/ports_port9/config', self.sent.topics('host-abc'))

    def test_clear_all(self):
        self.pub.on_connected()
        msgs = self.pub.clear_all()
        self.assertEqual(len(msgs), 19)
        self.assertTrue(all(m[1:] == ('', 1, True) for m in msgs))


class TestSentStore(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.folder = os.path.join(self._tmp.name, 'mqtt')

    def test_0600_per_broker_and_reload(self):
        store = SentStore(self.folder)
        store.set_topics('host-a', {'ha/sensor/x/config'})
        store.set_topics('host-b', {'ha/sensor/y/config'})
        path = os.path.join(self.folder, FILE_NAME)
        if os.name == 'posix':
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        again = SentStore(self.folder)
        self.assertEqual((again.topics('host-a'), again.topics('host-b')), ({'ha/sensor/x/config'},
                                                                           {'ha/sensor/y/config'}))
        again.set_topics('host-a', ())
        self.assertEqual(SentStore(self.folder).topics('host-a'), set())

    def test_broken_file_is_empty(self):
        os.makedirs(self.folder)
        for text in ('{kaputt', '[1, 2]', '{"host-a": "nope", "host-b": [1, "ok/config"]}'):
            with open(os.path.join(self.folder, FILE_NAME), 'w', encoding='utf-8') as f:
                f.write(text)
            store = SentStore(self.folder)
            self.assertEqual(store.topics('host-a'), set())
        self.assertEqual(store.topics('host-b'), {'ok/config'})


class _Snaps:
    def __init__(self, data):
        self.data = data

    def get(self, name):
        return (1, self.data.get(name))


class _Core:
    _start_wall = 1000.0

    def __init__(self):
        self.ui_snapshots = _Snaps({
            'ports': {0: {'port_id': 0, 'name': 'VHF', 'running': True, 'connections': 1, 'type': 'AXIP',
                          'calls': ['MD1ABC'], 'device_state': 'running'}},
            'channels': {1: {'call': 'MD2XYZ'}}})
        self._automation = type('A', (), {'get_alarm': lambda self, n: n == 'pms'})()
        self.api = type('Api', (), {'get_dxAlarm': lambda self: True})()

    def get_bbs(self):
        raise RuntimeError('bbs not ready')


class TestCollect(unittest.TestCase):
    def test_values_and_a_broken_part(self):
        from automation.sensors import SensorStore
        store = SensorStore()
        store.set('Temp', 20.5, 'temperature', 'w1')
        sec = type('Sec', (), {'state': lambda self: {'notices_open': 3}})()
        with self.assertLogs('mqtt_client.collect', 'WARNING'):
            got = C.collect(_Core(), sec, version='v', store=store, clock=lambda: 1060.0)
        self.assertEqual(got['ports'], [{'id': 0, 'name': 'VHF', 'up': True, 'connections': 1}])
        self.assertEqual((got['connections'], got['uptime_s'], got['notices_open']), (1, 60, 3))
        self.assertEqual(got['sensors'], [{'name': 'Temp', 'kind': 'temperature', 'value': 20.5}])
        self.assertEqual(got['alarms'], {})          # get_bbs failed: the part is left out, nothing raises

    def test_alarms(self):
        core = _Core()
        core.get_bbs = lambda: type('B', (), {'fwd_active': lambda self: False})()
        got = C.collect(core, None, store=__import__('automation.sensors', fromlist=['x']).SensorStore())
        self.assertEqual(got['alarms'], {'pms': True, 'aprs': False, 'sysop': False, 'dx': True, 'conn': True,
                                         'fwd': False})

    def test_without_core(self):
        got = C.collect(object(), None, store=__import__('automation.sensors', fromlist=['x']).SensorStore())
        self.assertEqual((got['ports'], got['connections'], got['uptime_s']), ([], 0, None))


class TestServiceHa(Fresh):
    def make(self, fake, **over):
        self.store = {'c': cfg(**over)}
        self.sec, self.clock = FakeSecurity(), Clock()
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        svc = S.MqttService(lambda: self.store['c'], self.sec, call_getter=lambda: CALL, adapter_factory=fake,
                            paho_state_fn=lambda: PAHO_OK, clock=self.clock, rand=lambda: 0.5, threaded=False,
                            collect_fn=lambda: snap(), version='v', data_dir=self._tmp.name)
        svc.start()
        self.addCleanup(svc.stop)
        return svc

    def published(self, fake):
        return [c[1:] for c in fake.calls('publish')]

    def test_connect_publishes_discovery(self):
        fake = FakeMqtt()
        svc = self.make(fake)
        svc.run_once()
        svc.run_once()
        pubs = self.published(fake)
        self.assertEqual(pubs[0], ('popt/md1abc/availability', 'online', 1, True))
        configs = [p for p in pubs if p[0].startswith('homeassistant/')]
        self.assertEqual(len(configs), 19)
        self.assertTrue(all(p[2:] == (1, True) for p in configs))

    def test_switch_off_clears_before_offline_restart_clears_nothing(self):
        fake = FakeMqtt()
        svc = self.make(fake)
        svc.run_once()
        svc.run_once()
        svc.stop()                                  # plain end (restart): nothing cleared
        self.assertFalse([p for p in self.published(fake) if p[0].startswith('homeassistant/') and p[1] == ''])
        svc.start()
        svc.run_once()
        svc.run_once()
        self.store['c'] = cfg(enabled=False)
        svc.reload()
        svc.run_once()
        tail = self.published(fake)[-20:]
        self.assertEqual(tail[-1], ('popt/md1abc/availability', 'offline', 1, True))
        self.assertEqual(len([p for p in tail if p[0].startswith('homeassistant/') and p[1] == '']), 19)
        from cfg.log_helpers import mask_host
        self.assertEqual(SentStore(self._tmp.name).topics(mask_host('192.0.2.10')), set())


if __name__ == '__main__':
    unittest.main()
