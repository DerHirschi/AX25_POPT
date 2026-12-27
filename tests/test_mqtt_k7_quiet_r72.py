"""
SECURITY>KOORDINATION-540 K7 (R72 PRIO 107): no silent except in the MQTT client, and the return value of subscribe
counts - with commands on, a broker that takes no subscription is no connection (the link waits the backoff and tries
again instead of showing 'connected' while no command can arrive). Logs carry the exception class only, never its
text (it may name the user or the host). No paho, no socket.
"""
import logging
import unittest

from cfg import log_helpers
from mqtt_client import commands as K
from mqtt_client import mqtt_link as L
from mqtt_client import paho_adapter as A
from tests.test_mqtt_service_r72 import Clock, FakeAdapter, FakeMqtt, Fresh, cfg

PREFIX = 'popt/md1abc'
SECRET_TEXT = 'md1abc at 192.0.2.10 refused'          # what an exception text could say


class SubAdapter(FakeAdapter):
    answers = []

    def subscribe(self, topic):
        self.log.append(('subscribe', topic))
        return SubAdapter.answers.pop(0) if SubAdapter.answers else True

    def messages(self):
        return []


class SubMqtt(FakeMqtt):
    def __call__(self, client_id):
        self.log.append(('new', client_id))
        adapter = SubAdapter(self.plan, self.log)
        self.adapters.append(adapter)
        return adapter


class Boom:
    """ a paho client whose every call raises with a text that must not reach the log """
    def __getattr__(self, name):
        def call(*_a, **_k):
            raise OSError(SECRET_TEXT)
        return call


class SubscribeCounts(Fresh):
    def setUp(self):
        super().setUp()
        log_helpers._THROTTLE.reset(('mqtt', 'subscribe'))
        self.addCleanup(log_helpers._THROTTLE.reset, ('mqtt', 'subscribe'))
        self.clock = Clock()
        self.states = []
        self.fake = SubMqtt()
        gate = K.CommandGate(PREFIX, self.clock, fire=lambda k, t: True)
        self.link = L.MqttLink(cfg(commands=True), PREFIX, 'popt-md1abc', self.fake, self.clock, lambda: 0.5,
                               on_state=lambda state, error: self.states.append(state), commands=gate)

    def test_refused_subscription_is_no_connection(self):
        SubAdapter.answers[:] = [False]
        with self.assertLogs('mqtt_client.mqtt_link', 'WARNING') as logs:
            self.link.step()
        self.assertEqual(self.link.state, L.STATE_WAITING)
        self.assertEqual(self.link.last_error, 'subscribe')
        self.assertNotIn(L.STATE_CONNECTED, self.states)
        self.assertEqual(self.fake.calls('disconnect'), [('disconnect',)])
        self.assertFalse([c for c in self.fake.calls('publish') if c[2] == 'online'], 'online without commands')
        self.assertNotIn(cfg()['mqtt_pass'], '\n'.join(logs.output))
        self.assertGreater(self.link.next_try, self.clock.t, 'tries again only after the backoff')

    def test_next_try_after_the_backoff_connects(self):
        SubAdapter.answers[:] = [False, True]
        with self.assertLogs('mqtt_client.mqtt_link', 'WARNING'):
            self.link.step()
        self.clock.t = self.link.next_try + 0.1
        self.link.step()
        self.assertEqual(self.link.state, L.STATE_CONNECTED)
        self.assertEqual(len(self.fake.calls('subscribe')), 2)
        self.assertTrue([c for c in self.fake.calls('publish') if c[2] == 'online'])

    def test_without_commands_no_subscription_asked(self):
        link = L.MqttLink(cfg(), PREFIX, 'popt-md1abc', self.fake, self.clock, lambda: 0.5)
        link.step()
        self.assertEqual((link.state, self.fake.calls('subscribe')), (L.STATE_CONNECTED, []))


class NoSilentExcept(unittest.TestCase):
    def adapter(self):
        adapter = object.__new__(A.PahoAdapter)     # no paho needed: only the methods with a broken client
        adapter._client = Boom()
        adapter._up = True
        return adapter

    def reset(self, where):
        key = ('mqtt', 'paho', where, 'OSError')
        log_helpers._THROTTLE.reset(key)
        self.addCleanup(log_helpers._THROTTLE.reset, key)

    def test_adapter_logs_the_class_only(self):
        adapter = self.adapter()
        for where in ('subscribe', 'loop', 'publish', 'disconnect'):
            self.reset(where)
        with self.assertLogs('mqtt_client.paho_adapter', logging.DEBUG) as logs:
            self.assertFalse(adapter.subscribe('popt/md1abc/cmd/#'))
            self.assertFalse(adapter.loop(0.1))
            self.assertFalse(adapter.publish('t', 'x'))
            adapter.disconnect()
        text = '\n'.join(logs.output)
        for where in ('subscribe', 'loop', 'publish', 'disconnect'):
            self.assertIn(f'paho {where} failed (OSError)', text)
        self.assertNotIn(SECRET_TEXT, text)
        self.assertTrue(any(r.levelno == logging.WARNING and 'subscribe' in r.getMessage() for r in logs.records))

    def test_link_close_logs_what_was_not_sent(self):
        key = ('mqtt', 'close', 'OSError')
        log_helpers._THROTTLE.reset(key)
        self.addCleanup(log_helpers._THROTTLE.reset, key)
        fake = FakeMqtt()
        link = L.MqttLink(cfg(), PREFIX, 'popt-md1abc', fake, Clock(), lambda: 0.5)
        link.step()

        def broken(*_a, **_k):
            raise OSError(SECRET_TEXT)
        link._adapter.publish = broken
        with self.assertLogs('mqtt_client.mqtt_link', 'WARNING') as logs:
            link.close()
        self.assertIn('OSError', '\n'.join(logs.output))
        self.assertNotIn(SECRET_TEXT, '\n'.join(logs.output))
        self.assertEqual(fake.calls('disconnect'), [('disconnect',)])

    def test_no_bare_pass_left(self):
        import ast
        import inspect
        from mqtt_client import mqtt_link, service
        for mod in (A, mqtt_link, service):
            for node in ast.walk(ast.parse(inspect.getsource(mod))):
                if isinstance(node, ast.ExceptHandler) and node.type is not None \
                        and getattr(node.type, 'id', '') == 'Exception':
                    self.assertFalse(len(node.body) == 1 and isinstance(node.body[0], ast.Pass),
                                     f'{mod.__name__}:{node.lineno} except Exception: pass')


if __name__ == '__main__':
    unittest.main()
