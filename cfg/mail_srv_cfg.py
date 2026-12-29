"""
Settings of the BBS mail servers (KOORDINATION>BBS-126, spec doc/protokolle/bbs_pop3.md section 9). Tk-free.
Config key 'bbs_mail_servers', one dict per server ('pop3'; 'nntp' since R58, bbs_nntp.md 9; 'smtp' since R70,
bbs_smtp.md 9).
Local only: the key is in cfg/schema LOCAL_ONLY_SECTIONS (PRP SET_CONFIG and the web never write it) and on, bind, port, tls_*,
allow_plain are LOCAL_FIELDS (an import keeps the local values, spec 6.15, N51).

    POPT_CFG.get_CFG_mail_srv() -> normalized copy

Normalizing: unknown keys are dropped, a value of the wrong type gives the default, numbers are clamped. A hand
edited popt_cfg.popt never makes a listening server run into an exception.
"""
import ipaddress
import logging

CFG_KEY = 'bbs_mail_servers'
SERVERS = ('pop3', 'nntp', 'smtp')

PORT_RANGE = (0, 65535)             # 0 = not set: the server does not start
TEXT_MAX = 64
PATH_MAX = 512
DELE_MODES = ('trash', 'read')
GROUP_CASES = ('lower', 'upper')     # NNTP group names bbs.afu / bbs.AFU (R68, KOORDINATION)
# key -> (default, low, high)
POP3_NUMBERS = {
    'max_conn':    (8, 1, 64),
    'max_conn_ip': (3, 1, 16),
    'max_msgs':    (500, 10, 5000),
    'max_size':    (2 * 1024 * 1024, 64 * 1024, 16 * 1024 * 1024),
    'idle_auth':   (60, 10, 600),
    'idle_trans':  (600, 60, 1800),
}


# NNTP (spec bbs_nntp.md 5, 9): idle before the login at least 3 min (RFC 3977 3.1)
NNTP_NUMBERS = {
    'max_conn':      (8, 1, 64),
    'max_conn_ip':   (3, 1, 16),
    'max_conn_call': (3, 1, 8),
    'max_over':      (1000, 100, 10000),
    'max_size':      (2 * 1024 * 1024, 64 * 1024, 16 * 1024 * 1024),
    'render_budget': (32 * 1024 * 1024, 4 * 1024 * 1024, 256 * 1024 * 1024),
    'idle_auth':     (180, 180, 600),
    'idle_trans':    (600, 180, 1800),
}
# SMTP (spec bbs_smtp.md 6, 9): the day limits 0 = unlimited (user N176), idle as RFC 5321 4.5.3.2 allows
SMTP_NUMBERS = {
    'max_conn':    (4, 1, 32),
    'max_conn_ip': (2, 1, 16),
    'max_size':    (2 * 1024 * 1024, 64 * 1024, 16 * 1024 * 1024),
    'max_rcpt':    (5, 1, 50),
    'day_pn':      (100, 0, 100000),
    'day_bl':      (500, 0, 100000),
    'idle_auth':   (60, 10, 600),
    'idle_trans':  (300, 60, 1800),
}
PREFIX_MAX = 16
RUBRIC_MAX = 8
HIDE_MAX = 100


def getNew_pop3_cfg() -> dict:
    """ off (I2), loopback only, no port yet, no TLS, plain login only from local addresses """
    cfg = {
        'on':          False,
        'bind':        '127.0.0.1',
        'port':        0,
        'tls_cert':    '',
        'tls_key':     '',
        'allow_plain': False,
        'dele_mode':   'trash',
    }
    cfg.update({key: value[0] for key, value in POP3_NUMBERS.items()})
    return cfg


def getNew_nntp_cfg() -> dict:
    """ off (I2), loopback only, no port yet, no TLS, plain login only from local addresses, groups bbs.<rubric> """
    cfg = {
        'on':           False,
        'bind':         '127.0.0.1',
        'port':         0,
        'tls_cert':     '',
        'tls_key':      '',
        'allow_plain':  False,
        'group_prefix': 'bbs',
        'group_case':   'lower',
        'hide_rubrics': [],
        'allow_post':   False,          # R70 (N176): POST of bulletins through mail_submit, off by default
        # PRIO 163 (bulletin themes, bbs_nntp.md 3.3): only with themes set up
        'rubric_alias':   True,         # the old groups bbs.<rubric> stay readable (not listed)
        'subject_rubric': True,         # '[RUBRIC] ' before the subject in a theme group
    }
    cfg.update({key: value[0] for key, value in NNTP_NUMBERS.items()})
    return cfg


def getNew_smtp_cfg() -> dict:
    """ off, loopback only, no port yet, no TLS, plain AUTH only from local addresses (bbs_smtp.md 9) """
    cfg = {
        'on':          False,
        'bind':        '127.0.0.1',
        'port':        0,
        'tls_cert':    '',
        'tls_key':     '',
        'allow_plain': False,
    }
    cfg.update({key: value[0] for key, value in SMTP_NUMBERS.items()})
    return cfg


def getNew_mail_srv_cfg() -> dict:
    return {'pop3': getNew_pop3_cfg(), 'nntp': getNew_nntp_cfg(), 'smtp': getNew_smtp_cfg()}


def prefix_ok(value) -> bool:
    return isinstance(value, str) and 1 <= len(value) <= PREFIX_MAX and value.isascii() and value.isalnum() \
        and value == value.lower()


def rubric_ok(value) -> bool:
    return isinstance(value, str) and 1 <= len(value) <= RUBRIC_MAX and value.isascii() and value.isalnum() \
        and value == value.upper()


def _int(value, default, low, high) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        return default
    return min(max(value, low), high)


def _text(value, default, limit):
    if isinstance(value, str) and len(value.strip()) <= limit:
        return value.strip()
    return default


def normalize_pop3_cfg(raw) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    result = getNew_pop3_cfg()
    _listener(raw, result, POP3_NUMBERS)
    if raw.get('dele_mode') in DELE_MODES:
        result['dele_mode'] = raw['dele_mode']
    return result


def _listener(raw: dict, result: dict, numbers: dict):
    """ the keys every mail server has: on, allow_plain, bind, port, TLS paths and its numbers """
    for key in ('on', 'allow_plain'):
        if isinstance(raw.get(key), bool):
            result[key] = raw[key]
    result['bind'] = _text(raw.get('bind'), result['bind'], TEXT_MAX) or result['bind']
    result['port'] = _int(raw.get('port'), result['port'], *PORT_RANGE)
    for key in ('tls_cert', 'tls_key'):
        result[key] = _text(raw.get(key), '', PATH_MAX)
    for key, (default, low, high) in numbers.items():
        result[key] = _int(raw.get(key), default, low, high)


def normalize_nntp_cfg(raw) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    result = getNew_nntp_cfg()
    _listener(raw, result, NNTP_NUMBERS)
    if prefix_ok(raw.get('group_prefix')):
        result['group_prefix'] = raw['group_prefix']
    if raw.get('group_case') in GROUP_CASES:
        result['group_case'] = raw['group_case']
    result['allow_post'] = raw.get('allow_post') is True
    for key in ('rubric_alias', 'subject_rubric'):
        if isinstance(raw.get(key), bool):
            result[key] = raw[key]
    hide = raw.get('hide_rubrics')
    if isinstance(hide, (list, tuple)):
        result['hide_rubrics'] = hide_list(hide)
    return result


def hide_list(hide) -> list:
    """ hide_rubrics from the file, an import or cfg.set: in capitals (the GUI writes capitals, a hand edit may
        not), never dropped silently - a dropped entry would show the rubric it should hide (R68 Testwache B).
        What is no rubric even then is logged (repr, cut, at most 5; throttled: this runs at every read). """
    good, bad = set(), []
    for entry in hide:
        name = entry.strip().upper() if isinstance(entry, str) else entry
        if rubric_ok(name):
            good.add(name)
        else:
            bad.append(entry)
    out = sorted(good)
    if bad or len(out) > HIDE_MAX:
        from cfg.log_helpers import log_throttled
        from cfg.logger_config import logger
        shown = ', '.join(repr(b)[:20] for b in bad[:5])
        log_throttled(logger, logging.WARNING, ('mailsrv_hide', len(bad), len(out)),
                      f'NNTP: hide_rubrics: {len(bad)} entr(y/ies) not usable ({shown or "-"}), '
                      f'{max(0, len(out) - HIDE_MAX)} over the limit {HIDE_MAX}; check the setting')
    return out[:HIDE_MAX]


def normalize_mail_srv_cfg(raw) -> dict:
    """ config value -> a new, valid dict with exactly the known servers and keys """
    raw = raw if isinstance(raw, dict) else {}
    return {'pop3': normalize_pop3_cfg(raw.get('pop3')), 'nntp': normalize_nntp_cfg(raw.get('nntp')),
            'smtp': normalize_smtp_cfg(raw.get('smtp'))}


def normalize_smtp_cfg(raw) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    result = getNew_smtp_cfg()
    _listener(raw, result, SMTP_NUMBERS)
    return result


def bind_ok(value) -> bool:
    text = str(value or '').strip()
    if text == 'localhost':
        return True
    try:
        ipaddress.ip_address(text)
    except ValueError:
        return False
    return True


def _check_listener(form: dict, defaults: dict, numbers: dict) -> list:
    errors = []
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
    for key, (_default, low, high) in numbers.items():
        if key in form:
            value = form[key]
            if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
                errors.append([key, 'mailsrv_err_range'])
    return errors


def check_pop3(form: dict, other: dict = None) -> list:
    """ the form of the tab -> [[field, text key]] of the wrong values ([] = all fine); other: the NNTP
    settings (never the same port on one address) """
    errors = _check_listener(form, getNew_pop3_cfg(), POP3_NUMBERS)
    if 'dele_mode' in form and form['dele_mode'] not in DELE_MODES:
        errors.append(['dele_mode', 'mailsrv_err_dele'])
    if _clash(form, other):
        errors.append(['port', 'mailsrv_err_port_used'])
    return errors


def _clash(form: dict, other) -> bool:
    """ other: the settings of one other server (dict) or of all others (list) """
    others = other if isinstance(other, (list, tuple)) else [other]
    return any(o and port_clash(form, o) for o in others)


def check_smtp(form: dict, other=None) -> list:
    """ the SMTP form -> [[field, text key]]; other: the settings of the other servers """
    errors = _check_listener(form, getNew_smtp_cfg(), SMTP_NUMBERS)
    if _clash(form, other):
        errors.append(['port', 'mailsrv_err_port_used'])
    return errors


def check_nntp(form: dict, other: dict = None) -> list:
    """ the NNTP form -> [[field, text key]]; other: the POP3 settings (never the same port on one address) """
    errors = _check_listener(form, getNew_nntp_cfg(), NNTP_NUMBERS)
    if 'group_prefix' in form and not prefix_ok(form['group_prefix']):
        errors.append(['group_prefix', 'mailsrv_err_prefix'])
    if 'group_case' in form and form['group_case'] not in GROUP_CASES:
        errors.append(['group_case', 'mailsrv_err_case'])
    for key in ('allow_post', 'rubric_alias', 'subject_rubric'):
        if key in form and not isinstance(form[key], bool):
            errors.append([key, 'mailsrv_err_bool'])
    hide = form.get('hide_rubrics', [])
    if not isinstance(hide, (list, tuple)) or len(hide) > HIDE_MAX or not all(rubric_ok(h) for h in hide):
        errors.append(['hide_rubrics', 'mailsrv_err_rubrics'])
    if _clash(form, other):
        errors.append(['port', 'mailsrv_err_port_used'])
    return errors


def port_clash(one: dict, other: dict) -> bool:
    """ two servers on the same port of an address that overlaps (the same, or one of them on every address) """
    port = one.get('port')
    if not port or port != other.get('port'):
        return False
    a, b = str(one.get('bind') or ''), str(other.get('bind') or '')
    return a == b or a in ('0.0.0.0', '::') or b in ('0.0.0.0', '::')


CHECKS = {'pop3': check_pop3, 'nntp': check_nntp, 'smtp': check_smtp}
