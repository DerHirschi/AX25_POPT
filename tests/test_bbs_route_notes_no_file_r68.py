""" R68 (Testwache via KOORDINATION): the box of tests.test_bbs_pn_route (also used by the 3.16 tests) must not write
    the main config of the working folder when a PN route change is noted: BBS._save_route_notes is replaced, the
    notes stay in _pms_cfg. Invented calls only. """
import cli  # noqa: F401  (import order)
import os
import unittest
from unittest import mock

from bbs import bbs_main
from cfg.constant import CFG_data_path, CFG_MAIN_data_file
from tests.test_bbs_pn_route import box, part
from tests.test_proto_bbs_pn_direct_first_tw import lookup, msg, noted

FILE = os.path.join(CFG_data_path, CFG_MAIN_data_file)


def stat():
    try:
        st = os.stat(FILE)
        return st.st_size, st.st_mtime_ns
    except OSError:
        return None


class NoConfigFile(unittest.TestCase):
    def test_box_notes_without_writing_the_config(self):
        before = stat()
        b = box({'MD2HUB': part(pn_fwd_h_out=['DEU']), 'MD3BBS': part()}, pms={'pn_auto_path': 0})
        with mock.patch.object(bbs_main.POPT_CFG, 'set_BBS_cfg') as set_cfg, \
                mock.patch.object(bbs_main.POPT_CFG, 'request_save') as save, \
                self.assertLogs('BBS', 'WARNING'):
            for i in range(3):
                self.assertEqual(lookup(b, msg('MD3BBS.#TST.DEU.EU', bid=f'N{i}_MD5BBS')), 'MD3BBS')
        self.assertEqual(noted(b), ['MD2HUB>MD3BBS'])
        b._save_route_notes.assert_called_once()
        set_cfg.assert_not_called()
        save.assert_not_called()
        self.assertEqual(stat(), before, f'{FILE} created or changed')

    def test_the_real_save_sets_both_keys(self):
        b = box({}, pms={})
        with mock.patch.object(bbs_main.POPT_CFG, 'get_BBS_cfg', return_value={'user': 'MD1BBS'}), \
                mock.patch.object(bbs_main.POPT_CFG, 'set_BBS_cfg') as set_cfg, \
                mock.patch.object(bbs_main.POPT_CFG, 'request_save') as save:
            bbs_main.BBS._save_route_notes(b, ['MD2HUB>MD3BBS'], ['2026-12-26', 1])
        set_cfg.assert_called_once_with({'user': 'MD1BBS', 'pn_route_change_noted': ['MD2HUB>MD3BBS'],
                                         'pn_route_change_day': ['2026-12-26', 1]})
        save.assert_called_once()


if __name__ == '__main__':
    unittest.main()
