import cli  # noqa: F401  (import order: avoids circular imports)
"""
DEV-Direwolf S3: main key 'ext_process' (managed programs), port key parm_ext_instance,
export/import section 'extproc' (released CONFIG>DIREWOLF-1). Paths are invented.
"""
import unittest

from cfg import cfg_transfer
from cfg.default_config import getNew_port_cfg
from cfg.popt_config import Main_CFG
from cfg.string_tab_config import _DE_EN, _TR_CONFIG
from cfg_tmpdir import TmpDataDirMixin
from core.ext_process.direwolf_conf import new_gen

DW = dict(name='dw1', profile='direwolf', exe='/opt/dw/direwolf', conf='/home/md1abc/.popt/dw1.conf',
          extra_args=['-q', 'd'], kiss_port=10093, autostart=True, restart=True, ready_timeout=10.0,
          restart_backoff=[5.0, 10.0, 30.0, 60.0], restart_max=5, restart_window=600.0, stop_timeout=5.0,
          conf_mode='own', gen=new_gen(), tx_confirm=False)


class ExtProcessCfgTest(TmpDataDirMixin, unittest.TestCase):
    def test_default_empty_and_no_shared_mutable(self):
        cfg = Main_CFG()
        self.assertEqual(cfg.get_ext_process_cfg(), [])
        a = cfg.get_default_CFG_by_key('ext_process')
        a.append('x')
        self.assertEqual(cfg.get_default_CFG_by_key('ext_process'), [])

    def test_save_load(self):
        cfg = Main_CFG()
        cfg.set_ext_process_cfg([DW, dict(DW, name='dw1'), 'garbage'])
        cfg.save_MAIN_CFG_to_file()
        self.assertEqual(Main_CFG().get_ext_process_cfg(), [DW])

    def test_copy_semantics(self):
        cfg = Main_CFG()
        mine = [dict(DW)]
        cfg.set_ext_process_cfg(mine)
        mine[0]['exe'] = '/bin/sh'
        got = cfg.get_ext_process_cfg()
        got[0]['name'] = 'x'
        self.assertEqual(cfg.get_ext_process_cfg(), [DW])

    def test_port_key(self):
        self.assertEqual(getNew_port_cfg()['parm_ext_instance'], '')

    def test_export_import_roundtrip(self):
        self.assertEqual(cfg_transfer.SECTIONS['extproc'], ('ext_process',))
        self.assertIn('extproc', cfg_transfer.RESTART_SECTIONS)
        cfg = Main_CFG()
        cfg.set_ext_process_cfg([DW])
        doc = cfg_transfer.build_export(cfg, ['extproc'])
        self.assertEqual(doc['sections']['extproc']['ext_process'], [DW])
        cfg2 = Main_CFG()
        cfg2.set_ext_process_cfg([dict(DW, name='old', exe='/opt/old/direwolf')])
        cfg_transfer.apply_import(cfg2, doc, sections=['extproc'], backup=False)
        self.assertEqual([i['name'] for i in cfg2.get_ext_process_cfg()], ['old', 'dw1'])

    def test_import_merge_by_name_and_replace(self):
        cfg = Main_CFG()
        cfg.set_ext_process_cfg([DW, dict(DW, name='dw2')])
        doc = cfg_transfer.build_export(cfg, ['extproc'])
        # (kiss_port, exe, conf ... are local fields, pipe M10: never from the file; restart_max is not)
        doc['sections']['extproc']['ext_process'] = [dict(DW, restart_max=7, kiss_port=10094)]
        prev = cfg_transfer.preview_import(cfg, doc)
        self.assertTrue(prev['extproc']['restart'])
        cfg_transfer.apply_import(cfg, doc, sections=['extproc'], backup=False)
        got = cfg.get_ext_process_cfg()
        self.assertEqual([(i['name'], i['restart_max'], i['kiss_port']) for i in got],
                         [('dw1', 7, 10093), ('dw2', 5, 10093)])
        cfg_transfer.apply_import(cfg, doc, sections=['extproc'], backup=False,
                                  modes={'extproc': cfg_transfer.MODE_REPLACE})
        self.assertEqual([i['name'] for i in cfg.get_ext_process_cfg()], ['dw1'])

    def test_bool_fields_only_real_bools(self):
        # CONFIG>DIREWOLF-2 S1: the string 'False' must not become True
        cfg = Main_CFG()
        cfg.set_ext_process_cfg([dict(DW, autostart='False', restart='yes'),
                                 dict(DW, name='dw2', autostart=1, restart=False)])
        got = cfg.get_ext_process_cfg()
        self.assertEqual([(i['autostart'], i['restart']) for i in got], [(False, True), (False, False)])  # default: no autostart, restart on

    def test_tx_confirm_switch(self):
        """ R41: only a real bool switches it on. R42: a stored instance without the key (from before R41) stays
            off - only a NEW instance gets it on (direwolf.new_instance_cfg) """
        cfg = Main_CFG()
        old = {k: v for k, v in DW.items() if k != 'tx_confirm'}
        cfg.set_ext_process_cfg([dict(DW), dict(DW, name='dw2', tx_confirm='True'),
                                 dict(DW, name='dw3', tx_confirm=True), dict(old, name='dw4')])
        got = {i['name']: i['tx_confirm'] for i in cfg.get_ext_process_cfg()}
        self.assertEqual(got, {'dw1': False, 'dw2': False, 'dw3': True, 'dw4': False})

    def test_import_switches_autostart_off(self):
        # CONFIG>DIREWOLF-2 S2: imported paths are checked before anything starts
        cfg = Main_CFG()
        cfg.set_ext_process_cfg([dict(DW, name='local')])
        doc = cfg_transfer.build_export(cfg, ['extproc'])
        doc['sections']['extproc']['ext_process'] = [DW, 'garbage', dict(DW, name=5)]
        prev = cfg_transfer.preview_import(cfg, doc)
        self.assertTrue(prev['extproc']['restart'])
        result = cfg_transfer.apply_import(cfg, doc, sections=['extproc'], backup=False)
        self.assertEqual(result['review'], ['dw1'])
        got = {i['name']: i['autostart'] for i in cfg.get_ext_process_cfg()}
        self.assertEqual(got, {'local': True, 'dw1': False})
        self.assertTrue(DW['autostart'])            # the document itself is not changed
        cfg_transfer.apply_import(cfg, doc, sections=['extproc'], backup=False,
                                  modes={'extproc': cfg_transfer.MODE_REPLACE})
        self.assertEqual([(i['name'], i['autostart']) for i in cfg.get_ext_process_cfg()], [('dw1', False)])

    def test_import_other_sections_no_review(self):
        cfg = Main_CFG()
        cfg.set_ext_process_cfg([DW])
        doc = cfg_transfer.build_export(cfg, ['extproc', 'gui'])
        result = cfg_transfer.apply_import(cfg, doc, sections=['gui'], backup=False)
        self.assertEqual(result['review'], [])
        self.assertTrue(cfg.get_ext_process_cfg()[0]['autostart'])

    def test_review_text_all_languages(self):
        from cfg.string_tab_direwolf import STR_TABLE_DIREWOLF
        texts = STR_TABLE_DIREWOLF['dw_import_review']
        self.assertEqual(len(texts), 11)
        self.assertTrue(all(t.count('{}') == 1 for t in texts))

    def test_section_label_all_languages(self):
        self.assertEqual(len(_DE_EN['cfg_sec_extproc']), 2)
        self.assertEqual(len(_TR_CONFIG['cfg_sec_extproc']), 9)


if __name__ == '__main__':
    unittest.main()
