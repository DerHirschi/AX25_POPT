"""
Configuration export/import (K5) - Tk-free core.

The stored format stays pickle (cfg/cfg_fnc.py). This module produces a readable,
lossless JSON view of selected configuration sections and imports it again:

    doc  = build_export(POPT_CFG, sections=['stations', 'ports'])
    text = dumps_export(doc)                       # or save_export(path, doc)
    doc  = loads_export(text)                      # or load_export(path); validates
    prev = preview_import(POPT_CFG, doc)           # per section: changes, restart hint
    res  = apply_import(POPT_CFG, doc, modes={'ports': MODE_MERGE})

Rules:
  - runtime data (MH, connect history, APRS tables, channel contents, ...) is never
    exported (RUNTIME_KEYS), the UserDB neither
  - secrets (keys like *_pass, token, api_key) are left out unless with_secrets=True
  - strip_addresses=True leaves out hosts/IPs (network ports, links, MCast, ...)
  - left-out values are listed in the header ('stripped'); an import keeps the
    current local value for them
  - no pickle is ever read from an export file (pickle runs code while loading)
  - before an import changes anything, the config files are copied to
    data/backup/<timestamp>/
"""
import base64
import copy
import datetime
import hashlib
import json
import logging
import os
import re
from collections import OrderedDict, deque

from cfg.cfg_backup import make_backup
from cfg.cfg_fnc import write_file_atomic, is_safe_call_dirname
from cfg.log_helpers import log_throttled, safe_text
from cfg.logger_config import logger, normalize_logging_cfg
from cfg.constant import CFG_data_path, CFG_usertxt_path, MAX_PORTS
from cfg.default_config import getNew_station_cfg, getNew_port_cfg
from cfg.rx_echo_cfg import links_from_cfg, cfg_from_links
from cfg.station_text_cfg import STAT_KEY as STATION_TEXT_KEY, normalize_station_text_cfg
from cfg.station_text_cfg import valid_variant as valid_text_variant, TEXT_KINDS as VARIANT_TEXT_KINDS
from cfg.schema import LOCAL_FIELDS, RUNTIME_SECTIONS, RUNTIME_SUBKEYS, is_local_field
from cfg.web_cfg import ALL_AREAS as WEB_AREAS     # bbs, sys and the remote GUI listener gui (S3.1)
from cfg.web_cfg import GUI_AREA as WEB_GUI_AREA, getNew_web_area_cfg
from fnc.file_fnc import get_str_fm_file, save_str_to_file

FORMAT_NAME = 'popt-config'
FORMAT_VERSION = 1
# Layout version of the exported sections; raised when a section changes incompatibly.
SCHEMA_VERSION = 1
MAX_IMPORT_SIZE = 32 * 1024 * 1024      # bytes; a real export is far smaller

from cfg.cfg_transfer_const import MODE_MERGE, MODE_REPLACE, MODES, SECTIONS  # noqa: F401  (R60: pure, the GUI's names)

# Runtime data: one table for import, PRP and web in cfg/schema (CONFIG>PRP-12). RUNTIME_KEYS: the old name.
RUNTIME_KEYS = RUNTIME_SECTIONS
# LOCAL_FIELDS that are not even exported: they name a place on this computer (R17 SOLL-5: a shared
# export must not show where received files go). The import keeps the local value (LOCAL_FIELDS).
NOT_EXPORTED_SUBKEYS = {
    'ft_cfg': ('rx_dir',),
    'aprs_srv': ('bind', 'allow'),      # the LAN of this computer (CONFIG>APRS-7 KANN-2); import keeps them local
    'printer_cfg': ('target', 'device', 'serial_port', 'file', 'lpr_queue', 'custom_init', 'custom_exit'),
    # station map MAP (P159, SECURITY>KOORDINATION-716): what this station shows and its public addresses are the
    # local sysop's decision; a file from another station must never publish an access (_write_section skips it)
    'station_info': ('access',),
}
# Runtime fields below a sub key ('*' = every entry): never exported, an import keeps the local value
# (IMPORT_LOCAL_PATHS). bbs_main l4_hint_sent / self_loop_hint: the BBS notes there what it told the sysop
# (bbs/bbs_cfg_check.RUNTIME_PARTNER_FIELDS); a copy from another host must neither set nor reset it.
NOT_EXPORTED_PATHS = {
    'bbs_main': (('fwd_bbs_cfg', '*', 'l4_hint_sent'), ('fwd_bbs_cfg', '*', 'self_loop_hint')),
    # BBS mail servers: the listen address and the TLS key/cert paths are this computer's (as aprs_srv bind/allow,
    # R17 SOLL-5); an import keeps the local values anyway (LOCAL_FIELDS, CONFIG>KOORDINATION F1 for BBS-126)
    # NNTP the same (spec bbs_nntp.md 6.7, finding N-C1), SMTP too (bbs_smtp.md 9, R70)
    'bbs_mail_servers': tuple((server, field) for server in ('pop3', 'nntp', 'smtp')
                              for field in ('bind', 'tls_cert', 'tls_key')),
}
# Sections whose changes only take effect after a restart of PoPT.
RESTART_SECTIONS = frozenset(('stations', 'ports', 'dualport', 'mcast', 'routing', 'database', 'web', 'extproc'))
# Station text files (data/userdata/<CALL>/<CALL><suffix>).
STATION_TEXT_FILES = OrderedDict([
    ('stat_parm_ctext',  '.ctx'),
    ('stat_parm_btext',  '.btx'),
    ('stat_parm_itext',  '.itx'),
    ('stat_parm_litext', '.litx'),
    ('stat_parm_atext',  '.atx'),
    ('stat_parm_utext',  '.utx'),     # unknown command text (DEV-CLI, U1)
])
# Keys holding a secret; matched against every dict key of an exported section.
SECRET_KEY = re.compile(r'(^|_)(pass|passwd|password|secret|token|api_?key)($|_)', re.I)
# Keys holding a host, IP or address; dropped with strip_addresses=True.
# 'bind': listen address, e.g. tcp_bind of the TNC2-EMU port (DEV-TNC, B-0208)
ADDRESS_KEY = re.compile(r'(^|_)(ip|host|addr|add|address|axip_port|bind)($|_)', re.I)
ADDRESS_LIST_KEYS = frozenset(('mcast_axip_list', 'protect', 'whitelist', 'arp', 'routes', 'allowed_hosts'))
# parm_PortParm is a device, no address ('6PACK': serial device + baud, DEV-Plan-Protokoll B-0222)
LOCAL_PORT_TYPES = frozenset(('KISSSER', 'AX25KERNEL', '6PACK'))


class TransferError(ValueError):
    """ Export file is unusable (format, version, content). Message is for the user. """


# ---------------------------------------------------------------------------
# Lossless JSON codec
# Plain JSON values stay as they are; everything else becomes {"__t": <type>, ...}.

_TAG = '__t'


def encode_value(obj):
    if obj is None or isinstance(obj, (bool, str)):
        return obj
    if isinstance(obj, (int, float)):
        return obj
    if isinstance(obj, (bytes, bytearray)):
        return {_TAG: 'bytes', 'b64': base64.b64encode(bytes(obj)).decode('ascii')}
    if isinstance(obj, list):
        return [encode_value(v) for v in obj]
    if isinstance(obj, tuple):
        return {_TAG: 'tuple', 'items': [encode_value(v) for v in obj]}
    if isinstance(obj, deque):
        return {_TAG: 'deque', 'items': [encode_value(v) for v in obj], 'maxlen': obj.maxlen}
    if isinstance(obj, (set, frozenset)):
        items = [encode_value(v) for v in obj]
        items.sort(key=lambda v: json.dumps(v, sort_keys=True))
        return {_TAG: 'frozenset' if isinstance(obj, frozenset) else 'set', 'items': items}
    if isinstance(obj, OrderedDict):
        return {_TAG: 'odict', 'items': [[encode_value(k), encode_value(v)] for k, v in obj.items()]}
    if isinstance(obj, dict):
        if all(isinstance(k, str) for k in obj) and _TAG not in obj:
            return {k: encode_value(v) for k, v in obj.items()}
        return {_TAG: 'dict', 'items': [[encode_value(k), encode_value(v)] for k, v in obj.items()]}
    if isinstance(obj, datetime.datetime):
        return {_TAG: 'datetime', 'iso': obj.isoformat()}
    if isinstance(obj, datetime.date):
        return {_TAG: 'date', 'iso': obj.isoformat()}
    if isinstance(obj, datetime.timedelta):
        return {_TAG: 'timedelta', 'days': obj.days, 'seconds': obj.seconds, 'us': obj.microseconds}
    raise TransferError('Typ {} kann nicht exportiert werden'.format(type(obj).__name__))


def _hashable(value):
    if isinstance(value, list):
        return tuple(_hashable(v) for v in value)
    if isinstance(value, dict):
        return tuple((k, _hashable(v)) for k, v in value.items())
    return value


def decode_value(obj):
    if isinstance(obj, list):
        return [decode_value(v) for v in obj]
    if not isinstance(obj, dict):
        return obj
    tag = obj.get(_TAG)
    if tag is None:
        return {k: decode_value(v) for k, v in obj.items()}
    try:
        if tag == 'bytes':
            return base64.b64decode(obj['b64'].encode('ascii'), validate=True)
        if tag == 'tuple':
            return tuple(decode_value(v) for v in obj['items'])
        if tag == 'deque':
            return deque((decode_value(v) for v in obj['items']), obj.get('maxlen'))
        if tag in ('set', 'frozenset'):
            items = (_hashable(decode_value(v)) for v in obj['items'])
            return frozenset(items) if tag == 'frozenset' else set(items)
        if tag in ('dict', 'odict'):
            pairs = [(_hashable(decode_value(k)), decode_value(v)) for k, v in obj['items']]
            return OrderedDict(pairs) if tag == 'odict' else dict(pairs)
        if tag == 'datetime':
            return datetime.datetime.fromisoformat(obj['iso'])
        if tag == 'date':
            return datetime.date.fromisoformat(obj['iso'])
        if tag == 'timedelta':
            return datetime.timedelta(days=obj['days'], seconds=obj['seconds'], microseconds=obj['us'])
    except (KeyError, TypeError, ValueError, AttributeError) as e:
        raise TransferError('Fehlerhafter Wert vom Typ {}: {}'.format(tag, e))
    raise TransferError('Unbekannter Typ {!r} in der Datei'.format(tag))


# ---------------------------------------------------------------------------
# Paths inside a section payload: tuples of keys/indexes

def _get_path(data, path):
    for key in path:
        if isinstance(data, dict) and key in data:
            data = data[key]
        elif isinstance(data, list) and isinstance(key, int) and 0 <= key < len(data):
            data = data[key]
        else:
            raise KeyError(path)
    return data


def _set_path(data, path, value):
    parent = _get_path(data, path[:-1])
    key = path[-1]
    if isinstance(parent, dict):
        parent[key] = value
    elif isinstance(parent, list) and isinstance(key, int) and 0 <= key < len(parent):
        parent[key] = value
    else:
        raise KeyError(path)


def _strip(data, path, test, stripped):
    """ Removes dict items for which test(key, value, parent) is true; records their paths. """
    if isinstance(data, dict):
        for key in list(data.keys()):
            if test(key, data[key], data):
                del data[key]
                stripped.append(path + (key,))
            else:
                _strip(data[key], path + (key,), test, stripped)
    elif isinstance(data, list):
        for i, value in enumerate(data):
            _strip(value, path + (i,), test, stripped)


def _is_secret(key, _value, _parent):
    return isinstance(key, str) and bool(SECRET_KEY.search(key))


def _is_address(key, value, parent):
    if not isinstance(key, str):
        return False
    if key == 'parm_PortParm':
        return parent.get('parm_PortTyp', '') not in LOCAL_PORT_TYPES
    if key in ADDRESS_LIST_KEYS:
        return True
    # by name only for plain values: routing has an 'ip' switch and an 'ip' sub config
    return isinstance(value, (str, tuple)) and bool(ADDRESS_KEY.search(key))


# ---------------------------------------------------------------------------
# Export

def _station_text_path(call: str, suffix: str) -> str:
    return '{0}{1}{2}/{2}{3}'.format(CFG_data_path, CFG_usertxt_path, call, suffix)


def _text_field_suffix(field: str):
    """ Text field -> file suffix: 'stat_parm_ctext' -> '.ctx', variant field 'stat_parm_ctext@kurz' ->
        '.kurz.ctx' (PRIO 52, cfg/station_text_cfg.py); None for anything else (never a path) """
    base, sep, variant = str(field).partition('@')
    suffix = STATION_TEXT_FILES.get(base)
    if suffix is None:
        return None
    if not sep:
        return suffix
    if suffix[1:] not in VARIANT_TEXT_KINDS:        # e.g. .utx: no variants
        return None
    return '.{}{}'.format(variant, suffix) if valid_text_variant(variant) else None


def _station_text_fields(conf) -> list:
    """ The text fields of one station: the base files, then those of its variants (not .utx) """
    fields = list(STATION_TEXT_FILES)
    variants = normalize_station_text_cfg((conf or {}).get(STATION_TEXT_KEY)).get('variants', [])
    fields += ['{}@{}'.format(field, variant) for variant in variants for field, suffix in STATION_TEXT_FILES.items()
               if suffix[1:] in VARIANT_TEXT_KINDS]
    return fields


def _drop_path(data, path):
    """ removes the dict key at path ('*' = every key of that dict) """
    if not isinstance(data, dict) or not path:
        return
    head, rest = path[0], path[1:]
    keys = list(data) if head == '*' else [head]
    for key in keys:
        if key not in data:
            continue
        if rest:
            _drop_path(data[key], rest)
        else:
            del data[key]


def _read_section(cfg, name: str, export: bool = False) -> dict:
    """ the config keys of section name, without runtime sub keys (export: also NOT_EXPORTED_SUBKEYS) """
    payload = {}
    for key in SECTIONS[name]:
        value = copy.deepcopy(cfg.get_CFG_by_key(key))
        for sub in RUNTIME_SUBKEYS.get(key, ()) + (NOT_EXPORTED_SUBKEYS.get(key, ()) if export else ()):
            if isinstance(value, dict):
                value.pop(sub, None)
        for path in (NOT_EXPORTED_PATHS.get(key, ()) if export else ()):
            _drop_path(value, path)
        payload[key] = value
    if name == 'stations':
        texts = {}
        for call in sorted(payload['stat_cfgs'].keys()):
            call_texts = {}
            for field in _station_text_fields(payload['stat_cfgs'][call]):
                text = get_str_fm_file(_station_text_path(call, _text_field_suffix(field)))
                if text:
                    call_texts[field] = text
            if call_texts:
                texts[call] = call_texts
        payload['texts'] = texts
    return payload


def build_export(cfg, sections=None, with_secrets=False, strip_addresses=False, popt_version='') -> dict:
    """ Export document (plain Python values) of the given sections; all when None. """
    names = list(SECTIONS.keys()) if sections is None else list(sections)
    unknown = [n for n in names if n not in SECTIONS]
    if unknown:
        raise TransferError('Unbekannte Bereiche: {}'.format(', '.join(unknown)))
    out_sections = OrderedDict()
    stripped = {}
    for name in SECTIONS:
        if name not in names:
            continue
        payload = _read_section(cfg, name, export=True)
        paths = []
        if not with_secrets:
            _strip(payload, (), _is_secret, paths)
        if strip_addresses:
            _strip(payload, (), _is_address, paths)
        out_sections[name] = payload
        if paths:
            stripped[name] = paths
    return OrderedDict([
        ('format', FORMAT_NAME),
        ('format_version', FORMAT_VERSION),
        ('schema', SCHEMA_VERSION),
        ('popt_ver', str(popt_version)),
        ('created', datetime.datetime.now().replace(microsecond=0).isoformat()),
        ('with_secrets', bool(with_secrets)),
        ('strip_addresses', bool(strip_addresses)),
        ('stripped', stripped),
        ('sections', out_sections),
    ])


def dumps_export(doc: dict) -> str:
    header = OrderedDict((k, v) for k, v in doc.items() if k not in ('stripped', 'sections'))
    header['stripped'] = {name: [encode_value(tuple(p)) for p in paths]
                          for name, paths in doc.get('stripped', {}).items()}
    header['sections'] = OrderedDict((name, encode_value(payload))
                                     for name, payload in doc.get('sections', {}).items())
    return json.dumps(header, ensure_ascii=False, indent=1) + '\n'


EXPORT_FILE_MODE = 0o600     # owner only: an export may hold secrets and station data (R17 S1)


def save_export(filename: str, doc: dict):
    """ Writes the export atomically: random temp file in the target directory (no
    predictable name), mode 0600 also when the file existed, fsync, rename. """
    text = dumps_export(doc)
    directory = os.path.dirname(os.path.abspath(filename))
    os.makedirs(directory, exist_ok=True)
    write_file_atomic(os.path.abspath(filename), lambda file: file.write(text.encode('utf-8')),
                      mode=EXPORT_FILE_MODE)


# ---------------------------------------------------------------------------
# Import: read + validate

def loads_export(text) -> dict:
    if isinstance(text, (bytes, bytearray)):
        if len(text) > MAX_IMPORT_SIZE:
            raise TransferError('Datei ist zu groß')
        try:
            text = bytes(text).decode('utf-8')
        except UnicodeDecodeError:
            raise TransferError('Datei ist kein UTF-8-Text (alte Pickle-Dateien werden nicht importiert)')
    try:
        raw = json.loads(text)
    except ValueError as e:
        raise TransferError('Datei ist kein gültiges JSON: {}'.format(e))
    if not isinstance(raw, dict) or raw.get('format') != FORMAT_NAME:
        raise TransferError('Datei ist kein PoPT-Konfigurationsexport')
    version = raw.get('format_version')
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        raise TransferError('Formatversion fehlt oder ist ungültig')
    if version > FORMAT_VERSION:
        raise TransferError('Formatversion {} ist neuer als diese PoPT-Version ({})'.format(version, FORMAT_VERSION))
    schema = raw.get('schema')
    if not isinstance(schema, int) or isinstance(schema, bool) or schema < 1:
        raise TransferError('Schema fehlt oder ist ungültig')
    if schema > SCHEMA_VERSION:
        raise TransferError('Schema {} ist neuer als diese PoPT-Version ({})'.format(schema, SCHEMA_VERSION))
    sections = raw.get('sections')
    if not isinstance(sections, dict):
        raise TransferError('Bereiche fehlen')
    doc = OrderedDict((k, raw[k]) for k in raw if k not in ('stripped', 'sections'))
    doc['sections'] = OrderedDict()
    doc['ignored'] = []
    for name, payload in sections.items():
        if name not in SECTIONS:
            doc['ignored'].append(name)
            continue
        payload = decode_value(payload)
        _check_section(name, payload)
        # config keys a newer PoPT added to a known section: skipped like unknown sections, the rest is imported
        for key in [k for k in payload if k not in SECTIONS[name] and not (name == 'stations' and k == 'texts')]:
            doc['ignored'].append(f'{name}.{key}')
            del payload[key]
        doc['sections'][name] = payload
    stripped = raw.get('stripped', {})
    if not isinstance(stripped, dict):
        raise TransferError('Liste der ausgelassenen Werte ist ungültig')
    doc['stripped'] = {}
    for name, paths in stripped.items():
        if name not in doc['sections']:
            continue
        if not isinstance(paths, list):
            raise TransferError('Liste der ausgelassenen Werte ist ungültig')
        decoded = [decode_value(p) for p in paths]
        if not all(isinstance(p, tuple) and p for p in decoded):
            raise TransferError('Liste der ausgelassenen Werte ist ungültig')
        doc['stripped'][name] = decoded
    return doc


def load_export(filename: str) -> dict:
    if os.path.getsize(filename) > MAX_IMPORT_SIZE:
        raise TransferError('Datei ist zu groß')
    with open(filename, 'rb') as f:
        return loads_export(f.read())


def _check_section(name: str, payload):
    if not isinstance(payload, dict):
        raise TransferError('Bereich {}: ungültiger Inhalt'.format(name))
    if name == 'stations':
        stations = payload.get('stat_cfgs', {})
        if not isinstance(stations, dict) or not isinstance(payload.get('texts', {}), dict):
            raise TransferError('Bereich stations: ungültiger Inhalt')
        for call, conf in stations.items():
            if not _valid_call(call) or not isinstance(conf, dict):
                raise TransferError('Station {!r}: ungültiger Eintrag'.format(call))
        for call, texts in payload.get('texts', {}).items():
            if not _valid_call(call) or not isinstance(texts, dict):
                raise TransferError('Texte für {!r}: ungültiger Eintrag'.format(call))
            for field, text in texts.items():
                if _text_field_suffix(field) is None or not isinstance(text, str):
                    raise TransferError('Texte für {}: ungültiges Feld {!r}'.format(call, field))
    if name == 'ports':
        ports = payload.get('port_cfgs', {})
        if not isinstance(ports, dict):
            raise TransferError('Bereich ports: ungültiger Inhalt')
        for port_id, conf in ports.items():
            if not isinstance(port_id, int) or isinstance(port_id, bool) or not 0 <= port_id < MAX_PORTS:
                raise TransferError('Port {!r}: ungültige Portnummer'.format(port_id))
            if not isinstance(conf, dict) or not conf.get('parm_PortTyp'):
                raise TransferError('Port {}: Porttyp fehlt'.format(port_id))


def _valid_call(call) -> bool:
    # A call becomes a directory name: no path parts, nothing hidden.
    return is_safe_call_dirname(call) and call.upper() != 'NOCALL'


# ---------------------------------------------------------------------------
# Import: compute the new values

def _merge(old, new):
    """ Deep merge: dicts are combined (new wins), everything else is taken from new. """
    if isinstance(old, dict) and isinstance(new, dict):
        result = copy.deepcopy(old)
        for key, value in new.items():
            result[key] = _merge(old.get(key), value) if key in old else copy.deepcopy(value)
        return result
    return copy.deepcopy(new)


def _merge_list(old, new):
    result = copy.deepcopy(old) if isinstance(old, list) else []
    for item in new:
        if item not in result:
            result.append(copy.deepcopy(item))
    return result


def _merge_by_name(old, new):
    """ Lists of dicts with a 'name': same name -> replaced by new, others kept/added in order. """
    result = copy.deepcopy(old) if isinstance(old, list) else []
    index = {item.get('name'): i for i, item in enumerate(result) if isinstance(item, dict)}
    for item in new if isinstance(new, list) else []:
        name = item.get('name') if isinstance(item, dict) else None
        if name in index:
            result[index[name]] = copy.deepcopy(item)
        else:
            index[name] = len(result)
            result.append(copy.deepcopy(item))
    return result


def _with_defaults(default, value):
    """ Flat fill with default sub keys, like Main_CFG._update_old_CFGs on load. """
    if not isinstance(default, dict) or not isinstance(value, dict):
        return value
    result = dict(default)
    result.update(value)
    return result


def _restore_stripped(old_payload, new_payload, paths):
    """ Values left out of the export keep their local value. """
    for path in paths:
        try:
            old_value = _get_path(old_payload, path)
        except KeyError:
            continue
        try:
            _set_path(new_payload, path, copy.deepcopy(old_value))
        except KeyError:
            continue


def _keep_local_allow_plain(old, new):
    """ allow_plain (listener without TLS outside loopback) is set only locally in the GUI (N51):
    the local value of each web area stays, whatever the file says. """
    if not isinstance(new, dict):
        return
    for area, area_cfg in new.items():
        if not isinstance(area_cfg, dict) or 'allow_plain' not in area_cfg:
            continue
        old_area = old.get(area) if isinstance(old, dict) else None
        area_cfg['allow_plain'] = old_area.get('allow_plain') is True if isinstance(old_area, dict) else False


# Config key -> key names that an import never takes from the file, at any depth: the local value
# stays (missing locally: the key is left out, the default applies). notify (Headless, R22b): a
# foreign file must not point the local bot token at another server (api_url) or other chats.
IMPORT_LOCAL_KEYS = {
    'notify': frozenset(('api_url', 'chat_ids')),
}


# Config key -> paths (dict keys) an import never takes from the file: the local value stays (missing
# locally: the default after normalization). security (SECURITY>CONFIG-1/-2, decision DEV-Koordination
# R27): a foreign export must neither make networks trusted nor switch the protection off. Rules and
# times may be imported; a weaker rule mode is reported (IMPORT_WEAKER_MODES).
IMPORT_LOCAL_PATHS = {
    # DX mode: port ids of another station mean other ports here (GUI>CONFIG-24, R43); --local takes them
    'dx_mode_cfg': (('ports',), ('port_params',)),
    # PRIO 145 (B-0578): the FTP data ports are ports of this computer, as the server ports (routing ip servers)
    'ft_cfg': (('ftp_pasv_ports',), ('ftp_lan_bind',), ('ftp_lan_port',)),     # PRIO 145 F5: this computer's
    'security': (('enabled',), ('tx_block',), ('auto_protect',), ('protect_private',), ('protect',),
                 ('whitelist',), ('trusted_proxies',), ('own_call_guard', 'known'),
                 ('own_call_guard', 'shared_ports')),
    # programs a remote sysop may run: a list for this machine; a foreign file must neither widen nor
    # replace it (up to '*') - CONFIG>PRP-19, SECURITY>PRP-27
    'prp_cfg': (('admin_run_cmd_whitelist',), ('ui_obj_bc_from',), ('ui_obj_mode',),
                ('admin_shell_calls',)),   # PRIO 104: who may open the shell (spec D.2)   # CONFIG>PRP-23
    # remote GPIO (SECURITY>KOORDINATION-540 SOLL 6, R72): a pin used here although it is taken (bus, ALT, busy)
    # is a decision at this computer - a file neither adds nor removes such a mark
    'gpio_cfg': (('*', 'taken_despite'),),
    # web bulletin distributors (webmail, DEV-Security M2): a permission of the sysop, never widened by a foreign
    # file (CONFIG>BBS-3)
    'bbs_main': (('web_bl_dist',),
                 # quick switch 'FWD active' (BBS>CONFIG-9, R41): the state of this BBS, a file neither pauses nor
                 # resumes its forward
                 ('fwd_paused',),
                 # bulletin groups (58d, BBS>CONFIG-10): the confirmed group names and each partner's group are a
                 # decision of this sysop; a foreign file neither confirms a group nor puts a partner into one
                 ('fwd_bl_groups_ok',), ('fwd_bbs_cfg', '*', 'fwd_bl_group'),
                 # FWDNEG (58e, BBS>CONFIG-11): the calls this sysop blocked for the negotiation
                 ('fwdneg_block',),
                 # runtime flag of the running BBS, not exported (NOT_EXPORTED_PATHS)
                 ('fwd_bbs_cfg', '*', 'l4_hint_sent'), ('fwd_bbs_cfg', '*', 'self_loop_hint')),
    # converse protection (bans, filters, regex patterns) and roles (admins, fixed channel operators, N118): this
    # host's own; a foreign file must neither bring nor lift them (SECURITY>CONVERSE-8 SOLL-2, -12 MUSS 2)
    # its TCP server for host links (PRIO 56 S2): address and port are this computer's, like the web listeners
    # (SECURITY>KOORDINATION-373, R66: every key with a bind or listen effect is in a protection list)
    'converse': (('guard',), ('admins',), ('chanops',), ('admin_needs_sys',), ('tcp_bind',), ('tcp_listen_port',)),
    # TNC2-EMU symlink of the pty: a path on this computer, an import must not plant or move it
    # (SECURITY>CONFIG-11 NIT). Only this field: the other port fields move with an import (CONFIG>PRP-10).
    'port_cfgs': (('*', 'parm_tnc2emu', 'pty_link'),),
    # rights block list (A23): the calls this sysop blocked; a foreign file neither empties nor fills it
    # (SECURITY>CONFIG-22 question, decided KOORDINATION>CONFIG-49)
    'glb_rights': (('block_list',),),
    # own APRS bulletins (N128, SECURITY>RECHTE-27 MUSS 1): who may send user lines and on which ports is this
    # sysop's decision; a foreign file neither empties the block or allow list nor adds ports
    'aprs_ais': (('aprs_bln_user_block',), ('aprs_bln_user_allow',), ('aprs_bln_user_ports',)),
    # web listeners (SECURITY>CONFIG-19 SOLL W6): the address a listener binds to, the certificate paths on this
    # computer and the proxy/host trust are this host's own; a foreign file must not move or open them
    # (port too: firewall and port forwarding are local, SECURITY>CONFIG-20)
    # every area of cfg/web_cfg.py, the remote GUI listener 'gui' included (SECURITY>KOORDINATION-373, R66: before
    # only bbs/sys - a file could open web.gui on 0.0.0.0 with the TLS files of this computer)
    # the remote GUI listener web.gui wholly (SECURITY>KOORDINATION-405 S2, R67): its limits (idle_s, max_s,
    # keepalive, max_gui, max_unauth, max_conn, max_conn_ip, login_deadline_s, max_body ...) guard this host - a
    # file must not raise them. Every key of its factory area, so a new key is covered at once; only 'enabled'
    # stays out: a file may switch the listener off, never on (IMPORT_NEVER_SWITCHED_ON)
    'web': tuple((area, key) for area in WEB_AREAS if area != WEB_GUI_AREA
                 for key in ('host', 'port', 'tls_cert', 'tls_key', 'behind_proxy', 'allowed_hosts'))
           + tuple((WEB_GUI_AREA, key) for key in sorted(getNew_web_area_cfg(WEB_GUI_AREA)) if key != 'enabled')
           # System-Web from the network (P100 W3-2, KOORDINATION): set only at this computer, never by a file
           + (('sys', 'net'),),
}
# Config key -> (path to the rules dict, modes from weak to strong, normalizer): an import that makes a mode
# weaker than the local one is taken, but reported for a local check. Compared are the effective modes
# after the normalizer on both sides, per rule and per service (a service without its own mode: the rule
# mode; a stored per_service replaces the defaults, so a service the file leaves out counts too).
IMPORT_WEAKER_MODES = {
    'security': (('rules',), ('off', 'warn', 'ban'), 'core.security.config.normalize_security_cfg'),
}


def _keep_local_paths(key, old, new, paths, kept, new_entry_quiet=False):
    """ The values at paths in new set back to old (removed if old has none); kept gets each path
    whose value in the file differs (also an 'off' or empty one: switching protection off counts).
    A '*' in a path stands for every key of new at that level (ports by id), paired with old by key; an entry
    new here with an empty value in the file is no note (a new port brings its default ''). """
    for path in paths:
        if '*' in path:
            star = path.index('*')
            old_node, new_node = old, new
            for part in path[:star]:
                old_node = old_node.get(part) if isinstance(old_node, dict) else None
                new_node = new_node.get(part) if isinstance(new_node, dict) else None
            if not isinstance(new_node, dict):
                continue
            old_node = old_node if isinstance(old_node, dict) else {}
            old_by_text = {str(k): v for k, v in old_node.items()}
            for name, sub in new_node.items():
                before = old_node[name] if name in old_node else old_by_text.get(str(name))
                _keep_local_paths('.'.join((key,) + tuple(path[:star]) + (str(name),)), before, sub,
                                  (path[star + 1:],), kept, new_entry_quiet=True)
            continue
        old_node, new_node = old, new
        for part in path[:-1]:
            old_node = old_node.get(part) if isinstance(old_node, dict) else None
            if isinstance(new_node, dict) and not isinstance(new_node.get(part), dict) \
                    and isinstance(old_node, dict):
                new_node[part] = {}         # the file lacks the node: the local value must still stay
            new_node = new_node.get(part) if isinstance(new_node, dict) else None
        if not isinstance(new_node, dict):
            continue
        leaf = path[-1]
        before = old_node[leaf] if isinstance(old_node, dict) and leaf in old_node else _MISSING
        if leaf in new_node and not _same_value(new_node[leaf], before) \
                and not (new_entry_quiet and before is _MISSING and _is_empty_value(new_node[leaf])):
            kept.append('.'.join((key,) + tuple(path)))
        if before is _MISSING:
            new_node.pop(leaf, None)
        else:
            new_node[leaf] = copy.deepcopy(before)


def _web_gui_unknown_dropped(old, new, kept):
    """ web.gui keys the factory area does not know (SECURITY>KOORDINATION-408): a foreign file brings none - a
    local one stays as it is, also when the file lacks it, like every known key (IMPORT_LOCAL_PATHS). kept gets
    each key the file changes. """
    area = new.get(WEB_GUI_AREA) if isinstance(new, dict) else None
    if not isinstance(area, dict):
        return
    old_area = old.get(WEB_GUI_AREA) if isinstance(old, dict) and isinstance(old.get(WEB_GUI_AREA), dict) else {}
    known = getNew_web_area_cfg(WEB_GUI_AREA)
    for key in [k for k in area if k not in known]:
        before = old_area.get(key, _MISSING)
        if not _same_value(area[key], before):
            kept.append(f'web.{WEB_GUI_AREA}.{key}')
        if before is _MISSING:
            area.pop(key)
        else:
            area[key] = copy.deepcopy(before)
    for key in [k for k in old_area if k not in known and k not in area]:
        area[key] = copy.deepcopy(old_area[key])        # only here, the file lacks it: put back (SECURITY>PLAN-WIZARD-4)


def _weaker_modes(key, old, new, rules_path, order, normalizer, weaker):
    """ weaker gets 'key.rules.<id>[.per_service.<service>].mode: local -> file' for each effective mode the
    file makes weaker (SECURITY>CONFIG-4: services of both sides, after the normalizer) """
    import importlib
    module, _, func = normalizer.rpartition('.')
    normalize = getattr(importlib.import_module(module), func)

    def rules(root):
        root = normalize(copy.deepcopy(root) if isinstance(root, dict) else {})
        for part in rules_path:
            root = root.get(part) if isinstance(root, dict) else None
        return root if isinstance(root, dict) else {}

    def effective(rule, service):
        rule = rule if isinstance(rule, dict) else {}
        per = rule.get('per_service') if isinstance(rule.get('per_service'), dict) else {}
        conf = per.get(service) if service is not None and isinstance(per.get(service), dict) else {}
        return conf.get('mode', rule.get('mode'))

    def rank(mode):
        return order.index(mode) if mode in order else None

    old_rules, new_rules = rules(old), rules(new)
    base = '.'.join((key,) + tuple(rules_path))
    for rule_id in list(old_rules) + [r for r in new_rules if r not in old_rules]:
        before_rule, after_rule = old_rules.get(rule_id), new_rules.get(rule_id)
        services = []
        for rule in (before_rule, after_rule):
            per = rule.get('per_service') if isinstance(rule, dict) else None
            services += [svc for svc in (per if isinstance(per, dict) else {}) if svc not in services]
        for service in [None] + services:
            before, after = effective(before_rule, service), effective(after_rule, service)
            if rank(before) is not None and rank(after) is not None and rank(after) < rank(before):
                path = f'{base}.{rule_id}.mode' if service is None else f'{base}.{rule_id}.per_service.{service}.mode'
                weaker.append(f'{path}: {before} -> {after}')


# Rights of unknown stations (KOORDINATION>CONFIG-49): an import takes default_level, but a level above the
# local one is an opening of the node, reported like a weaker security mode (and confirmed in a --local import).
# Rank by the commands without login (N54/U-1: 'minimal' is the old guest, 'guest' the TNN-like read-only level;
# a guard test checks minimal <= telnet_guest <= guest <= basic in the factory table, SECURITY>CONFIG-23).
# Unknown (own) levels rank like 'extended' after and 0 before: a change to one counts as an opening.
RIGHT_LEVEL_RANK = {'minimal': 0, 'telnet_guest': 1, 'guest': 2, 'basic': 3, 'extended': 4, 'admin': 5}
_RANK_UNKNOWN = RIGHT_LEVEL_RANK['extended']
_RIGHTS_OPEN_SWITCHES = (('remote_access_allowed', True), ('login_required_for_extended', False))


def _rights_openings(old, new) -> list:
    """ 'glb_rights.<key>: local -> file' for each way the file opens the node to unknown stations """
    old = old if isinstance(old, dict) else {}
    new = new if isinstance(new, dict) else {}
    out = []
    before, after = old.get('default_level'), new.get('default_level')
    if after != before and RIGHT_LEVEL_RANK.get(after, _RANK_UNKNOWN) > RIGHT_LEVEL_RANK.get(before, 0):
        out.append(f'glb_rights.default_level: {before} -> {after}')
    for key, open_value in _RIGHTS_OPEN_SWITCHES:
        if key in new and new[key] is open_value and old.get(key) is not open_value:
            out.append(f'glb_rights.{key}: {old.get(key)} -> {new[key]}')
    return out


def _merge_mcast_members(old, new):
    """ MCast import in MERGE mode (decision DEV-Koordination R28, MULTICAST>CONFIG-8 b): the channel members
    are combined, never dropped. A member is in one channel only (B17): a call that is in a local channel
    stays there; calls of the file that are in no local channel are added to their channel of the file.
    REPLACE takes the members of the file. """
    old_ch = old.get('mcast_ch_conf') if isinstance(old, dict) else None
    new_ch = new.get('mcast_ch_conf') if isinstance(new, dict) else None
    if not isinstance(old_ch, dict) or not isinstance(new_ch, dict):
        return
    local = set()
    for conf in old_ch.values():
        if isinstance(conf, dict) and isinstance(conf.get('ch_members'), (list, tuple)):
            local.update(conf['ch_members'])
    for ch_id, conf in new_ch.items():
        if not isinstance(conf, dict):
            continue
        before = old_ch.get(ch_id)
        members = list(before.get('ch_members') or []) if isinstance(before, dict) else []
        for call in conf.get('ch_members') or []:
            if call not in local and call not in members:
                members.append(call)
                local.add(call)         # a file with a call in two channels: only the first one (B17)
        conf['ch_members'] = members


def _keep_local_keys(old, new, names):
    """ new with the keys in names (at any depth) set back to their value in old """
    if not isinstance(new, dict):
        return
    old = old if isinstance(old, dict) else {}
    for key in list(new):
        if key in names:
            if key in old:
                new[key] = copy.deepcopy(old[key])
            else:
                del new[key]
        else:
            _keep_local_keys(old.get(key), new[key], names)
    for key in names:
        if key in old and key not in new:
            new[key] = copy.deepcopy(old[key])


# Config key -> paths (dict keys, '*' = every entry) of switches an import never switches on: the
# value stays 'off' unless it was on locally already (same entry), the file may switch it off. They
# make PoPT send or connect by itself, and entry keys (port numbers) of a foreign file need not match.
# bbs_main (B-0293, CONFIG>BBS-1): MAIL beacon per port, forward started by a partner's beacon.
# port_cfgs (KOORDINATION>PLAN-PROTOKOLL, DAMA): master (PoPT then controls the stations on the channel) and
# slave mode (text: anything but 'off' is on) - switched on only locally, like PRP.
IMPORT_NEVER_SWITCHED_ON = {
    # passive forward (PRIO 57): listening to other stations is a decision of the sysop
    # guest_sp_sysop: a guest without login may write to the sysop - a decision of the sysop (BBS>CONFIG-4)
    # fwd_balance_pn: which partners take the private mail of this BBS is a decision of this sysop (58d, BBS>CONFIG-6)
    'bbs_main': (('mail_beacon', '*', 'enabled'), ('fwd_bbs_cfg', '*', 'fwd_on_beacon'), ('passive_fwd',),
                 ('guest_sp_sysop',), ('fwd_bbs_cfg', '*', 'fwd_balance_pn'),
                 # FWDNEG (58e): accepting the negotiation is a decision of this sysop (BBS>CONFIG-11)
                 ('fwdneg_accept',),
                 # R42 block A: master switch for outgoing forward calls; a file never switches them on here
                 ('auto_conn',),
                 # UDB GET (PRIO 91 S3f): giving the user DB out as a file is a decision of this sysop
                 ('udb_get_enabled',),
                 # R83 P120 F5: WP queries at other boxes send PNs in this sysop's name (KOORDINATION>BBS-591)
                 ('wp_ask',)),
    # RNR channel courtesy (R43, B-0500): PoPT then sends RNR to its peers by itself - switched on only locally
    # timing automatic (P99 (2), SECURITY>DIREWOLF-24): changes port values from measurements the air can sway -
    # switched on only locally
    'port_cfgs': (('*', 'parm_dama_master'), ('*', 'parm_dama_slave_mode'), ('*', 'parm_rnr_courtesy'),
                  ('*', 'parm_timing_auto')),
    # own call guard: the measurement records paths of other stations into a file, a decision of the user
    # (N71); a foreign export must not start it (SECURITY>CONFIG-4)
    'security': (('own_call_guard', 'measure'),),
    # guestbook: guests write into this node; a decision of the sysop, not of a foreign export (R35)
    'guestbook': (('on',),),
    # printer: printing and echo printing are a decision at this station (CONFIG>TNC-5)
    'printer_cfg': (('on',), ('monitor',)),
    # network inventory (PRIO 63 B2): collects and stores data of the net, a decision of the local sysop
    'net_inventory': (('enabled',),),
    # DX mode (PRIO 53): starting by itself with a DX alarm is a decision of the local sysop (X1)
    'dx_mode_cfg': (('auto_on_dx_alarm',),),
    # audit export (DEV-Statistik U8): writing a file of events and logs is a decision of this sysop
    'stat_audit_export': (('enabled',),),
    # station dump (PRIO 65 D2c): writes to the disk at an interval, a decision of the local sysop (CONFIG>LOGS-5)
    'log_cfg': (('dump_on',),),
    # remote GPIO and MQTT per pin (SECURITY>KOORDINATION-540 SOLL 6, R72): a file never releases a pin for the
    # remote GPIO or MQTT, like prp_cfg.ui_gpio_enabled; the sensor releases: _gpio_import_never_opens
    'gpio_cfg': (('*', 'remote_read'), ('*', 'remote_set'), ('*', 'mqtt_read'), ('*', 'mqtt_switch')),
    # PRP (CONFIG>PRP-18): PRP over UI opens the station to datagrams, RUN_COMMAND runs programs - both only
    # by the local sysop, like the remote admin lock (_PROTECTED_PRP_PREFIX); a file may switch them off
    'prp_cfg': (('ui_enabled',), ('admin_run_cmd',), ('ui_obj_enabled',), ('ui_obj_passive',),
                # PRIO 104 (spec D.2): the console and its root/transcript switches only locally
                ('admin_shell',), ('admin_shell_root_ok',), ('admin_shell_transcript',),
                ('ui_gpio_enabled',)),     # PRIO 106: remote GPIO only by the local sysop (PRP_GPIO.md section 5)
    # webmail (SECURITY>WEB-12 M5): writing mails over the web page is a decision of the local sysop
    # web listeners (SECURITY>CONFIG-19 SOLL W6): a file may switch a web area off, never on
    # System-Web actions (stage B, SECURITY>WEB-30 1): switched on only locally in the GUI
    # the remote GUI listener (S3.1) like the other areas: a file may switch it off, never on (KOORDINATION-373)
    'web': (('bbs', 'send'), ('bbs', 'send_bulletins'), ('sys', 'sys_actions'))
           + tuple((area, 'enabled') for area in WEB_AREAS),
    # converse (PRIO 56): the host links connect to other hosts by themselves, the TCP server takes connects
    # from the network - both switched on only locally (SECURITY>KOORDINATION-373)
    'converse': (('host_enabled',), ('tcp_listen',)),
    # own APRS bulletins (N128, SECURITY>RECHTE-27 MUSS 1): PoPT then sends by itself, user lines under the
    # user's call - switched on only locally; the sysop lines of a file arrive stopped (_bln_lines_stopped)
    # D13.28: an APRS beacon of the file goes on air at once - switched on only where the same one is on here
    'aprs_ais': (('aprs_bln_tx_active',), ('aprs_bln_user_tx',), ('aprs_beacons', '*', 'be_enabled')),
    # the file area (R73, SECURITY>KOORDINATION-593 S2): files of this computer for radio users, uploads onto its
    # disk, private folders - a file may switch them off, never on
    'ft_cfg': (('share_enabled',), ('share_upload_enabled',), ('share_private_enabled',), ('share_yapp_ri',),
               # PACSAT (SECURITY>FILETRANSFER-30): the server and the requests send by themselves; the port lists
               # stay as the file has them - without the switch they do nothing
               ('pb_tx_enabled',), ('pb_req_enabled',),
               # PRIO 145 (B-0578): anonymous FTP over the NET/ROM IP; F1 plain password, F5 the LAN way (B-0580)
               ('ftp_anon_enabled',), ('ftp_plain_enabled',), ('ftp_lan_enabled',)),
}
_SWITCH_OFF_TEXT = ('', 'off')


def _switch_is_on(value) -> bool:
    if isinstance(value, str):
        return value.strip().lower() not in _SWITCH_OFF_TEXT
    return value is True


def _switch_kept(before, value):
    """ bool switch: True only if it was True locally; text mode (e.g. DAMA slave 'off'/'fixed'/'auto'):
        a mode other than 'off' only if the local one was not 'off' either, else 'off' """
    if isinstance(value, str):
        return value if not _switch_is_on(value) or _switch_is_on(before) else 'off'
    return before is True and value is True


def _never_switched_on(old, new, path):
    """ new with the switch at path (see IMPORT_NEVER_SWITCHED_ON) on only where old had it on too """
    if not path or not isinstance(new, dict):
        return
    old = old if isinstance(old, dict) else {}
    # entry keys: port ids are int, older stands may have str (BBS>CONFIG-1): 0 and '0' are the same entry
    old_by_text = {str(key): value for key, value in old.items()}
    head, rest = path[0], path[1:]
    for key in (list(new) if head == '*' else [head] if head in new else []):
        before = old[key] if key in old else old_by_text.get(str(key))
        if rest:
            _never_switched_on(before, new[key], rest)
        else:
            new[key] = _switch_kept(before, new[key])


# Global incoming mode (R43, SKIZZE_R43_EINGANGSMODUS 2.1): 'allow' | 'ignore' | 'reject' of all ports. An import
# never opens the station; the rule is DEV-Security's core.security.incoming.import_mode (an unknown value of the
# file counts as 'ignore', fail closed).
def _incoming_mode_never_opens(old, new, kept):
    """ security.incoming_mode of new after import_mode; kept gets the path when the file would open a closed
    station (the local mode stays). Closing (allow -> ignore/reject) and ignore <-> reject are taken. """
    if not isinstance(new, dict) or 'incoming_mode' not in new:
        return
    from core.security.incoming import import_mode
    before = old.get('incoming_mode') if isinstance(old, dict) else None
    after = new['incoming_mode']
    result = import_mode(before, after)
    if result != after:
        kept.append('security.incoming_mode')
    new['incoming_mode'] = result


def _route_auto_never_applied(old, new, kept):
    """ NETX automatic mode (bbs_netx.md 3.6.2): a file never switches stage 2 (apply with limits) on - its 2 is
    taken as 1 (suggest) unless the local value is 2 already; 0 and 1 of the file are taken (it may lower it). The
    bool rule of IMPORT_NEVER_SWITCHED_ON would turn the int into False. kept gets the path when 2 became 1. """
    if not isinstance(new, dict) or 'route_auto' not in new:
        return
    before = old.get('route_auto') if isinstance(old, dict) else None
    after = new['route_auto']
    if after == 2 and type(after) is int and not (before == 2 and type(before) is int):
        new['route_auto'] = 1
        kept.append('bbs_main.route_auto')


_LINK_ID = ('name', 'call', 'mode', 'port_id', 'via')
_BLN_LINE_ID = ('id', 'group', 'text', 'ports')


def _bln_lines_stopped(old, new, kept):
    """ Own APRS bulletins (N128, decision KOORDINATION to SECURITY-375): a sysop line of the file arrives stopped
    unless the same line (id, group, text, ports) is active here already - with the master switch on locally it
    would go on air at once. kept gets the path when a line was stopped. """
    if not isinstance(new, dict) or not isinstance(new.get('aprs_bln_tx'), list):
        return
    old = old if isinstance(old, dict) else {}
    local_on = {tuple(repr(line.get(k)) for k in _BLN_LINE_ID)
                for line in old.get('aprs_bln_tx') or [] if isinstance(line, dict) and line.get('active') is True}
    stopped = False
    for line in new['aprs_bln_tx']:
        if isinstance(line, dict) and line.get('active') is True \
                and tuple(repr(line.get(k)) for k in _BLN_LINE_ID) not in local_on:
            line['active'] = False
            stopped = True
    if stopped:
        kept.append('aprs_ais.aprs_bln_tx.active')


# GCV-96 (blackbox E10.08G, handbook: 1 to 7): written out, cfg imports nothing from ax25aprs (CONFIG>APRS-12);
# a test compares them with ax25aprs.aprs_limits_constant
DIGI_MAX_HOPS_RANGE = (1, 7)
DIGI_MAX_HOPS_DEFAULT = 2


def _digi_hops_in_range(old, new, kept):
    """ aprs_digi.digi_max_hops of the file outside 1..7 (or no whole number) is not taken: the local value stays
    (the default if that is unusable too); kept gets the path. Before, 0 and 9 were stored without a word (the digi
    itself clamps them, but the settings showed a value the handbook does not allow). """
    if not isinstance(new, dict) or 'digi_max_hops' not in new:
        return
    low, high = DIGI_MAX_HOPS_RANGE

    def usable(value):
        return isinstance(value, int) and not isinstance(value, bool) and low <= value <= high

    if usable(new['digi_max_hops']):
        return
    before = (old or {}).get('digi_max_hops') if isinstance(old, dict) else None
    new['digi_max_hops'] = before if usable(before) else DIGI_MAX_HOPS_DEFAULT
    kept.append('aprs_digi.digi_max_hops')


def _beacons_stopped(old, new, kept):
    """ D13.28: a beacon of the file (beacon_tasks) arrives switched off unless the same entry (port, own call,
    destination, type - _local_entry_id) is on here already; with the beacons switched on it would send at once.
    kept gets the path when one was switched off. """
    if not isinstance(new, list):
        return
    local_on = {_local_entry_id('beacon_tasks', item) for item in (old if isinstance(old, list) else [])
                if isinstance(item, dict) and item.get('is_enabled') is True}
    stopped = False
    for item in new:
        if isinstance(item, dict) and item.get('is_enabled') is True \
                and _local_entry_id('beacon_tasks', item) not in local_on:
            item['is_enabled'] = False
            stopped = True
    if stopped:
        kept.append('beacon_tasks.is_enabled')


def _limit_value(cfg, key, default, low, high) -> int:
    """ a console limit as prp_shell.limits counts it: clamped to its range, unreadable or missing = default """
    value = cfg.get(key, default) if isinstance(cfg, dict) else default
    try:
        value = int(value) if not isinstance(value, bool) else default
    except (TypeError, ValueError):     # unreadable: the default, as prp_shell.limits
        value = default
    return min(high, max(low, value))


def _shell_limits_only_lowered(old, new, kept):
    """ KOORDINATION D5 (R72, spec prp.md D.2): an import may only lower the four console limits of prp_cfg, never
    raise them. A value of the file that would count higher than the local one (also a missing or unreadable one,
    which counts as the default) is set back to the local value; kept gets the path when the file had one. """
    if not isinstance(new, dict):
        return
    from prp.prp_shell_const import LIMITS     # standard library only; the ranges of D.2
    old = old if isinstance(old, dict) else {}
    for key, (default, low, high) in LIMITS.items():
        if _limit_value(new, key, default, low, high) <= _limit_value(old, key, default, low, high):
            continue                    # lower or the same (a missing value counts as the default)
        if key in new and not _same_value(new[key], old.get(key, _MISSING)):
            kept.append(f'prp_cfg.{key}')
        if key in old:
            new[key] = copy.deepcopy(old[key])
        else:
            new.pop(key, None)          # nothing stored here: the default stays


def _gpio_sensor_released(entry) -> bool:
    return entry is True or (isinstance(entry, dict) and entry.get('remote_read') is True)


def _gpio_import_never_opens(old, new, kept):
    """ SECURITY>KOORDINATION-540 SOLL 6 (R72, PRP_GPIO.md 5): what an import of gpio_cfg may not open for the
    remote GPIO and MQTT, besides the switches (IMPORT_NEVER_SWITCHED_ON) and taken_despite (IMPORT_LOCAL_PATHS):
    - the limits remote_max_s, remote_pulse_ms and mqtt_max_s are only lowered (the rule of the remote GUI,
      core.ui_port.net_admin.gpio_limit_raised: 0 of remote_max_s = no limit, an invalid value = raised; a pin
      new here compares with the default); a raised one keeps the local value, else the default;
    - a release does not move along (SECURITY>PRP-76 SOLL 1, KOORDINATION): while a pin entry is released here or
      after the import (cfg.gpio_fields.gpio_released: any of the four switches, the read ones too - a moved read
      release makes another line readable), its line fields (GPIO_LINE_FIELDS: pin, direction, start value,
      polarity, task, reset_on_close) stay local; the list is the one of the remote GUI (net_admin, DEV-Rechte);
    - a sensor of remote_sensors is never released or changed while released: the local entry stays (none: the
      sensor stays out).
    kept gets 'gpio_cfg.<pin>.<field>' / 'gpio_cfg.remote_sensors.<name>' for every value set back. """
    if not isinstance(new, dict):
        return
    from cfg.gpio_fields import GPIO_LINE_FIELDS, gpio_released
    from core.ui_port.net_admin import GPIO_LOWER_ONLY, GPIO_SENSORS_KEY, gpio_limit_raised
    old = old if isinstance(old, dict) else {}
    for pin, conf in new.items():
        if pin == GPIO_SENSORS_KEY or not isinstance(conf, dict):
            continue
        was = old.get(pin) if isinstance(old.get(pin), dict) else {}
        if (pin in old and gpio_released(old[pin])) or gpio_released(conf):
            for key in sorted(GPIO_LINE_FIELDS):
                if _same_value(conf.get(key, _MISSING), was.get(key, _MISSING)):
                    continue
                kept.append(f'gpio_cfg.{pin}.{key}')
                if key in was:
                    conf[key] = copy.deepcopy(was[key])
                else:
                    conf.pop(key, None)     # not set here: the default of the GPIO side stays
        for key in sorted(GPIO_LOWER_ONLY):
            if key not in conf or not gpio_limit_raised(key, was.get(key), conf[key]):
                continue
            kept.append(f'gpio_cfg.{pin}.{key}')
            if key in was:
                conf[key] = copy.deepcopy(was[key])
            else:
                conf.pop(key)               # the default of the GPIO side counts
    sensors = new.get(GPIO_SENSORS_KEY)
    if sensors is None:
        return
    before = old.get(GPIO_SENSORS_KEY) if isinstance(old.get(GPIO_SENSORS_KEY), dict) else {}
    if not isinstance(sensors, dict):       # unknown shape: the local entry stays
        kept.append(f'gpio_cfg.{GPIO_SENSORS_KEY}')
        new[GPIO_SENSORS_KEY] = copy.deepcopy(before)
        return
    for name in list(sensors):
        if not _gpio_sensor_released(sensors[name]) or _same_value(sensors[name], before.get(name, _MISSING)):
            continue
        kept.append(f'gpio_cfg.{GPIO_SENSORS_KEY}.{name}')
        if name in before:
            sensors[name] = copy.deepcopy(before[name])
        else:
            sensors.pop(name)


def _converse_links_never_switched_on(old, new):
    """ An import never switches conversd host links on (review R21c): the master switch host_enabled
    and each link keep 'off' unless they were on locally already (a link: same name, call, mode, port
    and path). The file may switch them off. """
    if not isinstance(new, dict):
        return
    old = old if isinstance(old, dict) else {}
    new['host_enabled'] = old.get('host_enabled') is True and new.get('host_enabled') is True
    local_on = {tuple(repr(link.get(k)) for k in _LINK_ID)
                for link in old.get('host_links') or [] if isinstance(link, dict) and link.get('enabled') is True}
    for link in new.get('host_links') or []:
        if isinstance(link, dict):
            link['enabled'] = link.get('enabled') is True and tuple(repr(link.get(k)) for k in _LINK_ID) in local_on



# Routing import (KOORDINATION>CONFIG-50, rules by DEV-NetRom NETROM>CONFIG-5). A foreign file never
# makes the node send or connect by itself and never lifts a protection the station has:
# - 'on' switches (node, NRR checks, automatic locks, kernel TUN, servers on the NET/ROM IP, bridges, unknown
#   stations for autorouting) stay on only if they were on locally: file AND local; ip.allowed_nets, the server ports
#   and ip.kernel (all but 'enabled') stay local;
# - protections (export/transit only the neighbour, hidden, on-demand link, auto locks) stay set:
#   file OR local, per call (a call may have links on several ports: on at any of them counts);
# - lock lists (no_export_via, no_transit_with, check.blocked, ip.no_ip_links) are joined;
# - a link is active only if the same link (call, type, port, digis, AXIP address) was active locally;
# - autorouting per port: the file may switch a port off, not on or to another mode; limits: the
#   lower value (max_km: 0 = no limit).
_RT_LINK_ID = ('call', 'typ', 'port_id', 'digis', 'axip_ip', 'axip_port')
_RT_LINK_PROTECT = ('export_self_only', 'transit_self_only', 'hidden', 'constatus')
_RT_LINK_LISTS = ('no_export_via', 'no_transit_with')


def _rt_call(value) -> str:
    call = str(value or '').strip().upper()
    return call[:-2] if call.endswith('-0') else call


def _rt_int(value, default=0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _rt_link_id(link) -> tuple:
    return (_rt_call(link.get('call')), str(link.get('typ', 'N') or 'N').upper(), _rt_int(link.get('port_id')),
            tuple(_rt_call(c) for c in link.get('digis') or []), str(link.get('axip_ip') or '').strip(),
            _rt_int(link.get('axip_port')))


def _rt_and(old, new, key, default=False):
    """ new[key] = file AND local (an 'on' switch the file cannot switch on) """
    if isinstance(new, dict) and key in new:
        before = old.get(key, default) if isinstance(old, dict) else default
        new[key] = new[key] is True and before is True


def _rt_or(old, new, key):
    """ new[key] = file OR local (a protection the file cannot lift; local: its truth value) """
    if isinstance(new, dict) and isinstance(old, dict) and bool(old.get(key)):
        new[key] = True


def _rt_union_pairs(old_list, new_list) -> list:
    """ lock list joined, file order first; entries compared as JSON (pairs, calls) """
    result = list(new_list) if isinstance(new_list, list) else []
    seen = {json.dumps(item, sort_keys=True, default=str) for item in result}
    for item in old_list if isinstance(old_list, list) else []:
        text = json.dumps(item, sort_keys=True, default=str)
        if text not in seen:
            seen.add(text)
            result.append(copy.deepcopy(item))
    return result


def _routing_import_rules(old, new):
    if not isinstance(new, dict):
        return
    old = old if isinstance(old, dict) else {}
    _rt_and(old, new, 'enabled')
    # links: active only if active locally (same link); protections and lock lists per call
    old_links = [link for link in old.get('links') or [] if isinstance(link, dict)]
    active = {_rt_link_id(link) for link in old_links if link.get('enabled', True) is True}
    by_call = {}
    for link in old_links:
        by_call.setdefault(_rt_call(link.get('call')), []).append(link)
    for link in new.get('links') or []:
        if not isinstance(link, dict):
            continue
        link['enabled'] = link.get('enabled', True) is True and _rt_link_id(link) in active
        local = by_call.get(_rt_call(link.get('call')), [])
        for key in _RT_LINK_PROTECT:
            # truth value of the local entry; constatus missing locally = the default True (on demand)
            if any(bool(item.get(key, key == 'constatus')) for item in local):
                link[key] = True
        for key in _RT_LINK_LISTS:
            joined = link.get(key) if isinstance(link.get(key), list) else []
            for item in local:
                joined = _rt_union_pairs(item.get(key), joined)
            if joined or key in link:
                link[key] = joined
    # own stations: hidden stays
    old_local = {_rt_call(item.get('call')): item for item in old.get('local') or [] if isinstance(item, dict)}
    for item in new.get('local') or []:
        if isinstance(item, dict):
            _rt_or(old_local.get(_rt_call(item.get('call'))), item, 'hidden')
    # NRR checks send frames, automatic locks change the routing; manual locks are joined
    check, old_check = new.get('check'), old.get('check') if isinstance(old.get('check'), dict) else {}
    if isinstance(check, dict):
        for key in ('on_demand', 'cyclic', 'effect'):
            _rt_and(old_check, check, key)
        if 'blocked' in check or old_check.get('blocked'):
            check['blocked'] = _rt_union_pairs(old_check.get('blocked'), check.get('blocked'))
    ip, old_ip = new.get('ip'), old.get('ip') if isinstance(old.get('ip'), dict) else {}
    if isinstance(ip, dict):
        old_kernel = old_ip.get('kernel') if isinstance(old_ip.get('kernel'), dict) else {}
        _rt_and(old_kernel, ip.get('kernel'), 'enabled')
        if isinstance(ip.get('kernel'), dict):
            # PRIO 105 (Testwache MUSS 2): the kernel interface stays local as a whole (address, bits, device and any
            # other key); only 'enabled' comes as file AND local - a file never points it into the LAN
            enabled = ip['kernel'].get('enabled') is True and old_kernel.get('enabled') is True
            ip['kernel'] = dict(old_kernel, enabled=enabled)
        if 'no_ip_links' in ip or old_ip.get('no_ip_links'):
            ip['no_ip_links'] = _rt_union_pairs(old_ip.get('no_ip_links'), ip.get('no_ip_links'))
        # PRIO 105: a server on the NET/ROM IP is on only if it was on locally; the allowed senders stay local
        old_servers = old_ip.get('servers') if isinstance(old_ip.get('servers'), dict) else {}
        if isinstance(ip.get('servers'), dict):
            for name, entry in ip['servers'].items():
                old_entry = old_servers.get(name) if isinstance(old_servers.get(name), dict) else {}
                _rt_and(old_entry, entry, 'on')
                if isinstance(entry, dict):
                    # a file never sets a port, on or off (Testwache MUSS 1: a later 'on' would open it)
                    entry['port'] = old_entry.get('port', 0)
                    # FILETRANSFER>CORE-5 (F5): the way over IP over AX.25 file AND local, written whenever one side
                    # has it - a missing key would else mean the default of its name, wider than a local 'off'
                    from core.routing.ip.ip_config import ax25_way, ax25_written
                    if ax25_written(name, entry, old_entry):
                        entry['ax25'] = ax25_way(name, entry) and ax25_way(name, old_entry)
        if 'allowed_nets' in ip or 'allowed_nets' in old_ip:
            ip['allowed_nets'] = list(old_ip.get('allowed_nets') or [])
    # bridges: a class of routes may go out only if it may locally (missing locally: default open)
    bridge, old_bridge = new.get('bridge'), old.get('bridge') if isinstance(old.get('bridge'), dict) else {}
    if isinstance(bridge, dict):
        for src, targets in bridge.items():
            old_targets = old_bridge.get(src) if isinstance(old_bridge.get(src), dict) else {}
            if isinstance(targets, dict):
                for dst in list(targets):
                    _rt_and(old_targets, targets, dst, default=True)
    # autorouting (TNN L4AUTO)
    auto, old_auto = new.get('auto'), old.get('auto') if isinstance(old.get('auto'), dict) else {}
    if isinstance(auto, dict):
        _rt_and(old_auto, auto, 'unknown')
        for key in ('lock_export', 'lock_transit'):
            _rt_or(old_auto, auto, key)
        if 'max_links' in auto and 'max_links' in old_auto:
            auto['max_links'] = min(_rt_int(auto['max_links']), _rt_int(old_auto['max_links']))
        if 'max_km' in auto and 'max_km' in old_auto:
            limits = [v for v in (_rt_int(auto['max_km']), _rt_int(old_auto['max_km'])) if v > 0]
            auto['max_km'] = min(limits) if limits else 0
        ports = auto.get('ports')
        old_ports = {str(k): _rt_int(v) for k, v in (old_auto.get('ports') or {}).items()} \
            if isinstance(old_auto.get('ports'), dict) else {}
        if isinstance(ports, dict):
            for port in list(ports):
                mode, before = _rt_int(ports[port]), old_ports.get(str(port), 0)
                if mode != 0 and mode != before:
                    if before:
                        ports[port] = before
                    else:
                        del ports[port]


def _ext_process_no_autostart(imported) -> list:
    """ Copy of imported program instances with autostart switched off """
    result = copy.deepcopy(imported) if isinstance(imported, list) else []
    for item in result:
        if isinstance(item, dict):
            item['autostart'] = False
    return result


def _ext_process_review(doc, names) -> list:
    """ Names of imported program instances the user has to check (and start by hand) """
    if 'extproc' not in names:
        return []
    items = doc['sections'].get('extproc', {}).get('ext_process', [])
    if not isinstance(items, list):
        return []
    return [item.get('name') for item in items if isinstance(item, dict) and isinstance(item.get('name'), str)]


_MISSING = object()


def _local_field_defaults(cfg, key) -> dict:
    """ Defaults of the LOCAL_FIELDS of config key: used when a field has no local value (new entry) """
    from cfg.default_config import getNew_pipe_cfg, getNew_BEACON_cfg, getNew_BBS_FWD_cfg, getNew_1wire_device_cfg
    from cfg.ext_process_cfg import EXT_PROCESS_KEYS
    entry = dict(pipe_cfgs=getNew_pipe_cfg, beacon_tasks=getNew_BEACON_cfg, bbs_main=getNew_BBS_FWD_cfg,
                 ext_process=lambda: copy.deepcopy(EXT_PROCESS_KEYS),
                 **{'1wire_cfg': lambda: getNew_1wire_device_cfg('')}).get(key)
    result = {}
    default = cfg.get_default_CFG_by_key(key)
    if isinstance(default, dict):
        result.update(default)
    if entry is not None:
        result.update(entry())
    if key == 'pipe_cfgs':
        # a pipe new from a file is a UI pipe until set up here: it takes no connects (SECURITY>CONFIG-12)
        result['pipe_parm_Proto'] = False
    return result


def _is_empty_value(value) -> bool:
    """ '' / None / 0 / empty container, also ('', 0): nothing worth a review note """
    if isinstance(value, (list, tuple)):
        return all(_is_empty_value(item) for item in value)
    if isinstance(value, dict):
        return not value
    return value in ('', None, 0, False)


def _same_value(a, b) -> bool:
    """ equal as JSON: a tuple from the local config equals the list from the file """
    return json.dumps(a, sort_keys=True, default=str) == json.dumps(b, sort_keys=True, default=str)


def _local_entry_id(key, item):
    """ how an imported list entry finds its local counterpart (None: no match by content) """
    if key == 'ext_process':
        return item.get('name')
    if key == 'beacon_tasks':
        return item.get('port_id'), item.get('own_call'), item.get('dest_call'), item.get('typ')
    return None


def _pipes_against_path_rule(pipe_cfgs) -> set:
    """ CORE-266 (E13.88): the keys of the pipes whose TX/RX path from the file breaks the path rule
    (core/pipe/paths.check_area: a new path outside data/pipe/<id>/, '..', a symlink out ...). With --local their
    local fields stay local as after a "no", even after "yes". A rule that cannot run: every pipe (fail closed).
    Logged with the keys only, never a path """
    try:
        from core.pipe.paths import check_area
        bad = {key for key, _field, _reason in check_area(pipe_cfgs)}
    except Exception as ex:     # noqa: BLE001  fail closed: no pipe path from the file
        logger.warning(f'Config import: pipe paths not checked ({type(ex).__name__}), they stay local')
        return set(pipe_cfgs)
    if bad:
        logger.warning(f"Config import: pipe path outside data/pipe/<id>/ refused, the local fields stay: "
                       f"{', '.join(sorted(str(k)[:64] for k in bad))}")
    return bad


def _keep_local_fields(key, old, new, fields, defaults, kept, path):
    """
    Sets the LOCAL_FIELDS (fields) in new back to their value in old, at any depth; dict entries pair
    by key, list entries by _local_entry_id. Without a local value: the default, else the field is
    removed (the code default applies). kept gets the path of every field whose value from the file
    was not taken (pipe finding M10).
    """
    if isinstance(new, list):
        olds = [item for item in old if isinstance(item, dict)] if isinstance(old, list) else []
        for index, item in enumerate(new):
            if not isinstance(item, dict):
                continue
            ident = _local_entry_id(key, item)
            before = next((o for o in olds if ident is not None and _local_entry_id(key, o) == ident), None)
            label = item.get('name') if isinstance(item.get('name'), str) else index
            _keep_local_fields(key, before, item, fields, defaults, kept, f'{path}[{label}]')
        return
    if not isinstance(new, dict):
        return
    old = old if isinstance(old, dict) else {}
    old_by_text = {str(k): v for k, v in old.items()}
    for name in list(new):
        before = old[name] if name in old else old_by_text.get(str(name), _MISSING)
        if not is_local_field(name, fields):
            _keep_local_fields(key, None if before is _MISSING else before, new[name], fields, defaults, kept,
                               f'{path}.{name}')
            continue
        value = before if before is not _MISSING else defaults.get(name, _MISSING)
        if not _same_value(new[name], value) and not _is_empty_value(new[name]):
            kept.append(f'{path}.{name}')
        if value is _MISSING:
            del new[name]
        else:
            new[name] = copy.deepcopy(value)
    for name, value in old.items():
        if name not in new and is_local_field(name, fields):
            new[name] = copy.deepcopy(value)


# Remote commands (PRP RUN_COMMAND, G7 of the headless gap report): even a console import with local fields
# (V1) takes them only after a question of their own. key -> (paths kept like IMPORT_LOCAL_PATHS, switches kept
# like IMPORT_NEVER_SWITCHED_ON).
REMOTE_CMD_PATHS = {
    'prp_cfg': ((('admin_run_cmd_whitelist',),), (('admin_run_cmd',),)),
}
LOCAL_VALUE_MAX = 80        # characters of a value shown in the local preview


_MASKED_KEYS = frozenset(name for names in IMPORT_LOCAL_KEYS.values() for name in names)  # api_url, chat_ids
# a URL: scheme, user info (never shown: 'user:pass@', SECURITY>WEB-72 KANN 1), host, the rest; re.S with \Z: a URL
# with a '\n' is still cut
_URL = re.compile(r'^([a-z][a-z0-9+.-]*://)(?:[^/?#@]*@)?([^/?#@]*)(.*)\Z', re.I | re.S)


def _show_value(path, value) -> str:
    """ a value for the local preview: secrets and notify targets masked (a Telegram api_url holds the bot
    token, SECURITY>CONFIG-22 B), a URL only up to its host, long values cut """
    if value is _MISSING:
        return '-'
    if any(_is_secret(part, None, None) or part in _MASKED_KEYS for part in path):
        return '***' if not _is_empty_value(value) else "''"
    match = _URL.match(value) if isinstance(value, str) else None
    if match and '@' in value:
        value = f'{match.group(1)}...'     # SECURITY>WEB-74: an '@' anywhere - only the scheme (fail closed)
    elif match and match.group(3):
        value = f'{match.group(1)}{match.group(2)}/...'     # only up to the host
    text = json.dumps(encode_value(value), ensure_ascii=False, default=str)
    return text if len(text) <= LOCAL_VALUE_MAX else text[:LOCAL_VALUE_MAX - 3] + '...'


def _value_at(data, path):
    try:
        return _get_path(data, path)
    except KeyError:
        return _MISSING


def _local_paths(before, after, path=(), out=None, limit=500) -> list:
    """ like _diff, but lists of the same length (program instances, beacons) by index: each field shown """
    out = [] if out is None else out
    if len(out) >= limit:
        return out
    if isinstance(before, dict) and isinstance(after, dict):
        for key in list(before) + [k for k in after if k not in before]:
            _local_paths(before.get(key, _MISSING), after.get(key, _MISSING), path + (key,), out, limit)
    elif isinstance(before, list) and isinstance(after, list) and len(before) == len(after):
        for index, (one, two) in enumerate(zip(before, after)):
            _local_paths(one, two, path + (index,), out, limit)
    elif before is _MISSING or after is _MISSING or not _same_value(before, after):
        out.append(path)
    return out


def _local_differences(before, after) -> list:
    """ (path text, shown value before, shown value after) for each change from before to after """
    return [('.'.join(str(part) for part in path), _show_value(path, _value_at(before, path)),
             _show_value(path, _value_at(after, path))) for path in _local_paths(before, after)]


def _binds_open(host) -> bool:
    """ a bind address of a port that takes connects from the network: '' and 0.0.0.0 mean every interface """
    text = str(host or '').strip().lower().strip('[]')
    return text in ('', '0.0.0.0', '::') or not (text == 'localhost' or text == '::1' or text.startswith('127.'))


# port types that listen on an IP address (the import of a port is its purpose: they are taken, but warned)
PORT_LISTEN_TYPES = ('TELNET', 'AXIP', 'TNC-EMU-TCP-SRV')


def _port_listener_warnings(old_ports, new_ports) -> list:
    """ ports of the file that listen on the network and did not so here (SECURITY>KOORDINATION-373): a Telnet
    or AXIP port on all interfaces or a foreign address, a TNC2 emulator with a TCP server off loopback """
    out = []
    old_ports = old_ports if isinstance(old_ports, dict) else {}
    for port_id, conf in (new_ports or {}).items() if isinstance(new_ports, dict) else ():
        if not isinstance(conf, dict):
            continue
        before = old_ports.get(port_id) if isinstance(old_ports.get(port_id), dict) else {}
        typ = str(conf.get('parm_PortTyp') or '').upper()
        parm = conf.get('parm_PortParm')
        host, port = (tuple(parm) + ('', 0))[:2] if isinstance(parm, (list, tuple)) else ('', 0)
        if typ in PORT_LISTEN_TYPES and _binds_open(host):
            old_parm = before.get('parm_PortParm')
            same = (str(before.get('parm_PortTyp') or '').upper() == typ
                    and isinstance(old_parm, (list, tuple)) and tuple(old_parm)[:2] == (host, port))
            if not same:
                out.append((WARN_LISTENER, 'Listener opens to the network: port {} {} {}:{}'.format(
                    port_id, typ, host or '*', port)))
        emu = conf.get('parm_tnc2emu')
        if isinstance(emu, dict) and str(emu.get('transport') or '').lower() == 'tcp' \
                and not _is_loopback(emu.get('tcp_bind')):
            old_emu = before.get('parm_tnc2emu') if isinstance(before.get('parm_tnc2emu'), dict) else {}
            if (old_emu.get('transport'), old_emu.get('tcp_bind')) != (emu.get('transport'), emu.get('tcp_bind')):
                out.append((WARN_LISTENER, 'Listener opens to the network: port {} TNC2EMU {}:{}'.format(
                    port_id, emu.get('tcp_bind'), emu.get('tcp_port'))))
    return out


def _is_loopback(host) -> bool:
    text = str(host or '').strip().lower().strip('[]')
    return text in ('', 'localhost', '::1') or text.startswith('127.')


# warning kinds (audit 'warn' of a --local import, SECURITY>CONFIG-22 C)
WARN_LISTENER, WARN_PROGRAM, WARN_PROTECTION, WARN_REMOTE_CMDS, WARN_TRUST = (
    'listener', 'program', 'protection', 'remote_cmds', 'trust')
# paths whose list widening is a trust (networks, proxies, hosts, calls that may do more)
_TRUST_LEAVES = frozenset(('whitelist', 'trusted_proxies', 'known', 'shared_ports', 'allowed_hosts',
                           'web_bl_dist', 'ui_obj_bc_from', 'admin_run_cmd_whitelist', 'behind_proxy'))


def _expand(node, path, prefix=()):
    """ (concrete path, value) for path with '*' = every key of node at that level """
    if not path:
        yield prefix, node
        return
    head, rest = path[0], path[1:]
    if not isinstance(node, dict):
        return
    for key in (list(node) if head == '*' else [head] if head in node else []):
        yield from _expand(node[key], rest, prefix + (key,))


def _node(root, path):
    for part in path:
        if isinstance(root, dict) and part in root:
            root = root[part]
        elif isinstance(root, dict) and str(part) in {str(k) for k in root}:
            root = next(v for k, v in root.items() if str(k) == str(part))
        else:
            return _MISSING
    return root


def _generic_warnings(old: dict, new: dict) -> list:
    """ SOLL A (SECURITY>CONFIG-22): on the local paths and never-on switches, a switch that goes on, a list
    that gets new elements (and on the protection layer a switch that goes off or a list that gets shorter)
    -> [(kind, text)]. Text modes count as switches only on IMPORT_NEVER_SWITCHED_ON paths ('off' = off). """
    out, seen = [], set()
    rules = [(key, paths, False) for key, paths in IMPORT_LOCAL_PATHS.items()] + \
            [(key, paths, True) for key, paths in IMPORT_NEVER_SWITCHED_ON.items()]

    def is_on(value, text_mode):
        return value is True or (text_mode and isinstance(value, str) and _switch_is_on(value))

    def compare(key, parts, before, after, text_mode):
        name = '.'.join(str(p) for p in (key,) + parts)
        if name in seen:
            return
        seen.add(name)
        trust = any(str(part) in _TRUST_LEAVES for part in parts)
        kind = WARN_TRUST if trust else WARN_PROTECTION
        if isinstance(after, dict):
            old_dict = before if isinstance(before, dict) else {}
            for sub_key, value in after.items():
                compare(key, parts + (sub_key,), old_dict.get(sub_key, _MISSING), value, text_mode)
            if key == 'security':
                for sub_key, value in old_dict.items():
                    if sub_key not in after and not _is_empty_value(value):
                        out.append((WARN_PROTECTION, f'Protection list shortened: {name}.{sub_key}'))
        elif is_on(after, text_mode) and not is_on(before, text_mode):
            out.append((kind, f'Switched on: {name}'))
        elif isinstance(after, (list, tuple)):
            old_items = list(before) if isinstance(before, (list, tuple)) else []
            added = [item for item in after if item not in old_items]
            removed = [item for item in old_items if item not in after]
            if added:
                out.append((WARN_TRUST if key == 'security' else kind, f'List widened: {name} (+{len(added)})'))
            if removed and key == 'security':
                out.append((WARN_PROTECTION, f'Protection list shortened: {name} (-{len(removed)})'))
        elif key == 'security' and before is True and after is not True:
            out.append((WARN_PROTECTION, f'Protection off: {name}'))

    for key, paths, text_mode in rules:
        if key not in new:
            continue
        for path in paths:
            for concrete, after in _expand(new[key], path):
                compare(key, concrete, _node(old.get(key), concrete), after, text_mode)
    return out


def local_warning_kinds(old: dict, new: dict) -> list:
    """ [(kind, text)] of local_warnings """
    warnings = []
    web = new.get('web') if isinstance(new.get('web'), dict) else None
    for area in WEB_AREAS:
        conf = web.get(area) if web and isinstance(web.get(area), dict) else None
        if conf and conf.get('enabled') is True and not _is_loopback(conf.get('host')):
            warnings.append((WARN_LISTENER, 'Listener opens to the network: web {} {}:{}'.format(
                area, conf.get('host'), conf.get('port'))))
    conv = new.get('converse') if isinstance(new.get('converse'), dict) else None
    if conv and conv.get('tcp_listen') is True and not _is_loopback(conv.get('tcp_bind')):
        warnings.append((WARN_LISTENER, 'Listener opens to the network: converse {}:{}'.format(
            conv.get('tcp_bind'), conv.get('tcp_listen_port'))))
    warnings += _port_listener_warnings(old.get('port_cfgs'), new.get('port_cfgs'))
    ais_old = old.get('aprs_ais') if isinstance(old.get('aprs_ais'), dict) else {}
    ais = new.get('aprs_ais') if isinstance(new.get('aprs_ais'), dict) else None
    if ais and isinstance(ais.get('aprs_bln_tx'), list):
        before = {tuple(repr(ln.get(k)) for k in _BLN_LINE_ID) for ln in ais_old.get('aprs_bln_tx') or []
                  if isinstance(ln, dict) and ln.get('active') is True}
        for line in ais['aprs_bln_tx']:
            if isinstance(line, dict) and line.get('active') is True \
                    and tuple(repr(line.get(k)) for k in _BLN_LINE_ID) not in before:
                warnings.append((WARN_PROTECTION, 'Bulletin goes on air: aprs_ais.aprs_bln_tx BLN{}{}'.format(
                    safe_text(line.get('id'), 1), safe_text(line.get('group'), 5))))
    srv = new.get('aprs_srv') if isinstance(new.get('aprs_srv'), dict) else None
    if srv and srv.get('on') is True and not _is_loopback(srv.get('bind')):
        warnings.append((WARN_LISTENER, 'Listener opens to the network: aprs_srv {}'.format(srv.get('bind'))))
    for item in new.get('ext_process') or ():
        if isinstance(item, dict) and item.get('autostart') is True:
            warnings.append((WARN_PROGRAM, 'Program will be started: {} ({})'.format(item.get('exe'),
                                                                                     item.get('name'))))
    sec_old = old.get('security') if isinstance(old.get('security'), dict) else {}
    sec_new = new.get('security') if isinstance(new.get('security'), dict) else None
    if sec_new is not None:
        for switch in ('enabled', 'tx_block', 'auto_protect'):
            if sec_old.get(switch) is True and sec_new.get(switch) is not True:
                warnings.append((WARN_PROTECTION, 'Protection off: security.{}'.format(switch)))
        mode_old, mode_new = sec_old.get('incoming_mode', 'allow'), sec_new.get('incoming_mode', 'allow')
        if mode_new == 'allow' and mode_old != 'allow':
            warnings.append((WARN_PROTECTION, 'Incoming connections opened on all ports: security.incoming_mode '
                                              '{} -> allow'.format(mode_old)))
        elif mode_new != mode_old:
            what = 'closed on all ports' if mode_old == 'allow' else 'changed on all ports'
            warnings.append((WARN_PROTECTION, 'Incoming connections {}: security.incoming_mode {} -> {}'.format(
                what, mode_old, mode_new)))
    prp = new.get('prp_cfg') if isinstance(new.get('prp_cfg'), dict) else None
    if prp and prp.get('admin_run_cmd') is True:
        warnings.append((WARN_REMOTE_CMDS, 'Remote commands on: prp_cfg.admin_run_cmd (whitelist {})'.format(
            _show_value(('admin_run_cmd_whitelist',), prp.get('admin_run_cmd_whitelist')))))
    texts = {text for _kind, text in warnings}
    warnings += [(kind, text) for kind, text in _generic_warnings(old, new) if text not in texts]
    for line in _rights_openings(old.get('glb_rights'), new.get('glb_rights')):
        warnings.append((WARN_PROTECTION, 'Node opened: ' + line))
    return warnings


def local_warnings(old: dict, new: dict) -> list:
    """ Plain warnings for a console import with local fields (V1): a listener opens to the network, a
    program starts by itself, the protection goes off or gets weaker, a switch goes on, a trust list widens,
    the node opens to unknown stations. old/new: section payloads (_new_section). """
    return [text for _kind, text in local_warning_kinds(old, new)]


def _path_problem(path, device=False) -> str:
    """ '' when path can be used: a device must exist; a file may be new but its folder must be writable """
    text = str(path or '').strip()
    if not text:
        return ''
    if os.path.exists(text):
        return '' if os.access(text, os.W_OK) else 'not writable'
    if device:
        return 'missing'
    folder = os.path.dirname(os.path.abspath(text))
    return '' if os.path.isdir(folder) and os.access(folder, os.W_OK) else 'folder missing or not writable'


def pipe_questions(old: dict, plain: dict, local: dict) -> list:
    """ Pipes that need a question of their own in a console import with local fields (PLAN-HEADLESS>CONFIG-5):
    [(pipe key, text)] for a pipe the local fields turn into a connected one (Proto/permanent on: it takes
    connects to its own call into a local backend) or into a TCP server on a non-loopback address. plain: the
    section of a normal import, local: with the local fields. """
    result = []
    pipes = local.get('pipe_cfgs') if isinstance(local.get('pipe_cfgs'), dict) else {}
    before = plain.get('pipe_cfgs') if isinstance(plain.get('pipe_cfgs'), dict) else {}
    for key, conf in pipes.items():
        if not isinstance(conf, dict) or _same_value(conf, before.get(key)):
            continue
        was = before.get(key) if isinstance(before.get(key), dict) else {}
        backend = conf.get('pipe_parm_backend')
        texts = []
        for switch in ('pipe_parm_Proto', 'pipe_parm_permanent'):
            if conf.get(switch) is True and was.get(switch) is not True:
                texts.append('takes connects to {} on port {} into backend {} ({})'.format(
                    conf.get('pipe_parm_own_call') or key, conf.get('pipe_parm_port'), backend, switch))
        address = conf.get('pipe_be_address')
        host = address[0] if isinstance(address, (list, tuple)) and address else None
        if backend == 'tcp-server' and host is not None and not _is_loopback(host):
            texts.append('opens a TCP port to the network: {}:{}'.format(host, address[1] if len(address) > 1
                                                                          else ''))
        if texts:
            result.append((key, 'Pipe {}: {}'.format(key, '; '.join(texts))))
    return result


def pipe_path_warnings(local: dict) -> list:
    """ pipe files and serial devices of the import that cannot be used here (shown at the console only) """
    warnings = []
    pipes = local.get('pipe_cfgs') if isinstance(local.get('pipe_cfgs'), dict) else {}
    for key, conf in pipes.items():
        if not isinstance(conf, dict):
            continue
        paths = [('pipe_parm_pipe_tx', conf.get('pipe_parm_pipe_tx'), False),
                 ('pipe_parm_pipe_rx', conf.get('pipe_parm_pipe_rx'), False)]
        address = conf.get('pipe_be_address')
        if conf.get('pipe_parm_backend') == 'serial' and isinstance(address, (list, tuple)) and address:
            paths.append(('device', address[0], True))
        for field, path, device in paths:
            problem = _path_problem(path, device)
            if problem:
                warnings.append('Pipe {}: {} {} {}'.format(key, field, path, problem))
    return warnings


def _planned_port_ids(cfg, doc, names) -> set:
    """ port numbers after the import: the local ports plus those of a 'ports' section imported at the same
    time (ports are added or replaced, never removed), so that an automation rule for a port that comes with
    the same file is not refused (R41, CONFIG>PLAN-AUTOMATION) """
    ports = set(cfg.get_port_CFGs())
    if 'ports' in names:
        for port_id in (doc['sections'].get('ports') or {}).get('port_cfgs') or {}:
            try:
                ports.add(int(port_id))
            except (TypeError, ValueError):
                pass        # not a port number: the import refuses that port entry anyway
    return ports


def _new_section(cfg, name, payload, *args, **kwargs):
    """ _build_section; a broken value of the file (a list where a table belongs ...) that a normalizer cannot
    read refuses the import of the file instead of an exception in the GUI or the console """
    try:
        old, new = _build_section(cfg, name, payload, *args, **kwargs)
        if name == 'security':
            _check_security_types(new)
        return old, new
    except TransferError:
        raise
    except (AttributeError, TypeError, ValueError, KeyError, IndexError) as ex:
        logger.warning(f'Config import: section {name} not readable: {type(ex).__name__}')
        raise TransferError('Bereich {}: ungültiger Inhalt ({})'.format(name, type(ex).__name__))


def _check_security_types(new):
    """ the security normalizer drops a list or table of the wrong type silently (CONFIG>SECURITY-24); in an
    import that would take the local protection away without a word, so a wrong type refuses the file """
    from core.security.config import validate_security_cfg
    sec = new.get('security') if isinstance(new, dict) else None
    if not isinstance(sec, dict):
        return
    bad = [key for key, msg in validate_security_cfg(sec) if str(msg).startswith('no ')]
    if bad:
        raise TransferError('Bereich security: ungültiger Inhalt ({})'.format(', '.join(sorted(set(bad)))))


def _probe_writes(cfg, planned):
    """ Every planned section once through the setters of a copy of cfg, before anything is written: a value
    the normalizer of a setter cannot read refuses the import instead of stopping it half written """
    config = getattr(cfg, '_config', None)
    if not isinstance(config, dict):
        return
    probe = copy.copy(cfg)
    probe._config = dict(config)
    probe._config['port_cfgs'] = dict(config.get('port_cfgs', {}) or {})
    # set_logging_cfg also sets the live log handler: only its normalizer here
    probe.set_logging_cfg = lambda value: normalize_logging_cfg(copy.deepcopy(value))
    for name, _old, new in planned:
        if name == 'stations':
            continue        # checked by loads_export; its write saves files
        try:
            _write_section(probe, name, copy.deepcopy(new))
        except (AttributeError, TypeError, ValueError, KeyError, IndexError) as ex:
            logger.warning(f'Config import: section {name} not writable: {type(ex).__name__}')
            raise TransferError('Bereich {}: ungültiger Inhalt ({})'.format(name, type(ex).__name__))


def _build_section(cfg, name, payload, mode, stripped_paths, kept=None, weaker=None, refused=None, taken=None,
                   port_ids=None, local=False, remote_cmds=False, pipes_refused=()):
    """ -> (old, new) of section name; kept (list) gets the LOCAL_FIELDS / IMPORT_LOCAL_PATHS paths not
    taken from the file, weaker (list) the rule modes the file weakens (IMPORT_WEAKER_MODES), refused (list)
    the automation rules not taken ('automation_rules_cfg.rules.<id>: reason'), taken (list) the automation
    rules that are new or changed (for the audit); port_ids: the ports an automation rule may use (default:
    the local ports, see _planned_port_ids).
    local (V1, console only, after the sysop's confirmation): the local fields, paths, keys and switches
    (LOCAL_FIELDS, IMPORT_LOCAL_PATHS, IMPORT_LOCAL_KEYS, IMPORT_NEVER_SWITCHED_ON, program autostart) are
    taken from the file too; web allow_plain never, and the remote commands (REMOTE_CMD_PATHS) only with
    remote_cmds; pipes_refused: pipe keys whose local fields stay local all the same (own question per pipe,
    PLAN-HEADLESS>CONFIG-5). """
    old = _read_section(cfg, name)
    new = {}
    for key in SECTIONS[name]:
        if key == 'portGroup_cfg' and key not in payload and payload.get('dualPort_cfg'):
            # export of an older version: only Dual-Port -> port groups from it (DEV-AX25, N35)
            from ax25.ax25_ports.port_group import portgroup_cfg_from_dualport
            groups = copy.deepcopy(old[key]) if mode == MODE_MERGE and isinstance(old[key], dict) else {}
            groups.update(portgroup_cfg_from_dualport(payload['dualPort_cfg']))
            new[key] = groups
            continue
        if key not in payload:
            new[key] = copy.deepcopy(old[key])
            continue
        imported = payload[key]
        if key in ('stat_cfgs', 'port_cfgs'):
            factory = getNew_station_cfg if key == 'stat_cfgs' else getNew_port_cfg
            entries = copy.deepcopy(old[key]) if isinstance(old[key], dict) else {}
            for entry_id, conf in imported.items():
                base = entries.get(entry_id, {}) if mode == MODE_MERGE else {}
                entry = _with_defaults(factory(), _merge(base, conf))
                if key == 'stat_cfgs':
                    entry['stat_parm_Call'] = entry_id
                else:
                    entry['parm_PortNr'] = entry_id
                entries[entry_id] = entry
            new[key] = entries
        elif key == 'rx_echo_cfg':
            # merge per port pair: a rule in the file replaces the local one for the same src -> dst
            links = links_from_cfg(imported)
            if mode == MODE_MERGE:
                links = links_from_cfg(old[key]) + links
            new[key] = cfg_from_links(links)
        elif key == 'ext_process':
            # managed programs (DEV-Direwolf): merge by instance name, the file wins.
            # Imported instances never start by themselves: paths from a foreign file are checked first.
            if not local:
                imported = _ext_process_no_autostart(imported)
            new[key] = _merge_by_name(old[key], imported) if mode == MODE_MERGE else imported
        elif key == 'converse' and mode == MODE_MERGE and isinstance(imported, dict):
            # host links (conversd partners) by name: the file wins, local partners stay
            value = _merge(old[key], imported)
            if 'host_links' in imported:
                value['host_links'] = _merge_by_name(old[key].get('host_links'), imported['host_links'])
            new[key] = _with_defaults(cfg.get_default_CFG_by_key(key), value)
        elif key == 'automation_rules_cfg':
            # own automation rules: schema, GPIO never, unknown ports refused, foreign rules come in off
            from automation.rules_store import for_import
            ports = set(cfg.get_port_CFGs()) if port_ids is None else port_ids
            new[key], rejected = for_import(imported, old[key], port_ok=lambda p: p in ports,
                                            merge=(mode == MODE_MERGE))
            if refused is not None:
                # reasons may quote field names of the file: shortened for GUI and console
                refused.extend(f'automation_rules_cfg.rules.{str(rid)[:40]}: {str(why)[:120]}'
                               for rid, why in rejected)
            if taken is not None:
                before = {r.get('id'): r for r in (old[key] or {}).get('rules', []) if isinstance(r, dict)}
                taken.extend(r for r in new[key]['rules'] if before.get(r['id']) != r)
        elif isinstance(imported, list):
            new[key] = _merge_list(old[key], imported) if mode == MODE_MERGE else copy.deepcopy(imported)
        elif isinstance(imported, dict):
            value = _merge(old[key], imported) if mode == MODE_MERGE else copy.deepcopy(imported)
            new[key] = _with_defaults(cfg.get_default_CFG_by_key(key), value)
            for sub in RUNTIME_SUBKEYS.get(key, ()):
                new[key].pop(sub, None)         # restored from the running config on write
        else:
            new[key] = copy.deepcopy(imported)
    if name == 'web':
        _keep_local_allow_plain(old['web'], new['web'])
    if name == 'mcast' and mode == MODE_MERGE:
        _merge_mcast_members(old.get('mcast_cfg'), new.get('mcast_cfg'))
    for key, names in (() if local else IMPORT_LOCAL_KEYS.items()):
        if key in new and key in payload:
            _keep_local_keys(old.get(key), new[key], names)
    for key, fields in (() if local else LOCAL_FIELDS.items()):
        if key in new and key in payload:
            _keep_local_fields(key, old.get(key), new[key], fields, _local_field_defaults(cfg, key),
                               kept if kept is not None else [], key)
    for key, paths in (() if local else IMPORT_LOCAL_PATHS.items()):
        if key in new and key in payload:
            _keep_local_paths(key, old.get(key), new[key], paths, kept if kept is not None else [])
    if not local and 'web' in new and 'web' in payload:
        _web_gui_unknown_dropped(old.get('web'), new['web'], kept if kept is not None else [])
    for key, (rules_path, order, normalizer) in IMPORT_WEAKER_MODES.items():
        if key in new and key in payload:
            _weaker_modes(key, old.get(key), new[key], rules_path, order, normalizer,
                          weaker if weaker is not None else [])
    if 'glb_rights' in new and 'glb_rights' in payload and weaker is not None:
        weaker.extend(_rights_openings(old.get('glb_rights'), new['glb_rights']))
    for key, paths in (() if local else IMPORT_NEVER_SWITCHED_ON.items()):
        if key in new and key in payload:
            for path in paths:
                _never_switched_on(old.get(key), new[key], path)
    if 'bbs_main' in new and 'bbs_main' in payload:
        _route_auto_never_applied(old.get('bbs_main'), new['bbs_main'], kept if kept is not None else [])
    if not local and 'security' in new and 'security' in payload:
        _incoming_mode_never_opens(old.get('security'), new['security'], kept if kept is not None else [])
    if not local and 'prp_cfg' in new and 'prp_cfg' in payload:
        _shell_limits_only_lowered(old.get('prp_cfg'), new['prp_cfg'], kept if kept is not None else [])
    if not local and 'gpio_cfg' in new and 'gpio_cfg' in payload:
        _gpio_import_never_opens(old.get('gpio_cfg'), new['gpio_cfg'], kept if kept is not None else [])
    if local and isinstance(new.get('pipe_cfgs'), dict) and 'pipe_cfgs' in payload:
        pipes_refused = set(pipes_refused) | _pipes_against_path_rule(new['pipe_cfgs'])
    if local and pipes_refused and isinstance(new.get('pipe_cfgs'), dict) and 'pipe_cfgs' in payload:
        refused_pipes = {k: v for k, v in new['pipe_cfgs'].items() if k in pipes_refused}
        _keep_local_fields('pipe_cfgs', old.get('pipe_cfgs'), refused_pipes, LOCAL_FIELDS['pipe_cfgs'],
                           _local_field_defaults(cfg, 'pipe_cfgs'), kept if kept is not None else [], 'pipe_cfgs')
        new['pipe_cfgs'].update(refused_pipes)
    if local and not remote_cmds:
        for key, (local_paths, switches) in REMOTE_CMD_PATHS.items():
            if key in new and key in payload:
                _keep_local_paths(key, old.get(key), new[key], local_paths, kept if kept is not None else [])
                for path in switches:
                    _never_switched_on(old.get(key), new[key], path)
    if 'converse' in new and 'converse' in payload:
        _converse_links_never_switched_on(old.get('converse'), new['converse'])
    if not local and 'aprs_ais' in new and 'aprs_ais' in payload:
        _bln_lines_stopped(old.get('aprs_ais'), new['aprs_ais'], kept if kept is not None else [])
    if 'aprs_digi' in new and 'aprs_digi' in payload:
        _digi_hops_in_range(old.get('aprs_digi'), new['aprs_digi'], kept if kept is not None else [])
    if not local and 'beacon_tasks' in new and 'beacon_tasks' in payload:
        _beacons_stopped(old.get('beacon_tasks'), new['beacon_tasks'], kept if kept is not None else [])
    if 'routing' in new and 'routing' in payload:
        _routing_import_rules(old.get('routing'), new['routing'])
    if name == 'stations':
        texts = copy.deepcopy(old.get('texts', {}))
        for call, call_texts in payload.get('texts', {}).items():
            if mode == MODE_REPLACE or call not in texts:
                texts[call] = {}
            texts[call].update(call_texts)
        new['texts'] = texts
    _restore_stripped(old, new, stripped_paths)
    return old, new


def _diff(old, new, path=(), out=None, limit=500):
    if out is None:
        out = []
    if len(out) >= limit:
        return out
    if isinstance(old, dict) and isinstance(new, dict):
        for key in old:
            if key not in new:
                out.append(('removed', path + (key,)))
        for key in new:
            if key not in old:
                out.append(('added', path + (key,)))
            else:
                _diff(old[key], new[key], path + (key,), out, limit)
    elif old != new or type(old) is not type(new):
        out.append(('changed', path))
    return out[:limit]


def _check_modes(modes):
    modes = dict(modes or {})
    for name, mode in modes.items():
        if mode not in MODES:
            raise TransferError('Bereich {}: unbekannte Importart {!r}'.format(name, mode))
    return modes


# Rights block list (R63, SECURITY-312 / KOORDINATION): the section 'rights' keeps glb_rights.block_list local
# (IMPORT_LOCAL_PATHS); the file's list is applied after the write over the core function behind
# rights.block_list_set (checked, at most 1000, own calls refused, saved before it returns, audited with numbers
# only): as the union with the list here - an import only adds blocks. block_list_remove=True (an explicit option
# of cfg.import, admin like the whole import) takes the file's list as it is, so it may also lift blocks.
# The console (--local) is unchanged: it takes the section as a whole after its own questions.
BLOCK_LIST_SECTION = 'rights'


def _file_block_list(doc):
    """ the block list in the file's section 'rights' (None: the file has none) """
    payload = doc.get('sections', {}).get(BLOCK_LIST_SECTION)
    glb = payload.get('glb_rights') if isinstance(payload, dict) else None
    calls = glb.get('block_list') if isinstance(glb, dict) else None
    return list(calls) if isinstance(calls, (list, tuple)) else None


def block_list_plan(old, file_calls, remove: bool = False) -> tuple:
    """ (new list, added, removed): the union old + file (order kept, upper case, no doubles), or with remove the
        file's list. Pure; the core function checks the entries """
    def norm(calls):
        out = []
        for call in calls or ():
            text = call.strip().upper() if isinstance(call, str) else call
            if text not in out:
                out.append(text)
        return out
    old, file_calls = norm(old), norm(file_calls)
    new = file_calls if remove else old + [c for c in file_calls if c not in old]
    return new, [c for c in new if c not in old], [c for c in old if c not in new]


def _block_list_core():
    """ the core function behind rights.block_list_set (DEV-Rechte): apply_block_list(calls, *, origin,
        audit_calls) -> {calls, added, removed}; ValueError/JobFailed for a refused list """
    from UserDB.rights_ui_port import apply_block_list
    return apply_block_list


def _apply_block_list(cfg, doc, remove: bool, who: str, refused: list):
    """ the file's block list over the core function; {'added': n, 'removed': n} or None (nothing to do / refused:
        the reason goes into refused, never a call) """
    calls = _file_block_list(doc)
    if calls is None:
        return None
    old = list((cfg.global_rights or {}).get('block_list') or [])
    new, added, removed = block_list_plan(old, calls, remove)
    file_calls = block_list_plan([], calls)[0]
    lifts = bool(block_list_plan(old, calls, True)[2]) and not remove   # the file would lift blocks, not taken
    if not added and not removed:
        return {'added': 0, 'removed': 0, 'lifts_kept': lifts}
    try:
        apply = _block_list_core()
    except (ImportError, AttributeError):
        refused.append('glb_rights.block_list: not applied, the core function is missing')
        return None
    try:
        # without the option the core builds the union itself under the config lock (mode 'add', SECURITY-316): a block
        # set meanwhile (console) stays; the plan above only decides whether there is anything to do
        res = (apply(new, origin='cfg_import', audit_calls=False, mode='replace') if remove else
               apply(file_calls, origin='cfg_import', audit_calls=False, mode='add'))   # who: in the import's audit
    except Exception as ex:      # noqa: BLE001 - any refusal leaves the list as it is
        # JobFailed / ValueError of the core name a position, never a call; anything else only by its type, so no
        # value from the file reaches the answer (SECURITY>CONFIG-48 KANN 1)
        known = type(ex).__name__ in ('JobFailed', 'ValueError')
        refused.append('glb_rights.block_list: ' + (str(ex)[:120] if known else type(ex).__name__))
        return None
    res = res if isinstance(res, dict) else {}
    return {'added': len(res.get('added') or ()), 'removed': len(res.get('removed') or ()), 'lifts_kept': lifts}


def preview_import(cfg, doc, modes=None, sections=None, local=False, remote_cmds=False,
                   block_list_remove: bool = False) -> OrderedDict:
    """ Per section: mode, list of (kind, path) changes, whether a restart is needed and kept_local:
    paths of local fields (LOCAL_FIELDS, IMPORT_LOCAL_PATHS) the import does not take from the file, to
    check locally; weaker: rule modes the file weakens (taken, to check locally).
    Every section of the file is shown; sections = the ones chosen for the import (None = all): what one
    section takes depends on that choice (automation rules: ports of the same file only if 'ports' is
    imported too, R41 / PLAN-AUTOMATION>CONFIG-9), so the preview says what apply_import will do.
    local (V1): also local_changes = [(path, before, after)], what the local fields add to a normal import,
    remote_cmd_changes = the same for the remote commands (taken only with remote_cmds), and warnings
    (local_warnings). Values are shown with secrets masked. """
    modes = _check_modes(modes)
    result = OrderedDict()
    port_ids = _planned_port_ids(cfg, doc, list(doc['sections']) if sections is None else list(sections))
    for name, payload in doc['sections'].items():
        mode = modes.get(name, MODE_MERGE)
        kept, weaker, refused = [], [], []
        stripped = doc.get('stripped', {}).get(name, [])
        old, new = _new_section(cfg, name, payload, mode, stripped, kept, weaker, refused, port_ids=port_ids,
                                local=local, remote_cmds=remote_cmds)
        changes = _diff(old, new)
        result[name] = dict(
            mode=mode,
            changes=changes,
            restart=bool(changes) and name in RESTART_SECTIONS,
            kept_local=kept,
            weaker=weaker,
            refused=refused,
        )
        if name == BLOCK_LIST_SECTION and not local and _file_block_list(doc) is not None:
            _new, added, removed = block_list_plan(cfg.global_rights.get('block_list'), _file_block_list(doc),
                                                   block_list_remove)
            result[name]['block_list'] = {'added': len(added), 'removed': len(removed)}   # numbers only
            if not removed or block_list_remove:   # the note stays when the file would lift blocks (not taken)
                result[name]['kept_local'] = [k for k in kept if k != 'glb_rights.block_list']
        if local:
            _o, plain = _new_section(cfg, name, payload, mode, stripped, port_ids=port_ids)
            _o, no_cmds = _new_section(cfg, name, payload, mode, stripped, port_ids=port_ids, local=True)
            _o, with_cmds = _new_section(cfg, name, payload, mode, stripped, port_ids=port_ids, local=True,
                                         remote_cmds=True)
            kinds = local_warning_kinds(old, new)
            seen = {text for _kind, text in kinds}
            # what only the remote commands would add: shown before their own question, kind remote_cmds
            kinds += [(WARN_REMOTE_CMDS, text) for _kind, text in local_warning_kinds(old, with_cmds)
                      if text not in seen]
            pipe_paths = pipe_path_warnings(new)
            local_changes = _local_differences(plain, no_cmds)
            # a node opening is taken by a normal import too (reported), at --local it is confirmed with the rest
            for line in _rights_openings(old.get('glb_rights'), new.get('glb_rights')):
                path, _sep, change = line.partition(': ')
                before, _arrow, after = change.partition(' -> ')
                local_changes.append((path, before, after))
            result[name].update(local_changes=local_changes,
                                remote_cmd_changes=_local_differences(no_cmds, with_cmds),
                                warnings=[text for _kind, text in kinds] + pipe_paths,
                                warn_kinds=sorted({kind for kind, _text in kinds}),
                                pipe_questions=pipe_questions(old, plain, new))
    return result


# ---------------------------------------------------------------------------
# Import: backup + write

EXT_PROCESS_REFUSED = 'ext_process: not taken (audio device)'      # R77: set_ext_process_cfg said False


def _write_section(cfg, name, new):
    """ write section name; -> the report lines of the keys a setter refused (nothing written for them) """
    not_taken = []
    if name == 'stations':
        for call, conf in new['stat_cfgs'].items():
            cfg.set_stat_CFG_fm_conf(conf)
            for field, text in new['texts'].get(call, {}).items():
                suffix = _text_field_suffix(field)
                if suffix is None:
                    continue
                path = _station_text_path(call, suffix)
                if text is not None:
                    os.makedirs(os.path.dirname(path), exist_ok=True)
                    save_str_to_file(path, text)
        return not_taken
    for key in SECTIONS[name]:
        if key not in new:          # a key newer than the caller's dict (_new_section fills every key): stays
            continue
        value = new[key]
        # runtime sub keys are never part of an export: keep the local ones
        current = cfg.get_CFG_by_key(key)
        for sub in RUNTIME_SUBKEYS.get(key, ()):
            if isinstance(value, dict) and isinstance(current, dict) and sub in current:
                value[sub] = current[sub]
        if key == 'station_info':
            continue                            # P159: never from a file, the local decision stays
        if key == 'port_cfgs':
            for port_id, conf in value.items():
                cfg.set_port_CFG_fm_id(port_id, conf)
        elif key == 'routing':
            cfg.set_routing_cfg(value)
        elif key == 'security':
            cfg.set_security_cfg(value)
        elif key == 'log_cfg':
            cfg.set_logging_cfg(value)
        elif key == 'rx_echo_cfg':
            cfg.set_rx_echo_cfg(value)          # normalized: one rule per port pair after a merge
        elif key == 'converse':
            cfg.set_converse_cfg(value)         # normalized (cfg/converse_cfg.py)
        elif key == 'guestbook':
            cfg.set_guestbook_cfg(value)        # normalized (cfg/guestbook_cfg.py)
        elif key == 'net_inventory':
            cfg.set_net_inventory_cfg(value)    # normalized (cfg/net_inventory_cfg.py)
        elif key == 'dx_mode_cfg':
            cfg.set_dx_mode_cfg(value)          # normalized (cfg/dx_mode_cfg.py)
        elif key == 'automation_rules_cfg':
            cfg.set_automation_rules_cfg(value)     # checked again (automation/rules_store.py)
        elif key == 'planner_cfg':
            cfg.set_planner_cfg(value)          # normalized (cfg/planner_cfg.py)
        elif key == 'printer_cfg':
            cfg.set_printer_cfg(value)          # normalized (cfg/printer_cfg.py)
        elif key == 'ft_cfg':
            cfg.set_ft_cfg(value)               # normalized (cfg/ft_cfg.py)
        elif key == 'cli_alias':
            cfg.set_cli_alias_cfg(value)        # normalized by cli/cli_alias.py
        elif key == 'ext_process':
            # normalized (cfg/ext_process_cfg.py); False: an audio value the R77 check refuses - nothing stored
            if cfg.set_ext_process_cfg(value) is False:
                not_taken.append(EXT_PROCESS_REFUSED)
        elif key == 'db_cfg':
            cfg.set_db_cfg(value)               # normalized (cfg/db_cfg.py)
        elif key == 'db_maint_cfg':
            cfg.set_db_maint_cfg(value)         # normalized (cfg/db_cfg.py)
        elif key == 'web':
            cfg.set_web_cfg(value)              # normalized (cfg/web_cfg.py)
        elif key in ('pms_signatures', 'pms_quote'):
            from cfg import pms_compose_cfg as pms
            norm = pms.normalize_pms_signatures_cfg if key == 'pms_signatures' else pms.normalize_pms_quote_cfg
            cfg.set_CFG_by_key(key, norm(value))    # message center (PRIO 86)
        elif key == 'pms_footer':
            from cfg import pms_footer_cfg
            cfg.set_CFG_by_key(key, pms_footer_cfg.normalize(value))    # mail footer (PRIO 90)
        else:
            cfg.set_CFG_by_key(key, value)
    return not_taken


def _reload_security(who: str, planned: list):
    """ An import that changed the section security hands it to the running security system: the engine takes the
    stored copy, the ports follow the incoming mode (SECURITY>CONFIG-32 SOLL 1, -34). reload_stored_cfg never writes
    the config back (set_incoming_mode would write the engine's old copy over the import). Errors are logged, the
    import stands. """
    for name, old, new in planned:
        if name != 'security' or not _diff(old, new, limit=1):
            continue
        try:
            from core.security import get_security
            errors = get_security().reload_stored_cfg(who=who)
        except Exception as ex:
            errors = [('security', type(ex).__name__)]
        if errors:
            log_throttled(logger, logging.WARNING, ('cfg_import_sec', 'reload'),
                          'Config import: security settings stored, effective after a restart: '
                          f'{", ".join(str(path) for path, _msg in errors)[:120]}')
        return


def _report_import(who: str, done: list, restart: bool, kept: list, weaker: list, backup_dir: str,
                   refused=(), taken=()):
    """ Security center (C5, DEV-Security berichte/C5_CONFIG.md): every written import into the audit (numbers
    only, no paths or contents), a notice for the sysop when the file weakened security rules. A failure here
    never stops the import and is never silent (one WARNING per kind of error).
    Automation rules (R41, follow-up of PLAN-AUTOMATION 7958e80b): refused = number of rules not taken; every
    taken rule gets its own 'rule_import' entry (rule id and action types, never texts: rules_store.audit). """
    try:
        from core.security import get_security
        from core.security.admin import who_parts
        sec = get_security()
        origin, user = who_parts(who)
    except Exception as ex:
        log_throttled(logger, logging.WARNING, ('cfg_import_sec', 'load', type(ex).__name__),
                      f"Config import: security center not reachable: {ex!r}")
        return
    try:
        sec.audit(origin, 'cfg_import', call=user, sections=','.join(done)[:120], restart=bool(restart),
                  kept_local=len(kept), weaker=len(weaker), refused=len(refused or ()), backup=bool(backup_dir))
    except Exception as ex:
        log_throttled(logger, logging.WARNING, ('cfg_import_sec', 'audit', type(ex).__name__),
                      f"Config import: audit entry failed: {ex!r}")
    if taken:
        try:
            from automation.rules_store import audit as rule_audit
        except Exception as ex:
            log_throttled(logger, logging.WARNING, ('cfg_import_sec', 'rule_audit', type(ex).__name__),
                          f"Config import: automation audit not reachable: {ex!r}")
        else:
            for rule in taken:
                rule_audit(sec, 'rule_import', call=user or origin, rule=rule)    # logs its own errors
    if not weaker:
        return
    digest = hashlib.sha1('\n'.join(sorted(weaker)).encode('utf-8')).hexdigest()[:12]
    try:
        sec.notice('config', 'import_weaker', text_key='sec_ntc_cfg_import_weaker',
                   args={'n': len(weaker), 'paths': ', '.join(weaker[:3])[:160]}, severity='warn',
                   ref='rule:security', key='config|import_weaker|' + digest)
    except Exception as ex:
        log_throttled(logger, logging.WARNING, ('cfg_import_sec', 'notice', type(ex).__name__),
                      f"Config import: security notice failed: {ex!r}")


def apply_import(cfg, doc, modes=None, sections=None, backup=True, on_written=None, who: str = '',
                 local=False, remote_cmds=False, pipes_refused=(), block_list_remove: bool = False) -> dict:
    """
    Writes the chosen sections (all of the document when None) into cfg and saves.
    Stations and ports in the file are added or replaced; existing ones that are
    not in the file stay. Returns dict(backup=<dir or ''>, sections=[...], restart=bool,
    review=[...], kept_local=[...]): review = imported program instances, autostart switched off, to be
    checked; kept_local = paths of local fields (files, devices, programs, network endpoints; LOCAL_FIELDS)
    whose value in the file was not taken: the local value stays, to be checked locally (pipe M10);
    weaker = rule modes the file weakens ('path: local -> file'), taken, to be checked locally.
    refused = automation rules not taken ('automation_rules_cfg.rules.<id>: reason'); automation_taken = the
    automation rules that are new or changed (switched off and marked imported unless the same is on here).
    on_written(name) is called for each written section after the save: a part of the running
    program that keeps its own copy of the config reloads it there (MCast server, MULTICAST>CONFIG-6),
    else it would write its old copy back. The core here knows no running objects.
    who: who imports ('GUI', 'CONSOLE <user>'; first word = origin) for the audit of the security center (C5).
    local, remote_cmds, pipes_refused: see _new_section (V1); only the console sets them, after its own
    questions.
    """
    modes = _check_modes(modes)
    names = list(doc['sections'].keys()) if sections is None else list(sections)
    missing = [n for n in names if n not in doc['sections']]
    if missing:
        raise TransferError('Bereiche nicht in der Datei: {}'.format(', '.join(missing)))
    planned = []
    kept, weaker, refused, taken = [], [], [], []
    port_ids = _planned_port_ids(cfg, doc, names)
    for name in names:
        mode = modes.get(name, MODE_MERGE)
        old, new = _new_section(cfg, name, doc['sections'][name], mode,
                                doc.get('stripped', {}).get(name, []), kept, weaker, refused, taken,
                                port_ids=port_ids, local=local, remote_cmds=remote_cmds,
                                pipes_refused=pipes_refused)
        planned.append((name, old, new))
    _probe_writes(cfg, planned)
    backup_dir = make_backup() if backup and planned else ''
    restart = False
    for name, old, new in planned:
        if name in RESTART_SECTIONS and _diff(old, new, limit=1):
            restart = True
        for line in _write_section(cfg, name, new) or ():
            logger.warning(f'Config import: section {name}: {line}')
            refused.append(line)        # shown in the report of the import window (cfg_import_refused)
    if planned:
        cfg.save_MAIN_CFG_to_file()
        if any(name == 'ports' for name, _, _ in planned):
            cfg.save_PORT_CFG_to_file()
    done = [n for n, _, _ in planned]
    block_list = None
    if BLOCK_LIST_SECTION in done and not local:     # after the section: the core function saves on its own
        block_list = _apply_block_list(cfg, doc, block_list_remove, who, refused)
        if block_list is not None and not block_list.pop('lifts_kept', False):
            kept[:] = [k for k in kept if k != 'glb_rights.block_list']     # taken: no 'kept local' note
    if done:
        _report_import(who, done, restart, kept, weaker, backup_dir, refused=refused, taken=taken)
        _reload_security(who, planned)
    if on_written is not None:
        for name in done:
            on_written(name)
    return dict(backup=backup_dir, sections=done, restart=restart, review=_ext_process_review(doc, done),
                kept_local=kept, weaker=weaker, refused=refused, automation_taken=taken, block_list=block_list)
