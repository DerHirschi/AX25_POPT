""" core/security/security_ui_port.py: security.lines for the system schema without language (KOORDINATION>SECURITY-117).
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
from test_ui_port_s2_facade import fake_core
from ui_port_area_check import AreaContract

SNAP = {'status': {'running': True, 'enabled': True, 'calls': 0, 'events_1h': 3, 'bans': 1,
                   'per_service': {'lines': {('axip', 3): {'events_1h': 3, 'alerts_1h': 0, 'last': 100.0}},
                                   'bans': {'axip': 1}}},
        'services': [{'service': 'axip', 'port_id': 3, 'proto': 'udp', 'local': ('192.0.2.5', 10093)}],
        'bans': [{'key': IP_A, 'start': 50.0, 'service': 'axip'}], 'alerts': [], 'events': []}


def sec_core(snap=None, cfg=None, security=True):
    core = fake_core()
    if security:
        engine = SimpleNamespace(cfg=cfg if cfg is not None else getNew_security_cfg())
        core.get_security = lambda: SimpleNamespace(snapshot=lambda: snap if snap is not None else SNAP,
                                                    engine=engine)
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
            NetSession(core, 'admin').query('security.lines')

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
