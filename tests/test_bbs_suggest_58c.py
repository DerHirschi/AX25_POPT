"""PRIO 58c: 'Suggest partners' in the BBS settings, partner tab (kernel DEV-BBS: get_partner_suggestions,
set_suggestion_state, partner_model.suggestion_rows). The DB work never runs in the Tk thread; accept only pre-fills
the editor, 'accepted' after the save; decline 3 months; later changes nothing. Calls MD<n>xxx only. Needs xvfb."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import threading
import time
import unittest
from tkinter import ttk
from types import SimpleNamespace
from unittest import mock

from cfg.constant import LANG_IND
from cfg.default_config import getNew_BBS_cfg
from fnc.str_fnc import get_strTab
from tests.test_bbs_settings_bs3 import FakePopt, _partner, _tk_root, wider_fonts
from bbs_settings_link import DirectLink, open_settings_main
from core.ui_port import COMMANDS, QUERIES
from gui.bbs_gui.bbs_settings.bbs_link import OffLink

SMOD = 'gui.bbs_gui.bbs_settings.guiBBS_Suggest'
SUGS = [
    dict(kind='direct', subject='MD5NEW', n=12, days=9, share=0.4, hops=3, saved_hops=2, med_s=600, how='netrom',
         via='MD2BBS', window=30),
    dict(kind='second', subject='#SAX.DEU.EU', n=7, via='MD2BBS', window=30),
    dict(kind='partner_bad', subject='MD4BBS', reasons=['dup'], offers=10, dup=6, connects=0, conn_err=0),
]


def _wait(widget, cond, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        widget.update()
        if cond():
            return True
        time.sleep(0.01)
    return False


def _shown(dlg):
    """ the test root is withdrawn and a transient window of it stays unmapped: fit_report would see nothing """
    dlg.transient('')
    dlg.deiconify()
    dlg.update()
    assert dlg.winfo_ismapped()
    return dlg


class FakeBBS:
    """ records the thread of every DB call (BBS-116: reached only through DirectLink, the facade) """
    def __init__(self, sugs=SUGS):
        self.sugs = sugs
        self.threads = []
        self.states = []
        self.state_ok = True

    def get_partner_states(self):
        return {}

    def get_partner_suggestions(self, now=None):
        self.threads.append(threading.current_thread())
        if isinstance(self.sugs, Exception):
            raise self.sugs
        return list(self.sugs)

    def set_suggestion_state(self, kind, subject, state, text=''):
        self.threads.append(threading.current_thread())
        self.states.append((kind, subject, state))
        return self.state_ok


class _Tab(unittest.TestCase):
    def setUp(self):
        self.root = _tk_root()
        self.addCleanup(self.root.destroy)
        self.cfg = dict(getNew_BBS_cfg(), user='MD1BBS', fwd_bbs_cfg={'MD2BBS': _partner('MD2BBS'),
                                                                      'MD4BBS': _partner('MD4BBS')})
        self.bbs = FakeBBS()
        self.link = DirectLink(self.bbs)
        root_win = SimpleNamespace(style=None, add_win=None, get_bbs_link=lambda: self.link,
                                   get_root_pms_cfg=lambda: self.cfg, flush_routing=lambda: None,
                                   partners_changed=lambda: None)
        from gui.bbs_gui.bbs_settings.guiBBS_Partner_Settings import BBSPartnerSettings
        self.tab = BBSPartnerSettings(ttk.Notebook(self.root), root_win, popt_cfg=FakePopt())
        self.addCleanup(self.tab.destroy_win)

    def open(self):
        self.tab._suggest()
        dlg = self.tab._suggest_win
        self.assertTrue(_wait(dlg, lambda: not dlg.busy()))
        return dlg

    def select(self, dlg, kind):
        iid = next(i for i, r in dlg._rows.items() if r['kind'] == kind)
        dlg._tree.selection_set(iid)
        dlg.update()
        return iid

    def enabled(self, dlg):
        return {a for a, b in dlg._btn.items() if not b.instate(['disabled'])}


class TestList(_Tab):
    def test_rows_and_actions_per_kind(self):
        dlg = self.open()
        self.assertEqual([r['kind'] for r in dlg._rows.values()], ['direct', 'second', 'partner_bad'])
        self.assertEqual(self.enabled(dlg), {'accept', 'decline', 'later'})      # first (direct) selected
        self.select(dlg, 'second')
        self.assertEqual(self.enabled(dlg), {'decline', 'later'})
        self.assertIn('MD2BBS', dlg._detail.cget('text'))                       # full info under the list

    def test_db_only_through_the_core(self):
        # BBS-116: the DB reads and writes are slow facade jobs (the core's worker), the dialog holds no BBS
        dlg = self.open()
        self.select(dlg, 'second')
        dlg._action('decline')
        self.assertTrue(_wait(dlg, lambda: not dlg.busy()))
        self.assertEqual([n for n, _a in self.link.asked if n.startswith('bbs.sugg')],
                         ['bbs.suggestions', 'bbs.suggestion_state'])
        self.assertTrue(QUERIES['bbs.suggestions'].slow and COMMANDS['bbs.suggestion_state'].slow)
        self.assertFalse(hasattr(dlg, '_bbs'))

    def test_one_worker_at_a_time(self):
        self.link.hold = True                                                    # the core still works
        self.tab._suggest()
        dlg = self.tab._suggest_win
        dlg.update()
        self.assertTrue(dlg.busy())
        self.assertFalse(dlg._start(lambda: dlg._link.query_then('bbs.suggestions'), lambda _r: None,
                                    'bbs_suggest_loading'))
        self.assertEqual(self.enabled(dlg), set())
        self.tab._suggest()                                                      # second click: same window
        self.assertIs(self.tab._suggest_win, dlg)
        self.link.release()
        self.assertTrue(_wait(dlg, lambda: not dlg.busy()))
        self.assertEqual(len(self.bbs.threads), 1)

    def test_empty_error_and_no_bbs(self):
        self.bbs.sugs = []
        dlg = self.open()
        self.assertEqual(dlg._msg.cget('text').split(' ', 1)[1], dlg._tr('bbs_suggest_empty'))
        dlg.close()
        self.bbs.sugs = RuntimeError('db gone')
        dlg = self.open()
        self.assertIn('db gone', dlg._msg.cget('text'))
        dlg.close()
        self.tab._link = DirectLink(None)                                        # the BBS is off
        self.tab._suggest()
        dlg = self.tab._suggest_win
        self.assertIn(dlg._tr('bbs_suggest_no_bbs'), dlg._msg.cget('text'))
        self.assertEqual(self.enabled(dlg), set())
        self.assertFalse(dlg.busy())

    def test_closing_while_running_drops_the_result(self):
        self.link.hold = True
        self.tab._suggest()
        dlg = self.tab._suggest_win
        dlg.close()
        self.assertIsNone(self.tab._suggest_win)
        self.link.release()
        self.root.update()                                                       # no callback into a dead window


class TestActions(_Tab):
    def test_later_changes_nothing(self):
        dlg = self.open()
        self.select(dlg, 'second')
        dlg._action('later')
        self.assertEqual([r['kind'] for r in dlg._rows.values()], ['direct', 'partner_bad'])
        self.assertEqual(self.bbs.states, [])

    def test_decline(self):
        dlg = self.open()
        self.select(dlg, 'partner_bad')
        dlg._action('decline')
        self.assertTrue(_wait(dlg, lambda: not dlg.busy()))
        self.assertEqual(self.bbs.states, [('partner_bad', 'MD4BBS', 'declined')])
        self.assertNotIn('partner_bad', [r['kind'] for r in dlg._rows.values()])

    def test_decline_refused_keeps_the_row(self):
        self.bbs.state_ok = False
        dlg = self.open()
        self.select(dlg, 'second')
        dlg._action('decline')
        self.assertTrue(_wait(dlg, lambda: not dlg.busy()))
        self.assertIn('second', [r['kind'] for r in dlg._rows.values()])

    def test_accept_only_for_direct(self):
        dlg = self.open()
        self.select(dlg, 'second')
        dlg._action('accept')
        self.assertNotIn('#SAX.DEU.EU', self.cfg['fwd_bbs_cfg'])
        self.assertFalse(self.tab.accept_suggestion('second', 'MD7XYZ'))

    def test_accept_prefills_saves_nothing_marks_after_save(self):
        dlg = self.open()
        self.select(dlg, 'direct')
        dlg._action('accept')
        self.assertIsNone(self.tab._suggest_win)                                 # closed: the editor is next
        self.assertIn('MD5NEW', self.cfg['fwd_bbs_cfg'])                         # in the window's copy only
        self.assertEqual(self.tab._call, 'MD5NEW')
        self.assertEqual(self.bbs.states, [])                                    # not yet: no save
        self.assertTrue(self.tab.has_changes())
        self.tab.save_config()
        self.tab.saved()
        self.assertTrue(_wait(self.root, lambda: self.bbs.states))
        self.assertEqual(self.bbs.states, [('direct', 'MD5NEW', 'accepted')])
        self.assertIn(('bbs.suggestion_state', {'kind': 'direct', 'subject': 'MD5NEW', 'state': 'accepted'}),
                      self.link.asked)                                       # a slow command, not the Tk thread

    def test_accept_then_delete_before_save_marks_nothing(self):
        dlg = self.open()
        dlg._action('accept')
        with mock.patch('gui.bbs_gui.bbs_settings.guiBBS_Partner_Settings.messagebox.askyesno', return_value=True):
            self.tab._delete()
        self.tab.saved()
        self.root.update()
        time.sleep(0.05)
        self.assertEqual(self.bbs.states, [])

    def test_existing_partner_is_refused(self):
        self.assertFalse(self.tab.accept_suggestion('direct', 'MD2BBS'))
        self.assertEqual(self.tab._accepted, {})


class TestTexts(unittest.TestCase):
    def test_keys_all_languages(self):
        from gui.bbs_gui.bbs_settings import partner_model as pm
        keys = ['bbs_btn_suggest', 'bbs_suggest_title', 'bbs_suggest_hint', 'bbs_suggest_loading',
                'bbs_suggest_empty', 'bbs_suggest_error', 'bbs_suggest_no_bbs', 'close']
        keys += [f'bbs_suggest_col_{c}' for c in ('kind', 'subject', 'info')]
        keys += [f'bbs_suggest_{a}' for a in ('accept', 'decline', 'later')]
        for row in pm.suggestion_rows(SUGS):
            keys += [row['kind_key'], row['info_key']]
        missing = [k for k in keys for lang in (0, 1) if get_strTab(k, lang, warning=False) in ('', k)]
        self.assertEqual(missing, [])
        # translations of DEV-GUI (fcc1542e). The string table fills a missing language with the English text, so
        # untranslated = same as English; words that are the same are listed here (Polish 'region')
        same_word = {('bbs_suggest_col_subject', LANG_IND['PL'])}
        untranslated = [(k, lang) for k in keys if k != 'close' for lang in sorted(LANG_IND.values())
                        if lang > 1 and get_strTab(k, lang, warning=False) == get_strTab(k, 1, warning=False)
                        and (k, lang) not in same_word]
        self.assertEqual(untranslated, [])

    def test_info_text_never_loses_the_row(self):
        from gui.bbs_gui.bbs_settings.guiBBS_Suggest import info_text
        row = dict(info_key='x', info_args=(1, 2))
        self.assertEqual(info_text(row, lambda _k: '{0} of {1}'), '1 of 2')
        self.assertIn('(1, 2)', info_text(row, lambda _k: '{5}'))


class TestFit(unittest.TestCase):
    """ user rule: no main-frame scrolling at 1280x720 and 1536x810, all languages (guiCL_fit) """
    def setUp(self):
        self.root = _tk_root()
        self.addCleanup(self.root.destroy)

    def test_dialog_fits_all_languages(self):
        from gui.bbs_gui.bbs_settings.guiBBS_Suggest import BBSSuggestDialog
        from gui.gui_classes.guiCL_fit import fit_report
        bad = []
        for lang in sorted(LANG_IND.values()):
            holder = ttk.Frame(self.root)                                        # stands for the partner tab
            holder.suggest_closed = lambda: None
            dlg = BBSSuggestDialog(holder, OffLink(), lambda k, _l=lang: get_strTab(k, _l, warning=False))
            dlg._loaded(SUGS * 8)                                                # more rows than fit: list scrolls
            _shown(dlg)
            bad += [dict(r, lang=lang) for r in fit_report(dlg)]
            dlg.destroy()
            holder.destroy()
        self.assertEqual(bad, [], bad)

    def test_dialog_fits_long_translations(self):
        """ texts four times as long (translations to come from DEV-GUI): they wrap, the window stays """
        from gui.bbs_gui.bbs_settings.guiBBS_Suggest import BBSSuggestDialog
        from gui.gui_classes.guiCL_fit import fit_report
        holder = ttk.Frame(self.root)
        holder.suggest_closed = lambda: None
        dlg = BBSSuggestDialog(holder, OffLink(), lambda k: ' '.join([get_strTab(k, 0, warning=False)] * 4))
        dlg._loaded(SUGS)
        rows = fit_report(_shown(dlg))
        dlg.destroy()
        self.assertEqual(rows, [], rows)

    def test_partner_tab_fits_all_languages(self):
        from cfg.popt_config import POPT_CFG
        from gui.bbs_gui.bbs_settings.guiBBS_Settings_Main import BBSSettingsMain
        from gui.gui_classes.guiCL_fit import fit_report
        old = POPT_CFG.get_BBS_cfg()
        self.addCleanup(POPT_CFG.set_BBS_cfg, old)
        POPT_CFG.set_BBS_cfg(dict(getNew_BBS_cfg(), user='MD1BBS', fwd_bbs_cfg={'MD2BBS': _partner('MD2BBS')}))
        bbs = mock.Mock()
        bbs.get_partner_states.return_value = {}
        bbs.get_bid.return_value = 1
        root_win = SimpleNamespace(main_win=self.root, style=ttk.Style(self.root), style_name='default',
                                   toplevel_manager=SimpleNamespace(settings_win=None),
                                   sysMsg_to_monitor=lambda _m: None)
        bad = []
        with mock.patch.object(POPT_CFG, 'get_port_CFGs', return_value=FakePopt().get_port_CFGs()):
            for lang in sorted(LANG_IND.values()):
                with mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang):
                    win = open_settings_main(BBSSettingsMain, root_win, bbs)
                    tab = win._tab_list['fwd_settings']
                    win._tabControl.select(tab)
                    win.update()
                    mine = win._tab_title('fwd_settings').strip()
                    bad += [dict(r, lang=lang) for r in fit_report(win) if r['tab'].startswith(mine)]
                    win.destroy_win()
        self.assertEqual(bad, [], bad)

    def test_wider_fonts(self):
        """ dialog and partner tab with +10 % fonts (DEV-GUI GUI>MULTICAST-11) """
        with wider_fonts(self.root):
            self.test_dialog_fits_all_languages()
            self.test_dialog_fits_long_translations()
            self.test_partner_tab_fits_all_languages()


if __name__ == '__main__':
    unittest.main()
