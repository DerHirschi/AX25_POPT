"""
PRIO 104 K5: audit, notices and transcript of the console (spec prp.md D.9, SECURITY>PRP-64/-65). Tk-free.

- audit(): one entry in the security audit (actor prp:<CALL> (admin)). True only when it was written: the
  security system not installed (NullSecurity), no error counter to check or a failed write = False, and the
  server then does not run the line (fail-closed). Lines go through mask_line first.
- mask_line(): scrub_secrets plus the shell forms it does not know (KANN 3): mysql -pSECRET, --password X,
  -u user:pw, URLs with user:pw@. A help, not a promise: the warning of D.2 says typed passwords may stand there.
- notice()/notice_done(): the notices of D.9 at the core's computer; never raise.
- Transcript (K-5, switch admin_shell_transcript): data/prp_shell/<date>.log, folder 0700 (KANN 2), file 0600,
  output only; never exported or downloadable (DENIED_NAMES 'prp_shell*').
"""
import logging
import os
import re
import time

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

SERVICE = 'prp'
AREA = 'prp'
MASK = '***'
TRANSCRIPT_DIR = 'prp_shell'

N_OPEN, N_BAD_TAG, N_BRAKE, N_ROOT, N_AUDIT = (
    'prp_shell_open', 'prp_shell_bad_tag', 'prp_shell_brake', 'prp_shell_root', 'prp_shell_audit')

# KANN 3: password forms of shell lines that scrub_secrets (key=value) does not know
_SHELL_SECRETS = (
    # mysql / mariadb / mysqldump: -pSECRET (no space; '-p' alone asks and is harmless)
    re.compile(r'(?i)(\b(?:mysql\w*|mariadb\w*)\b[^;&|\n]*?\s-p)([^\s;&|]+)'),
    # --password X, --password=X, --pass X (any tool)
    re.compile(r'(?i)(--pass(?:word)?[= ]\s*)([^\s;&|]+)'),
    # -u user:pw / --user user:pw (curl, wget ...)
    re.compile(r'(?i)((?:\s-u|--user)[= ]\s*[^\s:;&|]+:)([^\s;&|]+)'),
    # scheme://user:pw@host
    re.compile(r'(?i)([a-z][a-z0-9+.-]*://[^\s/:@]+:)([^\s/@]+)(?=@)'),
    # sshpass -p SECRET
    re.compile(r'(?i)(\bsshpass\b[^;&|\n]*?\s-p\s*)([^\s;&|]+)'),
)


def mask_line(line) -> str:
    """ the line as it goes to the audit: secrets as ***. Any error: the whole line as *** (never the line) """
    try:
        from prp.prp_admin.prp_admin_modules.prpAdminMod_log import scrub_secrets
        text = str(line)
        for pat in _SHELL_SECRETS:
            text = pat.sub(lambda m: m.group(1) + MASK, text)
        data, _n = scrub_secrets(text.encode('utf-8', 'replace'))
        return data.decode('utf-8', 'replace')
    except Exception as ex:
        log_throttled(logger, logging.WARNING, ('prp_shell_mask', type(ex).__name__),
                      f"PRP shell: line not masked ({type(ex).__name__}), audited as {MASK}")
        return MASK


def _security():
    from core.security import get_security
    return get_security()


def actor(call) -> str:
    return f"prp:{str(call or '').upper()} (admin)"


def audit(action: str, call: str, ip: str = '', sec_getter=_security, **detail) -> bool:
    """ True only when the entry was written (D.9 fail-closed). Never raises. Detail keys must not contain
    words of AUDIT_SECRET_WORDS (key, code, session ...): those are dropped by the audit itself.
    SECURITY>PRP-67 SOLL 1 / PRP-68: the archive must be healthy first (writer thread alive, last disk write good,
    day limit not reached, disk not full) - sec.audit_healthy(); missing (an older core) counts as not healthy. """
    try:
        sec = sec_getter()
        if not getattr(sec, 'active', False):
            return False                        # NullSecurity: nothing is written anywhere
        healthy = getattr(sec, 'audit_healthy', None)
        if not callable(healthy) or healthy() is not True:
            log_throttled(logger, logging.ERROR, ('prp_shell_audit_unhealthy',),
                          f"PRP shell: audit archive not healthy, {action} not written")
            return False
        engine = getattr(sec, '_engine', None)
        before = getattr(engine, 'errors', None)
        if not isinstance(before, int):
            return False                        # cannot tell whether it was written
        sec.audit(SERVICE, action, call=str(call or '').split('-')[0], ip=ip or '', by=actor(call), **detail)
        return getattr(engine, 'errors', None) == before
    except Exception as ex:
        log_throttled(logger, logging.ERROR, ('prp_shell_audit', type(ex).__name__),
                      f"PRP shell: audit {action} failed ({type(ex).__name__})")
        return False


def notice(kind: str, call: str, text: str = '', severity: str = 'warn', sec_getter=_security, **args) -> int:
    """ the notice id, 0 on error. Never raises. """
    try:
        base = str(call or '').split('-')[0].upper()
        return int(sec_getter().notice(AREA, kind, text=text, args=dict(args, call=str(call or '')),
                                       severity=severity, ref=f'call:{base}', key=f'{kind}:{base}') or 0)
    except Exception as ex:
        log_throttled(logger, logging.WARNING, ('prp_shell_notice', kind, type(ex).__name__),
                      f"PRP shell: notice {kind} failed ({type(ex).__name__})")
        return 0


def notice_done(nid: int, sec_getter=_security):
    if not nid:
        return
    try:
        admin = getattr(sec_getter(), 'admin', None)
        if admin is not None:
            admin.notice_state([nid], 'done', who='prp shell')
    except Exception as ex:
        log_throttled(logger, logging.WARNING, ('prp_shell_notice_done', type(ex).__name__),
                      f"PRP shell: notice not set to done ({type(ex).__name__})")


class Transcript:
    """ K-5: the output of one session, appended to data/prp_shell/<date>.log. A write error ends the transcript
    (logged once), never the shell: the audit, not the transcript, is the condition of D.9. """

    def __init__(self, call, folder=None, clock=time.time):
        if folder is None:
            from cfg.constant import CFG_data_path
            folder = os.path.join(CFG_data_path, TRANSCRIPT_DIR)
        self._folder = folder
        self._call = str(call or '')
        self._clock = clock
        self.failed = False

    def write(self, kind: str, text: str):
        if self.failed:
            return
        try:
            from core.security.store import make_private_dir
            make_private_dir(self._folder)                  # 0700, also tightens an existing folder (KANN 2)
            stamp = time.strftime('%Y-%m-%d', time.localtime(self._clock()))
            path = os.path.join(self._folder, f'{stamp}.log')
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            with os.fdopen(fd, 'a', encoding='utf-8', errors='replace') as f:
                if hasattr(os, 'fchmod'):
                    os.fchmod(f.fileno(), 0o600)
                now = time.strftime('%H:%M:%S', time.localtime(self._clock()))
                for row in str(text).splitlines() or ['']:
                    f.write(f'{now} {self._call} {kind} {row}\n')
        except Exception as ex:
            self.failed = True
            log_throttled(logger, logging.WARNING, ('prp_shell_transcript', type(ex).__name__),
                          f"PRP shell: transcript stopped ({type(ex).__name__})")
