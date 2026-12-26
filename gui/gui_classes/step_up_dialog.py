"""
Step-up of the remote GUI (Fern-GUI S4, doc/protokolle/fern_gui.md 4.5): the core refused a reveal with
StepUpRequired while gui.step_up is on - the admin enters the GUI password again. It goes to the core at once over
ui_access.core_step_up (DEV-Web's client.step_up_async), is cleared from the entry before that and kept nowhere,
never logged. Accepted (valid 10 minutes): the dialog closes and then() sends the refused request again as a new
one (O9). Refused: the dialog says so and stays; the login itself stays.
"""
import tkinter as tk
from tkinter import ttk, messagebox

from gui.guiMain import ui_access
from gui.gui_classes.secret_view import error_kind

WRAP = 360
# a wrong password counts in the login brake of the core (3 an hour, then Security locks the address; WEB>GUI-8):
# the dialog takes at most this many refused tries, then only Cancel is left
MAX_TRIES = 2


class StepUpDialog(tk.Toplevel):
    """ parent: the window of the refused reveal; owner: its owner for ui_access; then(): ask again """

    def __init__(self, parent, owner, then, tr):
        super().__init__(parent)
        self._owner, self._then, self._tr = owner, then, tr
        self._ticket = 0
        self._failed = 0
        self.title(tr('secret_step_up_title'))
        self.resizable(False, False)
        try:
            self.transient(parent.winfo_toplevel())
        except (tk.TclError, AttributeError):
            pass                        # no parent window to stay above
        page = ttk.Frame(self, padding=10)
        page.pack(fill=tk.BOTH, expand=True)
        ttk.Label(page, text=tr('secret_step_up'), wraplength=WRAP, justify=tk.LEFT).pack(anchor='w')
        row = ttk.Frame(page)
        row.pack(fill=tk.X, pady=(8, 0))
        ttk.Label(row, text=tr('secret_step_up_pw')).pack(side=tk.LEFT)
        self._pw = ttk.Entry(row, show='•', width=24)
        self._pw.pack(side=tk.LEFT, padx=(6, 0), fill=tk.X, expand=True)
        self._state = ttk.Label(page, text='', foreground='firebrick', wraplength=WRAP, justify=tk.LEFT)
        self._state.pack(anchor='w', pady=(6, 0))
        buttons = ttk.Frame(page)
        buttons.pack(fill=tk.X, pady=(8, 0))
        self._send = ttk.Button(buttons, text=tr('secret_step_up_send'), command=self.send)
        self._send.pack(side=tk.RIGHT)
        ttk.Button(buttons, text=tr('secret_cancel'), command=self.destroy).pack(side=tk.RIGHT, padx=(0, 6))
        self.bind('<Return>', lambda _e: self.send())
        self.bind('<Escape>', lambda _e: self.destroy())
        self._pw.focus_set()

    def send(self):
        if self._ticket or self._failed >= MAX_TRIES:
            return                      # one on its way, or no try left
        password = self._pw.get()
        self._pw.delete(0, tk.END)      # out of the widget before it leaves
        if not password:
            return
        self._send.state(['disabled'])
        self._ticket = ui_access.core_step_up(self._owner, password, self._done)
        password = None                 # noqa: F841  nothing keeps it here
        if not self._ticket:
            self._send.state(['!disabled'])
            self._state.configure(text=self._tr('secret_failed'))

    def _done(self, ok, error='', _valid_s=None):
        self._ticket = 0
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        if ok:
            self.destroy()
            if callable(self._then):
                self._then()
            return
        refused = error_kind(error) == 'refused'
        self._failed += 1 if refused else 0
        self._state.configure(text=self._tr('secret_step_up_failed' if refused else 'secret_failed'))
        if self._failed >= MAX_TRIES:
            self._pw.state(['disabled'])
            return                      # the send button stays off: only Cancel
        self._send.state(['!disabled'])
        self._pw.focus_set()


def reveal_refused(parent, owner, kind: str, retry, tr):
    """ what a window does with a refused reveal (MaskedValue.on_refused): the step-up dialog, or the reason """
    if kind == 'step_up':
        return StepUpDialog(parent, owner, retry, tr)
    messagebox.showwarning(title=tr('secret_show'), message=tr('secret_refused' if kind == 'refused'
                                                                else 'secret_failed'), parent=parent)
    return None


__all__ = ['StepUpDialog', 'reveal_refused']
