""" R60 (NETROM-130): the config schemas import without side effects; old names stay reachable """
import unittest

import test_import_allowed_pure as pure


class TestSchemaPure(unittest.TestCase):

    def test_routing_schema_pure(self):
        self.assertEqual(pure.violations('cfg.schema.routing'), [])

    def test_ax25_schema_pure(self):
        self.assertEqual(pure.violations('cfg.schema.ax25'), [])

    def test_ax25_parts_pure(self):
        for mod in ('ax25.ax25_l2.kiss_const', 'ax25.ax25_l3.eax_config', 'ax25.ax25_l3.rnr_courtesy'):
            with self.subTest(mod):
                self.assertEqual(pure.violations(mod), [])

    def test_old_names(self):
        from ax25.ax25_l2 import ax25Kiss, kiss_const
        from core.routing import debug_const, debug_log
        self.assertIs(ax25Kiss.SMACK_MODES, kiss_const.SMACK_MODES)
        self.assertIs(debug_log.CATEGORIES, debug_const.CATEGORIES)


if __name__ == '__main__':
    unittest.main()
