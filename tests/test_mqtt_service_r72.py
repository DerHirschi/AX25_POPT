"""
PRIO 107 step 2 (DEV-Web/berichte/ENTWURF_MQTT_S2.md): MqttLink and MqttService against FakeMqtt - no paho, no
socket. Security per SECURITY>WEB-55 (register_service with state, set_service_state, report with rc/series/err/host,
count per publish), core per DEV-Core CORE-14 (change listener, steps with try, stop before the automation).
"""
import ast
import logging
import os
import re
import socket
import threading
import time
import unittest

from cfg import log_helpers
from cfg.mqtt_cfg import getNew_mqtt_cfg
from mqtt_client import mqtt_link as L
from mqtt_client import service as S
from mqtt_client.paho_adapter import RES_AUTH, RES_CONNECTED, RES_NET, RES_REFUSED, RES_TLS
from mqtt_client.paho_check import PAHO_MISSING, PAHO_OK, PAHO_OLD

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BROKER = '192.0.2.10'          # RFC 5737
PEER = '192.0.2.11'
SECRET = 'geheim-Pw-r72'
USER = 'md1abc'


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class FakeAdapter:
    def __init__(self, plan, log):
        self.plan, self.log, self.up = plan, log, False

    def connect(self, host, port, tls, tls_ca, user, password, will_topic, clock=None):
        self.log.append(('connect', host, port, tls, user, password, will_topic))
        result = self.plan.pop(0) if self.plan else (RES_CONNECTED, 0)
        self.up = result[0] == RES_CONNECTED
        return result

    def peer_ip(self):
        return PEER

    def loop(self, timeout):
        if self.log and self.log[-1] == ('drop',):
            self.up = False
        return self.up

    def publish(self, topic, payload, qos=0, retain=False):
        self.log.append(('publish', topic, payload, qos, retain))
        return self.up

    def disconnect(self):
        self.up = False
        self.log.append(('disconnect',))


class FakeMqtt:
    """ the adapter factory: records every call; plan = results of the next connects """
    def __init__(self, *plan):
        self.plan, self.log, self.adapters = list(plan), [], []

    def __call__(self, client_id):
        self.log.append(('new', client_id))
        adapter = FakeAdapter(self.plan, self.log)
        self.adapters.append(adapter)
        return adapter

    def calls(self, name):
        return [c for c in self.log if c[0] == name]

    def drop(self):
        self.log.append(('drop',))


class FakeSecurity:
    def __init__(self):
        self.calls = []

    def register_service(self, service, proto='', port_id=-1, local=None, state=''):
        self.calls.append(('register', service, proto, port_id, tuple(local or ()), state))

    def unregister_service(self, service, port_id=-1):
        self.calls.append(('unregister', service, port_id))

    def set_service_state(self, service, state):
        self.calls.append(('state', service, state))
        return True

    def report(self, service, ip, kind, port_id=-1, **detail):
        self.calls.append(('report', service, ip, kind, detail))

    def count(self, service, ip, rx=0, tx=0, port_id=-1, packets=1):
        self.calls.append(('count', service, ip, tx))

    def of(self, name):
        return [c for c in self.calls if c[0] == name]


THROTTLE_KEYS = (('mqtt', 'tls'), ('mqtt', 'net'), ('mqtt', 'lost'), ('mqtt', 'queue_full'))


def setUpModule():
    for key in THROTTLE_KEYS:
        log_helpers._THROTTLE.reset(key)


class Fresh(unittest.TestCase):
    """ the throttled log lines of mqtt_link come again in every test """
    def setUp(self):
        for key in THROTTLE_KEYS:
            log_helpers._THROTTLE.reset(key)
            self.addCleanup(log_helpers._THROTTLE.reset, key)


def cfg(**over):
    d = dict(getNew_mqtt_cfg(), enabled=True, host=BROKER, user=USER, mqtt_pass=SECRET)
    d.update(over)
    return d


def link(fake, clock, **over):
    return L.MqttLink(cfg(**over), 'popt/md1abc', 'popt-md1abc', fake, clock, lambda: 0.5)


class TestBackoff(Fresh):
    def test_sequence_and_cap(self):
        clock, fake = Clock(), FakeMqtt(*[(RES_NET, 'OSError')] * 10)
        lk = link(fake, clock)
        waits = []
        for _ in range(10):
            clock.t = lk.next_try
            lk.step()
            waits.append(round(lk.next_try - clock.t))
        self.assertEqual(waits, [2, 4, 8, 16, 32, 64, 128, 256, 300, 300])
        self.assertEqual((lk.state, lk.last_error), (L.STATE_WAITING, RES_NET))

    def test_jitter_is_20_percent(self):
        for rnd, factor in ((0.0, 0.8), (1.0, 1.2)):
            lk = L.MqttLink(cfg(), 'p', 'c', FakeMqtt((RES_NET, 'x')), Clock(), lambda r=rnd: r)
            lk.step()
            self.assertAlmostEqual(lk.next_try - 1000.0, 2.0 * factor)

    def test_no_try_before_the_time(self):
        clock, fake = Clock(), FakeMqtt((RES_NET, 'x'))
        lk = link(fake, clock)
        lk.step()
        clock.t += 1.0
        lk.step()
        self.assertEqual(len(fake.calls('connect')), 1)

    def test_reset_after_a_connection_that_held_60_s(self):
        for held, expect in ((61, 2), (10, 8)):
            with self.subTest(held=held):
                clock = Clock()
                fake = FakeMqtt((RES_NET, 'x'), (RES_NET, 'x'), (RES_CONNECTED, 0))
                lk = link(fake, clock)
                for _ in range(3):
                    clock.t = lk.next_try
                    lk.step()
                self.assertEqual(lk.state, L.STATE_CONNECTED)
                clock.t += held
                fake.drop()
                lk.step()
                self.assertEqual(round(lk.next_try - clock.t), expect)


class TestAvailability(Fresh):
    def test_lwt_online_offline(self):
        clock, fake = Clock(), FakeMqtt()
        lk = link(fake, clock)
        lk.step()
        self.assertEqual(fake.calls('connect')[0][6], 'popt/md1abc/availability')        # the LWT topic
        self.assertIn(('publish', 'popt/md1abc/availability', 'online', 1, True), fake.log)
        lk.close()
        tail = fake.log[-2:]
        self.assertEqual(tail, [('publish', 'popt/md1abc/availability', 'offline', 1, True), ('disconnect',)])

    def test_queue_256_drops_the_oldest(self):
        clock, fake = Clock(), FakeMqtt()
        lk = link(fake, clock)
        with self.assertLogs('mqtt_client.mqtt_link', 'WARNING'):
            for n in range(L.QUEUE_MAX + 3):
                lk.publish('status', str(n))
        self.assertEqual((lk.queued(), lk.dropped), (L.QUEUE_MAX, 3))
        lk.step()
        lk.step()
        sent = [c[2] for c in fake.calls('publish') if c[1] == 'popt/md1abc/status']
        self.assertEqual(sent[0], '3')
        self.assertEqual(len(sent), L.QUEUE_MAX)
        self.assertEqual(lk.sent, L.QUEUE_MAX)


class TestAuth(Fresh):
    def test_300_s_and_stop_after_three(self):
        clock, fake = Clock(), FakeMqtt(*[(RES_AUTH, 5)] * 4)
        events = []
        lk = L.MqttLink(cfg(), 'p', 'c', fake, clock, lambda: 0.5, on_event=lambda *a: events.append(a))
        with self.assertLogs('mqtt_client.mqtt_link', 'WARNING') as logs:
            for _ in range(3):
                clock.t = lk.next_try
                lk.step()
                if lk.state == L.STATE_WAITING:
                    self.assertEqual(lk.next_try - clock.t, L.AUTH_WAIT_S)
        self.assertEqual(lk.state, L.STATE_AUTH_FAILED)
        self.assertEqual([e[2]['series'] for e in events], [1, 2, 3])
        self.assertEqual({(e[0], e[1], e[2]['rc']) for e in events}, {('mqtt_auth_fail', PEER, 5)})
        clock.t += 10000
        lk.step()
        self.assertEqual(len(fake.calls('connect')), 3)           # stopped
        text = '\n'.join(logs.output)
        self.assertNotIn(SECRET, text)
        self.assertNotIn(USER, text)
        self.assertNotIn(BROKER, text)

    def test_reset_halt_tries_at_once_and_counts_anew(self):
        clock, fake = Clock(), FakeMqtt(*[(RES_AUTH, 4)] * 3 + [(RES_AUTH, 4)])
        lk = link(fake, clock)
        with self.assertLogs('mqtt_client.mqtt_link', 'WARNING'):
            for _ in range(3):
                clock.t = lk.next_try
                lk.step()
            lk.reset_halt()
            lk.step()
        self.assertEqual(len(fake.calls('connect')), 4)
        self.assertEqual((lk.state, lk.auth_fails), (L.STATE_WAITING, 1))

    def test_other_refusal_is_no_auth(self):
        clock, events = Clock(), []
        lk = L.MqttLink(cfg(), 'p', 'c', FakeMqtt((RES_REFUSED, 2)), clock, lambda: 0.5,
                        on_event=lambda *a: events.append(a))
        lk.step()
        self.assertEqual((events, lk.last_error, lk.auth_fails), ([], RES_REFUSED, 0))


class TestTls(Fresh):
    def test_event_60_s_no_stop(self):
        clock, events = Clock(), []
        fake = FakeMqtt(*[(RES_TLS, 'SSLCertVerificationError')] * 5)
        lk = L.MqttLink(cfg(tls=True), 'p', 'c', fake, clock, lambda: 0.5, on_event=lambda *a: events.append(a))
        with self.assertLogs('mqtt_client.mqtt_link', 'WARNING'):
            for _ in range(5):
                clock.t = lk.next_try
                lk.step()
                self.assertGreaterEqual(lk.next_try - clock.t, L.TLS_WAIT_MIN_S)
        self.assertEqual((lk.state, lk.last_error), (L.STATE_TLS_FAILED, 'tls'))
        self.assertEqual(events[0], ('mqtt_tls_fail', PEER, {'err': 'SSLCertVerificationError',
                                                               'host': lk.broker}))
        self.assertTrue(lk.broker.startswith('host-'))

    def test_step_never_raises(self):
        def broken(_cid):
            raise RuntimeError(SECRET)
        lk = L.MqttLink(cfg(), 'p', 'c', broken, Clock(), lambda: 0.5)
        with self.assertLogs('mqtt_client.mqtt_link', 'ERROR') as logs:
            self.assertEqual(lk.step(), L.IDLE_S)
        self.assertEqual((lk.state, lk.last_error), (L.STATE_WAITING, 'internal'))
        self.assertNotIn(SECRET, '\n'.join(logs.output))


class _Svc(Fresh):
    def make(self, paho=PAHO_OK, fake=None, **over):
        self.store = {'c': cfg(**over)}
        self.sec, self.fake, self.clock = FakeSecurity(), fake or FakeMqtt(), Clock()
        svc = S.MqttService(lambda: self.store['c'], self.sec, call_getter=lambda: 'MD1ABC-2',
                            adapter_factory=self.fake, paho_state_fn=lambda: paho, clock=self.clock,
                            rand=lambda: 0.5, threaded=False)
        svc.start()
        self.addCleanup(svc.stop)
        return svc


class TestServiceSecurity(_Svc):
    def test_register_states_count_unregister(self):
        svc = self.make()
        self.assertEqual(self.sec.calls[0], ('register', 'mqtt', 'tcp_client', -1, (), 'waiting'))
        svc.publish('status', 'abc', retain=True)
        svc.run_once()
        svc.run_once()
        self.assertIn(('state', 'mqtt', 'connected'), self.sec.calls)
        self.assertIn(('count', 'mqtt', PEER, 3), self.sec.calls)
        self.assertIn(('publish', 'popt/md1abc/status', 'abc', 0, True), self.fake.log)
        self.assertEqual(self.fake.calls('new'), [('new', 'popt-md1abc')])
        svc.stop()
        self.assertEqual(self.sec.calls[-1], ('unregister', 'mqtt', -1))
        self.assertEqual(self.fake.log[-2][2], 'offline')

    def test_auth_and_tls_reach_security(self):
        svc = self.make(fake=FakeMqtt((RES_AUTH, 5), (RES_TLS, 'SSLError')))
        with self.assertLogs('mqtt_client.mqtt_link', 'WARNING'):
            svc.run_once()
            self.clock.t = svc._link.next_try
            svc.run_once()
        reports = self.sec.of('report')
        self.assertEqual([(r[2], r[3]) for r in reports], [(PEER, 'mqtt_auth_fail'), (PEER, 'mqtt_tls_fail')])
        self.assertEqual(set(reports[0][4]), {'rc', 'series', 'host'})
        self.assertEqual(set(reports[1][4]), {'err', 'host'})
        self.assertIn(('state', 'mqtt', 'tls_failed'), self.sec.calls)
        self.assertNotIn(SECRET, repr(self.sec.calls))
        self.assertNotIn(USER, repr(self.sec.calls))

    def test_security_without_client_states_and_broken_security(self):
        class Old(FakeSecurity):
            def register_service(self, service, proto='', port_id=-1, local=None):
                self.calls.append(('register', service, proto))

            set_service_state = None

        class Broken:
            def __getattr__(self, name):
                def fail(*a, **k):
                    raise RuntimeError('x')
                return fail
        for sec in (Old(), Broken(), None):
            with self.subTest(type(sec).__name__):
                svc = S.MqttService(lambda: cfg(), sec, adapter_factory=FakeMqtt(), paho_state_fn=lambda: PAHO_OK,
                                    clock=Clock(), threaded=False)
                with self.assertLogs('mqtt_client', 'INFO'):
                    svc.start()
                    svc.run_once()
                    svc.stop()
                self.assertEqual(svc.status()['state'], S.STATE_OFF)


class TestServiceLife(_Svc):
    def test_off_and_without_paho_nothing_starts(self):
        for paho, over, state in ((PAHO_OK, {'enabled': False}, 'off'), (PAHO_OK, {'host': ''}, 'off'),
                                  (PAHO_MISSING, {}, 'no_paho'), (PAHO_OLD, {}, 'paho_old')):
            with self.subTest(state=state, over=over):
                fake = FakeMqtt()
                svc = self.make(paho=paho, fake=fake, **over)
                self.assertIsNone(svc.run_once())
                self.assertEqual(svc.status()['state'], state)
                self.assertEqual((fake.log, self.sec.calls), ([], []))

    def test_reload_is_a_flag_the_thread_rebuilds(self):
        svc = self.make()
        svc.run_once()
        self.store['c'] = cfg(host='192.0.2.20')
        svc.reload()
        self.assertEqual(len(self.fake.calls('connect')), 1)         # nothing in the caller's thread
        svc.run_once()
        svc.run_once()
        self.assertEqual([c[1] for c in self.fake.calls('connect')], [BROKER, '192.0.2.20'])
        self.assertEqual([c[0] for c in self.sec.calls if c[0] in ('register', 'unregister')],
                         ['register', 'unregister', 'register'])

    def test_reload_off_unregisters_and_on_again(self):
        svc = self.make()
        svc.run_once()
        self.store['c'] = cfg(enabled=False)
        svc.reload()
        self.assertIsNone(svc.run_once())
        self.assertEqual((svc.status()['state'], self.sec.calls[-1]), ('off', ('unregister', 'mqtt', -1)))
        self.store['c'] = cfg()
        svc.reload()
        svc.run_once()
        self.assertEqual(svc.status()['state'], L.STATE_CONNECTED)

    def test_same_cfg_reload_lifts_the_stop(self):
        svc = self.make(fake=FakeMqtt(*[(RES_AUTH, 5)] * 3))
        with self.assertLogs('mqtt_client.mqtt_link', 'WARNING'):
            for _ in range(3):
                self.clock.t = svc._link.next_try
                svc.run_once()
        self.assertEqual(svc.status()['state'], L.STATE_AUTH_FAILED)
        svc.reload()                            # e.g. the interval changed: no rebuild, the stop is lifted
        svc.run_once()
        self.assertEqual(svc.status()['state'], L.STATE_CONNECTED)
        self.assertEqual(len(self.fake.calls('new')), 4)

    def test_reconnect_button(self):
        svc = self.make(fake=FakeMqtt(*[(RES_AUTH, 5)] * 3))
        with self.assertLogs('mqtt_client.mqtt_link', 'WARNING'):
            for _ in range(3):
                self.clock.t = svc._link.next_try
                svc.run_once()
        svc.reconnect()
        svc.run_once()
        self.assertEqual(svc.status()['state'], L.STATE_CONNECTED)

    def test_status_has_no_secrets(self):
        svc = self.make()
        svc.run_once()
        st = svc.status()
        self.assertEqual(set(st), {'state', 'broker', 'since', 'next_try', 'sent', 'dropped', 'queued',
                                   'last_error'})
        for value in (SECRET, USER, BROKER):
            self.assertNotIn(value, repr(st))

    def test_client_id(self):
        self.assertEqual(S.client_id_of({}, 'MD1ABC-7'), 'popt-md1abc')
        self.assertEqual(S.client_id_of({}, ''), 'popt')
        self.assertEqual(S.client_id_of({'client_id': 'own_1'}, 'MD1ABC'), 'own_1')


class TestThreadAndListener(Fresh):
    def test_thread_listener_stop_within_budget(self):
        store = {'c': cfg(enabled=False)}
        sec, fake = FakeSecurity(), FakeMqtt()

        class Cfg:
            listeners = []

            def add_change_listener(self, fnc):
                self.listeners.append(fnc)

            def remove_change_listener(self, fnc):
                self.listeners.remove(fnc)
        pc = Cfg()
        def mine():
            return [t for t in threading.enumerate() if t.name == 'popt-mqtt' and t not in before]
        before = set(threading.enumerate())
        svc = S.MqttService(lambda: store['c'], sec, adapter_factory=fake, paho_state_fn=lambda: PAHO_OK)
        detach = svc.attach(pc)
        svc.start()
        self.assertEqual(mine(), [])                 # off: no thread (TK-GC1)
        store['c'] = cfg()
        for fnc in list(pc.listeners):
            fnc('ports', 1)                 # other areas: nothing
            fnc('mqtt_cfg', 2)
        deadline = time.monotonic() + 3
        while svc.status()['state'] != L.STATE_CONNECTED and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertEqual(svc.status()['state'], L.STATE_CONNECTED)
        self.assertEqual(len(mine()), 1)
        store['c'] = cfg(enabled=False)              # off again: the thread ends by itself
        pc.listeners[0]('mqtt_cfg', 3)
        deadline = time.monotonic() + 3
        while mine() and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertEqual((mine(), svc.status()['state']), ([], 'off'))
        store['c'] = cfg()
        pc.listeners[0]('mqtt_cfg', 4)
        deadline = time.monotonic() + 3
        while svc.status()['state'] != L.STATE_CONNECTED and time.monotonic() < deadline:
            time.sleep(0.02)
        t0 = time.monotonic()
        svc.stop()
        self.assertLess(time.monotonic() - t0, S.JOIN_S)
        self.assertEqual(mine(), [])
        self.assertEqual(sec.calls[-1], ('unregister', 'mqtt', -1))
        detach()
        self.assertEqual(pc.listeners, [])

    def test_no_socket_without_paho(self):
        orig = socket.socket

        def refuse(*a, **k):
            raise AssertionError('socket opened')
        socket.socket = refuse
        self.addCleanup(setattr, socket, 'socket', orig)
        svc = S.MqttService(lambda: cfg(), FakeSecurity(), paho_state_fn=lambda: PAHO_MISSING, threaded=False)
        with self.assertLogs('mqtt_client.service', 'WARNING'):
            svc.start()
        svc.run_once()
        svc.stop()
        self.assertEqual(svc.status()['state'], S.STATE_OFF)


def _engine_has_client_states():
    try:
        from core.security.engine import SecurityEngine
    except Exception:       # noqa: BLE001 - no engine importable here: the class below is skipped
        return False
    return hasattr(SecurityEngine, 'set_service_state')


@unittest.skipUnless(_engine_has_client_states(), 'security without client states (SECURITY>WEB-55 not merged)')
class TestRealEngine(Fresh):
    """ against the engine of DEV-Security (8f71ff92d): the client line, the notice, never a ban """
    def setUp(self):
        super().setUp()
        import tempfile
        from tests.test_security_core import Clock as SecClock, make_engine
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.sec_clock = SecClock()
        self.eng = make_engine(self.sec_clock, tmp.name)
        self.addCleanup(self.eng.store.stop)

    def test_auth_series_line_notice_no_ban(self):
        clock = Clock()
        svc = S.MqttService(lambda: cfg(), self.eng, adapter_factory=FakeMqtt(*[(RES_AUTH, 5)] * 3),
                            paho_state_fn=lambda: PAHO_OK, clock=clock, rand=lambda: 0.5, threaded=False)
        svc.start()
        self.assertEqual(self.eng._services[('mqtt', -1)]['state'], 'waiting')
        with self.assertLogs('mqtt_client.mqtt_link', 'WARNING'):
            for _ in range(3):
                clock.t = svc._link.next_try
                svc.run_once()
                self.sec_clock.add(1)
        self.eng.pump()
        self.assertEqual(self.eng._services[('mqtt', -1)]['state'], 'auth_failed')
        kinds = [n['kind'] for n in self.eng.notices.list()]
        self.assertEqual(kinds.count('mqtt_auth'), 1, kinds)        # once until acknowledged (group mqtt_auth)
        self.assertFalse(self.eng.bans.is_banned(PEER))
        self.assertNotIn(SECRET, repr(self.eng.notices.list()))
        svc.stop()
        self.assertNotIn(('mqtt', -1), self.eng._services)

    def test_connected_state(self):
        svc = S.MqttService(lambda: cfg(), self.eng, adapter_factory=FakeMqtt(), paho_state_fn=lambda: PAHO_OK,
                            clock=Clock(), threaded=False)
        svc.start()
        with self.assertLogs('mqtt_client.mqtt_link', 'INFO'):
            svc.run_once()
        self.assertEqual(self.eng._services[('mqtt', -1)]['state'], 'connected')
        svc.stop()

class TestCoreWiring(unittest.TestCase):
    """ DEV-Core CORE-14: after the automation, every step in its own try, stop before the automation """
    def setUp(self):
        with open(os.path.join(ROOT, 'core', 'popt_core.py'), encoding='utf-8') as f:
            self.src = f.read()

    def test_slot_and_class_defaults(self):
        tree = ast.parse(self.src)
        slots = [n for n in tree.body if isinstance(n, ast.Assign) and getattr(n.targets[0], 'id', '') ==
                 'CORE_PART_SLOTS'][0]
        self.assertIn('_mqtt', ast.literal_eval(slots.value))
        core = [n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'PoPTCore'][0]
        defaults = {n.targets[0].id: n.value for n in core.body if isinstance(n, ast.Assign)
                    and isinstance(n.targets[0], ast.Name)}
        for name in ('_mqtt', '_mqtt_detach'):
            self.assertIsNone(ast.literal_eval(defaults[name]), name)

    def test_order(self):
        src = self.src
        self.assertLess(src.index('PH: Automation Init'), src.index('PH: MQTT Init'))
        self.assertLess(src.index("step('mqtt', mqtt.stop, timeout=3.0)"), src.index("step('automation'"))
        self.assertLess(src.index("step('mqtt listener'"), src.index("step('mqtt', mqtt.stop"))

    def test_no_paho_in_the_core(self):
        tree = ast.parse(self.src)
        names = [a.name for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom))
                 for a in n.names] + [n.module or '' for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)]
        self.assertFalse([n for n in names if 'paho' in n])

    def test_mqtt_steps_are_guarded(self):
        tree = ast.parse(self.src)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and isinstance(
                    node.func.value, ast.Attribute) and node.func.value.attr == '_mqtt':
                self.assertIn(node.func.attr, ('attach', 'start'))
        for marker in ('PH: MQTT Init', 'PH: MQTT listener', 'PH: MQTT start'):
            self.assertIn(marker, self.src)


class TestOnlyTheAdapterImportsPaho(unittest.TestCase):
    def test_imports(self):
        found = []
        for top, dirs, files in os.walk(ROOT):
            dirs[:] = [d for d in dirs if d not in ('.git', 'tests', 'data', '__pycache__', 'venv', '.venv')]
            for name in files:
                if not name.endswith('.py'):
                    continue
                path = os.path.join(top, name)
                with open(path, encoding='utf-8', errors='replace') as f:
                    text = f.read()
                if re.search(r'^\s*(import paho|from paho)', text, re.M):
                    found.append(os.path.relpath(path, ROOT).replace(os.sep, '/'))
        self.assertEqual(found, ['mqtt_client/paho_adapter.py'])


if __name__ == '__main__':
    logging.disable(logging.NOTSET)
    unittest.main()
