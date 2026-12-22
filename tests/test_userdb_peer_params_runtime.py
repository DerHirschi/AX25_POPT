"""KOORDINATION (R43): the PeerParamsStore is made at the core start over the PoPT DB, gets the limit from the
setting db_maint_cfg.peer_params_max (read at every write) and is closed by its shutdown step at the end of
PoPT, before the DB closes. Calls invented (MD<n>xxx)."""
import os
import unittest
from types import SimpleNamespace
from unittest import mock

from UserDB import peer_params as pp
from core.shutdown_steps import ShutdownCoordinator
from test_userdb_peer_params import FakeDB, link_rec

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class StartTest(unittest.TestCase):
    def test_store_over_the_db_with_the_setting(self):
        db, setting = FakeDB(), {'peer_params_max': 300}
        with mock.patch('cfg.popt_config.POPT_CFG.get_db_maint_cfg', side_effect=lambda: dict(setting)):
            store = pp.start_peer_params(SimpleNamespace(get_database=lambda: db))
            self.assertTrue(store.available())
            self.assertEqual(300, store.max_rows())
            setting['peer_params_max'] = 120               # changed on the settings page: counts at once
            self.assertEqual(120, store.max_rows())
            setting.pop('peer_params_max')                 # no setting (older config): the DB default
            self.assertIsNone(store.max_rows())

    def test_closed_at_the_end_not_at_a_port_reinit(self):
        db, shutdown = FakeDB(), ShutdownCoordinator(deadline=1, poll=0.01)
        store = pp.start_peer_params(SimpleNamespace(get_database=lambda: db), shutdown)
        self.assertIn('peer_params', shutdown.get_step_names())
        shutdown.run(port_id=3)
        self.assertFalse(store.closed)
        shutdown.run(port_id=None)
        self.assertTrue(store.closed)
        with mock.patch.object(db, 'peer_params_put') as put:
            self.assertIsNone(store.put_link(link_rec()))  # a link ending during the exit writes nothing
        put.assert_not_called()
        self.assertIsNone(store.get('MD2XYZ', 0))

    def test_never_stops_the_start(self):
        def broken():
            raise RuntimeError('db')
        with self.assertLogs('PoPT', 'ERROR'):
            self.assertIsNone(pp.start_peer_params(SimpleNamespace(get_database=broken)))


class CoreWiringTest(unittest.TestCase):
    def test_core_starts_and_offers_the_store(self):
        from core import popt_core
        self.assertIn('_peer_params', popt_core.CORE_PART_SLOTS)
        core = popt_core.PoPTCore.__new__(popt_core.PoPTCore)
        core._peer_params = None
        core._shutdown = ShutdownCoordinator(deadline=1, poll=0.01)
        core.get_database = lambda: FakeDB()
        store = core._start_peer_params()
        self.assertIsInstance(store, pp.PeerParamsStore)
        core._peer_params = store
        self.assertIs(store, core.get_peer_params())
        with open(os.path.join(ROOT, 'core', 'popt_core.py'), encoding='utf-8') as f:
            self.assertIn('self._peer_params = self._start_peer_params()', f.read())


if __name__ == '__main__':
    unittest.main()
