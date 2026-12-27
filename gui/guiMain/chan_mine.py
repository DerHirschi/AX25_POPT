"""
PRIO 108 d (G1, DEV-GUI/berichte/GUI_SICHT_PRIO108.md): which channels the remote GUI's operator may use. The core
(core/ui_port/net_chan.py) decides at every access; the query chan.mine names the channels free for this client
now. The GUI asks it without waiting whenever the channels snapshot has a new version (and after an ask without
answer, NETMAP-LEER), so the main window does not offer what the core refuses for sure:

    mine = ChanMine(main)           # one per main window (main.chan_mine)
    mine.refresh()                  # each tasker round (the QSO reader calls it): asks when the channels changed
    mine.free(ch_id)                # True: the core lets this client write/read the channel; False: not (yet)
    mine.version                    # grows whenever the answer changed (the QSO reader opens closed channels)

Locally and for a net admin every channel is free (nothing asked). Fail closed for the net operator: until the
first answer no channel is free. The core checks everything itself anyway. Tk-free (Python >= 3.8).
"""
from gui.guiMain import ui_access
from gui.guiMain.ui_access import snapshot_version
from gui.guiMain.ask_again import AskAgain

QUERY = 'chan.mine'


def net_operator(owner) -> bool:
    """ the main window's client came over the net with a role below admin: the channel rule of PRIO 108 holds """
    client = ui_access.client_of(owner)
    return ui_access.remote(owner) and getattr(client, 'role', 'viewer') != 'admin'


class ChanMine:
    def __init__(self, owner):
        self._owner = owner
        self.mine = None            # frozenset of ch_id from the last answer; None: no answer yet
        self.version = 0
        self._asked_for = object()  # the channels snapshot version of the last answer (none yet: never equal)
        self._ticket = 0
        self._again = AskAgain()

    def free(self, ch_id) -> bool:
        if not net_operator(self._owner):
            return True
        self.refresh()
        try:
            return self.mine is not None and int(ch_id) in self.mine
        except (TypeError, ValueError):
            return False

    def refresh(self) -> bool:
        """ asks chan.mine when the channels changed since the last answer; True if a query went out """
        if self._ticket or not net_operator(self._owner) or not self._again.due():
            return False                    # one ask at a time; after an ask without answer only after the wait
        version = snapshot_version(self._owner, 'channels')
        if version == self._asked_for and not self._again.pending:
            return False
        self._ticket = -1                   # asking; a done that comes at once (stand-ins) clears it
        ticket = int(ui_access.core_query_async(self._owner, QUERY, lambda ok, error='', value=None:
                                                self._done(version, ok, value)) or 0)
        if self._ticket == -1:
            self._ticket = ticket
        if not ticket:
            self._again.failed()            # not sent (no client yet, too many tickets): later again
        return bool(ticket)

    def _done(self, version, ok, value):
        self._ticket = 0
        if not ok or not isinstance(value, (list, tuple)):
            self._again.failed()            # unknown - asked again after the wait; the last answer stays
            return
        self._again.answered()
        self._asked_for = version
        got = frozenset(int(c) for c in value if isinstance(c, int) and not isinstance(c, bool))
        if got != self.mine:
            self.mine = got
            self.version += 1


def chan_mine_of(owner):
    """ the main window's ChanMine (made on first use); None without a main window """
    main = ui_access.main_of(owner)
    if main is None:
        return None
    mine = getattr(main, 'chan_mine', None)
    if mine is None:
        mine = ChanMine(main)
        try:
            main.chan_mine = mine
        except AttributeError:
            return mine
    return mine


def chan_free(owner, ch_id) -> bool:
    """ the channel may be used by this GUI (always locally and for a net admin) """
    if not net_operator(owner):
        return True
    mine = chan_mine_of(owner)
    return mine is not None and mine.free(ch_id)


def _session_of(owner):
    main = ui_access.main_of(owner)
    return getattr(getattr(main, 'core_boot', None), 'session', None)


def net_account(owner) -> str:
    """ PRIO 108 d (G4): the base call of the account the remote GUI logged in with ('' locally or unknown) """
    from core.ui_port.net_chan import base_call
    session = _session_of(owner)
    profile = getattr(session, 'profile', None)
    return base_call((profile or {}).get('call', '')) if isinstance(profile, dict) else ''


def remote_system_on(owner) -> bool:
    """ the station lets the remote GUI build connections (gui.remote_system, login answer and client_state) """
    session = _session_of(owner)
    if session is not None and getattr(session, 'remote_system', None) is not None:
        return session.remote_system is True
    return getattr(ui_access.client_of(owner), 'remote_system', False) is True


def own_calls(owner, calls) -> list:
    """ G4: of a port's station calls those of the login account (with their SSID), in order """
    from core.ui_port.net_chan import base_call
    account = net_account(owner)
    if not account:
        return []
    return [str(c) for c in calls or () if base_call(c) == account]


def disco_all_keys(owner) -> tuple:
    """ G6: the string keys (title, question) of "disconnect all" - the net operator's own connections only """
    own = '_own' if net_operator(owner) else ''
    return f'disconnect_all{own}', f'disconnect_all{own}_ask'
