"""
Settings of the BBS mail servers (KOORDINATION>BBS-126, spec doc/protokolle/bbs_pop3.md section 9). Tk-free.
Config key 'bbs_mail_servers', one dict per server ('pop3' now; 'nntp', 'smtp' later). Local only: the key is
in cfg/schema LOCAL_ONLY_SECTIONS (PRP SET_CONFIG and the web never write it) and on, bind, port, tls_*,
allow_plain are LOCAL_FIELDS (an import keeps the local values, spec 6.15, N51).

    POPT_CFG.get_CFG_mail_srv() -> normalized copy

Normalizing: unknown keys are dropped, a value of the wrong type gives the default, numbers are clamped. A hand
edited popt_cfg.popt never makes a listening server run into an exception.
"""
CFG_KEY = 'bbs_mail_servers'
SERVERS = ('pop3',)

PORT_RANGE = (0, 65535)             # 0 = not set: the server does not start
TEXT_MAX = 64
PATH_MAX = 512
DELE_MODES = ('trash', 'read')
# key -> (default, low, high)
POP3_NUMBERS = {
    'max_conn':    (8, 1, 64),
    'max_conn_ip': (3, 1, 16),
    'max_msgs':    (500, 10, 5000),
    'max_size':    (2 * 1024 * 1024, 64 * 1024, 16 * 1024 * 1024),
    'idle_auth':   (60, 10, 600),
    'idle_trans':  (600, 60, 1800),
}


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


def getNew_mail_srv_cfg() -> dict:
    return {'pop3': getNew_pop3_cfg()}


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
    for key in ('on', 'allow_plain'):
        if isinstance(raw.get(key), bool):
            result[key] = raw[key]
    result['bind'] = _text(raw.get('bind'), result['bind'], TEXT_MAX) or result['bind']
    result['port'] = _int(raw.get('port'), result['port'], *PORT_RANGE)
    for key in ('tls_cert', 'tls_key'):
        result[key] = _text(raw.get(key), '', PATH_MAX)
    if raw.get('dele_mode') in DELE_MODES:
        result['dele_mode'] = raw['dele_mode']
    for key, (default, low, high) in POP3_NUMBERS.items():
        result[key] = _int(raw.get(key), default, low, high)
    return result


def normalize_mail_srv_cfg(raw) -> dict:
    """ config value -> a new, valid dict with exactly the known servers and keys """
    raw = raw if isinstance(raw, dict) else {}
    return {'pop3': normalize_pop3_cfg(raw.get('pop3'))}
