import cli  # noqa: F401  (import order: avoids circular imports)
""" KOORDINATION>GUI-281 (R80): the GUI share of BBS T3/T4/T6.

T3 (bbs_forward.md 3.8.1): the forward queue window marks a row with a reroute note (bbs.fwd_queue_page notes) and
says it in words for the chosen row - also the case "the new partner refused too": an 'R' row with only
rerouted_from, no second reroute (undeliverable); the message center's way line shows route_why.auto_reroute.
T4 (bbs_netx.md 3.11.2): the WP dialog sends bbs.wp_ask_start / cancel / restart with a result and shows the
counters of bbs.wp_ask_state. T6 (bbs_forward.md 3.8.2): the hint dialog lists bbs.noroute_hints with the subject
from the window's queue table. Every new text in 11 languages. """
import os
import tkinter as tk
import unittest
from unittest import mock

from fnc.str_fnc import get_strTab
from gui.bbs_gui import bbs_t346_model as t346
from gui.msgcenter import way_model as wy
from tests.display_ok import display_ok

BID = '123_MD2BOX'


def _en(key):
    return get_strTab(key, 1)


class TestT3Model(unittest.TestCase):
    def test_mark(self):
        self.assertEqual(t346.note_mark({'refused_by': 'MD2AAA'}), t346.MARK)
        self.assertEqual(t346.note_mark({'rerouted_from': 'MD2AAA'}), t346.MARK)
        self.assertEqual(t346.note_mark({}), '')
        self.assertEqual(t346.note_mark(None), '')

    def test_refused_row_names_the_new_partner(self):
        rows = [(BID, 'MD2AAA', {'refused_by': 'MD2AAA'}), (BID, 'MD3BBB', {'rerouted_from': 'MD2AAA'})]
        text = t346.note_text({'refused_by': 'MD2AAA'}, 'R', BID, rows, _en)
        self.assertIn('MD2AAA', text)
        self.assertIn('MD3BBB', text)
        self.assertEqual(text, _en('bbs_fq_rr_refused_over').format('MD2AAA', 'MD3BBB'))

    def test_refused_row_without_a_new_one(self):
        text = t346.note_text({'refused_by': 'MD2AAA'}, 'R', BID, [(BID, 'MD2AAA', {'refused_by': 'MD2AAA'})], _en)
        self.assertEqual(text, _en('bbs_fq_rr_refused_none').format('MD2AAA'))

    def test_new_row(self):
        self.assertEqual(t346.note_text({'rerouted_from': 'MD2AAA'}, 'F', BID, [], _en),
                         _en('bbs_fq_rr_from').format('MD2AAA'))

    def test_new_partner_refused_too_only_rerouted_from(self):
        """ the 'R' row of the new partner carries only rerouted_from (one reroute per mail): said so """
        text = t346.note_text({'rerouted_from': 'MD2AAA'}, 'R', BID, [], _en)
        self.assertEqual(text, _en('bbs_fq_rr_from_refused').format('MD2AAA'))
        self.assertIn('undeliverable', text)

    def test_no_note(self):
        self.assertEqual(t346.note_text({}, 'F', BID, [], _en), '')

    def test_way_line_of_the_message_center(self):
        over = {'partner': 'MD3BBB', 'reason': '', 'auto_reroute': {'from': 'md2aaa', 'to': 'MD3BBB', 'time': 1}}
        self.assertEqual(wy.why_parts(over, _en)[0], _en('mc_w_rr_over').format('MD2AAA', 'MD3BBB'))
        none = {'auto_reroute': {'from': 'MD2AAA', 'to': '', 'time': 1}}         # refused, no partner now
        self.assertEqual(wy.why_parts(none, _en), [_en('mc_w_rr_none').format('MD2AAA')])
        self.assertEqual(wy.why_parts({'auto_reroute': None}, _en), [])
        self.assertEqual(wy.why_parts({'partner': 'MD3BBB', 'auto_reroute': None, 'reason': ''}, _en), [])


class TestT4T6Model(unittest.TestCase):
    def test_call_pattern_takes_no_line_end(self):
        """ GUI-282: '$' matched before a closing newline - fullmatch takes the whole part only """
        self.assertIsNone(t346.CALL_RE.fullmatch('MD5USR\n'))
        self.assertIsNone(t346.CALL_RE.fullmatch('EA*\n'))
        self.assertIsNotNone(t346.CALL_RE.fullmatch('MD5USR'))

    def test_parse_calls(self):
        self.assertEqual(t346.parse_calls(''), ([], []))
        self.assertEqual(t346.parse_calls('md5usr, EA* ea3*  md5usr'), (['MD5USR', 'EA*', 'EA3*'], []))
        calls, bad = t346.parse_calls('* ?  E*A  MD5USR')
        self.assertEqual(calls, ['MD5USR'])
        self.assertEqual(bad, ['*', '?', 'E*A'])
        many = ' '.join(f'MD3{a}{b}' for a in 'ABCDEFGHIJKL' for b in 'ABCDEFGHIJ')     # 120 calls
        calls, bad = t346.parse_calls(many)
        self.assertEqual(len(calls), t346.CALLS_MAX)
        self.assertTrue(bad)                                    # the rest named, never cut silently

    def test_state_line(self):
        self.assertEqual(t346.state_line(None, _en), _en('bbs_wpa_none'))
        line = t346.state_line({'kind': 'all', 'requests': 3, 'open': True, 'done': 2, 'no_answer': 1, 'cut': 0,
                                'todo': 34, 'start': 1.0, 'ended': 0, 'next': 0}, _en)
        self.assertIn('all: 3 requests', line)
        self.assertIn(_en('bbs_wpa_open'), line)
        self.assertNotIn('MD', line)                            # counters only, never calls

    def test_hint_rows_subject_from_the_queue(self):
        hints = [{'bid': 'H1', 'answers': BID, 'box': 'md4box', 'time': 0, 'pattern': '', 'why': 'subject'},
                 {'bid': 'H2', 'answers': 'X9', 'box': 'MD5BOX', 'time': 0, 'pattern': '', 'why': 'odd'}]
        subjects = t346.subjects_of([['f', BID, 'a', 'b', 'c', 'd', 'e', 'P', 'Hello there']], 1, 8)
        rows = t346.hint_rows(hints, subjects, _en)
        self.assertEqual(rows[0][2], _en('bbs_nr_answer').format('X9', 'MD5BOX'))    # newest first, BID without
        self.assertEqual(rows[1][2], _en('bbs_nr_answer').format('Hello there', 'MD4BOX'))
        self.assertEqual(rows[1][3], _en('bbs_nr_why_subject'))
        self.assertEqual(rows[0][3], 'odd')

    def test_every_text_in_eleven_languages(self):
        keys = [k for k in ('bbs_fq_rr_refused_over', 'bbs_fq_rr_refused_none', 'bbs_fq_rr_from',
                            'bbs_fq_rr_from_refused', 'bbs_fq_wp_btn', 'bbs_fq_hints_btn', 'bbs_wpa_title',
                            'bbs_wpa_partner', 'bbs_wpa_calls', 'bbs_wpa_start', 'bbs_wpa_cancel', 'bbs_wpa_restart',
                            'bbs_wpa_close', 'bbs_wpa_state', 'bbs_wpa_none', 'bbs_wpa_open', 'bbs_wpa_ended',
                            'bbs_wpa_next', 'bbs_wpa_kind_all', 'bbs_wpa_kind_calls', 'bbs_wpa_busy', 'bbs_wpa_done',
                            'bbs_wpa_failed', 'bbs_wpa_bad', 'bbs_wpa_note', 'bbs_nr_title', 'bbs_nr_answer',
                            'bbs_nr_col_time', 'bbs_nr_col_box', 'bbs_nr_col_text', 'bbs_nr_col_why', 'bbs_nr_empty',
                            'bbs_nr_refresh', 'bbs_nr_note', 'mc_w_rr_over', 'mc_w_rr_none')]
        keys += [f'bbs_nr_why_{w}' for w in t346.WHY_KEYS]
        for key in keys:
            texts = [get_strTab(key, lang, warning=False) for lang in range(11)]
            self.assertTrue(all(t and t != key for t in texts), key)
            self.assertGreaterEqual(len(set(texts)), 6, key)    # translated, not the English text nine times


class TestPageNotes(unittest.TestCase):
    def test_the_reader_keeps_the_notes_per_row(self):
        from gui.bbs_gui import bbs_pages
        pages = [{'rows': [[1], [2]], 'notes': [{}, {'refused_by': 'MD2AAA'}], 'more': True},
                 {'rows': [[3]], 'more': False}]                # a page without notes: {} per row

        def ask_soon(_owner, _name, done, **_args):
            done(True, '', pages.pop(0))
            return -1
        with mock.patch.object(bbs_pages, 'ask_soon', ask_soon):
            reader = bbs_pages.PageReader(object(), 'bbs.fwd_queue_page', 2, 5)
            got = []
            reader.start({}, done=lambda rows, _page: got.append(rows))
        self.assertEqual(got, [[[1], [2], [3]]])
        self.assertEqual(reader.notes, [{}, {'refused_by': 'MD2AAA'}, {}])


def _queue_row(fwd_id, partner, flag):
    return [fwd_id, BID, 'MD2USR', 'MD2BOX', 'MD5USR', 'MD5BOX', partner, 'P', 'Hello', 100, flag, '']


class TestQueueWindowNotes(unittest.TestCase):
    """ the window's own methods on a stand-in (the whole window needs a core) """
    def stand_in(self):
        from tests.bbs_fwdq_window import FwdQWindow as BBS_fwd_Q
        win = mock.Mock(spec=['_data', '_tree_data', '_fwd_q_filter_var', '_fwd_Q_icon_tab', '_format_tree_data',
                              '_update_tree', '_last_sort', '_selected_fwdid', '_note_label', '_getTabStr', '_tree'])
        win._data, win._tree_data, win._last_sort = [], [], {}
        win._fwd_q_filter_var.get.return_value = ' all'
        win._fwd_Q_icon_tab = {}
        win._getTabStr = _en
        win._format_tree_data = lambda: BBS_fwd_Q._format_tree_data(win)
        return BBS_fwd_Q, win

    def test_mark_and_text(self):
        cls, win = self.stand_in()
        rows = [_queue_row(f'{BID}-MD2AAA', 'MD2AAA', 'R'), _queue_row(f'{BID}-MD3BBB', 'MD3BBB', 'R')]
        cls._show_queue(win, rows, True, [{'refused_by': 'MD2AAA'}, {'rerouted_from': 'MD2AAA'}])
        flags = [values[8] for values, _image in win._tree_data]
        self.assertEqual(flags, ['R' + t346.MARK, 'R' + t346.MARK])
        win._selected_fwdid = [f'{BID}-MD3BBB']
        cls._show_note(win)
        win._note_label.configure.assert_called_with(text=_en('bbs_fq_rr_from_refused').format('MD2AAA'))
        win._selected_fwdid = [f'{BID}-MD2AAA']
        cls._show_note(win)
        win._note_label.configure.assert_called_with(text=_en('bbs_fq_rr_refused_over').format('MD2AAA', 'MD3BBB'))
        win._selected_fwdid = [f'{BID}-MD2AAA', f'{BID}-MD3BBB']       # several: nothing
        cls._show_note(win)
        win._note_label.configure.assert_called_with(text='')

    def test_without_notes_as_before(self):
        cls, win = self.stand_in()
        cls._show_queue(win, [_queue_row('1', 'MD2AAA', 'F')], True)
        self.assertEqual(win._tree_data[0][0][8], 'F')


@unittest.skipUnless(display_ok(), 'needs a display (xvfb)')
class TestDialogs(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def test_wp_dialog(self):
        from gui.bbs_gui import guiBBS_wp_ask as W
        state = {'MD2AAA': {'kind': 'calls', 'requests': 1, 'open': True, 'done': 0, 'no_answer': 0, 'cut': 0,
                            'todo': 0, 'start': 1.0, 'ended': 0, 'next': 0}}
        sent = []

        def call(_owner, name, done, **args):
            sent.append((name, args))
            done(True, '', name != 'bbs.wp_ask_start' or bool(args['calls']))   # [] = all: one runs already
            return 7, ''
        answers = {W.SWITCH_QUERY: {'box': {'wp_ask': True}}}               # R83 F5: WP queries switched on

        def ask(_o, name, done, **_a):
            done(True, '', answers.get(name, state))
            return -1
        with mock.patch.object(W, 'ask_soon', ask), \
                mock.patch.object(W.ui_access, 'core_call_result_try', call):
            dlg = W.WpAskDialog(self.root, self.root, partners=lambda: ['MD2AAA', 'MD3BBB'], lang=1)
            self.addCleanup(dlg.close)
            self.assertEqual(dlg.partner_var.get(), 'MD2AAA')
            self.assertIn('calls: 1 requests', dlg.state_label.cget('text'))
            dlg.calls_var.set('md5usr EA*')
            self.assertTrue(dlg.send('start'))
            self.assertEqual(sent[-1], ('bbs.wp_ask_start', {'partner': 'MD2AAA', 'calls': ['MD5USR', 'EA*']}))
            self.assertEqual(dlg.result_label.cget('text'), _en('bbs_wpa_done').format('MD2AAA'))
            dlg.calls_var.set('')
            dlg.send('start')
            self.assertEqual(dlg.result_label.cget('text'), _en('bbs_wpa_busy').format('MD2AAA'))
            dlg.calls_var.set('* ?')
            self.assertFalse(dlg.send('start'))                 # nothing sent for a bad line
            self.assertEqual(len(sent), 2)
            dlg.partner_var.set('MD3BBB')
            self.assertEqual(dlg.state_label.cget('text'), _en('bbs_wpa_none'))
            dlg.send('cancel')
            dlg.send('restart')
            self.assertEqual(sent[-2:], [('bbs.wp_ask_cancel', {'partner': 'MD3BBB'}),
                                         ('bbs.wp_ask_restart', {'partner': 'MD3BBB'})])

    def test_wp_dialog_refused(self):
        from gui.bbs_gui import guiBBS_wp_ask as W
        with mock.patch.object(W, 'ask_soon', lambda _o, _n, done, **_a: done(False, 'x') or -1), \
                mock.patch.object(W.ui_access, 'core_call_result_try', lambda *_a, **_k: (0, 'no connection')):
            dlg = W.WpAskDialog(self.root, self.root, partners=lambda: ['MD2AAA'], lang=1)
            self.addCleanup(dlg.close)
            self.assertFalse(dlg.send('cancel'))
            self.assertEqual(dlg.result_label.cget('text'), _en('bbs_wpa_failed').format('no connection'))

    def test_hint_dialog(self):
        from gui.bbs_gui import guiBBS_noroute as N
        hints = [{'bid': 'H1', 'answers': BID, 'box': 'MD4BOX', 'time': 0, 'pattern': '', 'why': 'subject'}]
        with mock.patch.object(N, 'ask_soon', lambda _o, _n, done, **_a: done(True, '', hints) or -1):
            dlg = N.NorouteHintsDialog(self.root, self.root, subjects=lambda: {BID: 'Hello'}, lang=1)
            self.addCleanup(dlg.close)
        rows = [dlg.tree.item(i, 'values') for i in dlg.tree.get_children()]
        self.assertEqual(rows[0][2], _en('bbs_nr_answer').format('Hello', 'MD4BOX'))
        self.assertEqual(dlg.empty_label.cget('text'), '')
        with mock.patch.object(N, 'ask_soon', lambda _o, _n, done, **_a: done(True, '', []) or -1):
            dlg.read()
        self.assertEqual(dlg.tree.get_children(), ())
        self.assertEqual(dlg.empty_label.cget('text'), _en('bbs_nr_empty'))


if __name__ == '__main__':
    unittest.main()
