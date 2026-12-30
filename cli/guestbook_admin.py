"""
Guestbook administration (KOORDINATION>GUI-2-160 / GUI-2-164, R82 user wish): what the GUI dialog 'Guestbook
entries' (over the UI port guestbook.*) changes - delete, keep for good (pin, DB-52), add the sysop's own entry -
each with ONE audit line per change.

    entry_rows(db) -> {id: (call, pinned)}    the stored entries (gb_list_ex of DB-52; gb_list without pins)
    delete_entries(db, ids, way, by) -> (deleted ids, missing ids)
    pin_entries(db, ids, on, way, by) -> (done ids, missing ids, full)
                                              full: GB_PIN_MAX entries are kept already (nothing more pinned)
    add_entry(db, call, text, way, by, keep, pinned) -> (nr or None, reason: '' / call / text / full / db)
                                              call: one of own_calls(); text through the SHOUT filter
                                              (clean_text, 1..GB_TEXT_MAX); no flood limit for the sysop
    own_calls() -> ['MD2ABC', ...]            the base calls of the stations set up (SHOUT writes the base call)

The audit line has the action of the CLI (cli_cmd_guestbook GUEST DEL / PIN / UNPIN: gb_delete, gb_pin,
gb_unpin; gb_add here) with by (who), way ('gui' local, 'net' remote GUI), count and calls - never a text.
Nothing changed: no line. The CLI writes its own line per command (call, nr): one line per change either way.
Two forms under the same action names (SECURITY>GUI-2-32): the CLI line has call = the sysop's base call and nr =
the entry; this module's line has by = the actor and calls = the authors of the entries changed - filter on
'by' / 'calls' here, on 'call' / 'nr' for GUEST DEL / PIN / UNPIN.
Tk-free, standard library and core only (Python >= 3.8).
"""
import logging
from datetime import datetime

from cfg.log_helpers import log_throttled, safe_text
from cfg.logger_config import logger

ENTRIES_MAX = 1000          # the most a guestbook keeps (cli_cmd_guestbook: keep 1..1000)
CALLS_MAX = 40              # calls named in one audit line (the count is always the whole number)


def pin_max() -> int:
    try:
        from sql_db.db_guestbook import GB_PIN_MAX
        return int(GB_PIN_MAX)
    except (ImportError, AttributeError):
        return 50


def entry_rows(db) -> dict:
    """ {id: (call, pinned)} of all stored entries (pinned False without DB-52's column) """
    total = int(db.gb_total() or 0)
    limit = max(ENTRIES_MAX + pin_max(), total)
    if callable(getattr(db, 'gb_list_ex', None)):
        return {int(r[0]): (str(r[2]), bool(r[4])) for r in db.gb_list_ex(limit) or ()}
    return {int(r[0]): (str(r[2]), False) for r in db.gb_list(limit) or ()}


def own_calls() -> list:
    """ the base calls of the stations set up, sorted """
    from cfg.popt_config import POPT_CFG
    return sorted({str(c).upper().split('-')[0] for c in (POPT_CFG.get_stat_CFG_keys() or ()) if str(c).strip()})


def _ids(ids) -> list:
    return list(dict.fromkeys(int(i) for i in ids))


def delete_entries(db, ids, way: str, by: str) -> tuple:
    """ (deleted ids, missing ids) in the order given; the audit line when anything was deleted """
    rows = entry_rows(db)
    deleted, missing = [], []
    for entry_id in _ids(ids):
        if entry_id in rows and db.gb_delete(entry_id) is True:
            deleted.append(entry_id)
        else:
            missing.append(entry_id)
    if deleted:
        audit('gb_delete', way, by, [rows[i][0] for i in deleted])
    return deleted, missing


def pin_entries(db, ids, on: bool, way: str, by: str) -> tuple:
    """ (done ids, missing ids, full): done = has the state now; the audit line names only those changed """
    rows = entry_rows(db)
    done, missing, changed, full = [], [], [], False
    for entry_id in _ids(ids):
        if entry_id not in rows:
            missing.append(entry_id)
        elif rows[entry_id][1] == bool(on):
            done.append(entry_id)
        elif db.gb_pin(entry_id, bool(on)) is True:
            done.append(entry_id)
            changed.append(entry_id)
        elif on:
            full = True                         # GB_PIN_MAX reached (or a table without pins)
        else:
            missing.append(entry_id)
    if changed:
        audit('gb_pin' if on else 'gb_unpin', way, by, [rows[i][0] for i in changed])
    return done, missing, full


def add_entry(db, call: str, text: str, way: str, by: str, keep: int, pinned: bool = False) -> tuple:
    """ (nr, '') or (None, reason): 'call' not an own call, 'text' empty / too long after the SHOUT filter,
        'full' GB_PIN_MAX kept already (pinned), 'db' not written """
    from cli.cli_commands.cli_cmd_guestbook import GB_TEXT_MAX, clean_text
    call = str(call or '').upper().strip()
    if call not in own_calls():
        return None, 'call'
    text = clean_text(text)
    if not text or len(text) > GB_TEXT_MAX:
        return None, 'text'
    if pinned:
        # CORE>GUI-2-15: ask the database first - no pins: 'db'; GB_PIN_MAX kept already: 'full'
        if not callable(getattr(db, 'gb_pin', None)) or not callable(getattr(db, 'gb_pinned_total', None)):
            return None, 'db'
        if int(db.gb_pinned_total() or 0) >= pin_max():
            return None, 'full'
    try:
        extra = {'pinned': True} if pinned else {}          # a database without pins: gb_add has no pinned
        nr = db.gb_add(call, text, datetime.now().replace(microsecond=0), int(keep), **extra)
    except ValueError as ex:                                # e.g. filled up between the check and the write
        log_throttled(logger, logging.WARNING, ('guestbook_add',), f'Guestbook: entry not written: {ex!r}')
        full = pinned and int(db.gb_pinned_total() or 0) >= pin_max()
        return None, 'full' if full else 'db'
    if not nr:
        return None, 'db'
    audit('gb_add', way, by, [call])
    return int(nr), ''


def audit(action: str, way: str, by: str, calls) -> None:
    """ the security audit line of a change (never raises: the change is done, only the line would be lost) """
    calls = list(calls)
    names = sorted({safe_text(str(c), 12) for c in calls})
    try:
        from core.security import get_security
        get_security().audit('guestbook', action, by=safe_text(str(by or 'system'), 40),
                             way=safe_text(str(way or ''), 8), count=len(calls),
                             calls=' '.join(names[:CALLS_MAX]) + (' ...' if len(names) > CALLS_MAX else ''))
    except Exception as ex:     # noqa: BLE001
        log_throttled(logger, logging.ERROR, ('guestbook_audit',), f'Guestbook: audit line failed: {ex!r}')
    logger.info(f'Guestbook: {action} {len(calls)} ({way}, {by or "system"})')
