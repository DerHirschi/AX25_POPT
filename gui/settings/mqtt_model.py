"""
R72 PRIO 107 step 6 (user decision N195, DEV-Web/berichte/SKIZZE_MQTT_HA.md): settings page "MQTT / Home Assistant"
(gui/settings/guiMqttSettings.py) - the Tk-free part, like gui/settings/notify_model.py.

Config and limits: cfg/mqtt_cfg.py; labels and help texts: cfg/string_tab_mqtt.py (11 languages; DE/EN are the
schema's, cfg/schema/mqtt.py - a test keeps them equal).

    form_from_cfg(cfg)                  the form: strings for the entries, bools for the ticks; never the password
    collect(cfg, form, password=KEEP)   (new config, errors): errors [(field, string key, args)]
    has_changes(cfg, form)              the form differs from the stored config
    port_for_tls(port, tls)             the usual port after TLS was switched (1883 <-> 8883), else the port as it is
    locked_on(cfg, remote)              switches the remote GUI cannot turn on: those of OPEN_LOCAL_ONLY that are off
    hints(cfg, form, password, call)    [(string key, args)] under the connection: plain text, prefix in use

Rules:
* The password is never part of the form or of a text: only set / not set. A new one is handed to collect() apart
  from the form; KEEP leaves it, DELETE removes it.
* An invalid value is an error with its field, never silently the default (cfg/mqtt_cfg.normalize_mqtt_cfg would
  drop it): WEB-54 KANN 1 (a password with a control character, a prefix with a wildcard ...).
* MQTT on needs a broker. Commands on asks first (the page; SECURITY>WEB-53 Q2).
* From the remote GUI 'enabled' and 'commands' can only be switched off (core/ui_port/net_admin.OPEN_LOCAL_ONLY:
  the core refuses switching them on). The page greys them while they are off.
"""
import copy
import re

from cfg.mqtt_cfg import (CLIENT_ID_MAX, ENTITY_GROUPS, HOST_MAX, INTERVAL_RANGE, PASS_MAX, PATH_MAX, PORT_PLAIN,
                          PORT_RANGE, PORT_TLS, PREFIX_MAX, USER_MAX, clean_prefix, effective_prefix,
                          normalize_mqtt_cfg)

KEEP = object()                 # collect(password=KEEP): the stored password stays
DELETE = ''                     # collect(password=DELETE): the stored password is removed

# the switches the net may never turn on (core/ui_port/net_admin.OPEN_LOCAL_ONLY['mqtt_cfg'], a test compares)
OPEN_LOCAL_ONLY = ('enabled', 'commands')
# KOORDINATION (R72 gap audit): what is not built is not offered, not even grey - 'stations' has no entities in
# mqtt_client/ha_discovery yet; its stored value stays as it is and is ignored
NOT_BUILT = ('stations',)
ENTITIES = tuple(g for g in ENTITY_GROUPS if g not in NOT_BUILT)      # order of the ticks
TEXT_FIELDS = ('host', 'port', 'tls_ca', 'user', 'client_id', 'prefix', 'discovery_prefix', 'publish_interval_s')
BOOL_FIELDS = ('enabled', 'tls', 'discovery', 'commands')

# as cfg/mqtt_cfg.py checks them
_HOST_RE = re.compile(r'^[A-Za-z0-9._:\-\[\]%]*\Z')      # \Z, not '$': no trailing '\n' (SECURITY>WEB-67 KANN 1)
_CLIENT_ID_RE = re.compile(r'^[A-Za-z0-9_-]*\Z')
_CTRL_RE = re.compile(r'[\x00-\x1f\x7f]')


def label_key(field: str) -> str:
    """ string key of a field's label (cfg/string_tab_mqtt.py); entities: entities.<group> """
    return 'mqtt_s_' + field.replace('.', '_')


def help_key(field: str) -> str:
    return label_key(field) + '_help'


def form_from_cfg(cfg) -> dict:
    cfg = normalize_mqtt_cfg(cfg)
    form = {name: cfg[name] for name in BOOL_FIELDS}
    form.update({name: str(cfg[name]) for name in TEXT_FIELDS})
    form['entities'] = {name: cfg['entities'][name] for name in ENTITIES}
    return form


def password_set(cfg) -> bool:
    return bool(normalize_mqtt_cfg(cfg)['mqtt_pass'])


def _text(form, name) -> str:
    value = form.get(name, '')
    return value.strip() if isinstance(value, str) else ''


def _int(errors, field, text, lo, hi):
    # R72 bug hunt: int() also takes '1_883', '+1883' and other digits ('٣' is 3): only ASCII digits count here
    value = int(text) if isinstance(text, str) and text.isascii() and text.isdigit() else None
    if value is None or not lo <= value <= hi:
        errors.append((field, 'mqtt_s_err_range', (lo, hi)))
        return None
    return value


def _plain(errors, field, text, max_len, pattern=None):
    """ the text, or None and an error: too long, a control character, a character the pattern does not take """
    if len(text) > max_len or _CTRL_RE.search(text) or (pattern is not None and not pattern.match(text)):
        errors.append((field, 'mqtt_s_err_text', (max_len,)))
        return None
    return text


def collect(cfg, form: dict, password=KEEP):
    """ (new config, errors). The new config is the stored one with the form's values; with errors it is the stored
    one unchanged (nothing is half saved). """
    old = normalize_mqtt_cfg(cfg)
    new = copy.deepcopy(old)
    errors = []
    for name in BOOL_FIELDS:
        new[name] = bool(form.get(name, old[name]))
    new['host'] = _plain(errors, 'host', _text(form, 'host'), HOST_MAX, _HOST_RE)
    new['port'] = _int(errors, 'port', _text(form, 'port'), *PORT_RANGE)
    new['tls_ca'] = _plain(errors, 'tls_ca', _text(form, 'tls_ca'), PATH_MAX)
    new['user'] = _plain(errors, 'user', _text(form, 'user'), USER_MAX)
    new['client_id'] = _plain(errors, 'client_id', _text(form, 'client_id'), CLIENT_ID_MAX, _CLIENT_ID_RE)
    for name in ('prefix', 'discovery_prefix'):
        text = _text(form, name)
        if text and not clean_prefix(text):
            errors.append((name, 'mqtt_s_err_prefix', (PREFIX_MAX,)))
        new[name] = clean_prefix(text)
    # an empty discovery prefix: normalize_mqtt_cfg sets the default (homeassistant)
    new['publish_interval_s'] = _int(errors, 'publish_interval_s', _text(form, 'publish_interval_s'),
                                     *INTERVAL_RANGE)
    entities = form.get('entities') or {}
    new['entities'] = dict(old['entities'])         # a group not offered (NOT_BUILT) keeps its stored value
    new['entities'].update({name: bool(entities.get(name, old['entities'][name])) for name in ENTITIES})
    if password is not KEEP:
        # a password is taken as it is (spaces may belong to it): only its length and control characters
        if not isinstance(password, str) or len(password) > PASS_MAX or _CTRL_RE.search(password):
            errors.append(('mqtt_pass', 'mqtt_s_err_pass', (PASS_MAX,)))
        else:
            new['mqtt_pass'] = password
    if new['enabled'] and not new['host'] and not any(e[0] == 'host' for e in errors):
        errors.append(('host', 'mqtt_s_err_no_host', ()))
    if errors:
        return old, errors
    return normalize_mqtt_cfg(new), []


def has_changes(cfg, form: dict) -> bool:
    return form_from_cfg(cfg) != _comparable(form)


def _comparable(form: dict) -> dict:
    """ the form as form_from_cfg would write it (entries stripped), for has_changes """
    out = {name: bool(form.get(name)) for name in BOOL_FIELDS}
    out.update({name: _text(form, name) for name in TEXT_FIELDS})
    entities = form.get('entities') or {}
    out['entities'] = {name: bool(entities.get(name)) for name in ENTITIES}
    return out


def port_for_tls(port: str, tls: bool) -> str:
    """ TLS switched on with the plain port: the TLS port, and back; another port stays """
    text = (port or '').strip()
    if tls and text == str(PORT_PLAIN):
        return str(PORT_TLS)
    if not tls and text == str(PORT_TLS):
        return str(PORT_PLAIN)
    return port


def locked_on(cfg, remote: bool) -> frozenset:
    """ the switches of OPEN_LOCAL_ONLY the page must grey: from the remote GUI the off ones (the core refuses
    turning them on); locally none """
    if not remote:
        return frozenset()
    cfg = normalize_mqtt_cfg(cfg)
    return frozenset(name for name in OPEN_LOCAL_ONLY if cfg[name] is not True)


def needs_confirm_commands(cfg, form: dict) -> bool:
    """ commands go on now (off in the stored config): the page asks first """
    return bool(form.get('commands')) and normalize_mqtt_cfg(cfg)['commands'] is not True


def hints(cfg, form: dict, password=KEEP, call='') -> list:
    """ [(string key, args)] under the connection fields """
    out = []
    has_pass = password_set(cfg) if password is KEEP else bool(password)
    if not form.get('tls') and (_text(form, 'user') or has_pass):
        out.append(('mqtt_s_plain_warn', ()))
    prefix = clean_prefix(_text(form, 'prefix'))
    out.append(('mqtt_s_prefix_now', (effective_prefix({'prefix': prefix}, call),)))
    return out


# R83 (user decision: paho-mqtt optional, offered by the installer): the core's answer of mqtt.paho -> the text
# key of the notice on top of the page ('' = no notice: paho is there, or no answer - nothing known)
PAHO_NOTES = {'no_paho': 'mqtt_s_paho_missing', 'paho_old': 'mqtt_s_paho_old'}
PIP_MAX = 300
PIP_GENERIC = "python3 -m pip install 'paho-mqtt>=2.1,<2.2'"


def paho_note(ok, answer) -> str:
    if ok is not True or not isinstance(answer, dict):
        return ''
    return PAHO_NOTES.get(answer.get('paho'), '')


def paho_pip(answer) -> str:
    """ the pip command of the answer (one line, at most PIP_MAX characters); else the generic one """
    pip = answer.get('pip') if isinstance(answer, dict) else None
    if not isinstance(pip, str) or not pip.strip() or len(pip) > PIP_MAX or any(c in pip for c in '\r\n\t'):
        return PIP_GENERIC
    return pip.strip()
