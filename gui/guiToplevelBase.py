"""
    PoPT - common building blocks for toplevel windows

    set_popt_icon()   window icon with the platform fallback (favicon.ico -> popt.png)
    apply_theme_background()  tk root/Toplevel background in the colour of the ttk theme (GUI-64)
    theme_mpl_toolbar()       matplotlib toolbar (tk widgets) in the theme colours, icons recoloured
    theme_mismatches()        tk containers of a window that do not match the theme (tests, smoke)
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
from tkinter import ttk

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


# tk (not ttk) widget classes that only fill space: they must carry the theme background, else they show as
# light borders between the ttk widgets in dark themes (awdark). Text/Entry/Listbox/Canvas have their own colours.
THEMED_CONTAINERS = ('Tk', 'Toplevel', 'Frame', 'Panedwindow', 'Labelframe')


def theme_bg(widget) -> str:
    """Background of the active ttk theme ('' if Tk cannot tell)."""
    try:
        return str(ttk.Style(widget).lookup('TFrame', 'background') or '')
    except tk.TclError:
        return ''


def apply_theme_background(root) -> str:
    """
    GUI-64: tk.Tk and every tk.Toplevel created after this call get the background of the ttk theme.
    ttk does not style tk.Toplevel; its default (#d9d9d9) showed as white borders between the ttk frames
    of the windows under awdark. Call once after theme_use(). Returns the colour ('' = unchanged).
    """
    bg = theme_bg(root)
    if not bg:
        return ''
    try:
        root.configure(background=bg)
        root.option_add('*Toplevel.background', bg)
    except tk.TclError:
        return ''
    return bg


def theme_mpl_toolbar(toolbar) -> None:
    """Matplotlib's NavigationToolbar2Tk is built from tk widgets: give them the theme colours (GUI-64) and let
    matplotlib recolour its icons for the new background. Never raises."""
    bg = theme_bg(toolbar)
    if not bg:
        return
    try:
        fg = str(ttk.Style(toolbar).lookup('TLabel', 'foreground') or '')
        toolbar.configure(background=bg)
        for child in toolbar.winfo_children():
            opts = child.keys()
            colours = {'background': bg}
            if fg and 'foreground' in opts:
                colours['foreground'] = fg
            if 'activebackground' in opts:
                colours['activebackground'] = bg
            if 'highlightbackground' in opts:
                colours['highlightbackground'] = bg
            if 'selectcolor' in opts:
                colours['selectcolor'] = bg
            if child.winfo_class() == 'Frame' and not child.winfo_children():
                child.popt_separator = True     # matplotlib's spacer line keeps its own colour
                continue
            child.configure(**colours)
            if hasattr(toolbar, '_set_image_for_button') and getattr(child, '_image_file', None):
                toolbar._set_image_for_button(child)
    except (tk.TclError, AttributeError, ValueError) as ex:
        logger.debug(f"theme_mpl_toolbar: {ex}")


def theme_mismatches(win) -> list:
    """
    tk containers in ``win`` (and below) whose background differs from the theme, and tk widgets with a
    focus highlight border that is not in the theme colour: ['<class> <path> bg=.. ht=..']. Empty = fine.
    """
    bg = theme_bg(win)
    if not bg:
        return []
    want = win.winfo_rgb(bg)
    found = []

    def same(colour) -> bool:
        try:
            return win.winfo_rgb(colour) == want
        except tk.TclError:
            return False

    def walk(w):
        cls = w.winfo_class()
        opts = w.keys()
        own = str(w.cget('background')) if cls in THEMED_CONTAINERS else ''
        ht = int(w.cget('highlightthickness') or 0) if 'highlightthickness' in opts else 0
        hl_bg = str(w.cget('highlightbackground')) if ht and 'highlightbackground' in opts else ''
        if getattr(w, 'popt_separator', False):
            return
        if (own and not same(own)) or (ht and cls in THEMED_CONTAINERS + ('Canvas',) and not same(hl_bg)):
            found.append(f'{cls} {w} bg={own or "-"} ht={ht}')
        for child in w.winfo_children():
            walk(child)
    walk(win)
    return found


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
