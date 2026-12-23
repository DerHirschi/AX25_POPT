"""
B-0481 (Headless review R42): config files may hold passwords and tokens. With umask 002 they were written 664.
Now main config, port and station configs and the runtime files are written 600 whatever the umask, and at
start older files (also .bad-* copies and data/backup) are set to 600. POSIX only. Example call MD1ABC.
"""
import cli  # noqa: F401  (test convention: import order like PoPT)
import os
import stat
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

WRITE = r'''
import os, sys
os.umask(0o002)
sys.path.insert(0, sys.argv[1])
from cfg.popt_config import POPT_CFG as C
from cfg.default_config import getNew_port_cfg, getNew_station_cfg
st = getNew_station_cfg(); st['stat_parm_Call'] = 'MD1ABC'
C.set_stat_CFG_fm_conf(st)
port = getNew_port_cfg(); port.update(parm_PortNr=0, parm_PortName='AXIP', parm_PortTyp='AXIP')
C.set_port_CFG_fm_id(0, port)
C.save_PORT_CFG_to_file()
C.save_MAIN_CFG_to_file()
C.close_saves()
'''

START = r'''
import os, sys
os.umask(0o002)
sys.path.insert(0, sys.argv[1])
from cfg.popt_config import POPT_CFG as C
print('loaded', len(C.get_port_CFGs()))
'''


def _mode(path):
    return stat.S_IMODE(os.stat(path).st_mode)


@unittest.skipUnless(os.name == 'posix', 'file modes: POSIX only')
class ConfigFileModes(unittest.TestCase):

    def _py(self, code, cwd):
        env = dict(os.environ, POPT_LOG_LEVEL='ERROR', PYTHONDONTWRITEBYTECODE='1')
        res = subprocess.run([sys.executable, '-c', code, REPO], cwd=cwd, capture_output=True, text=True,
                             timeout=120, env=env)
        self.assertEqual(res.returncode, 0, res.stderr[-2000:])
        return res.stdout

    def _cfg_files(self, data):
        files = [os.path.join(data, name) for name in os.listdir(data) if name.endswith('.popt')]
        files.append(os.path.join(data, 'userdata', 'MD1ABC', 'statMD1ABC.popt'))
        return files

    def test_written_600_with_umask_002(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = os.path.join(tmp, 'data')
            os.makedirs(os.path.join(data, 'userdata'))
            self._py(WRITE, tmp)
            files = self._cfg_files(data)
            self.assertIn(os.path.join(data, 'popt_cfg.popt'), files)
            self.assertIn(os.path.join(data, 'port0.popt'), files)
            self.assertGreaterEqual(len(files), 3)      # main, port, station (runtime files once they hold data)
            self.assertEqual({path: _mode(path) for path in files}, {path: 0o600 for path in files})

    def test_start_restricts_older_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = os.path.join(tmp, 'data')
            os.makedirs(os.path.join(data, 'userdata'))
            self._py(WRITE, tmp)
            backup = os.path.join(data, 'backup', '20261222-120000')
            os.makedirs(backup)
            extra = [os.path.join(backup, 'popt_cfg.popt'), os.path.join(data, 'popt_cfg.popt.bad-20261222-120000')]
            for path in extra:
                with open(path, 'wb') as file:
                    file.write(b'x')
            other = os.path.join(data, 'some_other_file.txt')       # not a config file: untouched
            with open(other, 'w') as file:
                file.write('x')
            files = self._cfg_files(data) + extra
            for path in files + [other]:
                os.chmod(path, 0o664)
            self.assertIn('loaded 1', self._py(START, tmp))
            self.assertEqual({path: _mode(path) for path in files}, {path: 0o600 for path in files})
            self.assertEqual(_mode(other), 0o664)

    def test_owner_only_file_untouched_and_errors_quiet(self):
        from cfg import cfg_fnc
        with tempfile.TemporaryDirectory() as tmp:
            data = tmp + '/'
            os.makedirs(os.path.join(tmp, 'userdata'))
            path = os.path.join(tmp, 'popt_cfg.popt')
            with open(path, 'wb') as file:
                file.write(b'x')
            os.chmod(path, 0o400)
            link = os.path.join(tmp, 'port0.popt')
            os.symlink(path, link)                  # a link is never followed or changed
            self.assertEqual(cfg_fnc.secure_cfg_files(data), [])
            self.assertEqual(_mode(path), 0o400)


if __name__ == '__main__':
    unittest.main()
