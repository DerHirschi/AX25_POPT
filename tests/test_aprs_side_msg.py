"""
Side tab 'APRS' (KOORDINATION>APRS-31): model ax25aprs/aprs_msg_side.py and view gui/aprs/aprs_side_view.py.
The tab only shows and opens; nothing is ever sent from it.
"""
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest import mock

from ax25aprs.aprs_msg_side import (ReadMarks, conv_of, cut_text, new_count, rows_key, side_rows,
                                    status_cell)

OWN = ['MD9OWN', 'MD9DIG']


def _m(frm, to, text, ts, **kw):
    return dict({'from': frm, 'addresse': to, 'message_text': text, 'rx_time': datetime.fromtimestamp(ts),
                 'format': 'message'}, **kw)


def _pool():
    return [
        _m('MD1AAA', 'MD9OWN', 'hallo', 1000),
        _m('MD9OWN', 'MD1AAA', 'antwort', 1010, msgNo='4', ack_state='ack'),
        _m('MD9OWN', 'MD1AAA', 'noch eine', 1020, msgNo='5', ack_state='sent', tries=2),
        _m('MD9OWN', 'MD1AAA', 'weg', 1025, msgNo='6', ack_state='timeout'),
        _m('MD1AAA', 'MD9OWN', 'neu ' + 'x' * 60, 2000),
        _m('MD2BBB', 'MD3CCC', 'gehört', 1500),
        _m('MD1AAA', 'MD9OWN', 'ack4', 1011, is_ack=True),
        'kein dict',
    ]


class TestModel(unittest.TestCase):
    def test_rows_newest_first_without_acks(self):
        rows = side_rows(_pool(), OWN, ReadMarks(since=1500))
        self.assertEqual([r['ts'] for r in rows], [2000, 1500, 1025, 1020, 1010, 1000])
        self.assertEqual([r['status'] for r in rows], ['new', 'heard', 'timeout', 'open', 'ack', 'read'])
        self.assertEqual(new_count(rows), 1)
        first = rows[0]
        self.assertEqual((first['from'], first['to'], first['own'], first['peer']),
                         ('MD1AAA', 'MD9OWN', 'MD9OWN', 'MD1AAA'))
        self.assertTrue(first['text'].endswith('…'))
        self.assertEqual(len(first['text']), 40)
        self.assertEqual(first['full_text'], 'neu ' + 'x' * 60)
        self.assertEqual(conv_of(first['iid']), ('MD9OWN', 'MD1AAA'))
        self.assertEqual(conv_of(rows[1]['iid']), ('MD2BBB', 'MD3CCC'))

    def test_read_marks(self):
        marks = ReadMarks(since=0)
        self.assertEqual(new_count(side_rows(_pool(), OWN, marks)), 2)
        marks.mark(('MD9OWN', 'MD1AAA'), 1500)
        self.assertEqual(new_count(side_rows(_pool(), OWN, marks)), 1)
        marks.mark(('MD9OWN', 'MD1AAA'), 1000)                 # never backwards
        self.assertEqual(marks.get(('MD9OWN', 'MD1AAA')), 1500)
        marks.mark(['MD9OWN', 'MD1AAA'])                        # now
        self.assertEqual(new_count(side_rows(_pool(), OWN, marks)), 0)
        self.assertEqual(ReadMarks(since=700).get(('X', 'Y'), 0), 700)

    def test_limit_unique_iids_and_key(self):
        msgs = [_m('MD1AAA', 'MD9OWN', 'gleich', 1000)] * 3 + [_m('MD1AAA', 'MD9OWN', 'b', 900)]
        rows = side_rows(msgs, OWN, ReadMarks(since=0), limit=3)
        self.assertEqual(len(rows), 3)
        self.assertEqual(len({r['iid'] for r in rows}), 3)
        key = rows_key(rows)
        self.assertEqual(key, rows_key(side_rows(msgs, OWN, ReadMarks(since=0), limit=3)))
        self.assertNotEqual(key, rows_key(side_rows(msgs, OWN, ReadMarks(since=5000), limit=3)))
        self.assertEqual(side_rows(None, OWN), [])
        self.assertEqual(side_rows([], OWN, limit=-1), [])

    def test_cut_and_status_cell(self):
        self.assertEqual(cut_text('a\n b\tc'), 'a b c')
        self.assertEqual(cut_text('abcdef', 4), 'abc…')
        self.assertEqual(cut_text(None), '')
        tr = {'aprs_side_st_new': 'neu', 'aprs_side_st_ack': 'ack'}.get
        self.assertEqual(status_cell('new', tr), '● neu')
        self.assertEqual(status_cell('ack', tr), '✔ ack')
        self.assertEqual(status_cell('read', tr), '')
        self.assertEqual(status_cell('???', tr), '')

    def test_strings_in_all_languages(self):
        from cfg.string_tab_aprs import STR_TABLE_APRS
        keys = [k for k in STR_TABLE_APRS if k.startswith('aprs_side_')]
        self.assertGreaterEqual(len(keys), 18)
        for key in keys:
            self.assertEqual(len(STR_TABLE_APRS[key]), 11, key)
        self.assertIn('{}', STR_TABLE_APRS['aprs_side_count'][4])


class FakeWin:
    def __init__(self):
        self.shown, self.new = [], 0

    def show_conversation(self, own, peer):
        self.shown.append((own, peer))
        return True

    def new_message(self):
        self.new += 1
        return True


class TestView(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.sent = []
        self.pool = {'message': _pool(), 'bulletin': []}
        ais = SimpleNamespace(get_aprs_msg_pool=lambda: self.pool,
                              send_aprs_text_msg=lambda *a: self.sent.append(a))
        self.opened = []
        self.win = FakeWin()
        mgr = SimpleNamespace(aprs_pn_msg_win=self.win, aprs_mon_win=None)
        mgr.open_window = self.opened.append
        # Fern-GUI S2 order 5: the pool comes from the query aprs.msg_pool (tests/aprs_ui_client.py)
        from aprs_ui_client import AprsUiClient, aprs_core, aprs_gui
        self.core = aprs_core(ais)
        self.core.get_userDB = lambda: None
        self.gui = aprs_gui(AprsUiClient(self.core), toplevel_manager=mgr)
        p = mock.patch('cfg.popt_config.POPT_CFG.get_stat_CFG_keys', return_value=OWN)    # R58: read over the mirror
        p.start()
        self.addCleanup(p.stop)

    def tearDown(self):
        if hasattr(self, 'root'):
            self.root.destroy()

    def _view(self, since=1500):
        from gui.aprs.aprs_side_view import APRSMsgSideView
        view = APRSMsgSideView(self.root, self.gui, lambda k: k, height=6, marks=ReadMarks(since=since))
        view.pack(fill='both', expand=True)
        view.tasker()
        self.root.update()
        return view

    def test_list_highlight_and_open(self):
        view = self._view()
        tree = view._tree
        iids = tree.get_children()
        self.assertEqual(len(iids), 6)
        self.assertEqual(tree.item(iids[0], 'tags'), ('new',))
        self.assertEqual(tree.item(iids[2], 'tags'), '')
        self.assertEqual(view.new_count(), 1)
        self.assertEqual(tree.set(iids[0], 'frm'), 'MD1AAA')
        self.assertEqual(tree.set(iids[0], 'st'), '● aprs_side_st_new')
        tree.selection_set(iids[0])
        self.root.update()
        self.assertIn('neu xxx', view._tip_text())
        self.assertEqual(view._on_double(), 'break')
        self.assertEqual(self.opened, ['aprs_msg'])
        self.assertEqual(self.win.shown, [('MD9OWN', 'MD1AAA')])
        self.assertTrue(view.new_message())
        self.assertEqual(self.win.new, 1)
        self.assertEqual(self.sent, [])                         # the tab never sends

    def test_redraw_only_on_change(self):
        view = self._view()
        before = view._tree.get_children()
        with mock.patch.object(view, '_fill') as fill:
            view.tasker()
            fill.assert_not_called()
            self.pool['message'].append(_m('MD1DDD', 'MD9DIG', 'spät', 3000))
            view.tasker()
            fill.assert_called_once()
        self.assertEqual(view._tree.get_children(), before)

    def test_empty_and_no_core(self):
        self.core.get_aprs_ais = lambda: None
        view = self._view()
        self.assertEqual(view._tree.get_children(), ())
        self.assertEqual(view._state.cget('text'), 'aprs_side_empty')
        self.assertFalse(view.open_conversation('kaputt'))
        self.assertEqual(self.win.shown, [])

    def test_row_menu_only_opens(self):
        from gui.gui_classes.guiCL_row_menu import menu_of
        view = self._view()
        iid = view._tree.get_children()[0]
        lines = menu_of(view._tree).lines(iid)
        self.assertEqual([l[1] for l in lines[:1]], ['aprs_side_open'])
        lines[0][3][0](lines[0][3][1])
        self.assertEqual(self.win.shown, [('MD9OWN', 'MD1AAA')])
        self.assertEqual(self.sent, [])


class TestWindowHooks(unittest.TestCase):
    """ the message window: show_conversation / new_message, shared read marks """
    def setUp(self):
        import tkinter as tk
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        from tests.test_aprs_msg_window import FakeAIS
        self.ais = FakeAIS()
        self.mgr = SimpleNamespace(aprs_pn_msg_win=None, aprs_mon_win=None)
        from aprs_ui_client import AprsUiClient, aprs_core, aprs_gui
        core = aprs_core(self.ais)
        core.get_userDB = lambda: None
        self.win_root = aprs_gui(AprsUiClient(core), main_win=self.root, style=None, style_name='default',
                                 toplevel_manager=self.mgr)
        p = mock.patch('gui.aprs.guiAPRS_SMS.guiAPRS_msg_win.POPT_CFG.get_stat_CFG_keys', return_value=OWN)
        p.start()
        self.addCleanup(p.stop)

    def tearDown(self):
        if hasattr(self, 'root'):
            self.root.destroy()

    def test_show_conversation_marks_read(self):
        from ax25aprs import aprs_read_marks
        from gui.aprs.guiAPRS_SMS.guiAPRS_msg_win import APRSMessageWindow
        marks = ReadMarks(since=0)
        # R58 (APRS-56 c): the core keeps the marks, the window sets them with aprs.read_mark
        with mock.patch.object(aprs_read_marks, 'READ_MARKS', marks):
            win = APRSMessageWindow(self.win_root)
            self.root.update()
            self.assertFalse(win.show_conversation('', 'MD1AAA'))
            self.assertTrue(win.show_conversation('MD9OWN', 'MD1AAA'))
            self.assertEqual(win._conv_key, ('MD9OWN', 'MD1AAA'))
            self.assertGreater(marks.get(('MD9OWN', 'MD1AAA')), 1000)
            self.assertEqual(new_count(side_rows(self.ais.pool['message'], OWN, marks)), 0)
            self.assertTrue(win.new_message())
            self.assertIsNotNone(win.new_msg_win)
        self.assertEqual(self.ais.sent, [])


if __name__ == '__main__':
    unittest.main()
