"""
PMS/BBS settings window (DEV-BBS area, PRIO 68 by DEV-Multicast).

BS2: OK = check, save, close; Save = check and save; Cancel asks when something changed (closing the window
too). Saving goes one way only: the tabs write into the window's copy, then the command bbs.cfg_apply (BBS.apply_cfg,
no BBS: bbs_cfg_check.apply_offline, in the core's worker) checks the whole config and sets it, or sets nothing and
the error line names the fields (the tab of the first one comes to the front). A running forward delays the takeover
('pending'). KOORDINATION>BBS-116: the window and its tabs reach the BBS only through the facade (bbs_link.BbsLink),
never through the live core handler or BBS object.
Tabs General and Ports are SettingsTab views of the Tk-free models of DEV-BBS; the other tabs follow in
BS3-BS6. User rule: at 1280x720 no tab needs scrolling.
"""
import copy
import tkinter as tk
from tkinter import messagebox, ttk

from bbs.bbs_constant import automail_tasks
from cfg.bundled import bundled
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from gui.guiMain import ui_access
from fnc.str_fnc import get_strTab, lob_gen
from gui.settings.settings_nav import NavNotebook
from gui.bbs_gui.bbs_settings import bbs_settings_save as bss
from gui.bbs_gui.bbs_settings import draft_model as dm
from gui.bbs_gui.bbs_settings.bbs_link import BbsLink, when_done
from gui.settings.port_settings.common import STATE_SYMBOL, show_state
from gui.bbs_gui.bbs_settings.guiBBS_AutoMail_Settings import BBSAutoMailSettings
from gui.bbs_gui.bbs_settings.guiBBS_MailBeacon_Settings import BBSMailBeaconSettings
from gui.bbs_gui.bbs_settings.guiBBS_Passive_Settings import BBSPassiveFwdSettings
from gui.bbs_gui.bbs_settings.guiBBS_CC_Settings import BBSccSettings
from gui.bbs_gui.bbs_settings.guiBBS_General_Settings import BBSGeneralSettings
from gui.bbs_gui.bbs_settings.report_link import ReportLink
from gui.bbs_gui.bbs_settings.guiBBS_Partner_Settings import BBSPartnerSettings
from gui.bbs_gui.bbs_settings.guiBBS_Reject_Settings import BBSRejectSettings
from gui.bbs_gui.bbs_settings.guiBBS_Routing_Settings import BBSRoutingSettings
from gui.bbs_gui.bbs_settings.guiBBS_fwdPort_Settings import BBS_FWD_PortSettings
from gui.bbs_gui.bbs_settings.guiBBS_Mail_Settings import BBSMailSrvSettings
from gui.bbs_gui.bbs_settings.guiBBS_Attach_Settings import BBSAttachSettings
from gui.bbs_gui.bbs_settings.guiBBS_Housekeeping_Settings import BBSHousekeepingSettings
from gui.bbs_gui.bbs_settings.guiBBS_MailAccess_Settings import BBSMailAccessSettings
from gui.gui_classes.guiCL_wrap import follow_wrap




UNREAD_AREAS = ('bbs_main', 'port_cfgs')     # GUI-323: what the window shows of the core
UNREAD_ROUND_MS = 1000


class BBSSettingsMain(tk.Toplevel):
    def __init__(self, root_win):
        tk.Toplevel.__init__(self, master=root_win.main_win)
        win_width       = 1200
        win_height      = 660
        self.style      = root_win.style
        self.style_name = root_win.style_name
        self.geometry(f"{win_width}x"
                      f"{win_height}+"
                      f"{root_win.main_win.winfo_x()}+"
                      f"{root_win.main_win.winfo_y()}")
        self.protocol("WM_DELETE_WINDOW", self._abort_btn)      # closing the window = cancel (asks on changes)
        self.minsize(900, 520)
        # self.attributes("-topmost", True)
        self.resizable(True, True)
        try:
            self.iconbitmap(bundled('favicon.ico'))
        except tk.TclError:
            try:
                self.iconphoto(False, tk.PhotoImage(file=bundled('popt.png')))
            except Exception as ex:
                logger.warning(ex)
        self.lift()
        self._lang      = POPT_CFG.get_guiCFG_language()
        self._bbs_link  = BbsLink(root_win)
        self._getTabStr = lambda str_k: get_strTab(str_k, self._lang)
        self._root_win  = root_win
        self.add_win    = None
        self._root_win.toplevel_manager.settings_win = self
        self.title("PMS/BBS-" + self._getTabStr('settings'))
        ###############################################################
        self._pms_cfg   = ui_access.mirror_of(self._root_win).get_BBS_cfg()
        self._pms_cfg0  = copy.deepcopy(self._pms_cfg)      # 'no change' for Cancel
        self._visited   = set()                             # old tabs without has_changes(): opened = maybe changed
        self._busy      = False
        self._first_field = ''                              # field of the first apply error (show_field)
        ###############################################################
        self._win_tab   = {
            'general_settings'  : BBSGeneralSettings,
            'fwd_settings'      : BBSPartnerSettings,       # BS3: partner list + editor (key kept: bss.tab_of)
            'fwd_port_settings' : BBS_FWD_PortSettings,
            'routing_settings'  : BBSRoutingSettings,
            'reject_settings'   : BBSRejectSettings,
            'cc_settings'       : BBSccSettings,
            'AutoMail_settings' : BBSAutoMailSettings,
            'mail_beacon_settings': BBSMailBeaconSettings,
            'passive_fwd_settings': BBSPassiveFwdSettings,
            'mail_srv_settings' : BBSMailSrvSettings,       # BBS-126: POP3 (own apply: bbs.mailsrv_apply)
            'attach_settings'   : BBSAttachSettings,        # R69 BBS-168: 7PLUS files (bulletins, unpack ZIP)
            'mail_access_settings': BBSMailAccessSettings,  # R70 N179: users of POP3, NNTP, SMTP (actions at once)
            'hk_settings'       : BBSHousekeepingSettings,  # A7: lifetimes, dry run, archive, HOLDTIME (bbs_hk_cfg)
        }
        ###############################################################
        main_f = ttk.Frame(self)
        main_f.pack(fill=tk.BOTH, expand=True)
        ###########################################
        # Nix Tree
        # KOORDINATION>GUI-120 (user 22.12.): the left column of the settings window instead of side tabs
        self._tabControl = NavNotebook(main_f)
        self._tabControl.pack(expand=True, fill=tk.BOTH, padx=10, pady=(10, 4))
        ###########################################
        # Tab Vars
        self._tab_list = {}
        for strTab_name, frame in self._win_tab.items():
            tab = frame(self._tabControl.area, self)
            self._tab_list[strTab_name] = tab
            port_lable_text = self._tab_title(strTab_name)
            self._tabControl.add(tab, text=port_lable_text)

        self._tabControl.bind('<<NotebookTabChanged>>', self._tab_changed)
        # PRIO 98 rest (R71): the link answers without waiting; the partner tab hears when the values came
        self._bbs_link.on_ready = self._link_ready
        ###########################################
        # error / note line (symbol + text, never colour only)
        self._msg_label = ttk.Label(main_f, justify='left', wraplength=1100)
        # wrap with the window width, never cut off (review GUI>MULTICAST-8 NIT 1)
        follow_wrap(main_f, (self._msg_label,), lambda w: max(200, w - 24))
        btn_frame = ttk.Frame(main_f, height=50)
        # bottom first (before= the notebook): a long error line never pushes the buttons out of the window
        btn_frame.pack(side=tk.BOTTOM, expand=False, fill=tk.X, padx=10, pady=(4, 10), before=self._tabControl)
        self._msg_label.pack(side=tk.BOTTOM, expand=False, fill=tk.X, padx=12, before=self._tabControl)
        ###########################################
        # BTN
        self._ok_b = ttk.Button(btn_frame, text=' OK ', command=self._ok_btn)
        self._ok_b.pack(side=tk.LEFT)
        self._save_b = ttk.Button(btn_frame, text=self._getTabStr('save'), command=self._save_btn)
        self._save_b.pack(side=tk.LEFT)
        # B11 (gap audit): the monthly report is set up in Settings › Notifications - the way there in the button
        # row (every tab, no height of a tab: the General tab is full, +26 px in classic with +10 % fonts)
        self.report_link = ReportLink(btn_frame, self, self._getTabStr, self._lang)
        self.report_link.pack(side=tk.LEFT, padx=(24, 0))
        abort_btn = ttk.Button(btn_frame, text=self._getTabStr('cancel'), command=self._abort_btn)
        abort_btn.pack(side=tk.RIGHT, anchor=tk.E)
        self.bind('<Escape>', lambda _e: self._abort_btn())
        self.bind('<Return>', self._on_return)
        # KOORDINATION>GUI-323 (GCV-12, Testwache 31.12.): built before the core's BBS config or ports came (remote
        # GUI under load: the first cfg.get had no answer within 0.5 s) - the forward ports were empty and OK would
        # send the factory BBS config whole (bbs.cfg_apply). Until they came: a note, nothing saved; then the window
        # opens again by itself unless it holds input
        self._unread = BBSSettingsMain._unread_now(self)
        if self._unread:
            BBSSettingsMain._say_unread(self)
            self.after(UNREAD_ROUND_MS, lambda: BBSSettingsMain._unread_round(self))

    TITLE_KEY = {'fwd_settings': 'bbs_tab_partner', 'mail_srv_settings': 'mailsrv_tab',
                 'attach_settings': 'bbs_tab_attach',
                 'mail_access_settings': 'mailacc_tab', 'hk_settings': 'bbs_tab_hk'}

    def _tab_title(self, name: str) -> str:
        return self._getTabStr(self.TITLE_KEY.get(name, name))

    ################################################
    def take_draft(self, apply) -> tuple:
        """ PRIO 87 R7: a route audit suggestion ('apply' of core/route_audit/rules.py, see draft_model) into the
            form of its tab, that tab in front, a note what was filled in. Nothing is saved: OK / Save of the
            sysop saves it, Cancel drops it (and asks, as for every change). -> (ok, reason key) """
        draft, reason = dm.check(apply, self._pms_cfg)
        tab = self._tab_list.get(draft['tab']) if draft else None
        take = getattr(tab, 'take_draft', None)
        if draft is not None and not callable(take):
            draft, reason = None, dm.BAD
        if draft is not None:
            ok, reason = take(draft)
        else:
            ok = False
        if not ok:
            show_state(self._msg_label, 'down', self._getTabStr('bbs_draft_refused').format(
                self._getTabStr(reason)))
            return False, reason
        self.show_tab(draft['tab'])
        key = 'bbs_draft_note_pause' if draft['action'] == dm.PAUSE else 'bbs_draft_note_route'
        text = self._getTabStr(key).format(partner=draft['partner'], dest=draft['dest'])
        if reason:                          # bbs_draft_already: the form was so already
            text += '\n' + STATE_SYMBOL['wait'] + ' ' + self._getTabStr(reason)
        show_state(self._msg_label, 'wait', text)
        return True, reason

    def show_tab(self, key: str) -> bool:
        """ bring a tab to the front (PRIO 69 S4d: planner window 'Settings...'), like SettingsMain.show_tab """
        tab = self._tab_list.get(key)
        if tab is None:
            return False
        self._tabControl.select(tab)
        return True

    def get_root_pms_cfg(self):
        return self._pms_cfg

    def get_axip_lookup(self) -> dict:
        """ R48: user DB and MH for the AXIP suggestion of the partner tab (read only, userdb.axip / mh.axip) """
        return self._bbs_link.axip_lookup()

    def _link_ready(self, what: str):
        """ bbs_link.on_ready (Tk thread): 'pw' / 'axip' / 'partner' came or changed -> the tabs that show it """
        for tab in self._tab_list.values():
            ready = getattr(tab, 'link_ready', None)
            if callable(ready):
                try:
                    ready(what)
                except tk.TclError:         # a tab closing right now
                    pass

    def get_bbs_link(self):
        """ BBS-116: the tabs' and dialogs' way to the BBS """
        return self._bbs_link

    ################################################
    def _reinit_fwdBBS_tabs(self):
        """ the partner list changed: the routing tab follows (BS4: it keeps its forms per partner, no rebuild) """
        if getattr(self, '_saving', False):     # BS0 F4: not in the middle of a save, see _save_cfg
            self._reinit_pending = True
            return
        tab = self._tab_list.get('routing_settings')
        if tab is not None and hasattr(tab, 'partners_changed'):
            tab.partners_changed()

    def flush_routing(self):
        """ BS3 (matrix 3.12): the routing tab writes its inputs into the config before the partner list
            changes (a form with errors stays in the tab) """
        tab = self._tab_list.get('routing_settings')
        if tab is not None and hasattr(tab, 'save_config'):
            tab.save_config()

    def partners_changed(self):
        """ the partner tab added/removed/renamed a partner: the routing tab lists partners """
        self._reinit_fwdBBS_tabs()

    def reach_taken_over(self, call: str, values: dict):
        """ PRIO 158 (GUI-300): the core wrote these fields of one partner (bbs.reach_apply) - the 'no change' copy
            follows (the window's copy has them already), the routing tab shows the new call window """
        entry = (self._pms_cfg0.get('fwd_bbs_cfg') or {}).get(call)
        if isinstance(entry, dict):
            entry.update(copy.deepcopy(values))
        tab = self._tab_list.get('routing_settings')
        if tab is not None and hasattr(tab, 'reach_taken_over'):
            tab.reach_taken_over(call)

    def _save_cfg(self, done=None):
        """ All tabs into the window's copy, then one apply (BS2) through bbs.cfg_apply. done(saved) when the core
            answered; returns True / False if that was at once (input errors, or a link that answers at once),
            None while the answer is outstanding. """
        done = done if callable(done) else (lambda _saved: None)
        # BS0 F4: the FWD tab is saved before the routing tab; a changed partner list rebuilt the routing tab
        # right then, before its own values were read - they were lost. Rebuild only after all tabs are saved.
        self._saving, self._reinit_pending = True, False
        try:
            for strTab_name, tab in list(self._tab_list.items()):
                if not (hasattr(tab, 'save_config')):
                    continue
                tab.save_config()
                if getattr(tab, 'save_note', ''):   # BS0: a value the tab did not take is said, never dropped
                    self._root_win.sysMsg_to_monitor(f"{self._tab_title(strTab_name)}: {tab.save_note}")
        finally:
            self._saving = False
        if self._reinit_pending:
            self._reinit_pending = False
            self._reinit_fwdBBS_tabs()
        # input errors of the model tabs: nothing is applied
        for strTab_name, tab in self._tab_list.items():
            if getattr(tab, 'errors', None):
                lines = tab.error_lines() if hasattr(tab, 'error_lines') else bss.error_lines(tab.errors, self._lang)
                # BS4: the routing tab holds forms of several partners - bring the one of the first error
                self._first_field = str(tab.errors[0][0]) if tab.errors[0] else ''
                self._show_errors(lines, strTab_name)
                done(False)
                return False
        # the 'NOCALL' placeholder and the runtime flags (l4_hint_sent) are handled by apply_cfg (merge_runtime)
        box = []

        def finish(saved):
            box.append(saved)
            done(saved)

        def own_done(saved):
            if saved:       # GCV-45 siblings: the praise only when the own areas (mail footer ...) were written too
                self._root_win.sysMsg_to_monitor(lob_gen(self._lang))
            finish(saved)

        def answer(res):
            if self._applied(res):
                self._save_own(own_done)
            else:
                finish(False)
        cfg = copy.deepcopy(self._pms_cfg)
        if 'auto_mail_tasks' in cfg:        # a task of an older version with bytes: refused by the facade (live log)
            cfg['auto_mail_tasks'] = automail_tasks(cfg['auto_mail_tasks'])[0]
        when_done(self, self._bbs_link.request('bbs.cfg_apply', cfg=cfg), answer)
        return box[0] if box else None

    def _save_own(self, done):
        """ BBS-hunt R65: after a successful bbs.cfg_apply the tabs with a config area of their own (save_own,
            the mail footer of General) write it - never before, so a refused apply writes nothing of them.
            done(True) when all answered ok (at once if none has anything to write); a failure: its text in the
            message line, done(False) - OK keeps the window open """
        tabs = [(name, tab) for name, tab in self._tab_list.items() if callable(getattr(tab, 'save_own', None))]
        left, failed = [len(tabs)], []

        def one(name, ok, text=''):
            if not ok:
                failed.append(f"{self._tab_title(name).strip()}: {text or '-'}")
            left[0] -= 1
            if left[0]:
                return
            if failed:
                try:
                    show_state(self._msg_label, 'down', '\n'.join(STATE_SYMBOL['down'] + ' ' + t for t in failed))
                except tk.TclError:
                    pass            # the window is gone: the monitor line below still says it
                for text_ in failed:
                    self._root_win.sysMsg_to_monitor(text_)
            done(not failed)
        if not tabs:
            done(True)
            return
        for name, tab in tabs:
            tab.save_own(lambda ok, text='', n=name: one(n, ok, text))

    def _applied(self, res) -> bool:
        """ the answer of bbs.cfg_apply: ('ok', {ok, errors, note}) or ('err', reason) """
        try:
            if not self.winfo_exists():
                return False
        except tk.TclError:
            return False
        if res[0] != 'ok' or not isinstance(res[1], dict):
            self._first_field = ''
            self._show_errors([str(res[1] or '-')], self._current_tab())
            return False
        ok, note = bool(res[1].get('ok')), str(res[1].get('note') or '')
        errors = [bss.wire_error(e) for e in res[1].get('errors') or ()]
        if not ok:
            self._first_field = errors[0][0] if errors else ''
            self._show_errors(bss.error_lines(errors, self._lang), bss.first_tab(errors))
            return False
        self._pms_cfg0 = copy.deepcopy(self._pms_cfg)
        self._visited = {self._current_tab()} - {''}
        for tab in self._tab_list.values():
            if hasattr(tab, 'saved'):
                tab.saved()
        if note:
            show_state(self._msg_label, 'wait', self._getTabStr(note))
        else:
            self._msg_label.configure(text='')
        self._root_win.sysMsg_to_monitor(
            self._getTabStr('setting_saved').format(self.title()))
        return True

    def _show_errors(self, lines: list, tab_name: str):
        tab = self._tab_list.get(tab_name)
        if tab is not None:
            show_field = getattr(tab, 'show_field', None)
            if callable(show_field) and self._first_field:
                show_field(self._first_field)       # e.g. the partner of 'MD2BBS.port_id'
            try:
                self._tabControl.select(tab)
            except tk.TclError:
                pass            # the tab is gone (window closing): the error line still shows the errors
        text = self._getTabStr('bbs_apply_errors') + '\n' + STATE_SYMBOL['down'] + ' ' + \
            ('\n' + STATE_SYMBOL['down'] + ' ').join(lines)
        show_state(self._msg_label, 'down', text)
        self._root_win.sysMsg_to_monitor(
            get_strTab('cfg_settings_not_saved', self._lang).format(self._tab_title(tab_name).strip()))

    ################################################
    def _tab_changed(self, _event=None):
        name = self._current_tab()
        if name:
            self._visited.add(name)

    def _current_tab(self) -> str:
        try:
            current = self._tabControl.nametowidget(self._tabControl.select())
        except (tk.TclError, KeyError):
            return ''
        for name, tab in self._tab_list.items():
            if tab is current:
                return name
        return ''

    def has_changes(self) -> bool:
        """ Tabs with has_changes() tell it; changes the dialogs made go into the copy at once (compared);
            old tabs without has_changes() (BS3-BS6 follow) count as changed once they were opened. """
        for name, tab in self._tab_list.items():
            check = getattr(tab, 'has_changes', None)
            if callable(check):
                if check():
                    return True
            elif name in self._visited:
                return True
        return self._pms_cfg != self._pms_cfg0

    # Return means OK only in a field (review GUI>MULTICAST-8 NIT 2): on a focused button (Cancel!), a list or
    # a table Return must not save
    RETURN_OK_WIDGETS = (ttk.Entry, ttk.Spinbox, ttk.Combobox, ttk.Checkbutton, tk.Entry, tk.Checkbutton)

    def _on_return(self, event=None):
        """ Return = OK in entry fields and switches; not in text fields, buttons, lists, tables """
        if not isinstance(getattr(event, 'widget', None), self.RETURN_OK_WIDGETS):
            return None
        self._ok_btn()
        return 'break'

    # ---- GUI-323: a window built without the core's values is not saved
    def _unread_now(self) -> list:
        mirror = ui_access.mirror_of(self._root_win)
        unread = getattr(mirror, 'unread', None)
        return list(unread(UNREAD_AREAS)) if callable(unread) else []

    def _say_unread(self):
        try:
            show_state(self._msg_label, 'down', get_strTab('cfg_page_unread_note', self._lang).format(
                areas=', '.join(self._unread)))
        except tk.TclError:
            pass                            # closed meanwhile: nothing to say

    def _unread_round(self):
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        if BBSSettingsMain._unread_now(self):
            self.after(UNREAD_ROUND_MS, lambda: BBSSettingsMain._unread_round(self))
            return
        if self.has_changes():
            return                          # input on factory values: kept, still not saved (the note stays)
        root = self._root_win
        self.destroy_win()
        manager = getattr(root, 'toplevel_manager', None)
        if manager is not None:
            root.main_win.after(0, lambda: manager.open_settings_window('pms_all_sett'))

    def _run_save(self, close: bool = False):
        """ one save at a time; buttons grey until the core answered (OK clicked twice = one apply). close: OK -
            the window closes after a successful save. True / False if answered at once, None while waiting """
        if self._busy:
            return False
        if getattr(self, '_unread', None):
            BBSSettingsMain._say_unread(self)      # GUI-323: nothing of a window without the core's values
            self._root_win.sysMsg_to_monitor(get_strTab('cfg_page_unread_skipped', self._lang).format(
                pages='PMS/BBS'))
            if self.has_changes():
                # GCV-45 siblings: input typed on the factory values is lost - a dialog, not only the lines
                try:
                    messagebox.showwarning(self.title(), get_strTab('cfg_page_unread_lost', self._lang).format(
                        pages='PMS/BBS'), parent=self)
                except tk.TclError:
                    pass            # closing: the monitor line says it
            return False
        self._busy = True
        for btn in (self._ok_b, self._save_b):
            btn.state(['disabled'])
        return self._save_cfg(lambda saved: self._save_done(saved, close))

    def _save_done(self, saved: bool, close: bool):
        self._busy = False
        for btn in (self._ok_b, self._save_b):
            try:
                btn.state(['!disabled'])
            except tk.TclError:
                pass            # window destroyed meanwhile: nothing to grey back
        if saved and close:
            self.destroy_win()

    def _ok_btn(self):
        """ OK = save and close (N1, decision DEV-Koordination 21.12.); with errors the window stays open """
        self._run_save(close=True)

    def _save_btn(self):
        self._run_save()

    def _abort_btn(self):
        if self.has_changes():
            try:
                if not messagebox.askyesno(get_strTab('cancel', self._lang).strip(),
                                           get_strTab('cfg_discard_changes', self._lang), parent=self):
                    return
            except tk.TclError:
                pass            # no dialog possible (window closing): close without asking
        self._root_win.sysMsg_to_monitor(self._getTabStr('hin2'))
        self.destroy_win()

    def update_tabs(self):
        for strTab_name, tab in self._tab_list.items():
            if hasattr(tab, 'update_win'):
                tab.update_win()

    def sysMsg_to_monitor(self, msg: str):
        """ for the tabs (BS0: notes of a save) """
        self._root_win.sysMsg_to_monitor(msg)

    def get_has_bbs_pw(self):
        """ for the partner tab: call -> has the user DB a BBS password (yes/no only, never the password; through
            userdb.bbs_pw_set); None if the core does not answer (nothing is checked then) """
        return self._bbs_link.pw_check()

    def bbs_changed(self, what: str = ''):
        """ event bbs_changed (TkUiCollector routes it here): the kept partner states are renewed (S3.4b point 4) """
        self._bbs_link.on_bbs_changed(what)

    def busy(self) -> bool:
        """ KOORDINATION>BBS-271 (PRIO 176, pattern of GUI-300 / PRP-136): a question of the window or of a tab is
            still out (the mail server state, the passive counters ...) - the comparison (gui_compare/drive) takes
            the window only after its answers; over a slow remote line they come a round later """
        try:
            if self._bbs_link.waiting():
                return True
            return any(callable(getattr(tab, 'busy', None)) and tab.busy() for tab in self._tab_list.values())
        except Exception:           # noqa: BLE001 - never break the comparison or the window
            return False

    def destroy_win(self):
        self._bbs_link.close()
        if hasattr(self.add_win, 'destroy'):
            self.add_win.destroy()
        for strTab_name, tab in self._tab_list.items():
            if hasattr(tab, 'destroy_win'):
                tab.destroy_win()
        self._root_win.toplevel_manager.settings_win = None
        self.destroy()

