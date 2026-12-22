"""Bindings whose Tcl command belongs to a widget (PRIO 28, GUI long-run).

tkinter's bind_class() and bind_all() register the Python callback as a Tcl command that is never deleted: not
when the binding is replaced, not when the widget is destroyed. The command keeps the callback alive, and with it
everything the callback references - usually the whole window. A window that binds that way on every open, or on
every mouse <Enter>, makes the process grow for as long as PoPT runs.

bind_class_owned() and bind_all_owned() bind the same Tcl script tkinter would bind, but the command is
registered once per widget and function (binding the same function again registers nothing new) and is deleted
by tkinter together with the widget. On the widget's <Destroy> the bindings that still call it are removed, so
no binding is left that calls a deleted command.

Pass a stable callable (a function or a bound method): a new lambda per call is a new command per call.

trace_owned(owner, var, mode, callback): Variable.trace_add whose trace goes with owner. tkinter deletes a
trace command only on trace_remove() or when the Variable object dies - but the command itself keeps the
callback, the callback its window, the window the variable: a cycle through Tcl that Python never collects.
Every window that traced its own variables stayed in memory after closing (routing window: 34 commands per
opening). On owner's <Destroy> its traces are removed, which breaks the cycle.
"""
import tkinter as tk

_KEY = '_popt_owned_bind'


def _state(widget) -> dict:
    st = widget.__dict__.get(_KEY)
    if st is None:
        st = {'cmds': {}, 'bound': set()}
        widget.__dict__[_KEY] = st
        widget.bind('<Destroy>', lambda event, w=widget: _on_destroy(event, w), add='+')
    return st


def owned_script(widget, fnc, add: bool = False) -> str:
    """The Tcl binding script for fnc (as tkinter builds it); its command is deleted with widget."""
    cmds = _state(widget)['cmds']
    name = cmds.get(fnc)
    if name is None:
        name = widget._register(fnc, widget._substitute, 1)
        cmds[fnc] = name
    return '%sif {"[%s %s]" == "break"} break\n' % ('+' if add else '', name, widget._subst_format_str)


def bind_class_owned(widget, class_tag: str, sequence: str, fnc, add: bool = False) -> str:
    """widget.bind_class(class_tag, sequence, fnc, add) without the command that outlives widget."""
    if not isinstance(widget, tk.Misc):         # test doubles: plain call
        widget.bind_class(class_tag, sequence, fnc, *(('+',) if add else ()))
        return class_tag
    widget.bind_class(class_tag, sequence, owned_script(widget, fnc, add))
    _state(widget)['bound'].add((class_tag, sequence))
    return class_tag


def bind_all_owned(widget, sequence: str, fnc, add: bool = False) -> None:
    """widget.bind_all(sequence, fnc, add) without a new command per call (callers that bind on <Enter>)."""
    if not isinstance(widget, tk.Misc):
        widget.bind_all(sequence, fnc, *(('+',) if add else ()))
        return
    bind_class_owned(widget, 'all', sequence, fnc, add)


def trace_owned(owner, var, mode, callback) -> str:
    """var.trace_add(mode, callback), removed again when owner (a widget) is destroyed"""
    cbname = var.trace_add(mode, callback)
    if isinstance(owner, tk.Misc):
        _state(owner).setdefault('traces', []).append((var, mode, cbname))
    return cbname


def _on_destroy(event, widget):
    if event.widget is not widget:      # <Destroy> of a child reaches a toplevel through its bindtags
        return
    st = widget.__dict__.get(_KEY) or {}
    for var, mode, cbname in st.pop('traces', ()):
        try:
            var.trace_remove(mode, cbname)
        except (tk.TclError, ValueError):
            pass                        # variable already gone (Tk going down)
    names = set(st.get('cmds', {}).values())
    for class_tag, sequence in st.get('bound', ()):
        try:
            script = widget.tk.call('bind', class_tag, sequence)
            if not any(n in script for n in names):
                continue                # bound again by someone else meanwhile: not ours any more
            rest = '\n'.join(line for line in script.split('\n') if line and not any(n in line for n in names))
            widget.tk.call('bind', class_tag, sequence, rest)
        except tk.TclError:
            pass                        # Tk already going down: nothing left to unbind
