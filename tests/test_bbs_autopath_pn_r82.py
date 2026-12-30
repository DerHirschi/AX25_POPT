""" PRIO 185 G (plan BBS G, spec bbs_forward 3.16.1): AutoPath takes the ways a PN came over (fwdPaths.lastPN, DEV-DB
f0614bbc2) within pn_auto_path_days (G-F1, 90); without such a way all learned ways as before (G-F2); the switch
pn_auto_path_pn_only off: all ways. Real memory DB, invented calls only. """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import logging
import unittest
from datetime import datetime, timedelta
from unittest.mock import MagicMock

from db_fixtures import make_memory_db
from bbs.bbs_main import BBS
from bbs import bbs_cfg_check as cc

DEST = 'MD5DST'
# 2 hops over partner MD2AAA (learned from bulletins), 3 hops over partner MD3BBB (learned from a PN)
WAY_BL = [('MD2AAA.#TST.DEU.EU', None), ('MD5DST.#TST.DEU.EU', None)]
WAY_PN = [('MD3BBB.#TST.DEU.EU', None), ('MD4MID.#TST.DEU.EU', None), ('MD5DST.#TST.DEU.EU', None)]


def at(way, days_ago):
    return [(way[0][0], (datetime.now() - timedelta(days=days_ago)).timestamp())] + list(way[1:])


class TestAutoPathPn(unittest.TestCase):
    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        self.db = make_memory_db(with_data=False)
        self.bbs = BBS.__new__(BBS)
        self.bbs._logTag = 'T '
        self.bbs._db = self.db
        self.bbs._pms_cfg = {}
        self.bbs._fwd_cfg = {'MD2AAA': {'pn_fwd_auto_path': True}, 'MD3BBB': {'pn_fwd_auto_path': True}}

    def both(self):
        return (self.bbs._find_lowHop_PN_route(DEST), self.bbs._find_most_current_PN_route(DEST))

    def test_pn_way_wins_over_a_shorter_bulletin_way(self):
        self.db._fwd_paths_insert(at(WAY_BL, 1), 'B')           # shorter and newer, but only bulletins
        self.db._fwd_paths_insert(at(WAY_PN, 5), 'P')
        self.assertEqual(self.both(), ('MD3BBB', 'MD3BBB'))

    def test_switch_off_all_ways_as_before(self):
        self.db._fwd_paths_insert(at(WAY_BL, 1), 'B')
        self.db._fwd_paths_insert(at(WAY_PN, 5), 'P')
        self.bbs._pms_cfg['pn_auto_path_pn_only'] = False
        self.assertEqual(self.both(), ('MD2AAA', 'MD2AAA'))

    def test_no_pn_way_falls_back_to_all(self):
        self.db._fwd_paths_insert(at(WAY_BL, 1), 'B')
        self.assertEqual(self.both(), ('MD2AAA', 'MD2AAA'))

    def test_old_pn_way_does_not_count(self):
        self.db._fwd_paths_insert(at(WAY_BL, 1), 'B')
        self.db._fwd_paths_insert(at(WAY_PN, 120), 'P')         # older than 90 days: fallback to all ways
        self.assertEqual(self.both(), ('MD2AAA', 'MD2AAA'))
        self.bbs._pms_cfg['pn_auto_path_days'] = 200
        self.assertEqual(self.both(), ('MD3BBB', 'MD3BBB'))

    def test_odd_days_value_takes_the_default(self):
        self.db._fwd_paths_insert(at(WAY_BL, 1), 'B')
        self.db._fwd_paths_insert(at(WAY_PN, 60), 'P')
        for bad in ('x', None, True, 0, -5):
            self.bbs._pms_cfg['pn_auto_path_days'] = bad
            with self.subTest(bad=bad):
                self.assertIn(self.bbs._find_lowHop_PN_route(DEST), ('MD3BBB',))

    def test_db_without_pn_since(self):
        old = MagicMock()
        old.bbs_get_fwdPaths_lowHop.side_effect = lambda dest, **kw: (
            (_ for _ in ()).throw(TypeError('pn_since')) if kw else [('MD2AAA', 2, 'MD2AAA>MD5DST')])
        self.bbs._db = old
        self.assertEqual(self.bbs._find_lowHop_PN_route(DEST), 'MD2AAA')

    def test_new_config_and_check(self):
        from cfg.default_config import getNew_BBS_cfg
        from bbs.bbs_cfg_compat import factory_new_install, new_key
        self.assertNotIn('pn_auto_path_days', getNew_BBS_cfg())             # K1: listed in NEW_KEYS only
        cfg = factory_new_install(getNew_BBS_cfg())
        self.assertIs(cfg['pn_auto_path_pn_only'], True)
        self.assertEqual(cfg['pn_auto_path_days'], 90)
        self.assertEqual((new_key({}, 'pn_auto_path_pn_only'), new_key({}, 'pn_auto_path_days')), (True, 90))
        for bad in (0, 3651, '90', True):
            errors, _w = cc.check_general(dict(cfg, pn_auto_path_days=bad))
            with self.subTest(bad=bad):
                self.assertIn('pn_auto_path_days', [e[0] for e in errors])
        errors, _w = cc.check_general(dict(cfg, pn_auto_path_pn_only='yes'))
        self.assertIn('pn_auto_path_pn_only', [e[0] for e in errors])
        errors, _w = cc.check_general(cfg)
        self.assertFalse([e for e in errors if e[0].startswith('pn_auto_path')])


if __name__ == '__main__':
    unittest.main()
