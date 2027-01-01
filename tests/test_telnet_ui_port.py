import cli  # noqa: F401
"""
CONFIG-95 F3: telnet.access_log (core/telnet_ui_port.py) - the log tab of a Telnet port reads the access log over
the core. Hosts plain (point 6; '***' from the net through the redaction), filter on an IP in the core, bounded
arguments and answer, admin and local only.
Inventions only: calls MD<n>xxx, addresses from 192.0.2.0/24 and 198.51.100.0/24.
"""
import json
import os
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_ports.telnet.access_log import TelnetAccessLog, month_key
from core import telnet_ui_port as tp
from core.ui_port import QUERIES, LocalClient, NetSession, QueryRefused
from core.ui_port.wire import dumps
from log_assert import assert_no_logs
from test_ui_port_s2_facade import fake_core
from ui_port_area_check import AreaContract

IP1, IP2 = '192.0.2.50', '198.51.100.7'


def entry(kind, ip, call='', t=None, **d):
    return {'t': t or time.time(), 'k': kind, 'p': 3, 'ip': ip, 'c': call, 'd': d}


class TestTelnetUiPortContract(AreaContract, unittest.TestCase):
    MODULE = 'core.telnet_ui_port'
    AREA = 'telnet'
    SAMPLE_ARGS = {'port_id': 3}

    def make_core(self):
        core = fake_core()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        log = TelnetAccessLog(tmp.name)
        log._live.append(entry('login_fail', IP1, 'MD1ABC', reason='password'))
        port = SimpleNamespace(device_is_running=True, server=SimpleNamespace(access_log=log))
        core.get_all_ports = lambda: {3: port}
        return core


class _Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.log = TelnetAccessLog(self.tmp.name)
        for e in (entry('connect', IP1), entry('login_fail', IP1, 'MD1ABC', reason='password'),
                  entry('login_ok', IP2, 'MD2XYZ', mode='node'), entry('logout', IP2, 'MD2XYZ', dur=5, rx=1, tx=2)):
            self.log._live.append(e)            # the in-memory list, no writer thread
        port = SimpleNamespace(device_is_running=True, server=SimpleNamespace(access_log=self.log))
        self.core = SimpleNamespace(get_all_ports=lambda: {3: port})

    def ask(self, **kw):
        args = dict(port_id=3, match='', fail_only=False, days=0)
        args.update(kw)
        return tp._access_log(self.core, **args)


class TestLive(_Base):
    def test_hosts_plain_details_kept(self):
        """ KOORDINATION R83 point 6: the handler gives the host plain (the local window); a remote admin without
        standing gets '***' through the answer's redaction ('ip' is an address key) """
        from core.ui_port import leaks
        with assert_no_logs(self):
            ans = self.ask()
        self.assertTrue(ans['running'])
        self.assertEqual([e['k'] for e in ans['entries']], ['connect', 'login_fail', 'login_ok', 'logout'])
        self.assertEqual(ans['entries'][0]['ip'], ans['entries'][1]['ip'])
        self.assertNotEqual(ans['entries'][0]['ip'], ans['entries'][2]['ip'])
        self.assertIn(ans['entries'][0]['ip'], (IP1, IP2))
        text = dumps(leaks.redact_result(ans))
        for ip in (IP1, IP2, '192.0.2', '198.51.100'):
            self.assertNotIn(ip, text)
        self.assertEqual(ans['entries'][3]['d'], {'dur': 5, 'rx': 1, 'tx': 2})
        self.assertEqual(ans['entries'][1]['d'], {'reason': 'password'})

    def test_filter_on_ip_and_fail_only_in_the_core(self):
        self.assertEqual([e['c'] for e in self.ask(match=IP2)['entries']], ['MD2XYZ', 'MD2XYZ'])
        self.assertEqual([e['k'] for e in self.ask(fail_only=True)['entries']], ['login_fail'])
        self.assertEqual(self.ask(match='MD9QQQ')['entries'], [])       # counter-check: no hit, no entry

    def test_unknown_detail_keys_dropped(self):
        e = entry('rejected', IP1)
        e['d'] = {'reason': 'banned', 'secret': 'x', 'ip': IP1}
        self.log._live.append(e)
        self.assertEqual(self.ask()['entries'][-1]['d'], {'reason': 'banned'})

    def test_arguments_bounded(self):
        for kw in (dict(days=-1), dict(days=tp.FILE_DAYS_MAX + 1), dict(match='x' * (tp.MATCH_MAX + 1))):
            with self.subTest(kw):
                with self.assertRaises(ValueError):
                    self.ask(**kw)
        self.assertEqual(self.ask(port_id=99)['entries'], [])            # another port: nothing, not running
        self.assertFalse(self.ask(port_id=99)['running'])

    def test_answer_fits(self):
        for i in range(40):
            self.log._live.append(entry('connect', f'192.0.2.{i}', 'MD1ABC', reason='r' * 30))
        self.assertEqual(self.ask()['cut'], 0)                          # counter-check: all fit the real budget
        with mock.patch.object(tp, 'ANSWER_BUDGET', 2000):
            ans = self.ask()
        self.assertGreater(ans['cut'], 0)
        self.assertLessEqual(sum(len(dumps(e).encode()) + 1 for e in ans['entries']), 2000)
        self.assertEqual(ans['entries'][-1]['ip'], self.ask()['entries'][-1]['ip'])   # the newest stay
        self.assertLess(tp.ANSWER_BUDGET, tp.RESULT_MAX_BYTES)


class TestFile(_Base):
    def test_files_read_by_the_core(self):
        now = time.time()
        os.makedirs(os.path.join(self.tmp.name, 'telnet'))
        path = os.path.join(self.tmp.name, 'telnet', f'access-{month_key(now)}.jsonl')
        with open(path, 'w', encoding='utf-8') as f:
            for e in (entry('connect', IP1, t=now - 3600), entry('login_fail', IP1, 'MD1ABC', t=now - 60,
                                                                 reason='password')):
                f.write(json.dumps(e) + '\n')
        self.core = SimpleNamespace(get_all_ports=dict)             # no running port: the files of the data folder
        with mock.patch('cfg.constant.CFG_data_path', self.tmp.name + os.sep):
            ans = self.ask(days=1)
        self.assertEqual([e['k'] for e in ans['entries']], ['connect', 'login_fail'])
        self.assertEqual(ans['entries'][0]['ip'], IP1)                 # R83 point 6: plain, the net gets '***'
        self.assertFalse(ans['running'])
        with mock.patch('cfg.constant.CFG_data_path', self.tmp.name + os.sep):
            self.assertEqual(self.ask(days=0)['entries'], [])        # counter-check: live list of no port


class TestRegistration(unittest.TestCase):
    def test_admin_local_only_slow(self):
        q = QUERIES['telnet.access_log']
        self.assertEqual((q.role, q.local_only, q.slow), ('admin', True, True))

    def test_operator_and_net_refused(self):
        core = fake_core()
        self.addCleanup(core.ui_jobs.stop, 2.0)
        core.ui_tasker_thread = threading.current_thread()
        with self.assertRaises(QueryRefused):
            LocalClient(core, role='operator').query('telnet.access_log', port_id=3)
        with self.assertRaises(QueryRefused):
            NetSession(core, 'operator').query('telnet.access_log', port_id=3)

    def test_area_registered(self):
        from core.ui_port.areas import AREA_MODULES
        self.assertIn('core.telnet_ui_port', AREA_MODULES)


if __name__ == '__main__':
    unittest.main()
