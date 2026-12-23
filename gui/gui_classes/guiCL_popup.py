"""One way to open a right-click menu (user report 2.127.58, Linux/Xfce: menus stayed open on a click beside them).

    popup_menu(menu, x_root, y_root) -> bool    False: the menu could not be posted (window closing)

X11: tk_popup returns at once and leaves the menu posted with a global grab; that grab is how Tk notices a click
outside the menu and closes it (Escape works through the menu's focus). The old pattern
    try: menu.tk_popup(x, y)  finally: menu.grab_release()
took that grab away right after posting, so the menu stayed open until an entry was chosen.
Windows and macOS: tk_popup shows a native menu and returns when it is closed; grab_release afterwards stays as
before (nothing to release, harmless).
"""
import tkinter as tk


def is_x11(widget) -> bool:
    try:
        return widget.tk.call('tk', 'windowingsystem') == 'x11'
    except tk.TclError:
        return False


def popup_menu(menu, x_root: int, y_root: int) -> bool:
    x11 = is_x11(menu)
    try:
        menu.tk_popup(x_root, y_root)
    except tk.TclError:
        return False
    finally:
        if not x11:
            try:
                menu.grab_release()
            except tk.TclError:
                pass                    # the menu is already gone (window closing)
    return True
