import tkinter as tk
from tkinter import ttk

from cfg.constant import DEF_QSO_SYSMSG_BG, DEF_QSO_SYSMSG_FG, PARAM_MAX_PRE_LEN
from cfg.popt_config import POPT_CFG
from fnc.gui_fnc import set_all_tags
from gui.guiMain.frames import text_font
from gui.guiMain.chan_mine import chan_free, net_operator
from gui.guiMain.chan_refusal import chan_call, show_refusal
from gui.guiMain.ui_access import channel_snap, core_call, core_query, snapshot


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

        ch_vars.input_win = self._inp_txt.get('1.0', 'end-1c')

        self._inp_txt.see(tk.END)

    # ================================
    def snd_text(self):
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
                station = core_query(self._gui_root, 'channel_detail', ch_id=ch_id)    # S2: a copy, None: no link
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
                txt_enc = '' if operator or station.get('userdb') else str(self._gui_root.stat_info_encoding_var.get())
                # ind = str(int(float(self._inp_txt.index(tk.INSERT)))) + '.0'
                tmp_txt = self._inp_txt.get(ind, tk.INSERT)
                end = str(self._inp_txt.index(tk.INSERT))
                # S2: command chan.send ('\n' -> '\r' and the encoding in the core, as here before); PRIO 108 d (G3):
                # refused (the send limit of the remote GUI: whole or nothing) the text stays unsent in the field
                if not chan_call(self._gui_root, 'chan.send', undo=lambda: self._unsent(ch_id, ind, end),
                                 ch_id=ch_id, text=tmp_txt, encoding=txt_enc, use_prp=True):
                    return                  # not sent (refused at once, the line says why): nothing marked sent
                # self._update_qso_tx(station, tmp_txt)
                self._inp_txt.tag_remove('send', ind, str(self._inp_txt.index(tk.INSERT)))
                self._inp_txt.tag_add('send', ind, str(self._inp_txt.index(tk.INSERT)))

                # ==== Line Limit
                self._line_limit()

                #ch_vars.input_win = self._inp_txt.get('1.0', 'end-1c')
                ch_vars.input_win_index = str(self._inp_txt.index(tk.INSERT))

                if '.0' in self._inp_txt.index(tk.INSERT):
                    self._inp_txt.tag_remove('send', 'insert-1c', tk.INSERT)

        else:
            self._send_UI()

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

    # ================================
    def get_inp_txt(self):
        return self._inp_txt

    # ================================
    def _line_limit(self):
        # ==== Line Limit
        lines = int(self._inp_txt.index('end-1c').split('.')[0])
        if lines > PARAM_MAX_PRE_LEN:
            self._inp_txt.delete('1.0', f'{lines - PARAM_MAX_PRE_LEN}.0')
