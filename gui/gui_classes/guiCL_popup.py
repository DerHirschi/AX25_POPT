"""One way to open a right-click menu (user report 2.127.58, Linux/Xfce: menus stayed open on a click beside them).

    popup_menu(menu, x_root, y_root) -> bool    False: the menu could not be posted (window closing)
    popup_menu(menu, x, y, once=True)           a menu built for this one click: destroyed when it closed

GUI-612 (Windows: 'No more menus can be allocated'): a handler that builds a new tk.Menu on every right click and
never destroys it keeps every one of them alive until its parent window goes - the main window's for the whole
session. once=True destroys it after it closed (Windows/macOS: tk_popup returned; X11: <Unmap>, after the chosen
entry ran - Tk unposts first, then invokes).

X11: tk_popup returns at once and leaves the menu posted with a global grab; that grab is how Tk notices a click
outside the menu and closes it (Escape works through the menu's focus). The old pattern
    try: menu.tk_popup(x, y)  finally: menu.grab_release()
took that grab away right after posting, so the menu stayed open until an entry was chosen.
Windows and macOS: tk_popup shows a native menu and returns when it is closed; grab_release afterwards stays as
before (nothing to release, harmless).
"""
import tkinter as tk

ONCE_DESTROY_MS = 500           # GUI-612: a one-click menu is destroyed this long after it closed


def is_x11(widget) -> bool:
    try:
        return widget.tk.call('tk', 'windowingsystem') == 'x11'
    except tk.TclError:
        return False


def popup_menu(menu, x_root: int, y_root: int, once: bool = False) -> bool:
    x11 = is_x11(menu)
    if once and x11:
        menu.bind('<Unmap>', lambda _e: _destroy_later(menu), add='+')
    try:
        menu.tk_popup(x_root, y_root)
    except tk.TclError:
        if once:
            _destroy_later(menu)
        return False
    finally:
        if not x11:
            try:
                menu.grab_release()
            except tk.TclError:
                pass                    # the menu is already gone (window closing)
    if once and not x11:
        _destroy_later(menu)            # tk_popup returned: the native menu is closed, its command has run
    return True


def _destroy_later(menu):
    """ GUI-612: the one-click menu goes a moment later - never from inside its own event; on Windows the chosen
    entry's command may come as a window message after tk_popup returned """
    def gone():
        try:
            menu.destroy()
        except tk.TclError:
            pass                        # already gone with its window
    try:
        menu.after(ONCE_DESTROY_MS, gone)
    except (tk.TclError, RuntimeError):
        gone()
