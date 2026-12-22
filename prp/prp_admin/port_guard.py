# prp/prp_admin/port_guard.py
"""
PRIO 17 P3: protection of the access port with rollback (sketch DEV-PRP/berichte/SKIZZE_P1_P3_FERNKONFIG.md).
Tk-free, Python >= 3.8.

A remote admin who changes the port his own PRP connection runs over (or a port of its group, or the master /
a slave of a Multi-CH TNC) may cut himself off. Like "keep this display resolution?":
  - the change is stored and applied, the old values are kept in memory and in data/prp_rollback.json;
  - the admin connects again over the changed way and confirms (SET_CONFIG op 'confirm');
  - without a confirmation within the time (default 5 min, 2..30 min) the old values come back by themselves,
    also after a restart or a crash of PoPT in between (the file is read at the first tick).

Levels per port key (one table for server, GUI and tests):
  LEVEL_FREE    name, monitor colours
  LEVEL_WARN    T2, T3, N2, PacLen, MaxFrame, TXD, duplex: rollback offered and preselected, not required
  LEVEL_DANGER  every other key (fail-closed, also keys added later): only with rollback

Fail-closed: an unknown access port means every port is one; a rollback that cannot be stored refuses the
change; a rollback that fails is tried again. Values of secret keys are never stored (refused), the log names
ports and keys only, never values.
"""
import json
import logging
import os
import secrets
import threading
import time

from cfg.constant import CFG_data_path
from cfg.log_helpers import log_throttled
from cfg.logger_config import PRP_ADMIN_LOG

logger = PRP_ADMIN_LOG

LEVEL_FREE   = 0
LEVEL_WARN   = 1
LEVEL_DANGER = 2

# = core.port_manager.PORT_DISPLAY_KEYS (taken over live without a port restart; test keeps them equal)
FREE_KEYS = frozenset({'parm_PortName', 'parm_mon_clr_tx', 'parm_mon_clr_rx', 'parm_mon_clr_bg'})
# parm_full_duplex: listed as in the sketch, but locked remotely (R17b, prpAdminMod_config) - the lock wins
WARN_KEYS = frozenset({'parm_T2', 'parm_T2_auto', 'parm_T3', 'parm_N2', 'parm_PacLen', 'parm_MaxFrame',
                       'parm_MaxFrameAuto', 'parm_TXD', 'parm_full_duplex'})

TIMEOUT_DEFAULT = 300       # s (decision DEV-Koordination R32)
TIMEOUT_MIN     = 120
TIMEOUT_MAX     = 1800
MAX_ENTRIES     = 8         # open changes over all stations (one per station)
FILE_NAME       = 'prp_rollback.json'
FILE_VERSION    = 1
_ABSENT         = {'__absent__': True}      # key did not exist before the change

GUARD_REQUIRED = 'access port: confirmation required'
GUARD_BUSY     = 'access port: a change is waiting for its confirmation'


class GuardError(Exception):
    """ refusal with the reason for the remote admin """


def key_level(key) -> int:
    key = str(key)
    if key in FREE_KEYS:
        return LEVEL_FREE
    if key in WARN_KEYS:
        return LEVEL_WARN
    return LEVEL_DANGER


def port_level(keys) -> int:
    return max((key_level(k) for k in keys), default=LEVEL_FREE)


def _base_call(call) -> str:
    return str(call or '').strip().upper().split('-')[0]


def _int_id(port_id):
    try:
        return int(port_id)
    except (TypeError, ValueError):
        return None


def access_ports(core, port_id):
    """ -> set of port ids the PRP connection depends on, or None = unknown (then every port counts).
    The port itself, every member of its port group, the master and the slaves of a Multi-CH TNC. """
    pid = _int_id(port_id)
    if pid is None or pid < 0:
        return None
    try:
        from cfg.popt_config import POPT_CFG
        from core.port_manager import multi_ch_slave_ids
        ids = {pid}
        pm = getattr(core, 'port_manager', None)
        groups = pm.get_port_groups() if pm is not None and hasattr(pm, 'get_port_groups') else {}
        for group in dict(groups or {}).values():
            members = {_int_id(m) for m in getattr(group, 'members', ())}
            if pid in members:
                ids |= {m for m in members if m is not None}
        cfgs = POPT_CFG.get_port_CFGs() or {}
        for port in list(ids):
            cfg = cfgs.get(port) or cfgs.get(str(port)) or {}
            if cfg.get('parm_kiss_multi_ch', False):
                master = _int_id(cfg.get('parm_kiss_multi_master', -1))
                if master is not None and master >= 0:
                    ids.add(master)
        for port in list(ids):
            ids |= {_int_id(s) for s in multi_ch_slave_ids(cfgs, port) if _int_id(s) is not None}
        return ids
    except Exception as ex:        # fail-closed: every port is the access port
        log_throttled(logger, logging.WARNING, 'prp_guard_access',
                      f"PRP port guard: access ports not known ({type(ex).__name__}), every port counts")
        return None


def port_changes(current, new) -> dict:
    """ {port id: {key: (old, new)}} of two port_cfgs sections; old/new _ABSENT if missing on one side """
    out = {}
    current = current if isinstance(current, dict) else {}
    new = new if isinstance(new, dict) else {}
    for pid, new_cfg in new.items():
        port = _int_id(pid)
        old_cfg = current.get(pid, current.get(port, current.get(str(pid))))
        if not isinstance(new_cfg, dict):
            continue
        old_cfg = old_cfg if isinstance(old_cfg, dict) else {}
        diff = {}
        for key in set(old_cfg) | set(new_cfg):
            o = old_cfg[key] if key in old_cfg else _ABSENT
            n = new_cfg[key] if key in new_cfg else _ABSENT
            if o != n:
                diff[str(key)] = (o, n)
        if diff and port is not None:
            out[port] = diff
    return out


def access_level(changes: dict, access) -> tuple:
    """ -> (level, sorted keys 'port.key' on access ports at that level) """
    level, keys = LEVEL_FREE, []
    for pid, diff in changes.items():
        if access is not None and pid not in access:
            continue
        for key in diff:
            lv = key_level(key)
            if lv > level:
                level, keys = lv, []
            if lv == level and lv > LEVEL_FREE:
                keys.append(f'{pid}.{key}')
    return level, sorted(keys)


def check_timeout(value) -> int:
    """ guard timeout in s -> int, GuardError if missing or out of range """
    if isinstance(value, bool):
        raise GuardError('guard: timeout must be a number of seconds')
    try:
        timeout = int(value)
    except (TypeError, ValueError):
        raise GuardError('guard: timeout must be a number of seconds')
    if not TIMEOUT_MIN <= timeout <= TIMEOUT_MAX:
        raise GuardError(f'guard: timeout {TIMEOUT_MIN}..{TIMEOUT_MAX} s')
    return timeout


def _encode(value):
    if value is _ABSENT or value == _ABSENT:
        return dict(_ABSENT)
    from prp.prp_admin.prp_admin_modules.prpAdminMod_config import _cfg_encode
    return _cfg_encode(value)


def _decode(value):
    if value == _ABSENT:
        return _ABSENT
    from prp.prp_admin.prp_admin_modules.prpAdminMod_config import _cfg_decode
    return _cfg_decode(value)


def _is_secret(key) -> bool:
    from prp.prp_admin.prp_admin_modules.prpAdminMod_config import is_secret_key
    return is_secret_key(str(key))


class PortGuard:
    """ open port changes waiting for their confirmation; thread-safe (SET in the port thread, tick in the
    core tasker) """

    def __init__(self, path: str, clock=time.time):
        self._path    = path
        self._clock   = clock
        self._lock    = threading.RLock()
        self._entries = {}          # id -> entry
        self._loaded  = False
        self._failed  = set()       # ids whose rollback failed: GUI told once

    # ------------------------------------------------------------------ file
    def _load(self):
        if self._loaded:
            return
        self._loaded = True
        if not os.path.exists(self._path):
            return
        try:
            with open(self._path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            entries = data.get('entries', {}) if isinstance(data, dict) else None
            if not isinstance(entries, dict):
                raise ValueError('no entries')
            for eid, entry in entries.items():
                if not (isinstance(entry, dict) and isinstance(entry.get('ports'), dict)
                        and isinstance(entry.get('deadline'), (int, float))):
                    raise ValueError('bad entry')
                self._entries[str(eid)] = entry
            if self._entries:
                logger.warning(f"PRP port guard: {len(self._entries)} open port change(s) from before the "
                               f"start, rollback when not confirmed in time")
        except Exception as ex:
            # nothing can be rolled back from a broken file: keep it for the sysop, say it loudly
            self._entries = {}
            bad = self._path + '.bad'
            try:
                os.replace(self._path, bad)
            except OSError:
                bad = self._path
            logger.error(f"PRP port guard: {os.path.basename(self._path)} not readable ({type(ex).__name__}), "
                         f"kept as {os.path.basename(bad)} - no automatic rollback, check the port settings")

    def _save(self):
        """ atomic, 0600; OSError goes to the caller """
        if not self._entries:
            if os.path.exists(self._path):
                os.remove(self._path)
            return
        tmp = self._path + '.tmp'
        data = json.dumps({'version': FILE_VERSION, 'entries': self._entries}, ensure_ascii=True, indent=1)
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
        except BaseException:
            try:
                os.remove(tmp)
            except OSError:  # cleanup only: the write error below is raised and logged by the caller
                pass
            raise
        os.replace(tmp, self._path)
        try:
            os.chmod(self._path, 0o600)
        except OSError as ex:
            # the file was created 0600 (os.open above); a failing chmod only means older, looser rights stay
            logger.warning(f"PRP port guard: rights of {self._path} not set to 0600 ({type(ex).__name__}: {ex})")

    def locked(self):
        """ held by a remote port SET from the check to the stored change (no tick or other SET in between) """
        return self._lock

    # ------------------------------------------------------------------ queries
    def busy_ports(self) -> set:
        with self._lock:
            self._load()
            return {int(p) for e in self._entries.values() for p in e['ports']}

    def pending(self, call) -> list:
        """ open changes of a station: [{id, deadline, remaining, ports}] """
        base = _base_call(call)
        now = self._clock()
        with self._lock:
            self._load()
            return [{'id': eid, 'deadline': int(e['deadline']), 'remaining': max(0, int(e['deadline'] - now)),
                     'ports': sorted(int(p) for p in e['ports'])}
                    for eid, e in sorted(self._entries.items()) if e.get('call') == base]

    # ------------------------------------------------------------------ open / confirm
    def open(self, call, timeout, changes: dict) -> dict:
        """ stores the rollback of changes ({port: {key: (old, new)}}) BEFORE the change is written.
        -> {id, deadline}; GuardError if busy, full, a secret key or the file cannot be written. """
        base = _base_call(call)
        timeout = check_timeout(timeout)
        if not base:
            raise GuardError('guard: station unknown')
        if not changes:
            raise GuardError('guard: nothing to protect')
        for diff in changes.values():
            for key in diff:
                if _is_secret(key):
                    raise GuardError(f'guard: {key} cannot be protected (secret)')
        with self._lock:
            self._load()
            if any(e.get('call') == base for e in self._entries.values()):
                raise GuardError(GUARD_BUSY)
            if len(self._entries) >= MAX_ENTRIES:
                raise GuardError('guard: too many open changes')
            busy = self.busy_ports() & set(changes)
            if busy:
                raise GuardError(GUARD_BUSY)
            eid = secrets.token_hex(6)
            now = self._clock()
            entry = {'id': eid, 'call': base, 'created': now, 'deadline': now + timeout, 'timeout': timeout,
                     'ports': {str(pid): {key: {'old': _encode(o), 'new': _encode(n)}
                                          for key, (o, n) in diff.items()}
                               for pid, diff in changes.items()}}
            self._entries[eid] = entry
            try:
                self._save()
            except Exception as ex:       # fail-closed: without a stored rollback no change
                self._entries.pop(eid, None)
                log_throttled(logger, logging.ERROR, 'prp_guard_save',
                              f"PRP port guard: rollback not storable ({type(ex).__name__}), change refused")
                raise GuardError('guard: rollback cannot be stored, nothing changed')
            logger.info(f"PRP port guard: change {eid} by {base} on port(s) "
                        f"{sorted(changes)} ({', '.join(sorted(k for d in changes.values() for k in d))}), "
                        f"rollback in {timeout} s")
            return {'id': eid, 'deadline': int(entry['deadline']), 'timeout': timeout}

    def cancel(self, eid):
        """ the change was not written after all: forget the rollback """
        with self._lock:
            if self._entries.pop(str(eid), None) is not None:
                try:
                    self._save()
                except Exception as ex:
                    log_throttled(logger, logging.ERROR, 'prp_guard_save',
                                  f"PRP port guard: file not writable ({type(ex).__name__})")

    def confirm(self, call, eid) -> str:
        """ -> '' if confirmed, else the reason. Only the station that made the change. """
        base = _base_call(call)
        with self._lock:
            self._load()
            entry = self._entries.get(str(eid))
            if entry is None or entry.get('call') != base:
                return 'confirm: no open change with this id for this station'
            if self._clock() > entry['deadline']:
                return 'confirm: too late, the change is being rolled back'
            self._entries.pop(str(eid))
            try:
                self._save()
            except Exception as ex:
                # the entry stays in the file: after a restart it would be rolled back - keep it open
                self._entries[str(eid)] = entry
                log_throttled(logger, logging.ERROR, 'prp_guard_save',
                              f"PRP port guard: confirmation not storable ({type(ex).__name__})")
                return 'confirm: cannot be stored, try again'
            logger.info(f"PRP port guard: change {eid} by {base} confirmed")
            return ''

    # ------------------------------------------------------------------ rollback
    def tick(self, core, cfg=None) -> list:
        """ rolls back every change past its deadline -> list of rolled back ids """
        done = []
        with self._lock:
            self._load()
            now = self._clock()
            due = [eid for eid, e in self._entries.items() if now > e['deadline']]
        for eid in due:
            try:
                if self._rollback(core, cfg, eid):
                    done.append(eid)
            except Exception as ex:      # keep the entry, try again at the next tick until it works
                log_throttled(logger, logging.ERROR, ('prp_guard_rollback', eid),
                              f"PRP port guard: rollback of {eid} failed ({type(ex).__name__}), trying again")
                if eid not in self._failed:
                    self._failed.add(eid)
                    entry = self._entries.get(eid, {})
                    _gui_msg(core, 'prpa_guard_rollback_failed',
                             ', '.join(sorted(entry.get('ports', {}))), entry.get('call', ''))
            else:
                self._failed.discard(eid)
        return done

    def _rollback(self, core, cfg, eid) -> bool:
        if cfg is None:
            from cfg.popt_config import POPT_CFG
            cfg = POPT_CFG
        with self._lock:
            entry = self._entries.get(eid)
            if entry is None:
                return False
            restored, skipped = {}, []
            for pid_s, keys in entry['ports'].items():
                pid = int(pid_s)
                current = dict(cfg.get_port_CFG_fm_id(pid) or {})
                if all(_decode(v['old']) == current.get(k, _ABSENT) for k, v in keys.items()):
                    # old values in memory already: an earlier try of this rollback set them, but saving or
                    # applying failed (SECURITY>PRP-18 MUSS-1) -> save and apply again, nothing to change
                    restored[pid] = None
                    continue
                if any(_decode(v['new']) != current.get(k, _ABSENT) for k, v in keys.items()):
                    # neither the new nor the old values: changed again locally, the local change wins (P3 7.)
                    skipped.append(pid)
                    continue
                for key, val in keys.items():
                    old = _decode(val['old'])
                    if old is _ABSENT:
                        current.pop(key, None)
                    else:
                        current[key] = old
                restored[pid] = current
            for pid, port_cfg in restored.items():
                if port_cfg is not None and cfg.set_port_CFG_fm_id(pid, port_cfg) is False:
                    # NIT-1: not taken -> an error, the entry stays and the next tick tries again
                    raise RuntimeError(f'port {pid}: old settings not taken')
            if restored:
                cfg.save_PORT_CFG_to_file()
            # the entry goes only after the ports are back and saved; apply below cannot fail (logs, reinit)
            self._entries.pop(eid, None)
            try:
                self._save()
            except Exception as ex:
                # the ports are back and saved already; a stale file entry finds the old values at the next
                # start and is applied once more (MUSS-1 path), which changes nothing
                log_throttled(logger, logging.ERROR, 'prp_guard_save',
                              f"PRP port guard: file not writable after rollback ({type(ex).__name__})")
        if skipped:
            logger.warning(f"PRP port guard: change {eid}: port(s) {sorted(skipped)} changed locally meanwhile, "
                           f"rollback dropped there")
        if restored:
            applied = apply_ports(core, sorted(restored))
            logger.warning(f"PRP port guard: change {eid} by {entry.get('call')} not confirmed in time, "
                           f"port(s) {sorted(restored)} rolled back ({applied})")
            _notify(core, entry, sorted(restored))
        return True


def apply_ports(core, port_ids, schedule=None) -> dict:
    """ stored port settings -> running ports: {port id: 'none'|'live'|'reinit'|'stored'}.
    schedule(name, action): start a port restart later (after the answer went out); default at once. """
    result = {}
    pm = getattr(core, 'port_manager', None) if core is not None else None
    for pid in port_ids:
        if pm is None or not hasattr(pm, 'apply_port_cfg'):
            result[pid] = 'stored'
            continue
        try:
            res = pm.apply_port_cfg(pid)
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('prp_guard_apply', pid),
                          f"PRP: port {pid} apply failed ({type(ex).__name__}), restarting the port")
            res = 'reinit'
        if res == 'reinit':
            action = (lambda p=pid: pm.reinit_port(p))
            if schedule is not None:
                schedule(f'reinit_port_{pid}', action)
            else:
                action()
        result[pid] = res
    return result


def _notify(core, entry, ports):
    """ local GUI/monitor and the security audit (no values) """
    try:
        sec = core.get_security() if core is not None and hasattr(core, 'get_security') else None
        if sec is not None:
            sec.audit('prp', 'port_rollback', call=entry.get('call', ''), ports=','.join(map(str, ports)),
                      change=entry.get('id', ''))
    except Exception as ex:
        log_throttled(logger, logging.WARNING, 'prp_guard_audit',
                      f"PRP port guard: security audit failed ({type(ex).__name__})")
    _gui_msg(core, 'prpa_guard_rolled_back', ', '.join(map(str, ports)), entry.get('call', ''))


def _gui_msg(core, key, *args):
    """ system message to the local GUI (none without GUI); never raises """
    try:
        api = getattr(core, 'api', None)
        if api is not None and hasattr(api, 'sysmsg_to_gui'):
            from cfg.popt_config import POPT_CFG
            from fnc.str_fnc import get_strTab
            api.sysmsg_to_gui(get_strTab(key, POPT_CFG.get_guiCFG_language()).format(*args))
    except Exception as ex:
        log_throttled(logger, logging.WARNING, 'prp_guard_notify',
                      f"PRP port guard: GUI message failed ({type(ex).__name__})")


GUARD = PortGuard(os.path.join(CFG_data_path, FILE_NAME))


def guard_task(core):
    """ 1 s task of the core tasker """
    GUARD.tick(core)


__all__ = ('LEVEL_FREE', 'LEVEL_WARN', 'LEVEL_DANGER', 'FREE_KEYS', 'WARN_KEYS', 'TIMEOUT_DEFAULT',
           'TIMEOUT_MIN', 'TIMEOUT_MAX', 'GUARD', 'GUARD_BUSY', 'GUARD_REQUIRED', 'GuardError', 'PortGuard',
           'access_level', 'access_ports', 'apply_ports', 'check_timeout', 'guard_task', 'key_level',
           'port_changes', 'port_level')
