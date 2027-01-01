import tkinter as tk
from tkinter import ttk
from tkinter import messagebox

from cfg.bundled import bundled
from cfg.logger_config import logger, BBS_LOG
from cfg.popt_config import POPT_CFG
from cfg.constant import ENCODINGS, DEV_PRMAIL_ADD, COLOR_MAP, CLI_TYP_SYSOP, CLI_TYP_BOX
import cfg.pms_compose_cfg as compose_cfg     # pure (IMPORT_PURE): sender choice, R63
from bbs.bbs_subject import reply_subject  # pure (IMPORT_PURE): PRIO 174 Re^n
from gui.gui_classes.f_keys import f_key_number, ftext_binds
from gui.bbs_gui.bbs_MSGcenter_gui.msg_charset import ENC_AUTO, decode_body, is_auto
from gui.bbs_gui.compose_charset import ComposeCharset, addressee_call
from fnc.gui_fnc import get_typed, detect_pressed
from gui.bbs_gui.bbs_async_snap import COMPOSE_CFG_KEPT
from gui.guiMain import ui_access
from gui.msgcenter.footer_preview import FooterPreview
from gui.guiMain.ask_again import AskAgain, after_again
from gui.bbs_gui import attach_compose as ac
from fnc.os_fnc import is_linux
from fnc.str_fnc import format_number, zeilenumbruch, zeilenumbruch_lines, get_strTab
from gui.guiMsgBoxes import open_file_dialog, save_file_dialog, WarningMsg
from gui.gui_classes.guiRightClick_Menu import ContextMenu
from gui import fonts
from gui.gui_classes.guiCL_wrap import follow_wrap


SAVE_WAIT_S = 30           # no job_done after this long: the save counts as failed (core gone or stuck)
NO_ANSWER = 'no answer from the core'
BUSY_JOB = -1              # msg_save not sent yet, the client's open slow queries are full: poll tries again


def owner_of(root_win):
    """ the object ui_access finds the UiClient through: the main window, or the window a message center opened
        this one from (its _root_win) """
    if ui_access.client_of(root_win) is not None:
        return root_win
    return getattr(root_win, '_root_win', root_win)


class SaveWatch:
    """ one save job at a time (Fern-GUI S2 order 6), on_done(ok, error, mid) in the window's Tk loop; mid is 0
        when the job saved nothing; no answer within SAVE_WAIT_S counts as failed (NO_ANSWER).
        msg_save(on_done, **args) - bbs.msg_save - and template_save(on_done, **args) - bbs.template_save - are
        slow queries (R55, KOORDINATION>BBS-114 / BBS-115 / GUI-174), sent with ui_access.core_query_then: the
        mid is their job_done.result {mid, sent, error}, never an event's; msg_save's error 'not queued' gives
        on_done(False, 'not queued', mid) as before. Refused as busy (the client's open slow queries, shared by
        all windows) a save goes again with the next poll. A closed watch calls nothing any more. """

    def __init__(self, widget, owner, clock=None):
        import time
        self._widget = widget
        self._owner = owner
        self._clock = clock or time.monotonic
        self._job = 0
        self._since = 0.0
        self._last_mid = 0
        self._result = None
        self._on_done = None
        self._token = None                  # the save core_query_then answers
        self._again = None                  # sends it (again, while the client is busy)

    @property
    def busy(self) -> bool:
        return bool(self._job)

    def msg_save(self, on_done, **args) -> bool:
        """ bbs.msg_save; False (and on_done(False, error, 0) unless busy) if it did not go out """
        return self._save(lambda done: self.query_then('bbs.msg_save', done, **args), on_done)

    def template_save(self, on_done, **args) -> bool:
        """ bbs.template_save, as msg_save """
        return self._save(lambda done: self.query_then('bbs.template_save', done, **args), on_done)

    def _save(self, send, on_done) -> bool:
        if self._job:
            return False
        token = object()

        def answered(ok, error, result):
            if self._token is not token:
                return                                  # timed out or closed: that save was answered already
            error = str(error or '')
            if ok and hasattr(result, 'get'):           # the own mid
                error = str(result.get('error') or '')
                ok, self._last_mid = not error, int(result.get('mid') or 0)
            elif ok:
                ok, error = False, NO_ANSWER            # no result: nothing known about the save
            self._result = (ok, error)

        self._token, self._last_mid, self._result, self._on_done = token, 0, None, on_done
        self._again = lambda: send(answered)
        self._job, error = self._again()
        if not self._job:
            self._token, self._on_done, self._again = None, None, None
            on_done(False, error or NO_ANSWER, 0)
            return False
        self._since = self._clock()
        self._widget.after(100, self.poll)
        return True

    def query_then(self, name: str, done, **args) -> tuple:
        """ ui_access.core_query_then of a slow query: (job, '') - or (BUSY_JOB, '') when the client is busy
            (asked again by poll), (0, reason) refused """
        job, reason = ui_access.core_query_try(self._owner, name, done, **args)
        if not job and reason.endswith(ui_access.QUERY_BUSY):
            return BUSY_JOB, ''
        return max(job, 0), reason

    def poll(self):
        if not self._job:
            return
        if self._job == BUSY_JOB and self._again is not None and self._result is None:
            job, error = self._again()                  # the client was busy: once more
            self._job = job if job else BUSY_JOB
            if not job:
                self._result = (False, error or NO_ANSWER)
        if self._result is None:
            if self._clock() - self._since < SAVE_WAIT_S:
                self._widget.after(100, self.poll)
                return
            self._result = (False, NO_ANSWER)
        (ok, error), on_done, mid = self._result, self._on_done, self._last_mid
        self._job, self._result, self._on_done, self._token, self._again = 0, None, None, None, None
        on_done(ok, error, mid if ok or error == 'not queued' else 0)

    def close(self):
        """ the window goes: a later answer calls nothing """
        self._job, self._on_done, self._token, self._again = 0, None, None, None


KEPT_CFG_ATTR = COMPOSE_CFG_KEPT    # PRIO 98: the last bbs.compose_cfg on the main window (start value)


class BBS_newMSG(tk.Toplevel):
    def __init__(self, root_win, reply_msg=None):
        tk.Toplevel.__init__(self, )
        if reply_msg is None:
            reply_msg      = {}
        self._root_win     = root_win
        # Fern-GUI S2 order 6: the core only through the facade (bbs.compose_cfg, bbs.msg_save, text.expand ...)
        self._owner        = owner_of(root_win)
        # PRIO 98 (R71): no wait in the Tk thread - the last answer as start value, renewed by _ask_soon
        self._pms_cfg      = dict(getattr(root_win, KEPT_CFG_ATTR, None) or {})
        self._cfg_came     = False
        self._save_watch   = SaveWatch(self, self._owner)
        self._draft_mid    = 0
        # PRIO 88 stage 5 (GUI-200/202): files as 7PLUS mails after the text mail (bbs.attach_send)
        self._attach       = ac.AttachChoice()
        self._attach_plan  = ac.PlanAsk(self._ask)
        self._attach_busy  = False      # bbs.attach_send waits for its job_done
        self._text_sent    = False      # the text mail went: 'Send' sends only what is left (attachment, CC)
        self._tips         = []
        # GUI-210 (c): the signature is not in the text; None = the default of sender and type, '' = none
        self._sig_name     = None
        self._footer_text  = ''         # the mail footer FooterPreview shows (grey, after the signature)
        self._sender_opts  = []         # the own stations of the 'From' menu
        self._sender_boxes = set()      # their base calls that are BBS / box calls of this station
        self.text_size     = int(POPT_CFG.load_guiPARM_main().get('guiMsgC_parm_text_size', self._root_win.text_size))
        self._getTabStr    = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        ###################################
        self.title(self._getTabStr('new_pr_mail'))
        self.style = self._root_win.style
        style_name = self._root_win.style_name
        self._get_colorMap = lambda: COLOR_MAP.get(style_name, ('black', '#d9d9d9'))
        if hasattr(self._root_win, 'main_win'):
            win = self._root_win.main_win
        else:
            win = self._root_win
        self.geometry(f"1150x"
                      f"700+"
                      f"{win.winfo_x()}+"
                      f"{win.winfo_y()}")
        self.protocol("WM_DELETE_WINDOW", self._close)
        # self.attributes("-topmost", True)
        # self.attributes("-topmost", False)
        try:
            self.iconbitmap(bundled('favicon.ico'))
        except tk.TclError:
            try:
                self.iconphoto(False, tk.PhotoImage(file=bundled('popt.png')))
            except Exception as ex:
                logger.warning(ex)
        self.lift()
        ###################################
        ####################
        self._init_Menu()
        ####################
        # VARS
        self._reply_msg         = reply_msg
        self._msg_data          = {}
        self._msg_typ_var       = tk.StringVar(self, 'P')
        self._home_bbs_var      = tk.StringVar(self)
        self._from_call_var     = tk.StringVar(self)
        self._to_call_var       = tk.StringVar(self)
        self._to_cc_call_var    = tk.StringVar(self)
        self._subject_var       = tk.StringVar(self)
        self._var_encoding      = tk.StringVar(self, 'UTF-8')      # the charset the mail is written in
        # PRIO 211: Auto or the hand choice (ComposeCharset); the choice shows 'Auto (CP437)' or the hand value
        self._enc = ComposeCharset()
        self._var_enc_show      = tk.StringVar(self, self._enc.label('P'))
        self._enc_menu          = None
        self._enc_asked         = ''            # the call whose user DB entry was asked last
        self._enc_after         = None
        self._var_msg_size      = tk.StringVar(self, ' Size: 0 Bytes')

        # PRIO 86 E7: the address book first (favourites in front), then the BBS sysops as before
        # PRIO 98 (R71): the list fills when the answers come (_chiefs_came), the entries read it on each key
        self._chiefs = [DEV_PRMAIL_ADD]
        self._book_rows, self._sysop_mails = None, None

        ####################
        # Frames
        frame_btn_oben  = ttk.Frame(self, height=30)
        frame_oben      = ttk.Frame(self, height=200)
        frame_unten     = ttk.Frame(self)
        footer_frame    = ttk.Frame(self, height=20)

        frame_btn_oben.pack(side=tk.TOP, fill=tk.BOTH, expand=False)
        frame_oben.pack(side=tk.TOP, fill=tk.BOTH, expand=False)
        frame_unten.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        footer_frame.pack(side=tk.TOP, fill=tk.BOTH, expand=False)

        #####################
        # Upper BTN Frame
        self._init_upper_btn_frame(frame_btn_oben)
        #####################
        # Header Frame
        self._init_header_frame(frame_oben)
        #####################
        # Text Frame
        self._text = None
        self._footer_lbl = None
        self._init_txt_frame(frame_unten)
        #####################
        # Footer Frame
        self._init_footer_frame(footer_frame)
        #####################
        # Init Header from reply MSG
        if hasattr(self._root_win, 'toplevel_manager'):
            self._root_win.toplevel_manager.newPMS_MSG_win = self
        else:
            self._root_win.newPMS_MSG_win = self

        if self._reply_msg:
            self._init_data_f_reply()
        self._take_signature_out()
        self._recall_signature()
        if not self._body().strip():
            self._text.mark_set(tk.INSERT, '1.0')       # GUI-210 (c): the cursor at the top of the empty text
            self._text.focus_set()
        # PRIO 90 E6: the mail footer the core adds at sending, grey below the text (never in it)
        self._footer = FooterPreview(self._ask_footer, self._show_footer)
        self._enc_refresh()
        self._msg_typ_var.trace_add('write', lambda *_a: self._enc_refresh())
        self._to_call_var.trace_add('write', lambda *_a: self._enc_addressee_soon())
        self.after_idle(self._enc_addressee_soon)
        for var in (self._msg_typ_var, self._var_encoding):
            var.trace_add('write', lambda *_a: self._update_footer())
        for var in (self._msg_typ_var, self._from_call_var):
            var.trace_add('write', lambda *_a: self._sig_changed())    # the default follows sender and type
        self._text.bind('<<Modified>>', self._on_text_modified)
        self.after_idle(self._update_footer)
        self._ask_soon('bbs.compose_cfg', self._compose_cfg_came)
        self._ask_soon('addressbook.list', lambda ok, _e, rows=None: self._chiefs_came(book=rows if ok else ()),
                       limit=500)
        self._ask_soon('userdb.prmail_all', lambda ok, _e, rows=None: self._chiefs_came(sysops=rows if ok else ()))
        self.bind('<Key>',           self._update_msg_size)
        self.bind('<Control-c>',     lambda event: self._copy_select())
        # self.bind('<Control-v>',     lambda event: self._clipboard_past())
        self.bind('<Control-x>',     lambda event: self._cut_select())
        self.bind('<Control-plus>',  lambda event: self._increase_textsize())
        self.bind('<Control-minus>', lambda event: self._decrease_textsize())
        #####################
        # F-TEXT
        for seq in ftext_binds():               # F1-F12 on every platform (P10)
            self.bind(seq, self._insert_ftext)
        #####################
        self._init_RClick_menu()
        self._show_sig_name()                   # PRIO 86 M5: the signature the draft came with
        self._show_preview()                    # GUI-210 (c): the signature grey also without a mail footer

    def _init_RClick_menu(self):
        if self._text:
            txt_men = ContextMenu(self._text)
            txt_men.add_item(self._getTabStr('cut'),  self._cut_select)
            txt_men.add_separator()
            txt_men.add_item(self._getTabStr('copy'), self._copy_select)
            txt_men.add_item(self._getTabStr('past'), self._clipboard_past)
            txt_men.add_separator()
            actions_submenu = txt_men.add_submenu("F-Text")
            actions_submenu.add_command(label="F1", command=lambda: self._insert_ftext_fm_menu(1))
            actions_submenu.add_command(label="F2", command=lambda: self._insert_ftext_fm_menu(2))
            actions_submenu.add_command(label="F3", command=lambda: self._insert_ftext_fm_menu(3))
            actions_submenu.add_command(label="F4", command=lambda: self._insert_ftext_fm_menu(4))
            actions_submenu.add_command(label="F5", command=lambda: self._insert_ftext_fm_menu(5))
            actions_submenu.add_command(label="F6", command=lambda: self._insert_ftext_fm_menu(6))
            actions_submenu.add_command(label="F7", command=lambda: self._insert_ftext_fm_menu(7))
            actions_submenu.add_command(label="F8", command=lambda: self._insert_ftext_fm_menu(8))
            actions_submenu.add_command(label="F9", command=lambda: self._insert_ftext_fm_menu(9))
            actions_submenu.add_command(label="F10", command=lambda: self._insert_ftext_fm_menu(10))
            actions_submenu.add_command(label="F11", command=lambda: self._insert_ftext_fm_menu(11))
            actions_submenu.add_command(label="F12", command=lambda: self._insert_ftext_fm_menu(12))

            txt_men.add_separator()
            txt_men.add_item(self._getTabStr('past_f_file'), self._insert_fm_file)

    def _on_key_release_inp_txt(self, event=None):
        ind2 = str(int(float(self._text.index(tk.INSERT)))) + '.0'
        old_text = self._text.get(ind2,  self._text.index(tk.INSERT))
        text = zeilenumbruch(old_text)
        if old_text == text:
            return
        self._text.delete(ind2,  self._text.index(tk.INSERT))
        self._text.insert(tk.INSERT, text)

    def _init_Menu(self):
        menubar = tk.Menu(self, tearoff=False)
        self.config(menu=menubar)
        # ### Mail
        MenuVerb = tk.Menu(menubar, tearoff=False)
        MenuVerb.add_command(
            label=self._getTabStr('send'),
            command=self._btn_send_msg,
        )
        menubar.add_cascade(label='Mail', menu=MenuVerb, underline=0)
        # ### Bearbeiten
        MenuEdit = tk.Menu(menubar, tearoff=False)
        MenuEdit.add_command(label=self._getTabStr('past_f_file'),
                              command=self._insert_fm_file,
                              underline=0)
        MenuEdit.add_command(label=self._getTabStr('save_to_file'),
                              command=self._save_to_file,
                              underline=0)
        menubar.add_cascade(label=self._getTabStr('edit'), menu=MenuEdit, underline=0)
        # PRIO 86 M5 (KOORDINATION>GUI-170): 'Signature: <name> ▾' - a switch replaces the old signature below
        # '-- ' (compose_model.insert_signature), never a second one; filled when it opens (the list may change)
        self._menubar = menubar
        self._sig_var = tk.StringVar(self, '')
        self._sig_menu = tk.Menu(menubar, tearoff=False, postcommand=self._fill_sig_menu)
        menubar.add_cascade(label=self._sig_label(''), menu=self._sig_menu)
        self._sig_index = menubar.index('end')

    # ------------------------------------------------------------------ signature (PRIO 86 M5)
    def _sig_label(self, name: str) -> str:
        return self._getTabStr('mc_sig_menu').format(name or self._getTabStr('mc_sig_none')) + ' ▾'

    def _body(self) -> str:
        return self._text.get('1.0', 'end-1c') if self._text else ''

    def _sig_cfg(self):
        from gui.msgcenter.center_win import signature_cfg
        return signature_cfg(self._root_win)

    def _sig_now(self, cfg=None) -> str:
        """ the name of the signature the mail goes with: the chosen one, else the default of sender and type """
        from gui.msgcenter import signature_model as sm
        if self._sig_name is not None:
            return self._sig_name
        typ = 'BL' if self._msg_typ_var.get() == 'B' else 'PN'
        return sm.used_name(self._sig_cfg() if cfg is None else cfg, self._from_call_var.get(), typ)

    def _sig_text(self) -> str:
        from gui.msgcenter import signature_model as sm
        cfg = self._sig_cfg()
        name = self._sig_now(cfg)
        return sm.text_of(cfg, name).strip('\n') if name else ''

    def _take_signature_out(self):
        """ GUI-210 (c): a text opened with one of the signatures at its end (a draft of before, a template) gives
        it up - it is the chosen signature now and shown grey, never twice """
        from gui.msgcenter import compose_model as cm
        from gui.msgcenter import signature_model as sm
        if not self._text:
            return
        body = self._body()
        name = sm.name_in_body(self._sig_cfg(), body)
        if not name:
            return
        self._sig_name = name
        self._text.delete('1.0', tk.END)
        self._text.insert('1.0', cm.insert_signature(body, ''))

    def _recall_signature(self):
        """ GUI-210 (c): the signature chosen when this draft / template was saved (saved without it) """
        from gui.msgcenter import compose_model as cm
        key = str(self._reply_msg.get('sig_of') or '')
        memo = ui_access.mirror_of(self._owner).get_guiPARM_main_param_by_key(cm.SIG_MEMO_KEY) or {}
        if key and isinstance(memo, dict) and isinstance(memo.get(key), str):
            self._sig_name = memo[key]

    def _remember_signature(self, kind: str, mid, drop: str = ''):
        """ the signature chosen for this saved draft / template ('D' / 'T' and its mid); drop: an entry that goes
            (the draft that was sent). Only a choice of the menu is kept - else the default of sender and type """
        from gui.msgcenter import compose_model as cm
        key = cm.sig_memo_key(kind, mid)
        mirror = ui_access.mirror_of(self._owner)
        parm = dict(mirror.load_guiPARM_main() or {})
        old = parm.get(cm.SIG_MEMO_KEY) if isinstance(parm.get(cm.SIG_MEMO_KEY), dict) else {}
        memo = cm.sig_memo_set(old, key, self._sig_name) if key else dict(old)
        if drop:
            memo = cm.sig_memo_set(memo, drop, None)
        if memo == old:
            return
        parm[cm.SIG_MEMO_KEY] = memo
        ui_access.gui_cfg_set(self._owner, 'gui_main_parm', parm)

    def _sig_changed(self):
        self._show_sig_name()
        self._show_preview()

    def _show_sig_name(self):
        """ the menu head names the signature the mail goes with """
        name = self._sig_now()
        self._sig_var.set(name)
        self._menubar.entryconfigure(self._sig_index, label=self._sig_label(name))

    def _fill_sig_menu(self):
        from gui.msgcenter import signature_model as sm
        cfg = self._sig_cfg()
        self._sig_var.set(self._sig_now(cfg))
        menu = self._sig_menu
        menu.delete(0, tk.END)
        for name, shown in [('', self._getTabStr('mc_sig_none'))] + [(n, n) for n in sm.names(cfg)]:
            menu.add_radiobutton(label=shown, value=name, variable=self._sig_var,
                                 command=lambda n=name: self.choose_signature(n))
        manager = getattr(self._root_win, 'toplevel_manager', None)
        if callable(getattr(manager, 'open_window', None)):
            menu.add_separator()
            menu.add_command(label=self._getTabStr('mc_sig_open'),
                             command=lambda: manager.open_window('pms_signatures'))

    def choose_signature(self, name: str):
        """ this signature for the mail ('' = none): only the grey preview changes, never the text (GUI-210 (c)) """
        self._sig_name = str(name or '')
        self._sig_changed()

    def _with_signature(self, text: str) -> str:
        """ the text as it is sent: the signature below '-- ' after it (before the core's mail footer); none for a
        7PLUS text (the core sends it without its footer, too) """
        from gui.msgcenter.compose_model import SIG_SEPARATOR
        from gui.msgcenter.footer_preview import has_7plus
        sig = self._sig_text()
        if not sig or has_7plus(text):
            return text
        return text.rstrip('\n') + '\n\n' + SIG_SEPARATOR + '\n' + sig + '\n'

    def _init_upper_btn_frame(self, root_frame):
        self._send_btn = ttk.Button(root_frame,
                                    text=self._getTabStr('send'),
                                    command=self._btn_send_msg)
        self._send_btn.pack(side=tk.LEFT, expand=False)
        ttk.Button(root_frame,
                  text=self._getTabStr('save_draft'),
                  command=self._btn_save_msg
                  ).pack(side=tk.LEFT, expand=False, padx=10)
        # PRIO 86: templates (flag VL) through DEV-BBS' write facade
        ttk.Button(root_frame,
                   text=self._getTabStr('mc_save_template'),
                   command=self._btn_save_template
                   ).pack(side=tk.LEFT, expand=False)
        self._attach_btn = ttk.Button(root_frame, text=self._getTabStr('mc_att_btn'), command=self._btn_attach)
        self._attach_btn.pack(side=tk.LEFT, expand=False, padx=10)
        self._attach_tip = self._add_tip(self._attach_btn, '')
        self._attach_btn_state()
        from gui.gui_classes.guiCL_tooltip import HelpButton
        from gui.msgcenter.attach_model import HELP_TOPIC
        from gui.msgcenter.signature_win import help_text
        HelpButton(root_frame, help_text(POPT_CFG.get_guiCFG_language(), HELP_TOPIC),
                   title=self._getTabStr('mc_att_title')).pack(side=tk.LEFT, expand=False)
        ttk.Button(root_frame,
                  text=self._getTabStr('discard'),
                  command=self._btn_delete_all
                  ).pack(side=tk.RIGHT, expand=False, anchor='e')

    def _init_header_frame(self, root_frame):
        from_frame  = ttk.Frame(root_frame)
        to_frame    = ttk.Frame(root_frame)
        subj_frame  = ttk.Frame(root_frame)
        from_frame.pack(side=tk.TOP, expand=True, anchor='w', padx=10, pady=10)
        to_frame.pack(side=tk.TOP,   expand=True, anchor='w', padx=10, pady=5, fill=tk.X)
        subj_frame.pack(side=tk.TOP, expand=True, anchor='w', padx=10, pady=5)
        self._init_attach_line(root_frame, after=subj_frame)

        ttk.Label(from_frame, text=f"{self._getTabStr('from')}: ").pack(side=tk.LEFT, expand=False)

        self._from_menu = ttk.OptionMenu(from_frame, self._from_call_var, '', '')
        self._from_menu.pack(side=tk.LEFT, fill=tk.X, expand=False, padx=25)
        self._from_chosen, self._from_shown = None, None
        self._fill_sender_menu()

        typ_frame = ttk.Frame(from_frame)
        typ_frame.pack(side=tk.LEFT, expand=True, padx=130)
        ttk.Label(typ_frame, text='Typ: ').pack(side=tk.LEFT, expand=False, )
        opt = [self._msg_typ_var.get()] + ['P', 'B']
        ttk.OptionMenu(typ_frame,
                      self._msg_typ_var,
                      *opt, ).pack(side=tk.LEFT, expand=False, )


        ttk.Label(from_frame, text='FWD-BBS: ').pack(side=tk.LEFT, expand=False, padx=25)
        self._home_bbs_var.set('AUTO')
        self._home_menu = ttk.OptionMenu(from_frame, self._home_bbs_var, 'AUTO', 'AUTO')
        self._home_menu.pack(side=tk.LEFT, expand=False)
        self._fill_home_menu()


        ttk.Label(to_frame, text=f"{self._getTabStr('to')}: ").pack(side=tk.LEFT, expand=False)
        self._to_call_ent = ttk.Entry(to_frame,
                                     textvariable=self._to_call_var,
                                     # highlightcolor='blue',
                                     # fg='white',
                                     # bg='black',
                                     width=40)
        self._to_call_ent.pack(side=tk.LEFT, expand=False, padx=35)
        self._to_call_ent.bind('<KeyRelease>',
                               lambda event: get_typed(event, self._chiefs, self._to_call_var, self._to_call_ent))
        self._to_call_ent.bind('<Key>', lambda event: detect_pressed(event, self._to_call_ent))
        ttk.Label(to_frame, text='CC: ').pack(side=tk.LEFT, expand=False, padx=20)
        self._cc_entry = ttk.Entry(to_frame,
                                  textvariable=self._to_cc_call_var,
                                  width=40)
        self._cc_entry.pack(side=tk.LEFT, expand=False)
        self._cc_entry.bind('<KeyRelease>',
                            lambda event: get_typed(event, self._chiefs, self._to_cc_call_var, self._cc_entry))
        self._cc_entry.bind('<Key>', lambda event: detect_pressed(event, self._cc_entry))

        ttk.Label(subj_frame, text=f"{self._getTabStr('subject')}: ").pack(side=tk.LEFT, expand=False)
        ttk.Entry(subj_frame,
                 textvariable=self._subject_var,
                 width=91).pack(side=tk.LEFT, expand=False)

    # ====================================== attachments (PRIO 88 stage 5, GUI-200/202)
    def _init_attach_line(self, root_frame, after):
        """ the line below the subject: hidden without a file (the text keeps its room, no window scroll) """
        self._attach_frame = ttk.Frame(root_frame)
        self._attach_after = after
        self._attach_zip   = tk.BooleanVar(self, True)
        ttk.Label(self._attach_frame, text=self._getTabStr('mc_att_label')).pack(side=tk.LEFT, expand=False)
        self._attach_lbl = ttk.Label(self._attach_frame, text='', anchor='w', justify='left', width=1)
        # wraps at its own width: a long reason never widens the window, it takes a second line from the text
        follow_wrap(self._attach_lbl, (self._attach_lbl,), lambda w: max(80, w - 4), add=None)
        self._attach_lbl.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(8, 8))
        self._attach_tip = self._add_tip(self._attach_lbl, '')
        ttk.Button(self._attach_frame, text=self._getTabStr('mc_att_remove'), command=self._btn_attach_remove
                   ).pack(side=tk.RIGHT, expand=False)
        ttk.Checkbutton(self._attach_frame, text=self._getTabStr('mc_att_zip'), variable=self._attach_zip,
                        command=self._attach_changed).pack(side=tk.RIGHT, expand=False, padx=(0, 8))
        self._msg_typ_var.trace_add('write', lambda *_a: self._attach_changed())

    def _add_tip(self, widget, text):
        from gui.gui_classes.guiCL_tooltip import Tooltip
        tip = {'text': text}
        self._tips.append(Tooltip(widget, lambda: tip['text']))
        return tip

    def _is_local(self) -> bool:
        client = ui_access.client_of(self._owner)
        return client is not None and getattr(client, 'origin', 'local') == 'local'

    def _ask(self, query, done, /, **args):
        from gui.msgcenter.attach_model import _ask
        return _ask(self._owner, query, done, **args)

    def _btn_attach(self, event=None):
        from tkinter import filedialog
        if self._attach_busy or ac.button_off(self._pms_cfg, self._is_local()):
            return
        paths = filedialog.askopenfilenames(parent=self, title=self._getTabStr('mc_att_title'))
        if not paths:
            return
        refused = self._attach.add(paths)
        if refused:
            messagebox.showwarning(title=self._getTabStr('mc_att_title'), message=self._getTabStr(refused),
                                   parent=self)
        self._attach_changed()

    def _btn_attach_remove(self, event=None):
        if self._attach_busy:
            return
        self._attach.clear()
        self._attach_changed()

    def _attach_changed(self):
        """ the choice, the type or ZIP changed: ask the plan again """
        if not self._attach:
            self._attach_plan.drop()
        else:
            self._attach_plan.ask(ac.plan_args(self._attach, self._msg_typ_var.get(), self._attach_zip.get()),
                                  self._attach_show)
        self._attach_show()

    def _attach_show(self):
        if not self.winfo_exists():
            return
        state, text, tip = ac.line(self._attach, self._attach_plan.plan, self._msg_typ_var.get(),
                                   ac.types_of(self._pms_cfg), self._attach_zip.get(), self._getTabStr)
        if state == ac.EMPTY:
            self._attach_frame.pack_forget()
        elif not self._attach_frame.winfo_ismapped():
            self._attach_frame.pack(side=tk.TOP, fill=tk.X, expand=False, padx=10, pady=(0, 4),
                                    after=self._attach_after)
        color = {ac.BAD: 'red', ac.OFF: 'grey'}.get(state, '')
        self._attach_lbl.configure(text=text, foreground=color)
        self._attach_tip['text'] = tip
        # GUI-200: a choice that cannot go keeps 'Send' off (the text alone: remove the files)
        self._send_btn.state(['disabled' if state in (ac.BAD, ac.OFF) or self._attach_busy else '!disabled'])

    def _send_attach(self):
        """ bbs.attach_send for the text mail just sent; the window stays open when it is refused """
        args = ac.send_args(self._msg_data, self._attach, self._attach_zip.get(), self._home_bbs_var.get())
        self._attach_busy = True
        self._attach_show()
        if not ui_access.core_call_then(self._owner, ac.SEND, self._on_attach_sent, **args):
            self._on_attach_sent(False, ac.FAILED)

    def _on_attach_sent(self, ok, error=''):
        if not self.winfo_exists():
            return
        self._attach_busy = False
        if ok:
            self._attach.clear()
            self._attach_changed()
            self._after_text()
            return
        key, detail = ac.result_key(error)
        if key == ac.PARTIAL:
            self._attach.clear()            # parts went: sending all again would double them
            message = self._getTabStr('mc_att_partial').format(detail or '-')
        else:
            reason = self._getTabStr(key)
            if key == ac.FAILED and detail:
                reason = f'{reason} ({detail})'     # no bbs_7p_* key: what the core said (no path in it)
            message = self._getTabStr('mc_att_text_sent').format(reason)
        self._attach_changed()
        messagebox.showwarning(title=self._getTabStr('mc_att_title'), message=message, parent=self)

    def _init_txt_frame(self, root_frame):
        frame = ttk.Frame(root_frame)
        frame.pack(side=tk.TOP, fill=tk.BOTH, expand=True)

        self._text = tk.Text(frame,
                           font=fonts.mono(self, self.text_size),
                           bd=0,
                           height=3,
                           borderwidth=0,
                           background='black',
                           foreground='white',
                           insertbackground='white',
                             relief="flat",  # Flache Optik für ttk-ähnliches Aussehen
                             highlightthickness=0,
                           # state="disabled",
                           )
        scrollbar = ttk.Scrollbar(
            frame,
            orient=tk.VERTICAL,
            command=self._text.yview
        )
        # PRIO 90 E6: the grey footer preview below the text, not editable (a label); packed before the text
        # frame when shown - a small window keeps it and the text shrinks (no scroll, 1280x720)
        self._txt_frame = frame
        # R71 user wish: the preview folds - a narrow head line '▸ Signature/footer (preview)' opens and closes it,
        # folded (factory) the text gets the room; the state is kept in the GUI config (gui_cfg_mail_sig_open).
        # Sending is the same either way: signature and footer are added as before
        self._preview_box = ttk.Frame(root_frame)
        self._preview_open = self._sig_open_cfg()
        self._preview_head = ttk.Label(self._preview_box, text='', anchor='w', cursor='hand2', padding=(4, 0))
        self._preview_head.pack(side=tk.TOP, fill=tk.X)
        self._preview_head.bind('<Button-1>', lambda _e: self._toggle_preview())
        self._footer_lbl = tk.Label(self._preview_box, text='', anchor='w', justify=tk.LEFT, foreground='grey50',
                                    font=fonts.mono(self, max(6, self.text_size - 2)), padx=4, pady=0)
        self._text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.LEFT, fill=tk.Y, expand=False)
        self._text.config(yscrollcommand=scrollbar.set)
        self._text.bind("<KeyRelease>", self._on_key_release_inp_txt)

    def _init_footer_frame(self, root_frame):
        footer_frame = ttk.Frame(root_frame, height=15)
        footer_frame.pack(side=tk.TOP, fill=tk.BOTH, expand=False)
        # PRIO 211: the entries are set by _enc_refresh ('Auto (..)' first, then the fixed charsets)
        txt_encoding_ent = tk.OptionMenu(footer_frame, self._var_enc_show, *ENCODINGS)
        self._enc_menu = txt_encoding_ent['menu']
        fg, bg = self._get_colorMap()
        txt_encoding_ent.configure(
            font=(None, 6),
            border=0,
            borderwidth=0,
            height=1,
            fg=fg,
            bg=bg,
            relief="flat",  # Flache Optik für ttk-ähnliches Aussehen
            highlightthickness=0,
        )
        txt_encoding_ent.pack(side=tk.RIGHT, fill=tk.BOTH, expand=False)

        ttk.Label(footer_frame,
                 textvariable=self._var_msg_size,
                 font=(None, 7),
                 ).pack(side=tk.LEFT, fill=tk.BOTH, expand=False)

    def _increase_textsize(self):
        self.text_size += 1
        self.text_size = max(self.text_size, 3)
        self._text.configure(font=fonts.mono(self, self.text_size))

    def _decrease_textsize(self):
        self.text_size -= 1
        self.text_size = max(self.text_size, 3)
        self._text.configure(font=fonts.mono(self, self.text_size))

    def _init_data_f_reply(self):
        if self._reply_msg.get('flag', '') == 'E':
            self._data_for_draft_msg()
        else:
            self._data_for_reply_msg()

    def _data_for_reply_msg(self):
        if self._reply_msg.get('typ', 'P') == 'B':
            to_add = self._reply_msg['to_call']
            to_bbs = self._reply_msg['to_bbs']
            if to_bbs:
                to_add = to_add + '@' + to_bbs
        else:
            to_add = self._reply_msg['from_call']
            to_bbs = self._reply_msg['from_bbs']
            if to_bbs:
                to_add = to_add + '@' + to_bbs
            self._preset_sender(self._reply_msg['to_call'])

        rep_msg = decode_body(self._reply_msg.get('msg', b''), self._reply_msg.get('enc', ENC_AUTO))
        # subject = 'RE: ' + self._reply_msg['subject']
        rep_msg = '> ' + rep_msg.replace('\r', '\n> ') + '\n'
        rep_msg = f"{self._reply_msg['time']} fm {self._reply_msg['from_call']}:\n\n" + rep_msg
        self._msg_typ_var.set(self._reply_msg['typ'])
        self._to_call_var.set(to_add)
        self._subject_var.set(reply_subject(self._reply_msg.get('subject', '')))     # PRIO 174: Re^n
        # PRIO 211: Auto follows the mail answered (rule 2 b) - 'Auto' reads, never writes
        self._enc = ComposeCharset(self._reply_msg.get('msg', b''), self._reply_msg.get('enc', ENC_AUTO))
        self._text.insert('1.0', rep_msg)
        self._text.focus_set()

    def _data_for_draft_msg(self):
        to_add = self._reply_msg['to_call']
        to_bbs = self._reply_msg['to_bbs']
        if to_bbs:
            to_add = to_add + '@' + to_bbs
        self._preset_sender(self._reply_msg.get('from_call', ''))
        rep_msg = decode_body(self._reply_msg.get('msg', b''), self._reply_msg.get('enc', ENC_AUTO))
        rep_msg = rep_msg.replace('\r', '\n')
        self._msg_typ_var.set(self._reply_msg['typ'])
        self._to_call_var.set(to_add)
        self._subject_var.set(self._reply_msg['subject'])
        self._enc = self._draft_charset(self._reply_msg)       # shown by the first _enc_refresh after the build
        self._text.insert('1.0', rep_msg)
        self._text.focus_set()

    def _btn_send_msg(self, event=None):
        """ Cleanup hunt r42 (CLEANUP>BBS-12): a failed save or send is shown and the window stays open; the
        draft is reused on the next click (no new draft per click); a failed CC is shown. Fern-GUI S2 order 6:
        saved and queued by one bbs.msg_save job, the answer comes later (SaveWatch) """
        if self._save_watch.busy or self._attach_busy:
            return
        if self._text_sent:                 # the text went before: only the attachment / CC are left
            if self._attach:
                self._send_attach()
            else:
                self._after_text()
            return
        if not self._save_msg():
            self._show_not_saved()
            return
        if not self._dest_call_check():
            self._save_draft(lambda ok, error, mid: None)       # kept as draft as before; the check said why
            return
        self._save_msg(with_signature=True)                     # GUI-210 (c): the signature goes with the mail
        self._save_draft(self._on_sent, send=True)

    def _on_sent(self, ok, error, mid):
        if not self.winfo_exists():
            return
        if not ok:
            if error == 'not queued':
                messagebox.showerror(title=self._getTabStr('bbs_send_failed_title'),
                                     message=self._getTabStr('bbs_send_failed'), parent=self)
            else:
                self._show_not_saved(error)
            return
        self._remember_sender(self._msg_data.get('sender', ''))
        self._text_sent = True
        if self._attach:
            self._send_attach()             # GUI-205 (2): the files after the text mail, the subject as prefix
            return
        self._after_text()

    def _after_text(self):
        """ the text mail (and its files) went: the CC copy, then the window closes """
        if not self._msg_data.get('cc_add', ''):
            self._close()
            return
        cc_msg = self._cc_msg()
        if cc_msg is None:
            self._on_cc_sent(False, '', 0)
            return
        self._save_watch.msg_save(self._on_cc_sent, msg=cc_msg, mid=0, send=True, home_bbs=self._home_bbs_var.get())

    def _on_cc_sent(self, ok, error, mid):
        if not self.winfo_exists():
            return
        if not ok:
            messagebox.showwarning(title=self._getTabStr('bbs_send_failed_title'),
                                   message=self._getTabStr('bbs_send_cc_failed').format(self._msg_data.get('cc_add')),
                                   parent=self)
        self._close()

    def _show_not_saved(self, error=''):
        message = self._getTabStr('not_save_draft_hint2')
        if error and error not in ('not saved',):
            message = f'{message}\n{error}'
        messagebox.showerror(title=self._getTabStr('not_save_draft_hint1'), message=message, parent=self)

    def _save_draft(self, on_done, send=False):
        """ bbs.msg_save of self._msg_data: this window's draft again (or the draft it was opened with) """
        saved_as = self._draft_mid or self._opened_draft_mid()

        def done(ok, error, mid):
            if mid:
                self._draft_mid = mid       # the next click updates this draft, no new one (Cleanup hunt r42)
            if ok and send and saved_as:    # sent: the entry of the draft it came from goes
                self._remember_signature('D', 0, drop=f'D{saved_as}')
            elif ok and mid and not send:
                self._remember_signature('D', mid)
            on_done(ok, error, mid)
        mid = saved_as
        return self._save_watch.msg_save(done, msg=dict(self._msg_data), mid=mid, send=send,
                                         home_bbs=self._home_bbs_var.get() if send else '')

    def _opened_draft_mid(self) -> int:
        """ the mid of the draft this window was opened with; a received mail (answer, forward) has none here:
            its mid is not one of the outbox (the core saves a new message then, too) """
        mid = self._reply_msg.get('mid')
        if self._reply_msg.get('flag', '') != 'E' or isinstance(mid, bool) or not isinstance(mid, int):
            return 0
        return max(mid, 0)

    def _btn_save_msg(self, event=None):
        if self._save_watch.busy:
            return
        if not self._save_msg():
            self._show_not_saved()
            return
        self._save_draft(self._on_draft_saved)

    def _on_draft_saved(self, ok, error, mid):
        if not self.winfo_exists():
            return
        if ok:
            self._tell_center()
            messagebox.showinfo(title=self._getTabStr('save_draft_hint1'), message=self._getTabStr('save_draft_hint2'),
                                parent=self)
        else:
            self._show_not_saved(error)

    def _btn_save_template(self, event=None):
        """ PRIO 86: save as template (flag VL), DB in the core's worker (bbs.template_save); an edited template is
            overwritten """
        from gui.msgcenter.compose_model import template_row
        if self._save_watch.busy:
            return
        row = template_row(self._from_call_var.get(), self._to_call_var.get(), self._msg_typ_var.get(),
                           self._subject_var.get(), str(self._text.get('1.0', tk.END)[:-1]),
                           getattr(self, '_template_mid', None) or self._reply_msg.get('template_mid'))
        mid = int(row.pop('mid', 0) or 0)

        def done(ok, error, got):
            if not self.winfo_exists():
                return
            if ok:
                self._template_mid = got
                self._remember_signature('T', got)
                self._tell_center()
                messagebox.showinfo(title=self._getTabStr('mc_f_templates'),
                                    message=self._getTabStr('mc_template_saved'), parent=self)
            else:
                messagebox.showerror(title=self._getTabStr('mc_f_templates'),
                                     message=f"{self._getTabStr('not_save_draft_hint2')}\n{error or ''}", parent=self)
        self._save_watch.template_save(done, row=row, mid=mid)

    def _btn_delete_all(self, event=None):
        # self.lower()
        if messagebox.askokcancel(title=self._getTabStr('del_message_hint1'), message=self._getTabStr('del_message_hint2'), parent=self):
            self._text.delete('1.0', tk.END)
            self._subject_var.set('')
            self._to_cc_call_var.set('')
            self._to_call_var.set('')
        # self.lift()

    def _sender_choice(self) -> tuple:
        """ (sender calls in menu order, the one chosen). GUI-210 (b): an own station with a signature of its own
            (pms_signatures default entry of the call) that is no BBS call first; else the remembered sender if it
            is still an own station (R63); else the first station that is not a BBS call of this station
            (cfg/pms_compose_cfg.sender_choice, BBS and box calls at the back) """
        from gui.msgcenter import signature_model as sm
        mirror = ui_access.mirror_of(self._owner)
        calls = list((mirror.get_stat_CFGs_by_typ(CLI_TYP_SYSOP) or {}).keys())
        boxes = [self._pms_cfg.get('user', '')] + list((mirror.get_stat_CFGs_by_typ(CLI_TYP_BOX) or {}).keys())
        self._sender_boxes = {compose_cfg.base_call(c) for c in boxes if compose_cfg.base_call(c)}
        last = mirror.get_guiPARM_main_param_by_key(compose_cfg.LAST_FROM_KEY) or ''
        ordered, chosen = compose_cfg.sender_choice(calls, boxes, last)
        signed = sm.signed_calls(self._sig_cfg(), [c for c in ordered if not self._is_box(c)])
        return ordered, (signed[0] if signed else chosen)

    def _is_box(self, call: str) -> bool:
        return compose_cfg.base_call(call) in self._sender_boxes

    def _preset_sender(self, call: str):
        """ the sender a mail names (draft, template, answered PN) - only an own station that is no BBS call; the
            window's own choice stays else (GUI-210 (b): the center gave the BBS call of this station) """
        call = str(call or '').strip().upper()
        if call and call in self._sender_opts and not self._is_box(call):
            self._from_call_var.set(call)

    def _remember_sender(self, sender: str):
        """ R63: the sender of a sent mail is chosen next time (gui_main_parm, the GUI's own area) """
        sender = str(sender or '').strip().upper()
        mirror = ui_access.mirror_of(self._owner)
        parm = dict(mirror.load_guiPARM_main() or {})
        if not sender or parm.get(compose_cfg.LAST_FROM_KEY) == sender:
            return
        parm[compose_cfg.LAST_FROM_KEY] = sender
        ui_access.gui_cfg_set(self._owner, 'gui_main_parm', parm)

    def _save_msg(self, with_signature=False):
        """ the fields of the message into self._msg_data (bbs.msg_save's msg); False with a log line if one is
            missing. Saving is bbs.msg_save's (_save_draft). with_signature: the text as it is sent (GUI-210 (c));
            a draft or template is saved without it """
        sender = self._from_call_var.get().upper()
        if not sender:
            logger.error("PMS-newMSG: sender")
            return False
        regio_add = str(self._pms_cfg.get('regio', '')).upper()
        bbs_call  = str(self._pms_cfg.get('user', '')).upper()
        sender_bbs = bbs_call + '.' + regio_add

        if any((not regio_add, not bbs_call)):
            logger.error(f"PMS-newMSG: regio_add/bbs_call: {regio_add}/{bbs_call}")
            return False
        recv_call = self._to_call_var.get().upper()
        if not recv_call:
            logger.error("PMS-newMSG: recv_call")
            return False
        tmp = recv_call.split('@')
        if len(tmp) == 1:
            recv_call, recv_bbs = tmp[0], ''
        elif len(tmp) == 2:
            recv_call, recv_bbs = tmp[0], tmp[1]
        else:
            logger.error("PMS-newMSG: len(recv_bbs)")
            return False

        typ = self._msg_typ_var.get()
        if typ not in ['P', 'B']:
            logger.error("PMS-newMSG: typ")
            return False
        subj = self._subject_var.get()
        if not subj:
            logger.error("PMS-newMSG: subj")
            return False
        if typ == 'P':
            if not recv_bbs:
                recv_bbs = sender_bbs
            if not '.' in recv_bbs:
                tmp_bbs = self._prmail(recv_bbs)
                if tmp_bbs:
                    recv_bbs = tmp_bbs

        msg_text    = str(self._text.get('1.0', tk.END)[:-1])
        if with_signature:
            msg_text = self._with_signature(msg_text)
        msg_text    = zeilenumbruch_lines(msg_text)
        self._msg_data = {
            'sender':        sender,
            'sender_bbs':    sender_bbs,
            'receiver':      recv_call.upper(),
            'recipient_bbs': recv_bbs.upper(),
            'subject':       subj,
            'text':          msg_text.replace('\n', '\r'),
            'encoding':      self._var_encoding.get(),
            'message_type':  typ,
            'cc_add':        self._to_cc_call_var.get(),
        }
        return True

    def _cc_msg(self):
        """ the CC copy of self._msg_data (a PN 'CC: subject' to cc_add), None if the address is wrong (warned) """
        tmp = self._msg_data.get('cc_add', '').split('@')
        if len(tmp) == 1:
            recv_call, recv_bbs = tmp[0], ''
        elif len(tmp) == 2:
            recv_call, recv_bbs = tmp[0], tmp[1]
        else:
            logger.error("PMS-newMSG: len(recv_bbs)")
            return None
        cc_msg = dict(self._msg_data, receiver=recv_call.upper(), recipient_bbs=recv_bbs.upper(), message_type='P',
                      subject='CC: ' + self._msg_data.get('subject', ''))
        if not self._dest_call_check(cc_msg):
            return None
        return cc_msg

    # ---------------------------------------------------------------- PRIO 98 (R71): asked without waiting
    def _ask_soon(self, name: str, done, /, **args) -> int:
        """ the query over query_async, done(ok, error, value) in a later round of the collector; a stand-in
            without one (bbs_link.async_ok false: tests, a client without query_async) asks at once as before """
        from gui.bbs_gui.bbs_settings.bbs_link import async_ok
        if async_ok(self._owner):
            ticket = ui_access.core_query_async(self._owner, name, self._alive(self._again_on_fail(name, done, args)),
                                                **args)
            if ticket:
                return ticket
        done(True, '', ui_access.core_query(self._owner, name, **args))
        return -1

    def _again_on_fail(self, name, done, args):
        """ NETMAP-LEER (R73): done as it came; without an answer (timeout, refusal, no connection) the query is
            asked again later (before: once per window - the attachment button, the menus stayed as at the start) """
        again = self.__dict__.setdefault('_asks_again', {}).setdefault(name, AskAgain())

        def came(ok, error, value=None):
            done(ok, error, value)
            if ok:
                again.answered()
            else:
                after_again(self, again, lambda: self._ask_soon(name, done, **args))
        return came

    # ---------------------------------------------------------------- PRIO 211: the charset of the mail
    @staticmethod
    def _draft_charset(reply_msg) -> ComposeCharset:
        """ a reply of the message center (flag E, the quote as text) carries what the answered mail was read in;
            a draft or template keeps the charset it was saved in as chosen by hand """
        reply_msg = dict(reply_msg or {})
        if 'answered_charset' in reply_msg:
            cc = ComposeCharset()
            cc.answered = str(reply_msg.get('answered_charset') or '')
            return cc
        enc = reply_msg.get('enc', ENC_AUTO)
        return ComposeCharset(hand='' if is_auto(enc) else enc)

    def _enc_refresh(self):
        """ the charset of the mail and the choice after a change (type, addressee, a pick) """
        typ = self._msg_typ_var.get()
        enc = self._enc.effective(typ)
        if self._var_encoding.get() != enc:
            self._var_encoding.set(enc)
        self._var_enc_show.set(self._enc.label(typ))
        menu = self._enc_menu
        if menu is None:
            return
        try:
            menu.delete(0, 'end')
            for value in self._enc.entries(typ):
                menu.add_command(label=value, command=lambda v=value: self._enc_pick(v))
        except tk.TclError:
            return                          # the window is going

    def _enc_pick(self, value: str):
        """ rule 4: a hand choice holds for this mail (never into the user DB); 'Auto (..)' is automatic again """
        self._enc.pick(value)
        self._enc_refresh()

    def _enc_addressee_soon(self):
        """ rule 3: the addressee was typed - its user DB entry, asked once the typing pauses """
        if self._enc_after is not None:
            try:
                self.after_cancel(self._enc_after)
            except tk.TclError:
                pass                        # already run or the window is going
        try:
            self._enc_after = self.after(400, self._enc_ask_addressee)
        except tk.TclError:
            self._enc_after = None

    def _enc_ask_addressee(self):
        self._enc_after = None
        call = addressee_call(self._to_call_var.get())
        if call == self._enc_asked:
            return
        self._enc_asked = call
        if not call:
            self._enc.station_came('', None)
            self._enc_refresh()
            return
        self._ask_footer('bbs.addressee_charset', lambda ok, _e, entry=None: self._enc_entry_came(call, ok, entry),
                         call=call)

    def _enc_entry_came(self, call: str, ok: bool, entry):
        if call != addressee_call(self._to_call_var.get()):
            return                          # the addressee changed meanwhile: its own answer comes
        self._enc.station_came(call, entry if ok else None)
        self._enc_refresh()

    def _ask_footer(self, name: str, done, /, **args) -> int:
        """ FooterPreview's ask: query_async; a stand-in without it the way before (core_query_then) """
        from gui.bbs_gui.bbs_settings.bbs_link import async_ok
        if async_ok(self._owner):
            ticket = ui_access.core_query_async(self._owner, name, self._alive(done), **args)
            if ticket:
                return ticket
        return ui_access.core_query_then(self._owner, name, done, **args)

    def _alive(self, done):
        """ done only while the window is there (an answer after closing calls nothing) """
        def came(ok, error, value=None):
            try:
                if not self.winfo_exists():
                    return
            except tk.TclError:
                return
            done(ok, error, value)
        return came

    def _compose_cfg_came(self, ok, _error, cfg=None):
        """ bbs.compose_cfg: kept on the main window as start value of the next window, then the parts that
            depend on it - the attachment button, the FWD-BBS menu, the sender menu (as long as it is unchanged) """
        if not ok or not isinstance(cfg, dict):
            return
        self._pms_cfg, self._cfg_came = dict(cfg), True
        try:
            setattr(self._root_win, KEPT_CFG_ATTR, dict(cfg))
        except (AttributeError, TypeError):
            pass
        self._attach_btn_state()
        self._fill_home_menu()
        self._fill_sender_menu()

    def compose_ready(self) -> bool:
        """ bbs.compose_cfg has answered (tests wait for it; the window works before with the kept value) """
        return self._cfg_came

    def _attach_btn_state(self):
        off = ac.button_off(self._pms_cfg, self._is_local())
        self._attach_btn.state(['disabled'] if off else ['!disabled'])
        self._attach_tip['text'] = self._getTabStr(off) if off else ''

    def _fill_home_menu(self):
        choose = self._home_bbs_var.get() or 'AUTO'
        opt = ['AUTO'] + [str(x) for x in (self._pms_cfg.get('home_bbs') or []) if str(x) != 'AUTO']
        if tuple(opt) != getattr(self, '_home_shown', None):
            self._home_shown = tuple(opt)
            self._home_menu.set_menu(choose if choose in opt else 'AUTO', *opt)

    def _fill_sender_menu(self):
        """ the sender menu; the choice is made again while the user has not picked another sender """
        opt, chosen = self._sender_choice()
        self._sender_opts = list(opt)
        now = self._from_call_var.get()
        if self._from_chosen is not None and now != self._from_chosen and now in opt:
            chosen = now                        # picked by the user: kept
        menu = (chosen, tuple(opt)) if opt else ('', ('',))
        if menu == self._from_shown:
            return                              # unchanged: no write on the variable (signature default)
        self._from_shown = menu
        self._from_chosen = menu[0] if opt else None
        self._from_menu.set_menu(menu[0], *menu[1])

    def _chiefs_came(self, book=None, sysops=None):
        """ PRIO 86 E7: the address book first (favourites in front), then the BBS sysops, then DEV_PRMAIL_ADD;
            the list object stays the same (the entries' key bindings hold it) """
        if book is not None:
            self._book_rows = [r for r in book if isinstance(r, dict)]
        if sysops is not None:
            self._sysop_mails = [str(x) for x in sysops]
        got = list(dict.fromkeys([r['prmail'] for r in (self._book_rows or ()) if r.get('prmail')]
                                 + list(self._sysop_mails or ())))
        if DEV_PRMAIL_ADD not in got:
            got.append(DEV_PRMAIL_ADD)
        self._chiefs[:] = got

    def _prmail(self, call: str) -> str:
        """ the home BBS address of a call (userdb.prmail); '' without an answer of the core """
        return str(ui_access.core_query(self._owner, 'userdb.prmail', call=call) or '')

    def _dest_call_check(self, msg_data=None):
        msg_data = self._msg_data if msg_data is None else msg_data
        to_call = str(msg_data.get('receiver', ''))
        to_bbs  = str(msg_data.get('recipient_bbs', ''))
        msg_typ = str(msg_data.get('message_type', ''))
        # to_address = f"{to_call}@{to_bbs}"
        if not to_call:
            self._to_call_warning()
            return False
        # R46 (KOORDINATION>BBS-71): a bulletin without @BBS is a local bulletin (bbs_main._is_fwd_local, no
        # distributor) and goes without a warning; a PN needs a BBS with a dot (H address), one warning, not sent
        if '.' not in to_bbs and msg_typ == 'P':
            self._to_call_warning()
            return False
        return True

    def _to_call_warning(self):
        self._to_call_ent.focus_set()
        WarningMsg(self._getTabStr('invalid_call_warning1'),
                   self._getTabStr('invalid_call_warning2'))
        self.lift()

    def _update_footer(self):
        if self._text is None:
            return
        try:
            self._text.edit_modified(False)     # <<Modified>> comes again only after a reset (reply text)
        except tk.TclError:
            return                  # the window is going
        self._footer.update(self._msg_typ_var.get(), self._var_encoding.get(), self._body())

    def _on_text_modified(self, event=None):
        """ every change of the text (keys, paste, signature, F-text): only the 7PLUS check of the preview """
        try:
            self._text.edit_modified(False)
        except tk.TclError:
            return                  # the window is going
        self._footer.body_changed(self._body())

    def _show_footer(self, text: str):
        """ FooterPreview's show: the footer block (or nothing) """
        self._footer_text = text or ''
        self._show_preview()

    def _show_preview(self):
        """ grey below the text: the signature below '-- ', then the mail footer - what the mail gets when it is
            sent (GUI-210 (c)); nothing without both """
        from gui.msgcenter.compose_model import SIG_SEPARATOR
        from gui.msgcenter.footer_preview import has_7plus
        lbl = self._footer_lbl
        if lbl is None:
            return
        sig = '' if has_7plus(self._body()) else self._sig_text()     # a 7PLUS text goes without (_with_signature)
        text = '\n'.join(part for part in ((SIG_SEPARATOR + '\n' + sig) if sig else '', self._footer_text) if part)
        box = self._preview_box
        try:
            lbl.configure(text=text)
            self._preview_head.configure(text=('▾ ' if self._preview_open else '▸ ') + self._getTabStr('mail_sig_preview'))
            if self._preview_open and text:
                if not lbl.winfo_manager():
                    lbl.pack(side=tk.TOP, fill=tk.X, expand=False)
            elif lbl.winfo_manager():
                lbl.pack_forget()
            if text and not box.winfo_manager():
                box.pack(side=tk.BOTTOM, fill=tk.X, expand=False, before=self._txt_frame)
            elif not text and box.winfo_manager():
                box.pack_forget()
        except tk.TclError:
            pass                    # the window is going: nothing to show

    def _sig_open_cfg(self) -> bool:
        try:
            return bool((ui_access.mirror_of(self).get_CFG_by_key('gui_main_parm') or {}).get(
                'gui_cfg_mail_sig_open', False))
        except Exception as ex:     # noqa: BLE001 - no config: folded
            logger.warning(f'new mail: preview state not read: {ex!r}')
            return False

    def _toggle_preview(self):
        """ the head line: open / fold the preview of signature and footer, remembered for the next window """
        self._preview_open = not self._preview_open
        self._show_preview()
        try:
            ui_access.gui_cfg_merge(self, 'gui_main_parm', {'gui_cfg_mail_sig_open': self._preview_open})
        except Exception as ex:     # noqa: BLE001 - not kept: only this window remembers it
            logger.warning(f'new mail: preview state not kept: {ex!r}')

    def _update_msg_size(self, event=None):
        size = len(self._text.get('1.0', tk.INSERT))
        self._var_msg_size.set(f" Size: {format_number(size)} Bytes")

    def _copy_select(self):
        if self._text.tag_ranges("sel"):
            self.clipboard_clear()
            self.clipboard_append(self._text.selection_get())
            self._text.tag_remove(tk.SEL, "1.0", tk.END)

    def _cut_select(self):
        if self._text.tag_ranges("sel"):
            self.clipboard_clear()
            self.clipboard_append(self._text.selection_get())
            self._text.delete('sel.first', 'sel.last')

    def _clipboard_past(self):
        if not self._text:
            return
        try:
            if not self._text.focus_get() == self._text:
                return
            clp_brd = self.clipboard_get()
        except tk.TclError:
            return
        self._text.insert(tk.INSERT, clp_brd)

    def _insert_fm_file(self):
        data = open_file_dialog(self)
        self.lift()
        if data:
            if type(data) == bytes:
                decoder = self._var_encoding.get()
                self._text.insert(tk.INSERT, data.decode(decoder, 'ignore'))
                return
            self._text.insert(tk.INSERT, data)
            self._text.see(tk.INSERT)

    def _save_to_file(self):
        data = self._text.get('1.0', tk.END)
        save_file_dialog(data, self)
        self.lift()

    def _insert_ftext_fm_menu(self, f_nr: int):
        try:
            text, enc = ui_access.mirror_of(self._root_win).get_f_text_fm_id(f_id=f_nr)
        except ValueError:
            return
        if not text:
            return
        decoder = self._var_encoding.get()
        if any((decoder == enc, not decoder)):
            text = text.decode(enc, 'ignore')
        else:
            text = text.decode(decoder, 'ignore')
        text = self._expand(text)
        text = zeilenumbruch_lines(text)
        self._text.insert(tk.INSERT, text)
        self._text.see(tk.INSERT)
        return

    def _insert_ftext(self, event=None):
        fi = f_key_number(event, linux=is_linux())     # keysym, on every platform (P10)
        if fi is None:
            return
        try:
            text, enc = ui_access.mirror_of(self._root_win).get_f_text_fm_id(f_id=fi)
        except ValueError:
            return
        if not text:
            return
        ch_enc = self._var_encoding.get()
        if any((ch_enc == enc, not ch_enc)):
            text = text.decode(enc, 'ignore')
        else:
            text = text.decode(ch_enc, 'ignore')
        text = self._expand(text)
        text = zeilenumbruch_lines(text)
        self._text.insert(tk.INSERT, text)
        self._text.see(tk.INSERT)
        return

    def _expand(self, text: str) -> str:
        """ the $ variables of a F text (text.expand of the core); the text as it is without an answer """
        got = ui_access.core_query(self._owner, 'text.expand', text=text) if '$' in text else text
        return got if isinstance(got, str) else text

    def _center(self):
        """ the open message center: the window this one was opened from, else the one of the main window """
        parent = self._root_win
        if hasattr(parent, 'on_bbsTab_select'):
            return parent
        return getattr(getattr(parent, 'toplevel_manager', None), 'MSG_Center_win', None)

    def _tell_center(self):
        """ GCV-105: an open message center shows the new state at once (tree with counts, the open list) - after
            a draft or template saved and when this window closes; before only on closing, and only when the
            center was the window this one was opened from """
        center = self._center()
        if center is None or not hasattr(center, 'on_bbsTab_select') or not _alive(center):
            return
        try:
            center.on_bbsTab_select()
        except tk.TclError as ex:       # gone between the check and the call
            logger.warning(f"PMS-newMSG: message center not refreshed: {ex}")

    def _close(self):
        """ GUI-210 (a): the window always goes - before, a message center closed meanwhile raised in
        on_bbsTab_select and the window stayed open; the center is told only while it is there """
        try:
            self._save_watch.close()
            self._attach_plan.drop()
            if getattr(self, '_footer', None) is not None:
                self._footer.close()
            parent = self._root_win
            self._tell_center()
            if hasattr(parent, 'toplevel_manager'):
                parent.toplevel_manager.newPMS_MSG_win = None
            else:
                parent.newPMS_MSG_win = None
        finally:
            self.destroy()


def _alive(win) -> bool:
    """ a parent window that still exists (one without winfo_exists, e.g. the main window object: yes) """
    exists = getattr(win, 'winfo_exists', None)
    if not callable(exists):
        return True
    try:
        return bool(exists())
    except tk.TclError:
        return False
