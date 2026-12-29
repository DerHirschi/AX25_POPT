"""
KOORDINATION>GUI-2-124 (core part): the login and resume answers carry 'slow_queries', the slow ones of the
login's 'queries' - the remote GUI does not load the area modules and cannot tell a slow query by itself.
An older client ignores the field; a broken table gives [] and the login goes on.
"""
import unittest
from unittest import mock

import cli  # noqa: F401  import order of PoPT
from core.ui_port import queries
from core.ui_port.net import api


class SlowQueries(unittest.TestCase):
    def test_subset_of_the_roles_queries(self):
        for role in ('viewer', 'operator', 'admin'):
            names = api._names_of(role)
            with self.subTest(role=role):
                self.assertEqual(set(names), {'queries', 'slow_queries', 'commands'})
                self.assertLessEqual(set(names['slow_queries']), set(names['queries']))
                for name in names['queries']:
                    self.assertEqual(name in names['slow_queries'], bool(queries.QUERIES[name].slow), name)

    def test_admin_has_slow_ones(self):
        self.assertTrue(api._names_of('admin')['slow_queries'])

    def test_broken_table_gives_empty_list(self):
        with mock.patch.object(queries, 'QUERIES', None), self.assertLogs(level='WARNING'):
            self.assertEqual(api._slow_names(['a.b']), [])

    def test_both_answers_use_it(self):
        import inspect
        src = inspect.getsource(api.GuiApi)
        self.assertEqual(src.count('**_names_of(role)'), 2)       # login and resume


if __name__ == '__main__':
    unittest.main()
