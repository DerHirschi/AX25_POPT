"""
Remote GUI (R71): ties one RemoteSession to the main window - the status line entry (ConnStatusBar.show_remote),
the window title while disconnected, and the connect dialog behind a click on the entry.

- connected / events_lost: the entry shows call and role; a click connects to another station: with on_new over
  the dialog in this window (the window swaps its session), else - as built today - in a second remote window
  (remote_launch.launch, its own dialog), so a login that succeeds is never dropped again unseen (R72 hunt).
- lost: the entry goes red ('disconnected - read only'), the title says so too; a click opens the dialog again for
  the password only, on the same client (relogin_async), and the window goes on with it.
- The window stays usable for reading all the time; the client refuses sending while not logged in.
The first session comes from `PoPT.py --remote` (remote_start.py, KOORDINATION R71, N183); the main window calls
link_window(), which builds RemoteLink(...).attach(session).
"""
import tkinter as tk

from cfg.logger_config import logger
from gui.remote_connect import connect_dialog


class RemoteLink:
    def __init__(self, main_win, status_bar, tr, store, factory=None, on_new=None, title: str = ''):
        self._win, self._bar, self._tr, self._store = main_win, status_bar, tr, store
        self._factory, self._on_new = factory, on_new
        self._title = title or self._read_title()
        self.session = None

    def _read_title(self) -> str:
        try:
            return self._win.title()
        except (tk.TclError, AttributeError):
            return ''

    def attach(self, session):
        self.session = session
        session.on_change = self.show
        session.start()
        return self

    def show(self, session=None):
        session = session or self.session
        if session is None:
            self._bar.show_remote('')
            return
        short, full = session.status(self._tr)
        self._bar.show_remote(short, full, alarm=session.read_only, on_click=self.clicked)
        # GUI-437: the remote window says which station and role it is (the local PoPT may run beside it)
        role = session.role
        role_txt = self._tr(f'rcon_role_{role}') if role in ('admin', 'operator', 'viewer') else role
        title = f"{self._title} – {session.profile['call']} ({role_txt}) @ {session.server}"
        if session.read_only:
            title = f"{title} – {self._tr('rcon_st_' + session.state)}"
        try:
            self._win.title(title)
        except (tk.TclError, AttributeError) as ex:
            logger.debug(f'Remote GUI: title: {type(ex).__name__}')

    def clicked(self):
        session = self.session
        if session is None:
            return None
        if session.asks_password:
            return connect_dialog.open_dialog(self._win, self._tr, self._store, client=session.client,
                                              why=session.why, profile=session.profile,
                                              on_connected=lambda _c, info, _p: session.logged_in_again(info))
        if session.state == 'connecting':
            return None
        if not callable(self._on_new):
            return self._second_window()
        return connect_dialog.open_dialog(self._win, self._tr, self._store, factory=self._factory,
                                          on_connected=self._new)

    def _second_window(self):
        """ another station without a window that swaps its session: a second remote window (PoPT --remote), this
            one keeps its login - before, the dialog here logged in and the window closed that login again """
        from gui.remote_connect.remote_launch import launch
        if launch():
            return True
        try:
            from tkinter import messagebox
            messagebox.showerror(self._tr('rcon_title'), self._tr('rcon_launch_failed'), parent=self._win)
        except (tk.TclError, AttributeError, TypeError) as ex:
            logger.debug(f'Remote GUI: launch message: {type(ex).__name__}')
        return False

    def _new(self, client, info, profile):
        """ another station chosen while one is connected: the window swaps its session (on_new) """
        self._on_new(client, info, profile)


def link_window(gui):
    """ the main window runs on a RemoteBoot: its session into the status line; None for the local core """
    session = getattr(getattr(gui, 'core_boot', None), 'session', None)
    bar = getattr(gui, 'ConnStatusBar', None)
    if session is None or bar is None:
        return None
    from cfg.popt_config import POPT_CFG
    from fnc.str_fnc import get_strTab
    from gui.remote_connect.connect_model import ProfileStore
    store = ProfileStore()
    store.load()
    lang = POPT_CFG.get_guiCFG_language()
    return RemoteLink(gui.main_win, bar, lambda key: get_strTab(key, lang), store,
                      factory=getattr(gui.core_boot, 'factory', None)).attach(session)
