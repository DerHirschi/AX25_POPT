"""
Security window > Calls: the global mode for incoming connects of all ports (R43, SKIZZE_R43_EINGANGSMODUS).

One row on top of the calls tab: allow / ignore / reject, and the state as a sentence. The same setting as the menu
"Connections" and the icon of the main window (all through security.incoming_set). Colour is never the only signal:
the sentence says it.
"""
import tkinter as tk
from tkinter import ttk

from core.security.incoming import MODES, norm_mode
from gui.security.model import tr


def incoming_sentence(mode, s=tr) -> str:
    """ The state as a sentence for the bar, the allow list and the situation tab. """
    return s('sec_incoming_state_' + norm_mode(mode))


class IncomingModeBar(ttk.Frame):
    def __init__(self, master, win):
        super().__init__(master)
        self._win = win
        self._mode = tk.StringVar(self, value='')
        self._shown = ''
        ttk.Label(self, text=tr('sec_incoming_label')).pack(side=tk.LEFT, padx=(0, 8))
        for mode in MODES:
            ttk.Radiobutton(self, text=tr('sec_incoming_' + mode), variable=self._mode, value=mode,
                            command=self._set).pack(side=tk.LEFT, padx=(0, 8))
        self._state = ttk.Label(self, text='', justify=tk.LEFT)
        self._state.pack(side=tk.LEFT, padx=(8, 0))

    def update_snapshot(self, snap: dict):
        st = (snap or {}).get('status') or {}
        mode = st.get('incoming_mode')
        if mode is None:
            # R63 C: not known (no running system, an old snapshot) - no radio button set, never 'allow'
            self._shown = ''
            self._mode.set('')
            self._state.configure(text='? ' + tr('sec_allow_state_unknown'))
            return
        mode = norm_mode(mode)
        self._shown = mode
        self._mode.set(mode)
        self._state.configure(text=incoming_sentence(mode))

    def _set(self):
        mode = self._mode.get()
        if mode == self._shown or mode not in MODES:
            return

        def done(result, error):
            if error is not None:
                self._mode.set(self._shown)
                return
            errors = list((result or {}).get('errors') or [])
            if errors:
                self._mode.set(self._shown)
                self._win.set_status(tr('sec_incoming_failed').format(errors[0][1]), 'login')
                return
            self._win.set_status(tr('sec_incoming_done').format(tr('sec_incoming_' + mode)), 'ok')
        self._win.do('security.incoming_set', mode=mode, on_done=done)
