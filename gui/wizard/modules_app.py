"""
N131 M3 (DEV-Plan-Wizard/berichte/SKIZZE_GUI_MODULE.md 2 and 4): the window 'Modules …'. Four profiles as a start,
below them one tick per module with picture, name and one line. A tick away from the profile makes it 'Custom
selection'. 'Apply' only stores gui_cfg_modules (GUI config) and rebuilds the GUI without a restart (an open settings window too): hiding never
switches anything in the core on or off, what runs keeps running (the window says so).
Small fixed window without scrolling (1280x720, 1536x810, also with 10 % larger fonts).
"""
import tkinter as tk
from tkinter import ttk

from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui import gui_modules as gm
from gui.wizard.fonts import heading
from gui.wizard.icons import ACCENT, draw_icon

WIN_W, WIN_H = 1140, 640


def _fit_tick(box, room: int):
    """ a module name wider than its column (ttk.Checkbutton has no wraplength) breaks into two lines, at ' / '
        else at the last space before the middle (KOORDINATION>GUI-305: RU/ES 'auto' at +10 % in awdark/awlight) """
    text = str(box.cget('text'))
    if '\n' in text or box.winfo_reqwidth() <= room:
        return
    if ' / ' in text:
        head, tail = text.split(' / ', 1)
        box.configure(text=f'{head} /\n{tail}')
        return
    cut = text.rfind(' ', 0, len(text) // 2 + 1)
    if cut > 0:
        box.configure(text=f'{text[:cut]}\n{text[cut + 1:]}')
PROFILE_PIC = 32
MODULE_PIC = 22
MODULE_COLS = 4
_OPEN = {}


class ModulesModel:
    """ Tk-free: the modules ticked and the profile they match """

    def __init__(self, cfg):
        self.on = set(gm.modules_on(cfg)) | set(gm.MANDATORY)

    @property
    def profile(self) -> str:
        return gm.profile_of(self.on)

    def select_profile(self, pid: str):
        if pid in gm.PROFILES:
            self.on = set(gm.PROFILES[pid]) | set(gm.MANDATORY)

    def tick(self, module: str, value: bool):
        if module in gm.MANDATORY:
            return
        if value:
            self.on.add(module)
        else:
            self.on.discard(module)

    def value(self) -> dict:
        return gm.make_cfg(self.on)


class ModulesWindow:
    """ master: Tk parent; cfg: the stored value; on_apply(value) stores it; running: {module: [(text_key, args)]}
    what runs in the core (gui/module_activity, M4 d): an unticked module says it keeps running """

    def __init__(self, master, lang: int, cfg, on_apply, on_close=None, running=None):
        self._lang = lang
        self._on_apply = on_apply
        self._on_close = on_close
        self._closed = False
        self.model = ModulesModel(cfg)
        self._running = {m: list(items) for m, items in (running or {}).items() if items}
        self.help_labels = {}
        self.win = tk.Toplevel(master)
        self.win.title(self._t('mod_win_title'))
        self.win.protocol('WM_DELETE_WINDOW', self.close)
        self.win.bind('<Destroy>', self._destroyed, add='+')
        self.win.bind('<Escape>', lambda _e: self.close())
        self.profile_var = tk.StringVar(master=self.win, value=self.model.profile)
        self.tick_vars = {}
        self.profile_tiles = {}
        self._build()
        self._show()
        try:
            sw, sh = self.win.winfo_screenwidth(), self.win.winfo_screenheight()
            height = min(WIN_H, max(460, sh - 60))
            self.win.geometry(f'{WIN_W}x{height}+{max(0, (sw - WIN_W) // 2)}+{max(0, (sh - height) // 2)}')
        except tk.TclError:
            pass

    def _t(self, key, *args):
        text = get_strTab(key, self._lang)
        return text.format(*args) if args else text

    def _colors(self):
        try:
            style = ttk.Style(self.win)
            return (style.lookup('TFrame', 'background') or '#d9d9d9',
                    style.lookup('TLabel', 'foreground') or 'black')
        except tk.TclError:
            return '#d9d9d9', 'black'

    def _muted(self):
        try:
            return ttk.Style(self.win).lookup('TLabel', 'foreground', ['disabled']) or '#888888'
        except tk.TclError:
            return '#888888'

    def _icon(self, parent, name, size):
        bg, fg = self._colors()
        canvas = tk.Canvas(parent, width=size, height=size, highlightthickness=0, borderwidth=0, background=bg)
        draw_icon(canvas, name, 0, 0, size, fg=fg, accent=ACCENT)
        return canvas

    # ------------------------------------------------------------ layout
    def _build(self):
        outer = ttk.Frame(self.win, padding=(16, 6))
        outer.pack(fill='both', expand=True)
        buttons = ttk.Frame(outer)
        buttons.pack(side='bottom', fill='x', pady=(6, 0))
        self.btn_apply = ttk.Button(buttons, text=self._t('mod_win_save'), command=self.apply)
        self.btn_apply.pack(side='right')
        ttk.Button(buttons, text=self._t('mod_win_cancel'), command=self.close).pack(side='right', padx=(0, 8))
        notes = ttk.Frame(outer)
        notes.pack(side='bottom', fill='x', pady=(4, 0))
        self.note_run = ttk.Label(notes, text=self._t('mod_win_run'), wraplength=WIN_W - 60, justify='left')
        self.note_run.pack(anchor='w')
        ttk.Label(outer, text=self._t('mod_win_title'), font=heading(self.win, 14)).pack(anchor='w')
        ttk.Label(outer, text=self._t('mod_win_help'), wraplength=WIN_W - 60, justify='left').pack(anchor='w')
        # profiles: four tiles
        head = ttk.Frame(outer)
        head.pack(fill='x', pady=(4, 1))
        ttk.Label(head, text=self._t('mod_win_profile'), font=heading(self.win, 11)).pack(side='left')
        self.custom_label = ttk.Label(head, text=self._t('prof_custom'), foreground=ACCENT)
        self.custom_label.pack(side='left', padx=12)
        tiles = ttk.Frame(outer)
        tiles.pack(fill='x')
        cols = len(gm.PROFILE_ORDER)
        for i, pid in enumerate(gm.PROFILE_ORDER):
            tile = ttk.Frame(tiles, relief='groove', borderwidth=2, padding=(6, 2), cursor='hand2')
            tile.grid(row=0, column=i, sticky='nsew', padx=(0, 8 if i < cols - 1 else 0))
            tiles.columnconfigure(i, weight=1, uniform='prof')
            pic = self._icon(tile, PROFILE_ICON.get(pid, 'port'), PROFILE_PIC)
            pic.grid(row=0, column=0, rowspan=2, padx=(0, 6), sticky='n')
            radio = ttk.Radiobutton(tile, text=self._t('prof_' + pid), value=pid, variable=self.profile_var,
                                    command=lambda p=pid: self.select_profile(p))
            radio.grid(row=0, column=1, sticky='w')
            hint = ttk.Label(tile, text=self._t(f'prof_{pid}_help'), foreground=self._muted(),
                             wraplength=(WIN_W - 60) // cols - PROFILE_PIC - 30, justify='left')
            hint.grid(row=1, column=1, sticky='w')
            for widget in (tile, pic, hint):
                widget.bind('<Button-1>', lambda e, p=pid: self.select_profile(p))
            self.profile_tiles[pid] = tile
        # one tick per module
        ttk.Label(outer, text=self._t('mod_win_single'), font=heading(self.win, 11)).pack(
            anchor='w', pady=(4, 1))
        grid = ttk.Frame(outer)
        grid.pack(fill='both', expand=True)
        for i, (mid, text_key, icon, mandatory) in enumerate(gm.MODULES):
            row, col = divmod(i, MODULE_COLS)
            cell = ttk.Frame(grid, padding=(0, 0))
            cell.grid(row=row, column=col, sticky='nw', padx=(0, 10))
            grid.columnconfigure(col, weight=1, uniform='mod')
            self._icon(cell, icon, MODULE_PIC).grid(row=0, column=0, rowspan=2, padx=(0, 6), sticky='n')
            var = tk.BooleanVar(master=self.win, value=mid in self.model.on)
            box = ttk.Checkbutton(cell, text=self._t(text_key), variable=var,
                                  command=lambda m=mid, v=var: self.tick(m, v.get()))
            if mandatory:
                box.state(['disabled'])
            room = (WIN_W - 60) // MODULE_COLS - MODULE_PIC - 26
            _fit_tick(box, room)
            box.grid(row=0, column=1, sticky='w')
            label = ttk.Label(cell, text=self._t(text_key + '_help'), foreground=self._muted(),
                              wraplength=room, justify='left')
            label.grid(row=1, column=1, sticky='w')
            self.help_labels[mid] = label
            self.tick_vars[mid] = var

    # ------------------------------------------------------------ actions
    def set_running(self, running):
        """ what runs, later (the planner's answer came): the cells follow; a closed window ignores it """
        if self._closed:
            return
        self._running = {m: list(items) for m, items in (running or {}).items() if items}
        try:
            if self.win.winfo_exists():
                self._show()
        except tk.TclError:
            pass

    def running_text(self, module: str) -> str:
        """ 'keeps running: Mailbox: new mail (+1)' for a module with something running, else '' (the first
        point and how many more: one line fits the cell in every language) """
        items = self._running.get(module)
        if not items:
            return ''
        key, args = items[0]
        more = f' (+{len(items) - 1})' if len(items) > 1 else ''
        return self._t('mod_win_keeps', self._t(key, *args)) + more

    def _show(self):
        for mid, var in self.tick_vars.items():
            var.set(mid in self.model.on)
            label = self.help_labels.get(mid)
            if label is None:
                continue
            running = '' if mid in self.model.on else self.running_text(mid)
            if running:
                label.configure(text=running, foreground=ACCENT)
            else:
                text_key = dict((m[0], m[1]) for m in gm.MODULES)[mid]
                label.configure(text=self._t(text_key + '_help'), foreground=self._muted())
        pid = self.model.profile
        self.profile_var.set(pid)
        for p, tile in self.profile_tiles.items():
            tile.configure(relief='solid' if p == pid else 'groove')
        if pid == gm.CUSTOM:
            self.custom_label.configure(text=self._t('prof_custom'))
        else:
            self.custom_label.configure(text='')

    def select_profile(self, pid: str):
        self.model.select_profile(pid)
        self._show()

    def tick(self, module: str, value: bool):
        self.model.tick(module, value)
        self._show()

    def apply(self):
        value = self.model.value()
        try:
            self._on_apply(value)
        except Exception as ex:
            logger.error(f'Modules: apply failed: {ex!r}', exc_info=True)
            return
        self.close()

    def _destroyed(self, event):
        """ PRIO 98 (DEV-GUI d70e31db4 pattern): the Toplevel destroyed another way (a helper destroying raw
        Toplevels, the main window going) - close() as well, else _OPEN kept a dead window and the next open
        ended in a TclError """
        if event.widget is self.win and not self._closed:
            self.close()

    def close(self):
        if self._closed:
            return
        self._closed = True
        try:
            self.win.destroy()
        except tk.TclError:
            pass
        if self._on_close is not None:
            self._on_close()


PROFILE_ICON = {'term': 'port', 'term_mail': 'mail', 'sysop': 'network', 'all': 'preview'}


def running_of(main_gui, plan=None) -> dict:
    """ {module: [(text_key, args)]} of what runs in the core, read from the alarm bar and the planner entries
    (sched.plan 'entries', None: unknown, no planner line) (M4 d); {} when nothing can be read. Asks nothing of
    the core and switches nothing. """
    from gui import module_activity as ma
    try:
        bar = getattr(getattr(main_gui, 'Alarm_Frame', None), '_status_frame', None)
        states = ma.icon_states_of(bar) if bar is not None else {}
        everything_off = gm.make_cfg(gm.MANDATORY)          # ask for every module, also those shown
        out = {}
        for module, key, args in ma.activity(states, plan, everything_off):
            out.setdefault(module, []).append((key, args))
        return out
    except Exception as ex:
        logger.debug(f'Modules: activity: {ex!r}')
        return {}


def bar_plan(main_gui):
    """ the planner entries the alarm bar holds already (AlarmIconFrame._act_plan, filled while 'auto' is
    hidden) as a start value; None when it has none """
    plan = getattr(getattr(main_gui, 'Alarm_Frame', None), '_act_plan', None)
    return list(plan) if isinstance(plan, (list, tuple)) else None


def ask_plan(main_gui, win) -> int:
    """ sched.plan without waiting (GUI>PLAN-WIZARD-13, no Tk stop at 200 ms latency): the answer fills the
    planner line of the open window; 0 (no client, refused): the window keeps what it has """
    from gui.guiMain.ui_access import core_query_async

    from gui.guiMain.ask_again import AskAgain, after_again
    again = win.__dict__.setdefault('_plan_again', AskAgain())

    def done(ok, _error, value):
        entries = value.get('entries') if ok and isinstance(value, dict) else None
        if entries is not None:
            again.answered()
            win.set_running(running_of(main_gui, entries))
        elif not getattr(win, '_closed', False):
            # NETMAP-LEER (R73): no answer - asked again later (before: once per window)
            after_again(getattr(win, 'win', None), again, lambda: ask_plan(main_gui, win))
    try:
        return core_query_async(main_gui, 'sched.plan', done)
    except Exception as ex:                 # noqa: BLE001 - the window works without the planner line
        logger.debug(f'Modules: sched.plan: {ex!r}')
        return 0


def open_modules_window(main_gui):
    """ Settings › Modules … (menu, setup center). One window at a time. """
    win = _OPEN.get('win')
    if win is not None and not win._closed:
        try:
            win.win.lift()
            win.win.focus_force()
        except tk.TclError:
            pass
        return win
    from gui.guiMain.module_hint import modules_cfg, store_modules

    def on_apply(value):
        store_modules(main_gui, value)
        apply = getattr(main_gui, 'apply_modules', None)
        if callable(apply):
            apply()

    try:
        win = ModulesWindow(main_gui.main_win, POPT_CFG.get_guiCFG_language(), modules_cfg(), on_apply,
                            running=running_of(main_gui, bar_plan(main_gui)),
                            on_close=lambda: _OPEN.pop('win', None))
    except Exception as ex:
        logger.error(f'Modules: window failed: {ex!r}', exc_info=True)
        return None
    _OPEN['win'] = win
    ask_plan(main_gui, win)
    return win
