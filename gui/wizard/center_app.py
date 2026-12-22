"""
'Setup & assistants' window (DEV-Wizard S9): 'Settings > Setup & assistants ...' in the main window.

Top: one tile per assistant (port, beacon, NET/ROM link), a click opens it. Below: the result of 'check the setup'
(core/wizard/setup_check.py) – every finding with its picture and, where there is one, a button that opens
the assistant or the settings window that fixes it. The list is read again when the window gets the
focus back (e.g. after a wizard was closed) and with the 'check again' button.

The window only reads the config; writing stays with the wizards and the settings window.
"""
import tkinter as tk
from tkinter import ttk

from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from core.wizard import setup_check
from fnc.str_fnc import get_strTab
from gui.wizard.icons import ACCENT, draw_icon

WIN_W, WIN_H = 760, 680
TILE_PIC = 36
CHECK_H = 110       # the check list keeps this height; the tiles above scroll when they do not fit
TILE_COLS = 2       # assistant tiles per row
ROW_PIC = 22
LEVEL_ICON = {setup_check.LEVEL_ERROR: 'fail', setup_check.LEVEL_WARN: 'warn', setup_check.LEVEL_INFO: 'info'}

# (id, title key, help key, icon) – the order of the tiles
ASSISTANTS = (
    ('port', 'wz_pw_title', 'wz_sc_port_help', 'port'),
    ('beacon', 'wz_bw_title', 'wz_sc_beacon_help', 'beacon'),
    ('aprs', 'wz_aw_title', 'wz_sc_aprs_help', 'aprs'),
    ('node', 'wz_rn_title', 'wz_sc_node_help', 'network'),
    ('netrom', 'wz_nl_title', 'wz_sc_netrom_help', 'network'),
    ('converse', 'wz_cw_title', 'wz_sc_converse_help', 'converse'),
    ('bbs', 'wz_bb_title', 'wz_sc_bbs_help', 'mail'),
    ('access', 'wz_aw_title', 'wz_sc_access_help', 'kernel'),
    ('tnn', 'wz_tn_title', 'wz_sc_tnn_help', 'network'),
)

_OPEN = {}


def _open_assistant(main_gui, name):
    if name == setup_check.FIX_PORT:
        from gui.wizard.port_app import open_port_wizard
        return open_port_wizard(main_gui)
    if name == setup_check.FIX_BEACON:
        from gui.wizard.beacon_app import open_beacon_wizard
        return open_beacon_wizard(main_gui)
    if name == 'aprs':
        from gui.wizard.aprs_app import open_aprs_wizard
        return open_aprs_wizard(main_gui)
    if name == 'node':
        from gui.wizard.node_app import open_node_wizard
        return open_node_wizard(main_gui)
    if name == 'converse':
        from gui.wizard.converse_app import open_converse_wizard
        return open_converse_wizard(main_gui)
    if name == 'access':
        from gui.wizard.access_app import open_access_wizard
        return open_access_wizard(main_gui)
    if name == 'bbs':
        from gui.wizard.bbs_app import open_bbs_wizard
        return open_bbs_wizard(main_gui)
    if name == 'netrom':
        from gui.wizard.netrom_app import open_netrom_wizard
        return open_netrom_wizard(main_gui)
    if name == 'tnn':
        from gui.wizard.tnn_app import open_tnn_wizard
        return open_tnn_wizard(main_gui)
    if name == setup_check.FIX_SETTINGS:
        manager = getattr(main_gui, 'toplevel_manager', None)
        if manager is not None:
            return manager.open_settings_window('all_sett')
    return None


class SetupCenter:

    def __init__(self, master, lang=0, check=None, opener=None, on_close=None):
        """
        check():          [Finding] (default: setup_check.check_popt_cfg)
        opener(name):     opens an assistant / the settings ('port', 'beacon', 'settings')
        on_close():       called once when the window closes
        """
        self._lang = lang
        self._check = check or setup_check.check_popt_cfg
        self._opener = opener
        self._on_close = on_close
        self._closed = False
        self.findings = []
        self.win = tk.Toplevel(master)
        try:
            self.win.title(self._t('wz_sc_title'))
            self._center()
            self.win.protocol('WM_DELETE_WINDOW', self.close)
            self.win.bind('<Escape>', lambda e: self.close())
            self.win.bind('<FocusIn>', self._focus_in)
            try:
                from gui.guiToplevelBase import set_popt_icon
                set_popt_icon(self.win)
            except Exception as ex:
                logger.debug(f'Setup center: no window icon ({ex})')
            self._build()
            self.refresh()
        except Exception:
            self._closed = True
            try:
                self.win.destroy()
            except tk.TclError:
                pass
            raise

    # ------------------------------------------------------------ helpers
    def _t(self, key, *args):
        text = get_strTab(key, self._lang, warning=False)
        if args:
            try:
                return text.format(*args)
            except (IndexError, KeyError, ValueError):
                return text
        return text

    def _colors(self):
        style = ttk.Style(self.win)
        bg = style.lookup('TFrame', 'background') or self.win.cget('background')
        fg = style.lookup('TLabel', 'foreground') or 'black'
        return bg, fg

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

    def _center(self):
        try:
            sw, sh = self.win.winfo_screenwidth(), self.win.winfo_screenheight()
            height = min(WIN_H, max(420, sh - 60))          # small screens: the tiles scroll
            self.win.geometry(f'{WIN_W}x{height}+{max(0, (sw - WIN_W) // 2)}+{max(0, (sh - height) // 2)}')
        except tk.TclError:
            pass
        self.win.minsize(620, 420)

    # ------------------------------------------------------------ layout
    def _build(self):
        bg, _fg = self._colors()
        try:
            self.win.configure(background=bg)
        except tk.TclError:
            pass
        outer = ttk.Frame(self.win)
        outer.pack(fill='both', expand=True)
        # buttons first (bottom): they stay visible when the window is small
        buttons = ttk.Frame(outer)
        buttons.pack(side='bottom', fill='x', padx=12, pady=10)
        ttk.Button(buttons, text=self._t('wz_btn_close'), command=self.close).pack(side='right')
        ttk.Separator(outer, orient='horizontal').pack(side='bottom', fill='x')
        head = ttk.Frame(outer)
        head.pack(fill='x', padx=18, pady=(14, 6))
        self._icon(head, 'preview', 56).pack(side='left', padx=(0, 14))
        box = ttk.Frame(head)
        box.pack(side='left', fill='x', expand=True)
        ttk.Label(box, text=self._t('wz_sc_title'), font=('TkDefaultFont', 14, 'bold')).pack(anchor='w')
        ttk.Label(box, text=self._t('wz_sc_help'), wraplength=WIN_W - 140, justify='left').pack(anchor='w')
        # check (packed from the bottom before the tiles: it always keeps its room)
        check = ttk.Frame(outer)
        check.pack(side='bottom', fill='x')
        line = ttk.Frame(check)
        line.pack(fill='x', padx=18, pady=(10, 2))
        ttk.Label(line, text=self._t('wz_sc_check'), font=('TkDefaultFont', 11, 'bold')).pack(side='left')
        ttk.Button(line, text=self._t('wz_sc_again'), command=self.refresh).pack(side='right')
        self.summary = ttk.Label(check, text='')
        self.summary.pack(anchor='w', padx=18)
        frame = ttk.Frame(check)
        frame.pack(fill='x', padx=18, pady=(4, 6))
        self._canvas = tk.Canvas(frame, highlightthickness=0, borderwidth=0, background=bg, height=CHECK_H)
        bar = ttk.Scrollbar(frame, orient='vertical', command=self._canvas.yview)
        self._canvas.configure(yscrollcommand=bar.set)
        bar.pack(side='right', fill='y')
        self._canvas.pack(side='left', fill='both', expand=True)
        self.list = ttk.Frame(self._canvas)
        self._list_id = self._canvas.create_window(0, 0, anchor='nw', window=self.list)
        self.list.bind('<Configure>', lambda e: self._canvas.configure(scrollregion=self._canvas.bbox('all')))
        self._canvas.bind('<Configure>', lambda e: self._canvas.itemconfigure(self._list_id, width=e.width))
        # assistants: tiles in a scroll area that takes the rest of the height
        ttk.Label(outer, text=self._t('wz_sc_assistants'), font=('TkDefaultFont', 11, 'bold')).pack(
            anchor='w', padx=18, pady=(8, 2))
        tiles = self._tile_area(outer, bg)
        self.tiles = {}
        cols = min(len(ASSISTANTS), TILE_COLS)
        for i, (name, title_key, help_key, icon) in enumerate(ASSISTANTS):
            col = i % cols
            tile = ttk.Frame(tiles, relief='groove', borderwidth=2, padding=(8, 4), cursor='hand2')
            tile.grid(row=i // cols, column=col, sticky='nsew', padx=(0, 10 if col < cols - 1 else 0),
                      pady=(0, 6))
            tiles.columnconfigure(col, weight=1, uniform='tiles')
            pic = self._icon(tile, icon, TILE_PIC)
            pic.grid(row=0, column=0, rowspan=2, padx=(0, 10))
            title = ttk.Label(tile, text=self._t(title_key), font=('TkDefaultFont', 10, 'bold'))
            title.grid(row=0, column=1, sticky='w')
            hint = ttk.Label(tile, text=self._t(help_key), foreground=self._muted(),
                             wraplength=(WIN_W - 60) // cols - TILE_PIC - 40, justify='left')
            hint.grid(row=1, column=1, sticky='w')
            for widget in (tile, pic, title, hint):
                widget.bind('<Button-1>', lambda e, n=name: self.open(n))
            self.tiles[name] = tile
        self._wheel(tiles)                      # the tiles and everything in them

    def _tile_area(self, parent, bg):
        """ Frame for the tiles in a canvas; a scroll bar (and the mouse wheel) only when they do not fit. """
        box = ttk.Frame(parent)
        box.pack(fill='both', expand=True, padx=18)
        canvas = tk.Canvas(box, highlightthickness=0, borderwidth=0, background=bg)
        bar = ttk.Scrollbar(box, orient='vertical', command=canvas.yview)
        canvas.configure(yscrollcommand=bar.set)
        canvas.pack(side='left', fill='both', expand=True)
        inner = ttk.Frame(canvas)
        item = canvas.create_window(0, 0, anchor='nw', window=inner)

        def update(_event=None):
            canvas.configure(scrollregion=canvas.bbox('all') or (0, 0, 0, 0))
            if inner.winfo_reqheight() > canvas.winfo_height() > 1:
                if not bar.winfo_ismapped():
                    bar.pack(side='right', fill='y')
            elif bar.winfo_ismapped():
                bar.pack_forget()
                canvas.yview_moveto(0)

        def width(event):
            canvas.itemconfigure(item, width=event.width)
            update()
        inner.bind('<Configure>', update)
        canvas.bind('<Configure>', width)
        self._tile_canvas, self._tile_bar = canvas, bar
        return inner

    def _wheel(self, widget):
        def scroll(event):
            if self._tile_bar.winfo_ismapped():
                step = -1 if (getattr(event, 'num', 0) == 4 or getattr(event, 'delta', 0) > 0) else 1
                self._tile_canvas.yview_scroll(step, 'units')
        for seq in ('<MouseWheel>', '<Button-4>', '<Button-5>'):
            widget.bind(seq, scroll, add='+')
        for child in widget.winfo_children():
            self._wheel(child)

    # ------------------------------------------------------------ actions
    def refresh(self):
        if self._closed:
            return
        try:
            self.findings = list(self._check() or [])
        except Exception as ex:
            logger.error(f'Setup check failed: {ex!r}', exc_info=True)
            self.findings = [setup_check.Finding(setup_check.LEVEL_ERROR, 'wz_apply_error', (repr(ex),))]
        for child in self.list.winfo_children():
            child.destroy()
        counts = {lvl: sum(1 for f in self.findings if f.level == lvl) for lvl in setup_check.LEVELS}
        if not self.findings:
            row = ttk.Frame(self.list)
            row.pack(fill='x', anchor='w', pady=4)
            self._icon(row, 'done', 28).pack(side='left', padx=(0, 10))
            ttk.Label(row, text=self._t('wz_sc_all_ok'), font=('TkDefaultFont', 11, 'bold')).pack(side='left')
            self.summary.configure(text='')
            return
        self.summary.configure(text=self._t('wz_sc_summary', counts[setup_check.LEVEL_ERROR],
                                            counts[setup_check.LEVEL_WARN], counts[setup_check.LEVEL_INFO]),
                               foreground=self._muted())
        for finding in self.findings:
            row = ttk.Frame(self.list)
            row.pack(fill='x', anchor='w', pady=3)
            self._icon(row, LEVEL_ICON.get(finding.level, 'info'), ROW_PIC).pack(side='left', anchor='n',
                                                                                   padx=(0, 8))
            if finding.fix:
                ttk.Button(row, text=self._t('wz_sc_fix_' + finding.fix),
                           command=lambda n=finding.fix: self.open(n)).pack(side='right', anchor='n', padx=(8, 4))
            ttk.Label(row, text=self._t(finding.text_key, *finding.args), wraplength=WIN_W - 260,
                      justify='left').pack(side='left', anchor='w', fill='x')
        self._bind_wheel(self._canvas)

    def _bind_wheel(self, widget):
        """ Mouse wheel over the list scrolls it (bound per widget, not bind_all: the main window stays as it is). """
        widget.bind('<MouseWheel>', lambda e: self._canvas.yview_scroll(-1 if e.delta > 0 else 1, 'units'))
        widget.bind('<Button-4>', lambda e: self._canvas.yview_scroll(-1, 'units'))
        widget.bind('<Button-5>', lambda e: self._canvas.yview_scroll(1, 'units'))
        for child in widget.winfo_children():
            self._bind_wheel(child)

    def open(self, name):
        if self._opener is None:
            return None
        try:
            return self._opener(name)
        except Exception as ex:
            logger.error(f'Setup center: open {name}: {ex!r}', exc_info=True)
            return None

    def _focus_in(self, event):
        if event.widget is self.win:
            self.refresh()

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


def open_setup_center(main_gui):
    """ main_gui: gui.guiMain.guiMain.PoPT_GUI_Main (main_win, toplevel_manager). Only one window at a time. """
    win = _OPEN.get('win')
    if win is not None and not win._closed:
        try:
            win.win.lift()
            win.win.focus_force()
            win.refresh()
        except Exception:
            pass
        return win

    def beacon_switch():
        from gui.wizard.beacon_app import beacon_switch as switch
        return switch(main_gui)

    try:
        win = SetupCenter(main_gui.main_win, lang=POPT_CFG.get_guiCFG_language(),
                          check=lambda: setup_check.check_popt_cfg(beacon_switch=beacon_switch()),
                          opener=lambda name: _open_assistant(main_gui, name),
                          on_close=lambda: _OPEN.pop('win', None))
    except Exception as ex:
        logger.error(f'Setup center: window failed: {ex!r}', exc_info=True)
        return None
    _OPEN['win'] = win
    return win
