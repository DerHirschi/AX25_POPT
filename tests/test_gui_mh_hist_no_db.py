""" L18 (KOORDINATION>GUI-115): the connection history without a database keeps at most 'limit' entries and drops
the oldest - before only a log line (and since DEV-Statistik's provider a statistics event). The MH window says it
above the table while it holds. Tk-free (the label is a stand-in). """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from types import SimpleNamespace
from unittest import mock

from fnc.str_fnc import get_strTab
from gui.gui_classes.conn_hist_model import store_hint
from gui.guiMH.guiMH import MHWin

TR = lambda k: get_strTab(k, 1)        # noqa: E731 - English


def mh(**state):
    full = {'in_db': True, 'count': 0, 'limit': 500, 'dropped': 0, 'first_drop': None}
    full.update(state)
    return SimpleNamespace(conn_hist_store_state=lambda: dict(full))


class TestStoreHint(unittest.TestCase):
    def test_in_database_or_unknown_nothing(self):
        self.assertEqual(store_hint(mh(), TR), '')
        self.assertEqual(store_hint(object(), TR), '')                       # an older MH without the call
        bad = SimpleNamespace(conn_hist_store_state=mock.Mock(side_effect=RuntimeError('x')))
        self.assertEqual(store_hint(bad, TR), '')
        self.assertEqual(store_hint(SimpleNamespace(conn_hist_store_state=lambda: None), TR), '')

    def test_without_database(self):
        text = store_hint(mh(in_db=False), TR)
        self.assertEqual(text, TR('mh_hist_no_db').format(limit=500))
        self.assertIn('500', text)

    def test_dropped_says_how_many(self):
        text = store_hint(mh(in_db=False, dropped=12), TR)
        self.assertEqual(text, TR('stat_db_conn_hist_cut').format(n=12, limit=500))
        self.assertIn('12', text)

    def test_text_in_every_language(self):
        texts = [get_strTab('mh_hist_no_db', lang) for lang in range(11)]
        self.assertNotIn('mh_hist_no_db', texts)
        self.assertEqual(len(set(texts)), 11)
        for text in texts:
            self.assertIn('{limit}', text)


class TestWindowLine(unittest.TestCase):
    def win(self, state):
        label = mock.Mock()
        win = SimpleNamespace(get_mh=lambda: state[0], _getTabStr=TR, _hist_hint=label, _hist_hint_text='',
                              _co_tree_f='tree')
        return win, label

    def test_shown_only_while_it_holds_and_only_on_change(self):
        state = [mh(in_db=False)]
        win, label = self.win(state)
        MHWin._show_hist_hint(win)
        MHWin._show_hist_hint(win)
        label.pack.assert_called_once_with(fill='x', padx=10, pady=(0, 2), before='tree')
        label.configure.assert_called_once_with(text=TR('mh_hist_no_db').format(limit=500))
        state[0] = mh(in_db=False, dropped=3)
        MHWin._show_hist_hint(win)
        self.assertIn('3', label.configure.call_args[1]['text'])
        state[0] = mh()                                                     # database back (restart)
        MHWin._show_hist_hint(win)
        label.pack_forget.assert_called_once_with()


if __name__ == '__main__':
    unittest.main()
