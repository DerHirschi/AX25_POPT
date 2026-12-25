"""
Security Center C4 – situation tab "Lage" (gui/security/tab_overview.py, sketch SKIZZE_SECURITY_CENTER §3a):
Tk-free model (to-do list from the open notices) and – with a display (xvfb-run) – the tab itself: to do,
seen, cause, latest changes, and an unreadable state never shown as "all fine" (B-0318).
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import shutil
import tempfile
import time
import unittest
from unittest import mock

from gui.security import model
from tests.test_security_gui import TestWindow, S

NOW = 1_800_000_000.0


def _ntc(nid, severity='warn', state='open', last=NOW, area='security', **kw):
    return dict(id=nid, severity=severity, state=state, last=last, area=area, text=f'notice {nid}', **kw)


class TestTodoModel(unittest.TestCase):
    def test_only_open_notices_most_urgent_first(self):
        notices = [_ntc(1, 'info', last=NOW - 10), _ntc(2, 'warn', last=NOW - 50), _ntc(3, 'alarm', last=NOW - 99),
                   _ntc(4, 'warn', last=NOW - 5), _ntc(5, 'alarm', state='seen'), _ntc(6, 'alarm', state='done')]
        rows, more = model.todo_rows(notices, NOW, s=S)
        self.assertEqual([r[0] for r in rows], ['3', '4', '2', '1'])
        self.assertEqual(more, 0)
        self.assertEqual(rows[0][2], (model.NOTICE_SEVERITY_TAG['alarm'],))
        self.assertTrue(rows[0][1][0].startswith(model.NOTICE_STATE_SYMBOL['open']))   # not colour alone

    def test_limit_and_left_out(self):
        rows, more = model.todo_rows([_ntc(i, last=NOW - i) for i in range(14)], NOW, s=S, limit=10)
        self.assertEqual(len(rows), 10)
        self.assertEqual(more, 4)
        self.assertEqual(model.todo_rows([], NOW, s=S), ([], 0))

    def test_count_in_text(self):
        rows, _more = model.todo_rows([_ntc(1, count=3), _ntc(2)], NOW, s=S)
        texts = {r[0]: r[1][3] for r in rows}
        self.assertTrue(texts['1'].endswith('(3×)'))
        self.assertEqual(texts['2'], 'notice 2')

    def test_is_fixable(self):
        self.assertTrue(model.is_fixable(_ntc(1, area='setup', kind='host_key')))
        self.assertTrue(model.is_fixable(_ntc(1, area='setup', kind='off', state='seen')))
        self.assertFalse(model.is_fixable(_ntc(1, area='setup', kind='host_key', state='done')))
        self.assertFalse(model.is_fixable(_ntc(1, area='setup', kind='whatever')))
        self.assertFalse(model.is_fixable(_ntc(1, area='bbs', kind='off')))
        self.assertFalse(model.is_fixable(None))

    def test_texts_in_every_language(self):
        from cfg.string_tab_security import STR_TABLE_SECURITY
        for key in ('sec_lage_todo', 'sec_lage_nothing_todo', 'sec_lage_todo_more', 'sec_lage_changes',
                    'sec_lage_no_changes', 'sec_lage_unreadable', 'sec_tab_overview'):
            texts = STR_TABLE_SECURITY[key]
            self.assertEqual(len(texts), 11, key)
            self.assertNotEqual(texts[2], texts[1], key)      # translated, not the English fallback
        for text in STR_TABLE_SECURITY['sec_lage_todo_more']:
            self.assertEqual(text.format(7).count('7'), 1)


class TestLageTab(TestWindow):
    """ the window of test_security_gui with its engine; only the situation tab is tested here """
    def _show(self):
        self.win.show('overview')
        return self.win.tabs['overview']

    # the tests of the base class run in test_security_gui already
    def test_open_events_filters_service(self): pass        # noqa: E704
    def test_tab_order(self): pass                          # noqa: E704
    def test_schema_tab_left_out_if_frame_fails(self): pass  # noqa: E704
    def test_schema_tab_after_overview(self): pass          # noqa: E704
    def test_every_tab_fills(self): pass                    # noqa: E704
    def test_c2_notice_tab_acknowledge_and_cause(self): pass  # noqa: E704

    def test_todo_seen_and_cause(self):
        tab = self._show()
        nid = self.sec.notice('bbs', 'login_fail', severity='alarm', text='3 failed logins of MD1ABC',
                              ref='call:MD1ABC')
        self.assertTrue(self.wait(lambda: tab._todo.tree.exists(str(nid))))
        self.assertEqual(tab._todo.tree.get_children()[0], str(nid))             # alarm first
        self.assertEqual(str(tab._fix_btn.cget('state')), 'disabled')            # not a setup hint
        tab._todo.tree.selection_set(str(nid))
        tab._todo_cause()
        self.assertIs(self.win.visible_tab(), self.win.tabs['calls'])
        tab = self._show()
        tab._todo.tree.selection_set(str(nid))
        tab._todo_seen()
        self.assertTrue(self.wait(lambda: self.eng.notices.get(nid)['state'] == 'seen'))
        self.assertTrue(self.wait(lambda: not tab._todo.tree.exists(str(nid))))   # seen = no longer to do

    def test_nothing_to_do_and_more(self):
        tab = self._show()
        for nid in [n['id'] for n in self.eng.notices.list() if n.get('state') == 'open']:
            self.eng.notices.set_state([nid], 'done', who='test')
        self.eng.publish_snapshot()
        self.assertTrue(self.wait(lambda: tab._todo_note.cget('text') == model.tr('sec_lage_nothing_todo')))
        for i in range(model.TODO_LIMIT + 3):
            self.sec.notice('test', f'kind{i}', text=f'notice {i}')
        self.assertTrue(self.wait(lambda: tab._todo_note.cget('text') == model.tr('sec_lage_todo_more').format(3)))
        self.assertEqual(len(tab._todo.tree.get_children()), model.TODO_LIMIT)

    def test_fixable_hint_asks_first(self):
        tab = self._show()
        nid = self.sec.notice('setup', 'host_key', text='host key missing')
        self.assertTrue(self.wait(lambda: tab._todo.tree.exists(str(nid))))
        tab._todo.tree.selection_set(str(nid))
        tab._update_fix()
        self.assertEqual(str(tab._fix_btn.cget('state')), 'normal')
        with mock.patch('gui.security.tab_lists.messagebox.askyesno', return_value=False) as ask, \
                mock.patch.object(self.win, 'do') as submit:             # R63 C: security.* commands
            tab._todo_fix()
        ask.assert_called_once()
        submit.assert_not_called()                                               # "no" changes nothing

    def test_latest_changes(self):
        tab = self._show()
        self.assertTrue(self.wait(lambda: True))
        self.sec.audit('gui', 'test_change', who='GUI', call='MD3ABC')
        self.assertTrue(self.wait(lambda: len(tab._changes.tree.get_children()) >= 1))
        first = tab._changes.tree.get_children()[0]
        self.assertIn('test_change', tab._changes.tree.item(first, 'values'))
        tab._changes.tree.event_generate('<Button-1>', x=5, y=5)
        tab._changes.tree.event_generate('<ButtonRelease-1>', x=5, y=5)
        tab._changes.tree.event_generate('<Button-1>', x=5, y=5)
        self.root.update()
        self.assertIs(self.win.visible_tab(), self.win.tabs['audit'])            # double click -> full audit

    def test_unreadable_state_is_not_all_fine(self):
        tab = self._show()
        with mock.patch.object(model, 'todo_rows', side_effect=RuntimeError('broken')):
            tab.update_snapshot({'status': {'running': True, 'enabled': True}, 'notices': [_ntc(1)]})
        self.assertEqual(tab._state.cget('text'), model.tr('sec_lage_unreadable'))
        self.assertEqual(tab._state_sym.cget('text'), model.STATE_SYMBOL['down'])
        # back to normal with the next good snapshot
        tab.update_snapshot({'status': {'running': True, 'enabled': True}})
        self.assertNotEqual(tab._state.cget('text'), model.tr('sec_lage_unreadable'))

    def test_fact_click_opens_tab(self):
        tab = self._show()
        self.assertTrue(self.wait(lambda: True))
        lab, _val = tab._facts[0]
        lab.event_generate('<Button-1>')
        self.root.update()
        self.assertIs(self.win.visible_tab(), self.win.tabs['bans'])



class TestRulesSubTabs(TestLageTab):
    """ B-0400: the rules tab has three sub tabs instead of a scrolling main frame """
    def test_fact_click_opens_tab(self): pass                # noqa: E704  (runs in TestLageTab)
    def test_todo_seen_and_cause(self): pass                 # noqa: E704
    def test_nothing_to_do_and_more(self): pass              # noqa: E704
    def test_fixable_hint_asks_first(self): pass             # noqa: E704
    def test_latest_changes(self): pass                      # noqa: E704
    def test_unreadable_state_is_not_all_fine(self): pass    # noqa: E704

    def test_sub_tabs_and_own_call_path(self):
        from gui.security.tab_rules import SUB_TABS
        self.win.show('rules', section='system')                    # Rules > System > Measure (own calls)
        tab = self.win.tabs['rules']
        self.assertTrue(self.wait(lambda: tab._loaded))
        self.assertEqual(tab._sub.select(), str(tab._pages['system']))
        self.assertEqual([tab._sub.tab(p, 'text') for p in tab._sub.tabs()],
                         [model.tr(f'sec_rules_sub_{k}') for k in SUB_TABS])

    def test_main_frame_does_not_scroll(self):
        try:
            from gui.gui_classes import guiCL_fit as fit
        except ImportError:
            self.skipTest('guiCL_fit not in this base yet (feature/gui)')
        self.win.show('rules')
        tab = self.win.tabs['rules']
        self.assertTrue(self.wait(lambda: tab._loaded))
        top = self.win._window
        for size in ('1280x720', '1536x810'):
            top.geometry(size)
            top.update()
            for key in ('rules', 'protect', 'system'):
                tab.show_sub(key)
                top.update()
                self.assertEqual(fit.overflow(top), [], (size, key))

if __name__ == '__main__':
    unittest.main()
