"""
S2 facade of the guestbook of the node CLI (core/ui_port/REGISTRIEREN.md; KOORDINATION>GUI-2-160, R82): the GUI
dialog 'Guestbook entries' (Settings > General > Guestbook) reads and deletes the stored entries - also while the
guestbook is off (the entries stay in the database).

    guestbook.entries(offset, limit)   query, slow: {'available', 'on', 'keep', 'total', 'offset', 'rows'}; rows
                                       [[nr, 'YYYY-MM-DD HH:MM:SS', call, text]] newest first, at most PAGE_MAX a
                                       page (192 KiB answer limit); the text one line, control characters out
                                       (cli_cmd_guestbook.clean_text) - shown only, never a variable or a link.
                                       No database: available False, no rows
    guestbook.delete(ids)              command, slow, result {'deleted': [nr], 'missing': [nr]}: deletes the entries
                                       and writes one audit line (cli/guestbook_admin: way, by, count, calls)

admin, local only - a remote admin reaches them (core/ui_port/net_admin, N172); viewer / operator never (the texts
of other stations, deleting). Tk-free (Python >= 3.8).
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


@query('guestbook.entries', role='admin', slow=True, local_only=True,
       args={'offset': (int, 0), 'limit': (int, PAGE_MAX)})
def _entries(core, offset, limit):
    """ a page of the stored guestbook entries, newest first, with on / keep / total """
    from cli.cli_commands.cli_cmd_guestbook import clean_text, guestbook_cfg
    from cli.guestbook_admin import ENTRIES_MAX
    if offset < 0 or not 1 <= limit <= PAGE_MAX:
        raise ValueError(f'offset >= 0, limit 1..{PAGE_MAX}')
    cfg = guestbook_cfg()
    head = {'on': cfg['on'], 'keep': cfg['keep'], 'offset': offset}
    db = _db(core)
    if db is None:
        return dict(head, available=False, total=0, rows=[])
    total = int(db.gb_total() or 0)
    rows = db.gb_list(min(max(ENTRIES_MAX, total), offset + limit)) or ()
    return dict(head, available=True, total=total,
                rows=[[int(r[0]), str(r[1])[:19], str(r[2])[:10], clean_text(r[3])[:140]]
                      for r in list(rows)[offset:offset + limit]])


@command('guestbook.delete', role='admin', slow=True, result=True, local_only=True, key='', args={'ids': list})
def _delete(core, ids):
    """ deletes guestbook entries by their numbers; one audit line (way, by, count, calls) """
    from cli.guestbook_admin import ENTRIES_MAX, delete_entries
    from core.ui_port.actor import current
    if not ids or len(ids) > ENTRIES_MAX or not all(type(i) is int and i > 0 for i in ids):
        raise ValueError(f'ids: 1..{ENTRIES_MAX} entry numbers')
    db = _db(core)
    if db is None:
        raise JobFailed(NOT_AVAILABLE)
    way = 'gui' if current_origin() in ('', 'local') else 'net'
    deleted, missing = delete_entries(db, ids, way, current() or 'system')
    return {'deleted': deleted, 'missing': missing}
