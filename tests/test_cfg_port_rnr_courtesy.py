import cli  # noqa: F401  (test convention: import order like PoPT)
"""
R43 RNR channel courtesy (B-0500, DEV-AX25 673c29c4): parm_rnr_courtesy makes PoPT send RNR to its peers by itself,
so an import never switches it on (the file may switch it off); the six timing/option values come with the file.
The factory values are checked once DEV-AX25's keys are on this branch.
"""
import unittest

from cfg import cfg_transfer as T
from cfg.default_config import getNew_port_cfg

FACTORY = {'parm_rnr_courtesy': False, 'parm_rnr_courtesy_hold_s': 10, 'parm_rnr_courtesy_max_s': 120,
           'parm_rnr_courtesy_rr_min_s': 10, 'parm_rnr_courtesy_active_s': 30, 'parm_rnr_courtesy_ui': False,
           'parm_rnr_courtesy_own': False}


class RnrCourtesyImport(unittest.TestCase):

    def test_never_switched_on(self):
        self.assertIn(('*', 'parm_rnr_courtesy'), T.IMPORT_NEVER_SWITCHED_ON['port_cfgs'])
        old = {0: {'parm_rnr_courtesy': True}, 1: {'parm_rnr_courtesy': False}}
        new = {0: {'parm_rnr_courtesy': True, 'parm_rnr_courtesy_max_s': 60},
               1: {'parm_rnr_courtesy': True, 'parm_rnr_courtesy_max_s': 60},
               2: {'parm_rnr_courtesy': True}}
        for path in T.IMPORT_NEVER_SWITCHED_ON['port_cfgs']:
            T._never_switched_on(old, new, path)
        self.assertEqual({k: v['parm_rnr_courtesy'] for k, v in new.items()}, {0: True, 1: False, 2: False})
        self.assertEqual(new[1]['parm_rnr_courtesy_max_s'], 60)          # timing comes with the file
        new = {0: {'parm_rnr_courtesy': False}}                          # the file may switch it off
        for path in T.IMPORT_NEVER_SWITCHED_ON['port_cfgs']:
            T._never_switched_on(old, new, path)
        self.assertIs(new[0]['parm_rnr_courtesy'], False)

    def test_factory_values(self):
        cfg = getNew_port_cfg()
        if 'parm_rnr_courtesy' not in cfg:
            self.skipTest('R43 courtesy keys not on this branch yet')
        self.assertEqual({k: cfg[k] for k in FACTORY}, FACTORY)


if __name__ == '__main__':
    unittest.main()
