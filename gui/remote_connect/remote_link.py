"""
Remote GUI (R71): ties one RemoteSession to the main window - the entry in the icon bar (AlarmIconFrame.show_remote,
GUI-286: before in the QSO status bar),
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

MARK_S = 1.0        # TB-FG-5: how soon a window opened while disconnected carries the state in its title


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
        self._mark_round()
        return self

    # ---------------------------------------------------------------- TB-FG-5 (R75): every window says it
    def _suffix(self) -> str:
        """ ' – disconnected - read only' while the session sends nothing, else '' """
        session = self.session
        if session is None or not session.read_only:
            return ''
        return f" – {self._tr('rcon_st_' + session.state)}"

    def _toplevels(self) -> list:
        out, todo = [], [self._win]
        while todo:
            w = todo.pop()
            try:
                kids = w.winfo_children()
            except (tk.TclError, AttributeError):
                continue
            for kid in kids:
                if isinstance(kid, tk.Toplevel):
                    out.append(kid)
                todo.append(kid)
        return out

    def _prefix(self) -> str:
        """ GUI-294: 'MD2ABC · ' in front of every window of this GUI - next to a local PoPT the windows have the
            same names ('MyHeard'), and a task bar shows the start of a title """
        session = self.session
        call = str((getattr(session, 'profile', None) or {}).get('call') or '') if session is not None else ''
        return f'{call} · ' if call else ''

    def mark_windows(self):
        """ TB-FG-5: a window opened while the connection is lost showed empty tables without a word - every
            window of this GUI carries the state in its title (the main window does since R71); the suffix goes
            when the session works again. GUI-294: and the station's call in front. Only the title: no window
            changes its layout """
        want, front = self._suffix(), self._prefix()
        for win in self._toplevels():
            try:
                title = win.title()
                had = getattr(win, '_popt_remote_suffix', '')
                had_front = getattr(win, '_popt_remote_prefix', '')
                base = title[:-len(had)] if had and title.endswith(had) else title
                base = base[len(had_front):] if had_front and base.startswith(had_front) else base
                if front + base + want != title:
                    win.title(front + base + want)
                win._popt_remote_suffix, win._popt_remote_prefix = want, front
            except (tk.TclError, AttributeError) as ex:
                logger.debug(f'Remote GUI: window title: {type(ex).__name__}')

    def _mark_round(self):
        """ windows opened while lost get the suffix within MARK_S; nothing to do while the session works and no
            window carries one """
        try:
            # GUI-294: with the call in front every new window is marked (cheap: titles only, every MARK_S)
            if self._suffix() or self._prefix() or any(getattr(w, '_popt_remote_suffix', '')
                                                       for w in self._toplevels()):
                self.mark_windows()
            self._win.after(int(MARK_S * 1000), self._mark_round)
        except (tk.TclError, AttributeError) as ex:
            logger.debug(f'Remote GUI: window marks end: {type(ex).__name__}')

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
        # GUI-294 (user 29.12.: local and remote windows side by side): the station in FRONT - a task bar cuts a
        # title at its end, and the program name is the same in every PoPT window
        title = f"{session.profile['call']} ({role_txt}) @ {session.server}"
        if session.read_only:
            title = f"{title} – {self._tr('rcon_st_' + session.state)}"
        title = f"{title} – {self._title}"
        try:
            self._win.title(title)
        except (tk.TclError, AttributeError) as ex:
            logger.debug(f'Remote GUI: title: {type(ex).__name__}')
        self.mark_windows()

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
    """ the main window runs on a RemoteBoot: its session into the icon bar (GUI-286); None for the local core """
    session = getattr(getattr(gui, 'core_boot', None), 'session', None)
    bar = getattr(gui, 'Alarm_Frame', None)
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
