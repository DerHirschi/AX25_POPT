"""
Checking and saving the settings of the mail servers (KOORDINATION>BBS-126, spec 9): one path for the facade
(BBS settings tab) and the BOX command MAILSRV. Tk-free.
"""
import ipaddress

from cfg.mail_srv_cfg import DELE_MODES, PATH_MAX, POP3_NUMBERS, getNew_pop3_cfg, normalize_mail_srv_cfg

AUDIT_KEYS = ('on', 'bind', 'port', 'tls_cert', 'tls_key', 'dele_mode') + tuple(POP3_NUMBERS)


def bind_ok(value) -> bool:
    text = str(value or '').strip()
    if text == 'localhost':
        return True
    try:
        ipaddress.ip_address(text)
    except ValueError:
        return False
    return True


def check_pop3(form: dict) -> list:
    """ the form of the tab -> [[field, text key]] of the wrong values ([] = all fine) """
    errors = []
    defaults = getNew_pop3_cfg()
    for key in form:
        if key not in defaults:
            errors.append([key, 'mailsrv_err_key'])
    for key in ('on', 'allow_plain'):
        if key in form and not isinstance(form[key], bool):
            errors.append([key, 'mailsrv_err_bool'])
    if 'bind' in form and not bind_ok(form['bind']):
        errors.append(['bind', 'mailsrv_err_bind'])
    port = form.get('port', defaults['port'])
    if not isinstance(port, int) or isinstance(port, bool) or not (port == 0 or 1024 <= port <= 65535):
        errors.append(['port', 'mailsrv_err_port'])
    elif form.get('on') and port == 0:
        errors.append(['port', 'mailsrv_err_port'])
    for key in ('tls_cert', 'tls_key'):
        value = form.get(key, '')
        if not isinstance(value, str) or len(value) > PATH_MAX or any(ord(c) < 0x20 for c in value):
            errors.append([key, 'mailsrv_err_path'])
    if bool(str(form.get('tls_cert', '')).strip()) != bool(str(form.get('tls_key', '')).strip()):
        errors.append(['tls_key', 'mailsrv_err_tls_pair'])
    if 'dele_mode' in form and form['dele_mode'] not in DELE_MODES:
        errors.append(['dele_mode', 'mailsrv_err_dele'])
    for key, (_default, low, high) in POP3_NUMBERS.items():
        if key in form:
            value = form[key]
            if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
                errors.append([key, 'mailsrv_err_range'])
    return errors


def apply_form(form: dict, mgr, popt_cfg=None) -> dict:
    """ checks the changed POP3 values, saves them, audits (cfg_set keys, allow_plain) and restarts the
    listener: {ok, errors, running, reason}. Nothing is saved when one value is wrong. """
    errors = check_pop3(dict(_current(popt_cfg)['pop3'], **form))
    if errors:
        return {'ok': False, 'errors': errors, 'running': False, 'reason': ''}
    cfg = _cfg_obj(popt_cfg)
    old = cfg.get_CFG_mail_srv()
    new = normalize_mail_srv_cfg({'pop3': dict(old['pop3'], **form)})
    changed = [k for k in AUDIT_KEYS if old['pop3'].get(k) != new['pop3'].get(k)]
    cfg.set_CFG_mail_srv(new)
    cfg.request_save()
    if mgr is None:
        return {'ok': True, 'errors': [], 'running': False, 'reason': 'bbs_off'}
    if old['pop3']['allow_plain'] != new['pop3']['allow_plain']:
        mgr.sec.audit('allow_plain', on=new['pop3']['allow_plain'])
    if changed:
        mgr.sec.audit('cfg_set', keys=','.join(changed))
    running, reason = mgr.apply()
    return {'ok': True, 'errors': [], 'running': bool(running), 'reason': str(reason or '')}


def _cfg_obj(popt_cfg):
    if popt_cfg is not None:
        return popt_cfg
    from cfg.popt_config import POPT_CFG
    return POPT_CFG


def _current(popt_cfg) -> dict:
    return _cfg_obj(popt_cfg).get_CFG_mail_srv()
