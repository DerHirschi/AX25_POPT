import cli  # noqa: F401
"""N128 own APRS bulletins, the pure builder and scheduler (ax25aprs/aprs_bln_tx.py, DEV-Rechte).
Every rule with a counter-check; fake clocks only, nothing goes on the air."""
import random
import unittest

from ax25aprs import aprs_bln_tx as tx
from ax25aprs.aprs_bln_tx import BlnError, BlnScheduler


class TestIdAndText(unittest.TestCase):
    def test_ids(self):
        self.assertEqual(tx.parse_id('BLN3'), ('3', ''))
        self.assertEqual(tx.parse_id('a'), ('A', ''))
        self.assertEqual(tx.parse_id('2club'), ('2', 'CLUB'))
        self.assertEqual(tx.addressee('2', 'CLUB'), 'BLN2CLUB ')
        self.assertEqual(len(tx.addressee('0', '')), 9)
        for bad in ('BLN', '', '10', 'A1', '2TOOLONG', '2C-B', 'BLN2C B', '#'):
            with self.subTest(bad=bad):
                self.assertRaises(BlnError, tx.parse_id, bad)

    def test_text(self):
        self.assertEqual(tx.check_text('x' * 67), 'x' * 67)
        self.assertEqual(tx.check_text(' Grüße\r\nan  alle\t'), 'Gruesse an  alle')
        for bad in ('x' * 68, 'a{1', 'a|b', 'a~b', 'a\x07b', '   ', '', None, 'é'):
            with self.subTest(bad=bad):
                self.assertRaises(BlnError, tx.check_text, bad)

    def test_info_field_has_no_message_number(self):
        self.assertEqual(tx.info_field('3', '', 'Net 20:00'), ':BLN3     :Net 20:00')
        self.assertNotIn('{', tx.info_field('A', '', 'x'))


class TestPathAndTiming(unittest.TestCase):
    def test_user_path_marks_the_station_after_cleaning(self):
        self.assertEqual(tx.tx_path(['WIDE1-1*', 'TCPIP', 'qAR', 'MD9IG'], 'md1xyz-1'), ['MD1XYZ-1*', 'WIDE1-1'])
        self.assertEqual(tx.tx_path(['WIDE1-1*']), ['WIDE1-1'])          # sysop line: no '*' at all

    def test_user_timing(self):
        self.assertEqual(tx.user_timing('3'), (30, 240))
        self.assertEqual(tx.user_timing('A'), (60, 1440))
        self.assertEqual(tx.user_timing('A', 5), (60, 300))
        for bid, hours in (('3', 2), ('A', 0), ('A', 25), ('A', True)):
            with self.subTest(bid=bid, hours=hours):
                self.assertRaises(BlnError, tx.user_timing, bid, hours)


class TestNormalize(unittest.TestCase):
    LINE = {'id': '3', 'group': '', 'text': 'Net', 'ports': [1], 'interval_min': 30, 'duration_min': 240,
            'active': True}

    def test_factory_is_off(self):
        clean, bad = tx.normalize_cfg({})
        self.assertEqual(clean, tx.CFG_DEFAULTS)
        self.assertEqual(bad, [])

    def test_sysop_limits_both_ends(self):
        for bid, key, lo, hi in (('3', 'interval_min', 10, 240), ('3', 'duration_min', 60, 1440),
                                 ('A', 'interval_min', 30, 1440), ('A', 'duration_min', 60, 5760)):
            for value, ok in ((lo, True), (hi, True), (lo - 1, False), (hi + 1, False)):
                line = dict(self.LINE, id=bid, **{key: value})
                with self.subTest(bid=bid, key=key, value=value):
                    self.assertEqual(tx.normalize_line(line, strict=True) is not None, ok)     # aprs.bln_tx_set
                    got = tx.normalize_line(line)                   # the stored config: bad -> factory (7.1)
                    factory = tx.sysop_limits(bid)[0 if key == 'interval_min' else 1][0]
                    self.assertEqual(got[key], value if ok else factory)

    def test_bad_values_get_factory(self):
        clean, bad = tx.normalize_cfg({'aprs_bln_tx_active': 1, 'aprs_bln_user_ports': ['I-NET'],
                                       'aprs_bln_user_block': ['md2abc-3', 'MD3DEF'],
                                       'aprs_bln_tx': [self.LINE, dict(self.LINE, text='a{1')]})
        self.assertFalse(clean['aprs_bln_tx_active'])
        self.assertEqual(clean['aprs_bln_user_ports'], [])
        self.assertEqual(clean['aprs_bln_user_block'], ['MD2ABC', 'MD3DEF'])
        self.assertEqual([ln['text'] for ln in clean['aprs_bln_tx']], ['Net'])
        self.assertEqual(sorted(bad), ['aprs_bln_tx', 'aprs_bln_tx_active', 'aprs_bln_user_ports'])

    def test_old_inet_dropped(self):
        raw = {'aprs_bln_tx': [dict(self.LINE, inet=True)]}
        self.assertTrue(tx.has_old_inet(raw))
        clean, bad = tx.normalize_cfg(raw)
        self.assertNotIn('inet', clean['aprs_bln_tx'][0])
        self.assertEqual(bad, [])
        self.assertIsNone(tx.normalize_line(dict(self.LINE, ports=['I-NET']), strict=True))
        self.assertEqual(tx.normalize_line(dict(self.LINE, ports=[1, 'I-NET']))['ports'], [1])

    def test_at_most_ten_active_sysop_lines(self):
        lines = [dict(self.LINE, id=str(i % 10), group='G' * (i // 10)) for i in range(12)]
        clean, bad = tx.normalize_cfg({'aprs_bln_tx': lines})
        self.assertEqual(len([ln for ln in clean['aprs_bln_tx'] if ln['active']]), 10)
        self.assertIn('aprs_bln_tx', bad)


def _lines(*items):
    return {key: {'ports': ports, 'interval_s': interval, 'until': until} for key, ports, interval, until in items}


class TestScheduler(unittest.TestCase):
    def setUp(self):
        self.s = BlnScheduler(rng=random.Random(1))
        self.s._hold_until = 0          # started long ago (the start hold has its own test)

    def test_spacing_per_port(self):
        lines = _lines(('a', [1], 1800, 1e9), ('b', [1], 1800, 1e9))
        self.assertEqual(len(self.s.tick(lines, 1000, 1000)), 1)
        self.assertEqual(self.s.tick(lines, 1029, 1029), [])
        self.assertEqual(len(self.s.tick(lines, 1030, 1030)), 1)


    def test_two_ports_no_wait(self):
        lines = _lines(('a', [1, 2], 1800, 1e9))
        self.assertEqual(sorted(self.s.tick(lines, 1000, 1000)), [('a', 1), ('a', 2)])

    def test_hour_cap(self):
        lines = _lines(*[(i, [1], 60, 1e9) for i in range(40)])
        sent = 0
        for step in range(0, 3600, 30):
            sent += len(self.s.tick(lines, 1000 + step, 1000 + step))
        self.assertEqual(sent, tx.HOUR_CAP)
        self.assertEqual(len(self.s.tick(lines, 1000 + 3600, 1000 + 3600)), 1)     # the first one left the hour

    def test_no_catch_up(self):
        lines = _lines(('a', [1], 60, 1e9))
        self.assertEqual(len(self.s.tick(lines, 1000, 1000)), 1)
        self.assertEqual(len(self.s.tick(lines, 1000 + 300, 1000 + 300)), 1)     # five intervals missed: one
        self.assertEqual(self.s.tick(lines, 1000 + 330, 1000 + 330), [])
        self.assertEqual(self.s.due_of('a', 1), 1000 + 360)

    def test_lifetime_end(self):
        lines = _lines(('a', [1], 60, 1100))
        self.assertEqual(len(self.s.tick(lines, 1000, 1000)), 1)
        self.assertEqual(self.s.tick(lines, 1100, 1100), [])

    def test_change_is_due_at_once(self):
        lines = _lines(('a', [1], 1800, 1e9))
        self.s.tick(lines, 1000, 1000)
        self.s.due_now('a', 1100)
        self.assertEqual(self.s.tick(lines, 1100, 1100), [('a', 1)])

    def test_clock_back_never_twice_within_30s(self):
        lines = _lines(('a', [1], 60, 1e9), ('b', [1], 60, 1e9))
        self.s.tick(lines, 1000, 1000)
        self.assertEqual(self.s.tick(lines, 500, 1010), [])         # wall clock back, monotonic on


class TestStart(unittest.TestCase):
    def test_hold_and_spread(self):
        s = BlnScheduler(rng=random.Random(2))
        lines = _lines(*[(f'k{i}', [1], 1800, 1e9) for i in range(4)])
        self.assertEqual(s.tick(lines, 0, 0), [])           # restart at the first tick
        dues = sorted(s.due_of(f'k{i}', 1) for i in range(4))
        for k, due in enumerate(dues):
            self.assertGreaterEqual(due, 120 + k * 150)
            self.assertLessEqual(due, 120 + k * 150 + 30)
        self.assertEqual(s.tick(lines, 119, 119), [])
        sent = []
        for t in range(120, 800, 5):
            sent += s.tick(lines, t, t)
        self.assertEqual(len(sent), 4)

    def test_counter_no_hold_without_restart(self):
        s = BlnScheduler()
        s._hold_until = 0
        self.assertEqual(len(s.tick(_lines(('a', [1], 1800, 1e9)), 5, 5)), 1)


class TestPortsOneByOneA4(unittest.TestCase):
    def test_bad_port_drops_alone(self):
        """ SPEC_CODE_ABGLEICH_R66 A4 (spec 7.1): not strict, only the bad port is left out """
        from ax25aprs.aprs_bln_tx import normalize_line
        line = {'id': '3', 'text': 'hello', 'ports': [1, 'x', -2, True, 'I-NET', 2, 1]}
        self.assertEqual(normalize_line(line)['ports'], [1, 2])
        self.assertIsNone(normalize_line(line, strict=True))                    # counter-check: strict refuses
        self.assertEqual(normalize_line(dict(line, ports='1'))['ports'], [])    # no list: none


class TestResetIsReportedA5(unittest.TestCase):
    def test_reset_values_name_the_key(self):
        """ SPEC_CODE_ABGLEICH_R66 A5 (spec 7.1): a value set back in a line puts 'aprs_bln_tx' into bad (logged) """
        from ax25aprs.aprs_bln_tx import normalize_cfg
        good = {'id': '3', 'text': 'hello', 'ports': [1], 'interval_min': 60, 'duration_min': 240}
        self.assertNotIn('aprs_bln_tx', normalize_cfg({'aprs_bln_tx': [good]})[1])              # counter-check
        self.assertNotIn('aprs_bln_tx', normalize_cfg({'aprs_bln_tx': [dict(good, ports=[1, 'I-NET'])]})[1])
        for bad in ({'interval_min': 0}, {'duration_min': 'x'}, {'ports': [1, 'x']}):
            self.assertIn('aprs_bln_tx', normalize_cfg({'aprs_bln_tx': [dict(good, **bad)]})[1], bad)


class TestShimsInTestsPoint2(unittest.TestCase):
    """ KOORDINATION>RECHTE-45 point 2 (before: SPEC_CODE_ABGLEICH_R66 A7): the spec-test shims live in
    tests/aprs_bln_spec_shims.py; the program has none of them and never imports that module """
    SHIMS = ('BulletinScheduler', 'set_cfg', 'log_bln_user', 'bln_user_start', 'bln_user_stop', 'bln_user_delete',
             'bln_user_list', '_shim_service', 'normalize', 'build_frame')

    def test_not_in_the_program_module(self):
        for name in self.SHIMS:
            with self.subTest(name=name):
                self.assertFalse(hasattr(tx, name))

    def test_no_program_module_imports_the_shims(self):
        import os
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        bad = []
        for top, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if d not in ('tests', 'data', '.git', '__pycache__', 'venv', '.venv')]
            for name in files:
                if not name.endswith('.py'):
                    continue
                path = os.path.join(top, name)
                with open(path, encoding='utf-8', errors='replace') as f:
                    if 'aprs_bln_spec_shims' in f.read():
                        bad.append(os.path.relpath(path, root))
        self.assertEqual(bad, [])

    def test_the_shim_runs_bln_service(self):
        """ counter-check: the shims are there for the spec tests and send through BlnService (one rule set) """
        import aprs_bln_spec_shims as shims
        from ax25aprs import aprs_bln_core
        for name in self.SHIMS + ('addressee', 'check_text'):
            with self.subTest(name=name):
                self.assertTrue(callable(getattr(shims, name)))
        sched = shims.BulletinScheduler({'aprs_bln_tx_active': True, 'ais_call': 'MD1XYZ'}, None, lambda: 0.0)
        self.assertIsInstance(sched._svc, aprs_bln_core.BlnService)
        self.assertIs(shims.check_text, tx.check_text)


class TestFrozenConfigMapping(unittest.TestCase):
    """ KOORDINATION NIT (R67): a frozen config (MappingProxyType) is read like a dict, not silently replaced by
    the factory values """

    def test_mapping_proxy(self):
        from types import MappingProxyType
        from cfg.schema.aprs_bln import has_old_inet
        line = {'id': '1', 'group': 'A', 'text': 'Hallo', 'inet': True}
        raw = {'aprs_bln_tx_active': True, 'aprs_bln_user_tx': True, 'aprs_bln_user_ports': [1],
               'aprs_bln_tx': [MappingProxyType(dict(line))]}
        self.assertEqual(tx.normalize_cfg(MappingProxyType(raw)), tx.normalize_cfg(raw))
        clean, bad = tx.normalize_cfg(MappingProxyType(raw))
        self.assertTrue(clean['aprs_bln_tx_active'])
        self.assertEqual(len(clean['aprs_bln_tx']), 1)
        self.assertEqual(tx.normalize_line(MappingProxyType(dict(line))), tx.normalize_line(line))
        self.assertIsNotNone(tx.normalize_line(MappingProxyType(dict(line))))
        self.assertTrue(has_old_inet(MappingProxyType(raw)))


class TestRulesInSchemaPoint3(unittest.TestCase):
    """ KOORDINATION>RECHTE-45 point 3: the pure rules live in cfg/schema/aprs_bln.py (standard library only at
    module level); aprs_bln_tx and the settings page take them from there, so test_ui_port_arch_s2 needs no
    IMPORT_PURE_NAMES entry for aprs_bln_tx any more """
    ROOT = __import__('os').path.dirname(__import__('os').path.dirname(__import__('os').path.abspath(__file__)))

    def _module_imports(self, *rel):
        import ast
        import os
        with open(os.path.join(self.ROOT, *rel), encoding='utf-8') as f:
            tree = ast.parse(f.read())
        found = []
        for node in tree.body:                          # module level only, functions may import lazily
            if isinstance(node, ast.Import):
                found += [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                found.append('.' if node.level else node.module)
        return found

    def test_schema_module_imports_only_stdlib(self):
        import sys
        stdlib = getattr(sys, 'stdlib_module_names', None) or {'copy', 'random', 're', 'logging', 'collections'}
        found = self._module_imports('cfg', 'schema', 'aprs_bln.py')
        self.assertTrue(found)
        self.assertEqual([m for m in found if m.split('.')[0] not in stdlib], [], found)

    def test_one_rule_set(self):
        from cfg.schema import aprs_bln as rules
        from ax25aprs import aprs_bln_users
        for name in ('BlnError', 'parse_id', 'check_text', 'normalize_line', 'normalize_cfg', 'CFG_DEFAULTS',
                     'TEXT_MAX', 'SYSOP_ACTIVE_MAX', 'tx_path', 'info_field'):
            with self.subTest(name=name):
                self.assertIs(getattr(tx, name), getattr(rules, name))
        self.assertIs(aprs_bln_users.BlnError, rules.BlnError)

    def test_the_page_takes_the_rules_from_the_schema(self):
        found = self._module_imports('gui', 'aprs', 'guiAPRS_Settings', 'guiAPRS_Settings_BlnTx.py')
        self.assertIn('cfg.schema.aprs_bln', found)
        self.assertEqual([m for m in found if m.startswith('ax25aprs')], [])     # counter-check: no core module

    def test_no_area_of_the_settings_tree(self):
        from cfg import cfg_schema
        self.assertIn('aprs_bln', cfg_schema.HELPER_MODULES)
        self.assertNotIn('aprs_bln', cfg_schema._area_names())

if __name__ == '__main__':
    unittest.main()


class TestPure(unittest.TestCase):
    def test_pure_modules_load_no_core(self):
        """ aprs_bln_tx and aprs_bln_users: standard library only (and each other) plus the rules in
        cfg.schema.aprs_bln (point 3) - no other cfg module, no core, no Tk """
        import subprocess
        import sys
        code = ("import sys; import ax25aprs.aprs_bln_users; "
                "bad = sorted(m for m in sys.modules if m.split('.')[0] in "
                "('cfg', 'core', 'tkinter', 'gui', 'ax25', 'cli', 'UserDB', 'fnc') "
                "and m not in ('cfg', 'cfg.schema', 'cfg.schema.aprs_bln')); print(bad)")
        out = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, timeout=60,
                             cwd=__import__('os').path.dirname(__import__('os').path.dirname(__file__)))
        self.assertEqual(out.stdout.strip(), '[]', out.stderr[-500:])
