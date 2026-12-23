import cli  # noqa: F401  (import order: avoids circular imports)
"""
R43 (KOORDINATION>CONFIG-62): db_maint_cfg.peer_params, off switch of spec AX25_GEGENSTATION_PARAMETER 5.
Factory on, only a real bool counts (anything else -> on, like a missing key), schema bool not remote,
exported and imported with the database section. The reader is ax25/ax25_l3/peer_params.enabled (DEV-AX25).
"""
import unittest

from cfg import cfg_schema as S
from cfg.db_cfg import getNew_db_maint_cfg, normalize_db_maint_cfg


class PeerParamsSwitch(unittest.TestCase):

    def test_factory_on(self):
        self.assertIs(getNew_db_maint_cfg()['peer_params'], True)

    def test_normalize(self):
        for raw, want in ((False, False), (True, True), (0, True), ('off', True), (None, True), ([], True)):
            with self.subTest(raw=raw):
                self.assertIs(normalize_db_maint_cfg({'peer_params': raw})['peer_params'], want)
        self.assertIs(normalize_db_maint_cfg({})['peer_params'], True)      # older config without the key
        # the switch leaves the other maint keys alone (counter-check)
        off = normalize_db_maint_cfg({'peer_params': False, 'peer_params_max': 20000})
        self.assertEqual(off['peer_params_max'], 20000)

    def test_schema(self):
        self.assertIsNotNone(S.find('db_maint_cfg.peer_params'))
        self.assertFalse(S.remote_writable('db_maint_cfg.peer_params'))
        self.assertTrue(S.validate('db_maint_cfg.peer_params', False)[0])
        self.assertEqual(S.validate('db_maint_cfg.peer_params', 'no')[1], False)   # words of the console count
        self.assertFalse(S.validate('db_maint_cfg.peer_params', 'maybe')[0])

    def test_reader_follows_the_switch(self):
        try:
            from ax25.ax25_l3 import peer_params
        except ImportError:
            self.skipTest('ax25/ax25_l3/peer_params not on this branch yet')
        if not hasattr(peer_params, 'enabled'):
            self.skipTest('peer_params.enabled not on this branch yet')
        from unittest import mock
        from cfg.popt_config import POPT_CFG
        for value, want in ((True, True), (False, False)):
            maint = dict(getNew_db_maint_cfg(), peer_params=value)
            with self.subTest(value=value), mock.patch.object(POPT_CFG, 'get_db_maint_cfg', return_value=maint):
                self.assertIs(peer_params.enabled(), want)


if __name__ == '__main__':
    unittest.main()
