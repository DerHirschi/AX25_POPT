"""Lücken-Audit R42 H16 / KOORDINATION>PLAN-HEADLESS-18 V3: a managed Dire Wolf for a port without the GUI.
ext_process is local only (no PRP, the import never takes exe/conf/autostart): core/console_extproc.py
(PoPT.py --extproc PORT) makes the instance the port wizard makes. Calls invented (MD<n>xxx), ports 10093+n."""
import cli  # noqa: F401  (import order)
import copy
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from core import console_extproc as cx
from core.ext_process import direwolf_conf as dwc

KISS_TCP = 10094


def _root():
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


REPO = _root()
MAIN = 'import sys, PoPT\nsys.exit(PoPT.main(sys.argv[1:]))\n'


def _port(typ='KISSTCP', host='127.0.0.1', tcp=KISS_TCP, calls=('MD1ABC',)):
    return {'parm_PortNr': 1, 'parm_PortName': 'VHF', 'parm_PortTyp': typ, 'parm_PortParm': (host, tcp),
            'parm_StationCalls': list(calls), 'parm_kiss_is_on': True, 'parm_ext_instance': ''}


class FakeCfg:
    def __init__(self, ports=None, ext=None):
        self.ports = ports if ports is not None else {1: _port()}
        self.ext = ext or []
        self.saved_main = self.saved_ports = 0

    def get_port_CFGs(self):
        return self.ports

    def set_port_CFG_fm_id(self, port_id, cfg):
        if not cfg.get('parm_PortTyp'):
            return False
        self.ports[port_id] = dict(cfg)
        return True

    def get_ext_process_cfg(self):
        return copy.deepcopy(self.ext)

    def set_ext_process_cfg(self, value):
        self.ext = copy.deepcopy(value)

    def save_MAIN_CFG_to_file(self):
        self.saved_main += 1

    def save_PORT_CFG_to_file(self):
        self.saved_ports += 1


class _Watch:
    missing = []

    def __init__(self, _paths):
        pass

    def not_written(self):
        return list(self.missing)


class _Tty(io.StringIO):
    def isatty(self):
        return True


def _symlink(target: str, link: str) -> bool:
    """ a symlink; False where the right is missing (Windows without admin or developer mode: WinError 1314) """
    try:
        os.symlink(target, link)
    except OSError:
        if os.name != 'nt':
            raise
        return False
    return True


# Windows starts a program by its ending (direwolf.WIN_EXE_ENDINGS): the fake program is a '.exe' there
EXE = 'direwolf.exe' if os.name == 'nt' else 'direwolf'


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__('shutil').rmtree(self.tmp, ignore_errors=True))
        self.exe = self._file(EXE, '#!/bin/sh\nexit 0\n', executable=True)
        _Watch.missing = []
        for target, value in (('check_writable', lambda: ''), ('FileWatch', _Watch)):
            patcher = mock.patch.object(cx, target, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch.object(cx, '_audit', return_value=True)
        self.audit = patcher.start()
        self.addCleanup(patcher.stop)
        self.out = []

    def _file(self, name, text, executable=False):
        path = os.path.join(self.tmp, name)
        with open(path, 'w') as f:
            f.write(text)
        if executable:
            os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
        return path

    def run_tool(self, cfg, port='1', **kw):
        kw.setdefault('exe', self.exe)
        return cx.run_extproc(cfg, port, out=self.out.append, **kw)


class TestPtt(unittest.TestCase):
    def test_forms(self):
        self.assertEqual(cx.parse_ptt('none'), {'ptt_type': 'none'})
        self.assertEqual(cx.parse_ptt('serial,/dev/ttyUSB0'),
                         {'ptt_type': 'serial', 'ptt_device': '/dev/ttyUSB0', 'ptt_line': 'RTS'})
        self.assertEqual(cx.parse_ptt('SERIAL,/dev/ttyUSB1,dtr')['ptt_line'], 'DTR')
        self.assertEqual(cx.parse_ptt('gpio,17'), {'ptt_type': 'gpio', 'ptt_gpio': 17})
        self.assertEqual(cx.parse_ptt('cm108'), {'ptt_type': 'cm108', 'ptt_device': ''})
        self.assertEqual(cx.parse_ptt('cm108,/dev/hidraw0')['ptt_device'], '/dev/hidraw0')

    def test_bad(self):
        for spec in ('vox', 'serial', 'serial,/dev/ttyUSB0,CTS', 'gpio', 'gpio,x', 'none,1', 'cm108,a,b'):
            with self.subTest(spec=spec), self.assertRaises(cx.ExtprocSpecError):
                cx.parse_ptt(spec)


class TestBuild(Base):
    def test_generated_conf(self):
        cfg = FakeCfg()
        inst, port_cfg, notes = cx.build(cfg, '1', exe=self.exe, adevice='plughw:2,0', ptt='serial,/dev/ttyUSB0')
        self.assertEqual(inst['name'], 'dw-port1')
        self.assertEqual(inst['conf_mode'], dwc.CONF_MODE_POPT)
        self.assertEqual(inst['exe'], self.exe)
        self.assertEqual(inst['kiss_port'], KISS_TCP)
        self.assertFalse(inst['autostart'])
        self.assertEqual((inst['gen']['mycall'], inst['gen']['adevice'], inst['gen']['ptt_type']),
                         ('MD1ABC', 'plughw:2,0', 'serial'))
        self.assertEqual(port_cfg['parm_ext_instance'], 'dw-port1')
        self.assertEqual(len(notes), 1)                     # DIREWOLF>PLAN-HEADLESS-1: no autostart = never runs
        self.assertIn('without --dw-autostart nothing starts Dire Wolf', notes[0])
        self.assertEqual(cfg.ports[1]['parm_ext_instance'], '')         # nothing stored yet
        self.assertEqual(cfg.ext, [])

    def test_defaults_and_autostart(self):
        inst, _port_cfg, notes = cx.build(FakeCfg(), 1, exe=self.exe, autostart=True)
        self.assertTrue(inst['autostart'])
        self.assertEqual(notes, [])
        self.assertEqual(inst['gen']['adevice'], dwc.GEN_DEFAULTS['adevice'])
        self.assertEqual(inst['gen']['ptt_type'], 'none')

    def test_exe_from_path_and_relative(self):
        inst = cx.build(FakeCfg(), 1, which=lambda name: self.exe)[0]
        self.assertEqual(inst['exe'], self.exe)
        with self.assertRaisesRegex(cx.ExtprocSpecError, 'not found in PATH'):
            cx.build(FakeCfg(), 1, which=lambda name: None)
        cwd = os.getcwd()
        os.chdir(self.tmp)
        try:
            self.assertEqual(cx.build(FakeCfg(), 1, exe=EXE)[0]['exe'], self.exe)   # made absolute
        finally:
            os.chdir(cwd)

    def test_own_conf(self):
        conf = self._file('dw.conf', f'MYCALL MD1ABC\nKISSPORT {KISS_TCP}\n')
        inst = cx.build(FakeCfg(), 1, exe=self.exe, conf=conf)[0]
        self.assertEqual((inst['conf_mode'], inst['conf']), (dwc.CONF_MODE_OWN, conf))
        with self.assertRaisesRegex(cx.ExtprocSpecError, 'only go without --dw-conf'):
            cx.build(FakeCfg(), 1, exe=self.exe, conf=conf, ptt='none')

    def test_own_conf_with_another_kissport(self):
        """ DIREWOLF>PLAN-HEADLESS-1 (b): PoPT waits for the port's TCP port - a mismatch is an error here """
        for text, shown in ((f'KISSPORT {KISS_TCP + 1}\n', str(KISS_TCP + 1)), ('MYCALL MD1ABC\n', '8001'),
                            ('KISSPORT 0\n', 'off')):
            conf = self._file('dw.conf', text)
            with self.subTest(text=text), self.assertRaisesRegex(cx.ExtprocSpecError, f'KISSPORT .* is {shown}'):
                cx.build(FakeCfg(), 1, exe=self.exe, conf=conf)

    def test_foreign_host_becomes_local(self):
        inst, port_cfg, notes = cx.build(FakeCfg({1: _port(host='192.0.2.10')}), 1, exe=self.exe)
        self.assertEqual(port_cfg['parm_PortParm'], ('127.0.0.1', KISS_TCP))
        self.assertTrue(any('192.0.2.10 -> 127.0.0.1' in n for n in notes), notes)

    def test_refused(self):
        not_exec = self._file('dw2', 'x')
        cases = (
            (FakeCfg(), dict(port='x'), 'not a number'),
            (FakeCfg(), dict(port='3'), 'does not exist'),
            (FakeCfg({1: _port(typ='AXIP')}), {}, 'needs a KISSTCP port'),
            (FakeCfg({1: _port(calls=())}), {}, 'no station call'),
            (FakeCfg({1: _port(tcp=80)}), {}, '1024-49151'),        # Dire Wolf takes no other KISS port
            (FakeCfg(), dict(exe=not_exec), 'not executable'),
            (FakeCfg(), dict(exe=os.path.join(self.tmp, 'none')), 'not found'),
            (FakeCfg(), dict(conf=os.path.join(self.tmp, 'no.conf')), 'conf'),
            (FakeCfg(), dict(ptt='serial,a b'), 'ptt_device'),
            (FakeCfg(), dict(adevice='plug hw x'), 'adevice'),   # one or two devices (P16), not three
        )
        for cfg, kw, text in cases:
            kw = dict(kw)
            port = kw.pop('port', '1')
            kw.setdefault('exe', self.exe)
            with self.subTest(kw=kw, text=text), self.assertRaisesRegex(cx.ExtprocSpecError, text):
                cx.build(cfg, port, **kw)


class TestRun(Base):
    def test_yes_skips_only_the_question(self):
        """ review DEV-Security: --yes never skips a check; refused programs store nothing """
        shell = self._file('bash', '#!/bin/sh\nexit 0\n', executable=True)
        link = os.path.join(self.tmp, 'direwolf-link')
        if not _symlink(shell, link):                           # a harmless name for a forbidden program
            link = shell
        cwd = os.getcwd()
        os.chdir(self.tmp)
        try:
            for exe in (shell, link, 'no-such-direwolf', os.path.join('sub', 'direwolf')):
                cfg = FakeCfg()
                with self.subTest(exe=exe):
                    self.assertEqual(self.run_tool(cfg, exe=exe, yes=True), cx.EXIT_ERROR)
                    self.assertEqual((cfg.ext, cfg.saved_main, cfg.saved_ports), ([], 0, 0))
                    self.assertFalse(cfg.ports[1].get('parm_ext_instance'))
        finally:
            os.chdir(cwd)
        self.audit.assert_not_called()
        self.assertTrue(any("'bash' not allowed" in line for line in self.out), self.out)

    def test_store_with_yes(self):
        if not sys.platform.startswith('linux'):
            self.skipTest('PTT GPIO only on Linux (test_gpio_ptt_linux_only)')
        cfg = FakeCfg(ext=[{'name': 'other', 'profile': 'direwolf'}])
        self.assertEqual(self.run_tool(cfg, yes=True, ptt='gpio,17', autostart=True), cx.EXIT_OK)
        self.assertEqual([i['name'] for i in cfg.ext], ['other', 'dw-port1'])
        self.assertTrue(cfg.ext[1]['autostart'])
        self.assertEqual(cfg.ports[1]['parm_ext_instance'], 'dw-port1')
        self.assertEqual((cfg.saved_main, cfg.saved_ports), (1, 1))
        self.audit.assert_called_once()
        self.assertTrue(any('added for port 1' in line for line in self.out), self.out)
        self.assertTrue(any('gpio 17' in line for line in self.out), self.out)

    def test_second_run_changes(self):
        cfg = FakeCfg()
        self.assertEqual(self.run_tool(cfg, yes=True), cx.EXIT_OK)
        self.assertEqual(self.run_tool(cfg, yes=True, adevice='plughw:3,0'), cx.EXIT_OK)
        self.assertEqual(len(cfg.ext), 1)
        self.assertEqual(cfg.ext[0]['gen']['adevice'], 'plughw:3,0')
        self.assertTrue(any('changed for port 1' in line for line in self.out), self.out)

    def test_asks_on_a_terminal(self):
        for answer, rc in (('n', cx.EXIT_ERROR), ('', cx.EXIT_ERROR), ('y', cx.EXIT_OK)):
            cfg = FakeCfg()
            with self.subTest(answer=answer):
                self.assertEqual(self.run_tool(cfg, stdin=_Tty(), ask=lambda _q: answer, autostart=True), rc)
                self.assertEqual(bool(cfg.ext), rc == cx.EXIT_OK)

    def test_no_terminal_without_yes(self):
        cfg = FakeCfg()
        asked = mock.Mock()
        self.assertEqual(self.run_tool(cfg, stdin=io.StringIO(), ask=asked), cx.EXIT_ERROR)
        asked.assert_not_called()
        self.assertEqual((cfg.ext, cfg.saved_main), ([], 0))
        self.assertTrue(any('--yes' in line for line in self.out), self.out)

    def test_bad_input_stores_nothing(self):
        cfg = FakeCfg({1: _port(typ='AXIP')})
        self.assertEqual(self.run_tool(cfg, yes=True), cx.EXIT_ERROR)
        self.assertEqual((cfg.ext, cfg.saved_main), ([], 0))

    def test_not_written_rolls_back(self):
        cfg = FakeCfg()
        _Watch.missing = ['data/popt_cfg.popt']
        with self.assertLogs(cx.logger, level='ERROR'):
            self.assertEqual(self.run_tool(cfg, yes=True), cx.EXIT_ERROR)
        self.assertEqual(cfg.ext, [])
        self.assertEqual(cfg.ports[1]['parm_ext_instance'], '')
        self.audit.assert_not_called()

    def test_not_writable(self):
        cfg = FakeCfg()
        with mock.patch.object(cx, 'check_writable', lambda: 'data/ is read only'):
            self.assertEqual(self.run_tool(cfg, yes=True), cx.EXIT_ERROR)
        self.assertEqual(cfg.ext, [])

    def test_audit_never_stops(self):
        self.audit.return_value = False
        self.assertEqual(self.run_tool(FakeCfg(), yes=True), cx.EXIT_OK)
        self.assertTrue(any('audit line' in line for line in self.out), self.out)


class TestAudit(unittest.TestCase):
    def test_line_with_the_real_program_path(self):
        """ review DEV-Security SOLL A: which program PoPT will start, as its real path """
        with tempfile.TemporaryDirectory() as tmp:
            real = os.path.join(tmp, 'direwolf-1.7')
            open(real, 'w').close()
            link = os.path.join(tmp, 'direwolf')
            if not _symlink(real, link):
                self.skipTest('no symlink right (Windows WinError 1314)')
            inst = {'name': 'dw-port1', 'exe': link, 'conf_mode': 'popt', 'autostart': True,
                    'conf': '/home/x/secret.conf'}
            with mock.patch('core.security.audit_file.audit_offline', return_value=True) as audit:
                self.assertTrue(cx._audit(inst, 1, True))
        args, kw = audit.call_args
        self.assertEqual(args, ('ext_process', 'set'))
        self.assertEqual((kw['program'], kw['port'], kw['new'], kw['by']),
                         (os.path.realpath(real), 1, True, 'console'))
        self.assertNotIn('secret.conf', json.dumps(kw))         # the program only, no other path

    def test_error_is_logged(self):
        with mock.patch('core.security.audit_file.audit_offline', side_effect=RuntimeError('x')):
            with self.assertLogs(cx.logger, level='WARNING'):
                self.assertFalse(cx._audit({'name': 'n', 'exe': '/x'}, 1, True))


class TestPoPTArgs(unittest.TestCase):
    def test_options(self):
        import PoPT
        args = PoPT.parse_args(['--extproc', '1', '--dw-ptt', 'gpio,17', '--dw-autostart', '--yes'])
        self.assertEqual((args.extproc, args.dw_ptt, args.dw_autostart, args.pw_yes), ('1', 'gpio,17', True, True))
        self.assertTrue(PoPT.has_console_tool(args))
        with mock.patch('core.console_extproc.run_extproc', return_value=0) as run:
            self.assertEqual(PoPT.run_console_tools(args), 0)
        self.assertEqual(run.call_args[1]['ptt'], 'gpio,17')
        self.assertTrue(run.call_args[1]['yes'])

    def test_dw_option_alone_is_refused(self):
        import PoPT
        # refused while parsing (audit R42 Z13, DEV-Core): rc 2, never starts PoPT instead
        err = io.StringIO()
        with mock.patch('sys.stderr', err), self.assertRaises(SystemExit) as cm:
            PoPT.parse_args(['--dw-adevice', 'plughw:1,0'])
        self.assertEqual(cm.exception.code, 2)
        self.assertIn('--dw-adevice only goes with --extproc', err.getvalue())


class NoTk(unittest.TestCase):
    def test_loads_without_tk(self):
        code = ('import sys, cli, core.console_extproc, core.ext_process.direwolf_setup; '
                'bad = [m for m in ("tkinter", "matplotlib", "gui") if m in sys.modules]; '
                'print(bad); sys.exit(1 if bad else 0)')
        res = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, timeout=60, cwd=REPO)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)


def _install(tmp):
    """ tmp looks like an installation: program files linked, an own empty data/ """
    for name in os.listdir(REPO):
        if name in ('data', 'tests', '.git') or name.startswith('.'):
            continue
        os.symlink(os.path.join(REPO, name), os.path.join(tmp, name))
    os.makedirs(os.path.join(tmp, 'data'))


@unittest.skipUnless(sys.platform.startswith('linux'), 'POSIX file modes, Linux test hosts')
class TestEndToEnd(unittest.TestCase):
    """ setup, KISSTCP port, --extproc in an own data folder; checked through --export-cfg """

    def _popt(self, tmp, *argv, stdin=subprocess.DEVNULL):
        env = dict(os.environ, PYTHONPATH=REPO, PYTHONDONTWRITEBYTECODE='1', DISPLAY='')
        env.pop('POPT_NOGUI', None)
        return subprocess.run([sys.executable, '-c', MAIN] + list(argv), cwd=tmp, env=env, stdin=stdin,
                              capture_output=True, text=True, timeout=120)

    def test_console_flow(self):
        with tempfile.TemporaryDirectory() as tmp:
            _install(tmp)
            exe = os.path.join(tmp, 'direwolf-test')
            with open(exe, 'w') as f:
                f.write('#!/bin/sh\nexit 0\n')
            os.chmod(exe, 0o755)
            res = self._popt(tmp, '--nogui', '--setup', '--call', 'MD1ABC', '--lang', 'EN',
                             '--add-port', f'KISSTCP,127.0.0.1,{KISS_TCP},VHF')
            self.assertEqual(res.returncode, 0, res.stdout[-2000:] + res.stderr[-2000:])
            # no terminal, no --yes: refused, nothing stored
            res = self._popt(tmp, '--extproc', '0', '--dw-exe', exe)
            self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
            self.assertIn('--yes', res.stdout)
            res = self._popt(tmp, '--extproc', '0', '--dw-exe', exe, '--dw-ptt', 'gpio,17', '--yes')
            self.assertEqual(res.returncode, 0, res.stdout[-2000:] + res.stderr[-2000:])
            self.assertIn("Dire Wolf 'dw-port0' added for port 0", res.stdout)
            export = os.path.join(tmp, 'export.json')
            res = self._popt(tmp, '--export-cfg', export, '--sections', 'ports,extproc')
            self.assertEqual(res.returncode, 0, res.stdout[-2000:] + res.stderr[-2000:])
            with open(export, encoding='utf-8') as f:
                text = f.read()
            self.assertIn('"dw-port0"', text)
            self.assertIn('"parm_ext_instance"', text)
            self.assertIn(exe, text)
            audit = os.path.join(tmp, 'data', 'security')
            lines = ''.join(open(os.path.join(audit, n), encoding='utf-8').read() for n in os.listdir(audit)
                            if n.startswith('audit_'))
            self.assertIn('"ext_process"', lines)
            self.assertIn(json.dumps(os.path.realpath(exe))[1:-1], lines)   # SOLL A: the real program path


if __name__ == '__main__':
    unittest.main()
