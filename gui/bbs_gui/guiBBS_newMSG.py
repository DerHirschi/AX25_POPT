import tkinter as tk
from tkinter import ttk
from tkinter import messagebox

from UserDB.UserDBmain import USER_DB
from bbs.bbs_constant import GET_MSG_STRUC
from cfg.bundled import bundled
from cfg.logger_config import logger, BBS_LOG
from cfg.popt_config import POPT_CFG
from cfg.constant import FONT, ENCODINGS, DEV_PRMAIL_ADD, COLOR_MAP, CLI_TYP_SYSOP
from gui.gui_classes.f_keys import f_key_number, ftext_binds
from cli.StringVARS import replace_StringVARS
from gui.bbs_gui.bbs_MSGcenter_gui.msg_charset import ENC_AUTO, decode_body, out_encoding
from fnc.gui_fnc import get_typed, detect_pressed
from fnc.os_fnc import is_linux
from fnc.str_fnc import format_number, zeilenumbruch, zeilenumbruch_lines, get_strTab
from gui.guiMsgBoxes import open_file_dialog, save_file_dialog, WarningMsg
from gui.gui_classes.guiRightClick_Menu import ContextMenu


class BBS_newMSG(tk.Toplevel):
    def __init__(self, root_win, reply_msg=None):
        tk.Toplevel.__init__(self, )
        if reply_msg is None:
            reply_msg      = {}
        self._root_win     = root_win
        if hasattr(root_win, 'get_PH_mainGUI'):
            self._popt_handler = root_win.get_PH_mainGUI()
        elif hasattr(root_win, 'get_popt_handler'):
                self._popt_handler = root_win.get_popt_handler()
        else:
            raise AttributeError("No get_popt_handler/get_PH_main_GUI")
        self._bbs_obj      = self._popt_handler.get_bbs()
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
        self._mid               = 0
        self._msg_data          = {}
        self._msg_typ_var       = tk.StringVar(self, 'P')
        self._home_bbs_var      = tk.StringVar(self)
        self._from_call_var     = tk.StringVar(self)
        self._to_call_var       = tk.StringVar(self)
        self._to_cc_call_var    = tk.StringVar(self)
        self._subject_var       = tk.StringVar(self)
        self._var_encoding      = tk.StringVar(self, 'UTF-8')
        self._var_msg_size      = tk.StringVar(self, ' Size: 0 Bytes')

        # PRIO 86 E7: the address book first (favourites in front), then the BBS sysops as before
        from UserDB import addressbook
        prmail_list = list(dict.fromkeys([r['prmail'] for r in addressbook.address_book(limit=500) if r['prmail']]
                                         + list(USER_DB.get_all_PRmail())))
        if DEV_PRMAIL_ADD not in prmail_list:
            prmail_list.append(DEV_PRMAIL_ADD)
        self._chiefs = prmail_list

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

    def _show_sig_name(self):
        """ the menu head names the signature at the end of the text (none if it is not one of the list) """
        from gui.msgcenter import signature_model as sm
        from gui.msgcenter.center_win import signature_cfg
        name = sm.name_in_body(signature_cfg(), self._body())
        self._sig_var.set(name)
        self._menubar.entryconfigure(self._sig_index, label=self._sig_label(name))

    def _fill_sig_menu(self):
        from gui.msgcenter import signature_model as sm
        from gui.msgcenter.center_win import signature_cfg
        cfg = signature_cfg()
        self._sig_var.set(sm.name_in_body(cfg, self._body()))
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
        """ this signature instead of the one at the end of the text ('' = none) """
        from gui.msgcenter import signature_model as sm
        from gui.msgcenter.center_win import signature_cfg
        if not self._text:
            return
        body = sm.switch(self._body(), signature_cfg(), name)
        self._text.delete('1.0', tk.END)
        self._text.insert('1.0', body)
        self._show_sig_name()
        self._update_msg_size()

    def _init_upper_btn_frame(self, root_frame):
        ttk.Button(root_frame,
                  text=self._getTabStr('send'),
                  command=self._btn_send_msg
                  ).pack(side=tk.LEFT, expand=False)
        ttk.Button(root_frame,
                  text=self._getTabStr('save_draft'),
                  command=self._btn_save_msg
                  ).pack(side=tk.LEFT, expand=False, padx=10)
        # PRIO 86: templates (flag VL) through DEV-BBS' write facade
        ttk.Button(root_frame,
                   text=self._getTabStr('mc_save_template'),
                   command=self._btn_save_template
                   ).pack(side=tk.LEFT, expand=False)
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

        ttk.Label(from_frame, text=f"{self._getTabStr('from')}: ").pack(side=tk.LEFT, expand=False)

        stat_cfg = POPT_CFG.get_stat_CFGs_by_typ(CLI_TYP_SYSOP)
        opt      = list(stat_cfg.keys())
        if opt:
            self._from_call_var.set(opt[0])
            opt = [opt[0]] + opt
        else:
            opt = ['', '']
        ttk.OptionMenu(from_frame,
                 self._from_call_var,
                 *opt
                 ).pack(side=tk.LEFT, fill=tk.X, expand=False, padx=25)

        typ_frame = ttk.Frame(from_frame)
        typ_frame.pack(side=tk.LEFT, expand=True, padx=130)
        ttk.Label(typ_frame, text='Typ: ').pack(side=tk.LEFT, expand=False, )
        opt = [self._msg_typ_var.get()] + ['P', 'B']
        ttk.OptionMenu(typ_frame,
                      self._msg_typ_var,
                      *opt, ).pack(side=tk.LEFT, expand=False, )


        ttk.Label(from_frame, text='FWD-BBS: ').pack(side=tk.LEFT, expand=False, padx=25)
        opt = ['AUTO', 'AUTO'] + self._bbs_obj.get_pms_cfg().get('home_bbs', [])
        if opt:
            self._home_bbs_var.set(opt[0])
        ttk.OptionMenu(from_frame,
                      self._home_bbs_var,
                      *opt, ).pack(side=tk.LEFT, expand=False)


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

    def _init_txt_frame(self, root_frame):
        frame = ttk.Frame(root_frame)
        frame.pack(side=tk.TOP, fill=tk.BOTH, expand=True)

        self._text = tk.Text(frame,
                           font=(FONT, self.text_size),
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
        self._text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.LEFT, fill=tk.Y, expand=False)
        self._text.config(yscrollcommand=scrollbar.set)
        self._text.bind("<KeyRelease>", self._on_key_release_inp_txt)

    def _init_footer_frame(self, root_frame):
        footer_frame = ttk.Frame(root_frame, height=15)
        footer_frame.pack(side=tk.TOP, fill=tk.BOTH, expand=False)
        opt = ENCODINGS
        txt_encoding_ent = tk.OptionMenu(
            footer_frame,
            self._var_encoding,
            *opt,
            # command=self._update_PN_msg
        )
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
        self._text.configure(font=(FONT, self.text_size))

    def _decrease_textsize(self):
        self.text_size -= 1
        self.text_size = max(self.text_size, 3)
        self._text.configure(font=(FONT, self.text_size))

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
            user_call = self._bbs_obj.get_pms_cfg().get('user', '')
            if self._reply_msg['to_call'] == user_call:
                self._from_call_var.set(self._reply_msg['to_call'])

        rep_msg = decode_body(self._reply_msg.get('msg', b''), self._reply_msg.get('enc', ENC_AUTO))
        # subject = 'RE: ' + self._reply_msg['subject']
        rep_msg = '> ' + rep_msg.replace('\r', '\n> ') + '\n'
        rep_msg = f"{self._reply_msg['time']} fm {self._reply_msg['from_call']}:\n\n" + rep_msg
        self._msg_typ_var.set(self._reply_msg['typ'])
        self._to_call_var.set(to_add)
        self._subject_var.set(self._reply_msg.get('subject', 'Re: '))
        self._var_encoding.set(out_encoding(self._reply_msg.get('enc', ENC_AUTO)))     # 'Auto' reads, never writes
        self._text.insert('1.0', rep_msg)
        self._text.focus_set()

    def _data_for_draft_msg(self):
        to_add = self._reply_msg['to_call']
        to_bbs = self._reply_msg['to_bbs']
        if to_bbs:
            to_add = to_add + '@' + to_bbs
        user_call = self._bbs_obj.get_pms_cfg().get('user', '')
        if self._reply_msg['from_call'] == user_call:
            self._from_call_var.set(self._reply_msg['from_call'])
        rep_msg = decode_body(self._reply_msg.get('msg', b''), self._reply_msg.get('enc', ENC_AUTO))
        rep_msg = rep_msg.replace('\r', '\n')
        self._msg_typ_var.set(self._reply_msg['typ'])
        self._to_call_var.set(to_add)
        self._subject_var.set(self._reply_msg['subject'])
        self._var_encoding.set(out_encoding(self._reply_msg.get('enc', ENC_AUTO)))     # 'Auto' reads, never writes
        self._text.insert('1.0', rep_msg)
        self._text.focus_set()

    def _btn_send_msg(self, event=None):
        """ Cleanup hunt r42 (CLEANUP>BBS-12): a failed save or send is shown and the window stays open; the
        draft is reused on the next click (no new draft per click); a failed CC is shown """
        if not self._save_msg():
            messagebox.showerror(title=self._getTabStr('not_save_draft_hint1'),
                                 message=self._getTabStr('not_save_draft_hint2'), parent=self)
            return
        sent = self._send_msg()
        if sent is None:
            return                      # the address check has said why already
        if not sent:
            messagebox.showerror(title=self._getTabStr('bbs_send_failed_title'),
                                 message=self._getTabStr('bbs_send_failed'), parent=self)
            return
        if self._msg_data.get('cc_add', '') and not self._send_msg_cc():
            messagebox.showwarning(title=self._getTabStr('bbs_send_failed_title'),
                                   message=self._getTabStr('bbs_send_cc_failed').format(self._msg_data.get('cc_add')),
                                   parent=self)
        self._close()

    def _btn_save_msg(self, event=None):
        # self.lower()
        if self._save_msg():
            messagebox.showinfo(title=self._getTabStr('save_draft_hint1'), message=self._getTabStr('save_draft_hint2'), parent=self)
        else:
            messagebox.showerror(title=self._getTabStr('not_save_draft_hint1'),
                                 message=self._getTabStr('not_save_draft_hint2'), parent=self)
        # self.lift()

    def _btn_save_template(self, event=None):
        """ PRIO 86: save as template (flag VL) in a helper thread (DB); an edited template is overwritten """
        from bbs.bbs_center_facade import BbsCenterWrite
        from gui.bbs_gui.bbs_MSGcenter_gui.hold_view import HoldRunner, POLL_MS
        from gui.msgcenter.compose_model import template_row
        row = template_row(self._from_call_var.get(), self._to_call_var.get(), self._msg_typ_var.get(),
                           self._subject_var.get(), str(self._text.get('1.0', tk.END)[:-1]),
                           getattr(self, '_template_mid', None) or self._reply_msg.get('template_mid'))
        if getattr(self, '_tpl_runner', None) is None:
            self._tpl_runner = HoldRunner(name='ComposeTemplate')
            self.bind('<Destroy>', lambda e: e.widget is self and self._tpl_runner.stop(), add='+')
        writer = BbsCenterWrite(self._popt_handler.get_bbs)

        def done(result, error):
            ok, mid = result if error is None and isinstance(result, tuple) else (False, '')
            if not self.winfo_exists():
                return
            if ok:
                self._template_mid = mid
                messagebox.showinfo(title=self._getTabStr('mc_f_templates'),
                                    message=self._getTabStr('mc_template_saved'), parent=self)
            else:
                messagebox.showerror(title=self._getTabStr('mc_f_templates'),
                                     message=f"{self._getTabStr('not_save_draft_hint2')}\n{mid or ''}", parent=self)

        def poll():
            if self.winfo_exists():
                self._tpl_runner.poll()
                if self._tpl_runner.busy:
                    self.after(POLL_MS, poll)
        self._tpl_runner.submit(writer.save_template, row, on_done=done)
        self.after(POLL_MS, poll)

    def _btn_delete_all(self, event=None):
        # self.lower()
        if messagebox.askokcancel(title=self._getTabStr('del_message_hint1'), message=self._getTabStr('del_message_hint2'), parent=self):
            self._text.delete('1.0', tk.END)
            self._subject_var.set('')
            self._to_cc_call_var.set('')
            self._to_call_var.set('')
        # self.lift()

    def _save_msg(self):
        sender = self._from_call_var.get().upper()
        if not sender:
            logger.error("PMS-newMSG: sender")
            return False
        regio_add = self._bbs_obj.get_pms_cfg().get('regio', '').upper()
        bbs_call  = self._bbs_obj.get_pms_cfg().get('user', '').upper()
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
                """
                pr_mail_add = USER_DB.get_PRmail(sender)
                bbs_add = pr_mail_add.split('@')[-1]
                if '.' in bbs_add:
                    recv_bbs = bbs_add
                """
                recv_bbs = sender_bbs
            if not '.' in recv_bbs:
                #print('No----')
                #print(f'No: {recv_bbs}')
                tmp_bbs = USER_DB.get_PRmail(recv_bbs)
                if tmp_bbs:
                    recv_bbs = tmp_bbs
                #print(f'No: {recv_bbs}')


        cc_add      = self._to_cc_call_var.get()
        enc         = self._var_encoding.get()
        msg_text    = str(self._text.get('1.0', tk.END)[:-1])
        msg_text    = zeilenumbruch_lines(msg_text)
        msg_text    = msg_text.replace('\n', '\r')
        msg_text    = msg_text.encode(enc, 'ignore')

        self._msg_data = GET_MSG_STRUC()
        self._msg_data.update({
            'sender':        sender,
            'sender_bbs':    sender_bbs,
            'receiver':      recv_call.upper(),
            'recipient_bbs': recv_bbs.upper(),
            'subject':       subj,
            'msg':           msg_text,
            'message_type':  typ,
            'cc_add':        cc_add,
        })
        # this window's own draft from an earlier click (send failed): update it
        if getattr(self, '_draft_mid', None):
            self._mid = self._draft_mid
            self._msg_data['mid'] = self._draft_mid
            return self._bbs_obj.update_msg(self._msg_data)
        # Entwurf Nachrichten
        if self._reply_msg.get('mid', ''):
            self._mid = self._reply_msg.get('mid')
            self._msg_data['mid'] = self._reply_msg.get('mid')
            return self._bbs_obj.update_msg(self._msg_data)
        # Neue Nachrichten
        self._mid = self._bbs_obj.new_msg(self._msg_data)
        if not self._mid:
            BBS_LOG.error("PMS-newMSG: _mid")
            return False
        self._draft_mid = self._mid         # the next click updates this draft, no new one (Cleanup hunt r42)
        return True

    def _send_msg_cc(self):
        if not self._msg_data.get('cc_add', ''):
            return False
        tmp = self._msg_data.get('cc_add').split('@')
        if len(tmp) == 1:
            recv_call, recv_bbs = tmp[0], ''
        elif len(tmp) == 2:
            recv_call, recv_bbs = tmp[0], tmp[1]
        else:
            logger.error("PMS-newMSG: len(recv_bbs)")
            return False
        self._msg_data['receiver'] = recv_call.upper()
        self._msg_data['recipient_bbs'] = recv_bbs.upper()
        self._msg_data['message_type'] = 'P'
        self._msg_data['subject'] = 'CC: ' + self._msg_data['subject']
        self._mid = self._bbs_obj.new_msg(self._msg_data)
        if not self._mid:
            logger.error("PMS-newMSG: _mid")
            return False
        return bool(self._send_msg())

    def _send_msg(self):
        """ True: queued for forward; False: not queued; None: the address check said why (warning shown) """
        if not self._mid:
            return False
        if not self._dest_call_check():
            return None
        home_bbs = self._home_bbs_var.get()
        if not home_bbs:
            return False
        if home_bbs == 'AUTO':
            return self._bbs_obj.add_local_msg_to_fwd_by_id(self._mid)
        home_bbs = home_bbs.split('.')[0]
        return self._bbs_obj.add_local_msg_to_fwd_by_id(self._mid, home_bbs)

    def _dest_call_check(self):
        to_call = str(self._msg_data.get('receiver', ''))
        to_bbs  = str(self._msg_data.get('recipient_bbs', ''))
        msg_typ = str(self._msg_data.get('message_type', ''))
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
            text, enc = POPT_CFG.get_f_text_fm_id(f_id=f_nr)
        except ValueError:
            return
        if not text:
            return
        decoder = self._var_encoding.get()
        if any((decoder == enc, not decoder)):
            text = text.decode(enc, 'ignore')
        else:
            text = text.decode(decoder, 'ignore')
        text = replace_StringVARS(input_string=text, port_handler=self._popt_handler)
        text = zeilenumbruch_lines(text)
        self._text.insert(tk.INSERT, text)
        self._text.see(tk.INSERT)
        return

    def _insert_ftext(self, event=None):
        fi = f_key_number(event, linux=is_linux())     # keysym, on every platform (P10)
        if fi is None:
            return
        try:
            text, enc = POPT_CFG.get_f_text_fm_id(f_id=fi)
        except ValueError:
            return
        if not text:
            return
        ch_enc = self._var_encoding.get()
        if any((ch_enc == enc, not ch_enc)):
            text = text.decode(enc, 'ignore')
        else:
            text = text.decode(ch_enc, 'ignore')
        text = replace_StringVARS(input_string=text, port_handler=self._popt_handler)
        text = zeilenumbruch_lines(text)
        self._text.insert(tk.INSERT, text)
        self._text.see(tk.INSERT)
        return

    def _close(self):
        # self._bbs_obj = None
        if hasattr(self._root_win, 'on_bbsTab_select'):
            self._root_win.on_bbsTab_select()
        if hasattr(self._root_win, 'toplevel_manager'):
            self._root_win.toplevel_manager.newPMS_MSG_win = None
        else:
            self._root_win.newPMS_MSG_win = None
        self.destroy()
