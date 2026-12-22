import cli  # noqa: F401  (import order: avoids circular imports)
"""
Pipe schema (PRIO 60 S8 = P4, CORE>CONFIG-11): every default of getNew_pipe_cfg is valid in the schema,
the new fields (reinit_conn, queue_kib, line_mode), old pipe entries get the missing fields at load,
the limits are the ones of cfg/pipe_cfg, backends equal core/pipe_manager.BACKENDS, nothing is remote.
"""
import importlib.util
import unittest

from cfg import cfg_schema as S
from cfg.default_config import getNew_pipe_cfg
from cfg.pipe_cfg import BACKENDS, LIMITS, LINE_MODES
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin

KEY = '0-MD1PIP'


class PipeSchemaTest(unittest.TestCase):
    def test_new_defaults(self):
        cfg = getNew_pipe_cfg()
        self.assertEqual((cfg['pipe_be_reinit_conn'], cfg['pipe_be_queue_kib'], cfg['pipe_parm_line_mode']),
                         (False, 64, 'raw'))
        self.assertNotIn('pipe_be_address', cfg)            # no default on purpose (depends on the backend)

    def test_every_default_valid(self):
        for key, value in getNew_pipe_cfg().items():
            with self.subTest(key=key):
                self.assertIsNotNone(S.find('pipe_cfgs.%s.%s' % (KEY, key)), key)
                ok, normalized, error = S.validate('pipe_cfgs.%s.%s' % (KEY, key), value)
                self.assertTrue(ok, error)
                self.assertEqual(normalized, list(value) if isinstance(value, tuple) else value)

    def test_limits_and_choices(self):
        for key, limit in LIMITS.items():
            self.assertEqual(S.find('pipe_cfgs.%s.%s' % (KEY, key))['range'], limit)
        self.assertEqual(tuple(c for c, _ in S.find('pipe_cfgs.%s.pipe_parm_backend' % KEY)['choices']), BACKENDS)
        self.assertEqual(tuple(c for c, _ in S.find('pipe_cfgs.%s.pipe_parm_line_mode' % KEY)['choices']),
                         LINE_MODES)
        self.assertFalse(S.validate('pipe_cfgs.%s.pipe_be_queue_kib' % KEY, 2)[0])
        self.assertFalse(S.validate('pipe_cfgs.%s.pipe_be_queue_kib' % KEY, 2048)[0])
        self.assertFalse(S.validate('pipe_cfgs.%s.pipe_parm_backend' % KEY, 'process')[0])
        self.assertFalse(S.validate('pipe_cfgs.%s.pipe_parm_MaxFrame' % KEY, 8)[0])

    @unittest.skipIf(importlib.util.find_spec('core.pipe_manager') is None, 'core/pipe_manager.py not merged yet')
    def test_backends_same_as_core(self):
        from core.pipe_manager import BACKENDS as CORE_BACKENDS
        self.assertEqual(set(BACKENDS), set(CORE_BACKENDS))

    def test_s9_rx_limit_and_local_call(self):
        from cfg.schema import LOCAL_FIELDS
        self.assertEqual(getNew_pipe_cfg()['pipe_parm_rx_max_kib'], 10240)
        self.assertEqual(LIMITS['pipe_parm_rx_max_kib'], (1, 1048576))
        self.assertLessEqual({'pipe_parm_own_call', 'pipe_parm_rx_max_kib', 'pipe_parm_pipe_tx',
                              'pipe_parm_pipe_rx'}, LOCAL_FIELDS['pipe_cfgs'])

    def test_nothing_remote(self):
        for entry in S.SCHEMA:
            if entry['path'].startswith('pipe_cfgs.'):
                self.assertFalse(entry['remote'], entry['path'])


class OldPipeEntriesTest(TmpDataDirMixin, unittest.TestCase):
    def test_missing_fields_filled_at_load(self):
        cfg = Main_CFG()
        old = getNew_pipe_cfg()
        for key in ('pipe_be_reinit_conn', 'pipe_be_queue_kib', 'pipe_parm_line_mode'):
            del old[key]
        old.update(pipe_parm_own_call='MD1PIP', pipe_parm_pipe_tx='keep.txt', pipe_be_address=['localhost', 10093])
        cfg._config['pipe_cfgs'] = {KEY: old, 'junk': 'x'}
        cfg.save_MAIN_CFG_to_file()
        got = Main_CFG()._config['pipe_cfgs']
        self.assertEqual((got[KEY]['pipe_be_reinit_conn'], got[KEY]['pipe_be_queue_kib'],
                          got[KEY]['pipe_parm_line_mode']), (False, 64, 'raw'))
        self.assertEqual((got[KEY]['pipe_parm_own_call'], got[KEY]['pipe_parm_pipe_tx']), ('MD1PIP', 'keep.txt'))
        self.assertEqual(list(got[KEY]['pipe_be_address']), ['localhost', 10093])
        self.assertEqual(got['junk'], 'x')                      # not a dict: left alone


if __name__ == '__main__':
    unittest.main()
