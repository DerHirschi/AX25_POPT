"""
R79 audit 122 A4 (KOORDINATION>USERDB-109): the sysop list of the User-DB window comes without a blocking query in
the Tk thread - the pages of userdb.calls_page one after another through core_query_async, the menu is filled when
the last page is there. Measured with a 100 ms query stub (remote GUI): a selection takes well below it.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import time
import unittest
from types import SimpleNamespace
from unittest import mock

from test_gui_userdb_look import _Base


class SysopMenuAsync(_Base):
    def setUp(self):
        super().setUp()
        from gui.UserDB.guiUserDB import UserDB
        self.win = self.open(lambda: UserDB(self.rw))
        self.sync, self.asked = [], []
        import gui.guiMain.ui_access as ua
        import gui.UserDB.userdb_access as acc
        orig = ua.core_query

        def slow(owner, name, /, **args):            # the remote GUI: 100 ms a query
            if name == 'userdb.calls_page':
                self.sync.append(args)
                time.sleep(0.1)
            return orig(owner, name, **args)

        def later(owner, name, done, /, **args):
            self.asked.append((name, args, done))
            return len(self.asked)
        for patcher in (mock.patch.object(ua, 'core_query', slow), mock.patch.object(acc, 'core_query', slow),
                        mock.patch.object(ua, 'core_query_async', later)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.win.current_ent = SimpleNamespace(TYP='NODE', Sysop_Call='')

    def labels(self):
        menu = self.win._sysop_ent['menu']
        end = menu.index('end')
        return [] if end is None else [menu.entrycget(i, 'label') for i in range(end + 1)]

    def test_selection_does_not_wait(self):
        t0 = time.monotonic()
        self.win._update_sysop_opt()
        self.assertLess(time.monotonic() - t0, 0.05)
        self.assertEqual(self.sync, [])
        self.assertEqual([(n, a['typ'], a['start']) for n, a, _d in self.asked], [('userdb.calls_page', 'SYSOP', 0)])

    def test_pages_then_menu(self):
        self.win._update_sysop_opt()
        self.asked[0][2](True, None, {'calls': ['MD2SYS'], 'next': 1})
        self.assertEqual(self.labels(), [])                     # not before the last page
        self.assertEqual(self.asked[1][1]['start'], 1)
        self.asked[1][2](True, None, {'calls': ['MD1SYS'], 'next': None})
        self.assertEqual(self.labels(), ['MD1SYS', 'MD2SYS'])

    def test_older_answer_dropped_refusal_keeps_list(self):
        self.win._update_sysop_opt()
        self.asked[0][2](True, None, {'calls': ['MD1SYS'], 'next': None})
        self.win._update_sysop_opt()
        self.win._update_sysop_opt()
        self.asked[1][2](True, None, {'calls': ['MD9OLD'], 'next': None})      # an older run: dropped
        self.assertEqual(self.labels(), ['MD1SYS'])
        self.asked[2][2](False, 'local only', None)                            # refused: the known list stays
        self.assertEqual(self.labels(), ['MD1SYS'])

    def test_sysop_entry_has_no_menu(self):
        self.win.current_ent = SimpleNamespace(TYP='SYSOP', Sysop_Call='', call_str='MD1SYS')
        self.win._update_sysop_opt()
        self.assertEqual(self.asked, [])


if __name__ == '__main__':
    unittest.main()
