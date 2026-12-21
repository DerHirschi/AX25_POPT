"""
    PoPT - station monitor window (PRIO 65 D4b-d, sketch DEV-Logs/berichte/SKIZZE_PRIO65_D4_STATIONSMONITOR.md).

    One window per station: the monitor lines of that station only (independent of the main monitor's filter,
    port switches and view) and a side panel with the live state of its links (snapshot_all(call=...)).

    Data flow (ToplevelManager):
        open_station_monitor(call)      at most MAX_WINDOWS windows, one per call (a second open lifts it)
        feed_station_monitors(mon_buff) every monitor tick, the raw frames -> win.feed()
        tasker_1_sec                    -> win.tick(): waiting lines, snapshot thread (at most one), side panel,
                                        dump result

    Threads: SnapshotPoller, save_station_dump and the station debug switch (D3d) run in helper threads; they
    only set attributes (poller.latest, self._dump_result, self._debug_result) which tick() reads in the Tk
    thread. No after() from a thread.
"""
import threading
import tkinter as tk
from tkinter import ttk

from cfg.constant import MON_SYS_MSG_CLR_BG, MON_SYS_MSG_CLR_FG, FONT
from cfg.popt_config import POPT_CFG
from gui.gui_classes.autoscroll_model import count_lines
from gui.gui_classes.guiCL_autoscroll import AutoScroll
from gui.guiMain.mon_color_model import CATEGORIES, tag_name
from gui.guiMain.mon_format import mon_conf_from, format_batch, port_tag_options
from gui.guiToplevelBase import PoPTToplevel
from gui.station_monitor.model import StationMonitorModel, SnapshotPoller, side_text, save_station_dump, \
    clean_call

MAX_LINES = 6000                # text lines kept in the window (the ring keeps RING_MAX frames)
TYPE_KEYS = (('all', 'sm_types_all'), ('IS', 'sm_types_is'), ('U', 'sm_types_u'))


class StationMonitorWin(PoPTToplevel):

    def __init__(self, root_win, call: str, model=None, poller=None, dump_fn=None, debug=None):
        """ model / poller / dump_fn(popt_handler, call, done=...) / debug (STATION_DEBUG): replaced in tests """
        self.call = clean_call(call)
        self._tr = lambda k: root_win_tr(k)
        super().__init__(root_win, title=self._tr('sm_title').format(self.call), size=(1000, 520))
        self.minsize(560, 260)
        self._ph = root_win.get_PH_mainGUI() if hasattr(root_win, 'get_PH_mainGUI') else None
        self.model = model if model is not None else StationMonitorModel(self.call)
        self.poller = poller if poller is not None else SnapshotPoller(self._ph, self.call)
        self._dump_fn = dump_fn or save_station_dump
        self._dump_result = None        # (path, error) set by the dump thread, shown by tick()
        self._dump_busy = False
        self._debug = debug
        self._debug_result = None       # (ok, text) set by the debug thread, shown by tick()
        self._debug_busy = False
        self._side_snap = object()      # last snapshot shown in the side panel
        self._closed = False
        self._pause_var = tk.BooleanVar(self, value=False)
        self._types_var = tk.StringVar(self)
        self._build()
        self._set_tags()

    # ------------------------------------------------------------------ build
    def _build(self):
        tr = self._tr
        bar = ttk.Frame(self)
        bar.pack(side='top', fill='x', padx=4, pady=(4, 2))
        ttk.Checkbutton(bar, text=tr('sm_pause'), variable=self._pause_var,
                        command=self._on_pause).pack(side='left', padx=(0, 6))
        ttk.Button(bar, text=tr('sm_clear'), command=self.clear).pack(side='left', padx=(0, 10))
        ttk.Label(bar, text=tr('sm_types')).pack(side='left')
        self._types_box = ttk.Combobox(bar, state='readonly', width=14, textvariable=self._types_var,
                                       values=[tr(k) for _c, k in TYPE_KEYS])
        self._types_box.current(0)
        self._types_box.bind('<<ComboboxSelected>>', lambda _e: self._on_types())
        self._types_box.pack(side='left', padx=(4, 10))
        self._dump_btn = ttk.Button(bar, text=tr('sm_dump'), command=self.save_dump)
        self._dump_btn.pack(side='left', padx=(0, 6))
        # station debug on/off (D3d, core: core/diag/station_debug.py, off by default, at most 4 calls / 60 min)
        self._debug_btn = ttk.Button(bar, text=tr('sm_debug'), command=self.toggle_debug)
        self._debug_btn.pack(side='left')
        self._debug_state = ttk.Label(bar)
        self._debug_state.pack(side='left', padx=(6, 0))
        self._count = ttk.Label(bar, anchor='e')
        self._count.pack(side='right')

        self._status = ttk.Label(self, anchor='w')
        self._status.pack(side='bottom', fill='x', padx=6, pady=(0, 4))

        pane = ttk.PanedWindow(self, orient='horizontal')
        pane.pack(side='top', fill='both', expand=True, padx=4, pady=2)
        left = ttk.Frame(pane)
        size = getattr(self._root_win, 'text_size', 12)
        self.text = tk.Text(left, background=MON_SYS_MSG_CLR_BG, foreground=MON_SYS_MSG_CLR_FG,
                            font=(FONT, size), height=20, width=10, bd=0, relief='flat', highlightthickness=0,
                            wrap='char')
        ysb = ttk.Scrollbar(left, orient='vertical', command=self.text.yview)
        self.text.pack(side='left', fill='both', expand=True)
        ysb.pack(side='left', fill='y')
        self._scroller = AutoScroll([self.text], always=lambda: False,
                                    hint_text=lambda n: self._tr('asc_new_lines').format(n))

        def yscroll(first, last):
            ysb.set(first, last)
            self._scroller.on_yview(first, last)
        self.text.configure(yscrollcommand=yscroll, state='disabled')
        pane.add(left, weight=3)

        right = ttk.Frame(pane)
        ttk.Label(right, text=tr('sm_links')).pack(anchor='w', padx=6, pady=(2, 2))
        self.side = ttk.Label(right, text=side_text(None), anchor='nw', justify='left', font='TkFixedFont')
        self.side.pack(fill='both', expand=True, padx=6)
        pane.add(right, weight=1)
        self._update_count()

    def _set_tags(self):
        ports = getattr(getattr(self._ph, 'port_manager', None), 'ax25_ports', {}) or {}
        for port_id in ports.keys():
            tx_opts, rx_opts = port_tag_options(POPT_CFG.get_port_CFG_fm_id(port_id))
            self.text.tag_config(f"tx{port_id}", **tx_opts)
            self.text.tag_config(f"rx{port_id}", **rx_opts)
        colors = getattr(self._root_win, 'mon_colors', None)
        for cat in CATEGORIES:
            ent = colors.cfg[cat] if colors is not None else {'on': False}
            self.text.tag_config(tag_name(cat), foreground=ent['fg'] if ent['on'] else '')
            self.text.tag_raise(tag_name(cat))
        self.text.tag_raise(tk.SEL)

    # ------------------------------------------------------------------ data (Tk thread)
    def _mon_conf(self) -> dict:
        mon_frame = getattr(self._root_win, 'monFrame', None)
        if hasattr(mon_frame, 'mon_conf'):
            return mon_frame.mon_conf()
        return mon_conf_from()

    def feed(self, frames) -> int:
        """ monitor tick: the raw frames of all ports; this station's frames go into the ring and the text """
        if self._closed:
            return 0
        n = self.model.feed(frames)
        if n:
            self.show_new()
        return n

    def show_new(self) -> int:
        frames = self.model.take_new()
        if frames:
            self._insert(frames)
        self._update_count()
        return len(frames)

    def _insert(self, frames):
        colors = getattr(self._root_win, 'mon_colors', None)
        colors = colors if colors is not None and colors.active else None
        text, spans = format_batch(frames, self._mon_conf(), colors)
        if not text:
            return
        was_at_end = self._scroller.at_end()
        self.text.configure(state='normal')
        tags = set(self.text.tag_names(None))
        start = self.text.index('end-1c')
        self.text.insert('end', text)
        for tag, a, b in spans:
            if tag in tags:
                self.text.tag_add(tag, f"{start} + {a}c", f"{start} + {b}c")
        cut = int(self.text.index('end-1c').split('.')[0]) - MAX_LINES
        if cut > 0:
            self._scroller.cut_top(cut)
        self._scroller.after_insert(was_at_end, count_lines(text))
        self.text.configure(state='disabled')

    def _redraw(self):
        self.text.configure(state='normal')
        self.text.delete('1.0', 'end')
        self.text.configure(state='disabled')
        self._scroller.reset()
        self._insert(self.model.shown())
        self._update_count()

    def _update_count(self):
        self._count.configure(text=self._tr('sm_frames').format(len(self.model), self.model.received))

    # ------------------------------------------------------------------ buttons
    def _on_pause(self):
        self.model.set_paused(self._pause_var.get())
        if not self.model.paused:
            self.show_new()

    def _on_types(self):
        idx = self._types_box.current()
        self.set_types(TYPE_KEYS[idx][0] if 0 <= idx < len(TYPE_KEYS) else 'all')

    def set_types(self, choice):
        self.model.set_types(choice)
        self._redraw()

    def clear(self):
        self.model.clear()
        self._redraw()

    def save_dump(self):
        if self._dump_busy:
            return
        self._dump_busy = True
        self._dump_btn.configure(state='disabled')
        self._status.configure(text=self._tr('sm_dump_busy'))
        self._dump_fn(self._ph, self.call, done=self._dump_done)

    def _dump_done(self, path: str, error: str):
        """ helper thread: only an attribute; tick() shows it """
        self._dump_result = (path, error)

    def _debug_core(self):
        if self._debug is None:
            from core.diag.station_debug import STATION_DEBUG
            self._debug = STATION_DEBUG
        return self._debug

    def debug_left(self):
        """ seconds the station debug of this call still runs, None when it is off """
        try:
            return self._debug_core().active().get(self.call)
        except Exception:   # no core module / core not ready: the button shows 'off'
            return None

    def toggle_debug(self):
        """ on/off in a helper thread (on() attaches the open links under the core lock) """
        if self._debug_busy:
            return
        self._debug_busy = True
        self._debug_btn.configure(state='disabled')
        turn_on = self.debug_left() is None
        core, ph, call = self._debug_core(), self._ph, self.call

        def run():
            try:
                result = core.on(call, ph) if turn_on else (core.off(call, ph), '')
            except Exception as ex:     # shown in the window
                result = (False, f'{type(ex).__name__}: {ex}')
            self._debug_result = result
        threading.Thread(target=run, name='PoPT-StationDebugSwitch', daemon=True).start()

    # ------------------------------------------------------------------ 1-s tick (Tk thread)
    def tick(self):
        if self._closed:
            return
        if not self.model.paused:
            self.show_new()
        self.poller.poll()
        snap = self.poller.latest
        if snap is not self._side_snap:
            self._side_snap = snap
            self.side.configure(text=side_text(snap))
        self._tick_debug()
        result = self._dump_result      # the dump thread writes once per dump, only one dump at a time
        if result is not None:
            self._dump_result = None
            path, error = result
            self._dump_busy = False
            self._dump_btn.configure(state='normal')
            self._status.configure(text=self._tr('sm_dump_err').format(error) if error
                                   else self._tr('sm_dump_ok').format(path))

    def _tick_debug(self):
        result = self._debug_result
        if result is not None:
            self._debug_result = None
            self._debug_busy = False
            self._debug_btn.configure(state='normal')
            _ok, text = result
            if text:
                self._status.configure(text=self._tr('sm_debug_msg').format(text))
        left = self.debug_left()
        self._debug_state.configure(text=self._tr('sm_debug_on').format(max(1, (left + 59) // 60))
                                    if left is not None else self._tr('sm_debug_off'))

    # ------------------------------------------------------------------ close
    def destroy_win(self):
        self._closed = True
        manager = getattr(self._root_win, 'toplevel_manager', None)
        wins = getattr(manager, 'station_monitors', None)
        if isinstance(wins, dict) and wins.get(self.call) is self:
            del wins[self.call]
        super().destroy_win()


def root_win_tr(key: str) -> str:
    from fnc.str_fnc import get_strTab
    return get_strTab(key, POPT_CFG.get_guiCFG_language())
