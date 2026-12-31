import time
import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

from fnc.gui_fnc import generate_random_hex_color
from gui.guiMain.frames.ax25_details import comp_mark
from gui.guiMain.ui_access import snapshot
from gui.gui_classes.guiCL_tooltip import Tooltip


class ChBtnFrame(ttk.Frame):
    def __init__(self, gui_root_cl, parent):
        super().__init__(parent)
        #self.pack(side='bottom', fill='both', expand=True)
        # ================================
        self._gui_root     = gui_root_cl
        # ================================
        self._parm_btn_blink_time = 1  # s
        self._ch_btn_blink_timer  = time.time()
        self._con_btn_dict        = {}
        self._ch_alarm            = False
        self._comp_marks          = {}      # ch -> (Label, (text, bg)) of the compression mark (sketch 22.12.)
        self._full_text           = {}      # ch -> text the button stands for (shown shortened when narrow)
        self._unproven            = {}      # ch -> True: the call ends with UNPROVEN_MARK (call_unproven, R65)
        self._conv_marks          = {}      # ch -> (Label, conv state) of the converse mark (PRIO 113)
        # ================================
        self._init_ch_btn_frame()

    # ================================
    def _init_ch_btn_frame(self):
        btn_font = ("fixedsys", 8,)

        for ch_nr in list(range(1,11)):
            ch_text_var = tk.StringVar(self, value=str(ch_nr))
            ch_btn      = tk.Button(self,
                               font=btn_font,
                               textvariable=ch_text_var,
                               bg="red",
                               #command=lambda: self.switch_channel(int(f"{ch_nr}")),
                               relief="flat",  # Flache Optik für ttk-ähnliches Aussehen
                               highlightthickness=0,
                               )
            # 10 QSOs at 1280x720 (bug hunt 22.12.): packed by their text the buttons needed 700 px of 536 and
            # the last channels were cut off. Same share for every channel; a call that does not fit is shortened.
            ch_btn.configure(width=1, padx=1)
            Tooltip(ch_btn, lambda ch=ch_nr: self._tip_text(ch), focus=False)     # the whole call when shortened
            ch_btn.grid(row=0, column=ch_nr - 1, sticky='we')
            self.columnconfigure(ch_nr - 1, weight=1, uniform='ch')
            self._con_btn_dict[ch_nr] = ch_btn, ch_text_var
            self._full_text[ch_nr] = str(ch_nr)
            ch_btn.bind('<Configure>', lambda _e, ch=ch_nr: self._fit_text(ch), add='+')

        self._con_btn_dict[1][0].configure(command=lambda: self._gui_root.switch_channel(1))
        self._con_btn_dict[2][0].configure(command=lambda: self._gui_root.switch_channel(2))
        self._con_btn_dict[3][0].configure(command=lambda: self._gui_root.switch_channel(3))
        self._con_btn_dict[4][0].configure(command=lambda: self._gui_root.switch_channel(4))
        self._con_btn_dict[5][0].configure(command=lambda: self._gui_root.switch_channel(5))
        self._con_btn_dict[6][0].configure(command=lambda: self._gui_root.switch_channel(6))
        self._con_btn_dict[7][0].configure(command=lambda: self._gui_root.switch_channel(7))
        self._con_btn_dict[8][0].configure(command=lambda: self._gui_root.switch_channel(8))
        self._con_btn_dict[9][0].configure(command=lambda: self._gui_root.switch_channel(9))
        self._con_btn_dict[10][0].configure(command=lambda: self._gui_root.switch_channel(10))

    # ================================
    def tasker(self):
        if self._ch_alarm:
            self.ch_btn_status_update()

    # ================================
    def ch_btn_status_update(self):
        # TODO Call just if necessary
        # TODO not calling in Tasker Loop for Channel Alarm (change BTN Color)
        # self.main_class.on_channel_status_change()
        ch_alarm = False
        # if self._port_handler.get_all_connections().keys():
        # S2: the snapshots channels (calls, link, pipe) and channel_states (compression), int or str keys
        rows = {int(k): v for k, v in (snapshot(self._gui_root, 'channels') or {}).items()}
        states = {int(k): v for k, v in (snapshot(self._gui_root, 'channel_states') or {}).items()}
        for i in list(self._con_btn_dict.keys()):
            if i in rows:
                btn_txt = rows[i].get('to_call', '')
                is_link = rows[i].get('is_link', False)
                is_pipe = rows[i].get('pipe', False)
                if is_link:
                    btn_txt = 'L>' + btn_txt
                elif is_pipe:
                    btn_txt = 'P>' + btn_txt
                # R65: a call taken from the node's answer ('*** Connected to ...') is not proven yet: '?' after it
                self._unproven[i] = bool((states.get(i) or {}).get('call_unproven'))
                self._show_text(i, btn_txt + (UNPROVEN_MARK if self._unproven[i] else ''))
                self._set_comp_mark(i, comp_mark((states.get(i) or {}).get('comp')))
                self._set_conv_mark(i, rows[i].get('conv') or '')
                if i == self._gui_root.channel_index:
                    if is_link:
                        if self._con_btn_dict[i][0].cget('bg') != 'SteelBlue2':
                            self._con_btn_dict[i][0].configure(bg='SteelBlue2')
                    elif is_pipe:
                        if self._con_btn_dict[i][0].cget('bg') != 'cyan2':
                            self._con_btn_dict[i][0].configure(bg='cyan2')
                    else:
                        if self._con_btn_dict[i][0].cget('bg') != 'green2':
                            self._con_btn_dict[i][0].configure(bg='green2')
                        self._set_ch_new_data_tr(i, False)
                else:
                    if self._get_ch_new_data_tr(i):
                        if is_link:
                            if self._con_btn_dict[i][0].cget('bg') != 'SteelBlue4':
                                self._con_btn_dict[i][0].configure(bg='SteelBlue4')
                            # ch_alarm = False
                        elif is_pipe:
                            if self._con_btn_dict[i][0].cget('bg') != 'cyan4':
                                self._con_btn_dict[i][0].configure(bg='cyan4')
                            # ch_alarm = False
                        else:
                            ch_alarm = True
                            self._ch_btn_alarm(self._con_btn_dict[i][0])
                    else:
                        if is_link:
                            # ch_alarm = False
                            if self._con_btn_dict[i][0].cget('bg') != 'SteelBlue4':
                                self._con_btn_dict[i][0].configure(bg='SteelBlue4')
                        elif is_pipe:
                            if self._con_btn_dict[i][0].cget('bg') != 'cyan4':
                                self._con_btn_dict[i][0].configure(bg='cyan4')
                            # ch_alarm = False
                        else:
                            if self._con_btn_dict[i][0].cget('bg') != 'green4':
                                self._con_btn_dict[i][0].configure(bg='green4')
            else:
                self._unproven[i] = False       # GCV-74: a free channel's tooltip says nothing of the last call
                self._set_comp_mark(i, None)
                self._set_conv_mark(i, '')
                self._show_text(i, str(i))

                if not self._get_ch_new_data_tr(i):
                    if i == self._gui_root.channel_index:
                        if self._con_btn_dict[i][0].cget('bg') != 'red2':
                            self._con_btn_dict[i][0].configure(bg='red2')
                    else:
                        if self._con_btn_dict[i][0].cget('bg') != 'red4':
                            self._con_btn_dict[i][0].configure(bg='red4')
                else:
                    if i == self._gui_root.channel_index:
                        if self._con_btn_dict[i][0].cget('bg') != 'red2':
                            self._con_btn_dict[i][0].configure(bg='red2')
                        self._set_ch_new_data_tr(i, False)
                    else:
                        if self._con_btn_dict[i][0].cget('bg') != 'yellow':
                            self._con_btn_dict[i][0].configure(bg='yellow')


        if self._ch_btn_blink_timer < time.time():
            self._ch_btn_blink_timer = time.time() + self._parm_btn_blink_time
        self._ch_alarm = ch_alarm

    # ================================ text that fits the button
    def _show_text(self, ch: int, text: str):
        if self._full_text.get(ch) != text:
            self._full_text[ch] = text
            self._fit_text(ch)

    def _fit_text(self, ch: int):
        btn, var = self._con_btn_dict[ch]
        pad = btn.winfo_fpixels(str(btn.cget('padx'))) + btn.winfo_fpixels(str(btn.cget('bd')))
        shown = fit_text(self._full_text.get(ch, str(ch)), tkfont.Font(font=btn.cget('font')),
                         int(btn.winfo_width() - 2 * pad - 2), keep=UNPROVEN_MARK if self._unproven.get(ch) else '')
        if var.get() != shown:
            var.set(shown)

    def _tip_text(self, ch: int) -> str:
        full = self._full_text.get(ch, '')
        lines = [full] if self.shown_text(ch) != full else []
        if self._unproven.get(ch):
            lines.append(unproven_tip())
        conv = self.conv_mark_of(ch)
        if conv:
            lines.append(conv_tip(conv))
        return '\n'.join(lines)

    def shown_text(self, ch: int) -> str:
        """ what the button of a channel shows now (tests) """
        return self._con_btn_dict[ch][1].get()

    def _set_comp_mark(self, ch: int, mark):
        """ the small compression mark at the right end of a channel button; a click on it opens the channel """
        label, now = self._comp_marks.get(ch, (None, None))
        if mark == now:
            return
        if mark is None:
            if label is not None:
                label.place_forget()
            self._comp_marks[ch] = (label, None)
            return
        if label is None:
            label = tk.Label(self._con_btn_dict[ch][0], fg='#ffffff', font=('DejaVu Sans', 7, 'bold'), bd=0,
                             padx=1, pady=0, cursor='hand2')
            label.bind('<Button-1>', lambda _e, c=ch: self._gui_root.switch_channel(c))
        label.configure(text=mark[0], bg=mark[1])
        label.place(relx=1.0, x=-2, rely=0.5, anchor='e')
        self._comp_marks[ch] = (label, mark)

    def _set_conv_mark(self, ch: int, conv: str):
        """ PRIO 113: a small mark at the left end of a channel button while the remote station is in a converse
            ('detected': its node's, 'here': ours); the tooltip tells which. A click on it opens the channel """
        label, now = self._conv_marks.get(ch, (None, ''))
        conv = conv if conv in CONV_TIP_KEYS else ''
        if conv == now:
            return
        if not conv:
            if label is not None:
                label.place_forget()
            self._conv_marks[ch] = (label, '')
            return
        if label is None:
            label = tk.Label(self._con_btn_dict[ch][0], text=CONV_MARK, fg=CONV_MARK_FG, bg=CONV_MARK_BG,
                             font=('DejaVu Sans', 7, 'bold'), bd=0, padx=1, pady=0, cursor='hand2')
            label.bind('<Button-1>', lambda _e, c=ch: self._gui_root.switch_channel(c))
            Tooltip(label, lambda c=ch: conv_tip(self.conv_mark_of(c)), focus=False)
        label.place(relx=0.0, x=2, rely=0.5, anchor='w')
        self._conv_marks[ch] = (label, conv)

    def conv_mark_of(self, ch: int) -> str:
        """ 'detected', 'here' or '' : the converse mark of a channel button now (tests, smoke) """
        return self._conv_marks.get(ch, (None, ''))[1]

    def comp_mark_of(self, ch: int):
        """ (text, bg) shown on a channel button now, or None (tests, smoke) """
        return self._comp_marks.get(ch, (None, None))[1]

    def _ch_btn_alarm(self, btn: tk.Button):
        if self._ch_btn_blink_timer < time.time():
            clr = generate_random_hex_color()
            if btn.cget('bg') != clr:
                btn.configure(bg=clr)

    def _get_ch_new_data_tr(self, ch_id):
        return bool(self._gui_root.get_ch_var(ch_index=ch_id).new_data_tr)

    def _set_ch_new_data_tr(self, ch_id, state: bool):
        self._gui_root.get_ch_var(ch_index=ch_id).new_data_tr = state


UNPROVEN_MARK = '?'
# PRIO 113: the converse mark (a letter on its own colour, no picture file); set apart from the button colours
# (green, SteelBlue, cyan, yellow, red and the random blink colours are behind the letter, not on it)
CONV_MARK = 'C'
CONV_MARK_FG = '#ffffff'
CONV_MARK_BG = '#6a1b9a'
CONV_TIP_KEYS = {'detected': 'conv_mark_tip_detected', 'here': 'conv_mark_tip_here'}


def conv_tip(conv: str) -> str:
    """ PRIO 113: the tooltip of the converse mark; '' without a mark """
    key = CONV_TIP_KEYS.get(conv)
    if not key:
        return ''
    from cfg.popt_config import POPT_CFG
    from fnc.str_fnc import get_strTab
    return get_strTab(key, POPT_CFG.get_guiCFG_language())


def unproven_tip() -> str:
    """ R65: the tooltip of a call with UNPROVEN_MARK """
    from cfg.popt_config import POPT_CFG
    from fnc.str_fnc import get_strTab
    return get_strTab('call_unproven_tip', POPT_CFG.get_guiCFG_language())


def fit_text(text: str, font, room: int, keep: str = '') -> str:
    """ text, or its start with '…' when it is wider than room px; the whole text before the first layout.
    keep: an end that stays when shortened (the '?' of an unproven call, R65) """
    if room <= 1 or font.measure(text) <= room:
        return text
    if keep and text.endswith(keep):
        body = text[:-len(keep)]
        for end in range(len(body) - 1, 0, -1):
            if font.measure(body[:end] + '…' + keep) <= room:
                return body[:end] + '…' + keep
        return body[:1] + keep
    for end in range(len(text) - 1, 0, -1):
        if font.measure(text[:end] + '…') <= room:
            return text[:end] + '…'
    return text[:1]
