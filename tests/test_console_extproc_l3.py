"""Lückenprüfung Direwolf L3: without the GUI also modem, PTT inverted, DCD GPIO and restart after a crash
(PoPT.py --extproc PORT --dw-modem/--dw-ptt-invert/--dw-dcd/--dw-restart). Calls invented, ports 10093+n."""
import cli  # noqa: F401  (import order)
import os
import unittest
from unittest import mock

from core import console_extproc as cx
from core.ext_process import direwolf_conf as dwc
from tests.test_core_console_extproc import Base, FakeCfg, REPO


class TestL3Build(Base):
    def test_values_in_instance_and_conf(self):
        inst, _port, _notes = cx.build(FakeCfg(), 1, exe=self.exe, ptt='serial,/dev/ttyUSB0,DTR', modem='9600',
                                       ptt_invert=True, restart='off')
        self.assertEqual(inst['gen']['modem'], 9600)
        self.assertIs(inst['gen']['ptt_invert'], True)
        self.assertIs(inst['restart'], False)
        conf = dwc.build_conf(inst['gen'], inst['kiss_port'])
        self.assertIn('MODEM 9600\n', conf)
        self.assertIn('PTT /dev/ttyUSB0 -DTR\n', conf)
        lines = '\n'.join(cx.describe(inst, 1))
        self.assertIn('modem      9600 Bd', lines)
        self.assertIn('serial /dev/ttyUSB0 DTR inverted', lines)
        self.assertIn('restart    no', lines)

    def test_describe_ptt_forms(self):
        """ review PLAN-HEADLESS>DIREWOLF-6: cm108 keeps its device, 'inverted' only for serial/gpio """
        for gen, text in ((dict(ptt_type='cm108', ptt_device='', ptt_invert=True), 'cm108 (auto)\n'),
                          (dict(ptt_type='gpio', ptt_gpio=17, ptt_invert=True), 'gpio 17 inverted\n'),
                          (dict(ptt_type='none', ptt_invert=True), 'none\n')):
            inst = dict(name='dw-port1', exe=self.exe, conf_mode=dwc.CONF_MODE_POPT, kiss_port=10094,
                        gen=dict(dwc.new_gen(mycall='MD1ABC'), **gen))
            self.assertIn('  PTT        ' + text, '\n'.join(cx.describe(inst, 1)) + '\n')

    def test_factory_values(self):
        inst, _port, _notes = cx.build(FakeCfg(), 1, exe=self.exe)
        self.assertEqual(inst['gen']['modem'], 1200)
        self.assertIs(inst['restart'], True)
        self.assertEqual(inst['gen']['dcd_gpio'], -1)
        lines = '\n'.join(cx.describe(inst, 1))
        self.assertIn('restart    yes', lines)
        self.assertIn('DCD        off', lines)

    def test_dcd(self):
        with mock.patch.object(dwc.sys, 'platform', 'linux'):
            inst, _port, _notes = cx.build(FakeCfg(), 1, exe=self.exe, dcd='22')
        self.assertEqual(inst['gen']['dcd_gpio'], 22)
        self.assertIn('DCD GPIO 22\n', dwc.build_conf(inst['gen'], inst['kiss_port']))
        self.assertEqual(cx.parse_dcd('off'), -1)
        with mock.patch.object(dwc.sys, 'platform', 'win32'), mock.patch.dict('sys.modules', {'fcntl': None}):
            with self.assertRaisesRegex(cx.ExtprocSpecError, 'GPIO only on Linux'):
                cx.build(FakeCfg(), 1, exe=self.exe, dcd='22')

    def test_restart_with_own_conf(self):
        conf = self._file('direwolf.conf', 'ADEVICE plughw:1,0\nMYCALL MD1ABC\nKISSPORT 10094\nAGWPORT 0\n')
        inst, _port, _notes = cx.build(FakeCfg(), 1, exe=self.exe, conf=conf, restart='off')
        self.assertIs(inst['restart'], False)

    def test_refused(self):
        conf = self._file('direwolf.conf', 'ADEVICE plughw:1,0\nMYCALL MD1ABC\nKISSPORT 10094\nAGWPORT 0\n')
        for kw, text in ((dict(modem='1234'), 'modem'), (dict(modem='fast'), 'modem'),
                         (dict(restart='maybe'), 'restart'), (dict(dcd='x'), 'DCD'), (dict(dcd='-3'), 'DCD'),
                         (dict(ptt_invert=True), '--dw-ptt-invert'),
                         (dict(ptt='cm108', ptt_invert=True), '--dw-ptt-invert'),
                         (dict(conf=conf, modem='9600'), '--dw-modem'),
                         (dict(conf=conf, dcd='off'), '--dw-dcd'),
                         (dict(conf=conf, ptt_invert=True), '--dw-ptt-invert')):
            with self.subTest(kw=kw):
                with self.assertRaisesRegex(cx.ExtprocSpecError, text):
                    cx.build(FakeCfg(), 1, exe=self.exe, **kw)

    def test_run_stores_it(self):
        cfg = FakeCfg()
        rc = self.run_tool(cfg, modem='2400', restart='off', yes=True)
        self.assertEqual(rc, cx.EXIT_OK, self.out)
        self.assertEqual(cfg.ext[0]['gen']['modem'], 2400)
        self.assertIs(cfg.ext[0]['restart'], False)


class TestL3Audit(unittest.TestCase):
    def test_restart_in_audit(self):
        """ review SECURITY>DIREWOLF-5 NIT: restart is in the audit line next to autostart """
        with mock.patch('core.security.audit_file.audit_offline', return_value=True) as audit:
            self.assertTrue(cx._audit(dict(name='dw-port1', exe='/usr/bin/direwolf', conf_mode='popt',
                                           autostart=False, restart=False), 1, True))
        self.assertIs(audit.call_args[1]['restart'], False)
        self.assertIs(audit.call_args[1]['autostart'], False)


class TestL3Cli(unittest.TestCase):
    def test_options_only_with_extproc(self):
        import io
        import PoPT
        for args, text in ((['--dw-modem', '9600'], '--dw-modem only goes with --extproc'),
                           (['--dw-restart', 'off'], '--dw-restart only goes with --extproc'),
                           (['--dw-dcd', '22'], '--dw-dcd only goes with --extproc'),
                           (['--dw-ptt-invert'], '--dw-ptt-invert only goes with --extproc')):
            with self.subTest(args=args):
                err = io.StringIO()
                with mock.patch('sys.stderr', err), self.assertRaises(SystemExit) as cm:
                    PoPT.parse_args(args)
                self.assertEqual(cm.exception.code, 2)
                self.assertIn(text, err.getvalue())

    def test_passed_on(self):
        import PoPT
        args = PoPT.parse_args(['--extproc', '1', '--dw-modem', '9600', '--dw-restart', 'off', '--dw-dcd', 'off',
                                '--dw-ptt', 'gpio,17', '--dw-ptt-invert'])
        self.assertEqual((args.dw_modem, args.dw_restart, args.dw_dcd, args.dw_ptt_invert),
                         ('9600', 'off', 'off', True))

    def test_help_names_them(self):
        with open(os.path.join(REPO, 'PoPT.py'), encoding='utf-8') as f:
            text = f.read()
        for opt in ('--dw-modem', '--dw-restart', '--dw-dcd', '--dw-ptt-invert'):
            self.assertIn(f"'{opt}'", text)


if __name__ == '__main__':
    unittest.main()
