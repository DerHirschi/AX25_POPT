"""
S2 facade of the rights levels (core/ui_port/REGISTRIEREN.md; Fern-S2, KOORDINATION>RECHTE-35): what the rights
level editor (gui/guiRightLevelEditor.py) needs from the User-DB, without touching USER_DB itself. The levels and
the global rights are config areas (right_level_tab, glb_rights): the window writes them with cfg.set/cfg.set_many.

    query   rights.level_calls(level)           sorted calls whose entry has this level (asked before a rename or
                                                a delete: who is affected)
    query   rights.report(levels, glb_rights)   who gets rights through 'all' (core.rights.legacy.all_report) for
                                                the levels and global rights as the window shows them
    query   rights.function_right(call, name)   bool: the call would have this function right (FUNCTION_RIGHTS,
                                                e.g. gpio_read) after the login - its own rights included, which
                                                userdb.access does not show (setup check, R72 PRIO 106)
    command rights.level_rename(old, new)       every entry with level old gets new (a level of the table, or the
                                                new name of old: level_rename_target_error); saved soon;
                                                audited (level_renamed: old, new, changed calls, by)
    command rights.level_clear(level)           a deleted level: its entries get 'not set'; saved soon;
                                                audited (level_cleared: level, changed calls, by)
    command rights.block_list_set(calls)        the rights block list (glb_rights['block_list'], A23) as a whole:
                                                checked, never an own call, saved before the answer, audited
                                                with added/removed (R62b, KOORDINATION>RECHTE-43)
    apply_block_list(calls, origin=, audit_calls=, mode=)  the same as a core function (the config import, R63;
                                                mode 'add': union under the config lock)

All admin and local only (rights are security relevant; a network release is DEV-Security's, S3). Tk-free.
"""
import copy
import logging
import os
import re
from types import SimpleNamespace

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


def _actor() -> str:
    """ R68 (KOORDINATION, CORE-61 pattern): who runs the command, for the audit only - 'CALL (role)', 'local',
    'console'; 'system' outside a UI or CLI command, and where the core has no actor module yet. Never read for
    rights. """
    try:
        from core.ui_port.actor import current
    except ImportError:
        return 'system'
    try:
        return current() or 'system'
    except Exception:       # noqa: BLE001 - only the audit text; never stops the command
        return 'system'


def _audit_level(core, action: str, changed, **detail):
    """ one entry per rename/clear; never raises (the User-DB is changed already). changed: the calls whose
    entry changed, cut to AUDIT_CALLS_MAX, with their number """
    calls = [str(c) for c in (changed if isinstance(changed, (list, tuple)) else [])]
    try:
        _get_security(core).audit('rights', action, by=_actor(), n_calls=len(calls),
                                  calls=calls[:AUDIT_CALLS_MAX], **detail)
    except Exception as ex:     # noqa: BLE001 - the change is made; the loss of its audit goes to the log
        log_throttled(logger, logging.WARNING, ('rights_' + action, 'audit', type(ex).__name__),
                      f'Rights levels: {action} done, security audit failed ({type(ex).__name__})')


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


@query('rights.function_right', role='admin', args={'call': str, 'name': str}, local_only=True)
def _function_right(core, call, name):
    """ True if this call gets the function right name with the login (is_cli_right(call, name, True), the check
        of prp_gpio/wiring.make_has_right): level, own rights of the entry, block list. Only the names of
        core.rights FUNCTION_RIGHTS (no CLI command), a valid call; else ValueError. Never writes. """
    from core.rights.registry import FUNCTION_RIGHTS
    if not isinstance(name, str) or name not in FUNCTION_RIGHTS:
        raise ValueError('name: a function right (FUNCTION_RIGHTS)')
    text = call.strip().upper() if isinstance(call, str) else ''
    if not _valid_call(text):
        raise ValueError('call: not a valid call')
    from UserDB.rights_manager import PRPRightsManager
    rights = PRPRightsManager(SimpleNamespace(userDB=_udb(core)))
    return rights.is_cli_right(text, name, True) is True


@command('rights.level_rename', role='admin', slow=True, local_only=True, key='old',
         args={'old': str, 'new': str})
def _level_rename(core, old, new):
    """ every User-DB entry with level old gets level new; the User-DB is saved soon """
    old, new = _level(old, 'old'), _level(new, 'new')
    from UserDB.rights_manager import level_rename_target_error
    error = level_rename_target_error(old, new)     # R80 (KOORDINATION>RECHTE-57): local and remote the same
    if error:
        raise ValueError(f'new: {error}')
    udb = _udb(core)
    changed = udb.rename_right_level(old_level_name=old, new_level_name=new)
    _save_soon(udb)
    _audit_level(core, 'level_renamed', changed, old=old, new=new)


@command('rights.level_clear', role='admin', slow=True, local_only=True, key='level', args={'level': str})
def _level_clear(core, level):
    """ a deleted level: the entries that had it get 'not set' (base call or default level); saved soon """
    level = _level(level)
    udb = _udb(core)
    changed = udb.clear_right_level(level)
    _save_soon(udb)
    _audit_level(core, 'level_cleared', changed, level=level)


# == R62b (KOORDINATION>RECHTE-43, SECURITY conditions 1-5): the rights block list over the facade ==============
BLOCK_LIST_MAX = 1000       # entries (NET_MAX_ITEMS; the list is local only anyway)
AUDIT_CALLS_MAX = 50        # calls per side (added / removed) in the audit entry
CALL_TEXT_MAX = 16          # characters of one entry before it is checked at all
SAVE_WAIT_S = 10            # seconds the answer waits for the main config on disk
_CALL_CHARS = re.compile(r'[A-Z0-9-]+')           # fullmatch: no '\n' (R73)


def _valid_call(call: str) -> bool:
    """ the rule of core.wizard.checks.is_valid_call (that module is the local GUI's and the consoles', not the
        facade's: tests/test_rights_set_level_h3.py): ASCII A-Z/0-9, at most one SSID, validate_ax25Call """
    from fnc.ax25_fnc import validate_ax25Call
    if not call or call.count('-') > 1 or not _CALL_CHARS.fullmatch(call):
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


def _store_glb(cfg, glb: dict) -> str:
    """ the main config (glb_rights already set in memory, under the config lock: apply_block_list) on disk before
        the answer (like the local console's --rights-block); '' = written, else the reason. Not under the config
        lock: flush_saves waits for the writer thread, which takes it. glb: what was set (for test doubles) """
    from cfg.constant import CFG_data_path, CFG_MAIN_data_file
    from core.console_files import unchanged_saves
    main_file = CFG_data_path + CFG_MAIN_data_file
    before, skipped0 = _stat(main_file), unchanged_saves(cfg)
    cfg.save_MAIN_CFG_to_file()
    if not cfg.flush_saves(SAVE_WAIT_S):
        return 'main config not written in time (see log)'
    after = _stat(main_file)
    if after is not None and after == before:
        # the same bytes in the file already: S4 left the save out - done (KOORDINATION>CORE-249)
        skipped = unchanged_saves(cfg)
        if skipped0 is not None and skipped is not None and skipped > skipped0:
            return ''
    if after is None or after == before:
        return 'main config not written (see log)'
    return ''


def _stat(path):
    try:
        st = os.stat(path)
    except OSError:
        return None
    return st.st_ino, st.st_mtime_ns, st.st_size


ORIGIN_MAX = 16             # characters of the origin in the audit (cfg_import, gui, ...)


def _get_security(core):
    get = getattr(core, 'get_security', None)
    security = get() if callable(get) else None
    if security is None:
        from core.security import get_security
        security = get_security()
    return security


def _audit_block_list(core, added, removed, origin: str = '', audit_calls: bool = True):
    """ one entry; never raises (the list is saved). audit_calls: added and removed, each cut to AUDIT_CALLS_MAX;
        else only origin, n_added and n_removed (a config import: no call of the file into the audit) """
    try:
        if audit_calls:
            detail = {'added': list(added)[:AUDIT_CALLS_MAX], 'removed': list(removed)[:AUDIT_CALLS_MAX]}
        else:
            detail = {'origin': origin, 'n_added': len(added), 'n_removed': len(removed)}
        _get_security(core).audit('rights', 'block_list_set', **detail)
    except Exception as ex:     # noqa: BLE001 - the change is saved; the loss of its audit goes to the log
        log_throttled(logger, logging.WARNING, ('rights_block_list_set', 'audit', type(ex).__name__),
                      f'Rights block list: change saved, security audit failed ({type(ex).__name__})')


def _origin(value) -> str:
    text = value if isinstance(value, str) else ''
    if not text or len(text) > ORIGIN_MAX or not all(c.isalnum() or c in '_-.' for c in text):
        raise ValueError(f'origin: 1-{ORIGIN_MAX} characters A-Z, 0-9, _-.')
    return text


MODES = ('replace', 'add')


class _NoLock:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _cfg_lock(cfg):
    """ the lock of POPT_CFG (an RLock, also held by set_global_rights and the console's writes) """
    lock = getattr(cfg, '_cfg_lock', None)
    return lock if lock is not None else _NoLock()


def _block_list_of(cfg) -> list:
    return [str(c).upper() for c in ((cfg.global_rights or {}).get('block_list') or [])]


def _restore(cfg, added, removed):
    """ a failed save: only this change is taken back, on the list as it is now (a block set meanwhile stays) """
    try:
        with _cfg_lock(cfg):
            glb = copy.deepcopy(cfg.global_rights)
            now = [str(c).upper() for c in (glb.get('block_list') or [])]
            glb['block_list'] = [c for c in now if c not in added] + [c for c in removed if c not in now]
            cfg.set_global_rights(glb)
    except Exception as ex:     # noqa: BLE001 - reported as not saved anyway
        log_throttled(logger, logging.ERROR, ('rights_block_list_set', 'restore', type(ex).__name__),
                      f'Rights block list: old list not restored ({type(ex).__name__})')


def apply_block_list(calls, *, origin, audit_calls=True, core=None, mode='replace') -> dict:
    """ R63 (KOORDINATION>RECHTE-44, CONFIG>KOORDINATION-190): the rights block list from calls - the core function
        of rights.block_list_set, also for the config import (cfg/cfg_transfer.py).
        mode 'replace' (default): the list becomes calls. 'add' (SECURITY 316): the union of the list as it is
        when it is written and calls - built under the config lock, so a block set meanwhile (console) stays;
        'add' never removes.
        Checked like the command (_block_entries: at most BLOCK_LIST_MAX - also for the union -, never an own call,
        a bad entry -> JobFailed with its position only); read, union and set in memory under the config lock,
        then saved to disk before it returns; a failed or raising save -> JobFailed and this change is taken back
        (B-0318). Exactly one audit entry when the list changed: audit_calls True -> added/removed (cut), False ->
        origin, n_added, n_removed only. Unchanged: nothing written, no audit.
        origin: who applies it ('gui', 'cfg_import'). core: for its security system (None: core.security).
        -> {'calls', 'added', 'removed'} """
    origin = _origin(origin)
    if mode not in MODES:
        raise ValueError(f"mode: one of {', '.join(MODES)}")
    if not isinstance(calls, (list, tuple)):
        raise JobFailed('block list: a list of calls')
    cfg = _popt_cfg()
    given = _block_entries(list(calls), cfg.get_stat_CFG_keys())
    with _cfg_lock(cfg):
        old = _block_list_of(cfg)
        new = old + [c for c in given if c not in old] if mode == 'add' else given
        if len(new) > BLOCK_LIST_MAX:
            raise JobFailed(f'block list: at most {BLOCK_LIST_MAX} entries')
        added = [c for c in new if c not in old]
        removed = [c for c in old if c not in new]
        if not added and not removed:
            return {'calls': old, 'added': [], 'removed': []}
        glb = copy.deepcopy(cfg.global_rights)
        glb['block_list'] = new
        cfg.set_global_rights(glb)
    try:
        error = _store_glb(cfg, glb)
    except Exception as ex:
        error = type(ex).__name__
        log_throttled(logger, logging.ERROR, ('rights_block_list_set', 'save', error),
                      f'Rights block list: not saved ({error}), the old list stays', exc_info=True)
    if error:
        _restore(cfg, added, removed)
        raise JobFailed(f'block list not saved: {error}')
    _audit_block_list(core, added, removed, origin=origin, audit_calls=bool(audit_calls))
    return {'calls': new, 'added': added, 'removed': removed}


@command('rights.block_list_set', role='admin', slow=True, local_only=True, key='', result=True,
         args={'calls': list})
def _block_list_set(core, calls):
    """ the rights block list as a whole (blocks remote access, PRP, telnet, web/GUI login of these calls).
        Saved to disk before the answer - an added call is a withdrawal (Security condition 2); a failed save is
        JobFailed and the list in force stays the old one (B-0318). -> {'calls', 'added', 'removed'}
        (apply_block_list, the calls into the audit) """
    return apply_block_list(calls, origin='gui', audit_calls=True, core=core)
