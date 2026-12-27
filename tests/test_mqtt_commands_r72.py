"""
PRIO 107 step 4 (DEV-Web/berichte/SKIZZE_MQTT_HA.md §4): incoming commands - rule trigger, notify with 'MQTT:',
limits, nothing subscribed while commands is off, security sums without topics; SECURITY>WEB-57 KANN 1 (the line
keeps tls_failed while the next attempt runs); OPEN_LOCAL_ONLY of DEV-Core (switching commands on from the
network is refused). No paho, no socket.
"""
import unittest

from cfg.mqtt_cfg import getNew_mqtt_cfg
from mqtt_client import commands as K
from mqtt_client import ha_discovery as H
from mqtt_client import mqtt_link as L
from mqtt_client import service as S
from mqtt_client.paho_adapter import RES_CONNECTED, RES_NET, RES_TLS
from mqtt_client.paho_check import PAHO_OK
from tests.test_mqtt_service_r72 import Clock, FakeAdapter, FakeMqtt, FakeSecurity, Fresh

PREFIX = 'popt/md1abc'
RULE = PREFIX + '/cmd/rule/tuer'


class Gate(Fresh):
    def setUp(self):
        super().setUp()
        for why in (K.DROP_RETAIN, K.DROP_SIZE, K.DROP_FLOOD, K.DROP_DENIED, K.DROP_BUSY, 'inbox'):
            from cfg import log_helpers
            log_helpers._THROTTLE.reset(('mqtt', 'cmd_drop', why))
            self.addCleanup(log_helpers._THROTTLE.reset, ('mqtt', 'cmd_drop', why))
        self.clock = Clock()
        self.fired, self.shown, self.reports = [], [], []
        self.ok = True
        self.gate = K.CommandGate(PREFIX, self.clock, fire=lambda k, t: self.fired.append((k, t)) or self.ok,
                                  notify=self.shown.append, report=lambda k, d: self.reports.append((k, d)))

    def send(self, topic, payload=b'', retain=False, step=1.1):
        self.clock.t += step
        return self.gate.handle(topic, payload, retain)


class TestWays(Gate):
    def test_rule_trigger_payload_not_read(self):
        self.assertEqual(self.send(RULE, b'{"egal": 1}'), K.DONE)
        self.assertEqual(self.fired, [('mqtt', RULE)])
        self.assertEqual(self.gate.subscription(), PREFIX + '/cmd/#')

    def test_rule_names(self):
        with self.assertLogs('mqtt_client.commands', 'WARNING'):
            for name in ('', 'a/b', 'x' * 33, 'ü', '+', '#'):
                self.assertEqual(self.send(PREFIX + '/cmd/rule/' + name), K.DROP_DENIED, name)
        self.assertEqual(self.fired, [])

    def test_notify_marked_and_visible(self):
        self.assertEqual(self.send(PREFIX + '/cmd/notify', 'Tür\x1b[2Joffen\r\nja‮!\x00'.encode()), K.DONE)
        self.assertEqual(self.shown, ['MQTT: Tür␛[2Joffen ja\\u202e!\\x00'])
        self.send(PREFIX + '/cmd/notify', ('x' * 300).encode()[:256])
        self.assertEqual(len(self.shown[-1]), len(K.MARK) + K.NOTIFY_MAX)
        with self.assertLogs('mqtt_client.commands', 'WARNING'):
            self.assertEqual(self.send(PREFIX + '/cmd/notify', b'  \n '), K.DROP_DENIED)

    def test_everything_else_denied(self):
        with self.assertLogs('mqtt_client.commands', 'WARNING'):
            for topic in (PREFIX + '/cmd/gpio_out/17', PREFIX + '/cmd/beacon', 'popt/other/cmd/rule/tuer',
                          PREFIX + '/status/online'):
                self.assertEqual(self.send(topic, b'ON'), K.DROP_DENIED, topic)
        self.assertEqual((self.fired, self.shown), ([], []))


class TestLimits(Gate):
    def test_retain_and_sizes(self):
        with self.assertLogs('mqtt_client.commands', 'WARNING'):
            self.assertEqual(self.send(RULE, retain=True), K.DROP_RETAIN)
            self.assertEqual(self.send(RULE, b'x' * 257), K.DROP_SIZE)
            self.assertEqual(self.send(PREFIX + '/cmd/rule/' + 'a' * 120), K.DROP_SIZE)
        self.assertEqual(self.send(RULE, b'x' * 256), K.DONE)          # the limit itself is allowed

    def test_per_topic_per_second_and_minute(self):
        with self.assertLogs('mqtt_client.commands', 'WARNING'):
            self.assertEqual(self.send(RULE, step=0), K.DONE)
            self.assertEqual(self.send(RULE, step=0.5), K.DROP_FLOOD)        # same topic within 1 s
            results = [self.send(PREFIX + '/cmd/rule/r{}'.format(n), step=0) for n in range(12)]
        self.assertEqual(results.count(K.DONE), K.PER_SECOND - 1)
        self.clock.t += 1.1
        before = len(self.fired)            # 10 of this minute so far
        with self.assertLogs('mqtt_client.commands', 'WARNING'):
            from cfg import log_helpers
            log_helpers._THROTTLE.reset(('mqtt', 'cmd_drop', K.DROP_FLOOD))
            done = sum(self.send(PREFIX + '/cmd/rule/m{}'.format(n), step=0.2) == K.DONE for n in range(200))
        self.assertEqual(before, K.PER_SECOND)
        self.assertEqual(done, K.PER_MINUTE - before)       # 5 per second is allowed, 120 per minute is not more

    def test_busy_rule_core_counts_as_flood(self):
        self.ok = False
        with self.assertLogs('mqtt_client.commands', 'WARNING'):
            self.assertEqual(self.send(RULE), K.DROP_BUSY)

    def test_security_sums_once_a_minute_without_topics(self):
        with self.assertLogs('mqtt_client.commands', 'WARNING'):
            self.send(PREFIX + '/cmd/nope', b'geheim')
            self.send(PREFIX + '/cmd/nope2', b'geheim')
            self.send(RULE, step=0)
            self.send(RULE, step=0)
        self.gate.flush()
        self.assertEqual(self.reports, [])                     # not yet a minute
        self.clock.t += 61
        self.gate.flush()
        self.assertEqual(self.reports, [('mqtt_flood', {'dropped': 1, 'limit': K.PER_MINUTE}),
                                        ('mqtt_cmd_denied', {'dropped': 2})])
        allowed = {'rc', 'series', 'err', 'dropped', 'limit', 'pin'}         # SECURITY>WEB-55 S4
        self.assertTrue(all(set(d) <= allowed for _k, d in self.reports))
        self.clock.t += 61
        self.gate.flush()
        self.assertEqual(len(self.reports), 2)                 # nothing new, nothing sent

    def test_inbox_overflow_counts_as_flood(self):
        """ SECURITY>WEB-60 KANN B: what the adapter dropped goes to security as mqtt_flood """
        with self.assertLogs('mqtt_client.commands', 'WARNING'):
            self.gate.count_flood(5)
        self.gate.count_flood(0)
        self.gate.count_flood(None)
        self.clock.t += 61
        self.gate.flush()
        self.assertEqual(self.reports, [('mqtt_flood', {'dropped': 5, 'limit': K.PER_MINUTE})])

    def test_never_raises(self):
        def boom(_k, _t):
            raise RuntimeError('x')
        gate = K.CommandGate(PREFIX, Clock(), fire=boom)
        with self.assertLogs('mqtt_client.commands', 'ERROR'):
            self.assertEqual(gate.handle(RULE, object()), K.DROP_DENIED)


class CmdAdapter(FakeAdapter):
    inbox = []
    dropped = 0

    def subscribe(self, topic):
        self.log.append(('subscribe', topic))
        return True

    def messages(self):
        out, CmdAdapter.inbox[:] = list(CmdAdapter.inbox), []
        return out

    def take_dropped(self):
        n, CmdAdapter.dropped = CmdAdapter.dropped, 0
        return n


class CmdMqtt(FakeMqtt):
    def __call__(self, client_id):
        self.log.append(('new', client_id))
        adapter = CmdAdapter(self.plan, self.log)
        self.adapters.append(adapter)
        return adapter


def cfg(**over):
    d = dict(getNew_mqtt_cfg(), enabled=True, host='192.0.2.10')
    d.update(over)
    return d


class TestService(Fresh):
    def make(self, fake, **over):
        CmdAdapter.inbox[:] = []
        self.store = {'c': cfg(**over)}
        self.sec, self.clock, self.fired, self.shown = FakeSecurity(), Clock(), [], []
        svc = S.MqttService(lambda: self.store['c'], self.sec, call_getter=lambda: 'MD1ABC', adapter_factory=fake,
                            paho_state_fn=lambda: PAHO_OK, clock=self.clock, rand=lambda: 0.5, threaded=False,
                            fire_fn=lambda k, t: self.fired.append((k, t)) or True, notify_fn=self.shown.append)
        svc.start()
        self.addCleanup(svc.stop)
        return svc

    def test_off_nothing_subscribed(self):
        fake = CmdMqtt()
        svc = self.make(fake)
        svc.run_once()
        CmdAdapter.inbox.append((RULE, b'', False))
        svc.run_once()
        self.assertEqual((fake.calls('subscribe'), self.fired), ([], []))

    def test_on_subscribes_fires_and_shows(self):
        fake = CmdMqtt()
        svc = self.make(fake, commands=True, entities=dict(getNew_mqtt_cfg()['entities'], notify=True))
        svc.run_once()
        self.assertEqual(fake.calls('subscribe'), [('subscribe', PREFIX + '/cmd/#')])
        CmdAdapter.inbox.extend([(RULE, b'1', False), (PREFIX + '/cmd/notify', b'Hallo', False)])
        svc.run_once()
        self.assertEqual((self.fired, self.shown), ([('mqtt', RULE)], ['MQTT: Hallo']))

    def test_adapter_overflow_reaches_security(self):
        fake = CmdMqtt()
        svc = self.make(fake, commands=True)
        svc.run_once()
        CmdAdapter.dropped = 7
        from cfg import log_helpers
        log_helpers._THROTTLE.reset(('mqtt', 'cmd_drop', 'inbox'))
        with self.assertLogs('mqtt_client.commands', 'WARNING'):
            svc.run_once()
        self.clock.t += 61
        svc.run_once()
        self.assertIn(('report', 'mqtt', '', 'mqtt_flood', {'dropped': 7, 'limit': K.PER_MINUTE}), self.sec.calls)

    def test_switching_commands_off_rebuilds_without_subscription(self):
        fake = CmdMqtt()
        svc = self.make(fake, commands=True)
        svc.run_once()
        self.store['c'] = cfg(commands=False)
        svc.reload()
        svc.run_once()
        self.assertEqual(len(fake.calls('connect')), 2)
        self.assertEqual(len(fake.calls('subscribe')), 1)

    def test_broken_outlets_never_stop_the_link(self):
        fake = CmdMqtt()
        svc = self.make(fake, commands=True, entities=dict(getNew_mqtt_cfg()['entities'], notify=True))

        def boom(*_a):
            raise AttributeError('no automation')
        svc._fire = boom
        svc._notify = boom
        svc.run_once()
        CmdAdapter.inbox.extend([(RULE, b'', False), (PREFIX + '/cmd/notify', b'x', False)])
        with self.assertLogs('mqtt_client', 'WARNING'):
            svc.run_once()
        self.assertEqual(svc.status()['state'], L.STATE_CONNECTED)


class TestNotifyOnlyWithItsGroup(Fresh):
    """ SECURITY>KOORDINATION-540 SOLL 7: cmd/notify only with entities.notify is True, also on a reload """
    make = TestService.make

    def test_without_the_group_notify_is_refused(self):
        fake = CmdMqtt()
        svc = self.make(fake, commands=True)
        svc.run_once()
        CmdAdapter.inbox.extend([(PREFIX + '/cmd/notify', b'Hallo', False), (RULE, b'1', False)])
        svc.run_once()
        self.assertEqual((self.shown, self.fired), ([], [('mqtt', RULE)]))

    def test_truthy_but_not_true_is_off(self):
        self.assertFalse(S.notify_need(cfg(commands=True, entities={'notify': 1})))
        self.assertFalse(S.notify_need(cfg(commands=1, entities=dict(getNew_mqtt_cfg()['entities'], notify=True))))
        self.assertFalse(S.notify_need(cfg(commands=False, entities=dict(getNew_mqtt_cfg()['entities'], notify=True))))
        self.assertTrue(S.notify_need(cfg(commands=True, entities=dict(getNew_mqtt_cfg()['entities'], notify=True))))
        self.assertFalse(S.notify_need(None))

    def test_switching_the_group_rebuilds(self):
        fake = CmdMqtt()
        svc = self.make(fake, commands=True, entities=dict(getNew_mqtt_cfg()['entities'], notify=True))
        svc.run_once()
        self.store['c'] = cfg(commands=True)
        svc.reload()
        svc.run_once()
        self.assertEqual(len(fake.calls('connect')), 2)
        CmdAdapter.inbox.append((PREFIX + '/cmd/notify', b'Hallo', False))
        svc.run_once()
        self.assertEqual(self.shown, [])
        self.store['c'] = cfg(commands=True, entities=dict(getNew_mqtt_cfg()['entities'], notify=True))
        svc.reload()
        svc.run_once()
        self.assertEqual(len(fake.calls('connect')), 3)
        CmdAdapter.inbox.append((PREFIX + '/cmd/notify', b'Hallo', False))
        svc.run_once()
        self.assertEqual(self.shown, ['MQTT: Hallo'])


class TestLineKeepsTlsFailed(Fresh):
    """ SECURITY>WEB-57 KANN 1: connecting is no state of the line """
    def test_no_waiting_between_tls_failed_and_the_next_result(self):
        sec, clock = FakeSecurity(), Clock()
        svc = S.MqttService(lambda: cfg(tls=True), sec, adapter_factory=FakeMqtt((RES_TLS, 'SSLError'),
                                                                               (RES_CONNECTED, 0)),
                            paho_state_fn=lambda: PAHO_OK, clock=clock, rand=lambda: 0.5, threaded=False)
        svc.start()
        self.addCleanup(svc.stop)
        with self.assertLogs('mqtt_client.mqtt_link', 'WARNING'):
            svc.run_once()
        clock.t = svc._link.next_try
        svc.run_once()
        states = [c[2] for c in sec.of('state')]
        self.assertEqual(states, ['tls_failed', 'connected'])


class StatusSeen(FakeMqtt):
    """ records the service status while a connect is running """
    def __init__(self, svc_box, *plan):
        super().__init__(*plan)
        self.box, self.seen = svc_box, []

    def __call__(self, client_id):
        adapter = super().__call__(client_id)
        connect = adapter.connect

        def watched(*args, **kwargs):
            self.seen.append(self.box[0].status()['state'])
            return connect(*args, **kwargs)
        adapter.connect = watched
        return adapter


class TestStatusKeepsTlsFailed(Fresh):
    """ TESTWACHE (f50f56038): status() says tls_failed after a TLS error, during the next attempt and after
        'reconnect', until another result - as the security line """
    def make(self, *plan):
        self.sec, self.clock, box = FakeSecurity(), Clock(), []
        self.fake = StatusSeen(box, *plan)
        svc = S.MqttService(lambda: cfg(tls=True), self.sec, adapter_factory=self.fake,
                            paho_state_fn=lambda: PAHO_OK, clock=self.clock, rand=lambda: 0.5, threaded=False)
        box.append(svc)
        svc.start()
        self.addCleanup(svc.stop)
        return svc

    def test_stays_until_the_next_result(self):
        svc = self.make((RES_TLS, 'SSLError'), (RES_TLS, 'SSLError'), (RES_NET, 'timeout'), (RES_CONNECTED, 0))
        with self.assertLogs('mqtt_client.mqtt_link', 'WARNING'):
            svc.run_once()
        self.assertEqual(svc.status()['state'], 'tls_failed')                  # at once after the attempt
        self.clock.t += 1
        svc.run_once()
        self.assertEqual(svc.status()['state'], 'tls_failed')                  # while waiting
        svc.reconnect()
        svc.run_once()                                                        # 'reconnect': a new TLS error
        self.assertEqual(svc.status()['state'], 'tls_failed')
        self.clock.t = svc._link.next_try
        svc.run_once()                                                        # a network error is a new result
        self.assertEqual(svc.status()['state'], L.STATE_WAITING)
        self.clock.t = svc._link.next_try
        svc.run_once()
        self.assertEqual(svc.status()['state'], L.STATE_CONNECTED)
        self.assertEqual(self.fake.seen, ['connecting', 'tls_failed', 'tls_failed', 'connecting'])   # in each connect
        self.assertEqual([c[2] for c in self.sec.of('state')], ['tls_failed', 'waiting', 'connected'])


class TestHaNotify(unittest.TestCase):
    def test_only_with_commands_on(self):
        groups = dict(getNew_mqtt_cfg()['entities'], notify=True)
        self.assertEqual([t for t in H.configs({}, cfg(entities=groups), 'MD1ABC', '') if '/notify/' in t], [])
        conf = H.configs({}, cfg(entities=groups, commands=True), 'MD1ABC', '')
        payload = __import__('json').loads(conf['homeassistant/notify/popt_md1abc/notify_sysop/config'])
        self.assertEqual(payload['command_topic'], PREFIX + '/cmd/notify')
        self.assertNotIn('state_topic', payload)


def _open_local_only():
    try:
        from core.ui_port import net_admin
    except Exception:       # noqa: BLE001 - without the core module the class is skipped
        return None
    return net_admin if hasattr(net_admin, 'OPEN_LOCAL_ONLY') else None


@unittest.skipUnless(_open_local_only(), 'OPEN_LOCAL_ONLY of DEV-Core (95dac7170) not merged')
class TestOpenLocalOnly(unittest.TestCase):
    """ commands and enabled: switching on only at the PoPT computer, off always (SECURITY>WEB-53 Q2) """
    def test_commands_and_enabled_on_are_refused_from_the_network(self):
        net_admin = _open_local_only()
        self.assertLessEqual({'enabled', 'commands'}, set(net_admin.OPEN_LOCAL_ONLY['mqtt_cfg']))
        old = cfg(enabled=False, commands=False)
        self.assertEqual(set(net_admin.opening_local_only('mqtt_cfg', old, dict(old, commands=True))),
                         {'commands'})
        on = cfg(commands=True)
        self.assertEqual(set(net_admin.opening_local_only('mqtt_cfg', on, dict(on, commands=False))), set())


if __name__ == '__main__':
    unittest.main()
