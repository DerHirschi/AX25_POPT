"""E13.102 (pipe.md 2/3.1): cfg.set on pipe_cfgs stored values outside the limits (PacLen 300, MaxFrame 20, PID
256, queue 1025 KiB ...), the run time only clamped them. Every way that stores a pipe checks them now: cfg.set /
cfg.patch / cfg.set_many, Main_CFG.set_CFG_by_key (--set-cfg, PRP SET_CONFIG, import), Main_CFG.set_pipe_CFG and
validate (pipe.save / pipe.attach); the station settings clamp before they store. Each case with its counter-check.
Calls MD<n>xxx; no network.
"""
import logging
import unittest
from unittest import mock

import cli  # noqa: F401  (import order of PoPT)
from cfg.cfg_mirror import StaleVersion  # noqa: F401  (import order: cfg before core)
from cfg.pipe_cfg import LIMITS, C_TEXT_MAX, limit_problems, within_pipe_limits
from cfg.popt_config import Main_CFG
from core import pipe_model
from core.pipe import paths as P
from test_pipe_path_new_core264 import KEY, _Dirs, pipe

# what DEV-Testwache stored (E13.102) - each one outside its limit
BAD = (('pipe_parm_PacLen', 257), ('pipe_parm_PacLen', -1), ('pipe_parm_PacLen', 300), ('pipe_parm_MaxFrame', 8),
       ('pipe_parm_MaxFrame', 20), ('pipe_parm_pid', 256), ('pipe_parm_MaxPacDelay', 0),
       ('pipe_parm_MaxPacDelay', 3601), ('pipe_parm_pipe_loop_timer', 0), ('pipe_be_queue_kib', 1),
       ('pipe_be_queue_kib', 3), ('pipe_be_queue_kib', 1025), ('pipe_parm_rx_max_kib', 0),
       ('pipe_parm_PacLen', True), ('pipe_parm_PacLen', '128'), ('pipe_parm_PacLen', 12.5))


class LimitRuleTest(unittest.TestCase):
    def test_defaults_and_edges_pass(self):
        self.assertEqual(limit_problems(pipe(tx='tx.txt')), [])
        for key, (low, high) in LIMITS.items():
            for value in (low, high):
                with self.subTest(key=key, value=value):
                    self.assertEqual(limit_problems({key: value}), [])
        self.assertEqual(limit_problems({}), [])                  # a field left out takes its default
        self.assertEqual(limit_problems(None), [])

    def test_outside_refused(self):
        for key, value in BAD:
            with self.subTest(key=key, value=value):
                self.assertEqual([f for f, _r in limit_problems({key: value})], [key])
        self.assertEqual([f for f, _r in limit_problems({'pipe_parm_c_text': 'x' * (C_TEXT_MAX + 1)})],
                         ['pipe_parm_c_text'])
        self.assertEqual(limit_problems({'pipe_parm_c_text': 'x' * C_TEXT_MAX}), [])

    def test_validate_names_the_field(self):
        errs = pipe_model.validate(pipe(tx='tx.txt', pipe_parm_PacLen=300))
        self.assertEqual(errs, [('pipe_parm_PacLen', 'pipe_err_value', ('pipe_parm_PacLen',))])
        self.assertEqual(pipe_model.validate(pipe(tx='tx.txt')), [])

    def test_area_refusal(self):
        reason = P.area_refusal({KEY: pipe(tx='tx.txt', pipe_parm_MaxFrame=20)})
        self.assertIn(KEY, reason)
        self.assertIn('pipe_parm_MaxFrame', reason)
        self.assertEqual(P.area_refusal({KEY: pipe(tx='tx.txt')}), '')
        with mock.patch('cfg.pipe_cfg.limit_problems', side_effect=RuntimeError('x')):
            self.assertTrue(P.area_refusal({KEY: pipe(tx='tx.txt')}))      # fail closed

    def test_station_settings_clamp(self):
        cfg = pipe(tx='tx.txt', pipe_parm_PacLen=300, pipe_parm_MaxFrame=0, pipe_parm_MaxPacDelay=0,
                   pipe_parm_pipe_loop_timer=99999, pipe_parm_pid='x', pipe_parm_c_text='y' * 5000)
        within_pipe_limits(cfg)
        self.assertEqual((cfg['pipe_parm_PacLen'], cfg['pipe_parm_MaxFrame'], cfg['pipe_parm_MaxPacDelay'],
                          cfg['pipe_parm_pipe_loop_timer'], cfg['pipe_parm_pid'], len(cfg['pipe_parm_c_text'])),
                         (256, 0, 1, 3600, 0xf0, C_TEXT_MAX))
        self.assertEqual(limit_problems(cfg), [])


class StoreWaysTest(_Dirs):
    def setUp(self):
        super().setUp()
        self.cfg = Main_CFG()
        self.cfg._config['pipe_cfgs'][KEY] = pipe(tx='tx.txt')

    def stored(self, field):
        return self.cfg.get_pipe_CFG()[KEY][field]

    def test_set_pipe_cfg(self):
        with self.assertLogs('PoPT', logging.WARNING):
            self.assertFalse(self.cfg.set_pipe_CFG(pipe(tx='tx.txt', pipe_parm_pid=256)))
        self.assertEqual(self.stored('pipe_parm_pid'), 0xf0)
        self.assertTrue(self.cfg.set_pipe_CFG(pipe(tx='tx.txt', pipe_parm_pid=255)))      # counter-check
        self.assertEqual(self.stored('pipe_parm_pid'), 255)

    def test_set_cfg_by_key(self):
        with self.assertRaises(ValueError) as ctx:
            self.cfg.set_CFG_by_key('pipe_cfgs', {KEY: pipe(tx='tx.txt', pipe_be_queue_kib=1025)})
        self.assertIn('pipe_be_queue_kib', str(ctx.exception))
        self.assertEqual(self.stored('pipe_be_queue_kib'), 64)
        self.cfg.set_CFG_by_key('pipe_cfgs', {KEY: pipe(tx='tx.txt', pipe_be_queue_kib=1024)})
        self.assertEqual(self.stored('pipe_be_queue_kib'), 1024)

    def test_cfg_set(self):
        from core.ui_port import cfg_port
        from core.ui_port.commands import JobFailed
        core = mock.Mock()
        with mock.patch.object(cfg_port, '_cfg', lambda: self.cfg):
            for key, value in BAD[:6]:
                with self.subTest(key=key, value=value):
                    version, area = self.cfg.get_area('pipe_cfgs')
                    area[KEY][key] = value
                    with self.assertRaises(JobFailed):
                        cfg_port._cfg_set(core, 'pipe_cfgs', area, version)
            self.assertEqual(self.stored('pipe_parm_PacLen'), 128)
            version, area = self.cfg.get_area('pipe_cfgs')
            area[KEY]['pipe_parm_PacLen'] = 256                         # counter-check: the limit itself
            cfg_port._cfg_set(core, 'pipe_cfgs', area, version)
            self.assertEqual(self.stored('pipe_parm_PacLen'), 256)


if __name__ == '__main__':
    unittest.main()
