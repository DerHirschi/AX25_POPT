"""Full screen and menu bar on/off for the main window (DEV-GUI G6, question 11).

F11        : full screen on/off (hides the title bar as well)
Ctrl+F11   : menu bar on/off
Ctrl+Shift+M: menu bar on/off as well (GUI-32: Xfce's window manager takes Ctrl+F11 for workspace 11, Tk never
             sees it there)
Both are also in the menu "Settings" and are stored in gui_main_parm (gui_cfg_fullscreen, gui_cfg_menubar).
With the menu bar hidden, Ctrl+F11 or the right-click menus of input, QSO and monitor (GUI-31) bring it back;
all other keys keep working. Hiding it shows a hint once (notify, e.g. a system line in the monitor).
"""
import tkinter as tk

KEY_FULLSCREEN = '<F11>'
KEY_MENUBAR    = '<Control-F11>'
KEY_MENUBAR_2  = ('<Control-Key-M>', '<Control-Shift-Key-m>')   # Ctrl+Shift+M (with and without Caps Lock)
ACCEL_FULLSCREEN = 'F11'
ACCEL_MENUBAR    = 'Ctrl+Shift+M / Ctrl+F11'


class ViewMode:
    def __init__(self, main_win: tk.Tk, get_menubar, notify=None):
        self._win = main_win
        self._get_menubar = get_menubar         # the menu bar may be built after this object
        self._notify = notify                   # GUI-31: called once each time the menu bar gets hidden
        self._menubar_shown = True              # applied state (a menu checkbutton sets the var before us)
        self.fullscreen_var = tk.BooleanVar(main_win, value=False)
        self.menubar_var    = tk.BooleanVar(main_win, value=True)

    # ------------------------------------------------------------ keys
    def bind_keys(self):
        self._win.bind(KEY_FULLSCREEN, lambda _e: self.toggle_fullscreen())
        self._win.bind(KEY_MENUBAR,    lambda _e: self.toggle_menubar())
        for key in KEY_MENUBAR_2:
            self._win.bind(key, lambda _e: self.toggle_menubar())

    # ------------------------------------------------------------ actions
    def toggle_fullscreen(self):
        self.set_fullscreen(not self.fullscreen_var.get())
        return 'break'

    def toggle_menubar(self):
        self.set_menubar(not self.menubar_var.get())
        return 'break'

    def set_fullscreen(self, on: bool):
        on = bool(on)
        try:
            self._win.attributes('-fullscreen', on)
        except tk.TclError:
            on = False
        self.fullscreen_var.set(on)

    def set_menubar(self, on: bool):
        on = bool(on)
        menubar = self._get_menubar()
        if menubar is None:
            on = True
        try:
            self._win.config(menu=menubar if on else '')
        except tk.TclError:
            return
        self.menubar_var.set(on)
        was_shown, self._menubar_shown = self._menubar_shown, on
        if was_shown and not on and self._notify is not None:
            self._notify()

    def apply_menu_vars(self):
        """Menu checkbuttons changed the vars: apply them."""
        self.set_fullscreen(self.fullscreen_var.get())
        self.set_menubar(self.menubar_var.get())

    # ------------------------------------------------------------ config
    def load(self, gui_cfg: dict):
        self.set_fullscreen(bool(gui_cfg.get('gui_cfg_fullscreen', False)))
        self.set_menubar(bool(gui_cfg.get('gui_cfg_menubar', True)))

    def save(self, gui_cfg: dict):
        gui_cfg['gui_cfg_fullscreen'] = bool(self.fullscreen_var.get())
        gui_cfg['gui_cfg_menubar']    = bool(self.menubar_var.get())
