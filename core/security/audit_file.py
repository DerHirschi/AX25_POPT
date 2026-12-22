"""
Audit records (A5) in one format for the running engine and for local tools without it.

    from core.security.audit_file import audit_offline
    audit_offline('web_sys', 'gui_pw_set', call='MD1ABC', by='console', role='admin')   -> bool

audit_offline is for local console tools (core/console_access: --set-password, --set-level) that run while
the security engine is not started: NullSecurity drops audit records. It appends one line to the same archive
file the engine writes (data/security/audit_YYYY-MM.jsonl), same record format (make_audit_entry), owner-only
(0600, folder 0700, no symlink followed). PoPT may run at the same time: one O_APPEND write of the whole line
(plus flock where there is one), so lines of both writers never mix. Never raises; False when not written
(logged, throttled). Never pass secrets: keys that look like one are dropped, values are cut.
"""
import json
import logging
import os
import time

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from core.security.bans import hot_ip, norm_ip
from core.security.store import make_private_dir, month_key, _open_private

AUDIT_MAX_DETAIL = 16           # detail keys per audit record
AUDIT_MAX_VALUE = 200           # characters per detail value
AUDIT_SECRET_WORDS = ('pass', 'pw', 'secret', 'token', 'cookie', 'key', 'hash', 'salt', 'otp', 'code', 'session',
                      'sid', 'auth')

try:
    import fcntl
except ImportError:             # Windows: O_APPEND alone
    fcntl = None


def make_audit_entry(service: str, action: str, call: str = '', ip='', t: float = None, **detail) -> dict:
    """ the audit record: {'t', 'service', 'action', 'call', 'ip'[, 'detail']}; secret-like keys dropped """
    ip = hot_ip(ip) or ''
    ent = {'t': time.time() if t is None else t, 'service': str(service)[:32], 'action': str(action)[:40],
           'call': str(call or '')[:12], 'ip': str(norm_ip(ip) or ip) if ip else ''}
    clean = {}
    for key, val in list(detail.items())[:AUDIT_MAX_DETAIL]:
        key = str(key)[:32]
        if any(word in key.lower() for word in AUDIT_SECRET_WORDS):
            continue
        if not isinstance(val, (bool, int, float)) and val is not None:
            val = str(val)[:AUDIT_MAX_VALUE]
        clean[key] = val
    if clean:
        ent['detail'] = clean
    return ent


def default_path() -> str:
    from cfg.constant import CFG_data_path
    return os.path.join(CFG_data_path, 'security')


def audit_offline(service: str, action: str, call: str = '', by: str = 'console', path: str = None,
                  clock=time.time, **detail) -> bool:
    """ one audit line without the engine (local console tools). True = written. Never raises. """
    try:
        ent = make_audit_entry(service, action, call, '', t=clock(), by=by, **detail)
        data = (json.dumps(ent, separators=(',', ':'), ensure_ascii=False, default=str) + '\n').encode('utf-8')
        folder = path or default_path()
        make_private_dir(folder)
        fname = os.path.join(folder, f'audit_{month_key(ent["t"])}.jsonl')
        fd = _open_private(fname, os.O_WRONLY | os.O_CREAT | os.O_APPEND)
        try:
            if fcntl is not None:
                fcntl.flock(fd, fcntl.LOCK_EX)
            written = 0
            while written < len(data):          # one line, appended as a whole
                written += os.write(fd, data[written:])
            os.fsync(fd)
        finally:
            os.close(fd)                        # also releases the flock
        logger.info(f"Security audit (offline): {ent['service']} {ent['action']}"
                    f"{' by ' + ent['call'] if ent['call'] else ''}")
        return True
    except Exception as ex:
        log_throttled(logger, logging.ERROR, ('sec_audit_offline', type(ex).__name__),
                      f'Security: offline audit not written ({type(ex).__name__})')
        return False
