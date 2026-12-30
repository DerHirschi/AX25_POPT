"""
N21 (Luecken-Audit R82, blackbox NB12.02): a box CLI on a BBS without call or region (a station made with
--add-station ... --cli BOX before the BBS settings) answers a connect with a short note and ends the session -
no traceback in _s0 (send_sysop_msg on None) and no L4 cron error after it. Invented calls only.
"""
import cli  # noqa: F401  (import order)
import unittest
from unittest.mock import patch

from cli.cli_frontends.cliBOX import BoxCLI
from tests import test_bbs_user_login as tul
from tests.test_bbs_fwdneg_login import make_box


class Unready(unittest.TestCase):
    def setUp(self):
        p = patch.object(BoxCLI, '_is_outgoing', return_value=False)
        p.start()
        self.addCleanup(p.stop)

    def box(self, bbs_ok: bool):
        c, sent = make_box('MD5USR', 'MD5')
        bbs = c._port_handler.get_bbs.return_value
        bbs.get_pms_cfg.return_value = {'user': 'MD1BBS', 'regio': '#TST.DEU.EU', 'fwd_bbs_cfg': {}}
        c._bbs = bbs if bbs_ok else None          # __init__ sets None without call or region
        c._user_db_ent.bbs_newUser = True
        return c, sent

    def test_no_region_note_and_quit(self):
        c, _sent = self.box(False)
        out = c._s0()
        self.assertIn('BBS not set up yet', out)
        self.assertEqual(c._crone_state_index, 100)
        c._port_handler.get_bbs.return_value.send_sysop_msg.assert_not_called()

    def test_counter_a_set_up_bbs_greets(self):
        c, _sent = self.box(True)
        with patch('cfg.popt_config.POPT_CFG.get_stat_CFG_keys', return_value=['MD1NODE']), \
                patch('cli.cli_frontends.cliBOX.get_security', return_value=tul.FakeSecurity([])):
            out = c._s0()
        self.assertNotIn('BBS not set up yet', out or '')
        self.assertNotEqual(c._crone_state_index, 100)


if __name__ == '__main__':
    unittest.main()
