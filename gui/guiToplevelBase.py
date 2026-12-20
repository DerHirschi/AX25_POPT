"""
    PoPT - common building blocks for toplevel windows

    set_popt_icon()   window icon with the platform fallback (favicon.ico -> popt.png)
    close_toplevel()  close a window through whatever close method it offers
    PoPTToplevel      optional base class for new/simple windows: title, size and
                      position relative to the main window, icon, close handler,
                      (de)registration in the ToplevelManager.

    Thread rule (applies to every window): widgets may only be touched in the Tk
    mainloop. Background threads hand data over through the GUI tasker of the main
    window (PoPT_GUI_Main._GuiTasker.add_tasker_q / the *_task methods) or
    ``main_win.after(0, ...)``; they never call widget methods directly.

    Close API: new windows offer ``destroy_win()``. Older windows use other names;
    they get ``destroy_win`` as an alias (never rename), see CLOSE_METHODS.
"""
import tkinter as tk

from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab

# Close methods found in PoPT windows, in order of preference.
# '_on_close' is left out on purpose: in some windows it only hides the window.
CLOSE_METHODS = ('destroy_win', '_destroy_win', 'close', '_close')


def set_popt_icon(win):
    """ favicon.ico (Windows), fallback popt.png (Linux/macOS). Never raises. """
    try:
        win.iconbitmap("favicon.ico")
    except tk.TclError:
        try:
            win.iconphoto(False, tk.PhotoImage(file='popt.png'))
        except Exception as ex:
            logger.warning(f"Window icon: {ex}")


def close_toplevel(win):
    """
    Close ``win`` with the first close method it offers (CLOSE_METHODS).
    Returns the name of the method used, '' if the window has none (or is None).
    """
    if win is None:
        return ''
    for name in CLOSE_METHODS:
        method = getattr(win, name, None)
        if callable(method):
            method()
            return name
    return ''


class PoPTToplevel(tk.Toplevel):
    """
    Base class for toplevel windows (composition over deep hierarchies: it only does
    the boilerplate every window repeats; content is built by the subclass).

        class MyWin(PoPTToplevel):
            def __init__(self, root_win):
                super().__init__(root_win, title='My window', size=(600, 400),
                                 manager_attr='my_win')
                ... build widgets ...

    :param root_win: PoPT_GUI_Main
    :param manager_attr: attribute name in root_win.toplevel_manager that holds the
                         open instance; set on open, reset to None on close.
    """
    def __init__(self, root_win, title: str = '', size: tuple = None, offset: tuple = (50, 50),
                 resizable: tuple = (True, True), manager_attr: str = ''):
        super().__init__(master=root_win.main_win)
        self._root_win      = root_win
        self._manager_attr  = manager_attr
        self._getTabStr     = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        self.style          = getattr(root_win, 'style', None)
        if title:
            self.title(title)
        if size:
            self.win_width, self.win_height = size
            self.geometry(f"{self.win_width}x{self.win_height}+"
                          f"{root_win.main_win.winfo_x() + offset[0]}+"
                          f"{root_win.main_win.winfo_y() + offset[1]}")
        self.resizable(*resizable)
        self.protocol("WM_DELETE_WINDOW", self.destroy_win)
        set_popt_icon(self)
        manager = getattr(root_win, 'toplevel_manager', None)
        if manager_attr and manager is not None:
            setattr(manager, manager_attr, self)
        tk.Toplevel.lift(self)      # not self.lift(): subclasses may override it (MH) and are not built yet

    def destroy_win(self):
        """ Close handler; subclasses extend it (call super().destroy_win()). """
        manager = getattr(self._root_win, 'toplevel_manager', None)
        if self._manager_attr and manager is not None and getattr(manager, self._manager_attr, None) is self:
            setattr(manager, self._manager_attr, None)
        self.destroy()
