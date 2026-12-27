"""
PRIO 107, over all steps (SOLL 2, SECURITY>WEB-58): no IPv4/IPv6 address and no host name leaves PoPT over MQTT -
not in a topic, a unique_id, a discovery payload, a state, the client id, the last will or the status of the
service. The whole way is driven: the real collect() over a core whose port names, sensor names and values and
version are full of addresses -> MqttService -> discovery, states, a change, commands on, clean-up when switched
off. Only the broker connection itself (host, user, password) may carry the address.
"""
import json
import re
import tempfile
import unittest

from automation.sensors import SensorStore
from mqtt_client import collect as C
from mqtt_client import service as S
from mqtt_client.paho_check import PAHO_OK
from tests.test_mqtt_commands_r72 import CmdAdapter, CmdMqtt, cfg
from tests.test_mqtt_service_r72 import Clock, FakeSecurity, Fresh

IPV4 = re.compile(r'(?<![\d.])\d{1,3}(?:\.\d{1,3}){3}(?![\d.])')
IPV4_SLUG = re.compile(r'(?<![0-9])\d{1,3}(?:_\d{1,3}){3}(?![0-9])')
IPV6 = re.compile(r'(?i)(?<![0-9a-z:])(?:[0-9a-f]{0,4}:){2,7}[0-9a-f]{0,4}(?![0-9a-z:])')
# not 'host-a': the masked broker in the status is 'host-<6 hex>' and may begin with an 'a' (host-a.example.net is
# caught by 'example')
HOST_PARTS = ('example', 'ampr', 'db0abc')
ALL_GROUPS = {'status': True, 'ports': True, 'sensors': True, 'alarms': True, 'notify': True,
              'stations': True, 'gpio_in': True, 'gpio_out': True}


class _Snaps:
    def __init__(self, data):
        self.data = data

    def get(self, name):
        return (1, self.data.get(name))


class _Core:
    """ a core whose free texts carry addresses everywhere """
    _start_wall = 1000.0

    def __init__(self):
        self.ui_snapshots = _Snaps({
            'ports': {
                0: {'port_id': 0, 'name': 'AXIP 192.0.2.5:10093', 'running': True, 'connections': 1},
                1: {'port_id': 1, 'name': 'v6 2001:db8::7', 'running': False, 'connections': 0},
                2: {'port_id': 2, 'name': 'via host-a.example.net', 'running': True, 'connections': 2}},
            'channels': {1: {'call': 'MD2XYZ', 'peer': '198.51.100.20'}}})
        self._automation = type('A', (), {'get_alarm': lambda self, n: n == 'pms'})()
        self.api = type('Api', (), {'get_dxAlarm': lambda self: True})()

    def get_bbs(self):
        return type('B', (), {'fwd_active': lambda self: True})()


def _store():
    store = SensorStore()
    store.set('Ping 198.51.100.7', 'from 203.0.113.9 ok', 'text', 'w1')
    store.set('v6 2001:db8:1::5', 'peer fe80::1 up', 'text', 'w1')
    store.set('AXIP db0abc.ampr.org', 12.5, 'temperature', 'w1')
    store.set('Temp 192_0_2_44', 21.0, 'temperature', 'w1')
    return store


class TestNoAddressOverAllSteps(Fresh):
    def setUp(self):
        super().setUp()
        CmdAdapter.inbox[:] = []
        self.clock, self.sec = Clock(), FakeSecurity()
        self.core, self.store = _Core(), _store()
        self.conf = {'c': cfg(host='192.0.2.10', commands=True, entities=dict(ALL_GROUPS),
                              discovery_prefix='homeassistant')}
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.fake = CmdMqtt()
        self.svc = S.MqttService(
            lambda: self.conf['c'], self.sec, call_getter=lambda: 'MD1ABC-2', adapter_factory=self.fake,
            paho_state_fn=lambda: PAHO_OK, clock=self.clock, rand=lambda: 0.5, threaded=False,
            collect_fn=lambda: C.collect(self.core, None, version='2.127.88 192.0.2.99', store=self.store,
                                         clock=lambda: 1060.0),
            version='2.127.88 192.0.2.99', data_dir=tmp.name,
            fire_fn=lambda k, t: True, notify_fn=lambda text: None)
        self.svc.start()
        self.addCleanup(self.svc.stop)

    def _run(self):
        for _ in range(3):
            self.svc.run_once()
            self.clock.t += 2.5
        self.store.set('Ping 198.51.100.7', 'from 203.0.113.10 ok', 'text', 'w1')    # a change of a value
        self.core.ui_snapshots.data['ports'][1]['running'] = True                      # a change of a port
        self.clock.t += 61
        self.svc.run_once()
        CmdAdapter.inbox.append(('popt/md1abc/cmd/notify', b'to 192.0.2.77', False))
        self.svc.run_once()
        self.conf['c'] = dict(self.conf['c'], enabled=False)                            # clean-up, offline
        self.svc.reload()
        self.svc.run_once()

    def _texts(self):
        out = []
        for call in self.fake.log:
            if call[0] == 'publish':
                out.extend((call[1], str(call[2])))
            elif call[0] == 'new':
                out.append(call[1])                                   # client id
            elif call[0] == 'connect':
                out.append(call[6])                                   # last will topic
            elif call[0] == 'subscribe':
                out.append(call[1])
        out.extend(str(v) for v in self.svc.status().values())
        return out

    def _keys(self):
        """ topics and unique_ids: here not even the slug form of an address (192_0_2_44) """
        out = []
        for call in self.fake.log:
            if call[0] == 'publish':
                out.append(call[1])
                if call[2]:
                    try:
                        out.append(json.loads(call[2]).get('unique_id') or '')
                    except (ValueError, AttributeError):
                        pass
        return out

    def test_nothing_out_carries_an_address(self):
        self._run()
        texts = self._texts()
        published = [c for c in self.fake.log if c[0] == 'publish']
        self.assertGreater(len(published), 30)                       # the way was really driven
        self.assertTrue(any('/sensors_s' in c[1] for c in published))
        self.assertTrue(any(c[2] == '' for c in published))         # the clean-up ran
        for text in texts:
            low = text.lower()
            self.assertIsNone(IPV4.search(text), text)
            self.assertIsNone(IPV6.search(text), text)
            for part in HOST_PARTS:
                self.assertNotIn(part, low, text)
        keys = self._keys()
        self.assertTrue(any(k.startswith('popt_md1abc_sensors_s') for k in keys))
        for key in keys:
            self.assertIsNone(IPV4_SLUG.search(key), key)
            self.assertNotIn('ping', key)
            self.assertNotIn('temp', key)

    def test_counter_check_the_patterns_find_them(self):
        """ the patterns would see what they look for """
        for text in ('x 192.0.2.5 y', 'ping_198_51_100_7', 'v6 2001:db8::1', 'fe80::1'):
            self.assertTrue(IPV4.search(text) or IPV4_SLUG.search(text) or IPV6.search(text), text)

    def test_connect_itself_has_the_broker(self):
        """ the only place the address may be: the broker connection (masked in the status) """
        self._run()
        self.assertEqual(self.fake.calls('connect')[0][1], '192.0.2.10')


if __name__ == '__main__':
    unittest.main()
