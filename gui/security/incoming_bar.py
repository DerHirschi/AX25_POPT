"""
Security window > Calls: the global mode for incoming connects of all ports (R43, SKIZZE_R43_EINGANGSMODUS).

One row on top of the calls tab: allow / ignore / reject, and the state as a sentence. The same setting as the menu
"Connections" and the icon of the main window (all through sec.set_incoming_mode). Colour is never the only signal:
the sentence says it.
"""
import tkinter as tk
from tkinter import ttk

from core.security.incoming import MODE_ALLOW, MODES, norm_mode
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
            sec = getattr(self._win, 'sec', None)
            try:
                mode = sec.incoming_mode() if sec is not None else MODE_ALLOW
            except Exception:
                mode = None
        mode = norm_mode(mode)
        self._shown = mode
        self._mode.set(mode)
        self._state.configure(text=incoming_sentence(mode))

    def _set(self):
        mode = self._mode.get()
        if mode == self._shown:
            return
        sec = getattr(self._win, 'sec', None)
        if sec is None or not hasattr(sec, 'set_incoming_mode'):
            self._mode.set(self._shown)
            return

        def done(result, error):
            if error is None and result:
                self._win.set_status(tr('sec_incoming_failed').format(result[0][1]), 'login')
        self._win.submit(sec.set_incoming_mode, mode, who='GUI', on_done=done,
                         done_text=tr('sec_incoming_done').format(tr('sec_incoming_' + mode)))
