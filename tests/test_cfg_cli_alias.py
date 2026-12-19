import cli  # noqa: F401  (import order: avoids circular imports)
"""
DEV-CLI CLI-22 (released KOORDINATION>CONFIG-20): CLI command aliases in the main config,
key 'cli_alias' = {CLI type: {ALIAS: command line}}. Normalization belongs to cli/cli_alias.py
(DEV-CLI); without that module the stored aliases are kept as they are.
"""
import builtins
import unittest
from unittest.mock import patch

from cfg import cfg_transfer
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin

ALIASES = {'NODE': {'BBS': 'C MD2BOX'}}


def without_cli_alias():
    real_import = builtins.__import__

    def fake(name, *args, **kwargs):
        if name == 'cli.cli_alias':
            raise ImportError(name)
        return real_import(name, *args, **kwargs)
    return patch.object(builtins, '__import__', fake)


class CliAliasCfgTest(TmpDataDirMixin, unittest.TestCase):
    def test_default_empty_and_old_config_gets_key(self):
        cfg = Main_CFG()
        self.assertEqual(cfg.get_cli_alias_cfg(), {})
        self.assertIn('cli_alias', cfg._default_cfg_tab)

    def test_set_get_save_load(self):
        cfg = Main_CFG()
        cfg.set_cli_alias_cfg(ALIASES)
        self.assertEqual(cfg.get_cli_alias_cfg(), ALIASES)
        cfg.save_MAIN_CFG_to_file()
        self.assertEqual(Main_CFG().get_cli_alias_cfg(), ALIASES)

    def test_getter_returns_copy(self):
        cfg = Main_CFG()
        cfg.set_cli_alias_cfg(ALIASES)
        got = cfg.get_cli_alias_cfg()
        got['NODE']['X'] = 'C MD3XYZ'
        self.assertEqual(cfg.get_cli_alias_cfg(), ALIASES)

    def test_setter_copies(self):
        cfg = Main_CFG()
        mine = {'NODE': {'BBS': 'C MD2BOX'}}
        cfg.set_cli_alias_cfg(mine)
        mine['NODE']['BBS'] = 'changed'
        self.assertEqual(cfg.get_cli_alias_cfg(), ALIASES)

    def test_without_cli_module_values_kept(self):
        cfg = Main_CFG()
        with without_cli_alias():
            cfg.set_cli_alias_cfg({'NODE': {'BBS': 'C MD2BOX'}, 'BAD': 'no dict'})
            self.assertEqual(cfg.get_cli_alias_cfg(), ALIASES)

    def test_export_section_general(self):
        self.assertIn('cli_alias', cfg_transfer.SECTIONS['general'])

    def test_import_merges_per_alias(self):
        cfg = Main_CFG()
        cfg.set_cli_alias_cfg({'NODE': {'BBS': 'C MD2BOX', 'DX': 'C MD4DX'}})
        doc = cfg_transfer.build_export(cfg, ['general'])
        doc_cfg = doc['sections']['general']['cli_alias']
        doc_cfg['NODE'] = {'BBS': 'C MD5NEW'}
        cfg_transfer.apply_import(cfg, doc, sections=['general'], backup=False)
        self.assertEqual(cfg.get_cli_alias_cfg(), {'NODE': {'BBS': 'C MD5NEW', 'DX': 'C MD4DX'}})


if __name__ == '__main__':
    unittest.main()
