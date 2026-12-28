import cli  # noqa: F401  (import order: avoids circular imports)
"""
R78 gap audit A6/A7 (KOORDINATION>CORE-167): without a screen
A6 --web gui on|off --web-secrets-plain on|off - web.gui.secrets_plain (N201), with the page's warning and an audit
   line secrets_plain=on|off, gui only, the option alone refused;
A7 --set-cfg ft_cfg.ftp_pasv_ports - the one field of the local only section ft_cfg the console may set (checked by
   the schema, normalized, audited); every other ft_cfg field stays refused.
Example values only (10093+n, 192.0.2.x).
"""
import unittest
from unittest import mock

import core.console_web as cw
from cfg.web_cfg import GUI_AREA
from core import console_cfg as C
from test_core_console_set_cfg import _Base
from test_core_console_web_gui_r67 import FakeCfg
from test_popt_tool_options_z13 import _refused


class SecretsPlain(unittest.TestCase):
    def setUp(self):
        watch = mock.Mock()
        watch.return_value.not_written.return_value = []
        self.audit = []

        def spy(*a, **kw):
            self.audit.append((a, kw))
            return True
        for p in (mock.patch.object(cw, 'FileWatch', watch), mock.patch.object(cw, 'check_writable', return_value=''),
                  mock.patch.object(cw, '_audit_fnc', return_value=spy)):
            p.start()
            self.addCleanup(p.stop)
        self.out = []

    def run_web(self, cfg, *args, **kw):
        return cw.run_web(cfg, *args, out=self.out.append, login_exists=lambda: True, in_use=lambda h, p: False,
                          **kw)

    def test_on_warns_and_audits(self):
        cfg = FakeCfg()
        self.assertEqual(self.run_web(cfg, 'gui', 'on', port=10093, secrets_plain='on'), 0, self.out)
        self.assertIs(cfg.web[GUI_AREA]['secrets_plain'], True)
        self.assertEqual(self.audit[-1][1].get('secrets_plain'), 'on')
        self.assertIn(cw.SECRETS_PLAIN_ON, self.out)
        self.assertIn('unencrypted', cw.SECRETS_PLAIN_ON)
        self.assertEqual(self.run_web(cfg, 'gui', 'off', secrets_plain='off'), 0, self.out)
        self.assertIs(cfg.web[GUI_AREA]['secrets_plain'], False)
        self.assertEqual(self.audit[-1][1].get('secrets_plain'), 'off')
        self.assertIn(cw.SECRETS_PLAIN_OFF, self.out)

    def test_without_the_option_unchanged(self):
        cfg = FakeCfg()
        self.run_web(cfg, 'gui', 'on', port=10093, secrets_plain='on')
        self.assertEqual(self.run_web(cfg, 'gui', 'on'), 0)
        self.assertIs(cfg.web[GUI_AREA]['secrets_plain'], True)
        self.assertNotIn('secrets_plain', self.audit[-1][1])

    def test_only_for_gui_and_on_or_off(self):
        for area in ('sys', 'bbs'):
            cfg = FakeCfg()
            self.assertEqual(self.run_web(cfg, area, 'on', secrets_plain='on'), 2)
            self.assertEqual(cfg.stored, [])
        self.assertIn('--web-secrets-plain: only with --web gui', self.out[-1])
        cfg = FakeCfg()
        self.assertEqual(self.run_web(cfg, 'gui', 'on', secrets_plain='yes'), 2)
        self.assertEqual(cfg.stored, [])

    def test_option_alone_refused(self):
        code, err = _refused(['--web-secrets-plain', 'on'])
        self.assertEqual(code, 2)
        self.assertIn('--web-secrets-plain only goes with --web', err)
        import PoPT
        args = PoPT.parse_args(['--web', 'gui', 'on', '--web-secrets-plain', 'on'])
        self.assertEqual(args.web_secrets_plain, 'on')
        self.assertTrue(PoPT.has_console_tool(args))


class PasvPorts(_Base):
    def test_settable_checked_and_audited(self):
        self.assertEqual(C.set_refused('ft_cfg.ftp_pasv_ports'), '')
        self.assertEqual(self.set('ft_cfg.ftp_pasv_ports', '10094,10095'), C.EXIT_OK, self.lines)
        self.assertEqual(self.cfg.get_ft_cfg()['ftp_pasv_ports'], [10094, 10095])
        (args, kw), = self.audit
        self.assertEqual((args[:2], kw['path'], kw['new']), (('console', 'cfg_set'), 'ft_cfg.ftp_pasv_ports',
                                                             '[10094, 10095]'))
        from cfg.popt_config import Main_CFG
        self.assertEqual(Main_CFG().get_ft_cfg()['ftp_pasv_ports'], [10094, 10095])     # written
        self.assertEqual(self.set('ft_cfg.ftp_pasv_ports', ''), C.EXIT_OK, self.lines)  # empty: the default again
        self.assertEqual(self.cfg.get_ft_cfg()['ftp_pasv_ports'], [])

    def test_bad_values_refused(self):
        for bad in ('22', '10094,70000', '10094,10095,10096,10097,10098', 'x'):
            with self.subTest(bad):
                self.assertEqual(self.set('ft_cfg.ftp_pasv_ports', bad), C.EXIT_ERROR, self.lines)
        self.assertEqual(self.cfg.get_ft_cfg()['ftp_pasv_ports'], [])
        self.assertEqual(self.audit, [])

    def test_other_ft_fields_stay_refused(self):
        for path in ('ft_cfg.rx_dir', 'ft_cfg.ftp_idle_s', 'ft_cfg.ftp_pasv_ports.0'):
            with self.subTest(path):
                self.assertNotEqual(C.set_refused(path), '')
        self.assertEqual(C.CONSOLE_LOCAL_SETTABLE, frozenset(('ft_cfg.ftp_pasv_ports',)))


if __name__ == '__main__':
    unittest.main()
