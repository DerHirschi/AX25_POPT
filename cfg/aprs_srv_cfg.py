"""
Settings of the built-in APRS server (PRIO 74, ax25aprs/aprs_server.py). Tk-free. Config key 'aprs_srv',
local only (cfg/schema LOCAL_ONLY_SECTIONS; on, bind, allow, public, secret are LOCAL_FIELDS).

    POPT_CFG.get_CFG_aprs_srv() -> normalized copy

Normalizing (CONFIG>APRS-7 SOLL-1): unknown keys are dropped, a value of the wrong type gives the default,
port and max_clients are clamped, allow keeps only strings. A hand edited popt_cfg.popt never makes the
listening server run into an exception.
"""
CFG_KEY = 'aprs_srv'

PORT_RANGE = (1024, 65535)
CLIENTS_RANGE = (1, 16)
ALLOW_MAX = 32
TEXT_MAX = 64
SECRET_MAX = 256
_BOOLS = ('on', 'public', 'feed_is')


def getNew_APRS_srv_cfg() -> dict:
    """ Off, loopback only; outside loopback only with server password (hash in 'secret'), public networks
    only after the local confirmation ('public'). """
    return {
        'on':          False,
        'bind':        '127.0.0.1',
        'port':        14580,
        'allow':       [],          # CIDR list; empty = every address the bind and 'public' allow
        'public':      False,
        'max_clients': 4,
        'feed_is':     False,       # S7: also pass on what the own APRS-IS connection receives
        'secret':      '',          # pbkdf2 hash of the server password, never the password itself
    }


def _int(value, default, low, high) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        return default
    return min(max(value, low), high)


def normalize_aprs_srv_cfg(raw) -> dict:
    """ Config value -> a new, valid dict with exactly the known keys """
    raw = raw if isinstance(raw, dict) else {}
    result = getNew_APRS_srv_cfg()
    for key in _BOOLS:
        if isinstance(raw.get(key), bool):
            result[key] = raw[key]
    bind = raw.get('bind')
    if isinstance(bind, str) and bind.strip() and len(bind.strip()) <= TEXT_MAX:
        result['bind'] = bind.strip()
    result['port'] = _int(raw.get('port'), result['port'], *PORT_RANGE)
    result['max_clients'] = _int(raw.get('max_clients'), result['max_clients'], *CLIENTS_RANGE)
    allow = raw.get('allow')
    if isinstance(allow, (list, tuple)):
        result['allow'] = [a.strip() for a in allow if isinstance(a, str) and a.strip()
                           and len(a.strip()) <= TEXT_MAX][:ALLOW_MAX]
    secret = raw.get('secret')
    if isinstance(secret, str) and len(secret) <= SECRET_MAX:
        result['secret'] = secret
    return result
