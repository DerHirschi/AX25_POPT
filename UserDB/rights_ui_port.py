"""
S2 facade of the rights levels (core/ui_port/REGISTRIEREN.md; Fern-S2, KOORDINATION>RECHTE-35): what the rights
level editor (gui/guiRightLevelEditor.py) needs from the User-DB, without touching USER_DB itself. The levels and
the global rights are config areas (right_level_tab, glb_rights): the window writes them with cfg.set/cfg.set_many.

    query   rights.level_calls(level)           sorted calls whose entry has this level (asked before a rename or
                                                a delete: who is affected)
    query   rights.report(levels, glb_rights)   who gets rights through 'all' (core.rights.legacy.all_report) for
                                                the levels and global rights as the window shows them
    command rights.level_rename(old, new)       every entry with level old gets new; the User-DB is saved soon
    command rights.level_clear(level)           a deleted level: its entries get 'not set'; saved soon
    command rights.block_list_set(calls)        the rights block list (glb_rights['block_list'], A23) as a whole:
                                                checked, never an own call, saved before the answer, audited
                                                with added/removed (R62b, KOORDINATION>RECHTE-43)

All admin and local only (rights are security relevant; a network release is DEV-Security's, S3). Tk-free.
"""
import copy
import logging
import os
import re

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from core.rights.legacy import all_report
from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import query

LEVEL_MAX = 64          # characters of a level name


def _level(value, name='level') -> str:
    """ a level name as the window sends it: a non-empty text without control characters """
    text = value.strip() if isinstance(value, str) else ''
    if not text or len(text) > LEVEL_MAX or not text.isprintable():
        raise ValueError(f'{name}: 1-{LEVEL_MAX} printable characters')
    return text


def _udb(core):
    udb = core.get_userDB()
    if udb is None:
        raise JobFailed('no User-DB')
    return udb


def _save_soon(udb):
    from UserDB.UserDBmain import save_soon
    save_soon(udb)


@query('rights.level_calls', role='admin', args={'level': str}, local_only=True)
def _level_calls(core, level):
    """ the calls (sorted) whose User-DB entry has this rights level """
    return [str(call) for call in _udb(core).get_calls_by_right_level(_level(level))]


@query('rights.report', role='admin', args={'levels': dict, 'glb_rights': dict}, local_only=True)
def _report(core, levels, glb_rights):
    """ who gets rights through 'all' with these levels and global rights: {'no_login': [[call, level]],
        'with_login': [[call, level]], 'default': [default level, entries without own rights]} """
    entries = getattr(_udb(core), 'db', None)
    report = all_report(levels, glb_rights, entries if isinstance(entries, dict) else {})
    return {'no_login': [[str(c), str(n)] for c, n in report['no_login']],
            'with_login': [[str(c), str(n)] for c, n in report['with_login']],
            'default': [str(report['default'][0]), int(report['default'][1])]}


@command('rights.level_rename', role='admin', slow=True, local_only=True, key='old',
         args={'old': str, 'new': str})
def _level_rename(core, old, new):
    """ every User-DB entry with level old gets level new; the User-DB is saved soon """
    old, new = _level(old, 'old'), _level(new, 'new')
    udb = _udb(core)
    udb.rename_right_level(old_level_name=old, new_level_name=new)
    _save_soon(udb)


@command('rights.level_clear', role='admin', slow=True, local_only=True, key='level', args={'level': str})
def _level_clear(core, level):
    """ a deleted level: the entries that had it get 'not set' (base call or default level); saved soon """
    udb = _udb(core)
    udb.clear_right_level(_level(level))
    _save_soon(udb)


# == R62b (KOORDINATION>RECHTE-43, SECURITY conditions 1-5): the rights block list over the facade ==============
BLOCK_LIST_MAX = 1000       # entries (NET_MAX_ITEMS; the list is local only anyway)
AUDIT_CALLS_MAX = 50        # calls per side (added / removed) in the audit entry
CALL_TEXT_MAX = 16          # characters of one entry before it is checked at all
SAVE_WAIT_S = 10            # seconds the answer waits for the main config on disk
_CALL_CHARS = re.compile(r'^[A-Z0-9-]+$')


def _valid_call(call: str) -> bool:
    """ the rule of core.wizard.checks.is_valid_call (that module is the local GUI's and the consoles', not the
        facade's: tests/test_rights_set_level_h3.py): ASCII A-Z/0-9, at most one SSID, validate_ax25Call """
    from fnc.ax25_fnc import validate_ax25Call
    if not call or call.count('-') > 1 or not _CALL_CHARS.match(call):
        return False
    try:
        return bool(validate_ax25Call(call))
    except (ValueError, TypeError):
        return False


def _block_entries(calls, own_calls) -> list:
    """ the entries as the list keeps them: upper case, first occurrence kept. A bad entry -> JobFailed with the
        reason and its position (1-based) only - never the entry itself (Security condition 4) """
    if len(calls) > BLOCK_LIST_MAX:
        raise JobFailed(f'block list: at most {BLOCK_LIST_MAX} entries')
    own = {str(c).upper().split('-')[0] for c in own_calls if c}
    out = []
    for pos, item in enumerate(calls, 1):
        if not isinstance(item, str):
            raise JobFailed(f'block list entry {pos}: not a text')
        call = item.strip().upper()
        if not call or len(call) > CALL_TEXT_MAX or not _valid_call(call):
            raise JobFailed(f'block list entry {pos}: no valid call')
        if call.split('-')[0] in own:
            raise JobFailed(f'block list entry {pos}: an own call (it would lock the sysop out)')
        if call not in out:
            out.append(call)
    return out


def _popt_cfg():
    from cfg.popt_config import POPT_CFG
    return POPT_CFG


def _stat(path):
    try:
        st = os.stat(path)
    except OSError:
        return None
    return st.st_ino, st.st_mtime_ns, st.st_size


def _store_glb(cfg, glb: dict) -> str:
    """ glb_rights into the main config and on disk before the answer (like the local console's
        --rights-block); '' = written, else the reason """
    from cfg.constant import CFG_data_path, CFG_MAIN_data_file
    main_file = CFG_data_path + CFG_MAIN_data_file
    before = _stat(main_file)
    cfg.set_global_rights(glb)
    cfg.save_MAIN_CFG_to_file()
    if not cfg.flush_saves(SAVE_WAIT_S):
        return 'main config not written in time (see log)'
    after = _stat(main_file)
    if after is None or after == before:
        return 'main config not written (see log)'
    return ''


def _audit_block_list(core, added, removed):
    """ one entry: added and removed only, each cut to AUDIT_CALLS_MAX; never raises (the list is saved) """
    try:
        get = getattr(core, 'get_security', None)
        security = get() if callable(get) else None
        if security is None:
            from core.security import get_security
            security = get_security()
        security.audit('rights', 'block_list_set', added=list(added)[:AUDIT_CALLS_MAX],
                       removed=list(removed)[:AUDIT_CALLS_MAX])
    except Exception as ex:     # noqa: BLE001 - the change is saved; the loss of its audit goes to the log
        log_throttled(logger, logging.WARNING, ('rights_block_list_set', 'audit', type(ex).__name__),
                      f'Rights block list: change saved, security audit failed ({type(ex).__name__})')


@command('rights.block_list_set', role='admin', slow=True, local_only=True, key='', result=True,
         args={'calls': list})
def _block_list_set(core, calls):
    """ the rights block list as a whole (blocks remote access, PRP, telnet, web/GUI login of these calls).
        Saved to disk before the answer - an added call is a withdrawal (Security condition 2); a failed save is
        JobFailed and the list in force stays the old one (B-0318). -> {'calls', 'added', 'removed'} """
    cfg = _popt_cfg()
    new = _block_entries(calls, cfg.get_stat_CFG_keys())
    old_glb = copy.deepcopy(cfg.global_rights)
    old = [str(c).upper() for c in (old_glb.get('block_list') or [])]
    added = [c for c in new if c not in old]
    removed = [c for c in old if c not in new]
    if not added and not removed:
        return {'calls': old, 'added': [], 'removed': []}
    glb = copy.deepcopy(old_glb)
    glb['block_list'] = new
    try:
        error = _store_glb(cfg, glb)
    except Exception as ex:
        error = type(ex).__name__
        log_throttled(logger, logging.ERROR, ('rights_block_list_set', 'save', error),
                      f'Rights block list: not saved ({error}), the old list stays', exc_info=True)
    if error:
        try:
            cfg.set_global_rights(old_glb)
        except Exception as ex:     # noqa: BLE001 - reported below as not saved anyway
            log_throttled(logger, logging.ERROR, ('rights_block_list_set', 'restore', type(ex).__name__),
                          f'Rights block list: old list not restored ({type(ex).__name__})')
        raise JobFailed(f'block list not saved: {error}')
    _audit_block_list(core, added, removed)
    return {'calls': new, 'added': added, 'removed': removed}
