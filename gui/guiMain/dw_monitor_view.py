"""Direwolf monitor - the view (R40, user decision: variant B; sketch DEV-Direwolf planung/DW_MONITOR_SKIZZE.md).

A self-contained frame: one header line (choice, state, buttons) and the text. It does not know where it is shown;
DEV-GUI puts it into the body of its FoldPane in the monitor PanedWindow (GUI>DIREWOLF-5/6) and shows grip() in the
grip of the closed pane. All logic is in dw_monitor_model (Tk-free); this file only draws.

* Polls the managed programs every POLL_MS with after() in the Tk thread; never calls into a process (P-11: shows,
  never controls). Nothing is written to the PoPT log.
* Fit rule (sketch §7): the header is one line; when it is too narrow, items go in the model's drop order, measured
  with winfo_reqwidth (no fixed pixel limit), and at last the buttons fold into a "more" menu. The only scroll bar is
  the text's own.
* Right click: copy and select all only. No keyboard shortcuts (GUI>DIREWOLF-5: ask DEV-GUI first).
"""
import tkinter as tk
from tkinter import ttk
from typing import Callable, Optional

from gui.gui_classes.guiCL_autoscroll import AutoScroll
from gui.guiMain import dw_monitor_model as dm
from gui.guiMain.dw_monitor_model import DwMonitorModel, build_choices, default_choice
from gui.gui_classes.guiCL_popup import popup_menu
from gui.routing.common import Tooltip
from gui.settings.port_settings.common import STATE_COLORS, STATE_SYMBOL, is_dark
from gui import fonts
from gui.gui_classes.guiCL_row_menu import bind_menu

CHOICE_POLL_TICKS = 4               # rebuild the choice list every n polls (port settings may change)
TEXT_SIZE = 10
_DOT_STATE = {dm.DOT_OK: 'up', dm.DOT_WAIT: 'wait', dm.DOT_BAD: 'down', dm.DOT_OFF: 'off'}
_LEVEL_STATE = {dm.LEVEL_ERR: 'down', dm.LEVEL_WARN: 'wait', dm.LEVEL_POPT: 'off'}


def dot_color(widget, dot: str) -> str:
    colors = STATE_COLORS[_DOT_STATE.get(dot, 'off')]
    return colors[1] if is_dark(widget) else colors[0]


def dot_symbol(dot: str) -> str:
    """ the shape differs too, so colour is never the only hint """
    return STATE_SYMBOL[_DOT_STATE.get(dot, 'off')]


class DwMonitorView(ttk.Frame):
    def __init__(self, parent,
                 get_manager: Callable,
                 get_port_cfgs: Callable[[], dict],
                 text: Optional[Callable[[str], str]] = None,
                 get_current_port: Optional[Callable[[], Optional[int]]] = None,
                 gui_cfg: Optional[dict] = None,
                 poll_ms: int = dm.POLL_MS,
                 on_grip: Optional[Callable[[str, str], None]] = None):
        """ get_manager: ExtProcessManager or None; get_port_cfgs: {port id: port cfg}; text: string table lookup
            (key -> text in the GUI language); on_grip(text, colour): called when the grip line changed """
        super().__init__(parent)
        self._get_manager = get_manager
        self._get_port_cfgs = get_port_cfgs
        self._get_current_port = get_current_port or (lambda: None)
        self._t = text or (lambda key: dm.TEXTS.get(key, key))
        self._poll_ms = int(poll_ms)
        self._on_grip = on_grip
        self.model = DwMonitorModel(text=text)
        self._last_key = self.model.load(gui_cfg)
        self._choices = []
        self._ticks = 0
        self._job = None
        self._grip = ('', '')
        self._snap = None
        self._build()
        self._refresh_choices()

    # ================================================================ building
    def _tr(self, key: str) -> str:
        try:
            return self._t(key) or dm.TEXTS.get(key, key)
        except Exception:       # a missing key in the string table must not break the monitor: English text
            return dm.TEXTS.get(key, key)

    def _build(self):
        self.head = ttk.Frame(self)
        self.head.pack(side='top', fill='x')
        self._choice_var = tk.StringVar()
        self.choice = ttk.Combobox(self.head, textvariable=self._choice_var, state='readonly', width=14)
        self.choice.bind('<<ComboboxSelected>>', self._on_choice)
        self.dot = ttk.Label(self.head, text=dot_symbol(dm.DOT_OFF), width=2, anchor='center')
        self.items = {}                 # header item key -> label (state, pid, uptime, restart, problems)
        for key in ('state', 'pid', 'uptime', 'restart', 'problems'):
            self.items[key] = ttk.Label(self.head, text='')
        self.items['problems'].configure(cursor='hand2')
        self.items['problems'].bind('<Button-1>', lambda _e: self.jump_to_problem())
        Tooltip(self.items['problems'], self._tr('dwmon_jump'))
        self._btns = ttk.Frame(self.head)
        self.btn_pause = ttk.Button(self._btns, text='⏸', width=2, command=self.toggle_pause)
        self.btn_clear = ttk.Button(self._btns, text='⌫', width=2, command=self.clear)
        self.btn_copy = ttk.Button(self._btns, text='⧉', width=2, command=self.copy)
        self.btn_pause.pack(side='left')
        Tooltip(self.btn_pause, lambda: self._tr(self._pause_key()))     # paused: 'resume' (Lücken-Audit K)
        for b, key in ((self.btn_clear, 'dwmon_clear'), (self.btn_copy, 'dwmon_copy')):
            b.pack(side='left')
            Tooltip(b, self._tr(key))
        self._more = ttk.Menubutton(self.head, text='⋯', width=2)
        menu = tk.Menu(self._more, tearoff=0)
        menu.add_command(label=self._tr('dwmon_pause'), command=self.toggle_pause)      # entry 0, see toggle_pause
        self._menu = menu
        menu.add_command(label=self._tr('dwmon_clear'), command=self.clear)
        menu.add_command(label=self._tr('dwmon_copy'), command=self.copy)
        self._more['menu'] = menu
        Tooltip(self._more, self._tr('dwmon_more'))

        body = ttk.Frame(self)
        body.pack(side='top', fill='both', expand=True)
        self.txt = tk.Text(body, height=4, width=10, wrap='char', font=fonts.mono(self, TEXT_SIZE), bd=0, relief='flat',
                           highlightthickness=0, state='disabled', cursor='arrow')
        bar = ttk.Scrollbar(body, orient='vertical', command=self.txt.yview)
        self.txt.pack(side='left', fill='both', expand=True)
        bar.pack(side='left', fill='y')
        self._scroller = AutoScroll([self.txt], always=lambda: False, hint_text=lambda n: f'↓ {n}')

        def yscroll(first, last):
            bar.set(first, last)
            self._scroller.on_yview(first, last)
        self.txt.configure(yscrollcommand=yscroll)
        self.set_tags()
        self._ctx = tk.Menu(self.txt, tearoff=0)
        self._ctx.add_command(label=self._tr('dwmon_copy'), command=self.copy)
        self._ctx.add_command(label=self._tr('dwmon_select_all'), command=self.select_all)
        bind_menu(self.txt, self._context, add=None)   # GUI-2-166 (Mac M2): right button per Tk version
        self.head.bind('<Configure>', lambda _e: self.fit_header())

    def set_tags(self):
        """ colours from the theme (light/dark); call again after a theme change """
        for level, state in _LEVEL_STATE.items():
            colors = STATE_COLORS[state]
            opts = dict(foreground=colors[1] if is_dark(self) else colors[0])
            if level == dm.LEVEL_POPT:
                opts['font'] = fonts.mono(self, TEXT_SIZE, 'italic')
            self.txt.tag_configure(level, **opts)
        self.txt.tag_raise(tk.SEL)

    # ================================================================ header and fit rule
    def _header_widgets(self):
        """ [(widget, drop rank)] in the order shown; rank 0 never goes """
        out = [(self.choice, 0), (self.dot, 0)]
        ranks = {i.key: i.drop for i in self.model.header(self._snap)}
        for key in ('state', 'pid', 'uptime', 'restart', 'problems'):
            if key in ranks and self.items[key].cget('text'):
                out.append((self.items[key], ranks[key]))
        return out

    def fit_header(self):
        """ show what fits in one line: drop the highest rank first, at last fold the buttons into the menu """
        width = self.head.winfo_width()
        widgets = self._header_widgets()
        for w in [self.choice, self.dot, self._btns, self._more] + list(self.items.values()):
            w.pack_forget()
        if width <= 1:                      # not mapped yet: show everything
            width = 10 ** 6
        pad = 4
        show = list(widgets)
        menu_mode = False

        def need():
            ws = [w for w, _r in show] + [self._more if menu_mode else self._btns]
            return sum(w.winfo_reqwidth() + pad for w in ws)
        while need() > width:
            ranked = [x for x in show if x[1] > 0]
            if ranked:
                show.remove(max(ranked, key=lambda x: (x[1], show.index(x))))
            elif not menu_mode:
                menu_mode = True
            else:
                break
        for w, _r in show:
            w.pack(side='left', padx=(0, pad))
        (self._more if menu_mode else self._btns).pack(side='right')
        self.shown_header = [w for w, _r in show]
        self.menu_mode = menu_mode

    def _update_header(self, snap):
        self._snap = snap
        for key in self.items:
            self.items[key].configure(text='')
        dot = dm.DOT_OFF
        for item in self.model.header(snap):
            if item.key == 'dot':
                dot = item.text
            elif item.key in self.items:
                self.items[item.key].configure(text=item.text)
        self.dot.configure(text=dot_symbol(dot), foreground=dot_color(self, dot))
        for key in ('problems',):
            if self.model.err or self.model.warn:
                lvl = dm.LEVEL_ERR if self.model.err else dm.LEVEL_WARN
                self.items[key].configure(foreground=dot_color(self, dm.DOT_BAD if lvl == dm.LEVEL_ERR
                                                               else dm.DOT_WAIT))
        self.fit_header()
        label = next((c.label for c in self._choices if c.key == self.model.key), '')
        grip = (self.model.grip_text(label, snap) if self.model.key else self._tr('dwmon_none'), dot_color(self, dot))
        if grip != self._grip:
            self._grip = grip
            if self._on_grip is not None:
                self._on_grip(*grip)

    def grip(self):
        """ (text, colour) for FoldPane.set_info """
        return self._grip

    # ================================================================ choice
    def _manager(self):
        try:
            return self._get_manager()
        except Exception:       # core not ready / shutting down: show nothing this time
            return None

    def _snapshots(self, mgr):
        try:
            return mgr.snapshot() if mgr is not None else []
        except Exception:       # never let a status read break the Tk loop; next poll tries again
            return []

    def _refresh_choices(self):
        mgr = self._manager()
        try:
            cfgs = self._get_port_cfgs() or {}
        except Exception:       # port config being saved / reloaded: no choice this time
            cfgs = {}
        self._choices = build_choices(cfgs, self._snapshots(mgr))
        labels = [f"{dot_symbol(c.dot)} {c.label}" for c in self._choices]
        self.choice.configure(values=labels or [self._tr('dwmon_none')])
        key = self.model.key if any(c.key == self.model.key for c in self._choices) else \
            default_choice(self._choices, self._get_current_port(), self._last_key)
        self._select(key)

    def _select(self, key: str):
        if self.model.select(key):
            self._clear_text()
            self._last_key = key or self._last_key
        idx = next((i for i, c in enumerate(self._choices) if c.key == key), None)
        self._choice_var.set(f"{dot_symbol(self._choices[idx].dot)} {self._choices[idx].label}" if idx is not None
                             else self._tr('dwmon_none'))

    def _on_choice(self, _event=None):
        idx = self.choice.current()
        if 0 <= idx < len(self._choices):
            self._select(self._choices[idx].key)
            self.poll()

    # ================================================================ polling
    def start(self):
        if self._job is None:
            self._job = self.after(10, self._tick)

    def stop(self):
        if self._job is not None:
            try:
                self.after_cancel(self._job)
            except tk.TclError:
                pass        # the widget is already gone: nothing left to cancel
            self._job = None

    def _tick(self):
        self._job = None
        try:
            self._ticks += 1
            if self._ticks % CHOICE_POLL_TICKS == 0:
                self._refresh_choices()
            self.poll()
        finally:
            if self.winfo_exists():
                self._job = self.after(self._poll_ms, self._tick)

    def poll(self):
        mgr = self._manager()
        snap = None
        if mgr is not None and self.model.key:
            snap = next((s for s in self._snapshots(mgr) if s.get('name') == self.model.key), None)
        lines = self.model.poll(mgr, snap)
        if lines:
            self._append(lines)
        self._update_header(snap)

    def _append(self, lines):
        self.txt.configure(state='normal')
        for ln in lines:
            self.txt.insert('end', ln.text + '\n', (ln.level,) if ln.level != dm.LEVEL_INFO else ())
        cut = self.model.trim()
        self.txt.configure(state='disabled')
        if cut:
            self.txt.configure(state='normal')
            self._scroller.cut_top(cut)
            self.txt.configure(state='disabled')
        self._scroller.after_insert(True, len(lines))

    # ================================================================ buttons / menu
    def _pause_key(self) -> str:
        return 'dwmon_resume' if self.model.paused else 'dwmon_pause'

    def toggle_pause(self):
        self.model.paused = not self.model.paused
        self.btn_pause.configure(text='▶' if self.model.paused else '⏸')
        self._menu.entryconfigure(0, label=self._tr(self._pause_key()))

    def _clear_text(self):
        self.txt.configure(state='normal')
        self.txt.delete('1.0', 'end')
        self.txt.configure(state='disabled')
        self._scroller.reset()

    def clear(self):
        self.model.clear()
        self._clear_text()

    def copy(self):
        try:
            text = self.txt.get(tk.SEL_FIRST, tk.SEL_LAST)
        except tk.TclError:
            text = self.txt.get('1.0', 'end-1c')
        self.clipboard_clear()
        self.clipboard_append(text)

    def select_all(self):
        self.txt.tag_add(tk.SEL, '1.0', 'end-1c')

    def _context(self, event):
        popup_menu(self._ctx, event.x_root, event.y_root)

    def jump_to_problem(self):
        line = self.model.problem_line()
        if line is not None:
            self.txt.see(f'{line}.0')

    # ================================================================ saved state
    def save(self, gui_cfg: dict) -> dict:
        return self.model.save(gui_cfg)
