""" core/security/security_ui_port.py: security.lines for the system schema without language (KOORDINATION>SECURITY-117)
and the snapshot security.icon of the main window's status icon (KOORDINATION>SECURITY-124).
Addresses RFC 5737 / 0.0.0.0, ports 10093+. """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import json
import threading
import unittest
from types import SimpleNamespace

import core.security.security_ui_port  # noqa: F401  (registers security.lines; the core loads it at start)
from core.security.config import getNew_security_cfg
from core.ui_port import LocalClient, QUERIES, QueryRefused
from core.ui_port.client import NetSession
from core.ui_port.plain import thaw
from gui.security import model
from test_security_schema import IP_A, IP_B, SchemaCase
from test_ui_port_s2_facade import fake_core, tasker_round
from ui_port_area_check import AreaContract

SNAP = {'status': {'running': True, 'enabled': True, 'calls': 0, 'events_1h': 3, 'bans': 1,
                   'per_service': {'lines': {('axip', 3): {'events_1h': 3, 'alerts_1h': 0, 'last': 100.0}},
                                   'bans': {'axip': 1}}},
        'services': [{'service': 'axip', 'port_id': 3, 'proto': 'udp', 'local': ('192.0.2.5', 10093)}],
        'bans': [{'key': IP_A, 'start': 50.0, 'service': 'axip'}], 'alerts': [], 'events': []}


STATE = {'enabled': True, 'level': 'warn', 'notices_open': 2, 'notices_alarm': 0, 'bans': 1, 'generation': 7}


def sec_core(snap=None, cfg=None, security=True, state=None):
    core = fake_core()
    if security:
        engine = SimpleNamespace(cfg=cfg if cfg is not None else getNew_security_cfg())
        core.get_security = lambda: SimpleNamespace(snapshot=lambda: snap if snap is not None else SNAP,
                                                    state=lambda: dict(state if state is not None else STATE),
                                                    engine=engine, incoming_mode=lambda: 'allow')
    return core


class TestSecurityUiPortContract(AreaContract, unittest.TestCase):
    MODULE = 'core.security.security_ui_port'
    AREA = 'security'

    def make_core(self):
        return sec_core()


class Base(unittest.TestCase):
    def ask(self, core, role='operator'):
        self.addCleanup(core.ui_jobs.stop, 2.0)
        core.ui_tasker_thread = threading.current_thread()
        return thaw(LocalClient(core, role=role).query('security.lines'))


class TestLinesFake(Base):
    def test_shape_and_no_address(self):
        got = self.ask(sec_core())
        axip = [r for r in got['lines'] if r['service'] == 'axip'][0]
        self.assertEqual((axip['port_id'], axip['proto'], axip['group'], axip['events_1h'], axip['bans']),
                         (3, 'udp', 'transport', 3, 1))
        self.assertNotIn('local', axip)
        self.assertNotIn('sentence', axip)
        text = json.dumps(got)
        for raw in ('192.0.2.5', '10093', IP_A):
            self.assertNotIn(raw, text)
        self.assertEqual(got['system']['state'], 'ok')
        self.assertEqual(got['system']['bans'], 1)

    def test_role_and_local_only(self):
        self.assertTrue(QUERIES['security.lines'].local_only)
        core = sec_core()
        self.addCleanup(core.ui_jobs.stop, 2.0)
        core.ui_tasker_thread = threading.current_thread()
        with self.assertRaises(QueryRefused):
            LocalClient(core, role='viewer').query('security.lines')
        with self.assertRaises(QueryRefused):
            NetSession(core, 'operator').query('security.lines')

    def test_without_security_system(self):
        for core in (sec_core(security=False), sec_core(snap={})):
            got = self.ask(core)
            self.assertEqual(got['system']['state'], 'down')
            self.assertEqual({r['level'] for r in got['lines']}, {'empty'})
            self.assertTrue(all(r['reason'] in ('sec_line_down', 'sec_line_unwatched') for r in got['lines']))

    def test_load_problem_is_never_ok(self):
        snap = dict(SNAP, status=dict(SNAP['status'], load_problems=['bans']))
        self.assertEqual(self.ask(sec_core(snap=snap))['system'], dict(self.ask(sec_core())['system'],
                                                                         state='down', load_failed=['bans']))

    def test_incoming_mode(self):
        snap = dict(SNAP, status=dict(SNAP['status'], incoming_mode='reject'))
        system = self.ask(sec_core(snap=snap))['system']
        self.assertEqual((system['state'], system['incoming']), ('busy', 'reject'))

    def test_snapshot_error_is_no_answer(self):
        """ B-0318: a failing source never reads as 'all calm' """
        core = fake_core()
        core.get_security = lambda: SimpleNamespace(snapshot=lambda: 1 / 0, engine=None)
        with self.assertRaises(ZeroDivisionError):
            self.ask(core)


def old_fields(icon):
    """ the fields before R62b (incoming and remote_lock: tests/test_security_ui_port_r62b.py) """
    return {k: v for k, v in icon.items() if k not in ('incoming', 'remote_lock')} if isinstance(icon, dict) else icon


class TestIcon(Base):
    def icon_all(self, core, role='operator'):
        self.addCleanup(core.ui_jobs.stop, 2.0)
        core.ui_tasker_thread = threading.current_thread()
        tasker_round(core)
        return thaw(LocalClient(core, role=role).query('security.icon'))

    def icon(self, core, role='operator'):
        self.addCleanup(core.ui_jobs.stop, 2.0)
        core.ui_tasker_thread = threading.current_thread()
        tasker_round(core)                      # a snapshot is built in the core round
        return old_fields(thaw(LocalClient(core, role=role).query('security.icon')))

    def test_shape_role_local_only(self):
        q = QUERIES['security.icon']
        self.assertEqual((q.kind, q.role, q.local_only), ('snapshot', 'operator', True))
        self.assertEqual(self.icon(sec_core()), {'active': True, 'level': 'warn', 'notices_open': 2})
        core = sec_core()
        self.addCleanup(core.ui_jobs.stop, 2.0)
        core.ui_tasker_thread = threading.current_thread()
        with self.assertRaises(QueryRefused):
            LocalClient(core, role='viewer').query('security.icon')
        with self.assertRaises(QueryRefused):
            NetSession(core, 'operator').query('security.icon')

    def test_no_address_no_call_small(self):
        got = self.icon_all(sec_core())
        self.assertEqual(set(got), {'active', 'level', 'notices_open', 'incoming', 'remote_lock'})   # R62b
        self.assertEqual(got['incoming'], 'allow')
        self.assertEqual(set(got['remote_lock']), {'locked', 'by', 'since', 'error'})
        text = json.dumps(got)
        for raw in ('192.0.2.5', '10093', IP_A, 'axip'):
            self.assertNotIn(raw, text)

    def test_levels(self):
        for level in ('ok', 'warn', 'alarm', 'off'):
            with self.subTest(level):
                self.assertEqual(self.icon(sec_core(state=dict(STATE, level=level)))['level'], level)

    def test_never_ok_for_what_cannot_be_read(self):
        """ B-0318: no system, not running, switched off, an unknown level or garbage: 'off', never 'ok' """
        stopped = dict(SNAP, status=dict(SNAP['status'], running=False))
        disabled = dict(SNAP, status=dict(SNAP['status'], enabled=False))
        ok = dict(STATE, level='ok')
        cases = {'no system': sec_core(security=False), 'no snapshot': sec_core(snap={}, state=ok),
                 'not running': sec_core(snap=stopped, state=ok), 'switched off': sec_core(snap=disabled, state=ok),
                 'unknown level': sec_core(state=dict(STATE, level='none')),
                 'garbage': sec_core(state=dict(STATE, level=None, notices_open='x'))}
        for name, core in cases.items():
            with self.subTest(name):
                got = self.icon(core)
                self.assertEqual(got['level'], 'off')
                self.assertGreaterEqual(got['notices_open'], 0)
        self.assertFalse(self.icon(sec_core(security=False))['active'])

    def test_state_error_is_no_answer(self):
        """ B-0318: a failing source is not shown as calm (the snapshot keeps its last value) """
        from core.ui_port.queries import QUERIES as Q
        core = fake_core()
        core.get_security = lambda: SimpleNamespace(snapshot=lambda: SNAP, state=lambda: 1 / 0)
        with self.assertRaises(ZeroDivisionError):
            Q['security.icon'].fnc(core)


class TestIconRealEngine(SchemaCase):
    """ gegenprobe: the snapshot follows the engine - ok, warn after a notice, alarm after an alarm notice """
    def icon(self):
        self.snap()
        api = SimpleNamespace(state=self.eng.state, snapshot=lambda: self.eng.snapshot_data)
        core = SimpleNamespace(get_security=lambda: api)
        return old_fields(QUERIES['security.icon'].fnc(core))

    def test_follows_the_engine(self):
        self.assertEqual(self.icon(), {'active': True, 'level': 'ok', 'notices_open': 0})
        self.eng.notice('setup', 'hunt_test', text='x', severity='warn')
        self.assertEqual(self.icon(), {'active': True, 'level': 'warn', 'notices_open': 1})
        self.eng.notice('setup', 'hunt_test2', text='y', severity='alarm')
        self.assertEqual(self.icon(), {'active': True, 'level': 'alarm', 'notices_open': 2})


class TestLinesRealEngine(SchemaCase):
    """ the query and the window's line_states read the same lines (one computation) """
    def test_same_as_the_window(self):
        for _ in range(20):
            self.eng.report('axip', IP_A, 'crc_error', 3)
        self.eng.report('telnet', IP_B, 'tcp_connect')
        self.eng.ban(IP_B, service='telnet')
        snap = self.snap()
        core = fake_core()
        self.addCleanup(core.ui_jobs.stop, 2.0)
        core.ui_tasker_thread = threading.current_thread()
        core.get_security = lambda: SimpleNamespace(snapshot=lambda: snap, engine=SimpleNamespace(cfg=self.cfg))
        got = thaw(LocalClient(core, role='operator').query('security.lines'))['lines']
        window = model.line_states(snap, self.cfg, s=lambda k: k)
        self.assertEqual(len(got), len(window))
        for row, win in zip(got, window):
            with self.subTest(row['service'], port=row['port_id']):
                expect = {k: v for k, v in win.items() if k not in ('local', 'sentence')}
                expect['rules'] = [list(r) for r in expect['rules']]
                row = dict(row, last_event=win['last_event'])         # the window's now is the test's
                self.assertEqual(row, expect)
                self.assertEqual(model.line_sentence(row, s=lambda k: k), win['sentence'])


if __name__ == '__main__':
    unittest.main()
