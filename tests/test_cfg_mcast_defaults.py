import cli  # noqa: F401  (import order: avoids circular imports)
"""
New MCast keys of DEV-Multicast (MULTICAST>CONFIG-2/-3) have defaults, so old configs get them
on load and the channel migration (_update_old_MCast_ch_cfgs keeps only default keys) does not
drop them.
"""
import unittest

from cfg.default_config import getNew_mcast_cfg, getNew_mcast_channel_cfg
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin


class McastDefaultsTest(TmpDataDirMixin, unittest.TestCase):
    def test_defaults(self):
        cfg = getNew_mcast_cfg()
        self.assertEqual(cfg['mcast_fixed_add'], [])
        self.assertEqual(cfg['mcast_welcome_cooldown'], 10)
        self.assertEqual(cfg['mcast_welcome_max_per_min'], 20)
        self.assertEqual(cfg['mcast_welcome_text'], '')
        self.assertIs(getNew_mcast_channel_cfg(0)['ch_rx_feed'], False)
        self.assertIsNot(getNew_mcast_cfg()['mcast_fixed_add'], cfg['mcast_fixed_add'])

    def test_channel_key_survives_save_and_load(self):
        cfg = Main_CFG()
        mcast = cfg.get_MCast_CFG()
        mcast['mcast_ch_conf'] = {0: dict(getNew_mcast_channel_cfg(0), ch_rx_feed=True)}
        mcast['mcast_fixed_add'] = ['MD1ABC']
        cfg.set_MCast_CFG(mcast)
        cfg.save_MAIN_CFG_to_file()
        loaded = Main_CFG().get_MCast_CFG()
        self.assertIs(loaded['mcast_ch_conf'][0]['ch_rx_feed'], True)
        self.assertEqual(loaded['mcast_fixed_add'], ['MD1ABC'])

    def test_old_config_gets_keys(self):
        cfg = Main_CFG()
        mcast = cfg.get_MCast_CFG()
        for key in ('mcast_fixed_add', 'mcast_welcome_cooldown', 'mcast_welcome_max_per_min',
                    'mcast_welcome_text'):
            mcast.pop(key)
        mcast['mcast_ch_conf'] = {0: {'ch_id': 0, 'ch_name': 'Lobby', 'ch_private': False, 'ch_members': []}}
        cfg.set_MCast_CFG(mcast)
        cfg.save_MAIN_CFG_to_file()
        loaded = Main_CFG().get_MCast_CFG()
        self.assertEqual(loaded['mcast_welcome_cooldown'], 10)
        self.assertIs(loaded['mcast_ch_conf'][0]['ch_rx_feed'], False)


if __name__ == '__main__':
    unittest.main()
