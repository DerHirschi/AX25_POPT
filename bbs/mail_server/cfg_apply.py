"""
Checking and saving the settings of the mail servers (KOORDINATION>BBS-126, spec 9; NNTP since R58, bbs_nntp.md 9):
one path for the facade (BBS settings tab) and the BOX command MAILSRV. Tk-free.
"""
from cfg.mail_srv_cfg import (CHECKS, NNTP_NUMBERS, POP3_NUMBERS, SERVERS, bind_ok, check_nntp,  # noqa: F401
                              check_pop3, normalize_mail_srv_cfg)

_LISTENER_KEYS = ('on', 'bind', 'port', 'tls_cert', 'tls_key')
AUDIT_KEYS = _LISTENER_KEYS + ('dele_mode',) + tuple(POP3_NUMBERS)
AUDIT_KEYS_SERVER = {
    'pop3': AUDIT_KEYS,
    'nntp': _LISTENER_KEYS + ('group_prefix', 'hide_rubrics') + tuple(NNTP_NUMBERS),
}


def apply_form(form: dict, mgr, popt_cfg=None, by: str = 'gui', server: str = 'pop3') -> dict:
    """ checks the changed values of one server, saves them, audits (cfg_set keys, allow_plain; under the
    server's own service key) and restarts the listeners: {ok, errors, running, reason}. Nothing is saved when
    one value is wrong. by: who changed it, the audit's call (spec 6.8: the sysop's call at the console, 'gui'
    in the local GUI) """
    if server not in SERVERS:
        return {'ok': False, 'errors': [['server', 'mailsrv_err_key']], 'running': False, 'reason': ''}
    cfg = _cfg_obj(popt_cfg, mgr)
    old = normalize_mail_srv_cfg(cfg.get_CFG_mail_srv())     # a store of an older layout has no 'nntp' yet
    other = [old[name] for name in SERVERS if name != server][0]
    errors = CHECKS[server](dict(old[server], **form), other)
    if errors:
        return {'ok': False, 'errors': errors, 'running': False, 'reason': ''}
    new = normalize_mail_srv_cfg(dict(old, **{server: dict(old[server], **form)}))
    changed = [k for k in AUDIT_KEYS_SERVER[server] if old[server].get(k) != new[server].get(k)]
    cfg.set_CFG_mail_srv(new)
    cfg.request_save()
    if mgr is None:
        return {'ok': True, 'errors': [], 'running': False, 'reason': 'bbs_off'}
    sec = mgr.security(server) if hasattr(mgr, 'security') else mgr.sec
    if old[server]['allow_plain'] != new[server]['allow_plain']:
        sec.audit('allow_plain', call=by, on=new[server]['allow_plain'])
    if changed:
        sec.audit('cfg_set', call=by, keys=','.join(changed))
    res = mgr.apply()                   # restarts only a server whose settings changed
    if isinstance(res, dict):           # MailServers since R58: {server: (running, reason)}
        res = res.get(server, (False, ''))
    running, reason = res
    return {'ok': True, 'errors': [], 'running': bool(running), 'reason': str(reason or '')}


def _cfg_obj(popt_cfg, mgr=None):
    """ where the config is kept: the given store, the manager's, else POPT_CFG """
    if popt_cfg is not None:
        return popt_cfg
    store = getattr(mgr, 'cfg_store', None)
    if store is not None:
        return store
    from cfg.popt_config import POPT_CFG
    return POPT_CFG
