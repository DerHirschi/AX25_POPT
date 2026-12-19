"""Full screen and menu bar on/off for the main window (DEV-GUI G6, question 11).

F11        : full screen on/off (hides the title bar as well)
Ctrl+F11   : menu bar on/off
Both are also in the menu "Settings" and are stored in gui_main_parm (gui_cfg_fullscreen, gui_cfg_menubar).
With the menu bar hidden, Ctrl+F11 brings it back; all other keys keep working.
"""
import tkinter as tk

KEY_FULLSCREEN = '<F11>'
KEY_MENUBAR    = '<Control-F11>'
ACCEL_FULLSCREEN = 'F11'
ACCEL_MENUBAR    = 'Ctrl+F11'


class ViewMode:
    def __init__(self, main_win: tk.Tk, get_menubar):
        self._win = main_win
        self._get_menubar = get_menubar         # the menu bar may be built after this object
        self.fullscreen_var = tk.BooleanVar(main_win, value=False)
        self.menubar_var    = tk.BooleanVar(main_win, value=True)

    # ------------------------------------------------------------ keys
    def bind_keys(self):
        self._win.bind(KEY_FULLSCREEN, lambda _e: self.toggle_fullscreen())
        self._win.bind(KEY_MENUBAR,    lambda _e: self.toggle_menubar())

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
