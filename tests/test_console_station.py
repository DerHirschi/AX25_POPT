"""
H5 (Luecken-Audit R42 Teil 4, KOORDINATION>CLI-70, CORE>CLI-10): NODE/BOX station without GUI.
'--setup --cli NODE|BOX|SYSOP' and the console tool '--add-station CALL --cli ... [--port ID[,ID]]'
(core/console_station.py). End to end in a fresh interpreter in its own temporary data folder, tkinter
blocked (tests.test_core_console_access._run/MAIN). Example values only: calls MD<n>xxx, ports from 10093.
"""
import json
import os
import re
import tempfile
import unittest

from test_core_console_access import BLOCKER, MAIN, _run, _value

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SHOW = BLOCKER + r'''
import json
from cfg.popt_config import POPT_CFG
from UserDB.UserDBmain import USER_DB
stations = {c: POPT_CFG.get_stat_CFG_fm_call(c).get('stat_parm_cli') for c in POPT_CFG.get_stat_CFG_keys()}
print('STATIONS', json.dumps(stations, sort_keys=True))
print('PORTS', json.dumps({str(k): v.get('parm_StationCalls') for k, v in POPT_CFG.get_port_CFGs().items()}))
e = USER_DB.get_entry('MD1ABC', add_new=False)
print('TYP', json.dumps([getattr(e, 'TYP', None), getattr(e, 'Name', None)] if e else None))
'''


class _Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()

    def run_popt(self, *args, rc=0):
        res = _run(MAIN, self.dir, ['--nogui'] + list(args))
        self.assertEqual(res.returncode, rc, res.stdout + res.stderr)
        self.assertNotIn('Traceback', res.stdout + res.stderr)
        self.assertNotIn('core started', res.stdout + res.stderr)
        return res.stdout

    def show(self):
        res = _run(SHOW, self.dir)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        return _value(res.stdout, 'STATIONS'), _value(res.stdout, 'PORTS'), _value(res.stdout, 'TYP')

    def audit_lines(self):
        folder = os.path.join(self.dir, 'data', 'security')
        lines = []
        if os.path.isdir(folder):
            for name in sorted(os.listdir(folder)):
                if name.startswith('audit_') and name.endswith('.jsonl'):
                    with open(os.path.join(folder, name), encoding='utf-8') as f:
                        lines += [json.loads(x) for x in f if x.strip()]
        return lines


class TestSetupCli(_Base):
    def test_setup_node(self):
        self.run_popt('--setup', '--call', 'MD1ABC', '--lang', 'EN', '--cli', 'node', '--name', 'Otto',
                      '--add-port', 'AXIP,0.0.0.0,10093')
        stations, ports, typ = self.show()
        self.assertEqual(stations, {'MD1ABC': 'NODE'})
        self.assertEqual(ports, {'0': ['MD1ABC']})
        self.assertEqual(typ, ['NODE', 'Otto'])         # CORE>CLI-11: UserDB saved with a console tool

    def test_setup_default_stays_sysop(self):
        """ counter-check: without --cli as before """
        self.run_popt('--setup', '--call', 'MD1ABC', '--lang', 'EN', '--add-port', 'AXIP,0.0.0.0,10093')
        stations, _ports, typ = self.show()
        self.assertEqual(stations, {'MD1ABC': 'USER'})
        self.assertEqual(typ[0], 'SYSOP')

    def test_unknown_cli_refused(self):
        self.run_popt('--setup', '--call', 'MD1ABC', '--cli', 'GATE', '--add-port', 'AXIP,0.0.0.0,10093', rc=2)


class TestAddStation(_Base):
    def setUp(self):
        super().setUp()
        self.run_popt('--setup', '--call', 'MD1ABC', '--lang', 'EN', '--add-port', 'AXIP,0.0.0.0,10093')
        self.run_popt('--add-port', 'KISSTCP,192.0.2.20,10094')

    def test_node_station_on_a_port(self):
        out = self.run_popt('--add-station', 'md1abc-7', '--cli', 'NODE', '--port', '1', '--name', 'Knoten')
        self.assertIn('Station MD1ABC-7 added (NODE), ports 1.', out)
        stations, ports, _typ = self.show()
        self.assertEqual(stations, {'MD1ABC': 'USER', 'MD1ABC-7': 'NODE'})
        self.assertEqual(ports, {'0': ['MD1ABC'], '1': ['MD1ABC', 'MD1ABC-7']})
        audit = [a for a in self.audit_lines() if a.get('action') == 'add_station']
        self.assertEqual(len(audit), 1, self.audit_lines())
        self.assertIn('MD1ABC-7', json.dumps(audit[0]))

    def test_box_without_port(self):
        out = self.run_popt('--add-station', 'MD1ABC-8', '--cli', 'BOX')
        self.assertIn('No port answers for it yet', out)
        stations, ports, _typ = self.show()
        self.assertEqual(stations['MD1ABC-8'], 'BOX')
        self.assertEqual(ports, {'0': ['MD1ABC'], '1': ['MD1ABC']})

    def test_counter_checks_change_nothing(self):
        before = self.show()
        for args, text in ((('--add-station', 'MD1ABC', '--cli', 'NODE'), 'already set up'),
                           (('--add-station', 'MD1ABC-77', '--cli', 'NODE'), 'invalid call'),
                           (('--add-station', '../MD1X', '--cli', 'NODE'), 'invalid call'),
                           (('--add-station', 'MD1ABC-7', '--cli', 'NODE', '--port', '5'), 'port 5 does not exist'),
                           (('--add-station', 'MD1ABC-7', '--cli', 'NODE', '--port', 'x'), 'not a number'),
                           (('--add-station', 'MD1ABC-7'), '--cli is needed')):
            with self.subTest(args):
                self.assertIn(text, self.run_popt(*args, rc=2))
        self.assertEqual(self.show(), before)
        self.assertEqual([a for a in self.audit_lines() if a.get('action') == 'add_station'], [])

    def test_unknown_cli_word_argparse(self):
        res = _run(MAIN, self.dir, ['--nogui', '--add-station', 'MD1ABC-7', '--cli', 'GATE'])
        self.assertEqual(res.returncode, 2)
        self.assertIn('invalid choice', res.stderr)

    def test_dry_run(self):
        out = self.run_popt('--add-station', 'MD1ABC-7', '--cli', 'NODE', '--port', '0', '--dry-run')
        self.assertIn('Dry run: would add station MD1ABC-7 (NODE), ports 0. Nothing changed.', out)
        stations, ports, _typ = self.show()
        self.assertNotIn('MD1ABC-7', stations)
        self.assertFalse(os.path.exists(os.path.join(self.dir, 'data', 'userdata', 'MD1ABC-7')))

    def test_running_popt_refused(self):
        from core.instance_lock import InstanceLock, LOCK_FILE
        lock = InstanceLock(path=os.path.join(self.dir, 'data', LOCK_FILE))
        self.assertTrue(lock.acquire())
        try:
            out = self.run_popt('--add-station', 'MD1ABC-7', '--cli', 'NODE', '--port', '0', rc=2)
        finally:
            lock.release()
        self.assertIn('stop it first', out)
        self.assertNotIn('MD1ABC-7', self.show()[0])


class TestOnlyLocal(unittest.TestCase):
    """ CORE>CLI-10 point 7: console_station is imported by PoPT.py alone """
    def test_import_scan(self):
        pattern = re.compile(r'^\s*(from\s+core(\.console_station|\s+import\s+[^\n]*\bconsole_station\b)|'
                             r'import\s+core\.console_station)', re.M)
        found = []
        for top in ('cli', 'web', 'prp', 'ax25', 'core', 'UserDB', 'gui', 'fnc', 'cfg', 'bbs', 'ax25aprs'):
            for folder, _dirs, files in os.walk(os.path.join(ROOT, top)):
                for name in files:
                    if name.endswith('.py'):
                        path = os.path.join(folder, name)
                        with open(path, encoding='utf-8') as f:
                            if pattern.search(f.read()):
                                found.append(os.path.relpath(path, ROOT))
        self.assertEqual(found, [])
        with open(os.path.join(ROOT, 'PoPT.py'), encoding='utf-8') as f:
            self.assertRegex(f.read(), r'from core\.console_station import')


if __name__ == '__main__':
    unittest.main()
