"""
Step-up of the remote GUI (Fern-GUI S4, doc/protokolle/fern_gui.md 4.5): the core refused a reveal with
StepUpRequired while gui.step_up is on - the admin enters the GUI password again. It goes to the core at once over
ui_access.core_step_up (DEV-Web's client.step_up_async), is cleared from the entry before that and kept nowhere,
never logged. Accepted (valid 10 minutes): the dialog closes and then() sends the refused request again as a new
one (O9). Refused: the dialog says so and stays; the login itself stays.

core_only (KOORDINATION>GUI-215): commands too (passwords, accounts, rights openings, security lists, cfg.set of an
endpoint or a secret) are refused with StepUpRequired. ui_access catches that for every command and query path and
calls ask(owner, retry, cancel): one dialog for all requests refused meanwhile; accepted - each is sent again,
closed without - each gets its refusal (cancel), so a done is still called exactly once.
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

    def __init__(self, parent, owner, then, tr, cancel=None):
        super().__init__(parent)
        self._owner, self._tr = owner, tr
        self._waiting = []              # [(then, cancel)]: the requests refused meanwhile, in order
        self.add(then, cancel)
        self._accepted = False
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
        self.bind('<Destroy>', self._gone, add='+')
        self._pw.focus_set()

    def add(self, then, cancel=None):
        """ one more refused request: sent again once accepted, cancel() when the dialog closes without """
        self._waiting.append((then, cancel))

    def _gone(self, event=None):
        if event is not None and event.widget is not self:
            return
        global _OPEN
        if _OPEN is self:
            _OPEN = None
        waiting, self._waiting = self._waiting, []
        for then, cancel in waiting:
            fnc = then if self._accepted else cancel
            if callable(fnc):
                try:
                    fnc()
                except Exception as ex:     # noqa: BLE001 - one request must not stop the others
                    from cfg.logger_config import logger
                    logger.error(f'Step-up: a request after the dialog failed: {type(ex).__name__}', exc_info=True)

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

    def _forget_refusals(self):
        client = ui_access.client_of(self._owner)
        if client is not None:
            ui_access.forget_step_up_refusals(client)

    def _done(self, ok, error='', _valid_s=None):
        self._ticket = 0
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        if ok:
            self._accepted = True
            self._forget_refusals()     # Audit 122 D: queries refused for step-up may be asked again
            self.destroy()              # _gone sends every waiting request again
            return
        # only the listener's refusal ('Refused: step-up failed', the class in front) counts as a try: no
        # connection, a limit or another error is no wrong password (R72 hunt)
        refused = error_kind(error) == 'refused' and str(error or '').startswith('Refused')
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
        ask(owner, retry, parent=parent)         # one dialog for every request refused meanwhile
        return _OPEN
    messagebox.showwarning(title=tr('secret_show'), message=tr('secret_refused' if kind == 'refused'
                                                                else 'secret_failed'), parent=parent)
    return None


_OPEN = None                            # the one step-up dialog open now (several refusals: one dialog)


def _tk_parent(owner):
    """ a widget to show the dialog on: the owner itself, else its main window (the object holding the client, or
        its main_win: guiMain is no widget itself); None without Tk """
    main = ui_access.main_of(owner)
    for obj in (owner, main, getattr(main, 'main_win', None)):
        if isinstance(obj, tk.Misc):
            try:
                if obj.winfo_exists():
                    return obj
            except tk.TclError:
                continue
    return None


def _tr(key: str) -> str:
    from cfg.popt_config import POPT_CFG     # the GUI's own language (a GUI area)
    from fnc.str_fnc import get_strTab
    return get_strTab(key, POPT_CFG.get_guiCFG_language())


def ask(owner, retry, cancel=None, parent=None) -> bool:
    """ ui_access's step-up handler: the dialog (or the one open) for a refused request; False without a window to
        show it on (the caller reports the refusal as before) """
    global _OPEN
    if _OPEN is not None:
        try:
            if _OPEN.winfo_exists():
                _OPEN.add(retry, cancel)
                return True
        except tk.TclError:
            pass                        # it went meanwhile: a new one
        _OPEN = None
    parent = parent if isinstance(parent, tk.Misc) else _tk_parent(owner)
    if parent is None:
        return False
    _OPEN = StepUpDialog(parent, owner, retry, _tr, cancel)
    return True


__all__ = ['StepUpDialog', 'reveal_refused', 'ask']
