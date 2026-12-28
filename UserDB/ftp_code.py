"""
PRIO 145 F3 (FILETRANSFER>USERDB-5/6, RECHTE>FILETRANSFER-2, KOORDINATION): the secret of the one-time code login
of FTP over IP over AX.25 (doc/protokolle/ftp_ipoax25.md §3). Tk-free.

User-DB fields of the BASE call only (local only: never in sync/UDS, export, snapshot, the remote GUI, the log):
  ftp_code_secret  str or None - Base32 (RFC 4648, upper case, no '='), exactly 32 characters = 20 random bytes;
                   None: no code login
  ftp_code_set     str         - date the sysop made it

ftp_code_make(call) makes a new secret, saves it and gives it back ONCE (the local window shows it);
ftp_code_delete(call) removes it (saved at once); ftp_code_state(call) says whether, never what;
ftp_code_secret_of(base_call) -> the 20 bytes for the FTP server, None for none or a broken value (WARNING, no
value). An entry with SSID never holds one. Changing the SYS password never touches it. Every change is audited
without the value.
"""
import base64
import binascii
import logging
import re
import secrets
from datetime import datetime

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

SECRET_FIELD = 'ftp_code_secret'
SET_FIELD = 'ftp_code_set'
SECRET_BYTES = 20
SECRET_CHARS = 32
_B32_RE = re.compile(r'[A-Z2-7]{%d}' % SECRET_CHARS)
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
    """ the stored text -> 20 bytes, or None (no secret or not exactly 32 Base32 characters) """
    if not isinstance(value, str) or not _B32_RE.fullmatch(value):
        return None
    try:
        raw = base64.b32decode(value)
    except (binascii.Error, ValueError):
        return None
    return raw if len(raw) == SECRET_BYTES else None


def ftp_code_make(user_db, call, by: str = '') -> tuple:
    """ (secret Base32, '') - a new secret of the base call, saved at once (a replaced one is revoked); or
        ('', error key): ftp_code_ssid (a call with SSID or no call), ftp_code_no_entry """
    base = _base_only(call)
    if not base:
        return '', 'ftp_code_ssid'
    ent = user_db.get_entry(base, add_new=False)
    if ent is None:
        return '', 'ftp_code_no_entry'
    secret = base64.b32encode(secrets.token_bytes(SECRET_BYTES)).decode('ascii').rstrip('=')
    replaced = bool(getattr(ent, SECRET_FIELD, None))
    setattr(ent, SECRET_FIELD, secret)
    setattr(ent, SET_FIELD, datetime.now().strftime('%Y-%m-%d'))
    from UserDB.rights_manager import _save_change
    _save_change(user_db, revoke=True)
    _audit('ftp_code_renewed' if replaced else 'ftp_code_made', base, by)
    return secret, ''


def ftp_code_delete(user_db, call, by: str = '') -> bool:
    """ removes the secret of the base call (saved at once); True if there was one """
    base = _base_only(call)
    ent = user_db.get_entry(base, add_new=False) if base else None
    if ent is None or not getattr(ent, SECRET_FIELD, None):
        return False
    setattr(ent, SECRET_FIELD, None)
    setattr(ent, SET_FIELD, '')
    from UserDB.rights_manager import _save_change
    _save_change(user_db, revoke=True)
    _audit('ftp_code_removed', base, by)
    return True


def ftp_code_state(user_db, call) -> dict:
    """ {set, date} - never the secret """
    base = _base_only(call)
    ent = user_db.get_entry(base, add_new=False) if base else None
    on = ent is not None and decode(getattr(ent, SECRET_FIELD, None)) is not None
    return {'set': on, 'date': str(getattr(ent, SET_FIELD, '') or '') if on else ''}


def ftp_code_secret_of(user_db, base_call):
    """ the 20 bytes for the FTP server, or None (no entry, an SSID, no or a broken secret: WARNING, no value) """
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
    if not value:
        return None
    raw = decode(value)
    if raw is None:
        log_throttled(logger, logging.WARNING, ('ftp_code_broken', base),
                      f"User-DB: FTP code secret of {base} is broken, no code login")
    return raw
