"""Fern-S2 order 7 (SKIZZE_FERN_GUI §6): how the User-DB window and its tabs reach the User-DB - only through the
facade (UserDB/userdb_ui_port.py), never USER_DB or the core handler.

    EntryView      the plain copy of an entry (query userdb.entry). The window reads and sets its attributes as it
                   did on the live entry; changed() gives what to send. Passwords are never in it: sys_pw / bbs_pw
                   hold PW_KEPT when one is stored, a new value replaces it, '' clears it.
    UserDbAccess   the calls the window made on the live User-DB, as queries and commands. Commands run in the
                   next core round; a callback (done) comes in the Tk thread with their job_done.

Tk-free (the window gives itself as owner; gui/guiMain/ui_access finds the UiClient through it).
"""
import copy

from gui.guiMain.ui_access import core_call, core_call_then, core_query
from UserDB.userdb_fields import SYMBOLS_MAX

PW_KEPT = '\x00kept'        # 'a password is stored' - never sent, never shown
_PW_FIELDS = ('sys_pw', 'bbs_pw')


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
        return list(core_query(self._owner, 'userdb.calls') or [])

    def get_keys_by_typ(self, typ: str = 'SYSOP') -> list:
        return list(core_query(self._owner, 'userdb.calls', typ=typ) or [])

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

    def save_blocked(self) -> bool:
        got = core_query(self._owner, 'userdb.state') or {}
        return got.get('save_blocked') is True

    def overview(self, sort: str, reverse: bool) -> list:
        return [list(r) for r in core_query(self._owner, 'userdb.overview', sort=sort, reverse=bool(reverse)) or []]

    def map_points(self, limit: int) -> tuple:
        """ ([[call, lat, lon, typ, symbol]], total with a place) """
        got = core_query(self._owner, 'userdb.map_points', limit=int(limit)) or {}
        return [list(p) for p in got.get('points') or []], int(got.get('total') or 0)

    def location(self, call: str) -> list:
        """ [lat, lon, locator, typ, symbol] """
        got = core_query(self._owner, 'userdb.location', call=str(call)) if call else None
        return list(got) if got else [0.0, 0.0, '', '', ['', '']]

    def own_position(self) -> tuple:
        """ (lat, lon) of the own station; (0.0, 0.0) when not set or not answered """
        got = core_query(self._owner, 'userdb.own_position') or {}
        return float(got.get('lat') or 0.0), float(got.get('lon') or 0.0)

    def peer_params_learning(self) -> bool:
        """ peer parameters are learned (db_maint_cfg peer_params; on when not answered, as the default) """
        got = core_query(self._owner, 'userdb.state') or {}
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
        entry.sent(fields)
        if done is None:
            return core_call(self._owner, 'userdb.entry_set', call=entry.call_str, fields=fields)
        return core_call_then(self._owner, 'userdb.entry_set', done, call=entry.call_str, fields=fields)

    def call(self, name: str, done=None, /, **args) -> int:
        """ a userdb.<name> command; done(ok, error) in the Tk thread when it ran """
        if done is None:
            return core_call(self._owner, f'userdb.{name}', **args)
        return core_call_then(self._owner, f'userdb.{name}', done, **args)
