import logging
import tkinter as tk
from tkinter import ttk

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from cfg.constant import DEF_QSO_SYSMSG_BG, DEF_QSO_SYSMSG_FG, PARAM_MAX_PRE_LEN
from cfg.popt_config import POPT_CFG
from fnc.gui_fnc import set_all_tags
from gui.guiMain.frames import text_font
from gui.guiMain.chan_mine import chan_free, net_operator
from gui.guiMain.chan_refusal import chan_call, show_line, show_refusal
from gui.guiMain.ui_access import channel_snap, channel_state, core_call, core_query, core_query_why, snapshot
from gui.gui_classes.guiCL_wrap import follow_wrap


CTRL_Z = '\x1a'          # GUI-307: end of a mail text (FBB, PoPT-BBS bbs_submit.end_of_text)
CTRL_Z_SHOWN = '^Z'


class PreTxtFrame(ttk.Frame):
    def __init__(self, gui_root_cl, parent):
        super().__init__(parent)
        self.pack(side='top', fill='both', expand=True)
        # ================================
        self._gui_root      = gui_root_cl
        # ================================
        self._text_size     = gui_root_cl.text_size
        # self._channel_index = gui_root_cl.channel_index
        # ================================
        # ================================
        #self._getTabStr     = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        # ================================
        self._init_frame()
        self.set_tags()

    # ================================
    def _init_frame(self):
        text_frame = ttk.Frame(self)
        text_frame.pack(fill='both', expand=True)
        self._text_frame = text_frame
        # A12 / PRIO 169 b: one line above the field when another GUI changed the channel's text while this field
        # had the focus (gui/guiMain/pre_share.py); packed only then
        self._hint_f = ttk.Frame(self)
        self._hint_var = tk.StringVar(self)
        self._hint_btn = ttk.Button(self._hint_f, command=self._take_hint)
        self._hint_btn.pack(side='right', padx=(0, 2), pady=1)     # packed first: the button always in view
        self._hint_lbl = ttk.Label(self._hint_f, textvariable=self._hint_var, anchor='w', justify='left', width=1)
        self._hint_lbl.pack(side='left', fill='x', expand=True, padx=(4, 4))
        # the text wraps to the room left of the button (the input pane can be narrow; no width of its own)
        follow_wrap(self._hint_lbl, (self._hint_lbl,), lambda w: max(w - 4, 60), add=None)
        # GUI-605: a text longer than the core takes is not shared and not cut - one line says so
        self._note_var = tk.StringVar(self)
        self._note_lbl = ttk.Label(self, textvariable=self._note_var, anchor='w', justify='left', width=1)
        follow_wrap(self._note_lbl, (self._note_lbl,), lambda w: max(w - 4, 60), add=None)
        self._inp_txt = tk.Text(text_frame,
                               background=DEF_QSO_SYSMSG_BG,
                               foreground=DEF_QSO_SYSMSG_FG,
                               font=(text_font.resolve(self), self._text_size),
                               height=30,
                               width=5,
                               bd=0,
                               borderwidth=0,
                               # state="disabled",
                               relief="flat",  # Flache Optik für ttk-ähnliches Aussehen
                               highlightthickness=0,

                               )

        out_scrollbar = ttk.Scrollbar(
            text_frame,
            orient='vertical',
            command=self._inp_txt.yview
        )
        self._inp_txt.pack(side='left', fill='both', expand=True)
        out_scrollbar.pack(side='left', fill='y', expand=False)
        self._inp_txt.config(yscrollcommand=out_scrollbar.set)

    def set_tags(self):
        guiCFG = POPT_CFG.load_guiPARM_main()
        ##
        self._inp_txt.configure(foreground=guiCFG.get('gui_cfg_vor_col', 'white'),
                               background=guiCFG.get('gui_cfg_vor_bg_col', 'black'))
        self._inp_txt.tag_config("send",
                                foreground=guiCFG.get('gui_cfg_vor_tx_col', '#25db04'),
                                background=guiCFG.get('gui_cfg_vor_bg_col', 'black'))
        self._inp_txt.tag_raise(tk.SEL)

    # ================================
    def update_qso_Vars(self):
        ch_vars = self._gui_root.get_ch_var(ch_index=self._gui_root.channel_index)

        self._inp_txt.delete('1.0', tk.END)
        self._inp_txt.insert(tk.END, ch_vars.input_win[:-1])
        set_all_tags(self._inp_txt, ch_vars.input_win_tags)


        self._inp_txt.mark_set("insert", ch_vars.input_win_cursor_index)

        # ==== Line Limit
        self._line_limit()

        # PRIO 117: kept as _ch_btn_clk / save_Channel_Vars keep it (with Tk's last newline, cut above): with
        # 'end-1c' every further load without a switch in between cut one more character of the text
        ch_vars.input_win = self._inp_txt.get('1.0', tk.END)

        self._inp_txt.see(tk.END)

    # ================================
    def send_ctrl_z(self, _event=None):
        """ KOORDINATION>GUI-307 (user): Ctrl-Z in the input field sends 0x1A at once, as a send of its own with the
        channel's line end (the end of a mail text at a BBS, as FBB and terminal programs do). A rest of the current
        line not sent yet goes first. The field shows '^Z'. Without a link, or on channel 0: nothing (no undo either:
        the field has none). Always 'break': Tk's <<Undo>> of the class binding does not run """
        ch_id = int(self._gui_root.channel_index or 0)
        if not ch_id or (channel_snap(self._gui_root, ch_id) is None
                         and channel_state(self._gui_root, ch_id) is None):
            return 'break'
        txt = self._inp_txt
        txt.mark_set(tk.INSERT, 'insert lineend')
        if self._unsent_text().strip():
            txt.insert(tk.INSERT, '\n')
            self.snd_text()
        if txt.compare('insert linestart', '!=', tk.INSERT):
            txt.insert(tk.INSERT, '\n')       # after a line sent: ^Z on a line of its own
            self._gui_root.get_ch_var(ch_index=ch_id).input_win_index = str(txt.index(tk.INSERT))
        txt.insert(tk.INSERT, CTRL_Z_SHOWN + '\n')
        self.snd_text(wire=CTRL_Z + '\n')
        txt.see(tk.INSERT)
        return 'break'

    def _unsent_text(self) -> str:
        """ what Enter would send now: from the start of the unsent line up to the cursor """
        ch_vars = self._gui_root.get_ch_var(ch_index=self._gui_root.channel_index)
        ind = str(ch_vars.input_win_index)
        if ind:
            if float(ind) >= float(self._inp_txt.index(tk.INSERT)):
                ind = str(self._inp_txt.index(tk.INSERT))
            ind = str(int(float(ind))) + '.0'
        else:
            ind = '1.0'
        return self._inp_txt.get(ind, tk.INSERT)

    def snd_text(self, wire=None):
        """ wire (GUI-307): sent instead of the field's text (0x1A for the '^Z' shown); the field is marked sent
        the same way """
        if self._gui_root.channel_index:
            ch_id = int(self._gui_root.channel_index)
            operator = net_operator(self._gui_root)
            if operator:
                # PRIO 108 d: channel_detail stays closed from the net - the channels row says there is a link;
                # only an own channel (chan.mine) is sent to, else one line why (the core refuses it anyway)
                station = channel_snap(self._gui_root, ch_id)
                if station and not chan_free(self._gui_root, ch_id):
                    show_refusal(self._gui_root, 'chan.send', ch_id, 'channel not readable')
                    return
            else:
                station = self._station(ch_id)     # PRIO 117: None only with a line why
            if station:
                ch_vars = self._gui_root.get_ch_var(ch_index=self._gui_root.channel_index)
                ind = str(ch_vars.input_win_index)
                if ind:
                    if float(ind) >= float(self._inp_txt.index(tk.INSERT)):
                        ind = str(self._inp_txt.index(tk.INSERT))
                    ind = str(int(float(ind))) + '.0'
                else:
                    ind = '1.0'

                # the station's UserDB encoding wins (encoding '' = the core takes it), else the window's choice
                txt_enc = '' if operator or station.get('userdb') or station.get('encoding') \
                    else str(self._gui_root.stat_info_encoding_var.get())
                # ind = str(int(float(self._inp_txt.index(tk.INSERT)))) + '.0'
                tmp_txt = self._inp_txt.get(ind, tk.INSERT) if wire is None else wire
                end = str(self._inp_txt.index(tk.INSERT))
                # S2: command chan.send ('\n' -> '\r' and the encoding in the core, as here before); PRIO 108 d (G3):
                # refused (the send limit of the remote GUI: whole or nothing) the text stays unsent in the field
                if not chan_call(self._gui_root, 'chan.send', undo=lambda: self._unsent(ch_id, ind, end),
                                 ch_id=ch_id, text=tmp_txt, encoding=txt_enc, use_prp=True):
                    log_throttled(logger, logging.WARNING, ('pretxt_refused', ch_id),
                                  f"Input window: Enter on channel {ch_id}: chan.send not sent (refused at once)")
                    return                  # not sent (refused at once, the line says why): nothing marked sent
                # self._update_qso_tx(station, tmp_txt)
                self._inp_txt.tag_remove('send', ind, str(self._inp_txt.index(tk.INSERT)))
                self._inp_txt.tag_add('send', ind, str(self._inp_txt.index(tk.INSERT)))

                # ==== Line Limit
                self._line_limit()

                #ch_vars.input_win = self._inp_txt.get('1.0', 'end-1c')
                ch_vars.input_win_index = str(self._inp_txt.index(tk.INSERT))
                share = getattr(self._gui_root, 'pre_share', None)
                if share is not None:
                    share.flush(ch_id, force=True)      # A12 b: the sent part moved, the other GUIs at once

                if '.0' in self._inp_txt.index(tk.INSERT):
                    self._inp_txt.tag_remove('send', 'insert-1c', tk.INSERT)

        else:
            self._send_UI()

    def _station(self, ch_id: int):
        """ PRIO 117 (user): the station row before chan.send - channel_detail (a copy, None: no link), else the
        snapshot's state row: a local query waits only queries.JOB_WAIT_S for a busy core round, and Enter did
        nothing then, without a word (the text unsent, only a new line). Neither knows a link: one line in the
        channel's QSO, the text stays unsent in the field (the next Enter sends it). None: do not send """
        station, why = core_query_why(self._gui_root, 'channel_detail', ch_id=ch_id)
        if station:
            return station
        station = channel_state(self._gui_root, ch_id) or channel_snap(self._gui_root, ch_id)
        if station:                         # the core did not answer in time; it refuses chan.send itself if gone
            log_throttled(logger, logging.INFO, ('pretxt_late', ch_id),
                          f"Input window: channel {ch_id}: channel_detail without answer ({why}), sent with the "
                          f"snapshot's row")
            return station
        log_throttled(logger, logging.WARNING, ('pretxt_not_sent', ch_id),
                      f"Input window: Enter on channel {ch_id} not sent: {why or 'no connection on the channel'}")
        from fnc.str_fnc import get_strTab
        lang = POPT_CFG.get_guiCFG_language()
        if why:
            text = get_strTab('pre_not_sent_why', lang).format(ch=ch_id, why=why)
        else:
            text = get_strTab('pre_not_sent_no_link', lang).format(ch=ch_id)
        show_line(self._gui_root, ch_id, f'*** {text}')
        return None

    def _unsent(self, ch_id: int, ind: str, end: str):
        """ chan.send was refused: the text from ind loses its 'sent' mark and is sent again with the next Enter """
        try:
            ch_vars = self._gui_root.get_ch_var(ch_index=ch_id)
            ch_vars.input_win_index = ind
            if int(self._gui_root.channel_index) == int(ch_id):
                self._inp_txt.tag_remove('send', ind, end)
        except (tk.TclError, AttributeError, TypeError, ValueError):
            pass                        # the window or channel went meanwhile: nothing to mark

    def _send_UI(self):
        ch_vars = self._gui_root.get_ch_var(ch_index=self._gui_root.channel_index)
        ind = str(ch_vars.input_win_index)
        if ind:
            if float(ind) >= float(self._inp_txt.index(tk.INSERT)):
                ind = str(self._inp_txt.index(tk.INSERT))
            ind = str(int(float(ind))) + '.0'
        else:
            ind = '1.0'
        tmp_txt = self._inp_txt.get(ind, self._inp_txt.index(tk.INSERT))
        tmp_txt = tmp_txt.replace('\n', '\r')
        port_id = int(self._gui_root.mon_port_var.get())
        if port_id in (snapshot(self._gui_root, 'ports') or {}):
            add = str(self._gui_root.mon_to_add_var.get()).upper()
            own_call = str(self._gui_root.mon_call_var.get())
            poll = bool(self._gui_root.mon_poll_var.get())
            cmd = bool(self._gui_root.mon_cmd_var.get())
            pid = self._gui_root.mon_pid_var.get()
            pid = pid.split('>')[0]
            pid = int(pid, 16)
            if add and own_call and tmp_txt:
                # S2: command ui.send - 256-byte frames in the core, as here before
                core_call(self._gui_root, 'ui.send', port_id=port_id, own_call=own_call, dest=add, text=tmp_txt,
                          cmd=cmd, poll=poll, pid=pid)
                # self._inp_txt.tag_add('send', ind, str(self._inp_txt.index(tk.INSERT)))
        ch_vars.input_win_index = str(self._inp_txt.index(tk.INSERT))
        if int(float(self._inp_txt.index(tk.INSERT))) != int(float(self._inp_txt.index(tk.END))) - 1:
            self._inp_txt.delete(tk.END, tk.END)

    # ================================ A12 / PRIO 169 b: the shared pre-write text (gui/guiMain/pre_share.py)
    def pre_text(self, ch_id: int) -> tuple:
        """ (text, sent): the field of the channel shown, else the channel's ChVars """
        from gui.guiMain.pre_share import index_to_offset
        ch_vars = self._gui_root.get_ch_var(ch_index=ch_id)
        if int(self._gui_root.channel_index or 0) == int(ch_id):
            text = self._inp_txt.get('1.0', 'end-1c')
        else:
            text = str(ch_vars.input_win or '')
            text = text[:-1] if text.endswith('\n') else text
        sent = index_to_offset(text, ch_vars.input_win_index) if ch_vars.input_win_index else 0
        return text, sent

    def pre_apply(self, ch_id: int, text: str, sent: int):
        """ the text of another GUI (or of the core at the start) into the field / the ChVars, the sent part marked
        and Enter going on after it """
        from gui.guiMain.pre_share import offset_to_index
        ch_vars = self._gui_root.get_ch_var(ch_index=ch_id)
        index = offset_to_index(text, sent)
        ch_vars.input_win = text + '\n'
        ch_vars.input_win_index = index
        ch_vars.input_win_tags = {'send': ('1.0', index)} if sent else {}
        ch_vars.input_win_cursor_index = tk.END
        if int(self._gui_root.channel_index or 0) != int(ch_id):
            return
        txt = self._inp_txt
        txt.delete('1.0', tk.END)
        txt.insert(tk.END, text)
        if sent:
            txt.tag_add('send', '1.0', index)
        txt.mark_set(tk.INSERT, tk.END)
        self._line_limit()
        txt.see(tk.END)

    def pre_hint(self, ch_id: int, by):
        """ the hint line for the channel shown; by None: away """
        if int(self._gui_root.channel_index or 0) != int(ch_id or 0):
            return
        if by is None:
            if self._hint_f.winfo_manager():
                self._hint_f.pack_forget()
            return
        from fnc.str_fnc import get_strTab
        lang = POPT_CFG.get_guiCFG_language()
        who = get_strTab('pre_by_local', lang) if by == 'local' else str(by or '?')
        self._hint_var.set(get_strTab('pre_hint', lang).format(who))
        self._hint_btn.configure(text=get_strTab('pre_take', lang))
        if not getattr(self, '_hint_tip', None):
            from gui.gui_classes.guiCL_tooltip import Tooltip
            self._hint_tip = Tooltip(self._hint_btn, lambda: get_strTab('pre_take_tip',
                                                                        POPT_CFG.get_guiCFG_language()))
        if not self._hint_f.winfo_manager():
            self._hint_f.pack(side='top', fill='x', before=self._text_frame)

    def pre_note(self, ch_id: int, length):
        """ the 'too long to share' line for the channel shown; length None: away """
        if int(self._gui_root.channel_index or 0) != int(ch_id or 0):
            return
        wanted = getattr(self._gui_root, 'pre_note_wanted', None)
        if length is None or (callable(wanted) and not wanted()):
            # R83-1 C16: locally without remote GUI access nothing is shared - no line (pre_share keeps the reason,
            # show_hint_of brings it back when the access comes on)
            if self._note_lbl.winfo_manager():
                self._note_lbl.pack_forget()
            return
        from fnc.str_fnc import get_strTab
        from gui.guiMain.pre_share import BAD_CHAR, MAX_CHARS
        lang = POPT_CFG.get_guiCFG_language()
        if length == BAD_CHAR:
            self._note_var.set(get_strTab('pre_bad_char', lang))
        else:
            self._note_var.set(get_strTab('pre_too_long', lang).format(length, MAX_CHARS))
        if not self._note_lbl.winfo_manager():
            self._note_lbl.pack(side='top', fill='x', padx=4, before=self._text_frame)

    def pre_focused(self, ch_id: int) -> bool:
        try:
            return int(self._gui_root.channel_index or 0) == int(ch_id) and self.focus_get() is self._inp_txt
        except (KeyError, tk.TclError):
            return False            # a focus in a window being closed (Tk raises KeyError for its name)

    def show_hint_of(self, ch_id: int):
        """ channel switch: the hint line of the channel now shown, or none """
        share = getattr(self._gui_root, 'pre_share', None)
        hints = getattr(share, 'hints', {}) or {}
        long_ones = getattr(share, 'too_long', {}) or {}
        if self._hint_f.winfo_manager():
            self._hint_f.pack_forget()
        if self._note_lbl.winfo_manager():
            self._note_lbl.pack_forget()
        if ch_id in hints:
            self.pre_hint(ch_id, hints[ch_id])
        if ch_id in long_ones:
            self.pre_note(ch_id, long_ones[ch_id])

    def _take_hint(self):
        share = getattr(self._gui_root, 'pre_share', None)
        ch_id = int(self._gui_root.channel_index or 0)
        if share is not None:
            share.take(ch_id)

    # ================================
    def get_inp_txt(self):
        return self._inp_txt

    # ================================
    def _line_limit(self):
        # ==== Line Limit
        lines = int(self._inp_txt.index('end-1c').split('.')[0])
        if lines > PARAM_MAX_PRE_LEN:
            self._inp_txt.delete('1.0', f'{lines - PARAM_MAX_PRE_LEN}.0')
