import cli  # noqa: F401  (import order: avoids circular imports)
"""
PRIO 120 rest 1b (sketch SKIZZE_PRIO120_BBS_FENSTER.md, KOORDINATION>PLAN-AUTOMATION-57): in the BBS window's
forward tabs the queue's buttons stand in a bar above the list (not in a column right of it), and the Partner tab
has a partner list left (call, port, state, Q PN/BL, errors) instead of the port / partner comboboxes.
Invented calls only.
"""
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg.string_tab_fwdq_p120 import STR_TABLE_FWDQ_P120
from gui.bbs_gui.bbs_window import partner_list_model as plm

EN = lambda key: {'bbs_st_send': 'sending', 'bbs_st_idle': 'idle'}.get(key, key)          # noqa: E731
FWD = {'ports': {1: {}, 2: {}}, 'partners': {'MD3BBX': 2, 'MD2BBX': 1, 'MD5BBX': 1}}
SNAP = {'partners': [{'call': 'MD2BBX', 'state': 'send', 'progress': '3/9', 'q_pn': 2, 'q_bl': 7,
                      'next_ts': 0, 'last_ts': 1_800_000_000, 'last_ok': True, 'errors': 0},
                     {'call': 'md3bbx', 'state': 'idle', 'q_pn': 0, 'q_bl': 0, 'last_ts': 1_800_000_000,
                      'last_ok': False, 'errors': 4}]}


class Model(unittest.TestCase):
    def test_texts_in_11_languages(self):
        for key, row in STR_TABLE_FWDQ_P120.items():
            self.assertEqual(len(row), 11, key)
            self.assertTrue(all(row), key)
        for _k, text_key, _w in plm.COLS:
            self.assertTrue(text_key in STR_TABLE_FWDQ_P120 or text_key.startswith('bbs_p_col_'), text_key)

    def test_rows_by_port_then_call_every_partner(self):
        rows = plm.rows(FWD, SNAP, EN)
        self.assertEqual([r[0] for r in rows], ['MD2BBX', 'MD5BBX', 'MD3BBX'])
        call, port, state, q, err = rows[0][1]
        self.assertEqual((call, port, q, err), ('MD2BBX', '1', '2/7', ''))
        self.assertIn('sending 3/9', state)                                     # the word, never colour alone
        self.assertEqual(rows[0][2], ('up',))
        self.assertEqual(rows[2][1][4], '4')

    def test_partner_without_snapshot_is_shown(self):
        rows = plm.rows(FWD, {}, EN)
        self.assertEqual(len(rows), 3)                                           # counter: none left out
        self.assertEqual(rows[1][1], ('MD5BBX', '1', '-', '-', '-'))
        self.assertEqual(plm.rows({}, None, EN), [])
        # GCV-37: a frozen local snapshot (mappingproxy, tuples)
        from core.ui_port.plain import plain
        from core.ui_port.queries import freeze
        self.assertEqual(plm.rows(freeze(plain(FWD)), freeze(plain(SNAP)), EN), plm.rows(FWD, SNAP, EN))


class Layout(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            raise unittest.SkipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        from gui.guiMain import ui_access
        from tests.bbs_fwdq_fake import FwdQFake, icons
        for p in (mock.patch.object(ui_access, 'snapshot', lambda _o, name: SNAP if name == 'bbs.state' else None),):
            p.start()
            self.addCleanup(p.stop)
        self.fake = FwdQFake(n_partners=3, ports=(1,), n_queue=4).start(self)
        self.root_win = SimpleNamespace(main_win=self.root, toplevel_manager=SimpleNamespace(bbs_win=None),
                                        style=None, guiIcon=icons())

    def test_queue_bar_above_the_list_and_a_partner_list(self):
        from tests.bbs_fwdq_window import FwdQWindow
        win = FwdQWindow(self.root_win)
        self.addCleanup(win.destroy)
        self.root.update_idletasks()
        bar = win._note_label.master.master.pack_slaves()
        tree_at = bar.index(win._tree)
        btn_bar = next(w for w in bar[:tree_at] if any(isinstance(c, ttk_button()) for c in w.winfo_children()))
        self.assertEqual(btn_bar.pack_info()['side'], 'top')                   # above, not right of the list
        win.select_tab('routes')
        win._update_routes()
        self.assertIsInstance(win._plist, __import__('tkinter.ttk', fromlist=['Treeview']).Treeview)
        self.assertFalse(hasattr(win, '_bbs_box') or hasattr(win, '_port_box'))  # the comboboxes are gone
        self.assertEqual(len(win._plist.get_children()), 3)


def ttk_button():
    from tkinter import ttk
    return ttk.Button


if __name__ == '__main__':
    unittest.main()
