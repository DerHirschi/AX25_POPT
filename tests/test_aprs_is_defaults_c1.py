import cli  # noqa: F401  (import order: avoids circular imports)
"""
C1 (LUECKEN_AUDIT_GESAMT, user decision N8/1, N8/6, N8/7): APRS-IS from the factory without a server and with the
filter m/50 (50 km around the own position) instead of a preset server and a worldwide filter; a stored
configuration keeps its values (old configs of tests/old_cfg). Weather reports over APRS-IS are kept only up to
WX_IS_MAX_KM (200 km), from radio all of them; an unknown distance (no own position) is kept.
"""
import os
import pickle
import shutil
import unittest
from unittest import mock

from ax25aprs.aprs_constant import APRS_INET_PORT_ID
from ax25aprs.aprs_limits_constant import WX_IS_MAX_KM
from ax25aprs import aprs_wx
from cfg.default_config import getNew_APRS_ais_cfg
from cfg_tmpdir import TmpDataDirMixin

OLD = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'old_cfg')


class Factory(unittest.TestCase):
    def test_no_server_narrow_filter(self):
        cfg = getNew_APRS_ais_cfg()
        self.assertEqual(cfg['ais_host'][0], '')
        self.assertEqual(cfg['ais_filter'], 'm/50')
        self.assertFalse(cfg['ais_active'])
        self.assertEqual(WX_IS_MAX_KM, 200)


class StoredKept(TmpDataDirMixin, unittest.TestCase):
    def test_old_configs_keep_server_and_filter(self):
        from cfg.popt_config import Main_CFG
        for version in ('v2_114_33', 'v2_122_4', 'v2_127_11'):
            with self.subTest(version=version):
                with open(os.path.join(OLD, version, 'popt_cfg.popt'), 'rb') as file:
                    stored = pickle.load(file).get('aprs_ais') or {}
                shutil.rmtree('data')
                shutil.copytree(os.path.join(OLD, version), 'data')
                with self.assertLogs('PoPT', level='INFO'):
                    got = Main_CFG().get_CFG_aprs_ais()
                for key in ('ais_host', 'ais_filter'):
                    if key in stored:
                        self.assertEqual(tuple(got[key]) if key == 'ais_host' else got[key],
                                         tuple(stored[key]) if key == 'ais_host' else stored[key], key)


class WxDistance(unittest.TestCase):
    def wx(self, port, distance):
        return {'weather': {'temperature': 1}, 'from': 'MD2WX', 'port_id': port, 'distance': distance,
                'raw': '', 'rx_time': None}

    def test_rule(self):
        self.assertTrue(aprs_wx.wx_too_far(self.wx(APRS_INET_PORT_ID, 201.0)))
        self.assertFalse(aprs_wx.wx_too_far(self.wx(APRS_INET_PORT_ID, 200.0)))
        self.assertFalse(aprs_wx.wx_too_far(self.wx(APRS_INET_PORT_ID, -1)))      # no own position: kept
        self.assertFalse(aprs_wx.wx_too_far(self.wx('0', 5000.0)))                # radio: all of them
        self.assertFalse(aprs_wx.wx_too_far(self.wx(APRS_INET_PORT_ID, 'x')))

    def test_far_is_report_not_stored(self):
        wx = aprs_wx.APRSwx.__new__(aprs_wx.APRSwx)
        db, udb = mock.Mock(), mock.Mock()
        wx._get_db, wx._get_userDB = (lambda: db), (lambda: udb)
        wx._wx_update_tr, wx._wx_update_n = False, 0
        self.assertTrue(wx.aprs_wx_msg_rx(self.wx(APRS_INET_PORT_ID, 900.0)))
        db.aprsWX_insert_data.assert_not_called()
        self.assertTrue(wx.aprs_wx_msg_rx(self.wx(APRS_INET_PORT_ID, 90.0)))
        db.aprsWX_insert_data.assert_called_once()


if __name__ == '__main__':
    unittest.main()
