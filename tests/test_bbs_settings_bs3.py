"""PRIO 68 BS3: BBS settings, tab Partner (list + editor on partner_model of DEV-BBS). Matrix 3.4, 3.8, 3.9, 3.11-3.16,
2.13 (DEV-BBS/berichte/TESTMATRIX_BBS_EINSTELLUNGEN.md). Calls MD<n>xxx only. Needs a display (xvfb)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import contextlib
import tkinter as tk
import unittest
from tkinter import ttk
from types import SimpleNamespace
from unittest import mock

from cfg.default_config import getNew_BBS_cfg, getNew_BBS_FWD_cfg
from bbs_settings_link import DirectLink, open_settings_main
from gui.bbs_gui.bbs_settings.bbs_link import OffLink

MOD = 'gui.bbs_gui.bbs_settings.guiBBS_Partner_Settings'


def _tk_root():
    try:
        root = tk.Tk()
    except tk.TclError as ex:   # no display
        raise unittest.SkipTest(f'no display: {ex}')
    root.withdraw()
    return root


@contextlib.contextmanager
def wider_fonts(root, factor=1.1):
    """ the named Tk fonts +10 % for a fit test (coordination: every window, like test_gui_*_fit), restored after """
    import tkinter.font as tkfont
    from gui.gui_classes import guiCL_fit
    sizes = {}
    for name in guiCL_fit.NAMED_FONTS:
        try:
            sizes[name] = tkfont.Font(root=root, name=name, exists=True).cget('size')
        except tk.TclError:
            continue                # font not in this Tk
    try:
        guiCL_fit.scale_fonts(root, factor)
        yield
    finally:
        for name, size in sizes.items():
            tkfont.Font(root=root, name=name, exists=True).configure(size=size)


def untranslated(keys, same_word=()):
    """ (key, lang) not translated: the string table fills a missing language with the English text, so compare
        with English (ee32072d); same_word lists words that really are the same """
    from cfg.constant import LANG_IND
    from fnc.str_fnc import get_strTab
    return sorted((k, lang) for k in keys for lang in LANG_IND.values()
                  if lang > 1 and get_strTab(k, lang, warning=False) == get_strTab(k, 1, warning=False)
                  and (k, lang) not in set(same_word))


def _partner(call, **kw):
    entry = dict(getNew_BBS_FWD_cfg(), dest_call=call, port_id=0)
    entry.update(kw)
    return entry


class FakePopt:
    def get_port_CFGs(self):
        return {0: {'parm_PortTyp': 'KISSTCP', 'parm_PortName': 'TST2m'}, 3: {'parm_PortTyp': 'AXIP'}}

    def get_stat_CFG_keys(self):
        return ['MD3STA']


class _Base(unittest.TestCase):
    def setUp(self):
        self.root = _tk_root()
        self.addCleanup(self.root.destroy)
        self.cfg = dict(getNew_BBS_cfg(), user='MD1BBS', fwd_bbs_cfg={
            'MD2BBS': _partner('MD2BBS', pn_fwd_h_out=['#HH'], scheduler_cfg={'repeat_min': 7}),
            'MD4BBS': _partner('MD4BBS'),
            'NOCALL': _partner('NOCALL'),
        })
        self.states = {'MD2BBS': dict(state='connected'), 'MD4BBS': dict(state='off')}
        self.bbs = mock.Mock()
        self.bbs.get_partner_states.side_effect = lambda: self.states
        self.events = []
        self.root_win = SimpleNamespace(style=None, add_win=None, get_bbs_link=lambda: DirectLink(self.bbs),
                                        get_root_pms_cfg=lambda: self.cfg,
                                        flush_routing=lambda: self.events.append('flush'),
                                        partners_changed=lambda: self.events.append('changed'))
        from gui.bbs_gui.bbs_settings.guiBBS_Partner_Settings import BBSPartnerSettings
        self.tab = BBSPartnerSettings(ttk.Notebook(self.root), self.root_win, popt_cfg=FakePopt())
        self.addCleanup(self.tab.destroy_win)

    def ask(self, answer):
        return mock.patch(f'{MOD}.ask_string', return_value=answer)

    def yes(self, answer=True):
        return mock.patch(f'{MOD}.messagebox.askyesno', return_value=answer)


class TestList(_Base):
    def test_rows_and_no_nocall(self):
        """ 3.4: the placeholder is dropped on load, never shown """
        self.assertEqual(self.tab._tree.get_children(), ('MD2BBS', 'MD4BBS'))
        self.assertNotIn('NOCALL', self.cfg['fwd_bbs_cfg'])
        self.assertEqual(self.tab._call, 'MD2BBS')

    def test_state_symbol_and_text(self):
        """ 3.9: symbol + text, never colour only """
        from gui.bbs_gui.bbs_settings.guiBBS_Partner_Settings import state_text
        state = self.tab._tree.set('MD2BBS', 'state')
        self.assertTrue(state.startswith('●'), state)
        self.assertGreater(len(state), 2)
        self.assertTrue(state_text('error', str).startswith('✕'))
        self.assertEqual(state_text('', str), '')

    def test_only_changed_rows_set(self):
        """ 3.15: item() only for rows whose values changed """
        with mock.patch.object(self.tab._tree, 'item', wraps=self.tab._tree.item) as item:
            self.tab.refresh_states()
            item.assert_not_called()
            self.states['MD4BBS'] = dict(state='error')
            self.tab._link.on_bbs_changed('status')    # S3.4b point 4: kept until the event (or its age)
            self.tab.refresh_states()
        self.assertEqual([c.args[0] for c in item.call_args_list], ['MD4BBS'])
        self.assertTrue(self.tab._tree.set('MD4BBS', 'state').startswith('✕'))

    def test_destroy_cancels_refresh(self):
        """ 2.13: no state callback after the window is gone """
        self.assertIsNotNone(self.tab._after_id)
        with mock.patch.object(self.tab, 'after_cancel', wraps=self.tab.after_cancel) as cancel:
            self.tab.destroy_win()
        cancel.assert_called_once()
        self.assertIsNone(self.tab._after_id)

    def test_keys_bound(self):
        """ 3.13: Del deletes (asks), Ctrl+N new """
        self.assertTrue(self.tab._tree.bind('<Delete>'))
        self.assertTrue(self.tab._tree.bind('<Control-n>'))

    def test_row_menu_never_deletes(self):
        """ row_menu_model N5: the right-click menu has no delete """
        keys = [e[1] for e in self.tab._row_menu._entries if len(e) > 1]
        self.assertIn('bbs_p_new', keys)
        self.assertIn('bbs_p_rename', keys)
        self.assertNotIn('bbs_p_delete', keys)


class TestEditor(_Base):
    def test_switch_takes_the_form(self):
        self.tab._vars['regio'].set('#hh.deu.eu')
        self.tab._tree.selection_set('MD4BBS')
        self.tab.update()
        self.assertEqual(self.tab._call, 'MD4BBS')
        self.assertEqual(self.cfg['fwd_bbs_cfg']['MD2BBS']['regio'], '#HH.DEU.EU')
        self.assertEqual(self.cfg['fwd_bbs_cfg']['MD2BBS']['pn_fwd_h_out'], ['#HH'])     # routing kept

    def test_changed_form_with_error_keeps_selection(self):
        """ nothing is dropped: wrong input keeps the partner in the editor and says why """
        self.tab._vars['t_o_dead_conn'].set('abc')
        self.tab._tree.selection_set('MD4BBS')
        self.tab.update()
        self.assertEqual(self.tab._call, 'MD2BBS')
        self.assertEqual(self.tab._tree.selection(), ('MD2BBS',))
        self.assertEqual(self.tab._vars['t_o_dead_conn'].get(), 'abc')
        self.assertIn('abc', self.tab._err_label.cget('text'))

    def test_greying_from_model(self):
        """ 3.8: W0RLI -> no bin_mode; not AXIP -> no AXIP address; noConnect -> no schedule, script
            (Via stays open since R48, user: a stale Via must be deletable) """
        self.assertIn('disabled', self.tab._widgets['axip_host'].state())
        self.assertNotIn('disabled', self.tab._widgets['bin_mode'].state())
        self.tab._vars['fwd_mode'].set('W0RLI')
        self.tab._vars['noConnect'].set(True)
        self.tab._update_states()
        self.assertIn('disabled', self.tab._widgets['bin_mode'].state())
        self.assertNotIn('disabled', self.tab._widgets['via_calls'].state())
        self.assertIn('disabled', self.tab._btn_sched.state())
        self.assertIn('disabled', self.tab._btn_script.state())
        axip = next(t for t, p in self.tab._port_choice.items() if p == '3')
        self.tab._vars['port_id'].set(axip)
        self.tab._update_states()
        self.assertNotIn('disabled', self.tab._widgets['axip_host'].state())

    def test_has_changes_and_saved(self):
        """ 3.14: after saving the selection stays on the same partner """
        self.tab._tree.selection_set('MD4BBS')
        self.tab.update()
        self.assertFalse(self.tab.has_changes())
        self.tab._vars['via_calls'].set('md5dig')
        self.assertTrue(self.tab.has_changes())
        self.assertTrue(self.tab.save_config())
        self.assertEqual(self.cfg['fwd_bbs_cfg']['MD4BBS']['via_calls'], ['MD5DIG'])
        self.tab.saved()
        self.assertFalse(self.tab.has_changes())
        self.assertEqual(self.tab._call, 'MD4BBS')
        self.assertEqual(self.tab._tree.selection(), ('MD4BBS',))

    def test_show_field_selects_partner(self):
        self.tab.show_field('MD4BBS.port_id')
        self.assertEqual(self.tab._call, 'MD4BBS')

    def test_schedule_goes_to_its_partner(self):
        with mock.patch(f'{MOD}.PoPT_Set_Scheduler') as sched:
            self.tab._open_schedule()
        sched.assert_called_once_with(self.tab)
        self.assertEqual(self.tab.schedule_config, {'repeat_min': 7})
        self.tab.schedule_config = {'repeat_min': 30}
        self.tab.scheduler_config_save_task()
        self.assertEqual(self.cfg['fwd_bbs_cfg']['MD2BBS']['scheduler_cfg'], {'repeat_min': 30})


class TestPasswordAndAlterPath(_Base):
    def test_pw_state_shown_never_the_password(self):
        from gui.bbs_gui.bbs_settings.guiBBS_Partner_Settings import BBSPartnerSettings
        asked = []
        tab = BBSPartnerSettings(ttk.Notebook(self.root), self.root_win, popt_cfg=FakePopt(),
                                 has_bbs_pw=lambda call: asked.append(call) or call == 'MD2BBS')
        self.addCleanup(tab.destroy_win)
        self.assertTrue(tab._pw_label.cget('text').startswith('●'))
        tab._tree.selection_set('MD4BBS')
        tab.update()
        self.assertTrue(tab._pw_label.cget('text').startswith('▲'))
        self.assertEqual(asked[:2], ['MD2BBS', 'MD4BBS'])
        self.assertNotIn('bbs_pw', tab.form_now())

    def test_window_passes_user_db(self):
        """ BBS-116: yes/no from userdb.bbs_pw_set (never the password); None while the core does not answer """
        from gui.bbs_gui.bbs_settings import guiBBS_Settings_Main as sm
        win = sm.BBSSettingsMain.__new__(sm.BBSSettingsMain)
        entry = SimpleNamespace(bbs_pw='x')
        db = SimpleNamespace(get_entry=lambda call, add_new=False: entry if call == 'MD2BBS' else None)
        win._bbs_link = DirectLink(None, userdb=db)
        check = win.get_has_bbs_pw()
        self.assertTrue(check('MD2BBS-1'))
        self.assertFalse(check('MD4BBS'))
        win._bbs_link = OffLink()                   # the core does not answer: nothing is checked
        self.assertIsNone(win.get_has_bbs_pw())

    def test_alter_path_switch(self):
        from gui.bbs_gui.bbs_settings.bbs_settings_save import tab_of
        self.tab._vars['pn_fwd_alter_path'].set(True)
        self.assertTrue(self.tab.save_config(), self.tab.errors)
        self.assertTrue(self.cfg['fwd_bbs_cfg']['MD2BBS']['pn_fwd_alter_path'])
        self.assertEqual(tab_of('MD2BBS.pn_fwd_alter_path'), 'fwd_settings')
        self.assertEqual(tab_of('MD2BBS.pn_fwd_h_out'), 'routing_settings')


class TestActions(_Base):
    def test_new(self):
        with self.ask('md6bbs'):
            self.tab._new()
        self.assertIn('MD6BBS', self.cfg['fwd_bbs_cfg'])
        self.assertEqual(self.tab._call, 'MD6BBS')
        self.assertEqual(self.events, ['flush', 'changed'])     # 3.12: routing inputs first
        self.assertTrue(self.tab.has_changes())

    def test_new_invalid_or_existing(self):
        before = dict(self.cfg['fwd_bbs_cfg'])
        for answer in ('NOCALL', 'MD2BBS', 'x y'):
            with self.ask(answer):
                self.tab._new()
            self.assertEqual(self.cfg['fwd_bbs_cfg'].keys(), before.keys(), answer)
            self.assertTrue(self.tab._err_label.cget('text'), answer)
        self.assertEqual(self.events, [])

    def test_copy_and_rename(self):
        with self.ask('MD6BBS'):
            self.tab._copy()
        self.assertEqual(self.cfg['fwd_bbs_cfg']['MD6BBS']['pn_fwd_h_out'], ['#HH'])
        with self.ask('MD7BBS'):
            self.tab._rename('MD6BBS')
        self.assertNotIn('MD6BBS', self.cfg['fwd_bbs_cfg'])
        self.assertEqual(self.cfg['fwd_bbs_cfg']['MD7BBS']['scheduler_cfg'], {'repeat_min': 7})
        self.assertEqual(self.tab._call, 'MD7BBS')
        self.assertEqual(self.tab._tree.get_children(), ('MD2BBS', 'MD4BBS', 'MD7BBS'))

    def test_rename_keeps_unsaved_editor_input(self):
        self.tab._vars['regio'].set('#HH.DEU.EU')
        with self.ask('MD8BBS'):
            self.tab._rename()
        self.assertEqual(self.cfg['fwd_bbs_cfg']['MD8BBS']['regio'], '#HH.DEU.EU')

    def test_delete_asks(self):
        """ 3.11: question; with a running forward the question says it takes effect after it """
        with self.yes(False) as ask:
            self.tab._delete()
        self.assertIn('MD2BBS', self.cfg['fwd_bbs_cfg'])
        from fnc.str_fnc import get_strTab
        pending = get_strTab('bbs_p_delete_pending', self.tab._lang, warning=False)
        self.assertIn(pending, ask.call_args[0][1])
        with self.yes(True):
            self.tab._delete()
        self.assertNotIn('MD2BBS', self.cfg['fwd_bbs_cfg'])
        self.assertEqual(self.tab._call, 'MD4BBS')
        self.tab._tree.selection_set('MD4BBS')
        with self.yes(False) as ask:
            self.tab._delete()
        self.assertNotIn(pending, ask.call_args[0][1])          # not connected: no note

    def test_no_partner_left(self):
        for _i in range(2):
            with self.yes(True):
                self.tab._delete()
        self.assertEqual(self.tab._tree.get_children(), ())
        self.assertEqual(self.tab._call, '')
        self.assertIn('disabled', self.tab._btn_delete.state())
        self.assertEqual(self.tab.save_config(), True)          # the list changed


class TestTexts(unittest.TestCase):
    def test_texts_de_en(self):
        from fnc.str_fnc import get_strTab
        keys = ['bbs_tab_partner', 'bbs_p_col_call', 'bbs_p_col_port', 'bbs_p_col_mode', 'bbs_p_col_state',
                'bbs_p_st_connected', 'bbs_p_st_waiting', 'bbs_p_st_pms', 'bbs_p_none', 'bbs_p_new', 'bbs_p_copy',
                'bbs_p_rename', 'bbs_p_delete', 'bbs_p_ask_call', 'bbs_p_delete_confirm', 'bbs_p_delete_pending',
                'bbs_p_schedule', 'bbs_p_conn_script', 'bbs_p_grp_conn', 'bbs_p_grp_fwd', 'bbs_p_grp_times',
                'bbs_p_grp_login', 'bbs_lbl_dest_call', 'bbs_lbl_via_calls', 'bbs_lbl_axip_host',
                'bbs_lbl_axip_port', 'bbs_lbl_reverseFWD', 'bbs_lbl_t_o_increment', 'bbs_p_pw_present',
                'bbs_p_pw_missing']
        missing = [k for k in keys for lang in (0, 1) if get_strTab(k, lang, warning=False) in ('', k)]
        if missing:
            self.skipTest(f'texts not yet in string_tab_bbs (DEV-BBS, MULTICAST>BBS-5): {sorted(set(missing))}')
        self.assertEqual(get_strTab('bbs_p_delete_confirm', 0).count('{}'), 1)

    def test_error_line_names_partner_field(self):
        from gui.bbs_gui.bbs_settings.bbs_settings_save import field_label
        self.assertTrue(field_label('MD2BBS.t_o_dead_conn', 0).startswith('MD2BBS · '))
        self.assertFalse(field_label('MD2BBS.t_o_dead_conn', 0).endswith(':'))
        self.assertNotIn('t_o_dead_conn', field_label('MD2BBS.t_o_dead_conn', 0))


class TestWindow(unittest.TestCase):
    def setUp(self):
        self.root = _tk_root()
        self.addCleanup(self.root.destroy)
        from cfg.popt_config import POPT_CFG
        from gui.bbs_gui.bbs_settings.guiBBS_Settings_Main import BBSSettingsMain
        old = POPT_CFG.get_BBS_cfg()
        self.addCleanup(POPT_CFG.set_BBS_cfg, old)
        ports = mock.patch.object(POPT_CFG, 'get_port_CFGs', return_value=FakePopt().get_port_CFGs())
        ports.start()
        self.addCleanup(ports.stop)
        POPT_CFG.set_BBS_cfg(dict(getNew_BBS_cfg(), user='MD1BBS', fwd_bbs_cfg={
            'MD2BBS': _partner('MD2BBS', pn_fwd_h_out=['#HH']), 'MD4BBS': _partner('MD4BBS')}))
        self.bbs = mock.Mock()
        self.bbs.apply_cfg.return_value = (True, [], False)
        self.bbs.get_partner_states.return_value = {}
        self.bbs.get_bid.return_value = 1
        root_win = SimpleNamespace(main_win=self.root, style=ttk.Style(self.root), style_name='default',
                                   toplevel_manager=SimpleNamespace(settings_win=None),
                                   sysMsg_to_monitor=lambda _m: None)
        self.win = open_settings_main(BBSSettingsMain, root_win, self.bbs)
        self.addCleanup(lambda: self.win.winfo_exists() and self.win.destroy_win())
        self.win.update_idletasks()
        self.tab = self.win._tab_list['fwd_settings']

    def test_apply_error_selects_partner(self):
        self.bbs.apply_cfg.return_value = (False, [('MD4BBS.port_id', 'bbs_err_port_unknown', 9)], False)
        self.win._save_btn()
        self.assertIs(self.win.nametowidget(self.win._tabControl.select()), self.tab)
        self.assertEqual(self.tab._call, 'MD4BBS')

    def test_new_partner_keeps_routing_input(self):
        """ 3.12: the routing tab follows a new partner (BS4: no rebuild), its unsaved input is in the config """
        routing = self.win._tab_list['routing_settings']
        routing._select('MD4BBS')
        routing._texts['bl_dist_out'].insert('1.0', 'eu')
        with mock.patch.object(routing, 'save_config', wraps=routing.save_config) as save, \
                mock.patch(f'{MOD}.ask_string', return_value='MD6BBS'):
            self.tab._new()
        save.assert_called_once()
        self.assertIs(self.win._tab_list['routing_settings'], routing)
        self.assertEqual(self.win._pms_cfg['fwd_bbs_cfg']['MD2BBS']['pn_fwd_h_out'], ['#HH'])
        self.assertEqual(self.win._pms_cfg['fwd_bbs_cfg']['MD4BBS']['bl_dist_out'], ['EU'])
        self.assertIn('MD6BBS', self.win._pms_cfg['fwd_bbs_cfg'])
        self.assertIn('MD6BBS', routing._tree.get_children())

    def test_ok_saves_partner(self):
        self.tab._vars['regio'].set('#HH.DEU.EU')
        self.win._ok_btn()
        cfg = self.bbs.apply_cfg.call_args[0][0]
        self.assertEqual(cfg['fwd_bbs_cfg']['MD2BBS']['regio'], '#HH.DEU.EU')
        self.assertNotIn('NOCALL', cfg['fwd_bbs_cfg'])

    def test_partner_tab_fits(self):
        """ user rule: no main-frame scrolling at 1280x720 and 1536x810 (guiCL_fit, B-0400 was +35 px) """
        from gui.gui_classes.guiCL_fit import fit_report
        self.win._tabControl.select(self.tab)
        self.win.update()
        mine = tuple(self.win._tab_title(n).strip() for n in ('general_settings', 'fwd_settings', 'fwd_port_settings'))
        rows = [r for r in fit_report(self.win) if r['tab'].startswith(mine)]
        self.assertEqual(rows, [], rows)

    def test_partner_tab_fits_wider_fonts(self):
        with wider_fonts(self.root):
            self.test_partner_tab_fits()


if __name__ == '__main__':
    unittest.main()
