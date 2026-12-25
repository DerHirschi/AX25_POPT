"""
R62 BBS-146 (Fern-GUI S2): the BBS, message center and box mail GUIs import constants and pure helpers from
modules without runtime. The moved names stay in their old modules as the same objects (identity), and the new
modules are pure at import (probe in a fresh process, tests/import_pure_probe.py).
"""
import unittest

import bbs.bbs_cfg_check as chk
import bbs.bbs_constant as const
import bbs.bbs_fnc as fnc
import bbs.bbs_fwd_pw as fwd_pw
import bbs.bbs_fwd_w0rli as w0rli
import bbs.bbs_mail_beacon as mb
import bbs.bbs_mail_beacon_const as mbc
import bbs.bbs_passive_const as pc
import bbs.bbs_passive_fwd as pf
import bbs.bbs_path as path
import bbs.bbs_status as bs
import bbs.bbs_status_const as bsc
import core.boxmail.box_const as bxc
import core.boxmail.observer as obs
import core.boxmail.store as store
from cli.cli_main import login_pw as lp

import test_import_allowed_pure as pure

NEW_MODULES = ('bbs.bbs_path', 'bbs.bbs_status_const', 'bbs.bbs_mail_beacon_const', 'bbs.bbs_passive_const',
               'core.boxmail.box_const')


class TestOldNames(unittest.TestCase):

    def test_same_objects(self):
        pairs = [(fnc, path, n) for n in ('parse_path_line', 'parse_path_timestamp', 'parse_path_host',
                                          'parse_path_bid', 'parse_path_mid')]
        pairs += [(w0rli, const, n) for n in ('MODE_AUTO', 'MODE_FBB', 'MODE_W0RLI', 'FWD_MODES')]
        pairs += [(fwd_pw, const, 'SF_PW_TYPES'), (chk, const, 'FWD_MODES'), (chk, const, 'SF_PW_TYPES')]
        pairs += [(bs, bsc, n) for n in ('ST_IDLE', 'ST_WAIT', 'ST_OFF', 'ST_CONN', 'ST_NEGO', 'ST_SEND', 'ST_RECV',
                                         'ST_DONE', 'ST_ERROR', 'ST_BLOCKED')]
        pairs += [(mb, mbc, n) for n in ('DEFAULT_INTERVAL_MIN', 'DEFAULT_DEST', 'DEFAULT_PACLEN', 'DEFAULT_MAX_CALLS',
                                         'MIN_INTERVAL_MIN', 'DEFAULT_MAX_AGE_DAYS', 'RANGES', 'TEXT_MAX',
                                         'DEFAULT_TEMPLATE', 'base_call')]
        pairs += [(pf, pc, n) for n in ('CFG_ON', 'CFG_CALLS', 'CFG_HOLD_P', 'base_call', 'norm_calls')]
        pairs += [(store, bxc, 'MAX_MSG_BYTES'), (store, bxc, 'MAX_BOXES'), (obs, bxc, 'box_key')]
        for old, new, name in pairs:
            with self.subTest(old=old.__name__, name=name):
                self.assertIs(getattr(old, name), getattr(new, name))

    def test_sf_pw_types_match_the_login_types(self):
        self.assertEqual(const.SF_PW_TYPES, (lp.PW_TYPE_OFF, lp.PW_TYPE_BAYCOM, lp.PW_TYPE_MD5))

    def test_path_logger_is_the_popt_logger(self):
        from cfg.logger_config import logger
        self.assertIs(path.logger, logger)


class TestNewModulesPure(unittest.TestCase):

    def test_pure_at_import(self):
        for module in NEW_MODULES:
            with self.subTest(module=module):
                self.assertEqual(pure.violations(module), [])

    def test_counter_probe(self):
        # the modules they were taken from load the runtime: the probe sees it
        for module in ('bbs.bbs_fnc', 'bbs.bbs_passive_fwd', 'bbs.bbs_status'):
            with self.subTest(module=module):
                self.assertNotEqual(pure.violations(module), [])


if __name__ == '__main__':
    unittest.main()
