import cli  # noqa: F401  (import order: avoids circular imports)
"""
PRIO 120 rest (KOORDINATION>PLAN-AUTOMATION-61, E4): the row menu of BBS window > Operation > Queue - 'Copy BID',
'Copy sender address', 'Hold' (the core's bbs.hold_by_hand, BBS-295 b: no own hold logic) and 'Fixed route ...'
(the B39 dialog, form preset). Invented calls only.
"""
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from gui.bbs_gui.bbs_window import queue_menu as qm
from gui.msgcenter import write_model as wm

# FWDID, BID, from, from_bbs, to, to_bbs, fwd_bbs, type, sub, size, flag, tx, note
ROWS = [['1_MD3BBX', 'A00001MD1BBX', 'MD1ABC', 'MD1BBX.#BAY.DEU.EU', 'MD2DEF', 'MD2BBX.#NRW.DEU.EU', 'MD3BBX',
         'P', 'hi', '120', 'F', '', {}],
        ['2_MD4BBX', 'A00001MD1BBX', 'MD1ABC', 'MD1BBX.#BAY.DEU.EU', 'MD2DEF', 'MD2BBX.#NRW.DEU.EU', 'MD4BBX',
         'P', 'hi', '120', 'S+', '', {}],
        ['3_MD3BBX', 'B00002MD1BBX', 'MD5GHI', '', 'ALLE', 'DEU', 'MD3BBX', 'B', 'cq', '80', 'SW', '', {}],
        ['4_MD4BBX', 'B00002MD1BBX', 'MD5GHI', '', 'ALLE', 'DEU', 'MD4BBX', 'B', 'cq', '80', 'F', '', {}],
        ['5_MD3BBX', 'C00003MD1BBX', 'MD5GHI', '', 'MD6JKL', '', 'MD3BBX', 'P', 'x', '10', 'S+', '', {}]]


class Host(qm.QueueMenu):
    """ the mixin without Tk: the panel's attributes it needs """
    def __init__(self, rows=ROWS):
        self._data = [list(r) for r in rows]
        self._root_win = object()
        self._hold_job = False
        self.said, self.updates, self.clip = [], [], []
        self.master = SimpleNamespace(open_man_route=mock.Mock(return_value='dlg'))
        self._note_label = SimpleNamespace(configure=lambda text: self.said.append(text))

    def _getTabStr(self, key):
        return {'pl120_hold_ok': 'held {bid}'}.get(key, key)

    def _update_fwdQ_tree(self, force_update=False):
        self.updates.append(force_update)

    def clipboard_clear(self):
        self.clip.clear()

    def clipboard_append(self, text):
        self.clip.append(text)


def items(host, row):
    return [None if i is None else (i[0], i[2]) for i in host.queue_menu_items(row)]


class Model(unittest.TestCase):
    def test_texts_in_11_languages_and_the_borrowed_ones_exist(self):
        from cfg.string_tab_fwdq_p120 import STR_TABLE_FWDQ_P120
        from cfg.string_tab_msgcenter import STR_TABLE_MC as STR_TABLE_MSGCENTER
        for key in ('pl120_route', 'pl120_hold_ok', 'pl120_hold_fail'):
            self.assertEqual(len(STR_TABLE_FWDQ_P120[key]), 11, key)
            self.assertTrue(all(STR_TABLE_FWDQ_P120[key]), key)
        for key in list(qm.HOLD_LABEL.values()) + ['mc_rm_copy_bid', 'mc_rm_copy_from', 'bbs_hbh_running']:
            self.assertIn(key, STR_TABLE_MSGCENTER, key)
        self.assertTrue(all('{bid}' in t for t in STR_TABLE_FWDQ_P120['pl120_hold_ok']))

    def test_hold_state_over_every_partner_row_of_the_bid(self):
        host = Host()
        self.assertEqual(host.hold_state('A00001MD1BBX'), wm.HOLD_OK)          # one open row (F) is enough
        self.assertEqual(host.hold_state('B00002MD1BBX'), wm.HOLD_RUNNING)     # SW on one partner: the core refuses
        self.assertEqual(host.hold_state('C00003MD1BBX'), wm.HOLD_NO_OPEN)     # sent already
        self.assertEqual(host.hold_state(''), wm.HOLD_NO_OPEN)

    def test_menu_lines_and_greying(self):
        host = Host()
        self.assertEqual(items(host, ROWS[0]), [('mc_rm_copy_bid', True), ('mc_rm_copy_from', True), None,
                                                ('mc_a_hold', True), None, ('pl120_route', True)])
        self.assertEqual(items(host, ROWS[3])[3], ('mc_rm_hold_running', False))
        self.assertEqual(items(host, ROWS[4])[3], ('mc_rm_hold_no_fwd', False))
        self.assertEqual(items(host, [])[0:2], [('mc_rm_copy_bid', False), ('mc_rm_copy_from', False)])
        host._hold_job = True                                                   # one hold at a time
        self.assertEqual(items(host, ROWS[0])[3], ('mc_a_hold', False))

    def test_copy_bid_and_sender_from_the_row_data(self):
        host = Host()
        for line in host.queue_menu_items(ROWS[0])[:2]:
            line[1]()
            self.assertEqual(len(host.clip), 1)
        self.assertEqual(host.clip, ['MD1ABC@MD1BBX.#BAY.DEU.EU'])
        self.assertEqual(qm.QueueMenu.row_sender(ROWS[2]), 'MD5GHI')            # no box: the call alone
        self.assertTrue(host.copy_text('A00001MD1BBX'))
        self.assertEqual(host.clip, ['A00001MD1BBX'])
        self.assertFalse(host.copy_text(''))

    def test_route_preset_target_box_or_call(self):
        host = Host()
        self.assertEqual(qm.QueueMenu.row_route(ROWS[0]), ('bbs', 'MD2BBX'))
        self.assertEqual(qm.QueueMenu.row_route(ROWS[2]), ('bbs', 'DEU'))
        self.assertEqual(qm.QueueMenu.row_route(ROWS[4]), ('call', 'MD6JKL'))
        self.assertEqual(host.queue_menu_items(ROWS[0])[5][1](), 'dlg')
        host.master.open_man_route.assert_called_once_with('bbs', 'MD2BBX')
        host.master = SimpleNamespace()                                         # outside the BBS window: nothing
        self.assertIsNone(host.open_route('bbs', 'MD2BBX'))


class Hold(unittest.TestCase):
    def call(self, job=7):
        sent = []

        def fake(_owner, name, done, **args):
            sent.append((name, args, done))
            return job
        return sent, mock.patch.object(qm.ui_access, 'core_call_then', fake)

    def test_hold_calls_the_core_query_once(self):
        host = Host()
        sent, patch = self.call()
        with patch:
            self.assertTrue(host.hold_bid('A00001MD1BBX'))
            self.assertFalse(host.hold_bid('A00001MD1BBX'))                     # the job runs: no second one
        self.assertEqual([(n, a) for n, a, _d in sent], [('bbs.hold_by_hand', {'bids': ['A00001MD1BBX']})])
        sent[0][2](True, None)
        self.assertEqual(host.said, ['held A00001MD1BBX'])
        self.assertEqual(host.updates, [True])
        self.assertFalse(host._hold_job)

    def test_refusal_of_the_core_in_words(self):
        host = Host()
        sent, patch = self.call()
        with patch:
            host.hold_bid('A00001MD1BBX')
        sent[0][2](False, "JobFailed: 'bbs_hbh_running'")
        self.assertEqual(host.said, ['bbs_hbh_running'])
        self.assertEqual(host.updates, [])
        self.assertEqual(qm.refusal_key('step_up: no password'), '')

    def test_greyed_states_send_nothing_and_a_refused_send_says_so(self):
        host = Host()
        sent, patch = self.call(job=0)
        with patch:
            self.assertFalse(host.hold_bid('B00002MD1BBX'))                     # SW: no call
            self.assertFalse(host.hold_bid('C00003MD1BBX'))
            self.assertEqual(sent, [])
            self.assertFalse(host.hold_bid('A00001MD1BBX'))                     # no client: refused at once
        self.assertEqual(host.said, ['pl120_hold_fail'])
        self.assertFalse(host._hold_job)

    def test_no_own_hold_logic(self):
        import inspect
        src = inspect.getsource(qm)
        for word in ('bbs_hold_by_hand', 'bbs.msg_dequeue', 'bbs.fwd_q_delete', 'hold_apply'):
            self.assertNotIn(word, src)


class InPanel(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            raise unittest.SkipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        from tests.bbs_fwdq_fake import FwdQFake, icons
        self.fake = FwdQFake(n_partners=3, ports=(1,), n_queue=4).start(self)
        self.root_win = SimpleNamespace(main_win=self.root, toplevel_manager=SimpleNamespace(bbs_win=None),
                                        style=None, guiIcon=icons())

    def test_right_click_on_a_row_selects_it_and_shows_the_menu(self):
        from gui.bbs_gui.guiBBS_fwd_q import FwdQPanel
        from tests.bbs_fwdq_window import FwdQWindow
        self.assertTrue(issubclass(FwdQPanel, qm.QueueMenu))
        win = FwdQWindow(self.root_win)
        self.addCleanup(win.destroy)
        win._show_queue([r[:12] for r in ROWS], force_update=True)
        self.root.update()
        first = win._tree.get_children()[0]
        win._tree.see(first)
        self.root.update()
        _x, y, _w, h = win._tree.bbox(first)
        shown = []
        with mock.patch.object(qm, 'popup_menu', lambda menu, *_xy: shown.append(menu)):
            win._queue_menu_at(SimpleNamespace(y=y + h // 2, x_root=0, y_root=0))
        self.assertEqual(win._tree.selection(), (first,))
        self.assertEqual(len(shown), 1)
        labels = [shown[0].entrycget(i, 'label') for i in range(shown[0].index('end') + 1)
                  if shown[0].type(i) == 'command']
        self.assertEqual(len(labels), 4)
        with mock.patch.object(qm, 'popup_menu', lambda *_a: shown.append('again')):
            win._queue_menu_at(SimpleNamespace(y=10_000, x_root=0, y_root=0))   # below the rows: no menu
        self.assertEqual(len(shown), 1)


if __name__ == '__main__':
    unittest.main()
