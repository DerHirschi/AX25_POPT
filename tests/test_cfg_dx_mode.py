import cli  # noqa: F401  (import order: avoids circular imports)
"""
DX mode settings (PRIO 53, cfg/dx_mode_cfg.py, B-0403): defaults equal core/dx_mode.DX_DEFAULTS of DEV-Core,
normalizing, Main_CFG getter/setter and old configs, schema (local only) and the import rule (a foreign export
never switches the automatic start on).
"""
import importlib.util
import os
import tempfile
import unittest

from cfg import cfg_schema as S, cfg_transfer as T
from cfg.dx_mode_cfg import LIMITS, PORT_PARAM_LIMITS, SWITCHES, getNew_dx_mode_cfg, normalize_dx_mode_cfg
from cfg.popt_config import Main_CFG
from cfg.schema import LOCAL_ONLY_SECTIONS
from cfg_tmpdir import TmpDataDirMixin

DEFAULTS = {'ports': [], 'auto_on_dx_alarm': False, 'auto_reasons': ['dx'], 'tail_min': 10, 'max_min': 120,
            'beacons_off': True, 'bbs_fwd_off': True, 'nodes_factor': 2, 'ft_pause': True, 'text_variant': 'dx', 'port_params': {}}


class NormalizeTest(unittest.TestCase):
    def test_defaults(self):
        self.assertEqual(getNew_dx_mode_cfg(), DEFAULTS)
        self.assertEqual(normalize_dx_mode_cfg(None), DEFAULTS)
        self.assertEqual(normalize_dx_mode_cfg({}), DEFAULTS)

    @unittest.skipIf(importlib.util.find_spec('core.dx_mode') is None, 'core/dx_mode.py not merged yet')
    def test_same_as_core(self):
        from core.dx_mode import DX_DEFAULTS
        self.assertEqual(getNew_dx_mode_cfg(), DX_DEFAULTS)

    def test_port_limits_same_as_ax25(self):
        from ax25.ax25_l3.eax_config import EAX_LIMITS
        from ax25.ax25_ports.port_limits import PORT_LIMITS
        self.assertEqual(PORT_PARAM_LIMITS, {'paclen': tuple(PORT_LIMITS['parm_PacLen']),
                                             'maxframe': tuple(PORT_LIMITS['parm_MaxFrame']),
                                             'eax_maxframe': tuple(EAX_LIMITS['parm_eax_maxframe'][1:])})

    def test_config_imports_alone(self):
        # cfg.popt_config must import without the ax25 package being loaded first (no circular import)
        import subprocess
        import sys
        repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        out = subprocess.run([sys.executable, '-c', 'import cfg.dx_mode_cfg, sys; '
                              'print(any(m.startswith("ax25") for m in sys.modules))'],
                             capture_output=True, text=True, timeout=60, cwd=repo,
                             env=dict(os.environ, PYTHONDONTWRITEBYTECODE='1'))
        self.assertEqual(out.returncode, 0, out.stderr[-1500:])
        self.assertEqual(out.stdout.strip(), 'False')

    def test_wrong_type_gives_default(self):
        got = normalize_dx_mode_cfg({'auto_on_dx_alarm': 1, 'beacons_off': 'no', 'tail_min': '5', 'max_min': 1.5,
                                     'nodes_factor': True, 'ports': 'all', 'text_variant': 'DX!',
                                     'port_params': 'x', 'junk': 1})
        self.assertEqual(got, DEFAULTS)

    def test_clamped(self):
        got = normalize_dx_mode_cfg({'tail_min': -1, 'max_min': 9999, 'nodes_factor': 9})
        self.assertEqual((got['tail_min'], got['max_min'], got['nodes_factor']), (0, 480, 4))
        self.assertEqual(normalize_dx_mode_cfg({'nodes_factor': 0})['nodes_factor'], 1)    # 0 is normal at NetRom

    def test_ports(self):
        self.assertEqual(normalize_dx_mode_cfg({'ports': [3, '1', 3, -1, 999, None, True]})['ports'], [1, 3])
        self.assertEqual(normalize_dx_mode_cfg({'ports': []})['ports'], [])

    def test_text_variant(self):
        self.assertEqual(normalize_dx_mode_cfg({'text_variant': ''})['text_variant'], '')
        self.assertEqual(normalize_dx_mode_cfg({'text_variant': 'kurz'})['text_variant'], 'kurz')
        self.assertEqual(normalize_dx_mode_cfg({'text_variant': '../x'})['text_variant'], 'dx')

    def test_port_params(self):
        got = normalize_dx_mode_cfg({'port_params': {
            0: {'paclen': 80, 'maxframe': 1, 'eax_maxframe': 1, 'other': 5},
            '2': {'paclen': 10, 'maxframe': 99},
            3: {'paclen': '80'},          # nothing valid left: port dropped
            -1: {'paclen': 80},
            4: 'x'}})['port_params']
        self.assertEqual(got, {0: {'paclen': 80, 'maxframe': 1, 'eax_maxframe': 1},
                               2: {'paclen': PORT_PARAM_LIMITS['paclen'][0],
                                   'maxframe': PORT_PARAM_LIMITS['maxframe'][1]}})

    def test_copy(self):
        raw = {'ports': [1], 'port_params': {1: {'paclen': 80}}}
        got = normalize_dx_mode_cfg(raw)
        got['ports'].append(2)
        got['port_params'][1]['paclen'] = 30
        self.assertEqual(raw, {'ports': [1], 'port_params': {1: {'paclen': 80}}})


class MainCfgTest(TmpDataDirMixin, unittest.TestCase):
    def test_getter_setter(self):
        cfg = Main_CFG()
        self.assertEqual(cfg.get_dx_mode_cfg(), DEFAULTS)
        cfg.set_dx_mode_cfg({'ports': [2], 'max_min': 60, 'port_params': {2: {'paclen': 80}}})
        got = cfg.get_dx_mode_cfg()
        self.assertEqual((got['ports'], got['max_min'], got['port_params']), ([2], 60, {2: {'paclen': 80}}))
        got['ports'].append(5)                      # a copy
        self.assertEqual(cfg.get_dx_mode_cfg()['ports'], [2])
        cfg.save_MAIN_CFG_to_file()
        again = Main_CFG()
        self.assertEqual(again.get_dx_mode_cfg()['port_params'], {2: {'paclen': 80}})
        self.assertEqual(again.get_CFG_by_key('dx_mode_cfg')['max_min'], 60)     # what core/dx_mode reads

    def test_old_config_without_key(self):
        cfg = Main_CFG()
        del cfg._config['dx_mode_cfg']
        cfg.save_MAIN_CFG_to_file()
        self.assertEqual(Main_CFG()._config['dx_mode_cfg'], DEFAULTS)          # filled at load


class SchemaTest(unittest.TestCase):
    def test_local_only(self):
        self.assertIn('dx_mode_cfg', LOCAL_ONLY_SECTIONS)
        paths = [e['path'] for e in S.SCHEMA if e['path'].startswith('dx_mode_cfg.')]
        self.assertFalse(any(S.remote_writable(p.replace('*', '0')) for p in paths))

    def test_entries(self):
        tops = {e['path'].split('.')[1] for e in S.SCHEMA if e['path'].startswith('dx_mode_cfg.')}
        self.assertEqual(tops, set(DEFAULTS))
        for key in SWITCHES:
            self.assertEqual(S.find('dx_mode_cfg.' + key)['type'], 'bool')
        for key, limit in LIMITS.items():
            self.assertEqual(S.find('dx_mode_cfg.' + key)['range'], limit)
        for key, limit in PORT_PARAM_LIMITS.items():
            self.assertEqual(S.find('dx_mode_cfg.port_params.3.' + key)['range'], limit)

    def test_validate(self):
        self.assertTrue(S.validate('dx_mode_cfg.ports', [0, 1])[0])
        self.assertFalse(S.validate('dx_mode_cfg.nodes_factor', 9)[0])
        self.assertTrue(S.validate('dx_mode_cfg.port_params.1.paclen', 80)[0])


class ImportTest(TmpDataDirMixin, unittest.TestCase):
    def _doc(self, dx_cfg):
        src = Main_CFG()
        src.set_dx_mode_cfg(dx_cfg)
        return T.loads_export(T.dumps_export(T.build_export(src, sections=['general'])))

    def _import(self, doc, local_auto, mode=T.MODE_MERGE):
        with tempfile.TemporaryDirectory() as tmp:
            here = os.getcwd()
            os.chdir(tmp)
            try:
                os.makedirs(os.path.join('data', 'userdata'))
                dst = Main_CFG()
                dst.set_dx_mode_cfg({'auto_on_dx_alarm': local_auto})
                T.apply_import(dst, doc, modes={'general': mode}, sections=['general'], backup=False)
                return dst.get_dx_mode_cfg()
            finally:
                os.chdir(here)

    def test_exported(self):
        doc = self._doc({'max_min': 60})
        self.assertEqual(doc['sections']['general']['dx_mode_cfg']['max_min'], 60)

    def test_import_never_switches_auto_on(self):
        doc = self._doc({'auto_on_dx_alarm': True, 'max_min': 60})
        for mode in (T.MODE_MERGE, T.MODE_REPLACE):
            with self.subTest(mode=mode):
                got = self._import(doc, local_auto=False, mode=mode)
                self.assertFalse(got['auto_on_dx_alarm'])
                self.assertEqual(got['max_min'], 60)
        off = self._doc({'auto_on_dx_alarm': False})
        self.assertFalse(self._import(off, local_auto=True)['auto_on_dx_alarm'])     # switching off is taken


if __name__ == '__main__':
    unittest.main()
