"""Fern-S2 order 7 (SKIZZE_FERN_GUI §6): how the User-DB window and its tabs reach the User-DB - only through the
facade (UserDB/userdb_ui_port.py), never USER_DB or the core handler.

    EntryView      the plain copy of an entry (query userdb.entry). The window reads and sets its attributes as it
                   did on the live entry; changed() gives what to send. Passwords are never in it: sys_pw / bbs_pw
                   hold PW_KEPT when one is stored, a new value replaces it, '' clears it.
    UserDbAccess   the calls the window made on the live User-DB, as queries and commands. Commands run in the
                   next core round; a callback (done) comes in the Tk thread with their job_done.

Tk-free (the window gives itself as owner; gui/guiMain/ui_access finds the UiClient through it).

R68 (DEV-GUI/berichte/WARTESTELLEN_R67.md #9): the answers of KEPT are kept per main window (QueryCache) - the
User-DB window and its map asked them at every open and tab (own position, map points, call lists, state: ca. 20
round trips in a smoke run at 200 ms). The first read waits, later ones get the kept answer and renew it over
query_async after the cache's MAX_AGE_S; a command sent through UserDbAccess renews them once it ran.
"""
import copy

from gui.guiMain import ui_access
from gui.guiMain.ui_access import core_call, core_call_then, core_query
from UserDB.userdb_fields import OWN_CALL_BLOCK, SYMBOLS_MAX

NOT_SENT = 'refused by the core'     # flush: the command was refused at once (the reason is in the log)
PW_KEPT = '\x00kept'        # 'a password is stored' - never sent, never shown
_PW_FIELDS = ('sys_pw', 'bbs_pw')
KEPT = ('userdb.own_position', 'userdb.state', 'userdb.calls_page', 'userdb.map_points')
LIST_CHANGED = ('userdb.entry_delete', 'userdb.entry_new')     # their done reads the call list at once
_KEPT_ATTR = '_userdb_kept'     # on the main window: (client, QueryCache) - a new client starts empty


def _kept(owner, create: bool = True):
    """ the QueryCache of the main window above owner for its client; None without one """
    main = ui_access.main_of(owner)
    client = ui_access.client_of(main) if main is not None else None
    if client is None:
        return None
    try:
        got = vars(main).get(_KEPT_ATTR)    # vars, not getattr: a window's own __getattr__ may raise for it
    except TypeError:                       # no __dict__ (slots): asked each time as before
        return None
    if got is not None and got[0] is client:
        return got[1]
    if got is not None:
        got[1].close()              # another client: nothing of the old one is shown
    if not create:
        return None
    from gui.guiMain.ui_query_cache import QueryCache

    def ask(name, default, **args):
        value = core_query(main, name, **args)
        return default if value is None else value

    def ask_async(name, args, done):
        return ui_access.core_query_async(main, name, done, **args)

    def cancel(ticket):
        ui_access.core_query_cancel(main, ticket)
    cache = QueryCache(ask, ask_async, cancel)
    try:
        setattr(main, _KEPT_ATTR, (client, cache))
    except AttributeError:          # a main window that takes no attributes: asked each time as before
        return None
    return cache


def _query(owner, name: str, /, **args):
    """ core_query, a KEPT name from the main window's cache (a copy: the reader may change it) """
    cache = _kept(owner) if name in KEPT else None
    if cache is None:
        return core_query(owner, name, **args)
    return copy.deepcopy(cache.get(name, None, **args))


PAGES_MAX = 2000           # R75: pages of one list at most (a core answering 'next' for ever ends here)


def _pages(owner, name: str, key: str, /, **args) -> list:
    """ R75 (TW-P147-2): all pages of a page query ({key: [...], next}) one after another, locally as over the
        network; a page that does not come ends the list there (as an unanswered query gave none before) """
    out, start = [], 0
    for _ in range(PAGES_MAX):
        got = _query(owner, name, start=start, **args)
        if not isinstance(got, dict):
            break
        out.extend(got.get(key) or [])
        nxt = got.get('next')
        if not isinstance(nxt, int) or isinstance(nxt, bool) or nxt <= start:
            break
        start = nxt
    return out


def _pages_async(owner, name: str, key: str, done, /, **args) -> int:
    """ R79 audit 122 A4: _pages without waiting in the Tk thread - the pages one after another through
        core_query_async, done(ok, items) exactly once at the end (ok False: a page refused / lost, items what came
        so far). The ticket of the first page; 0 without an async client (done is not called then) """
    out = []

    def ask(start, pages):
        def got(ok, _error, value):
            if not ok or not isinstance(value, dict):
                done(False, list(out))
                return
            out.extend(value.get(key) or [])
            nxt = value.get('next')
            if (not isinstance(nxt, int) or isinstance(nxt, bool) or nxt <= start) or pages + 1 >= PAGES_MAX:
                done(True, list(out))
                return
            if not ask(nxt, pages + 1):
                done(False, list(out))
        return ui_access.core_query_async(owner, name, got, start=start, **args)
    return int(ask(0, 0) or 0)


class EntryView:
    """ a plain copy of a User-DB entry; attribute access like the live Client object """

    def __init__(self, data: dict):
        data = copy.deepcopy(dict(data))
        sys_set, bbs_set = bool(data.pop('sys_pw_set', False)), bool(data.pop('bbs_pw_set', False))
        data['AXIP'] = tuple(data.get('AXIP') or ('', 0))
        data['sys_pw'] = PW_KEPT if sys_set else ''
        data['bbs_pw'] = PW_KEPT if bbs_set else ''
        self.__dict__.update(data)
        self._shown = copy.deepcopy(data)

    def changed(self) -> dict:
        """ {field: new value} of the writable fields set since the copy was made (or since the last sent()) """
        from UserDB.userdb_fields import SET_FIELDS
        out = {}
        for name in SET_FIELDS:
            if name not in self.__dict__:
                continue
            value = self.__dict__[name]
            if name in _PW_FIELDS and value == PW_KEPT:
                continue
            if value != self._shown.get(name):
                out[name] = list(value) if isinstance(value, tuple) else copy.deepcopy(value)
        return out

    def sent(self, fields: dict):
        """ what was sent is the new shown state (a later change is sent again, an unchanged field never) """
        for name, value in fields.items():
            if name in _PW_FIELDS:              # the new password leaves the copy: only 'stored or not' stays
                self.__dict__[name] = PW_KEPT if value else ''
            self._shown[name] = copy.deepcopy(self.__dict__[name])


class UserDbAccess:
    """ the User-DB as the window used it, through the facade (owner: the window, for its UiClient) """

    def __init__(self, owner):
        self._owner = owner

    # ---------------------------------------------------------------- reading
    def keys(self) -> list:
        return list(_pages(self._owner, 'userdb.calls_page', 'calls'))

    def get_keys_by_typ(self, typ: str = 'SYSOP') -> list:
        return list(_pages(self._owner, 'userdb.calls_page', 'calls', typ=typ))

    def get_keys_by_typ_async(self, typ: str, done) -> int:
        """ R79 audit 122 A4: the calls of one station type without waiting - done(ok, calls) once, 0: no async
            client (done never follows) """
        return _pages_async(self._owner, 'userdb.calls_page', 'calls', done, typ=typ)

    def get_keys_by_sysop(self, sysop: str) -> dict:
        got = core_query(self._owner, 'userdb.sysop_stations', call=sysop) if sysop else None
        return {k: list(v) for k, v in (got or {'NODE': [], 'BBS': []}).items()}

    def get_entry(self, call: str):
        """ EntryView of call, None without entry (never makes one) """
        if not call:
            return None
        got = core_query(self._owner, 'userdb.entry', call=str(call))
        return EntryView(got) if got else None

    def access(self, call: str) -> dict:
        """ rights tab: inherited rights, SYS/PRP password, telnet and System-Web state; {} if not answered """
        got = core_query(self._owner, 'userdb.access', call=str(call)) if call else None
        return copy.deepcopy(dict(got)) if got else {}

    def reveal_access(self, call: str, done) -> int:
        """ Fern-GUI S4: userdb.access again with reveal (over the network the SYS password comes as '***'); done(ok,
            error, value) later, never cached here. The ticket, 0 if not sent (done not called then) """
        return ui_access.core_query_reveal(self._owner, 'userdb.access', done, call=str(call)) if call else 0

    def role_locked(self) -> bool:
        """ GCV-31: the remote login's role may not read the User-DB (userdb.* local for operator / viewer; the user
        31.12.: only a note, no new rights) - the window says so and asks nothing that is refused for sure """
        return ui_access.login_offers('userdb.calls_page') is False

    def save_blocked(self) -> bool:
        got = _query(self._owner, 'userdb.state') or {}
        return got.get('save_blocked') is True

    def overview(self, sort: str, reverse: bool) -> list:
        return [list(r) for r in _pages(self._owner, 'userdb.overview_page', 'rows', sort=sort, reverse=bool(reverse))]

    def overview_page(self, sort: str, reverse: bool, start: int, lead: bool = False) -> tuple:
        """ R75 TW-P147-7: (rows of one page, start of the next or -1); a missing answer ends the list """
        got = _query(self._owner, 'userdb.overview_page', sort=sort, reverse=bool(reverse), start=int(start),
                     lead=bool(lead))
        if not isinstance(got, dict):
            return [], -1
        nxt = got.get('next')
        if not isinstance(nxt, int) or isinstance(nxt, bool) or nxt <= start:
            nxt = -1
        return [list(r) for r in got.get('rows') or []], nxt

    def map_points_async(self, limit: int, done, failed=None) -> int:
        """ R75 TW-P147-7: map_points without waiting in the Tk thread - done(points, total) in a later round of
            the collector; on a failure (timeout, refused, no dict) failed(error) when given (USERDB-137: the
            caller asks again instead of a silently empty map); 0 without a client that asks so (the caller asks
            map_points) """
        from gui.guiMain import ui_access

        def got(ok, error, value):
            if ok and isinstance(value, dict):
                done([list(p) for p in value.get('points') or []], int(value.get('total') or 0))
            elif failed is not None:
                failed(error or 'no answer')
        return int(ui_access.core_query_async(self._owner, 'userdb.map_points', got, limit=int(limit)) or 0)

    def map_points(self, limit: int) -> tuple:
        """ ([[call, lat, lon, typ, symbol]], total with a place) """
        got = _query(self._owner, 'userdb.map_points', limit=int(limit)) or {}
        return [list(p) for p in got.get('points') or []], int(got.get('total') or 0)

    def location(self, call: str) -> list:
        """ [lat, lon, locator, typ, symbol] """
        got = core_query(self._owner, 'userdb.location', call=str(call)) if call else None
        return list(got) if got else [0.0, 0.0, '', '', ['', '']]

    def own_position(self) -> tuple:
        """ (lat, lon) of the own station; (0.0, 0.0) when not set or not answered """
        got = _query(self._owner, 'userdb.own_position') or {}
        return float(got.get('lat') or 0.0), float(got.get('lon') or 0.0)

    def peer_params_learning(self) -> bool:
        """ peer parameters are learned (db_maint_cfg peer_params; on when not answered, as the default) """
        got = _query(self._owner, 'userdb.state') or {}
        return bool(got.get('peer_params_learning', True))

    def symbols(self, calls) -> dict:
        """ {call: APRS symbol} of the overview rows """
        calls, out = [str(c) for c in calls if c], {}
        for i in range(0, len(calls), SYMBOLS_MAX):
            out.update(core_query(self._owner, 'userdb.symbols', calls=calls[i:i + SYMBOLS_MAX]) or {})
        return out

    # ---------------------------------------------------------------- writing (commands, in order)
    def flush(self, entry, done=None) -> int:
        """ the fields of entry the window changed -> userdb.entry_set; 0 when nothing changed """
        if entry is None:
            return 0
        fields = entry.changed()
        if not fields:
            if done is not None:
                done(True, '')
            return 0
        shown = {name: copy.deepcopy(entry._shown.get(name)) for name in fields}
        entry.sent(fields)

        def after(ok, error=''):
            if not ok:          # R71 #6: not stored - the fields count as changed again (sent again next time)
                if error == OWN_CALL_BLOCK and fields.get('blocked'):
                    # E12.58: an own call is never blocked (the core refused all) - the rest goes again at once
                    # without 'blocked', then done hears the refusal (never blocked=True again and again)
                    shown.pop('blocked', None)
                    entry.blocked = False
                    entry._shown['blocked'] = False
                    entry._shown.update(shown)
                    self.flush(entry, lambda ok2, error2='': done and done(False, OWN_CALL_BLOCK if ok2 else error2))
                    return
                entry._shown.update(shown)
            if done is not None:
                done(ok, error)
        job = self._send('userdb.entry_set', after, call=entry.call_str, fields=fields)
        if not job:             # refused at once (core_only, no connection): done was not called - say it now
            after(False, NOT_SENT)
        return job

    def call(self, name: str, done=None, /, **args) -> int:
        """ a userdb.<name> command; done(ok, error) in the Tk thread when it ran """
        return self._send(f'userdb.{name}', done, **args)

    def _send(self, name: str, done, /, **args) -> int:
        """ the command; once it ran the kept answers (KEPT) are asked again without waiting (R68 #9) """
        owner = self._owner

        def ran(ok, error=''):
            if ok and name in LIST_CHANGED:
                from gui.UserDB.userdb_known import forget
                forget(owner)                               # P149: the call menus ask again (made / deleted)
            cache = _kept(owner, create=False)
            if cache is not None:
                if ok and name in LIST_CHANGED:
                    cache.drop('userdb.calls_page')     # R81 user find: the window's next list is the new one
                cache.invalidate()
            if done is not None:
                done(ok, error)
        if _kept(owner, create=False) is None:          # nothing kept: as before
            if done is None and name not in LIST_CHANGED:
                return core_call(owner, name, **args)
            if name in LIST_CHANGED:
                return core_call_then(owner, name, ran, **args)     # P149: the known calls forgotten after it
            return core_call_then(owner, name, done, **args)
        return core_call_then(owner, name, ran, **args)
