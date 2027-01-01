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
KOORDINATION>GUI-2-176 (R83, user: the core ended, the remote GUI showed old figures for 1 h 43 min without a
word): while the session is not working
- a band at the top of the main window (lost_banner): 'connection to the core lost (why, hh:mm)' and
  'Reconnect ...' (the password again, never kept - R71; no login without it);
- every window's title says 'no connection - as of hh:mm' (the time the login ended: what it shows is older);
- a window with remote_lost(lost) hears it (the settings lock OK and Save); after the new login every window with
  remote_reconnected() reads again, the main window's own parts too (gui.remote_reconnected).
"""
import time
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
        self.lost_since = None          # GUI-2-176: wall time the session stopped working (None while it works)
        self.banner = None              # lost_banner.LostBanner of the main window (link_window)
        self.on_reconnected = None      # the main window's own reread after a new login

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
        """ ' – no connection - as of 14:05' while the session sends nothing (GUI-2-176: the data shown are of that
            time), ' – connecting' meanwhile; '' while it works """
        session = self.session
        if session is None or not session.read_only:
            return ''
        if session.state == 'lost' and self.lost_since is not None:
            return f" – {self._tr('rcon_stale_since').format(self.since_text())}"
        return f" – {self._tr('rcon_st_' + session.state)}"

    def since_text(self) -> str:
        return time.strftime('%H:%M', time.localtime(self.lost_since)) if self.lost_since is not None else ''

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
        self._follow_state(session)
        short, full = session.status(self._tr)
        self._bar.show_remote(short, full, alarm=session.read_only, on_click=self.clicked)
        # GUI-437: the remote window says which station and role it is (the local PoPT may run beside it)
        role = session.role
        role_txt = self._tr(f'rcon_role_{role}') if role in ('admin', 'operator', 'viewer') else role
        # GUI-294 (user 29.12.: local and remote windows side by side): the station in FRONT - a task bar cuts a
        # title at its end, and the program name is the same in every PoPT window
        title = f"{session.profile['call']} ({role_txt}) @ {session.server}"
        title = f"{title}{self._suffix()} – {self._title}"
        try:
            self._win.title(title)
        except (tk.TclError, AttributeError) as ex:
            logger.debug(f'Remote GUI: title: {type(ex).__name__}')
        self.mark_windows()

    # ---------------------------------------------------------------- GUI-2-176: lost and back
    def _follow_state(self, session):
        """ the change working <-> not working: the time, the band, the windows' hooks """
        was_lost = self.lost_since is not None
        lost = session.state == 'lost'
        if lost and not was_lost:
            self.lost_since = time.time()
            self._tell('remote_lost', True)
        elif not session.read_only and was_lost:
            self.lost_since = None
            self._tell('remote_lost', False)
            self._tell('remote_reconnected')
            if callable(self.on_reconnected):
                try:
                    self.on_reconnected()
                except Exception as ex:     # noqa: BLE001 - one part that cannot read again must not stop the rest
                    logger.error(f'Remote GUI: reread after the new login: {type(ex).__name__}: {ex}')
        if self.banner is not None:
            if lost:
                self.banner.show(self._tr(cm_why_key(session.why)), self.since_text(), session.asks_password)
            elif not session.read_only:
                self.banner.hide()

    def _tell(self, hook, *args):
        """ hook(*args) of every open window that has it (a settings window locks OK, a window reads again) """
        for win in self._toplevels():
            fnc = getattr(win, hook, None)
            if not callable(fnc):
                continue
            try:
                fnc(*args)
            except Exception as ex:     # noqa: BLE001 - a closing window must not stop the others
                logger.debug(f'Remote GUI: {hook}: {type(ex).__name__}: {ex}')

    @property
    def lost(self) -> bool:
        return self.lost_since is not None

    def reconnect(self):
        """ menu 'Reconnect ...' and the band's button: the password dialog on the same client (nothing while the
            session works) """
        session = self.session
        if session is None or not session.read_only or session.state == 'connecting':
            return None
        return self.clicked()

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


def cm_why_key(why) -> str:
    from gui.remote_connect.connect_model import why_key
    return why_key(why)


def link_of(owner):
    """ the RemoteLink of the main window owner (None: a local window) """
    root = getattr(owner, '_root_win', None) or getattr(owner, '_root_cl', None) or owner
    return getattr(root, 'remote_link', None)


def is_lost(owner) -> bool:
    """ GUI-2-176: this remote GUI's login ended (False for the local window) """
    link = link_of(owner)
    return bool(getattr(link, 'lost', False))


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
    tr = lambda key: get_strTab(key, lang)      # noqa: E731
    link = RemoteLink(gui.main_win, bar, tr, store, factory=getattr(gui.core_boot, 'factory', None))
    if isinstance(gui.main_win, tk.Misc):             # a stand-in window (tests) has no place for the band
        from gui.remote_connect.lost_banner import LostBanner
        link.banner = LostBanner(gui.main_win, tr, link.reconnect, before=getattr(gui, '_main_pw', None))
    link.on_reconnected = getattr(gui, 'remote_reconnected', None)
    return link.attach(session)
