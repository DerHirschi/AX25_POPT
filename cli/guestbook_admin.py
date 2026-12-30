"""
Guestbook administration (KOORDINATION>GUI-2-160, R82 user wish: delete spam): what the GUI dialog (over the UI port
guestbook.*) and the CLI command GUEST DEL share - delete entries by number and write ONE audit line for it.

    entry_calls(db, ids) -> {id: call}        the calls of the entries that are there (before deleting)
    delete_entries(db, ids, way, by) -> (deleted ids, missing ids)
                                              deletes, then the audit line guestbook/entries_deleted:
                                              way ('gui' local, 'net' remote GUI, 'cli'), by (who), count and calls,
                                              never a text of an entry; nothing deleted: no line

The database is SQL_Database with the guestbook mixin of DEV-DB (sql_db/db_guestbook.py: gb_list, gb_total,
gb_delete). Tk-free, standard library and core only (Python >= 3.8).
"""
import logging

from cfg.log_helpers import log_throttled, safe_text
from cfg.logger_config import logger

ENTRIES_MAX = 1000          # the most a guestbook keeps (cli_cmd_guestbook: keep 1..1000)
CALLS_MAX = 40              # calls named in one audit line (the count is always the whole number)


def entry_calls(db, ids) -> dict:
    """ {id: call} of those ids that are stored """
    want = {int(i) for i in ids}
    total = db.gb_total()
    rows = db.gb_list(max(ENTRIES_MAX, int(total or 0))) or ()
    return {int(r[0]): str(r[2]) for r in rows if int(r[0]) in want}


def delete_entries(db, ids, way: str, by: str) -> tuple:
    """ (deleted ids, missing ids) in the order given; the audit line when anything was deleted """
    ids = list(dict.fromkeys(int(i) for i in ids))
    calls = entry_calls(db, ids)
    deleted, missing = [], []
    for entry_id in ids:
        if entry_id in calls and db.gb_delete(entry_id) is True:
            deleted.append(entry_id)
        else:
            missing.append(entry_id)
    if deleted:
        audit_deleted(way, by, [calls[i] for i in deleted])
    return deleted, missing


def audit_deleted(way: str, by: str, calls) -> None:
    """ the security audit line of a deletion (never raises: the entries are gone, only the line would be lost) """
    names = sorted({safe_text(str(c), 12) for c in calls})
    try:
        from core.security import get_security
        get_security().audit('guestbook', 'entries_deleted', by=safe_text(str(by or 'system'), 40),
                             way=safe_text(str(way or ''), 8), count=len(list(calls)),
                             calls=' '.join(names[:CALLS_MAX]) + (' ...' if len(names) > CALLS_MAX else ''))
    except Exception as ex:     # noqa: BLE001
        log_throttled(logger, logging.ERROR, ('guestbook_audit',), f'Guestbook: audit line failed: {ex!r}')
    logger.info(f'Guestbook: {len(list(calls))} entries deleted ({way}, {by or "system"})')
