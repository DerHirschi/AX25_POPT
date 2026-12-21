"""Right-click menu for objects: a box or node on a canvas, or a whole widget (PRIO 67 stage 1).

    menu = ObjectMenu(widget, items_of, tr, tag=None, keys=False, bind=True)
        items_of(target) -> entries (gui/gui_classes/row_menu_model.object_lines):
            ('action', key, callback()[, enabled]), ('copy', key, text), ('sep',),
            ('cascade', key, [entries]), ('check', key, variable, callback()[, accelerator])
        target: the canvas item under the mouse (tag given) or None (whole widget)
        tag:  canvas tag whose items open the menu (Canvas.tag_bind); without it the whole widget
        keys: the menu key and Shift+F10 open the menu for the whole widget too (not where the window binds
              Shift+F10 itself)
        bind: False = no mouse bindings, the owner calls popup() from a handler of its own    menu.popup(target, x_root, y_root)      open it from code (e.g. a canvas handler of its own)

One place for Button-3 (macOS: Button-2 and Ctrl+click), tk_popup and grab_release; empty entries greyed out,
doubled separators dropped - the same form as the table menus. Rules (N5): the menu copies, opens, filters or
shows; it does not send, disconnect or delete (existing menus keep what they had).
"""
import tkinter as tk

from gui.gui_classes.guiCL_row_menu import mouse_buttons, MENU_KEYS, SHIFT_F10
from gui.gui_classes.row_menu_model import object_lines


class ObjectMenu:
    def __init__(self, widget, items_of, tr, tag=None, keys=False, bind=True):
        self._widget = widget
        self._items_of = items_of
        self._tr = tr
        self._menu = tk.Menu(widget, tearoff=0)
        self.is_menu_active = False
        for seq in mouse_buttons(widget) if bind else ():
            if tag is None:
                widget.bind(seq, self._on_mouse, add='+')
            else:
                widget.tag_bind(tag, seq, self._on_mouse, add='+')
        if keys and tag is None:
            for seq in (SHIFT_F10,) + MENU_KEYS:
                try:
                    widget.bind(seq, self._on_key, add='+')
                except tk.TclError:
                    pass                # key name not known on this platform

    # ------------------------------------------------------------------ build
    def lines(self, target=None):
        return object_lines(self._items_of(target), self._tr)

    def _fill(self, menu, lines):
        for kind, label, enabled, payload in lines:
            if kind == 'sep':
                menu.add_separator()
                continue
            state = tk.NORMAL if enabled else tk.DISABLED
            if kind == 'cascade':
                sub = tk.Menu(menu, tearoff=0)
                self._fill(sub, payload)
                menu.add_cascade(label=label, menu=sub, state=state)
            elif kind == 'check':
                variable, callback, accel = payload
                menu.add_checkbutton(label=label, variable=variable, accelerator=accel,
                                     command=lambda c=callback: self._run(c))
            elif kind == 'copy':
                menu.add_command(label=label, state=state, command=lambda t=payload: self.copy(t))
            else:
                menu.add_command(label=label, state=state, command=lambda c=payload: self._run(c))

    def build(self, target=None):
        menu = self._menu
        for index in range(menu.index(tk.END) + 1 if menu.index(tk.END) is not None else 0):
            if menu.type(index) == 'cascade':
                menu.nametowidget(menu.entrycget(index, 'menu')).destroy()
        menu.delete(0, tk.END)
        self._fill(menu, self.lines(target))
        return menu

    # ------------------------------------------------------------------ run
    def copy(self, text: str):
        self._widget.clipboard_clear()
        self._widget.clipboard_append(text)
        self.is_menu_active = False

    def _run(self, callback):
        self.is_menu_active = False
        callback()

    def popup(self, target, x_root: int, y_root: int):
        menu = self.build(target)
        if menu.index(tk.END) is None:
            return None                 # nothing to show for this object
        self.is_menu_active = True
        try:
            menu.tk_popup(x_root, y_root)
        except tk.TclError:
            self.is_menu_active = False
        finally:
            try:
                menu.grab_release()
            except tk.TclError:
                pass                    # the menu is already gone (window closing)
        return 'break'

    def _on_mouse(self, event):
        target = None
        if isinstance(self._widget, tk.Canvas):
            items = self._widget.find_withtag('current')
            target = items[0] if items else None
        return self.popup(target, event.x_root, event.y_root)

    def _on_key(self, event):
        widget = self._widget
        if event.keysym == 'F10':
            try:
                if widget.winfo_toplevel().bind(SHIFT_F10):
                    return None         # the window's own Shift+F10
            except tk.TclError:
                return None
        return self.popup(None, widget.winfo_rootx() + 20, widget.winfo_rooty() + 20)
