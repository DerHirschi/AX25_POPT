"""Address book of the message center through the facade (R62b, KOORDINATION>USERDB-80, owner DEV-UserDB).

The windows (message center address book, row menu 'sender into the address book', new mail) no longer import
UserDB.addressbook: they ask these names. All local only - the address book marks and notes never leave this
computer (never synced, exported or sent to a network client); not in NET_QUERIES / NET_COMMANDS.

    query   addressbook.list(query='', fav_only=False, limit=500)   rows (ROW_KEYS only), favourites first
    query   addressbook.suggest(prefix='', limit=10)                rows for the To field
    query   addressbook.address_of(call)                            'CALL @ ROUTE', 'CALL' or '' (invalid call)
    command addressbook.save(call, name=None, route=None, note=None, fav=None)   admin: writes name / home BBS
                                                                    with the sysop's rank
    command addressbook.remove(call)                                admin
    command addressbook.add_sender(from_address)                   admin
A row is a plain dict of str / bool - no other field of the entry. Refusals: JobFailed('ab_err_call') for an
invalid call, JobFailed('ab_err_long') for a too long value or one with control characters; nothing changes then.
Each write leaves one audit line: the base call and what changed - never the note, name or route text.
"""
import logging

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import query
from UserDB.addressbook_fields import (LIST_MAX, QUERY_MAX, SUGGEST_MAX, NAME_MAX, ROUTE_MAX, NOTE_MAX, FROM_MAX,
                                       CALL_MAX, ROW_KEYS, base_call, split_address)


def _plain(text, limit: int) -> bool:
    """ a str of at most limit characters without control characters """
    return isinstance(text, str) and len(text) <= limit and not any(ord(c) < 32 or ord(c) == 127 for c in text)


def _ascii_call(call) -> str:
    """ the base call of a plain ASCII call text, '' otherwise """
    if not _plain(call, CALL_MAX) or not call.isascii():
        return ''
    return base_call(call)


def _rows(rows) -> list:
    return [{k: (bool(r[k]) if k in ('fav', 'in_book') else str(r[k] or '')) for k in ROW_KEYS} for r in rows]


def _audit(action: str, call: str, **detail):
    """ one audit line: the base call and what changed, never a text (note, name, route); never stops the change """
    try:
        from core.security import get_security
        sec = get_security()
        if sec is not None:
            sec.audit('userdb', action, call=call, by='ui', **detail)
    except Exception as ex:
        log_throttled(logger, logging.WARNING, ('addressbook_audit', type(ex).__name__),
                      f"User-DB: audit of an address book change failed ({type(ex).__name__})")


@query('addressbook.list', role='operator', local_only=True,
       args={'query': (str, ''), 'fav_only': (bool, False), 'limit': (int, LIST_MAX)})
def _list(core, query, fav_only, limit):
    """ address book rows (ROW_KEYS), favourites first; query: call prefix or part of a name; [] for a bad query """
    from UserDB import addressbook as ab
    if not _plain(query, QUERY_MAX):
        return []
    return _rows(ab.address_book(query, fav_only=fav_only, limit=max(0, min(int(limit), LIST_MAX)),
                                 udb=core.get_userDB()))


@query('addressbook.suggest', role='operator', local_only=True, args={'prefix': (str, ''), 'limit': (int, 10)})
def _suggest(core, prefix, limit):
    """ rows for the To field: the address book first, then User-DB calls with a known route; [] for a bad prefix """
    from UserDB import addressbook as ab
    if not _plain(prefix, FROM_MAX) or not prefix.isascii():
        return []
    return _rows(ab.suggest(core.get_userDB(), prefix, max(0, min(int(limit), SUGGEST_MAX))))


@query('addressbook.address_of', role='operator', local_only=True, args={'call': str})
def _address_of(core, call):
    """ 'CALL @ ROUTE' for the To field, 'CALL' without a known route, '' for an invalid call """
    from UserDB import addressbook as ab
    base = _ascii_call(call)
    return ab.address_of(core.get_userDB(), base) if base else ''


@command('addressbook.save', role='admin', local_only=True,
         args={'call': str, 'name': (str, None), 'route': (str, None), 'note': (str, None), 'fav': (bool, None)})
def _save(core, call, name, route, note, fav):
    """ new entry or edit; name / route are User-DB fields written with the sysop's rank; None = unchanged """
    from UserDB import addressbook as ab
    base = _ascii_call(split_address(call)[0] if _plain(call, FROM_MAX) else '')
    if not base:
        raise JobFailed('ab_err_call')
    for value, limit in ((name, NAME_MAX), (route, ROUTE_MAX), (note, NOTE_MAX)):
        if value is not None and not _plain(value, limit):
            raise JobFailed('ab_err_long')
    if route is not None and not route.isascii():
        raise JobFailed('ab_err_long')
    if not ab.save(core.get_userDB(), base, name=name, route=route, note=note, fav=fav):
        raise JobFailed('ab_err_call')
    changed = [k for k, v in (('name', name), ('route', route), ('note', note), ('fav', fav)) if v is not None]
    _audit('ab_save', base, changed=','.join(changed) or '-')
    return True


@command('addressbook.remove', role='admin', local_only=True, args={'call': str})
def _remove(core, call):
    """ out of the address book (favourite and note go), the User-DB entry stays """
    from UserDB import addressbook as ab
    base = _ascii_call(call)
    if not base or not ab.remove(core.get_userDB(), base):
        raise JobFailed('ab_err_call')
    _audit('ab_remove', base)
    return True


@command('addressbook.add_sender', role='admin', local_only=True, args={'from_address': str})
def _add_sender(core, from_address):
    """ the sender of a mail into the address book; its route only when none is known yet """
    from UserDB import addressbook as ab
    if not _plain(from_address, FROM_MAX) or not from_address.isascii():
        raise JobFailed('ab_err_long')
    udb = core.get_userDB()
    call, route = split_address(from_address)
    base = _ascii_call(call)
    if not base:
        raise JobFailed('ab_err_call')
    had_route = bool(ab.route_of(udb, base))
    if not ab.add_sender(udb, from_address):
        raise JobFailed('ab_err_call')
    _audit('ab_add_sender', base, route_set=bool(route) and not had_route)
    return True
