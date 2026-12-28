"""
The FTP code secrets in the S2 facade (PRIO 145 F3, doc/protokolle/ftp_ipoax25.md §3.2):

    command userdb.ftp_code_make(call)    -> {call, secret}: a new secret (Base32), shown once (secret_result)
    command userdb.ftp_code_delete(call)  the secret of the base call goes
    query   userdb.ftp_code_state(call)   -> {call, set, ready}: never the secret

RECHTE>FILETRANSFER-2: role admin, local only, and in net_admin.CORE_ONLY - the secret never goes over the net, not
to a remote admin either. Names in DEV-UserDB's area, module of DEV-FileTransfer (KOORDINATION 2026-12-28: FT
builds the facade). The field is DEV-UserDB's (ftp_code_make / ftp_code_delete / ftp_code_secret_of of the user
DB); until it is there the commands answer 'ftp_code_not_ready' and the state says ready False (placeholder).
Tk-free; imports only core.ui_port at import time.
"""
from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import query


def _audit(name: str, text: str):
    from cfg.logger_config import logger
    logger.info(f"UI audit: local sysop (admin) {name}: {text}")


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
         secret_result=True)     # the secret itself: shown once in the local window, never to the network
def _ftp_code_make(core, call):
    """ a new secret for the base call (an old one is gone): {call, secret} with secret in Base32, shown once;
        the window makes the otpauth line from it """
    base = _check_call(call)
    from ax25.ax25_ft.ftp import ftp_auth
    secret = _ftp_code_db(core, 'ftp_code_make')(base)
    if not secret:
        raise JobFailed('ftp_code_failed')
    _audit('userdb.ftp_code_make', f'{base}: new FTP code secret')     # never the secret
    return {'call': base, 'secret': ftp_auth.secret_text(bytes(secret))}


@command('userdb.ftp_code_delete', role='admin', local_only=True, args={'call': str})
def _ftp_code_delete(core, call):
    """ the secret of the base call goes: no code login for it any more """
    base = _check_call(call)
    _ftp_code_db(core, 'ftp_code_delete')(base)
    _audit('userdb.ftp_code_delete', f'{base}: FTP code secret deleted')


@query('userdb.ftp_code_state', role='admin', local_only=True, args={'call': str},
       secret_result=True)     # no secret in it, but core only anyway: the guard needs no exception (NOT_SECRET)
def _ftp_code_state(core, call):
    """ {call, set, ready}: whether the base call has a secret - never the secret """
    base = _check_call(call)
    try:
        fnc = _ftp_code_db(core, 'ftp_code_secret_of')
    except JobFailed:
        return {'call': base, 'set': False, 'ready': False}
    return {'call': base, 'set': bool(fnc(base)), 'ready': True}
