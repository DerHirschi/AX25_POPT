import cli  # noqa: F401  (import order: avoids circular imports)
"""
Old configs hunt (KOORDINATION>CONFIG-37), finding 4: forward partners of an older config never got the keys of
newer versions (conn_window, fwd_bl_group, ...): merge_defaults fills only the top level of bbs_main. Now every
partner record gets the missing factory values, values of a wrong type as for ports, runtime keys of the BBS stay;
an entry that is no record is left out with a WARNING.
"""
import os
import pickle
import unittest

from cfg.constant import CFG_MAIN_data_file
from cfg.default_config import getNew_BBS_FWD_cfg
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin

MAIN_FILE = os.path.join('data', CFG_MAIN_data_file)


class Partners(TmpDataDirMixin, unittest.TestCase):

    def _load(self, partners):
        with open(MAIN_FILE, 'wb') as file:
            pickle.dump({'bbs_main': {'user': 'MD1BBS', 'fwd_bbs_cfg': partners}}, file, 2)
        return Main_CFG()

    def test_old_partner_gets_new_keys(self):
        old = {'dest_call': 'MD2BBS', 'port_id': 1, 'regio': '#HH.DEU.EU', 'l4_hint_sent': True}
        got = self._load({'MD2BBS': old}).get_BBS_cfg()['fwd_bbs_cfg']['MD2BBS']
        factory = getNew_BBS_FWD_cfg()
        for key in factory:
            self.assertIn(key, got, key)
        self.assertEqual(got['conn_window'], factory['conn_window'])
        self.assertEqual((got['port_id'], got['regio'], got['l4_hint_sent']), (1, '#HH.DEU.EU', True))

    def test_broken_partners(self):
        with self.assertLogs('PoPT', level='WARNING') as logs:
            cfg = self._load({'MD2BBS': None, 'MD3BBS': {'dest_call': 'MD3BBS', 'port_id': 'x', 'via_calls': 'MD9ABC'}})
        partners = cfg.get_BBS_cfg()['fwd_bbs_cfg']
        self.assertEqual(sorted(partners), ['MD3BBS'])
        self.assertEqual((partners['MD3BBS']['port_id'], partners['MD3BBS']['via_calls']),
                         (getNew_BBS_FWD_cfg()['port_id'], ['MD9ABC']))
        self.assertIn('forward partner MD2BBS is no record', '\n'.join(logs.output))

    def test_partner_map_of_wrong_type(self):
        with self.assertLogs('PoPT', level='WARNING'):
            cfg = self._load(['MD2BBS'])
        self.assertEqual(cfg.get_BBS_cfg()['fwd_bbs_cfg'], {})


if __name__ == '__main__':
    unittest.main()
