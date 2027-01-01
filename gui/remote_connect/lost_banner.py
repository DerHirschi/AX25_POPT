"""
KOORDINATION>GUI-2-176 (R83, user): the band at the top of the remote GUI's main window while its login is gone -
'Connection to the core lost (why, hh:mm) - the figures shown are older' and the button 'Reconnect ...' (the
password dialog on the same client, gui/remote_connect/remote_link.RemoteLink.reconnect). Shown only while lost,
packed above everything else of the main window; it wraps instead of growing wider (1280 x 720).
"""
import tkinter as tk
from tkinter import ttk
from gui.gui_classes.guiCL_wrap import set_wrap

WRAP = 900


class LostBanner:
    def __init__(self, parent, tr, on_reconnect, before=None):
        """ parent: the main window (tk.Tk / Toplevel); before: the widget the band goes above (its main pane) """
        self._parent, self._tr, self._before = parent, tr, before
        self._on_reconnect = on_reconnect
        self.frame = ttk.Frame(parent, padding=(8, 4))
        # the button first: it keeps its full text, the sentence wraps in the width left over
        self.button = ttk.Button(self.frame, text=tr('rcon_reconnect'), command=self._clicked)
        self.button.pack(side=tk.RIGHT, padx=(8, 0))
        self.label = ttk.Label(self.frame, text='', wraplength=WRAP, justify=tk.LEFT, font='TkHeadingFont')
        self.label.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.frame.bind('<Configure>', self._wrap, add='+')
        self.text = ''

    def _wrap(self, _event=None):
        """ the sentence's line length: what the window leaves beside the button (never wider than WRAP) """
        try:
            width = self.frame.winfo_width()
            free = width - self.button.winfo_reqwidth() - 32
            if free > 100:
                set_wrap(self.label, min(WRAP, free), width)      # GUI-2-200: never swings
        except tk.TclError:
            pass                        # the window is closing

    @property
    def shown(self) -> bool:
        try:
            return bool(self.frame.winfo_manager())
        except tk.TclError:
            return False

    def show(self, why: str, since: str, asks_password: bool = True):
        """ why: the text of why the login ended; since: 'hh:mm'; asks_password False (a new certificate): the
            button opens a new connect, its text says so """
        from gui.settings.port_settings.common import show_state
        self.text = self._tr('rcon_lost_banner').format(why=why.rstrip('.'), time=since)
        show_state(self.label, 'down', self.text)
        self.button.configure(text=self._tr('rcon_reconnect' if asks_password else 'rcon_reconnect_new'))
        try:
            if not self.frame.winfo_manager():
                opts = {}
                if self._before is not None and self._before.winfo_manager() == 'pack':
                    opts['before'] = self._before
                self.frame.pack(side=tk.TOP, fill=tk.X, **opts)
        except tk.TclError:
            pass                        # the window is closing

    def hide(self):
        try:
            if self.frame.winfo_manager():
                self.frame.pack_forget()
        except tk.TclError:
            pass                        # the window is closing

    def _clicked(self):
        if callable(self._on_reconnect):
            self._on_reconnect()
