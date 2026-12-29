"""
The FTP code secrets in the S2 facade (PRIO 145 F3, doc/protokolle/ftp_ipoax25.md §3.2):

    command userdb.ftp_code_make(call)    -> {call, secret}: a new secret (Base32), shown once (secret_result)
    command userdb.ftp_code_delete(call)  the secret of the base call goes
    query   userdb.ftp_code_state(call)   -> {call, set, ready}: never the secret

Role admin, local_only. R80 (P176, SECURITY>KOORDINATION-781): a remote admin may use all three (net_admin:
make and delete in STEP_UP, make also STEP_UP_ALWAYS - DEV-Core's tables):
  * state: no secret in it (no secret_result; tests/test_ui_port_secret_guard_r69.py NOT_SECRET)
  * delete: step-up; the audit names the remote actor (and the dispatcher's own net audit line)
  * make: secret_result=True - from the net only with a granted reveal (secret_gate.open_gate: step-up, brake,
    audit), refused BEFORE anything is made (commands.refuse_secret, text SECRET_REFUSED); no TLS check of its
    own. The secret goes once to that admin (job_done secret=True), never into an audit line or a log.
Names in DEV-UserDB's area, module of DEV-FileTransfer (KOORDINATION 2026-12-28: FT builds the facade). The field
is DEV-UserDB's (ftp_code_make / ftp_code_delete / ftp_code_secret_of of the user DB); without it the commands
answer 'ftp_code_not_ready' and the state says ready False.
Tk-free; imports only core.ui_port at import time.
"""
from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import query


def _actor(core, client) -> str:
    """ who ran it, for the audit line: 'local sysop' or 'net:<account>' (never an address, never a secret) """
    if client is None:
        return 'local sysop'
    try:
        from cfg.log_helpers import safe_text
        from core.ui_port.clients import registry
        rec = registry(core).get(client)
        if rec is not None and getattr(rec, 'origin', '') != 'net':
            return 'local sysop'
        account = getattr(rec, 'account', '') if rec is not None else ''
        return f"net:{safe_text(str(account or '?'), 12)}"
    except Exception:       # noqa: BLE001  the client is not known: say so rather than 'local'
        return 'net:?'


def _audit(name: str, text: str, actor: str = 'local sysop'):
    from cfg.logger_config import logger
    logger.info(f"UI audit: {actor} (admin) {name}: {text}")


def _check_call(call: str) -> str:
    from ax25.ax25_ft.ft_ui_port import _check_call as check
    return check(call)


def _ftp_code_db(core, name: str):
    db = core.get_userDB() if core is not None else None
    fnc = getattr(db, name, None)
    if not callable(fnc):
        raise JobFailed('ftp_code_not_ready')
    return fnc


@command('userdb.ftp_code_make', role='admin', local_only=True, result=True, args={'call': str},
         secret_result=True, with_client=True)     # the secret itself: from the net only with a granted reveal
def _ftp_code_make(core, call, client=None):
    """ a new secret for the base call (an old one is gone): {call, secret} with secret in Base32, shown once;
        the window makes the otpauth line from it """
    base = _check_call(call)
    from ax25.ax25_ft.ftp import ftp_auth
    secret = _ftp_code_db(core, 'ftp_code_make')(base)
    if not secret:
        raise JobFailed('ftp_code_failed')
    _audit('userdb.ftp_code_make', f'{base}: new FTP code secret', _actor(core, client))     # never the secret
    return {'call': base, 'secret': ftp_auth.secret_text(bytes(secret))}


@command('userdb.ftp_code_delete', role='admin', local_only=True, args={'call': str}, with_client=True)
def _ftp_code_delete(core, call, client=None):
    """ the secret of the base call goes: no code login for it any more """
    base = _check_call(call)
    _ftp_code_db(core, 'ftp_code_delete')(base)
    _audit('userdb.ftp_code_delete', f'{base}: FTP code secret deleted', _actor(core, client))


@query('userdb.ftp_code_state', role='admin', local_only=True, args={'call': str})     # no secret in it (NOT_SECRET)
def _ftp_code_state(core, call):
    """ {call, set, ready}: whether the base call has a secret - never the secret """
    base = _check_call(call)
    try:
        fnc = _ftp_code_db(core, 'ftp_code_secret_of')
    except JobFailed:
        return {'call': base, 'set': False, 'ready': False}
    return {'call': base, 'set': bool(fnc(base)), 'ready': True}
