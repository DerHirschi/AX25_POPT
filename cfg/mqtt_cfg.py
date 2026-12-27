"""
Config section 'mqtt_cfg' in POPT_CFG: MQTT client and Home Assistant discovery (PRIO 107,
DEV-Web/berichte/SKIZZE_MQTT_HA.md §1; PLAN_AUTOMATION F1/F13, user decisions H10/H11: paho-mqtt optional, off by
default). Tk-free, standard library only (Python >= 3.8).

    {
      'version':            1,
      'enabled':            False,          # master switch, off by default
      'host':               '',             # broker name or IP; '' = the client does not start
      'port':               1883,           # 8883 with TLS
      'tls':                False,          # on: the certificate is always checked, with the host name
      'tls_ca':             '',             # own CA file; '' = the system CAs
      'user':               '',
      'mqtt_pass':          '',             # secret: export only with_secrets, never in a log, status or repr
      'client_id':          '',             # '' = popt-<call>-<4 random>, made once by the client (step 2)
      'prefix':             '',             # topic prefix of this instance; '' = popt/<base call>
      'discovery':          True,           # Home Assistant discovery while MQTT runs
      'discovery_prefix':   'homeassistant',
      'publish_interval_s': 60,             # states at most this often
      'commands':           False,          # commands from Home Assistant (<prefix>/cmd/#), off by default
      'entities':           {group: bool},  # what is published (ENTITY_GROUPS)
    }

Local only (cfg/schema LOCAL_ONLY_SECTIONS): the remote admin never writes it. A config import keeps the local
endpoint, login, prefix and switches (cfg/schema LOCAL_FIELDS). Switching commands on is for the computer of the
core only (SECURITY>WEB-53 Q2); the remote GUI rules are DEV-Core's (core/ui_port/net_admin).
Unknown keys are dropped, invalid values fall back to the default.
"""
import copy
import re

MQTT_CFG_VERSION = 1

PORT_RANGE = (1, 65535)
PORT_PLAIN = 1883
PORT_TLS = 8883
INTERVAL_RANGE = (10, 3600)
HOST_MAX = 253
USER_MAX = 64
PASS_MAX = 256
CLIENT_ID_MAX = 23              # MQTT 3.1.1 3.1.3.1: a server must take 1-23 characters
PREFIX_MAX = 64
PATH_MAX = 260

# group: default on/off (sketch §3). Calls of other stations only when switched on (Q3); outputs only with the
# per pin release mqtt_switch (step 5, DEV-Direwolf)
ENTITY_GROUPS = {
    'status':   True,
    'ports':    True,
    'stations': False,
    'sensors':  True,
    'gpio_in':  False,
    'gpio_out': False,
    'alarms':   True,
    'notify':   False,
}

DEFAULT_DISCOVERY_PREFIX = 'homeassistant'
_HOST_RE = re.compile(r'^[A-Za-z0-9._:\-\[\]%]*\Z')      # \Z, not '$': no trailing '\n' (SECURITY>WEB-67 KANN 1)
# topic levels: letters, digits, '_', '-' and '/' between levels; never a wildcard, no leading or double '/'
_PREFIX_RE = re.compile(r'^[A-Za-z0-9_-]+(/[A-Za-z0-9_-]+)*\Z')
_CLIENT_ID_RE = re.compile(r'^[A-Za-z0-9_-]*\Z')
_CTRL_RE = re.compile(r'[\x00-\x1f\x7f]')


def getNew_mqtt_cfg() -> dict:
    return {
        'version':            MQTT_CFG_VERSION,
        'enabled':            False,
        'host':               '',
        'port':               PORT_PLAIN,
        'tls':                False,
        'tls_ca':             '',
        'user':               '',
        'mqtt_pass':          '',
        'client_id':          '',
        'prefix':             '',
        'discovery':          True,
        'discovery_prefix':   DEFAULT_DISCOVERY_PREFIX,
        'publish_interval_s': 60,
        'commands':           False,
        'entities':           dict(ENTITY_GROUPS),
    }


def _bool(value, default):
    return value if isinstance(value, bool) else default


def _int(value, default, lo, hi):
    if isinstance(value, bool):
        return default
    try:
        value = int(value)
    except (TypeError, ValueError):
        return default
    return value if lo <= value <= hi else default


def _text(value, default, max_len, pattern=None):
    if not isinstance(value, str):
        return default
    value = value.strip()
    if len(value) > max_len or _CTRL_RE.search(value) or (pattern is not None and not pattern.match(value)):
        return default
    return value


def clean_prefix(value) -> str:
    """ a topic prefix: levels of [A-Za-z0-9_-], no wildcard, no leading/trailing/double '/'; '' if not valid """
    if not isinstance(value, str):
        return ''
    value = value.strip()
    if not value or len(value) > PREFIX_MAX or not _PREFIX_RE.match(value):
        return ''
    return value


def base_call(call) -> str:
    """ the call without SSID, upper case ('' if none) """
    return ''.join(str(call or '').split()).upper().split('-', 1)[0]


def default_prefix(call) -> str:
    """ popt/<base call> (lower case); 'popt' without a call """
    base = re.sub(r'[^a-z0-9_]', '', base_call(call).lower())
    return f'popt/{base}' if base else 'popt'


def effective_prefix(cfg: dict, call='') -> str:
    """ the prefix of this instance: the configured one, else popt/<base call> (sketch §1, M3) """
    return clean_prefix((cfg or {}).get('prefix')) or default_prefix(call)


def normalize_mqtt_cfg(cfg) -> dict:
    """ the section with every key valid; unknown keys are dropped """
    ret = getNew_mqtt_cfg()
    if not isinstance(cfg, dict):
        return ret
    ret['enabled'] = _bool(cfg.get('enabled'), ret['enabled'])
    ret['host'] = _text(cfg.get('host'), '', HOST_MAX, _HOST_RE)
    ret['tls'] = _bool(cfg.get('tls'), ret['tls'])
    ret['port'] = _int(cfg.get('port'), PORT_TLS if ret['tls'] else PORT_PLAIN, *PORT_RANGE)
    ret['tls_ca'] = _text(cfg.get('tls_ca'), '', PATH_MAX)
    ret['user'] = _text(cfg.get('user'), '', USER_MAX)
    # a password is taken as it is (spaces may belong to it), only its length and control characters are checked
    password = cfg.get('mqtt_pass')
    ret['mqtt_pass'] = password if isinstance(password, str) and len(password) <= PASS_MAX \
        and not _CTRL_RE.search(password) else ''
    ret['client_id'] = _text(cfg.get('client_id'), '', CLIENT_ID_MAX, _CLIENT_ID_RE)
    prefix = cfg.get('prefix')
    ret['prefix'] = clean_prefix(prefix) if prefix else ''
    ret['discovery'] = _bool(cfg.get('discovery'), ret['discovery'])
    ret['discovery_prefix'] = clean_prefix(cfg.get('discovery_prefix')) or DEFAULT_DISCOVERY_PREFIX
    ret['publish_interval_s'] = _int(cfg.get('publish_interval_s'), ret['publish_interval_s'], *INTERVAL_RANGE)
    ret['commands'] = _bool(cfg.get('commands'), ret['commands'])
    entities = cfg.get('entities')
    if isinstance(entities, dict):
        for name, on in entities.items():
            if name in ENTITY_GROUPS and isinstance(on, bool):
                ret['entities'][name] = on
    return ret


def public_view(cfg) -> dict:
    """ the section for a status, a log line or a remote reader: the password only as set / not set """
    ret = copy.deepcopy(normalize_mqtt_cfg(cfg))
    ret['mqtt_pass'] = bool(ret['mqtt_pass'])
    return ret
