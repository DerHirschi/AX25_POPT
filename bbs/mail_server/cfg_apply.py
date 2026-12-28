"""
Checking and saving the settings of the mail servers (KOORDINATION>BBS-126, spec 9; NNTP since R58, bbs_nntp.md 9):
one path for the facade (BBS settings tab) and the BOX command MAILSRV. Tk-free.
"""
from cfg.mail_srv_cfg import (CHECKS, NNTP_NUMBERS, POP3_NUMBERS, SERVERS, SMTP_NUMBERS, bind_ok,  # noqa: F401
                              check_nntp, check_pop3, check_smtp, normalize_mail_srv_cfg)

_LISTENER_KEYS = ('on', 'bind', 'port', 'tls_cert', 'tls_key')
AUDIT_KEYS = _LISTENER_KEYS + ('dele_mode',) + tuple(POP3_NUMBERS)
AUDIT_KEYS_SERVER = {
    'pop3': AUDIT_KEYS,
    'nntp': _LISTENER_KEYS + ('group_prefix', 'group_case', 'hide_rubrics', 'allow_post',
                                 'rubric_alias', 'subject_rubric') + tuple(NNTP_NUMBERS),
    'smtp': _LISTENER_KEYS + tuple(SMTP_NUMBERS),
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
    other = [old[name] for name in SERVERS if name != server]
    errors = CHECKS[server](dict(old[server], **form), other)
    if errors:
        return {'ok': False, 'errors': errors, 'running': False, 'reason': ''}
    new = normalize_mail_srv_cfg(dict(old, **{server: dict(old[server], **form)}))
    changed = [k for k in AUDIT_KEYS_SERVER[server] if old[server].get(k) != new[server].get(k)]
    cfg.set_CFG_mail_srv(new)
    cfg.request_save()
    if mgr is None:
        return {'ok': True, 'errors': [], 'running': False, 'reason': 'bbs_off'}
    sec = mgr.security(server) if hasattr(mgr, 'security') else mgr.sec     # a stub of the facade tests: sec
    if old[server]['allow_plain'] != new[server]['allow_plain']:
        sec.audit('allow_plain', call=by, on=new[server]['allow_plain'])
    if changed:
        sec.audit('cfg_set', call=by, keys=','.join(changed))
    running, reason = mgr.apply() if server == 'pop3' else mgr.apply(server=server)
    return {'ok': True, 'errors': [], 'running': bool(running), 'reason': str(reason or '')}


# ------------------------------------------------------- the cfg.set rules for bbs.mailsrv_apply (KOORDINATION R71)
# net_admin.FACADE_ITEMS['bbs.mailsrv_apply'] (DEV-Rechte, SECURITY>RECHTE-41): what apply_form would write, so a
# TLS file needs gui.remote_system and a listener (on, bind, port ...) a step-up from the net, as with cfg.set.
# Switching off is always allowed: a CLOSING switch set to False counts as no change (it opens nothing)
CLOSING = ('on', 'allow_plain', 'allow_post')


REDACTED = '***'        # leaks.REDACTED: the mark a network client got for an address (bind) or a file (tls_*)


def keep_redacted(form: dict, stored: dict, server: str) -> dict:
    """ SECURITY>BBS-72 (SOLL 1 of KOORDINATION-470, as aprs.settings_save): from the net the form carries '***'
        where the core gave the client an address or a file (leaks.redact: bind, tls_cert ...). It means the stored
        value stays - put back before the checks. A mark without a stored value: ValueError (cfg_port.RedactedLeft),
        nothing is written. Local clients send what they mean: as it is """
    from core.ui_port.commands import current_origin
    if current_origin() != 'net':
        return form
    from core.ui_port.cfg_port import _keep_redacted
    return _keep_redacted(dict(form), dict(stored or {}), f'bbs_mail_servers.{server}')


def mailsrv_items(args, popt_cfg=None) -> list:
    """ [(area, old, new)] of bbs.mailsrv_apply(cfg): old the stored settings (normalized as apply_form reads
        them), new with the form of the one server - TypeError for a cfg the command refuses too """
    cfg = args.get('cfg') if isinstance(args, dict) else None
    names = [name for name in SERVERS if isinstance(cfg, dict) and name in cfg]
    form = cfg.get(names[0]) if len(names) == 1 else None
    if not isinstance(form, dict):
        raise TypeError('cfg: {"pop3": {...}}, {"nntp": {...}} or {"smtp": {...}}')
    server = names[0]
    old = normalize_mail_srv_cfg(_cfg_obj(popt_cfg).get_CFG_mail_srv())
    form = {k: old[server].get(k) if v == REDACTED else v for k, v in form.items()}     # '***': unchanged
    new = normalize_mail_srv_cfg(dict(old, **{server: dict(old[server], **form)}))
    seen = {name: dict(part) for name, part in old.items()}
    for key in CLOSING:
        if key in form and new[server].get(key) is False:
            seen[server][key] = False           # switching off: no change for the rules
    from cfg.mail_srv_cfg import CFG_KEY
    return [(CFG_KEY, seen, new)]


def _cfg_obj(popt_cfg, mgr=None):
    """ where the config is kept: the given store, the manager's, else POPT_CFG """
    if popt_cfg is not None:
        return popt_cfg
    store = getattr(mgr, 'cfg_store', None)
    if store is not None:
        return store
    from cfg.popt_config import POPT_CFG
    return POPT_CFG
