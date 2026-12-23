"""Input dialog in the look of the active ttk theme (user 23.12., KOORDINATION>GUI-2-40): replaces Tk's standard
input boxes (white field and grey buttons in a dark theme, the text cut off, frame and spacing of their own).

    ask_string(title, prompt, parent=None, initialvalue='', show='', maxlen=None) -> str | None
    ask_integer(title, prompt, parent=None, initialvalue=None, minvalue=None, maxvalue=None) -> int | None

The same calls and answers as tkinter's askstring / askinteger: None for Cancel, Escape or closing the window; the
string comes as typed (not stripped). Title, the prompt wrapping at PROMPT_WRAP px, an entry, a line for the
reason of a wrong input, OK and Cancel; Return = OK, Escape = Cancel. A wrong input keeps the dialog open: an
integer that is none or out of minvalue..maxvalue, a string longer than maxlen. Modal to its parent window.
"""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab

PROMPT_WRAP = 360       # px: the prompt wraps instead of being cut off
ENTRY_WIDTH = 34        # chars


def _tr(key: str) -> str:
    return get_strTab(key, POPT_CFG.get_guiCFG_language())


def _theme_colors(widget) -> tuple:
    """(background, error colour) of the active ttk theme"""
    style = ttk.Style(widget)
    try:
        background = style.lookup('TFrame', 'background') or widget.winfo_toplevel().cget('background')
    except tk.TclError:
        background = ''
    error = '#e04040'
    try:
        red, green, blue = widget.winfo_rgb(background) if background else (65535, 65535, 65535)
        if (0.299 * red + 0.587 * green + 0.114 * blue) / 65535 < 0.5:
            error = '#ff7070'               # dark theme: a lighter red stays readable
    except tk.TclError:
        pass
    return background, error


def check_integer(text, minvalue=None, maxvalue=None) -> tuple:
    """(int or None, error key or '' and its format arguments) - Tk-free"""
    try:
        value = int(str(text).strip())
    except (TypeError, ValueError):
        return None, ('dlg_ask_int', {})
    if minvalue is not None and maxvalue is not None and not minvalue <= value <= maxvalue:
        return None, ('dlg_ask_range', dict(low=minvalue, high=maxvalue))
    if minvalue is not None and value < minvalue:
        return None, ('dlg_ask_min', dict(low=minvalue))
    if maxvalue is not None and value > maxvalue:
        return None, ('dlg_ask_max', dict(high=maxvalue))
    return value, ('', {})


def check_string(text, maxlen=None) -> tuple:
    """(str or None, error key or '' and its format arguments) - Tk-free"""
    text = '' if text is None else str(text)
    if maxlen is not None and len(text) > int(maxlen):
        return None, ('dlg_ask_maxlen', dict(n=int(maxlen)))
    return text, ('', {})


class AskDialog(tk.Toplevel):
    """the dialog; show() waits and returns the answer (None = cancelled). Tests call _ok() / _cancel()."""

    def __init__(self, parent, title: str, prompt: str, kind: str = 'string', initialvalue=None, show: str = '',
                 maxlen=None, minvalue=None, maxvalue=None):
        master = parent.winfo_toplevel() if parent is not None else tk._default_root
        super().__init__(master)
        self.withdraw()
        self.result = None
        self._kind = kind
        self._limits = dict(maxlen=maxlen) if kind == 'string' else dict(minvalue=minvalue, maxvalue=maxvalue)
        background, error = _theme_colors(self)
        if background:
            self.configure(background=background)
        self.title(str(title or ''))
        self.resizable(False, False)
        try:
            self.transient(master)
        except tk.TclError:
            pass
        body = ttk.Frame(self, padding=(14, 12, 14, 10))
        body.pack(fill='both', expand=True)
        self.prompt = ttk.Label(body, text=str(prompt or ''), wraplength=PROMPT_WRAP, justify='left')
        self.prompt.pack(anchor='w', fill='x')
        self.var = tk.StringVar(self, value='' if initialvalue is None else str(initialvalue))
        self.entry = ttk.Entry(body, textvariable=self.var, width=ENTRY_WIDTH, show=show or '')
        self.entry.pack(anchor='w', fill='x', pady=(8, 0))
        self.error = ttk.Label(body, text='', foreground=error, wraplength=PROMPT_WRAP, justify='left')
        self.error.pack(anchor='w', fill='x', pady=(4, 0))
        buttons = ttk.Frame(body)
        buttons.pack(anchor='e', pady=(6, 0))
        self.ok_btn = ttk.Button(buttons, text=_tr('OK'), command=self._ok, default='active')
        self.ok_btn.pack(side='left', padx=(0, 6))
        self.cancel_btn = ttk.Button(buttons, text=_tr('cancel'), command=self._cancel)
        self.cancel_btn.pack(side='left')
        self.bind('<Return>', lambda _e: self._ok())
        self.bind('<KP_Enter>', lambda _e: self._ok())
        self.bind('<Escape>', lambda _e: self._cancel())
        self.protocol('WM_DELETE_WINDOW', self._cancel)
        self._place(master)

    def _place(self, master):
        """centred over the parent window, inside the screen"""
        self.update_idletasks()
        width, height = self.winfo_reqwidth(), self.winfo_reqheight()
        try:
            x = master.winfo_rootx() + (master.winfo_width() - width) // 2
            y = master.winfo_rooty() + (master.winfo_height() - height) // 3
        except tk.TclError:
            x = y = 100
        x = max(0, min(x, self.winfo_screenwidth() - width))
        y = max(0, min(y, self.winfo_screenheight() - height))
        self.geometry(f'+{x}+{y}')

    def _ok(self):
        if self._kind == 'integer':
            value, (key, args) = check_integer(self.var.get(), **self._limits)
        else:
            value, (key, args) = check_string(self.var.get(), **self._limits)
        if key:
            self.error.configure(text=_tr(key).format(**args))
            self.entry.focus_set()
            self.entry.select_range(0, 'end')
            try:
                self.bell()
            except tk.TclError:
                pass
            return
        self.result = value
        self.destroy()

    def _cancel(self):
        self.result = None
        self.destroy()

    def show(self):
        self.deiconify()
        self.entry.focus_set()
        self.entry.select_range(0, 'end')
        self.entry.icursor('end')
        try:
            self.wait_visibility()
            self.grab_set()
        except tk.TclError:
            pass                    # another window holds the grab: the dialog stays usable without it
        self.wait_window(self)
        return self.result


def ask_string(title, prompt, parent=None, initialvalue='', show='', maxlen=None):
    return AskDialog(parent, title, prompt, 'string', initialvalue=initialvalue, show=show, maxlen=maxlen).show()


def ask_integer(title, prompt, parent=None, initialvalue=None, minvalue=None, maxvalue=None):
    return AskDialog(parent, title, prompt, 'integer', initialvalue=initialvalue, minvalue=minvalue,
                     maxvalue=maxvalue).show()
