import cli  # noqa: F401
"""
R61 (KOORDINATION>CONFIG-100): the settings pages read pure modules instead of the runtime:
station types (cfg.constant.CLI_NAMES), converse host limits (cfg.converse_const), pipe rules
(core.pipe_model) and station text rules (cli.station_text_rules). The old names stay, same objects.
"""
import os
import sys
import unittest
from datetime import datetime

sys.path.insert(0, os.path.dirname(__file__))
from log_assert import assert_no_logs                    # noqa: E402
import test_import_allowed_pure as P                     # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))


class TestPureParts(unittest.TestCase):
    def test_cli_names_are_the_cli_table(self):
        from cfg.constant import CLI_NAMES
        from cli import CLI_OPT
        self.assertEqual(CLI_NAMES, tuple(CLI_OPT))      # the real table, same order
        self.assertEqual(len(set(CLI_NAMES)), len(CLI_NAMES))

    def test_host_limits_same_object(self):
        from cfg.converse_const import HOST_LIMITS
        from converse import hostcmds
        self.assertIs(hostcmds.HOST_LIMITS, HOST_LIMITS)
        self.assertIn('links_max', HOST_LIMITS)

    def test_pipe_names_stay(self):
        from core import pipe_manager, pipe_model, pipe_ui_port
        for name in ('cfg_key', 'kind_of'):
            self.assertIs(getattr(pipe_manager, name), getattr(pipe_model, name))
        self.assertIs(pipe_manager.PipeManager.validate, pipe_model.validate)
        self.assertIs(pipe_manager.PipeManager.warnings, pipe_model.warnings)
        self.assertIs(pipe_ui_port.problems_of, pipe_model.problems_of)
        self.assertEqual(pipe_ui_port.PROBLEMS_PREFIX, pipe_model.PROBLEMS_PREFIX)

    def test_pipe_rules_work(self):
        from core import pipe_model as M
        with assert_no_logs(self):
            good = {'pipe_parm_own_call': 'MD1ABC', 'pipe_parm_address_str': 'MD2XYZ', 'pipe_parm_port': 0,
                    'pipe_parm_backend': 'file', 'pipe_parm_pipe_tx': 'tx.txt'}
            self.assertEqual(M.validate(good), [])
            self.assertEqual(M.cfg_key(good), '0-MD1ABC')
            self.assertEqual(M.kind_of(good), 'temp')
            bad = dict(good, pipe_parm_own_call='no call!', pipe_parm_port=99)          # counter-check
            self.assertEqual({k for _f, k, _a in M.validate(bad)}, {'pipe_err_call', 'pipe_err_port'})
            client = dict(good, pipe_parm_backend='tcp-client', pipe_be_address=('127.0.0.1', 10093))
            self.assertEqual(M.warnings(client), [('pipe_be_address', 'pipe_warn_loopback', ())])
            self.assertEqual(M.warnings(dict(client, pipe_be_address=('192.0.2.1', 10093))), [])
            text = M.PROBLEMS_PREFIX + '[["pipe_parm_port", "pipe_err_port", [99]]]'
            self.assertEqual(M.problems_of(text), [('pipe_parm_port', 'pipe_err_port', (99,))])
            self.assertIsNone(M.problems_of('other error'))

    def test_station_text_rules(self):
        from cli import station_text_rules as R
        from cli import station_texts as S
        for name in ('file_name', 'variant_order', 'in_window', 'ctext_off', 'is_link_partner', 'NORMAL'):
            self.assertIs(getattr(S, name), getattr(R, name))
        cfg = {'variants': ['dx'], 'kinds': ['ctx']}
        texts = {'MD1ABC.ctx': 'normal', 'MD1ABC.dx.ctx': 'dx text'}
        now = datetime(2026, 1, 5, 12, 0)
        self.assertTrue(S.set_active_variant('MD1ABC', 'dx'))
        self.addCleanup(S.set_active_variant, 'MD1ABC', '')
        # the runtime wrapper sees the active state, the pure rule only the state it gets
        self.assertEqual(S.choice(cfg, 'MD1ABC', 'ctx', now=now), 'state:dx')
        self.assertEqual(R.choice(cfg, 'MD1ABC', 'ctx', now=now), 'normal')
        self.assertEqual(S.pick_text(cfg, 'MD1ABC', 'ctx', texts.get, now=now), 'dx text')
        self.assertEqual(R.pick_text(cfg, 'MD1ABC', 'ctx', texts.get, now=now), 'normal')
        self.assertEqual(R.pick_text(cfg, 'MD1ABC', 'ctx', texts.get, now=now, state_variant='dx'), 'dx text')
        self.assertEqual(S.choice(cfg, 'MD1ABC', 'ctx', now=now, state_variant=''), 'normal')

    def test_modules_pure(self):
        for module in ('cfg.converse_const', 'core.pipe_model', 'cli.station_text_rules'):
            with self.subTest(module):
                self.assertEqual(P.violations(module, ROOT), [])
        self.assertNotEqual(P.violations('converse', ROOT), [])          # counter-check: the package loads the engine


if __name__ == '__main__':
    unittest.main()
