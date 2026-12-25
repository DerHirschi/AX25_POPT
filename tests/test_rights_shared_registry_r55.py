""" R55 F2: one read-only rights registry per process instead of one per PRPRightsManager (3 per connection). """
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from core.rights import registry as registry_mod
from core.rights import Right, RightsRegistry, FrozenRegistry, default_registry, shared_registry
from core.rights.legacy import role_tab_from_levels
from UserDB.rights_manager import PRPRightsManager
from tests.test_rights_hunt_r42 import LEVELS, _FakeDB, _entry


def _manager(db):
    prp_root = SimpleNamespace(prp_auth=SimpleNamespace(is_authenticated=lambda _c: False), connection=None)
    return PRPRightsManager(SimpleNamespace(userDB=db), prp_root)


class TestSharedRegistry(unittest.TestCase):
    def setUp(self):
        p = patch('UserDB.rights_manager.POPT_CFG')
        self.cfg = p.start()
        self.addCleanup(p.stop)
        self.cfg.right_level_tab = {k: dict(v) for k, v in LEVELS.items()}
        self.cfg.global_rights = {'default_level': 'basic', 'remote_access_allowed': True, 'block_list': []}
        self.db = _FakeDB({'MD2XYZ': _entry(rights='club'), 'MD3ABC': _entry(rights='basic')})

    def test_same_registry_for_two_connections(self):
        a, b = _manager(self.db), _manager(self.db)
        self.assertIs(a._core_registry(), b._core_registry())
        self.assertIs(a._core_registry(), shared_registry())

    def test_shared_is_read_only(self):
        reg = shared_registry()
        with self.assertRaises(TypeError):
            reg.register(Right('md.test', 'test', 'admin'))
        self.assertFalse(reg.known('md.test'))
        copy = RightsRegistry(reg.rights())     # copy on write still works
        copy.register(Right('md.test', 'test', 'admin'))
        self.assertTrue(copy.known('md.test'))
        self.assertFalse(shared_registry().known('md.test'))

    def test_same_content_as_default(self):
        self.assertIsInstance(shared_registry(), FrozenRegistry)
        self.assertEqual(shared_registry().rights(), default_registry().rights())
        self.assertIsNot(default_registry(), default_registry())    # still a fresh one for who extends

    def test_extra_legacy_names_do_not_reach_shared(self):
        before = shared_registry().names()
        rm = _manager(self.db)
        rm.get_allowed_cli_commands('MD2XYZ', 'NODE', False)       # 'club' has own names -> copy
        rm.is_cli_right('MD3ABC', 'QUIT', False)
        self.assertEqual(shared_registry().names(), before)

    def test_results_equal_for_both_registries(self):
        levels = self.cfg.right_level_tab
        glb = self.cfg.global_rights
        self.assertEqual(role_tab_from_levels(levels), role_tab_from_levels(levels, default_registry()))
        a, b = _manager(self.db), _manager(self.db)
        b._core_base_registry = default_registry()      # the old way: an own registry per manager
        for call in ('MD2XYZ', 'MD3ABC', 'MD9QQQ'):
            for auth in (False, True):
                self.assertEqual(a.get_allowed_cli_commands(call, 'NODE', auth),
                                 b.get_allowed_cli_commands(call, 'NODE', auth))
                for right in ('QUIT', 'BBS', 'prp.admin', 'md.unknown'):
                    self.assertEqual(a.is_cli_right(call, right, auth), b.is_cli_right(call, right, auth))


class TestSharedRegistryThreads(unittest.TestCase):
    """ R59: the holder has no lock; threads building at the same first use still get one object """
    def test_one_object_for_threads_at_first_use(self):
        real = registry_mod.default_registry

        def slow():
            time.sleep(0.05)        # every thread builds before any stores
            return real()
        barrier, got = threading.Barrier(8), []

        def run():
            barrier.wait()
            got.append(registry_mod.shared_registry())
        with patch.dict(registry_mod._SHARED, clear=True), patch.object(registry_mod, 'default_registry', slow):
            threads = [threading.Thread(target=run) for _ in range(8)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(5)
            self.assertEqual(len(got), 8)
            self.assertEqual(len({id(r) for r in got}), 1)
            self.assertIs(got[0], registry_mod.shared_registry())


if __name__ == '__main__':
    unittest.main()
