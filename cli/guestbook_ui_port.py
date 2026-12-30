"""
S2 facade of the guestbook of the node CLI (core/ui_port/REGISTRIEREN.md; KOORDINATION>GUI-2-160 / GUI-2-164, R82):
the GUI dialog 'Guestbook entries' (Settings > General > Guestbook) reads, deletes, keeps (pins, DB-52) and adds
entries - also while the guestbook is off (the entries stay in the database).

    guestbook.entries(offset, limit)   query, slow: {'available', 'on', 'keep', 'total', 'pinned', 'pin_max',
                                       'own_calls', 'text_max', 'offset', 'rows'}; rows [[nr, 'YYYY-MM-DD HH:MM:SS',
                                       call, text, pinned]] - the kept ones first, then newest first, at most
                                       PAGE_MAX a page (192 KiB answer limit); the text one line, control characters
                                       out (cli_cmd_guestbook.clean_text) - shown only, never a variable or a link.
                                       No database: available False, no rows
    guestbook.delete(ids)              command, result {'deleted': [nr], 'missing': [nr]}
    guestbook.pin(ids, on)             command, result {'done': [nr], 'missing': [nr], 'full': bool}: keep for good
                                       (on) or no longer; full: GB_PIN_MAX kept already
    guestbook.add(call, text, pinned)  command, result {'nr': nr or None, 'reason': '' | 'call' | 'text' | 'full' |
                                       'db'}: the sysop's own entry under one of the own calls, the SHOUT filter,
                                       no flood limit
Each change writes one audit line (cli/guestbook_admin: action as the CLI's, way, by, count, calls; no text).
admin, local only - a remote admin reaches them (core/ui_port/net_admin, N172); viewer / operator never (the texts
of other stations, changing them). Tk-free (Python >= 3.8).
"""
from core.ui_port.commands import command, current_origin
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import query

PAGE_MAX = 250
NOT_AVAILABLE = 'guestbook: no database'


def _db(core):
    get = getattr(core, 'get_database', None)
    db = get() if callable(get) else None
    if db is None or not callable(getattr(db, 'gb_list', None)):
        return None
    return db


def _db_or_fail(core):
    db = _db(core)
    if db is None:
        raise JobFailed(NOT_AVAILABLE)
    return db


def _who() -> tuple:
    """ (way, by) of the change: 'gui' from this process' window, 'net' from a remote GUI """
    from core.ui_port.actor import current
    return ('gui' if current_origin() in ('', 'local') else 'net'), (current() or 'system')


def _check_ids(ids):
    from cli.guestbook_admin import ENTRIES_MAX, pin_max
    top = ENTRIES_MAX + pin_max()
    if not ids or len(ids) > top or not all(type(i) is int and i > 0 for i in ids):
        raise ValueError(f'ids: 1..{top} entry numbers')


@query('guestbook.entries', role='admin', slow=True, local_only=True,
       args={'offset': (int, 0), 'limit': (int, PAGE_MAX)})
def _entries(core, offset, limit):
    """ a page of the stored guestbook entries, the kept ones first, then newest first; on / keep / total / pins """
    from cli.cli_commands.cli_cmd_guestbook import GB_TEXT_MAX, clean_text, guestbook_cfg
    from cli.guestbook_admin import ENTRIES_MAX, own_calls, pin_max
    if offset < 0 or not 1 <= limit <= PAGE_MAX:
        raise ValueError(f'offset >= 0, limit 1..{PAGE_MAX}')
    cfg = guestbook_cfg()
    head = {'on': cfg['on'], 'keep': cfg['keep'], 'offset': offset, 'pin_max': pin_max(), 'own_calls': own_calls(),
            'text_max': GB_TEXT_MAX}
    db = _db(core)
    if db is None:
        return dict(head, available=False, total=0, pinned=0, rows=[])
    total = int(db.gb_total() or 0)
    limit_all = max(ENTRIES_MAX + pin_max(), total)
    if callable(getattr(db, 'gb_list_ex', None)):
        rows = [tuple(r[:5]) for r in db.gb_list_ex(limit_all) or ()]
        pinned = int(db.gb_pinned_total() or 0) if callable(getattr(db, 'gb_pinned_total', None)) else 0
    else:
        rows = [tuple(r[:4]) + (False,) for r in db.gb_list(limit_all) or ()]
        pinned = 0
    rows.sort(key=lambda r: not bool(r[4]))         # stable: the kept ones first, each part newest first
    return dict(head, available=True, total=total, pinned=pinned,
                rows=[[int(r[0]), str(r[1])[:19], str(r[2])[:10], clean_text(r[3])[:GB_TEXT_MAX], bool(r[4])]
                      for r in rows[offset:offset + limit]])


@command('guestbook.delete', role='admin', slow=True, result=True, local_only=True, key='', args={'ids': list})
def _delete(core, ids):
    """ deletes guestbook entries by their numbers (kept ones too: the sysop's explicit delete); one audit line """
    from cli.guestbook_admin import delete_entries
    _check_ids(ids)
    db = _db_or_fail(core)
    deleted, missing = delete_entries(db, ids, *_who())
    return {'deleted': deleted, 'missing': missing}


@command('guestbook.pin', role='admin', slow=True, result=True, local_only=True, key='',
         args={'ids': list, 'on': bool})
def _pin(core, ids, on):
    """ keeps guestbook entries for good (on) or no longer (DB-52 gb_pin); one audit line for those changed """
    from cli.guestbook_admin import pin_entries
    _check_ids(ids)
    db = _db_or_fail(core)
    if not callable(getattr(db, 'gb_pin', None)):
        raise JobFailed(NOT_AVAILABLE)
    done, missing, full = pin_entries(db, ids, bool(on), *_who())
    return {'done': done, 'missing': missing, 'full': full}


@command('guestbook.add', role='admin', slow=True, result=True, local_only=True, key='',
         args={'call': str, 'text': str, 'pinned': (bool, False)})
def _add(core, call, text, pinned):
    """ the sysop's own guestbook entry under one of the own calls (SHOUT filter, no flood limit); audit line """
    from cli.cli_commands.cli_cmd_guestbook import guestbook_cfg
    from cli.guestbook_admin import add_entry
    if len(str(text)) > 4096 or len(str(call)) > 16:
        raise ValueError('call / text too long')
    db = _db_or_fail(core)
    way, by = _who()
    nr, reason = add_entry(db, call, text, way, by, guestbook_cfg()['keep'], pinned=bool(pinned))
    return {'nr': nr, 'reason': reason}
