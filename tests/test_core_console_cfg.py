"""
Headless S0a (DEV-Plan-Headless): configuration export/import without GUI
(PoPT.py --export-cfg / --import-cfg, core/console_cfg.py).

Each run is a fresh interpreter in its own temporary working directory
(PoPT writes data/ relative to it), with tkinter blocked.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

BLOCKER = r'''
import sys
class _Block:
    def find_spec(self, name, path=None, target=None):
        if name.split('.')[0] in ('tkinter', '_tkinter', 'matplotlib', 'tkintermapview'):
            raise ImportError('blocked for test: ' + name)
        return None
sys.meta_path.insert(0, _Block())
'''

# A station with one AXIP port (example values: RFC 5737 address, port 10093)
SETUP = BLOCKER + r'''
from cfg.cfg_fnc import init_dir_struct
init_dir_struct()
from core.console_setup import save_setup
from cfg.popt_config import POPT_CFG
from cfg.default_config import getNew_port_cfg
assert save_setup('MD1ABC', name='Test', lang=1)
cfg = getNew_port_cfg()
cfg.update(parm_PortNr=0, parm_PortName='AXIP', parm_PortTyp='AXIP', parm_PortParm=('192.0.2.10', 10093),
           parm_kiss_is_on=False, parm_StationCalls=['MD1ABC'])
assert POPT_CFG.set_port_CFG_fm_id(0, cfg)
POPT_CFG.save_MAIN_CFG_to_file()
POPT_CFG.save_PORT_CFG_to_file()
'''

MAIN = BLOCKER + r'''
import PoPT
sys.exit(PoPT.main(sys.argv[1:]))
'''

SHOW = BLOCKER + r'''
from cfg.popt_config import POPT_CFG
import json
ports = POPT_CFG.get_port_CFGs()
print('PORTS', json.dumps({str(k): [v.get('parm_PortTyp'), list(v.get('parm_PortParm'))] for k, v in ports.items()}))
print('STATIONS', json.dumps(sorted(POPT_CFG.get_stat_CFG_keys())))
'''


def _run(code, cwd, args=(), timeout=120):
    env = dict(os.environ, PYTHONPATH=REPO, PYTHONDONTWRITEBYTECODE='1', POPT_LOG_LEVEL='CRITICAL')
    env.pop('DISPLAY', None)
    env.pop('POPT_NOGUI', None)
    return subprocess.run([sys.executable, '-c', code] + list(args), cwd=cwd, env=env,
                          capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)


def _value(out, key):
    for line in out.splitlines():
        if line.startswith(key + ' '):
            return json.loads(line[len(key) + 1:])
    raise AssertionError(f'{key} missing in output:\n{out}')


class TestConsoleCfg(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.src = os.path.join(self._tmp.name, 'src')
        self.dst = os.path.join(self._tmp.name, 'dst')
        os.makedirs(self.src)
        os.makedirs(self.dst)
        self.export = os.path.join(self._tmp.name, 'popt_export.json')

    def tearDown(self):
        self._tmp.cleanup()

    def _check(self, res):
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertNotIn('Traceback', res.stdout + res.stderr)

    def _export(self, *extra):
        self._check(_run(SETUP, self.src))
        res = _run(MAIN, self.src, ['--nogui', '--export-cfg', self.export] + list(extra))
        self._check(res)
        self.assertTrue(os.path.isfile(self.export))
        return res

    def test_export_import_ports(self):
        self._export('--sections', 'stations,ports')
        with open(self.export, encoding='utf-8') as f:
            doc = json.load(f)
        self.assertEqual(sorted(doc['sections']), ['ports', 'stations'])

        # dry run: shows the change, writes nothing
        res = _run(MAIN, self.dst, ['--nogui', '--import-cfg', self.export, '--dry-run'])
        self._check(res)
        self.assertIn('[ports]', res.stdout)
        self.assertIn('Dry run', res.stdout)
        show = _run(SHOW, self.dst)
        self._check(show)
        self.assertEqual(_value(show.stdout, 'PORTS'), {})

        # import: port and station arrive, backup is made, PoPT itself is not started
        res = _run(MAIN, self.dst, ['--nogui', '--import-cfg', self.export])
        self._check(res)
        self.assertIn('Imported: stations, ports', res.stdout)
        self.assertNotIn('core started', res.stdout + res.stderr)
        show = _run(SHOW, self.dst)
        self._check(show)
        self.assertEqual(_value(show.stdout, 'PORTS'), {'0': ['AXIP', ['192.0.2.10', 10093]]})
        self.assertIn('MD1ABC', _value(show.stdout, 'STATIONS'))

    def test_import_only_chosen_section(self):
        self._export()
        res = _run(MAIN, self.dst, ['--nogui', '--import-cfg', self.export, '--sections', 'ports'])
        self._check(res)
        self.assertIn('Imported: ports', res.stdout)

    def test_errors(self):
        # unknown section on export, missing file on import -> exit code 2, no traceback
        self._check(_run(SETUP, self.src))
        res = _run(MAIN, self.src, ['--nogui', '--export-cfg', self.export, '--sections', 'nope'])
        self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
        self.assertIn('Unbekannte Bereiche', res.stdout)
        res = _run(MAIN, self.dst, ['--nogui', '--import-cfg', os.path.join(self.dst, 'missing.json')])
        self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
        self.assertNotIn('Traceback', res.stdout + res.stderr)
        bad = os.path.join(self.dst, 'bad.json')
        with open(bad, 'w') as f:
            f.write('{"format": "something-else"}')
        res = _run(MAIN, self.dst, ['--nogui', '--import-cfg', bad])
        self.assertEqual(res.returncode, 2, res.stdout + res.stderr)

    def test_parse_sections(self):
        sys.path.insert(0, REPO)
        from core.console_cfg import parse_sections
        from cfg.cfg_transfer import TransferError
        self.assertIsNone(parse_sections(''))
        self.assertEqual(parse_sections(' ports , stations '), ['ports', 'stations'])
        with self.assertRaises(TransferError):
            parse_sections('ports,xyz')


if __name__ == '__main__':
    unittest.main()
