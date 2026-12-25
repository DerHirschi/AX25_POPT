"""
Checking and saving the settings of the mail servers (KOORDINATION>BBS-126, spec 9): one path for the facade
(BBS settings tab) and the BOX command MAILSRV. Tk-free.
"""
from cfg.mail_srv_cfg import POP3_NUMBERS, bind_ok, check_pop3, normalize_mail_srv_cfg  # noqa: F401  (re-export)

AUDIT_KEYS = ('on', 'bind', 'port', 'tls_cert', 'tls_key', 'dele_mode') + tuple(POP3_NUMBERS)


def apply_form(form: dict, mgr, popt_cfg=None, by: str = 'gui') -> dict:
    """ checks the changed POP3 values, saves them, audits (cfg_set keys, allow_plain) and restarts the
    listener: {ok, errors, running, reason}. Nothing is saved when one value is wrong. by: who changed it, the
    audit's call (spec 6.8: the sysop's call at the console, 'gui' in the local GUI) """
    cfg = _cfg_obj(popt_cfg, mgr)
    errors = check_pop3(dict(cfg.get_CFG_mail_srv()['pop3'], **form))
    if errors:
        return {'ok': False, 'errors': errors, 'running': False, 'reason': ''}
    old = cfg.get_CFG_mail_srv()
    new = normalize_mail_srv_cfg({'pop3': dict(old['pop3'], **form)})
    changed = [k for k in AUDIT_KEYS if old['pop3'].get(k) != new['pop3'].get(k)]
    cfg.set_CFG_mail_srv(new)
    cfg.request_save()
    if mgr is None:
        return {'ok': True, 'errors': [], 'running': False, 'reason': 'bbs_off'}
    if old['pop3']['allow_plain'] != new['pop3']['allow_plain']:
        mgr.sec.audit('allow_plain', call=by, on=new['pop3']['allow_plain'])
    if changed:
        mgr.sec.audit('cfg_set', call=by, keys=','.join(changed))
    running, reason = mgr.apply()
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
