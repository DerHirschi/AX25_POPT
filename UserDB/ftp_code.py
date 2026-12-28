"""
PRIO 145 F3 (FILETRANSFER>USERDB-5/6/8, RECHTE>FILETRANSFER-2, KOORDINATION): the secret of the one-time code login
of FTP over IP over AX.25 (doc/protokolle/ftp_ipoax25.md §3). Tk-free. The form is the FTP server's
(FILETRANSFER>USERDB-8, ftp_auth.py): it reckons with the raw secret, so it is stored readable, not hashed.

User-DB fields of the BASE call only (local only: never in sync/UDS, export, snapshot, the remote GUI, the log,
never copied to another entry):
  ftp_code_secret  str or None - hex, exactly 40 characters = 20 random bytes; None: no code login
  ftp_code_set     str or None - when it was made, ISO, UTC

ftp_code_make(base) -> the 20 new bytes (saved at once, an old secret is gone; the entry made if missing;
ValueError for a call that is not a base call); ftp_code_delete(base) -> None (both fields None, no error without
an entry); ftp_code_secret_of(base) -> the 20 bytes, None for no entry, no or a broken value (WARNING without the
value) or a blocked call; ftp_code_state(base) says whether, never what. Every change is audited without the value.
The facade is DEV-FileTransfer's (ftp/ftp_ui_port.py, FILETRANSFER>USERDB-7).
"""
import logging
import re
import secrets
from datetime import datetime, timezone

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

SECRET_FIELD = 'ftp_code_secret'
SET_FIELD = 'ftp_code_set'
SECRET_BYTES = 20
SECRET_CHARS = 40
_HEX_RE = re.compile(r'[0-9a-fA-F]{%d}' % SECRET_CHARS)
_BASE_RE = re.compile(r'[A-Z0-9]{1,6}')


def _base_only(call) -> str:
    """ the call if it is a base call (no SSID), else '' """
    call = str(call or '').strip().upper()
    return call if _BASE_RE.fullmatch(call) else ''


def _audit(action: str, call: str, by: str):
    try:
        from core.security import get_security
        get_security().audit('ftp', action, call='', ip='', user=call, by=str(by or ''))
    except Exception as ex:     # noqa: BLE001 - the change itself stands
        logger.warning(f"User-DB: FTP code audit {action} failed ({type(ex).__name__})")


def decode(value):
    """ the stored text -> 20 bytes, or None (no secret or not exactly 40 hex characters) """
    if not isinstance(value, str) or not _HEX_RE.fullmatch(value):
        return None
    return bytes.fromhex(value)


def ftp_code_make(user_db, base, by: str = '') -> bytes:
    """ the 20 bytes of a new secret of the base call, saved at once (an old one is gone); the entry is made if
        there is none (as a telnet password); ValueError for a call with SSID or no call """
    call = _base_only(base)
    if not call:
        raise ValueError('ftp_code: a base call (no SSID)')
    ent = user_db.get_entry(call, add_new=True)
    if ent is None:
        raise ValueError('ftp_code: no entry')
    raw = secrets.token_bytes(SECRET_BYTES)
    replaced = bool(getattr(ent, SECRET_FIELD, None))
    setattr(ent, SECRET_FIELD, raw.hex())
    setattr(ent, SET_FIELD, datetime.now(timezone.utc).isoformat(timespec='seconds'))
    from UserDB.rights_manager import _save_change
    _save_change(user_db, revoke=True)
    _audit('ftp_code_renewed' if replaced else 'ftp_code_made', call, by)
    return raw


def ftp_code_delete(user_db, base, by: str = '') -> None:
    """ both fields None, saved at once; no entry or no secret is no error """
    call = _base_only(base)
    ent = user_db.get_entry(call, add_new=False) if call else None
    if ent is None or (getattr(ent, SECRET_FIELD, None) is None and getattr(ent, SET_FIELD, None) is None):
        return
    setattr(ent, SECRET_FIELD, None)
    setattr(ent, SET_FIELD, None)
    from UserDB.rights_manager import _save_change
    _save_change(user_db, revoke=True)
    _audit('ftp_code_removed', call, by)


def ftp_code_state(user_db, call) -> dict:
    """ {set, date} - never the secret """
    base = _base_only(call)
    ent = user_db.get_entry(base, add_new=False) if base else None
    on = ent is not None and decode(getattr(ent, SECRET_FIELD, None)) is not None
    return {'set': on, 'date': str(getattr(ent, SET_FIELD, '') or '') if on else ''}


def is_blocked(user_db, base: str) -> bool:
    """ SECURITY>USERDB-44: the block check of every login (rights_manager.blocked_reason: the global block list,
        the blocked flag of the base or the call); a failing check counts as blocked (fail closed) """
    try:
        from UserDB.rights_manager import blocked_reason
        return bool(blocked_reason(base, user_db))
    except Exception as ex:     # noqa: BLE001 - fail closed
        log_throttled(logger, logging.WARNING, ('ftp_code_block', type(ex).__name__),
                      f"User-DB: FTP code block check failed ({type(ex).__name__}), no code login")
        return True


def ftp_code_secret_of(user_db, base_call):
    """ the 20 bytes for the FTP server, or None (no entry, an SSID, a blocked call, no or a broken secret:
        WARNING, no value); never makes an entry """
    base = _base_only(base_call)
    if not base:
        return None
    try:
        ent = user_db.db.get(base)
    except Exception as ex:     # noqa: BLE001 - fail closed
        log_throttled(logger, logging.WARNING, ('ftp_code_read', type(ex).__name__),
                      f"User-DB: FTP code secret not readable ({type(ex).__name__})")
        return None
    value = getattr(ent, SECRET_FIELD, None) if ent is not None else None
    if not value or is_blocked(user_db, base):
        return None             # blocked: no code login, as on the plain way
    raw = decode(value)
    if raw is None:
        log_throttled(logger, logging.WARNING, ('ftp_code_broken', base),
                      f"User-DB: FTP code secret of {base} is broken, no code login")
    return raw
