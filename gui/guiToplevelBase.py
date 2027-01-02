"""
    PoPT - common building blocks for toplevel windows

    set_popt_icon()   window icon with the platform fallback (favicon.ico -> popt.png)
    apply_theme_background()  tk root/Toplevel background in the colour of the ttk theme (GUI-64)
    theme_mpl_toolbar()       matplotlib toolbar (tk widgets) in the theme colours, icons recoloured
    theme_tk_widgets()        plain tk bars of older windows in the theme colours (GUI-66)
    theme_scrolled_text()     ScrolledText: frame in the theme colour, ttk scroll bar (GUI-66)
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


def set_popt_icon(win, default: bool = False):
    """ favicon.ico (Windows), fallback the cached logo (Linux/macOS). Never raises. PRIO 136: one helper for every
    window icon - gui/popt_logo.set_window_icon; default=True for a root (B30: its later windows get it too) """
    from gui.popt_logo import set_window_icon
    set_window_icon(win, default=default)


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
        _theme_listboxes(root, bg)
    except tk.TclError:
        return ''
    return bg


LIGHT_FIELD = '#ffffff'         # Tk's own list colours, for the themes that name no field colour (clam, alt, ...)
LIGHT_TEXT = '#000000'


def _theme_listboxes(root, bg: str) -> None:
    """ R83-1 C17 (Mac fit, TX lock window): ttk does not style tk.Listbox - it stayed white in a dark theme
        next to dark ttk fields. Every list made after this call gets the field colours of the theme (those of
        ttk.Entry) and no light border. Always all three options, so a theme chosen later in the same Tk (the
        first start wizard, the fit tests) leaves nothing of the one before. A list that chose its colours keeps
        them (GUI-64 _theme_tk) """
    style = ttk.Style(root)
    field = str(style.lookup('TEntry', 'fieldbackground') or '')
    text = str(style.lookup('TEntry', 'foreground') or style.lookup('TLabel', 'foreground') or '')
    if not field:
        field, text = LIGHT_FIELD, text or LIGHT_TEXT
    root.option_add('*Listbox.background', field)
    root.option_add('*Listbox.foreground', text or LIGHT_TEXT)
    root.option_add('*Listbox.highlightBackground', bg)


def _is_default(widget, option: str) -> bool:
    """True if the option still has Tk's default value (nobody chose a colour for it)."""
    try:
        cfg = widget.configure(option)
        return widget.winfo_rgb(str(cfg[4])) == widget.winfo_rgb(str(cfg[3]))
    except (tk.TclError, TypeError, IndexError, ValueError):
        return False


def _theme_one(widget, bg: str, fg: str) -> None:
    """Theme colours for one tk widget, only the options it has. A colour the window chose itself (e.g. a red
    status label) stays: only default colours are replaced (review R17)."""
    opts = widget.keys()
    colours = {}
    if _is_default(widget, 'background'):
        colours['background'] = bg
        for name in ('activebackground', 'highlightbackground', 'selectcolor'):
            if name in opts:
                colours[name] = bg
    if fg and 'foreground' in opts and _is_default(widget, 'foreground'):
        colours['foreground'] = fg
        if 'activeforeground' in opts:
            colours['activeforeground'] = fg
    if colours:
        widget.configure(**colours)


def _theme_fg(widget) -> str:
    return str(ttk.Style(widget).lookup('TLabel', 'foreground') or '')


def theme_mpl_toolbar(toolbar) -> None:
    """Matplotlib's NavigationToolbar2Tk is built from tk widgets: give them the theme colours (GUI-64) and let
    matplotlib recolour its icons for the new background. Never raises."""
    bg = theme_bg(toolbar)
    if not bg:
        return
    try:
        fg = _theme_fg(toolbar)
        toolbar.configure(background=bg)
        for child in toolbar.winfo_children():
            if child.winfo_class() == 'Frame' and not child.winfo_children():
                child.popt_separator = True     # matplotlib's spacer line keeps its own colour
                continue
            _theme_one(child, bg, fg)
            if hasattr(toolbar, '_set_image_for_button') and getattr(child, '_image_file', None):
                toolbar._set_image_for_button(child)
    except (tk.TclError, AttributeError, ValueError) as ex:
        logger.debug(f"theme_mpl_toolbar: {ex}")


THEMED_TK = ('Frame', 'Label', 'Button', 'Checkbutton', 'Radiobutton', 'Menubutton', 'Labelframe')


def theme_tk_widgets(container) -> None:
    """GUI-66: plain tk bars (frames with tk buttons, labels, check buttons, option menus) of older windows in the
    theme colours, the container and everything below it. Canvas, Text, Entry and ttk widgets stay as they are.
    Never raises."""
    bg = theme_bg(container)
    if not bg:
        return
    try:
        fg = _theme_fg(container)
    except tk.TclError:
        fg = ''

    def walk(w):
        try:
            if w.winfo_class() in THEMED_TK:
                _theme_one(w, bg, fg)
            for child in w.winfo_children():
                walk(child)
        except (tk.TclError, AttributeError, ValueError) as ex:
            logger.debug(f"theme_tk_widgets: {ex}")
    walk(container)


def theme_scrolled_text(text) -> None:
    """tkinter.scrolledtext.ScrolledText packs a tk.Frame and a tk.Scrollbar (light under awdark): frame in the
    theme colour, the scroll bar replaced by a ttk.Scrollbar. Never raises."""
    try:
        frame, old = text.frame, text.vbar
        bg = theme_bg(text)
        if bg:
            frame.configure(background=bg)
        bar = ttk.Scrollbar(frame, orient='vertical', command=text.yview)
        old.pack_forget()
        bar.pack(side='right', fill='y', before=text._w)     # str(ScrolledText) is the frame's path
        text.configure(yscrollcommand=bar.set)
        old.destroy()
        text.vbar = bar
    except (tk.TclError, AttributeError) as ex:
        logger.debug(f"theme_scrolled_text: {ex}")


def option_pixels(widget, option: str) -> int:
    """ A screen distance option (highlightthickness, borderwidth, pady, ...) in pixels.
    GUI-80: on older Tk (Debian 12, Pi OS) cget() returns a Tcl_Obj there, and int() of it raises a TypeError;
    winfo_pixels also takes '2p' / '0.5c'. Unreadable values count as 0. """
    try:
        value = widget.cget(option)
        return int(widget.winfo_pixels(str(value))) if str(value).strip() else 0
    except (tk.TclError, TypeError, ValueError):
        return 0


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
        ht = option_pixels(w, 'highlightthickness') if 'highlightthickness' in opts else 0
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
        self._gui_lang      = lambda: POPT_CFG.get_guiCFG_language()
        self._getTabStr     = lambda str_k: get_strTab(str_k, self._gui_lang())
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
