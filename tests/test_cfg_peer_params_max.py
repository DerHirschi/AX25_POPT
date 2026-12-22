import cli  # noqa: F401  (import order: avoids circular imports)
"""
R43 (KOORDINATION>CONFIG-38): db_maint_cfg.peer_params_max, rows of the peer parameter table at most
(spec AX25_GEGENSTATION_PARAMETER 7). Factory 5000 like sql_db/db_peer_params.PEER_PARAMS_MAX (compared once that
module is on the branch), range 100..50000, broken values -> 5000, schema entry not remote.
"""
import unittest

from cfg import cfg_schema as S
from cfg.db_cfg import MAINT_LIMITS, getNew_db_maint_cfg, normalize_db_maint_cfg


class PeerParamsMax(unittest.TestCase):

    def test_factory_and_limits(self):
        self.assertEqual(getNew_db_maint_cfg()['peer_params_max'], 5000)
        self.assertEqual(MAINT_LIMITS['peer_params_max'], (100, 50000))

    def test_same_as_db(self):
        try:
            from sql_db.db_peer_params import PEER_PARAMS_MAX
        except ImportError:
            self.skipTest('sql_db/db_peer_params not on this branch yet')
        self.assertEqual(getNew_db_maint_cfg()['peer_params_max'], PEER_PARAMS_MAX)

    def test_normalize(self):
        for raw, want in ((20000, 20000), (100, 100), (50000, 50000), (99, 5000), (50001, 5000), ('7', 5000),
                          (True, 5000), (None, 5000)):
            with self.subTest(raw=raw):
                self.assertEqual(normalize_db_maint_cfg({'peer_params_max': raw})['peer_params_max'], want)
        self.assertEqual(normalize_db_maint_cfg({})['peer_params_max'], 5000)

    def test_schema(self):
        entry = S.find('db_maint_cfg.peer_params_max')
        self.assertIsNotNone(entry)
        self.assertFalse(S.remote_writable('db_maint_cfg.peer_params_max'))
        self.assertTrue(S.validate('db_maint_cfg.peer_params_max', 5000)[0])
        self.assertFalse(S.validate('db_maint_cfg.peer_params_max', 50001)[0])


if __name__ == '__main__':
    unittest.main()
