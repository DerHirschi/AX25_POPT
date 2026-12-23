"""
Headless S0c (DEV-Plan-Headless): passwords and the first port without GUI
(PoPT.py --set-password / --add-port, core/console_access.py, core/console_port.py).

End-to-end runs are fresh interpreters in their own temporary working directory
(PoPT writes data/ relative to it), with tkinter blocked. Example values only:
calls MD<n>xxx, RFC 5737 addresses, ports from 10093.
"""
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

BLOCKER = r'''
import sys
class _Block:
    def find_spec(self, name, path=None, target=None):
        if name.split('.')[0] in ('tkinter', '_tkinter', 'matplotlib', 'tkintermapview'):
            raise ImportError('blocked for test: ' + name)
        return None
sys.meta_path.insert(0, _Block())
'''

MAIN = BLOCKER + r'''
import PoPT
sys.exit(PoPT.main(sys.argv[1:]))
'''

SHOW = BLOCKER + r'''
import json
from cfg.popt_config import POPT_CFG
from UserDB.UserDBmain import USER_DB
ports = POPT_CFG.get_port_CFGs()
print('PORTS', json.dumps({str(k): [v.get('parm_PortNr'), v.get('parm_PortTyp'), list(v.get('parm_PortParm')),
                                    v.get('parm_StationCalls'), v.get('parm_kiss_is_on')]
                           for k, v in ports.items()}))
e = USER_DB.get_entry('MD2XYZ', add_new=False)
print('USER', json.dumps(dict(
    prp=bool(getattr(e, 'auth_password', None)) if e else False,
    tn_hash=bool(getattr(e, 'telnet_pw_hash', None)) if e else False,
    tn_access=getattr(e, 'telnet_access', '') if e else '')))
'''


def _run(code, cwd, args=(), stdin_text=None, timeout=120):
    env = dict(os.environ, PYTHONPATH=REPO, PYTHONDONTWRITEBYTECODE='1', POPT_LOG_LEVEL='CRITICAL')
    env.pop('DISPLAY', None)
    env.pop('POPT_NOGUI', None)
    return subprocess.run([sys.executable, '-c', code] + list(args), cwd=cwd, env=env,
                          capture_output=True, text=True, timeout=timeout,
                          input=stdin_text if stdin_text is not None else '')


def _value(out, key):
    for line in out.splitlines():
        if line.startswith(key + ' '):
            return json.loads(line[len(key) + 1:])
    raise AssertionError(f'{key} missing in output:\n{out}')


class TestEndToEnd(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()

    def _ok(self, res):
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertNotIn('Traceback', res.stdout + res.stderr)

    def test_setup_and_ports(self):
        # setup + first port in one call, PoPT itself is not started
        res = _run(MAIN, self.dir, ['--nogui', '--setup', '--call', 'MD1ABC', '--lang', 'EN',
                                    '--add-port', 'AXIP,0.0.0.0,10093,Net'])
        self._ok(res)
        self.assertIn('Port 0 added', res.stdout)
        self.assertNotIn('core started', res.stdout + res.stderr)
        res = _run(MAIN, self.dir, ['--nogui', '--add-port', 'KISSTCP,192.0.2.20,10094'])
        self._ok(res)
        self.assertIn('Port 1 added', res.stdout)
        # same device twice -> refused
        res = _run(MAIN, self.dir, ['--nogui', '--add-port', 'AXIP,0.0.0.0,10093'])
        self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
        # no value and no terminal -> clear message, no hang
        res = _run(MAIN, self.dir, ['--nogui', '--add-port'])
        self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
        self.assertIn('No terminal', res.stdout)

        show = _run(SHOW, self.dir)
        self._ok(show)
        ports = _value(show.stdout, 'PORTS')
        self.assertEqual(ports['0'], [0, 'AXIP', ['0.0.0.0', 10093], ['MD1ABC'], False])
        self.assertEqual(ports['1'], [1, 'KISSTCP', ['192.0.2.20', 10094], ['MD1ABC'], True])

    def test_mesh_port_without_gui(self):
        """ Lückenprüfung Meshtastic L2: a Meshtastic node over WiFi and a MeshCore companion on USB """
        res = _run(MAIN, self.dir, ['--nogui', '--setup', '--call', 'MD1ABC', '--lang', 'EN',
                                    '--add-port', 'MESHTASTIC,192.0.2.30,0,Mesh'])
        self._ok(res)
        self.assertIn('Port 0 added: MESHTASTIC 192.0.2.30 4403', res.stdout)
        res = _run(MAIN, self.dir, ['--nogui', '--add-port', 'MESHCORE,/dev/ttyACM0,0'])
        self._ok(res)
        res = _run(MAIN, self.dir, ['--nogui', '--add-port', 'MESHTASTIC,192.0.2.30,4403'])   # same node again
        self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
        show = _run(SHOW, self.dir)
        self._ok(show)
        ports = _value(show.stdout, 'PORTS')
        self.assertEqual(ports['0'], [0, 'MESHTASTIC', ['192.0.2.30', 4403], ['MD1ABC'], False])
        self.assertEqual(ports['1'], [1, 'MESHCORE', ['/dev/ttyACM0', 0], ['MD1ABC'], False])

    def test_add_port_needs_station(self):
        res = _run(MAIN, self.dir, ['--nogui', '--add-port', 'AXIP,0.0.0.0,10093'])
        self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
        self.assertIn('no station', res.stdout)

    def test_passwords(self):
        res = _run(MAIN, self.dir, ['--nogui', '--set-password', 'MD2XYZ-3', '--for', 'prp', '--password-stdin'],
                   stdin_text='geheim-und-lang\n')
        self._ok(res)
        res = _run(MAIN, self.dir, ['--nogui', '--set-password', 'MD2XYZ', '--for', 'telnet', '--password-stdin'],
                   stdin_text='telnet-pw-123\n')
        self._ok(res)
        show = _run(SHOW, self.dir)
        self._ok(show)
        self.assertEqual(_value(show.stdout, 'USER'), dict(prp=True, tn_hash=True, tn_access='password'))
        # the password never shows up in the output
        self.assertNotIn('geheim-und-lang', res.stdout + res.stderr)

    def test_password_refused(self):
        res = _run(MAIN, self.dir, ['--nogui', '--set-password', 'MD2XYZ', '--password-stdin'],
                   stdin_text='kurz\n')
        self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
        self.assertIn('at least', res.stdout)
        # no terminal and no --password-stdin -> refused, no hang
        res = _run(MAIN, self.dir, ['--nogui', '--set-password', 'MD2XYZ'])
        self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
        self.assertIn('--password-stdin', res.stdout)


class TestUnits(unittest.TestCase):

    def test_parse_spec(self):
        from core.console_port import parse_spec, PortSpecError
        self.assertEqual(parse_spec('axip, 0.0.0.0 ,10093'), ('AXIP', '0.0.0.0', 10093, 'AXIP'))
        self.assertEqual(parse_spec('KISSSER,/dev/ttyUSB0,9600,TNC'), ('KISSSER', '/dev/ttyUSB0', 9600, 'TNC'))
        for bad in ('', 'AXIP', 'FOO,a,1', 'AXIP,,10093', 'AXIP,0.0.0.0,x', 'KISSTCP,h,70000', 'KISSSER,d,0'):
            with self.assertRaises(PortSpecError, msg=bad):
                parse_spec(bad)

    def test_parse_spec_mesh(self):
        """ Lückenprüfung Meshtastic L2: mesh ports without GUI """
        from core.console_port import parse_spec, PortSpecError
        self.assertEqual(parse_spec('meshtastic,192.0.2.30,4403'), ('MESHTASTIC', '192.0.2.30', 4403, 'MESHTASTIC'))
        self.assertEqual(parse_spec('MESHCORE,/dev/ttyACM0,0,Core'), ('MESHCORE', '/dev/ttyACM0', 0, 'Core'))
        for bad in ('MESHTASTIC,,4403', 'MESHTASTIC,192.0.2.30,70000', 'MESHCORE,h,-1'):
            with self.assertRaises(PortSpecError, msg=bad):
                parse_spec(bad)

    def test_build_mesh_port_cfg(self):
        from core.console_port import build_port_cfg
        cfg = build_port_cfg(2, 'MESHTASTIC', '192.0.2.30', 0, 'Mesh', ['MD1ABC'])
        self.assertEqual(cfg['parm_PortParm'], ('192.0.2.30', 4403))
        self.assertEqual(cfg['parm_meshtastic']['conn'], 'tcp')
        self.assertFalse(cfg['parm_meshtastic']['bridge_console'])     # no guest access by default
        self.assertFalse(cfg['parm_meshtastic']['bridge_converse'])
        self.assertEqual(cfg['parm_meshtastic']['bridge_nodes'], {})
        self.assertFalse(cfg['parm_kiss_is_on'])
        self.assertEqual(cfg['parm_MaxFrame'], 1)
        cfg = build_port_cfg(3, 'MESHCORE', '/dev/ttyACM0', 0, 'Core', ['MD1ABC'])
        self.assertEqual(cfg['parm_PortParm'], ('/dev/ttyACM0', 0))
        self.assertEqual(cfg['parm_meshcore']['conn'], 'serial')
        self.assertNotIn('parm_meshtastic', cfg)
        self.assertEqual(build_port_cfg(4, 'MESHCORE', '192.0.2.31', 0, 'C', [])['parm_PortParm'],
                         ('192.0.2.31', 5000))

    def test_mesh_port_starts_from_the_new_cfg(self):
        """ the port classes read what --add-port wrote (link target, fixed parameters) """
        from ax25.ax25_ports.mesh.config import link_target, normalize_mesh_cfg
        from core.console_port import build_port_cfg
        cfg = build_port_cfg(2, 'MESHTASTIC', '/dev/ttyACM0', 0, 'Mesh', ['MD1ABC'])
        self.assertEqual(link_target(normalize_mesh_cfg(cfg['parm_meshtastic']), cfg['parm_PortParm']),
                         dict(conn='serial', device='/dev/ttyACM0'))

    def test_ask_spec_mesh(self):
        from core.console_port import ask_spec
        answers = iter(['meshcore', '192.0.2.31', '', 'Core'])
        spec = ask_spec(input_fnc=lambda _p: next(answers), out=lambda *_: None)
        self.assertEqual(spec, 'MESHCORE,192.0.2.31,5000,Core')

    def test_free_port_id(self):
        from core.console_port import free_port_id
        self.assertEqual(free_port_id({}), 0)
        self.assertEqual(free_port_id({0: {}, 1: {}, 3: {}}), 2)

    def test_ask_spec(self):
        from core.console_port import ask_spec
        answers = iter(['kisstcp', '', '10095', 'Dire'])
        spec = ask_spec(input_fnc=lambda _p: next(answers), out=lambda *_: None)
        self.assertEqual(spec, 'KISSTCP,127.0.0.1,10095,Dire')

    def test_check_password(self):
        from core.console_access import check_password
        self.assertEqual(check_password('telnet', 'abcdef'), '')
        self.assertIn('at least', check_password('prp', 'abcdef'))
        self.assertTrue(check_password('prp', ''))
        self.assertTrue(check_password('prp', 'abc\x01defghij'))
        self.assertTrue(check_password('prp', 'x' * 200))

    def test_read_password(self):
        from core.console_access import read_password

        class _Tty(io.StringIO):
            def isatty(self):
                return True

        answers = iter(['abc', 'abc'])
        self.assertEqual(read_password(stdin=_Tty(), getpass_fnc=lambda _p: next(answers)), 'abc')
        answers = iter(['abc', 'abd'])
        self.assertIsNone(read_password(stdin=_Tty(), getpass_fnc=lambda _p: next(answers), out=lambda *_: None))
        self.assertIsNone(read_password(stdin=io.StringIO('x\n'), out=lambda *_: None))     # no terminal
        self.assertEqual(read_password(from_stdin=True, stdin=io.StringIO('pw one\nrest\n')), 'pw one')
        self.assertIsNone(read_password(from_stdin=True, stdin=io.StringIO('')))

    def test_prefers_set_prp_password(self):
        from unittest import mock
        import core.console_access as ca
        rights = mock.Mock()
        rights.set_prp_password.return_value = ''
        _watch = mock.Mock()
        _watch.return_value.not_written.return_value = []
        self._p = [mock.patch.object(ca, 'FileWatch', _watch), mock.patch.object(ca, 'check_writable', return_value='')]
        for p in self._p:
            p.start()
            self.addCleanup(p.stop)
        with mock.patch.object(ca, '_rights_manager', return_value=rights):
            self.assertEqual(ca.set_password('MD2XYZ-1', 'prp', 'lang-genug', user_db=mock.Mock(_save_blocked=False)), '')
        rights.set_prp_password.assert_called_once_with('MD2XYZ', 'lang-genug')
        rights.set_auth_password.assert_not_called()
        rights.set_prp_password.return_value = 'too short'
        with mock.patch.object(ca, '_rights_manager', return_value=rights):
            self.assertEqual(ca.set_password('MD2XYZ', 'prp', 'lang-genug', user_db=mock.Mock(_save_blocked=False)),
                             'prp: too short')

    def test_sys_target(self):
        """ N50: --for sys only through DEV-PRP's SYS setter, never into the shared PRP field """
        from unittest import mock
        import core.console_access as ca
        _watch = mock.Mock()
        _watch.return_value.not_written.return_value = []
        for p in (mock.patch.object(ca, 'FileWatch', _watch), mock.patch.object(ca, 'check_writable', return_value='')):
            p.start()
            self.addCleanup(p.stop)
        db = mock.Mock(_save_blocked=False)
        old = mock.Mock(spec=['set_auth_password', 'set_prp_password', 'set_telnet_access'])    # before N50
        with mock.patch.object(ca, '_rights_manager', return_value=old):
            self.assertIn('use --for prp', ca.set_password('MD2XYZ', 'sys', 'lang-genug', user_db=db))
        old.set_auth_password.assert_not_called()
        old.set_prp_password.assert_not_called()
        new = mock.Mock(spec=['set_auth_password', 'set_prp_password', ca.SYS_SETTER, 'set_telnet_access'])
        getattr(new, ca.SYS_SETTER).return_value = ''
        with mock.patch.object(ca, '_rights_manager', return_value=new):
            self.assertEqual(ca.set_password('MD2XYZ-3', 'sys', 'sys-pw', user_db=db), '')
            getattr(new, ca.SYS_SETTER).assert_called_once_with('MD2XYZ', 'sys-pw')
            new.set_auth_password.assert_not_called()
            new.set_prp_password.assert_not_called()
            getattr(new, ca.SYS_SETTER).return_value = 'too short'
            self.assertEqual(ca.set_password('MD2XYZ', 'sys', 'sys-pw', user_db=db), 'sys: too short')
            self.assertEqual(ca.set_password('MD2XYZ', 'sys', 'a\x01b', user_db=db),
                             'password contains control characters')

    def test_args(self):
        from PoPT import parse_args, has_console_tool
        self.assertFalse(has_console_tool(parse_args([])))
        args = parse_args(['--add-port'])
        self.assertEqual(args.add_port, '')
        self.assertTrue(has_console_tool(args))
        args = parse_args(['--set-password', 'MD2XYZ', '--for', 'telnet'])
        self.assertEqual((args.set_password, args.pw_for), ('MD2XYZ', 'telnet'))
        # A5: 'sys' always failed (N50 not there) but stood in --help; it is offered again with N50
        with self.assertRaises(SystemExit), mock.patch('sys.stderr', io.StringIO()):
            parse_args(['--set-password', 'MD2XYZ', '--for', 'sys'])


if __name__ == '__main__':
    unittest.main()
