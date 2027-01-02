import datetime
import time
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk

from cfg.constant import COLOR_MAP, FONT_STAT_BAR, STATION_TYPS, STAT_BAR_TXT_CLR, STAT_BAR_CLR, \
    ENCODINGS, CLI_TYP_DIGI, CLI_TYP_PIPE
from gui.guiMain.frames.statusbar_compact import STAT_BAR_SIZE, compact, bar_cfg, fit_size
from fnc.str_fnc import get_time_delta, get_strTab
from cfg.popt_config import POPT_CFG
from gui.guiMain.frames import status_next as sn
from gui.gui_classes.guiCL_tooltip import Tooltip
from gui.guiMain.frames.guiMain_ChBtnFrame import UNPROVEN_MARK, fit_text, unproven_tip
from gui.guiMain.frames.qso_state import qso_state_text
from gui.guiMain.chan_refusal import chan_call     # R83-1 B6: uid / gen of the connection shown (P151)
from gui.guiMain.ui_access import channel_snap, core_call, core_query, core_query_async, mirror_of, snapshot
from gui.gui_classes.guiCL_wrap import allow_switch


INFO_RETRY_MS = 2000        # channel_detail without answer: asked again after this
CHARSET_NOTE_S = 10         # GCV-55: the note 'charset <call> -> <enc> (automatic)' stays this long


class ConnStatusBar(ttk.Frame):
    def __init__(self, gui_root_cl, parent):
        super().__init__(parent)
        # self.pack(side='bottom', fill='both', expand=True)
        # ================================
        self._gui_root     = gui_root_cl
        self._style_name   = gui_root_cl.style_name
        self._toplevelMng  = gui_root_cl.toplevel_manager
        # ================================
        self._get_colorMap = lambda : COLOR_MAP.get(self._style_name, ('#000000',  '#d9d9d9'))
        # ================================
        self._stat_info_name_var        = tk.StringVar(self)
        self._stat_info_qth_var         = tk.StringVar(self)
        self._stat_info_loc_var         = tk.StringVar(self)
        self._stat_info_typ_var         = tk.StringVar(self)
        self._stat_info_sw_var          = tk.StringVar(self)
        self._stat_info_timer_var       = tk.StringVar(self)
        self._stat_info_encoding_var    = gui_root_cl.stat_info_encoding_var
        self._stat_info_status_var      = tk.StringVar(self)
        self._next_var                  = tk.StringVar(self)     # PRIO 69 S4e 'Next: …' (off by default)
        self._hist_var                  = tk.StringVar(self)     # A12: 'History n/m' while the remote GUI loads
        self._hist_full                 = ''
        self._cs_var                    = tk.StringVar(self)     # GCV-55: charset found automatically, for a while
        self._cs_until                  = 0.0
        self._next_full                 = ''
        self._next_eid                  = None

        # ================================
        self._init_frame()
        compact(self)                   # GUI-79 (a): no vertical padding
        self.apply_size()
        self.bind('<Configure>', self._on_size_room, add='+')

    def apply_size(self, size: int = None, pad: int = None):
        """ font size and padding from the GUI settings (user, 22.12.); a value given wins. Only as large as the
        room allows (KOORDINATION 22.12.): self.size_limit = the largest size that fits now. """
        cfg_size, cfg_pad = bar_cfg('bottom')
        self._size_want = (cfg_size if size is None else size, cfg_pad if pad is None else pad)
        # GUI-2-200 (win/mac: the bar switched back and forth on one crossing): one line is measured without
        # packing it (head + tail), the layout switches only when the result differs - no trial switch whose
        # <Configure> came back later
        self.size_now, self.size_limit = fit_size(self, *self._size_want, width_of=lambda _b: self._one_line())
        room = self.winfo_width()
        two = room > 1 and self._one_line() > room
        if two != self.wrapped:
            value = allow_switch(self, 'lines', two, self.wrapped, room)
            if value is not None:
                self._set_wrap(value)
        if self.wrapped:
            # one line does not fit even at the smallest size: the tail on a second line, nothing is cut off
            self.size_now, self.size_limit = fit_size(self, *self._size_want)
        self._size_room = room

    def _one_line(self) -> int:
        """ the width head and tail take side by side, whatever the layout is now """
        return self._head.winfo_reqwidth() + self._tail.winfo_reqwidth()

    def _set_wrap(self, wrap: bool):
        """ R65 F3: one line (head and tail side by side) or two (the tail below, right-aligned); only on a change,
            only from apply_size, i.e. after a resize (debounced), never while the divider is dragged """
        if wrap == self.wrapped:
            return
        self.wrapped = wrap
        self._head.pack_forget()
        self._tail.pack_forget()
        if wrap:
            self._head.pack(side='top', fill='x', expand=True)
            self._tail.pack(side='top', anchor='e')
        else:
            self._head.pack(side='left', fill='x', expand=True)
            self._tail.pack(side='left')

    def _check_wrap(self) -> bool:
        """ one line or two for the width now; True when it changed. TB-FG-5 (R75): also after the tail itself grew
            (a longer text in it) - before, only a resize of the bar checked it and the end was cut at the window
            edge. The remote entry of TB-FG-5 lives in the icon bar since GUI-286 """
        try:
            room = self.winfo_width()
            if room <= 1 or self.wrapped is None:
                return False
            # R65 F3: the second line follows the width at once, but only when it crosses the width of one line
            # (no flicker while the divider is dragged: one switch per crossing)
            one_line = self._one_line()
        except tk.TclError:
            return False                # the window is going
        if (room < one_line) != self.wrapped:
            # GUI-2-200: through the guard of guiCL_wrap - a switch back at a width of the last switches is a swing
            value = allow_switch(self, 'lines', room < one_line, self.wrapped, room)
            if value is None:
                return False
            self._set_wrap(value)
            return True
        return False

    def _wrap_after_text(self):
        """ TB-FG-5: the tail's reqwidth follows its new text only after Tk's own idle geometry pass - run it,
            then check """
        try:
            self.update_idletasks()
        except tk.TclError:
            return
        self._check_wrap()

    def _on_size_room(self, _event=None):
        """ the window got wider or narrower: fit the wanted size again (debounced) """
        room = self.winfo_width()
        self._check_wrap()
        if getattr(self, '_size_job', None) is not None or room == getattr(self, '_size_room', 0):
            return

        def refit():
            self._size_job = None
            if self.winfo_width() != self._size_room:
                self.apply_size(*self._size_want)
        self._size_job = self.after(300, refit)

    # ================================
    def _init_frame(self):
        ###############################################
        # Connection Status bar
        # R65 F3: head (name ... state) and tail (time, encoding, 'Next') side by side; the tail goes to a second
        # line only when one line does not fit (1280x720 with the factory divider: 280 px for ~400 px), see _set_wrap
        self._head = ttk.Frame(self)
        self._tail = ttk.Frame(self)
        self.wrapped = None
        self._set_wrap(False)
        name_f  = ttk.Frame(self._head)
        qth_f   = ttk.Frame(self._head)
        loc_f   = ttk.Frame(self._head)
        typ_f   = tk.Frame( self._head, bg="#0ed8c3")
        sw_f    = tk.Frame( self._head, bg="#ffd444")
        stat_f  = ttk.Frame(self._head)
        time_f  = ttk.Frame(self._tail)
        enc_f   = ttk.Frame(self._tail)

        name_f.pack(side='left', expand=True, anchor="center")
        qth_f.pack( side='left', expand=True, anchor="center")
        loc_f.pack( side='left', expand=True, anchor="center", padx=5)
        typ_f.pack( side='left', expand=True, anchor="center", fill='x')
        sw_f.pack(  side='left', expand=True, anchor="center", fill='x')
        stat_f.pack(side='left', expand=False, anchor="center")
        time_f.pack(side='left', expand=False, anchor="center", padx=7)
        enc_f.pack( side='left', expand=False, anchor="center", fill='x')
        # PRIO 69 S4e: 'Next: …' of the planner, right of the encoding; packed only while switched on
        self._next_f = ttk.Frame(self._tail)
        self.next_label = ttk.Label(self._next_f, textvariable=self._next_var, cursor='hand2',
                                    font=(FONT_STAT_BAR, STAT_BAR_SIZE))
        self.next_label.pack(fill='x', padx=(6, 2))
        self.next_label.bind('<Button-1>', self._open_next)
        self._next_tip = Tooltip(self.next_label, lambda: self._next_full)
        # A12 / PRIO 169: 'History n/m' while the remote GUI fetches the histories of ended connections; packed only
        # then (ui_streams_tk.StreamReader.history_progress)
        self._hist_f = ttk.Frame(self._tail)
        self.hist_label = ttk.Label(self._hist_f, textvariable=self._hist_var, font=(FONT_STAT_BAR, STAT_BAR_SIZE))
        self.hist_label.pack(fill='x', padx=(6, 2))
        self._hist_tip = Tooltip(self.hist_label, lambda: self._hist_full)
        # GCV-55: 'Charset <call> -> <enc> (automatic)' for CHARSET_NOTE_S; packed only then
        self._cs_f = ttk.Frame(self._tail)
        self.cs_label = ttk.Label(self._cs_f, textvariable=self._cs_var, font=(FONT_STAT_BAR, STAT_BAR_SIZE))
        self.cs_label.pack(fill='x', padx=(6, 2))
        self._cs_full = ''
        self._cs_tip = Tooltip(self.cs_label, lambda: self._cs_full)
        # R71 remote GUI: its connection entry sits in the icon bar since GUI-286 (AlarmIconFrame.show_remote)

        fg, bg = self._get_colorMap()

        name_label = ttk.Label(name_f,
                               textvariable=self._stat_info_name_var,
                               # bg=STAT_BAR_CLR,
                               # height=1,
                               borderwidth=0,
                               border=0,
                               # fg=fg,
                               # bg=bg,
                               font=(FONT_STAT_BAR, STAT_BAR_SIZE, 'bold')

                               )
        name_label.pack()
        name_label.bind('<Button-1>', self._toplevelMng.open_user_db_win)
        # R65: the call (and so name, type ...) came from the node's answer: '?' and why in the tooltip
        self._name_label = name_label
        self._unproven = False
        Tooltip(name_label, lambda: unproven_tip() if self._unproven else '', focus=False)
        qth_label = tk.Label(qth_f,
                             textvariable=self._stat_info_qth_var,
                             bg=bg,
                             fg=fg,
                             height=1,
                             borderwidth=0,
                             border=0,
                             font=(FONT_STAT_BAR, STAT_BAR_SIZE)
                             )
        qth_label.bind('<Button-1>', self._toplevelMng.open_user_db_win)
        qth_label.pack()
        loc_label = tk.Label(loc_f,
                             textvariable=self._stat_info_loc_var,
                             bg=bg,
                             fg=fg,
                             height=1,
                             borderwidth=0,
                             border=0,
                             font=(FONT_STAT_BAR, STAT_BAR_SIZE)
                             )
        loc_label.bind('<Button-1>', self._toplevelMng.open_user_db_win)
        loc_label.pack()

        opt = list(STATION_TYPS)
        stat_typ = tk.OptionMenu(
            typ_f,
            self._stat_info_typ_var,
            *opt,
            command=self._set_stat_typ,
        )
        stat_typ.configure(
            background="#0ed8c3",
            fg=STAT_BAR_TXT_CLR,
            # width=8,
            height=1,
            borderwidth=0,
            border=0,
            font=(FONT_STAT_BAR, STAT_BAR_SIZE,),
            relief="flat",  # Flache Optik für ttk-ähnliches Aussehen
            highlightthickness=0,
        )
        stat_typ.pack(fill='x', expand=True, padx=6)

        tk.Label(sw_f,
                 textvariable=self._stat_info_sw_var,
                 # width=18,
                 bg="#ffd444",
                 # fg="red3",
                 height=1,
                 borderwidth=0,
                 border=0,
                 font=(FONT_STAT_BAR, STAT_BAR_SIZE),
                 relief="flat",  # Flache Optik für ttk-ähnliches Aussehen
                 highlightthickness=0,
                 ).pack(fill='x', expand=True, padx=6)

        self.status_label = tk.Label(stat_f,
                                     textvariable=self._stat_info_status_var,
                                     bg=STAT_BAR_CLR,
                                     fg="red3",
                                     height=1,
                                     borderwidth=0,
                                     border=0,
                                     font=(FONT_STAT_BAR, STAT_BAR_SIZE,),
                                     relief="flat",  # Flache Optik für ttk-ähnliches Aussehen
                                     highlightthickness=0,
                                     width=7
                                     )
        self.status_label.pack()
        self.status_label.bind('<Button-1>', self._gui_root.do_priv)
        Tooltip(self.status_label, lambda: get_strTab('qso_state_tip', POPT_CFG.get_guiCFG_language()), focus=False)
        self._status_click = self._gui_root.do_priv     # see _set_status_click

        ttk.Label(time_f,
                  textvariable=self._stat_info_timer_var,
                  # width=6,
                  # height=1,
                  borderwidth=0,
                  border=0,
                  # bg="steel blue",
                  # fg="red3",
                  font=(FONT_STAT_BAR, STAT_BAR_SIZE,)
                  ).pack(fill='x', expand=True)
        opt = ENCODINGS
        txt_encoding_ent = tk.OptionMenu(
            enc_f,
            self._stat_info_encoding_var,
            *opt,
            command=self._change_txt_encoding
        )
        txt_encoding_ent.configure(
            background="steel blue",
            height=1,
            width=8,
            borderwidth=0,
            border=0,
            font=(FONT_STAT_BAR, STAT_BAR_SIZE - 1,),
            relief="flat",  # Flache Optik für ttk-ähnliches Aussehen
            highlightthickness=0,
        )
        txt_encoding_ent.pack(fill='x', expand=False)

    # ================================
    def update_next(self):
        """ 1-s tasker (Tk thread): the planner's next run; the widget changes only when the text changes """
        lang = POPT_CFG.get_guiCFG_language()
        # S2 (GUI-177): DEV-Scheduler's snapshot sched.next, read only when the field is switched on
        shown, full, eid = sn.next_text(lambda: snapshot(self._gui_root, 'sched.next'),
                                        mirror_of(self._gui_root).get_planner_cfg(), lambda key: get_strTab(key, lang))
        self._next_full, self._next_eid = full, eid
        if shown != self._next_var.get():
            self._next_var.set(shown)
        packed = bool(self._next_f.winfo_manager())
        if shown and not packed:
            self._next_f.pack(side='left', expand=False, anchor='center')
        elif not shown and packed:
            self._next_f.pack_forget()
        self.update_history(lambda key: get_strTab(key, lang))
        self.update_charset_note()

    def show_charset_note(self, arg):
        """ GCV-55 (Tk thread, from GuiMain.charset_auto): the note of an automatic charset change, (call, enc).
            Shortened with '…' when the bar is too narrow (1280x720: ~280 px); the whole text in the tooltip """
        call, enc = arg
        self._cs_full = get_strTab('gui_charset_auto', POPT_CFG.get_guiCFG_language()).format(call, enc)
        self._cs_until = time.monotonic() + CHARSET_NOTE_S
        self._cs_var.set(self._cs_full)
        if not self._cs_f.winfo_manager():
            self._cs_f.pack(side='left', expand=False, anchor='center')
        self._wrap_after_text()
        self._fit_charset_note()

    def _fit_charset_note(self):
        """ the note in the room the bar leaves it (the rest of the tail stays whole) """
        try:
            self.update_idletasks()
            others = self._tail.winfo_reqwidth() - self._cs_f.winfo_reqwidth()
            room = self.winfo_width() - others - 8 - (0 if self.wrapped else self._head.winfo_reqwidth())
            font = tkfont.Font(font=self.cs_label.cget('font'))
        except tk.TclError:
            return
        shown = fit_text(self._cs_full, font, room)
        if shown != self._cs_var.get():
            self._cs_var.set(shown)
            self._wrap_after_text()

    def update_history(self, tr):
        """ A12: the load of the remote GUI's histories, n/m channels; hidden when nothing loads """
        reader = getattr(self._gui_root, 'ui_streams', None)
        progress = getattr(reader, 'history_progress', None)
        got = progress() if callable(progress) else None
        if got is None:
            shown = ''
        else:
            done, total = got
            shown = tr('qso_hist_load').format(done, total or '?')
            self._hist_full = tr('qso_hist_load_tip').format(done, total or '?')
        if shown != self._hist_var.get():
            self._hist_var.set(shown)
        packed = bool(self._hist_f.winfo_manager())
        if shown and not packed:
            self._hist_f.pack(side='left', expand=False, anchor='center')
            self._wrap_after_text()                 # TB-FG-5: the tail grew, a second line if one does not fit
        elif not shown and packed:
            self._hist_f.pack_forget()
            self._wrap_after_text()

    def update_charset_note(self):
        """ 1-s tasker: the charset note fits the bar again and goes away after CHARSET_NOTE_S """
        if not self._cs_f.winfo_manager():
            return
        if time.monotonic() >= self._cs_until:
            self._cs_var.set('')
            self._cs_f.pack_forget()
            self._wrap_after_text()
            return
        self._fit_charset_note()

    def _open_next(self, _event=None):
        """ click: planner window, at the entry if there is one (DEV-Scheduler show_entry) """
        self._toplevelMng.open_window('planner')
        win = getattr(self._toplevelMng, 'planner_win', None)
        show = getattr(win, 'show_entry', None)
        if self._next_eid and callable(show):
            show(self._next_eid)

    # ================================
    def update_station_info(self):
        """ GUI-269 (3): channel_detail of the window's channel without waiting - the remote GUI stood one round trip
        per status change (>= 200 ms over a slow line). One question on its way at most; a change meanwhile asks
        again when it came. Without a collector (stand-ins) or client the query is asked at once, as before """
        ch_id = int(self._gui_root.channel_index or 0)
        if not ch_id:
            self._show_station_info(None)
            return
        if getattr(self, '_info_ticket', 0):
            self._info_again = True
            return
        self._info_again = False

        def came(ok, _error, value):
            self._info_ticket = 0
            if getattr(self, '_info_again', False) or int(self._gui_root.channel_index or 0) != ch_id:
                self._info_again = False
                self.update_station_info()          # changed meanwhile: the answer is old
                return
            if ok:
                self._info_conn = (ch_id, value)
                self._show_station_info(value)
                return
            try:                                    # no answer (timeout, refused, line lost): asked again, the
                self.after(INFO_RETRY_MS, self.update_station_info)     # shown values stay meanwhile
            except (AttributeError, tk.TclError):
                pass                                # a stand-in without after() / the window is gone
        self._info_ticket = -1                      # an answer before the ticket returns finds no ticket left
        ticket = core_query_async(self._gui_root, 'channel_detail', came, ch_id=ch_id)
        if self._info_ticket == -1:
            self._info_ticket = ticket
        if not ticket:
            self._info_ticket = 0
            self._show_station_info(core_query(self._gui_root, 'channel_detail', ch_id=ch_id))

    def _show_station_info(self, conn):
        name = '-------'
        qth = '-------'
        loc = '------'
        # _dist = 0
        status = '-------'
        typ = '-----'
        sw = '---------'
        enc = 'UTF-8'
        # S2: one query channel_detail per status change (no job in every round); a copy, None without connection
        if conn is not None:
            db_ent = conn.get('userdb')
            if db_ent:
                if db_ent['name']:
                    name = db_ent['name']
                if db_ent['qth']:
                    qth = db_ent['qth']
                if db_ent['loc']:
                    loc = db_ent['loc']
                if db_ent['distance'] > 0:
                    loc += f" ({db_ent['distance']} km)"
                if db_ent['typ']:
                    typ = db_ent['typ']
                if db_ent['software']:
                    sw = db_ent['software']
                enc = db_ent['encoding']
            if conn['link']:
                status = CLI_TYP_DIGI
                click = None
                if self._stat_info_status_var.get() != status:
                    self._stat_info_status_var.set(status)
            elif conn['pipe']:
                status = CLI_TYP_PIPE
                click = None
                if self._stat_info_status_var.get() != status:
                    self._stat_info_status_var.set(status)
            elif conn.get('ft_dir'):
                status = f"{conn['ft_dir']} FILE"
                if self._stat_info_status_var.get() != status:
                    self._stat_info_status_var.set(status)
                click = self._toplevelMng.open_ft_manager
            else:
                status = qso_state_text(conn)
                if self._stat_info_status_var.get() != status:
                    self._stat_info_status_var.set(status)
                click = self._gui_root.do_priv
        else:
            click = None
            if self._stat_info_status_var.get() != status:
                self._stat_info_status_var.set(status)
        self._set_status_click(click)
        """
        if _dist:
            loc += f" ({_dist} km)"
        """
        # if self.stat_info_status_var.get() != _status:
        #     self.stat_info_status_var.set(_status)
        self._unproven = bool(conn is not None and conn.get('call_unproven'))
        if self._unproven:
            name = unproven_name(name, tkfont.Font(font=self._name_label.cget('font')))
        if self._stat_info_name_var.get() != name:
            self._stat_info_name_var.set(name)
        if self._stat_info_qth_var.get() != qth:
            self._stat_info_qth_var.set(qth)
        if self._stat_info_loc_var.get() != loc:
            self._stat_info_loc_var.set(loc)
        if self._stat_info_typ_var.get() != typ:
            self._stat_info_typ_var.set(typ)
        if self._stat_info_sw_var.get() != sw:
            self._stat_info_sw_var.set(sw)
        if self._stat_info_encoding_var.get() != enc:
            self._stat_info_encoding_var.set(enc)

    def _set_status_click(self, func):
        """ review 22.12.: the click of the state field follows the connection, not its text (a plain connection
        and no connection both show '-------'); None = no click (link, pipe, no connection) """
        if getattr(self, '_status_click', None) == func:
            return
        self._status_click = func
        if func is None:
            self.status_label.unbind('<Button-1>')
        else:
            self.status_label.bind('<Button-1>', func)

    def update_stat_info_conn_timer(self):
        # S2: the start time of the CLI from the snapshot 'channels' (epoch; read again only on a new version)
        row = channel_snap(self._gui_root, int(self._gui_root.channel_index or 0))
        start = row.get('time_start') if row else None
        if start is not None:
            self._stat_info_timer_var.set(get_time_delta(datetime.datetime.fromtimestamp(start)))
            return
        if self._stat_info_timer_var.get() != '--:--:--':
            self._stat_info_timer_var.set('--:--:--')

    # ================================
    def _station_with_entry(self):
        """ S2: (connection row, it has a UserDB entry) of the window's channel - (None, False) without one """
        ch_id = int(self._gui_root.channel_index or 0)
        kept = getattr(self, '_info_conn', None)
        if ch_id and kept is not None and kept[0] == ch_id:
            conn = kept[1]                          # the row of the last update_station_info: no round trip
        else:
            conn = core_query(self._gui_root, 'channel_detail', ch_id=ch_id) if ch_id else None
        return conn, bool(conn and conn.get('userdb'))

    def _set_stat_typ(self, event=None):
        conn, has_entry = self._station_with_entry()
        if conn is not None:
            if has_entry:
                core_call(self._gui_root, 'userdb.set_typ', call=conn['to_call'], typ=self._stat_info_typ_var.get())
        else:
            self._stat_info_typ_var.set('-----')

    def _change_txt_encoding(self, event=None, enc=''):
        """ R83-1 B6 (KOORDINATION>CORE-346): the choice goes to the running connection (chan.set_encoding: QSO
            window, sending, CLI at once, before the automatic finding; local and remote GUI), also without a
            UserDB entry - the core keeps it in an entry as before. Before: only userdb.set_encoding (local only,
            only with an entry), the running link kept its old charset """
        conn, _has_entry = self._station_with_entry()
        if conn is not None:
            if not enc:
                enc = self._stat_info_encoding_var.get()
            chan_call(self._gui_root, 'chan.set_encoding', ch_id=int(self._gui_root.channel_index or 0),
                      encoding=enc)
        else:
            self._stat_info_encoding_var.set('UTF-8')
    # ================================


def unproven_name(name: str, font) -> str:
    """ R65: the name with UNPROVEN_MARK, never wider than the name alone (the status line keeps its width at
        1280x720): shortened with '…' before the mark when needed """
    return fit_text(name + UNPROVEN_MARK, font, font.measure(name), keep=UNPROVEN_MARK)
