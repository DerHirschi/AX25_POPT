"""Full screen and menu bar on/off for the main window (DEV-GUI G6, question 11).

F11        : full screen on/off (hides the title bar as well)
Ctrl+F11   : menu bar on/off
Ctrl+Shift+M: menu bar on/off as well (GUI-32: Xfce's window manager takes Ctrl+F11 for workspace 11, Tk never
             sees it there)
Both are also in the menu "Settings" and are stored in gui_main_parm (gui_cfg_fullscreen, gui_cfg_menubar).
With the menu bar hidden, Ctrl+F11 or the right-click menus of input, QSO and monitor (GUI-31) bring it back;
all other keys keep working. Hiding it shows a hint once (notify, e.g. a system line in the monitor).
User report 2.127.58 (Linux/Xfce): a menu bar set again only showed at the next change of the window geometry.
On X11 showing it now nudges the window height by one pixel and back (_relayout).
"""
import tkinter as tk

from cfg.logger_config import logger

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
        except tk.TclError as ex:
            logger.warning(f'View mode: menu bar {"on" if on else "off"} failed: {ex}')
            self.menubar_var.set(self._menubar_shown)       # a menu checkbutton flipped it already
            return
        self.menubar_var.set(on)
        was_shown, self._menubar_shown = self._menubar_shown, on
        if was_shown and not on and self._notify is not None:
            self._notify()
        if on and not was_shown:
            self._relayout()

    def _relayout(self):
        """User report 2.127.58: under Xfce Tk only lays out a menu bar set again when the window geometry changes.
        Nudge the height by one pixel and back (size only, the window does not move). Not in full screen or
        maximized (that would leave those states), not on Windows/macOS (not needed there)."""
        win = self._win
        try:
            if win.tk.call('tk', 'windowingsystem') != 'x11' or self.fullscreen_var.get():
                return
            if win.wm_state() == 'zoomed' or str(win.attributes('-zoomed')) in ('1', 'true'):
                return
            win.update_idletasks()
            width, height = win.winfo_width(), win.winfo_height()
            if width < 2 or height < 2:
                return                                  # not mapped yet: the first layout does it
            win.geometry(f'{width}x{height + 1}')
            win.after(30, lambda: self._restore_size(width, height))
        except tk.TclError as ex:
            logger.warning(f'View mode: menu bar layout: {ex}')

    def _restore_size(self, width: int, height: int):
        try:
            self._win.geometry(f'{width}x{height}')
        except tk.TclError:
            pass                                        # window closed meanwhile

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
