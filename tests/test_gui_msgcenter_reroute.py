"""R50 (KOORDINATION>GUI-158): PRIO 86 stage B in the message center - the 'why' of DEV-BBS' route_why in the way
line (reason, via/hops, hold rule; learned_at only once given) and the one-time dialog 'reroute...' (partner choice,
the answer key as text, no dead button). Fit at 1280x720 / 1536x810, 11 languages, +10 % fonts. Calls MD<n>xxx only.
The window part needs a display (xvfb)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from unittest import mock

from fnc.str_fnc import get_strTab
from gui.msgcenter import folder_model as fm
from gui.msgcenter import way_model as wy
from log_assert import assert_no_logs

import test_bbs_settings_bs3 as _bs3
import test_gui_msgcenter_window as _mw
import test_gui_msgcenter_way as _way

KEYS = ('mc_w_why_title', 'mc_rr_refused', 'mc_w_via', 'mc_w_hops', 'mc_w_learned', 'mc_w_hold_rule', 'mc_a_reroute', 'mc_tip_reroute', 'mc_rr_title',
        'mc_rr_mail', 'mc_rr_partner', 'mc_rr_do', 'mc_rr_once', 'mc_rr_none')
WHY = {'bid': '9_MD1BBS', 'partner': 'MD2BBS', 'reason': 'auto_path', 'rule': 'auto_path', 'arg': 'low hops',
       'via': 'md3bbs', 'hops': 3, 'learned_at': None, 'hold_rule': None, 'picks': ['MD2BBS'],
       'queued': [{'fwd_id': '9', 'partner': 'MD2BBS', 'flag': 'F'}],
       'candidates': [{'partner': 'MD4BBS', 'reason': 'on_path', 'arg': ''},
                      {'partner': 'MD6BBS', 'reason': 'no_rule', 'arg': ''},
                      {'partner': 'MD7BBS', 'reason': 'rule_bbs', 'arg': 'MD5BBS'}]}


def _en(key):
    return get_strTab(key, 1)


class TestModel(unittest.TestCase):
    def test_why_parts(self):
        parts = wy.why_parts(WHY, _en)
        self.assertEqual(parts[0], f"{_en('bbs_rw_auto_path')} (low hops)")
        self.assertEqual(parts[1], 'via MD3BBS (3 hops)')
        self.assertEqual(len(parts), 2)                         # learned_at None, no hold rule: not shown
        more = wy.why_parts(dict(WHY, learned_at='21.12.', hold_rule=0, via='', hops=None), _en)
        self.assertIn('learned 21.12.', more)
        self.assertIn('hold rule 1 matches', more)
        self.assertEqual(wy.why_parts({}, _en), [])
        self.assertEqual(wy.why_parts(dict(WHY, hold_rule=False, via=''), _en), [parts[0]])   # bool is no index

    def test_manual(self):
        why = dict(WHY, reason='manual', rule='manual', arg='', via='', hops=None)
        self.assertEqual(wy.why_parts(why, _en), [_en('bbs_rw_manual')])

    def test_choices_picks_first_never_current(self):
        why = dict(WHY, picks=['MD7BBS'])
        calls = [p for p, _l in wy.reroute_choices(why, 'md2bbs', _en)]
        self.assertEqual(calls, ['MD7BBS', 'MD4BBS', 'MD6BBS'])
        label = dict(wy.reroute_choices(why, 'MD2BBS', _en))['MD7BBS']
        self.assertEqual(label, f"MD7BBS – {_en('bbs_rw_rule_bbs')} (MD5BBS)")
        self.assertEqual(wy.reroute_choices({}, 'MD2BBS', _en), [])

    def test_can_reroute_only_waiting(self):
        self.assertTrue(wy.can_reroute({'fwd_id': 9, 'flag': 'F'}))
        self.assertTrue(wy.can_reroute({'fwd_id': 9, 'flag': '$'}))
        for row in ({'fwd_id': 9, 'flag': 'SW'}, {'fwd_id': 9, 'flag': 'S='}, {'flag': 'F'}, {}):
            self.assertFalse(wy.can_reroute(row), row)

    def test_answer_texts(self):
        self.assertEqual(wy.reroute_text(True, 'bbs_reroute_ok', _en), _en('bbs_reroute_ok'))
        self.assertEqual(wy.reroute_text(False, 'bbs_rw_on_path', _en), f"Not rerouted: {_en('bbs_rw_on_path')}")
        self.assertEqual(wy.reroute_text(False, 'bbs_reroute_running', _en), _en('bbs_reroute_running'))
        self.assertEqual(wy.reroute_text(False, '', _en), _en('bbs_reroute_failed'))

    def test_texts_in_every_language(self):
        for key in KEYS:
            for lang in range(11):
                self.assertNotEqual(get_strTab(key, lang), key, (key, lang))

    def test_every_dev_bbs_key_has_a_text(self):
        from bbs import bbs_route_why as rw
        for key in rw.REROUTE_KEYS + tuple(f'bbs_rw_{r}' for r in rw.TRACE_REASONS):
            for lang in range(11):
                self.assertNotEqual(get_strTab(key, lang), key, (key, lang))

    def test_action_only_in_the_queue_and_with_one_mail(self):
        self.assertIn(fm.A_REROUTE, fm.actions_for('partner:MD2BBS', 1))
        self.assertNotIn(fm.A_REROUTE, fm.actions_for('partner:MD2BBS', 2))
        self.assertNotIn(fm.A_REROUTE, fm.actions_for('hold', 1))


class FakeWriter:
    def __init__(self, answer=(True, 'bbs_reroute_ok')):
        self.answer, self.calls = answer, []

    def reroute(self, fwd_id, partner):
        self.calls.append((fwd_id, partner))
        return self.answer

    def __getattr__(self, name):            # the other write methods: ok
        if name.startswith('_'):
            raise AttributeError(name)
        return lambda *a, **k: (True, '')


class _Why(_way.TestWindow):
    def _queue_win(self, geo=None, why=WHY, writer=None):
        patch = mock.patch.object(_mw.FakeFacade, 'route_why', lambda _self, bid, partner='': dict(why),
                                  create=True)
        patch.start()
        self.addCleanup(patch.stop)
        win = self.open()
        win._write_facade = writer or FakeWriter()
        if geo:
            win.geometry(geo)
        orig = win._facade.read
        win._facade.read = lambda folder, key: dict(_way.QUEUE_MAIL) if folder == 'fwd_q' else orig(folder, key)
        win.show('partner:MD2BBS')
        self.pump(win)
        win._list.selection_set(win._list.get_children()[0])
        self.pump(win, until=lambda: win._mail is not None and win.why)
        win.update()
        return win


class TestWindow(_Why):
    def test_why_in_the_way_line(self):
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            win = self._queue_win()
        text = win._way.cget('text')
        first, second = text.split('\n')                   # the why on a line of its own (cut at the end before)
        self.assertIn(win._getTabStr('mc_w_waiting'), first)
        self.assertTrue(second.startswith(win._getTabStr('mc_w_why_title')))
        self.assertIn(win._getTabStr('bbs_rw_auto_path'), second)
        self.assertIn('MD3BBS', second)
        self.assertNotIn('None', text)

    def test_why_line_not_cut(self):
        """ at 1280x720 (+10 %) the why line of a usual auto path fits the label (test language) """
        from tkinter import font
        with _bs3.wider_fonts(self.root):
            win = self._queue_win('1280x720')
            win.update()
            f = font.nametofont(str(win._way.cget('font') or 'TkDefaultFont'))
            need = max(f.measure(line) for line in win._way.cget('text').split('\n'))
            self.assertLessEqual(need, win._way.winfo_width(), win._way.cget('text'))

    def test_reroute_button_and_dialog(self):
        writer = FakeWriter()
        win = self._queue_win(writer=writer)
        self.assertIn(fm.A_REROUTE, win.folder_buttons())
        self.assertIn(fm.A_REROUTE, win.usable_actions())
        dlg = win.open_reroute()
        self.assertEqual([p for p, _l in dlg.choices], ['MD4BBS', 'MD6BBS', 'MD7BBS'])
        dlg._box.current(2)
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            dlg.do_reroute()
            self.pump(win, until=lambda: dlg.result is not None)
        self.assertEqual(writer.calls, [(9, 'MD7BBS')])
        self.assertEqual(dlg.result, (True, 'bbs_reroute_ok'))
        self.assertEqual(dlg._answer.cget('text'), win._getTabStr('bbs_reroute_ok'))
        self.assertTrue(dlg._do_btn.instate(['!disabled']) is False)   # done: no second move from here

    def test_refused_answer_shown_button_back(self):
        win = self._queue_win(writer=FakeWriter((False, 'bbs_reroute_running')))
        dlg = win.open_reroute()
        dlg.do_reroute()
        self.pump(win, until=lambda: dlg.result is not None)
        self.assertEqual(dlg._answer.cget('text'), win._getTabStr('bbs_reroute_running'))
        self.assertTrue(dlg._do_btn.instate(['!disabled']))

    def test_not_for_a_mail_in_the_send_session(self):
        win = self._queue_win()
        win._rows[0]['flag'] = 'SW'
        win._update_buttons()
        self.assertNotIn(fm.A_REROUTE, win.usable_actions())
        self.assertIsNone(win.open_reroute())

    def test_no_other_partner(self):
        win = self._queue_win(why=dict(WHY, candidates=[]))
        dlg = win.open_reroute()
        self.assertTrue(dlg._do_btn.instate(['disabled']))


class TestFit(_Why):
    def test_queue_and_dialog_fit(self):
        from cfg.constant import LANG_IND
        from cfg.popt_config import POPT_CFG
        from gui.gui_classes import guiCL_fit
        long_why = dict(WHY, candidates=[{'partner': f'MD{i}BBS', 'reason': r, 'arg': 'MD5BBS.#BY.DEU.EU'}
                                         for i, r in enumerate(('rule_all', 'global_block', 'not_balanced',
                                                                'after_pick'), 4)],
                        hold_rule=4, learned_at='21.12. 18:00')
        bad = []
        with _bs3.wider_fonts(self.root):
            for geo in ('1280x720', '1536x810'):
                for lang in sorted(LANG_IND.values()):
                    with mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang):
                        win = self._queue_win(geo, why=long_why)
                        bad += [dict(r, geo=geo, lang=lang) for r in guiCL_fit.fit_report(win)]
                        dlg = win.open_reroute()
                        dlg._answer.configure(text=win._getTabStr('bbs_reroute_not_moved'))
                        dlg.update()
                        w, h = dlg.winfo_reqwidth(), dlg.winfo_reqheight()
                        if w > 1280 * 0.8 or h > 720 * 0.8:
                            bad.append((geo, lang, 'dialog', w, h))
                        if not dlg.winfo_viewable():
                            bad.append((geo, lang, 'dialog not mapped'))
                        win.destroy_win()
        self.assertEqual(bad, [], bad[:5])


for _name in [n for n in dir(_way.TestWindow) if n.startswith('test')]:
    setattr(_Why, _name, None)

if __name__ == '__main__':
    unittest.main()
