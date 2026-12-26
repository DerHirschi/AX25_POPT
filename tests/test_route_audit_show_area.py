"""R66 (DEV-GUI-2 for DEV-BBS, PRIO 87 R4 'show in the route audit'): RouteAuditWindow.show_area(area, search='')
selects the area in the model and the nav tree, puts the search text visibly into the search field and filters
over its trace (model.set_filter). Unknown area: False, nothing changes. Invented calls only (MD<n>xxx)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest

from gui.route_audit.model import OVERVIEW, SUGGESTIONS
import tests.test_route_audit_take_r7 as _take


class ShowAreaTest(_take.TakeTest):
    for _n in [n for n in dir(_take.TakeTest) if n.startswith('test_')]:
        locals()[_n] = None                     # the parent's tests run in their own module
    del _n

    def area(self):
        areas = [p['id'] for p in self.win.model.providers() if p['available']]
        self.assertTrue(areas)
        return areas[0]

    def test_area_and_search(self):
        area = self.area()
        filters = []
        orig = self.win.model.set_filter
        self.win.model.set_filter = lambda port=None, search=None: (filters.append(search), orig(port, search))
        self.assertTrue(self.win.show_area(area, 'MD2BBS'))
        self.root.update()
        self.assertEqual(self.win.model.area, area)
        self.assertEqual(self.win._nav.selection(), (area,))
        self.assertEqual(self.win._search_entry.get(), 'MD2BBS')       # visible in the field
        self.assertEqual(self.win.model.search, 'MD2BBS')              # filtered over the trace
        self.assertIn('MD2BBS', filters)

    def test_without_search_empties_the_field(self):
        self.win._search_var.set('MD9OLD')
        self.assertTrue(self.win.show_area(OVERVIEW))
        self.root.update()
        self.assertEqual((self.win.model.area, self.win._search_entry.get(), self.win.model.search),
                         (OVERVIEW, '', ''))

    def test_same_area_again_only_filters(self):
        self.assertTrue(self.win.show_area(SUGGESTIONS, 'MD3BBS'))
        self.assertEqual((self.win.model.area, self.win.model.search), (SUGGESTIONS, 'MD3BBS'))

    def test_unknown_area_changes_nothing(self):
        before = (self.win.model.area, self.win._search_var.get(), self.win._nav.selection())
        self.assertFalse(self.win.show_area('no_such_area', 'MD2BBS'))
        self.root.update()
        self.assertEqual((self.win.model.area, self.win._search_var.get(), self.win._nav.selection()), before)

    def test_without_model(self):
        self.win.model = None
        self.assertFalse(self.win.show_area(OVERVIEW, 'MD2BBS'))


if __name__ == '__main__':
    unittest.main()
