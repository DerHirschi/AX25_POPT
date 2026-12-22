import cli  # noqa: F401  (test convention: import order like PoPT)
"""
58e FWDNEG (BBS>CONFIG-11): factory values fwdneg_accept False, fwdneg_send_path True, fwdneg_block []; an import
never switches fwdneg_accept on (switching off is taken) and keeps fwdneg_block local; fwdneg_send_path comes with
the file. Not remote (no schema entry with remote=True). Example calls MD<n>xxx.
"""
import unittest

from cfg import cfg_schema as S
from cfg import cfg_transfer as T
from cfg.default_config import getNew_BBS_cfg


class Fwdneg(unittest.TestCase):

    def test_factory_values(self):
        cfg = getNew_BBS_cfg()
        self.assertEqual((cfg['fwdneg_accept'], cfg['fwdneg_send_path'], cfg['fwdneg_block']), (False, True, []))
        self.assertIsNot(cfg['fwdneg_block'], getNew_BBS_cfg()['fwdneg_block'])

    def test_import_rules(self):
        self.assertIn(('fwdneg_accept',), T.IMPORT_NEVER_SWITCHED_ON['bbs_main'])
        self.assertIn(('fwdneg_block',), T.IMPORT_LOCAL_PATHS['bbs_main'])
        self.assertNotIn(('fwdneg_send_path',), T.IMPORT_LOCAL_PATHS['bbs_main'])
        old = {'user': 'MD1BBS', 'fwdneg_block': ['MD5BAD'], 'fwdneg_send_path': True}
        new = {'user': 'MD2BBS', 'fwdneg_block': [], 'fwdneg_send_path': False}
        kept = []
        T._keep_local_paths('bbs_main', old, new, T.IMPORT_LOCAL_PATHS['bbs_main'], kept)
        self.assertEqual((new['fwdneg_block'], new['fwdneg_send_path']), (['MD5BAD'], False))
        self.assertIn('bbs_main.fwdneg_block', kept)

    def test_not_remote(self):
        for key in ('fwdneg_accept', 'fwdneg_send_path', 'fwdneg_block'):
            self.assertFalse(S.remote_writable('bbs_main.' + key), key)


if __name__ == '__main__':
    unittest.main()
