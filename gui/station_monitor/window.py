"""
    PoPT - station monitor window (PRIO 65 D4b-d, sketch DEV-Logs/berichte/SKIZZE_PRIO65_D4_STATIONSMONITOR.md).

    One window per station: the monitor lines of that station only (independent of the main monitor's filter,
    port switches and view) and a side panel with the live state of its links (station.snapshot).

    Data flow (ToplevelManager):
        open_station_monitor(call)      at most MAX_WINDOWS windows, one per call (a second open lifts it)
        feed_station_monitors(mon_buff) every monitor tick, the raw frames -> win.feed()
        tasker_1_sec                    -> win.tick(): waiting lines, snapshot thread (at most one), side panel,
                                        dump result

    Core only through the S2 facade (Fern-S2 order 8 n, KOORDINATION>GUI-2-63, DEV-Core core/ui_port/station_port):
        query station.snapshot(call)    side panel and debug state ('debug_left_s'), every tick (cheap, no thread)
        command station.dump(call)      admin; the path comes with the event station_dump_done(call, path, error)
        command station.debug(call, on) admin; refused or failed: the reason in the status line (job_done)
        query ports                     the port ids for the colour tags
    Results arrive as events and are taken in tick() (Tk thread). No thread, no after().
"""
import tkinter as tk
from tkinter import ttk

from cfg.constant import MON_SYS_MSG_CLR_BG, MON_SYS_MSG_CLR_FG
from cfg.popt_config import POPT_CFG
from gui.gui_classes.autoscroll_model import count_lines
from gui.gui_classes.guiCL_autoscroll import AutoScroll
from gui.guiMain.mon_color_model import CATEGORIES, tag_name
from gui.guiMain.ui_access import KeptRefusals, mirror_of
from gui.guiMain.mon_format import mon_conf_from, format_batch, port_tag_options
from gui.guiToplevelBase import PoPTToplevel
from cfg.logger_config import logger
from gui.station_monitor.model import StationMonitorModel, side_text, clean_call
from gui import fonts
from gui.gui_classes.ui_subscribe import subscribe_or_none

MAX_LINES = 6000                # text lines kept in the window (the ring keeps RING_MAX frames)
TYPE_KEYS = (('all', 'sm_types_all'), ('IS', 'sm_types_is'), ('U', 'sm_types_u'))


class StationMonitorWin(PoPTToplevel):

    def __init__(self, root_win, call: str, model=None, poller=None):
        """ model / poller (poll(), .latest): replaced in tests """
        self.call = clean_call(call)
        self._tr = lambda k: root_win_tr(k)
        super().__init__(root_win, title=self._tr('sm_title').format(self.call), size=(1000, 520))
        self.minsize(560, 260)
        get = getattr(root_win, 'get_ui_client', None)
        self._ui = get() if callable(get) else None
        self._sub = subscribe_or_none(self._ui, self._on_ui_event, {'job_done', 'station_dump_done'},
                                      'station_monitor')                # R66: a closed core never takes it down
        self.model = model if model is not None else StationMonitorModel(self.call)
        self.poller = poller if poller is not None else FacadePoller(self._ui, self.call)
        self._dump_job = None
        self._dump_result = None        # (path, error) from station_dump_done / job_done, shown by tick()
        self._dump_busy = False
        self._debug_job = None
        self._debug_result = None       # (ok, text) from job_done of station.debug, shown by tick()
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
        if getattr(self._root_win, 'mon_locked', False):
            self.show_monitor_locked(True)          # A12: opened while this login has no monitor

        pane = ttk.PanedWindow(self, orient='horizontal')
        pane.pack(side='top', fill='both', expand=True, padx=4, pady=2)
        left = ttk.Frame(pane)
        size = getattr(self._root_win, 'text_size', 12)
        self.text = tk.Text(left, background=MON_SYS_MSG_CLR_BG, foreground=MON_SYS_MSG_CLR_FG,
                            font=fonts.mono(self, size), height=20, width=10, bd=0, relief='flat', highlightthickness=0,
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
        try:
            ports = dict(self._ui.query('ports') or {}) if self._ui is not None else {}
        except Exception as ex:     # noqa: BLE001 - refused / no core: lines without port colours
            logger.warning(f"Station monitor: ports: {ex}")
            ports = {}
        for port_id in ports.keys():
            tx_opts, rx_opts = port_tag_options(mirror_of(self._root_win).get_port_CFG_fm_id(port_id))    # R65 S2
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

    def show_monitor_locked(self, locked: bool):
        """ A12 (GUI-2-178): this remote login has no monitor (operator / viewer) - the status line says why; the
            frames of the station come only with the monitor """
        try:
            self._status.configure(text=self._tr('mon_admin_only') if locked else '')
        except tk.TclError:
            pass                        # the window is closing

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

    def _command(self, name, **args):
        """ job id, or the refusal text (str) """
        if self._ui is None:
            return 'no core'
        try:
            return self._ui.call(name, **args)
        except Exception as ex:     # noqa: BLE001 - CommandRefused (no admin), core gone: shown in the window
            return str(ex)

    def save_dump(self):
        if self._dump_busy:
            return
        job = self._command('station.dump', call=self.call)
        if isinstance(job, str):
            self._status.configure(text=self._tr('sm_dump_err').format(job))
            return
        self._dump_busy, self._dump_job = True, job
        self._dump_btn.configure(state='disabled')
        self._status.configure(text=self._tr('sm_dump_busy'))

    def debug_left(self):
        """ seconds the station debug of this call still runs (station.snapshot), None when it is off """
        snap = self.poller.latest
        left = snap.get('debug_left_s') if isinstance(snap, dict) else None
        return int(left) if isinstance(left, (int, float)) and left > 0 else None

    def toggle_debug(self):
        """ on/off as the command station.debug; the job_done comes to tick() """
        if self._debug_busy:
            return
        job = self._command('station.debug', call=self.call, on=self.debug_left() is None)
        if isinstance(job, str):
            self._status.configure(text=self._tr('sm_debug_msg').format(job))
            return
        self._debug_busy, self._debug_job = True, job
        self._debug_btn.configure(state='disabled')

    def _on_ui_event(self, kind, fields):
        """ Tk thread (drained in tick) """
        if kind == 'station_dump_done':
            if self._dump_busy and fields.get('call') == self.call:
                self._dump_result = (str(fields.get('path') or ''), str(fields.get('error') or ''))
            return
        job, ok, error = fields.get('id'), bool(fields.get('ok')), str(fields.get('error') or '')
        if job == self._debug_job:
            self._debug_job = None
            self._debug_result = (ok, '' if ok else error)
            self.poller.poll()                      # the new debug state at once
        elif job == self._dump_job:
            self._dump_job = None
            if not ok and self._dump_result is None:   # refused while running: no station_dump_done came
                self._dump_result = ('', error)

    # ------------------------------------------------------------------ 1-s tick (Tk thread)
    def tick(self):
        if self._closed:
            return
        if not self.model.paused:
            self.show_new()
        if self._sub is not None:
            self._sub.drain()                       # station_dump_done, job_done of dump / debug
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
        if self._sub is not None:
            self._ui.unsubscribe(self._sub)
            self._sub = None
        manager = getattr(self._root_win, 'toplevel_manager', None)
        wins = getattr(manager, 'station_monitors', None)
        if isinstance(wins, dict) and wins.get(self.call) is self:
            del wins[self.call]
        super().destroy_win()


class FacadePoller:
    """ station.snapshot(call) once per tick (a cheap query in the core, DEV-Core); .latest as SnapshotPoller """

    def __init__(self, ui, call: str):
        self._ui = ui
        self.call = call
        self.latest = None
        self.errors = 0
        self._failed = False

    def poll(self) -> bool:
        if self._ui is None:
            return False
        try:
            # Audit 122 B4: a refusal (local only for a remote GUI, the role) kept per login - not asked each tick
            latest, why = KeptRefusals(self._ui).query_why('station.snapshot', call=self.call)
        except Exception as ex:     # noqa: BLE001 - core gone: the side panel keeps the last one
            latest, why = None, str(ex) or type(ex).__name__
        if why:
            self.errors += 1
            if not self._failed:
                self._failed = True
                logger.warning(f"Station monitor: station.snapshot: {why}")
            return False
        self.latest = latest
        self._failed = False
        return True


def root_win_tr(key: str) -> str:
    from fnc.str_fnc import get_strTab
    return get_strTab(key, POPT_CFG.get_guiCFG_language())
