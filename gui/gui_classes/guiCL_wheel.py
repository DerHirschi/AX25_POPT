"""One way for the mouse wheel in all windows (user bug, KOORDINATION R38).

The innermost element under the pointer that scrolls gets the wheel; the frames around it do not.

Before, every scroll area bound the wheel with bind_all() on <Enter> and removed it with unbind_all() on
<Leave>: the last one entered won, an inner list's <Leave> took the outer page's wheel away, and over a label
in an inner list both moved (the list through its own bindings, the page through bind_all).

    install(widget)                 once per Tk root (done by register()); the ONLY bind_all for the wheel
    register(widget, scroll)        scroll(step) -> bool: step -1 up / 1 down; True = used it (this element
                                    scrolls), False = pass it on to the element around it (e.g. nothing to scroll)

Dispatch: from the widget under the pointer outwards, the first of these takes the wheel and the walk stops:
  - a registered element whose scroll() returns True,
  - an element that handles the wheel itself: a binding for the event on the widget or on one of its own bind
    tags (Text, Listbox, Treeview, Combobox, Spinbox, Scale and Scrollbar have class bindings in Tk; lists that
    bind the wheel on their canvas and labels count the same way).
Do not call bind_all()/unbind_all() for wheel events anywhere else (tests/test_gui_wheel_rule.py checks it).
"""
import tkinter as tk

WHEEL_SEQS = ('<MouseWheel>', '<Button-4>', '<Button-5>')
_FLAG = '_popt_wheel_installed'
_ATTR = '_popt_wheel_scroll'


def wheel_steps(event) -> int:
    """ -1 = up, 1 = down, 0 = nothing (Linux Button-4/5, Windows/macOS MouseWheel delta) """
    num = getattr(event, 'num', None)
    if num == 4:
        return -1
    if num == 5:
        return 1
    delta = getattr(event, 'delta', 0) or 0
    if delta > 0:
        return -1
    if delta < 0:
        return 1
    return 0


def register(widget, scroll):
    """ widget scrolls with the wheel through scroll(step) -> bool """
    setattr(widget, _ATTR, scroll)
    install(widget)


def unregister(widget):
    if hasattr(widget, _ATTR):
        delattr(widget, _ATTR)


def install(widget):
    """ once per Tk root: the wheel goes through dispatch() """
    try:
        root = widget._root()
    except AttributeError:
        return
    if getattr(root, _FLAG, False):
        return
    for seq in WHEEL_SEQS:
        try:
            root.bind_all(seq, _dispatch, add='+')
        except tk.TclError:
            pass                        # no such event on this platform
    setattr(root, _FLAG, True)


def _event_seq(event) -> str:
    num = getattr(event, 'num', None)
    if num in (4, 5):
        return f'<Button-{num}>'
    return '<MouseWheel>'


def handles_itself(widget, seq: str) -> bool:
    """ True when the widget itself, its class or one of its own bind tags binds this wheel event """
    try:
        top = str(widget.winfo_toplevel())
        tags = widget.bindtags()
    except tk.TclError:
        return False
    for tag in tags:
        if tag in ('all', top) and tag != str(widget):
            continue                    # the window's and the global bindings are not the element's own
        try:
            if widget.bind_class(tag, seq):
                return True
        except tk.TclError:
            continue
    return False


def target_of(event):
    """ the widget under the pointer (MouseWheel goes to the focus on some systems), else event.widget """
    widget = getattr(event, 'widget', None)
    try:
        if isinstance(widget, tk.Misc):
            under = widget.winfo_containing(event.x_root, event.y_root)
            if under is not None:
                return under
    except (tk.TclError, KeyError, TypeError):
        pass                            # pointer over a window Tk does not know (another application, a menu)
    return widget if isinstance(widget, tk.Misc) else None


def dispatch(event, seq: str = None):
    """ the wheel to the innermost element under the pointer that scrolls; 'break' when one took it """
    step = wheel_steps(event)
    widget = target_of(event)
    if not step or widget is None:
        return None
    seq = seq or _event_seq(event)
    while widget is not None:
        scroll = getattr(widget, _ATTR, None)
        if scroll is not None:
            try:
                used = scroll(step)
            except tk.TclError:
                used = True             # widget going away: swallow the event
            if used:
                return 'break'
        elif handles_itself(widget, seq):
            return 'break'              # its own binding already ran (widget and class tags come before 'all')
        if isinstance(widget, (tk.Tk, tk.Toplevel)):
            return None
        widget = getattr(widget, 'master', None)
    return None


def _dispatch(event):
    return dispatch(event)
