"""
R73 (user, before the release): the cursor of the main window goes back into the input field of the QSO channel
(the "Vorschreibfenster") - with its own position, nothing typed lost:

    back to the main window     focus came from another window (a toplevel closed or left, the main window mapped
                                again) and landed on the QSO / monitor text, a button, the window itself ... - an
                                editable field of the main window the user was in (an entry of a side panel, the
                                monitor filter) keeps it
    a toplevel destroyed        focus nowhere or in the main window afterwards (some window managers give none)
    after copy / cut            Ctrl+C, Ctrl+X, the right-click menus of QSO, monitor and input
    after a channel switch      the channel buttons, F1..F12, the monitor switch

Never: while another window has the focus (the user types there), and not for a selection alone (it stays in its
text, to be copied). Focus only (Text.focus_set): the insert mark stays where it was (as the beacon cursor fix,
gui/gui_classes/guiCL_text_keep). Everything after_idle: menus and the window manager have settled first.
"""
import tkinter as tk
from tkinter import ttk


def _editable(widget) -> bool:
    try:
        return str(widget.cget('state')) not in ('disabled', 'readonly')
    except (tk.TclError, AttributeError):
        return False


def _top(widget):
    try:
        return widget.winfo_toplevel()
    except (tk.TclError, AttributeError):
        return None


class InputFocus:

    def __init__(self, main_win, inp_txt, views=()):
        self._main = main_win
        self._inp = inp_txt
        self._views = tuple(v for v in views if v is not None)
        self._outside = False           # the focus is in another window or outside the program
        self._pending = False
        self._last = None               # the last widget of the main window that had the focus
        main_win.bind('<FocusIn>', self._focus_in, add='+')
        main_win.bind('<FocusOut>', self._focus_out, add='+')
        main_win.bind_class('Toplevel', '<Destroy>', self._toplevel_gone, add='+')

    # ------------------------------------------------------------------ the rule
    def _in_main(self, widget) -> bool:
        return widget is not None and _top(widget) is self._main

    def keeps(self, widget) -> bool:
        """ the widget of the main window keeps the focus: the input itself, or an editable field that is not the
            QSO / monitor view """
        if widget is self._inp:
            return True
        return widget not in self._views and widget is not self._main and _editable(widget) and \
            isinstance(widget, (tk.Entry, tk.Text, tk.Spinbox, ttk.Entry))

    def back(self):
        """ the focus to the input, at once - unless another window has it """
        self._pending = False
        try:
            if not self._inp.winfo_exists():
                return
            now = self._main.focus_get()
        except (tk.TclError, KeyError):        # KeyError: focus_get on a menu's clone of the tk
            now = None
        if now is not None and not self._in_main(now):
            return                              # the user is in another window
        if now is self._main:                   # some window managers: on the window itself, not its last widget
            last = self._last
            if last is not None and last is not self._main and self.keeps(last):
                now = last
                try:
                    last.focus_set()            # the field the user was in
                except tk.TclError:
                    pass
        if now is not None and self.keeps(now):
            return                              # the input already, or a field of the main window the user is in
        try:
            self._inp.focus_set()
            self._inp.see(tk.INSERT)
        except tk.TclError:
            pass

    def soon(self):
        if self._pending:
            return
        self._pending = True
        try:
            self._main.after_idle(self.back)
        except tk.TclError:
            self._pending = False

    # ------------------------------------------------------------------ events
    def after_copy(self):
        """ copied or cut (keys or menu): back to the input """
        self.soon()

    def _focus_out(self, _event=None):
        def check():
            try:
                now = self._main.focus_get()
            except (tk.TclError, KeyError):
                now = None
            if now is None or not self._in_main(now):
                self._outside = True
        try:
            self._main.after_idle(check)
        except tk.TclError:
            pass

    def _focus_in(self, event=None):
        widget = getattr(event, 'widget', None)
        if widget is not None and widget is not self._main and self._in_main(widget):
            self._last = widget
        if not self._outside:
            return                              # a move inside the main window: the user's own choice
        self._outside = False
        self.soon()                             # back() looks at where Tk put the focus

    def _toplevel_gone(self, event):
        widget = getattr(event, 'widget', None)
        if widget is None or not isinstance(widget, tk.Toplevel):
            return                              # the children of a toplevel get its <Destroy> too
        try:
            if widget.wm_overrideredirect():
                return                          # a tooltip or popup: never a window the user was in
        except tk.TclError:
            pass
        self._outside = True                    # the next FocusIn of the main window comes back from it

        def check():
            try:
                now = self._main.focus_get()
            except (tk.TclError, KeyError):
                now = None
            if now is None or (self._in_main(now) and not self.keeps(now)):
                self.soon()
        try:
            self._main.after_idle(check)
        except tk.TclError:
            pass
