import cli  # noqa: F401
"""
R64 PRIO 90 (mail footer, doc/protokolle/bbs_mail_fusszeile.md 6.1), config side: the key 'pms_footer' has the
factory values of cfg/pms_footer_cfg.default_config (on, full version), an old config without it gets them, it goes
with the transfer section 'bbs', has a schema, and cfg.set (cfg_mirror) and the import store it normalized.
"""
import copy
import unittest
from unittest import mock

from cfg import cfg_mirror, cfg_transfer as T, cfg_transfer_const as TC, pms_footer_cfg as pf
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin


class TestDefaults(TmpDataDirMixin, unittest.TestCase):
    def test_factory_values(self):
        cfg = Main_CFG()
        self.assertEqual(cfg.get_default_CFG_by_key('pms_footer'), pf.default_config())
        self.assertTrue(cfg.get_default_CFG_by_key('pms_footer')['on'])
        self.assertTrue(cfg.get_default_CFG_by_key('pms_footer')['full_version'])

    def test_old_config_without_the_key_gets_them(self):
        cfg = Main_CFG()
        cfg._config.pop('pms_footer', None)
        self.assertEqual(cfg.get_CFG_by_key('pms_footer'), pf.default_config())
        self.assertIsNone(cfg.get_CFG_by_key('pms_footer_not_there'))       # counter-check: unknown keys

    def test_defaults_are_fresh_copies(self):
        cfg = Main_CFG()
        a = cfg.get_default_CFG_by_key('pms_footer')
        a['on'] = False
        self.assertTrue(cfg.get_default_CFG_by_key('pms_footer')['on'])


class TestSectionAndSchema(unittest.TestCase):
    def test_in_section_bbs(self):
        self.assertIn('pms_footer', TC.SECTIONS['bbs'])
        self.assertEqual(sum('pms_footer' in keys for keys in TC.SECTIONS.values()), 1)

    def test_schema(self):
        from cfg import cfg_schema
        paths = {e['path'] for e in cfg_schema.SCHEMA if e['path'].startswith('pms_footer.')}
        self.assertEqual(paths, {'pms_footer.' + k for k in pf.default_config()})
        self.assertFalse(any(e['remote'] for e in cfg_schema.SCHEMA if e['path'].startswith('pms_footer.')))

    def test_extra_max_equals_footer_line_max(self):
        from bbs import bbs_mail_footer
        from cfg.schema import pms_footer
        self.assertEqual(pms_footer.EXTRA_MAX, bbs_mail_footer.LINE_MAX)


class TestNormalized(TmpDataDirMixin, unittest.TestCase):
    BAD = {'on': 'yes', 'full_version': False, 'extra': 'x' * 200}

    def setUp(self):
        super().setUp()
        from cfg.log_helpers import Throttle
        # an own throttle: the shared one would hide normalize's WARNING from later tests (test_proto_bbs_mail_footer T18)
        p = mock.patch.object(pf, 'THROTTLE', Throttle())
        p.start()
        self.addCleanup(p.stop)

    def test_cfg_set_normalizes(self):
        cfg = Main_CFG()
        version = cfg.versions.get('pms_footer')
        cfg_mirror.set_area(cfg, 'pms_footer', dict(self.BAD), version)
        got = cfg.get_CFG_by_key('pms_footer')
        self.assertEqual(got, dict(pf.default_config(), full_version=False))     # 'yes' and the long line dropped
        self.assertNotEqual(got, self.BAD)                                         # counter-check

    def test_import_normalizes(self):
        cfg = Main_CFG()
        cfg.save_MAIN_CFG_to_file = lambda *a, **k: None
        doc = T.loads_export(T.dumps_export(T.build_export(cfg, sections=['bbs'])))
        doc['sections']['bbs']['pms_footer'] = copy.deepcopy(self.BAD)
        with mock.patch.object(T, 'make_backup', lambda *a, **k: ''), \
                mock.patch.object(T, '_report_import', lambda *a, **k: None):
            T.apply_import(cfg, doc, sections=['bbs'], who='UI')
        self.assertEqual(cfg.get_CFG_by_key('pms_footer'), dict(pf.default_config(), full_version=False))

    def test_export_has_it(self):
        cfg = Main_CFG()
        doc = T.build_export(cfg, sections=['bbs'])
        self.assertEqual(doc['sections']['bbs']['pms_footer'], pf.default_config())


if __name__ == '__main__':
    unittest.main()
