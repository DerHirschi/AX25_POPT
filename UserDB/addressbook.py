"""Address book of the message center (PRIO 86 E7, owner DEV-UserDB; the windows are DEV-GUI's).

No second data store: an address book entry is a User-DB entry (base call) with the marks ab_member / ab_fav /
ab_note (local only, never synced or exported). Name and home BBS / @-route are the User-DB fields 'name' and
'home_bbs' (Client.PRmail): set by the sysop here, or learned from received mails (From: lines, R: lines -
UserDBmain.set_PRmail_address / set_PRmail_BBS_address, source rank rule of model v2). An older User-DB file
without the marks reads as 'not in the address book' (class defaults): no migration step.

API (Tk-free, any thread; udb = UserDB, default USER_DB):
    rows(udb, query='')               address book entries (dicts, ROW_KEYS), favourites first, then by call;
                                      query filters by call prefix or a part of the name
    suggest(udb, prefix, limit=10)    for the To field while typing: address book first, then User-DB calls
                                      with a known route
    route_of(udb, call)               the @-route of call ('' unknown); address_of(udb, call) -> 'CALL @ ROUTE'
    save(udb, call, name=None, route=None, note=None, fav=None)   new / edit (the sysop, rank 'M')
    remove(udb, call)                 out of the address book only, the User-DB entry stays
    add_sender(udb, from_address)     right click 'sender into the address book' ('CALL@BBS.#REG.EU')
Names DEV-GUI proposed (GUI>USERDB-13), same functions: address_book, suggest_to, set_address_book.
A row: call, name, route ('BBS.#REG.EU'), prmail ('CALL@BBS.#REG.EU' or ''), note, fav, in_book.
"""
from fnc.ax25_fnc import call_tuple_fm_call_str

ROW_KEYS = ('call', 'name', 'route', 'prmail', 'note', 'fav', 'in_book')
SUGGEST_MAX = 50
SYSOP_SRC = 'M'             # userdb_meta.RANKS: the sysop's own value wins over learned ones


def _udb(udb):
    if udb is None:
        from UserDB.UserDBmain import USER_DB
        return USER_DB
    return udb


def _base(call) -> str:
    text = str(call or '').strip().upper()
    return call_tuple_fm_call_str(text)[0] if text else ''


def split_address(address) -> tuple:
    """ 'MD1ABC@MD2BBS.#XX.DEU.EU' -> ('MD1ABC', 'MD2BBS.#XX.DEU.EU'); 'MD1ABC' -> ('MD1ABC', '') """
    text = str(address or '').strip().upper().replace(' ', '')
    call, _, route = text.partition('@')
    return call, route


def route_of(udb, call) -> str:
    """ @-route of call: the home BBS address of the User-DB ('CALL@ROUTE' learned from a From: line, or the
        BBS address itself for a BBS entry); '' when unknown """
    udb = _udb(udb)
    value = str(udb.get_PRmail(_base(call)) or '').strip().upper()
    if not value:
        return ''
    _call, sep, route = value.partition('@')
    return route if sep else value


def address_of(udb, call) -> str:
    """ text for the To field: 'CALL @ ROUTE', or 'CALL' when no route is known """
    base = _base(call)
    route = route_of(udb, base)
    return f'{base} @ {route}' if route else base


def _row(udb, call) -> dict:
    base = _base(call)
    ent = udb.get_entry(base, add_new=False)
    route = route_of(udb, base)
    return dict(call=base, name=str(getattr(ent, 'Name', '') or '') if ent else '', route=route,
                prmail=f'{base}@{route}' if route else '',
                note=str(getattr(ent, 'ab_note', '') or '') if ent else '',
                fav=bool(getattr(ent, 'ab_fav', False)) if ent else False,
                in_book=bool(getattr(ent, 'ab_member', False)) if ent else False)


def _order(row):
    return (not row['fav'], row['call'])


def rows(udb=None, query: str = '') -> list:
    """ address book entries, favourites first; query: call prefix or part of the name (case ignored) """
    udb = _udb(udb)
    query = str(query or '').strip().upper().rstrip('*')
    out = [_row(udb, call) for call in udb.get_addressbook_calls()]
    if query:
        out = [r for r in out if r['call'].startswith(query) or query in r['name'].upper()]
    return sorted(out, key=_order)


def suggest(udb=None, prefix: str = '', limit: int = 10) -> list:
    """ rows for the To field: address book entries whose call starts with prefix (favourites first), then other
        User-DB calls with that prefix (only base calls, in_book False). Empty prefix: the address book only. """
    udb = _udb(udb)
    limit = max(0, min(int(limit), SUGGEST_MAX))
    prefix = split_address(prefix)[0].rstrip('*')
    book = [r for r in rows(udb) if r['call'].startswith(prefix)]
    out = book[:limit]
    if prefix and len(out) < limit:
        seen = {r['call'] for r in out}
        calls, _n = udb.search(prefix, limit=limit * 4)
        for call in calls:
            base = _base(call)
            if base in seen or base != str(call).upper():
                continue
            seen.add(base)
            row = _row(udb, base)
            if row['route']:            # GUI>USERDB-13: outside the book only calls a mail can go to
                out.append(row)
            if len(out) >= limit:
                break
    return out


def save(udb=None, call: str = '', name=None, route=None, note=None, fav=None) -> bool:
    """ new entry or edit: marks the call as in the address book; name / route given -> User-DB fields with the
        sysop's rank ('' clears them). route without '@' is the BBS address (stored as 'CALL@ROUTE'). False if
        call is no valid call. """
    udb = _udb(udb)
    base = _base(split_address(call)[0])
    if not udb.set_addressbook(base, member=True, fav=fav, note=note):
        return False
    changes = {}
    if name is not None:
        changes['name'] = str(name)
    if route is not None:
        route = split_address('@' + str(route).lstrip('@'))[1] if str(route).strip() else ''
        changes['home_bbs'] = f'{base}@{route}' if route else ''
    if changes:
        udb.update(base, changes, SYSOP_SRC, create=True)
        udb.save_data_soon()
    return True


def remove(udb=None, call: str = '') -> bool:
    """ out of the address book (favourite and note go too); the User-DB entry and its fields stay """
    return _udb(udb).set_addressbook(_base(call), member=False)


def add_sender(udb=None, from_address: str = '') -> bool:
    """ 'sender into the address book' from a received mail: the call goes in; its route is taken only when the
        User-DB knows none yet (learned values keep their rank rule, nothing is sent) """
    udb = _udb(udb)
    call, route = split_address(from_address)
    base = _base(call)
    if not udb.set_addressbook(base, member=True):
        return False
    if route and not route_of(udb, base):
        udb.set_PRmail_address(f'{base}@{route}')
    return True


# ---------------------------------------------------------------- names of DEV-GUI's proposal (GUI>USERDB-13)
def address_book(prefix: str = '', fav_only: bool = False, limit: int = 50, udb=None) -> list:
    """ rows(udb, prefix), only favourites with fav_only, at most limit """
    out = rows(udb, prefix)
    if fav_only:
        out = [r for r in out if r['fav']]
    return out[:max(0, int(limit))]


def suggest_to(prefix: str, limit: int = 8, udb=None) -> list:
    return suggest(udb, prefix, limit)


def set_address_book(call: str, fav=None, note=None, in_book=True, udb=None) -> bool:
    """ in_book True: into the address book (or stays), fav/note None = unchanged; in_book False: out of it
        (favourite and note go, the User-DB entry stays) """
    if not in_book:
        return remove(udb, call)
    return save(udb, call, note=note, fav=fav)
