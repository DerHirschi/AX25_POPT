import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import shutil
import tempfile
import unittest
from unittest.mock import patch

from core.security.admin import SecurityAdmin
from core.security.api import NullSecurity
from core.security.config import getNew_security_cfg, normalize_security_cfg, validate_security_cfg
from core.security.engine import SecurityEngine
from core.security.port_allow import PortAllow, entry_problem, norm_entry, normalize_port_allow

NOW = 1_800_000_000.0


class Clock:
    def __init__(self, ts):
        self.ts = ts

    def __call__(self):
        return self.ts


def table(**ports):
    pa = PortAllow()
    pa.apply({str(k[1:]): v for k, v in ports.items()})
    return pa


class TestEntries(unittest.TestCase):
    def test_norm_entry(self):
        self.assertEqual(norm_entry(' md7abc-03 '), 'MD7ABC-3')
        self.assertEqual(norm_entry('MD7ABC'), 'MD7ABC')
        self.assertEqual(norm_entry('md7*'), 'MD7*')
        self.assertEqual(norm_entry('MD7AB?-2'), 'MD7AB?-2')
        for bad in ('*', '?', '**-3', 'MD7ABC-16', 'MD7ABC-', 'MD7 ABC', 'MD7ABC-3-4', '', 'ÄBC', 'A' * 11):
            self.assertIsNone(norm_entry(bad), bad)
            self.assertTrue(entry_problem(bad), bad)
        self.assertIn('wildcards only', entry_problem('*'))
        self.assertEqual(entry_problem('MD7*'), '')

    def test_normalize_drops_junk(self):
        cfg = normalize_port_allow({'2': {'on': 1, 'action': 'bogus', 'calls': ['md1abc', '*', 'MD1ABC', 7],
                                          'extra': 1},
                                    'x': {'on': True}, '999': {'on': True}, '3': 'no dict'})
        self.assertEqual(list(cfg), ['2'])
        self.assertEqual(cfg['2']['action'], 'reject')
        self.assertTrue(cfg['2']['on'])
        self.assertEqual(cfg['2']['calls'], ['MD1ABC'])
        self.assertNotIn('extra', cfg['2'])

    def test_validate_reports_typed_errors(self):
        cfg = getNew_security_cfg()
        cfg['port_allow'] = {'2': {'calls': ['MD1ABC', '*'], 'action': 'drop'}, 'x': {}}
        paths = [p for p, _m in validate_security_cfg(cfg)]
        self.assertIn('port_allow.2.calls[1]', paths)
        self.assertIn('port_allow.2.action', paths)
        self.assertIn('port_allow.x', paths)

    def test_default_is_off(self):
        self.assertEqual(getNew_security_cfg()['port_allow'], {})
        self.assertEqual(normalize_security_cfg({})['port_allow'], {})
        self.assertEqual(PortAllow().check(2, 'MD9XYZ'), '')


class TestMatching(unittest.TestCase):
    def setUp(self):
        self.pa = table(p2={'on': True, 'calls': ['MD1ABC', 'MD2DEF-3', 'MD7*', 'MD8AB?-2']})

    def test_ssid_rules(self):
        self.assertEqual(self.pa.check(2, 'MD1ABC'), '')
        self.assertEqual(self.pa.check(2, 'MD1ABC-7'), '')           # no SSID in the entry: every SSID
        self.assertEqual(self.pa.check(2, 'MD2DEF-3'), '')
        self.assertEqual(self.pa.check(2, 'MD2DEF'), 'reject')       # SSID in the entry: only that one
        self.assertEqual(self.pa.check(2, 'MD2DEF-4'), 'reject')

    def test_wildcards(self):
        self.assertEqual(self.pa.check(2, 'MD7XYZ-15'), '')
        self.assertEqual(self.pa.check(2, 'MD7'), '')
        self.assertEqual(self.pa.check(2, 'MD6XYZ'), 'reject')
        self.assertEqual(self.pa.check(2, 'MD8ABC-2'), '')
        self.assertEqual(self.pa.check(2, 'MD8ABC-1'), 'reject')
        self.assertEqual(self.pa.check(2, 'MD8ABCD-2'), 'reject')

    def test_other_ports_and_odd_calls(self):
        self.assertEqual(self.pa.check(1, 'MD9XYZ'), '')                # port without a list
        self.assertEqual(self.pa.check(2, ''), 'reject')
        self.assertEqual(self.pa.check(2, 'MD1ABC-X'), '')           # base call entry, any SSID text
        self.assertEqual(self.pa.check(2, 'MD2DEF-X'), 'reject')

    def test_action_ignore(self):
        pa = table(p2={'on': True, 'action': 'ignore', 'calls': ['MD1ABC']})
        self.assertEqual(pa.check(2, 'MD9XYZ'), 'ignore')

    def test_off_means_open(self):
        pa = table(p2={'on': False, 'calls': ['MD1ABC']})
        self.assertEqual(pa.check(2, 'MD9XYZ'), '')

    def test_digi_and_l4_options(self):
        pa = table(p2={'on': True, 'calls': ['MD1ABC']})
        self.assertEqual(pa.check(2, 'MD9XYZ', 'digi'), 'reject')     # digi follows the list by default
        self.assertEqual(pa.check(2, 'MD9XYZ', 'l4'), '')             # NET/ROM off by default
        pa = table(p2={'on': True, 'calls': ['MD1ABC'], 'digi': False, 'netrom': True})
        self.assertEqual(pa.check(2, 'MD9XYZ', 'digi'), '')
        self.assertEqual(pa.check(2, 'MD9XYZ', 'l4'), 'reject')
        self.assertEqual(pa.check(2, 'MD1ABC-4', 'l4'), '')
        with self.assertRaises(ValueError):
            pa.check(2, 'MD1ABC', 'ui')

    def test_stations_filter(self):
        pa = table(p2={'on': True, 'calls': ['MD1ABC'], 'stations': ['MD5BOX-8']})
        self.assertEqual(pa.check(2, 'MD9XYZ', station='MD5BOX-8'), 'reject')   # mailbox: partners only
        self.assertEqual(pa.check(2, 'MD9XYZ', station='MD5BOX-1'), '')         # node: open
        self.assertEqual(pa.check(2, 'MD9XYZ', 'digi', station=''), 'reject')   # digi ignores the filter
        self.assertEqual(pa.check(2, 'MD9XYZ', station=''), 'reject')           # unknown station: the list


class EngineCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_sec_allow_')
        self.clock = Clock(NOW)
        self.eng = SecurityEngine(getNew_security_cfg(), self.dir, clock=self.clock)
        self.eng._running = True
        self.saved = []
        self.admin = SecurityAdmin(self.eng, cfg_get=lambda: self.eng.cfg, cfg_set=self.saved.append)
        # every port id is a configured radio port here (the core refuses ids without a port)
        typ = patch('core.security.port_allow.port_type', return_value='KISSTCP')
        typ.start()
        self.addCleanup(typ.stop)

    def tearDown(self):
        self.eng.stop()
        shutil.rmtree(self.dir, ignore_errors=True)


class TestEngine(EngineCase):
    def test_admin_and_check(self):
        self.assertEqual(self.eng.call_allowed(2, 'MD9XYZ'), '')
        self.assertEqual(self.admin.port_allow_set(2, save=False, who='CLI MD1ABC', on=True), [])
        self.assertEqual(self.eng.call_allowed(2, 'MD9XYZ'), 'reject')     # on and empty: nobody
        self.assertEqual(self.admin.port_allow_add(2, 'md9xyz', save=False), [])
        self.assertEqual(self.eng.call_allowed(2, 'MD9XYZ-5'), '')
        self.assertTrue(self.admin.port_allow_remove(2, 'MD9XYZ', save=False))
        self.assertFalse(self.admin.port_allow_remove(2, 'MD9XYZ', save=False))
        self.assertTrue(self.admin.port_allow_add(2, '*', save=False))
        self.assertTrue(self.admin.port_allow_set(2, save=False, bogus=1))
        self.assertTrue(self.admin.port_allow_set(2, save=False, action='drop'))
        self.assertEqual(self.saved[-1]['port_allow']['2']['calls'], [])
        audit = [a for a in self.eng._audit if a.get('action') == 'sec_port_allow']
        self.assertTrue(audit)

    def test_telnet_port_refused_in_core(self):
        """ TestBBS point 8: SEC ALLOW <telnet port> ON was taken (only the GUI refused it). The core refuses
            it now; other settings stay possible, a radio port is switched on as before,
            a port id without a configured port is refused (TestBBS r39b, like BPQ). """
        types = {3: 'TELNET', 2: 'KISSTCP'}
        with patch('core.security.port_allow.port_type', side_effect=lambda pid: types.get(int(pid), '')):
            errors = self.admin.port_allow_set(3, save=False, who='CLI MD1ABC', on=True)
            self.assertTrue(errors)
            self.assertIn('TELNET', errors[0][1])
            self.assertFalse(self.eng.cfg['port_allow'].get('3', {}).get('on', False))
            self.assertEqual(self.admin.port_allow_add(3, 'MD9XYZ', save=False), [])     # list itself: ok
            self.assertEqual(self.admin.port_allow_set(3, save=False, on=False), [])       # off: always ok
            self.assertEqual(self.admin.port_allow_set(2, save=False, on=True), [])
            errors = self.admin.port_allow_set(9, save=False, on=True)          # no port 9: like BPQ, no list
            self.assertEqual(errors[0][1], 'no such port')
            self.assertFalse(self.eng.cfg['port_allow'].get('9', {}).get('on', False))

    def test_telnet_check_error_never_switches_on(self):
        """ B-0318: port type not readable -> not switched on, logged """
        with patch('core.security.port_allow.port_type', side_effect=RuntimeError('cfg')), \
                patch('core.security.admin.logger') as log:
            errors = self.admin.port_allow_set(2, save=False, on=True)
        self.assertTrue(errors)
        self.assertTrue(log.error.called)
        self.assertFalse(self.eng.cfg['port_allow'].get('2', {}).get('on', False))

    def test_master_switch_off(self):
        self.admin.port_allow_set(2, save=False, on=True)
        self.admin.update(save=False, enabled=False)
        self.assertEqual(self.eng.call_allowed(2, 'MD9XYZ'), '')
        self.assertFalse(self.eng.port_allow_state(2)['on'])

    def test_refused_is_logged_throttled_and_recorded(self):
        self.admin.port_allow_set(2, save=False, on=True, calls=['MD1ABC'])
        with patch('core.security.engine.LOG_BOOK') as book:
            for _ in range(5):
                self.assertEqual(self.eng.call_allowed(2, 'MD9XYZ'), 'reject')
            self.assertEqual(book.info.call_count, 1)
            self.assertIn('rejected (Allow List)', book.info.call_args[0][0])
            self.clock.ts += 61
            self.eng.call_allowed(2, 'MD9XYZ', 'digi')
            self.assertEqual(book.info.call_count, 2)
            self.assertIn('DIGI ignored', book.info.call_args[0][0])
        self.eng.pump()
        kinds = [ev['kind'] for ev in self.eng._events]
        self.assertEqual(kinds.count('call_not_allowed'), 6)
        self.assertEqual(self.eng.port_allow_state(2)['refused'], 6)
        self.assertEqual(self.eng.bans.list(), [])                 # recorded only, never a ban

    def test_error_never_accepts(self):
        """ B-0318: an error with the list on answers the port's action, never '' """
        self.admin.port_allow_set(2, save=False, on=True, action='ignore', calls=['MD1ABC'])
        with patch.object(self.eng.port_allow, 'check', side_effect=RuntimeError('boom')), \
                patch('core.security.engine.log_throttled') as log:
            self.assertEqual(self.eng.call_allowed(2, 'MD1ABC'), 'ignore')
            self.assertTrue(log.called)
        with patch.object(self.eng.port_allow, 'entry', side_effect=KeyError('gone')), \
                patch('core.security.engine.log_throttled') as log:
            self.assertEqual(self.eng.call_allowed(2, 'MD1ABC'), 'reject')
            self.assertTrue(log.called)

    def test_record_error_keeps_decision(self):
        self.admin.port_allow_set(2, save=False, on=True)
        with patch.object(self.eng, 'report', side_effect=OSError('full')), \
                patch('core.security.engine.log_throttled') as log:
            self.assertEqual(self.eng.call_allowed(2, 'MD9XYZ'), 'reject')
            self.assertTrue(log.called)

    def test_null_security(self):
        self.assertEqual(NullSecurity().call_allowed(2, 'MD9XYZ'), '')
        self.assertFalse(NullSecurity().port_allow_state(2)['on'])


if __name__ == '__main__':
    unittest.main()
