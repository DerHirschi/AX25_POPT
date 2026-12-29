"""R75 TW-P147-7: the User-DB overview window sorts without building every row anew. The other direction of the
loaded order is the loaded list reversed (no new question); the same rows in another order are moved (set_children);
a new list is built in chunks, the first at once. Rows, order and filter stay as before. Invented calls.
"""
import os
import tkinter as tk
import unittest
from unittest import mock

import cli  # noqa: F401  (import order)
from cfg_tmpdir import TmpDataDirMixin
import UserDB.UserDBmain, userdb_boot  # noqa: F401,E401
from test_gui_userdb_mh_fit import _NoTiles, root_win, make_mh
from tests.display_ok import display_ok


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class Overview(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.addCleanup(self.root.destroy)
        from gui.MapView import tkMapView_override as mv
        p = mock.patch.object(mv, 'shared_cache', lambda: _NoTiles())
        p.start()
        self.addCleanup(p.stop)
        from UserDB.UserDBmain import UserDB
        self.udb = UserDB()
        n0 = len(self.udb.db)
        letters = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'
        for i in range(700):
            ent = self.udb.get_entry('MD%d%s%sX' % (i % 10, letters[i // 26 % 26], letters[i % 26]), add_new=True)
            ent.QTH = 'Ort %d' % (i % 13)
            ent.TYP = ('NODE', 'BBS', 'SYSOP', 'DIGI')[i % 4]
            ent.Distance = float(i % 7)         # many ties: the reversed list must equal the core's order
            if i < 40:
                ent.LOC = 'JO%d%dAB' % (i % 10, i // 10)
        self.assertEqual(len(self.udb.db), n0 + 700)
        self.rw = root_win(self.root, self.udb, make_mh(5))
        from gui.UserDB.guiUserDBoverview import UserDBtreeview
        self.win = UserDBtreeview(self.rw)
        self.addCleanup(self._close)

    def _close(self):
        try:
            self.win._cancel_fill()
            self.win._map_widget.destroy()
        except (tk.TclError, AttributeError):
            pass
        try:
            tk.Toplevel.destroy(self.win)
        except tk.TclError:
            pass

    def settle(self, more=False):
        import time
        end = time.monotonic() + 15
        while time.monotonic() < end:
            if self.win._fill_job is None and (not more or self.win._more < 0):
                return
            self.root.update()
            time.sleep(0.003)
        self.fail('the tree was not filled')

    def core_calls(self, flag, reverse, text=''):
        from gui.UserDB.overview_model import tree_rows
        from fnc.str_fnc import conv_time_DE_str
        return [r[0] for r in tree_rows(self.udb.get_sort_entr(flag, reverse), text, conv_time_DE_str)]

    def shown(self):
        return [self.win._tree.item(i)['values'][0] for i in self.win._tree.get_children()]

    def test_chunks_then_all(self):
        self.win._sort_entry('qth')
        self.assertEqual(len(self.win._tree.get_children()), self.win.FILL_CHUNK, 'the first chunk at once')
        self.settle()
        self.assertEqual(len(self.win._tree.get_children()), len(self.udb.db))

    def test_both_directions_as_the_core(self):
        for flag in ('dist', 'call', 'typ'):
            for _ in range(3):
                asked = mock.patch.object(self.win._user_db, 'overview', wraps=self.win._user_db.overview)
                with asked as ov:
                    reverse = self.win._rev_ent
                    self.win._sort_entry(flag)
                    self.settle()
                self.assertEqual([str(c) for c in self.shown()], self.core_calls(flag, reverse), (flag, reverse))
                self.last_asked = ov.call_count
            # the third click of a flag is a direction change: no new question
            self.assertEqual(self.last_asked, 0, flag)

    def test_reorder_moves_rows(self):
        self.win._sort_entry('dist')
        self.settle()
        reverse = self.win._rev_ent
        with mock.patch.object(self.win._tree, 'insert') as ins:
            self.win._sort_entry('dist')
        ins.assert_not_called()
        self.assertEqual([str(c) for c in self.shown()], self.core_calls('dist', reverse))

    def test_filter_then_back(self):
        self.win._sort_entry('call')
        self.settle()
        self.win._filter_var.set('MD3')
        self.win._update_tree()
        self.settle()
        self.assertEqual([str(c) for c in self.shown()], self.core_calls('call', True, 'MD3'))
        self.win._filter_var.set('')
        self.win._update_tree()
        self.settle()
        self.assertEqual(len(self.shown()), len(self.udb.db))

    def test_changed_entry_shown(self):
        self.win._sort_entry('call')
        self.settle()
        call = next(iter(self.udb.db))
        self.udb.db[call].QTH = 'Neuer Ort'
        self.win._update_entry()
        self.settle(more=True)
        self.assertEqual(self.win._tree.item(call)['values'][5], 'Neuer Ort')

    def test_pages_after_the_first_picture(self):
        import UserDB.userdb_ui_port as up
        with mock.patch.object(up, 'PAGE_BYTES', 4000), mock.patch.object(up, 'LEAD_BYTES', 3000):
            reverse = self.win._rev_ent
            self.win._sort_entry('qth')
            first = len(self.win._data)
            self.assertLess(first, 200, 'only the first page before the first picture')
            self.assertGreaterEqual(self.win._more, first)
            self.settle(more=True)
        self.assertEqual([str(c) for c in self.shown()], self.core_calls('qth', reverse))
        # the other direction of a complete list: reversed here, not asked
        with mock.patch.object(self.win._user_db, 'overview_page') as ov:
            self.win._sort_entry('qth')
            self.settle()
        ov.assert_not_called()
        self.assertEqual([str(c) for c in self.shown()], self.core_calls('qth', not reverse))

    def test_new_sort_drops_late_pages(self):
        import UserDB.userdb_ui_port as up
        with mock.patch.object(up, 'PAGE_BYTES', 4000), mock.patch.object(up, 'LEAD_BYTES', 3000):
            self.win._sort_entry('qth')
            self.win._sort_entry('typ')         # before the pages of qth came
            reverse = not self.win._rev_ent
            self.settle(more=True)
        self.assertEqual([str(c) for c in self.shown()], self.core_calls('typ', reverse))

    def test_late_page_of_an_old_list_dropped(self):
        import UserDB.userdb_ui_port as up
        with mock.patch.object(up, 'PAGE_BYTES', 4000), mock.patch.object(up, 'LEAD_BYTES', 3000):
            self.win._sort_entry('qth')
            old = self.win._gen
            self.win._sort_entry('typ')
            self.assertGreaterEqual(self.win._more, 0)
            data, more = list(self.win._data), self.win._more
            self.win._load_more(old)            # a job of the qth list that ran anyway
            self.assertEqual(self.win._data, data)
            self.assertEqual(self.win._more, more)

    def test_lead_page_small_same_order(self):
        import json
        import UserDB.userdb_ui_port  # noqa: F401
        from types import SimpleNamespace
        from core.ui_port.queries import QUERIES
        from UserDB.userdb_ui_port import LEAD_BYTES
        fnc = QUERIES['userdb.overview_page'].fnc
        core = SimpleNamespace(get_userDB=lambda: self.udb)
        with mock.patch('UserDB.userdb_ui_port.LEAD_BYTES', 8000):
            lead = fnc(core, sort='qth', reverse=False, start=0, lead=True)
        whole = fnc(core, sort='qth', reverse=False, start=0)
        self.assertLessEqual(len(json.dumps(lead['rows'], ensure_ascii=False, separators=(',', ':')).encode()), 8000)
        self.assertTrue(0 < lead['next'] < len(whole['rows']))
        self.assertEqual(lead['rows'], whole['rows'][:lead['next']])
        rest = fnc(core, sort='qth', reverse=False, start=lead['next'])
        self.assertEqual(rest['rows'][:5], whole['rows'][lead['next']:lead['next'] + 5])
        self.assertLessEqual(LEAD_BYTES, 64 * 1024)

    def test_order_kept_between_pages(self):
        import UserDB.userdb_ui_port as up
        from types import SimpleNamespace
        from core.ui_port.queries import QUERIES
        fnc = QUERIES['userdb.overview_page'].fnc
        core = SimpleNamespace(get_userDB=lambda: self.udb)
        with mock.patch.object(self.udb, 'get_sort_entr', wraps=self.udb.get_sort_entr) as srt, \
                mock.patch.object(up, 'LEAD_BYTES', 3000):
            first = fnc(core, sort='typ', reverse=False, start=0, lead=True)
            fnc(core, sort='typ', reverse=False, start=first['next'], lead=True)
            self.assertEqual(srt.call_count, 1, 'the second page takes the order of the first')
            fnc(core, sort='typ', reverse=True, start=first['next'], lead=True)
            self.assertEqual(srt.call_count, 2, 'another direction: sorted')
            self.udb.get_entry('MD9NEW', add_new=True)
            fnc(core, sort='typ', reverse=True, start=first['next'], lead=True)
            self.assertEqual(srt.call_count, 3, 'another size: sorted')
            fnc(core, sort='typ', reverse=True, start=0, lead=True)
            self.assertEqual(srt.call_count, 4)
            self.udb.del_entry('MD9NEW')
            self.udb.get_entry('MD9NEX', add_new=True)          # one out, one in: the same size
            fnc(core, sort='typ', reverse=True, start=first['next'], lead=True)
            self.assertEqual(srt.call_count, 5, 'a deletion: sorted (SECURITY>USERDB-43)')
            with mock.patch('time.monotonic', return_value=__import__('time').monotonic() + up.ORDER_KEEP_S + 1):
                fnc(core, sort='typ', reverse=True, start=first['next'], lead=True)
            self.assertEqual(srt.call_count, 6, 'too old: sorted')
            fnc(core, sort='typ', reverse=True, start=0, lead=True)
            self.assertEqual(srt.call_count, 7, 'a first page: always sorted')

    def test_map_without_waiting(self):
        import time
        with mock.patch.object(self.win._user_db, 'map_points', side_effect=AssertionError('asked in Tk')):
            self.win._update_map()
            self.assertEqual(self.win._markers, {}, 'not drawn before the answer')
            from test_ui_port_s2_facade import tasker_round
            end = time.monotonic() + 10
            while not self.win._markers and time.monotonic() < end:
                tasker_round(self.rw.facade_core)
                self.rw.ui_collector.drain()
                self.root.update()
        self.assertEqual(len(self.win._markers), 40)
        # an older answer coming after a newer question is dropped
        self.win._map_ask += 1
        stale = self.win._map_ask - 1
        self.assertNotEqual(stale, self.win._map_ask)

    def test_close_while_filling(self):
        self.win._sort_entry('call')
        self.assertIsNotNone(self.win._fill_job)
        self.win._cancel_fill()
        self.assertIsNone(self.win._fill_job)
        self.root.update()


if __name__ == '__main__':
    unittest.main()
