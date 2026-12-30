""" R74 user bug (2.127.91): the converse window's network plan (page 'schema') was drawn only on a page change.
Opened before the converse host links were up, the plan stayed as it was until the user switched tabs and back;
every other page followed the 2 s refresh. Now the refresh draws the plan too while its page is shown (set_view
does nothing for an unchanged view). Two real LocalConverse stations (test_converse_window_b); calls MD<n>xxx. """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import unittest

from tests import test_converse_window_b as cwb   # the module, not the class: its tests are not run here
from tests.display_ok import display_ok


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestSchemaFollowsRefresh(cwb.TestWindowB):
    def test_plan_follows_the_links_coming_up_without_a_page_change(self):
        win = self.open()
        win._refresh()
        win._goto('schema')
        self.tk_root.update()
        self.assertEqual(win._page, 'schema')
        before = win._schema._view.signature()
        self.connect()              # the host link comes up while the plan is shown
        self.tick(70)
        self.users()
        win._refresh()
        self.tk_root.update()
        self.assertEqual(win._page, 'schema', 'no page change')
        self.assertNotEqual(win._schema._view.signature(), before,
                            'the plan follows the refresh (before: unchanged until a tab switch)')
        shown = win._schema._view.signature()
        win._goto('links')
        win._goto('schema')
        self.tk_root.update()
        self.assertEqual(win._schema._view.signature(), shown, 'the same plan a tab switch would draw')



for _name in [n for n in dir(cwb.TestWindowB) if n.startswith('test_')]:     # inherited: not run twice
    if _name != 'test_plan_follows_the_links_coming_up_without_a_page_change':
        setattr(TestSchemaFollowsRefresh, _name, None)


if __name__ == '__main__':
    unittest.main()
