import copy
import json
import logging
import os
import hashlib
import re
import threading
import time
from collections import OrderedDict, deque
from datetime import datetime, timedelta
from cfg.cfg_fnc import write_file_atomic
from cfg.log_helpers import log_throttled, mask_host
from cfg.logger_config import PRP_ADMIN_LOG
from cfg.popt_config import POPT_CFG
from cfg.constant import CFG_data_path, CFG_usertxt_path
from fnc.ax25_fnc import validate_ax25Call
from ax25aprs import aprs_runtime
import cfg.schema as cfg_schema_areas
from cfg import cfg_schema
from cfg.schema import LOCAL_FIELDS, LOCAL_ONLY_SECTIONS, remote_write_refused
from cfg.string_tab_config import STR_TABLE_CONFIG
from fnc.file_fnc import get_str_fm_file
from .prpAdminMod_Base import PRPAdminModuleBase
from .. import cfg_apply
from .. import port_guard

logger = PRP_ADMIN_LOG

# Keys whose content is runtime data/statistics, not configuration.
# These can grow very large and would overflow the PRP frame (max 65535 bytes).
_LARGE_NON_CFG_KEYS = frozenset({
    'conn_history',
    'bbs_fwd_statistics',
    'aprs_node_tab',
    'netplan',
})

# Keys that are safe to reset to default (runtime data, not user config). P2: 'beacon_tasks' is
# config (a remote reset deleted every beacon) and 'MH_cfg' never matched the key 'mh_cfg'.
_RESETTABLE_KEYS = frozenset({
    'conn_history',
    'bbs_fwd_statistics',
    'aprs_node_tab',
    'netplan',
})

# P-M1: never writable by remote admin (local settings / console only): enabling RUN_COMMAND
# and its whitelist, and the rights tables. A whole 'prp_cfg' keeps the local admin_run_cmd* values.
# 'glb_rights' is the config key behind POPT_CFG.global_rights (remote_access_allowed, default_level, ...)
# CONFIG>PRP-2: external programs (Direwolf ext_process: exe, args, autostart) and the database access
# start programs or hold credentials - set locally only (until the central schema says 'remote').
# SECURITY>PRP-2/-3: 'security' too - whoever controls the protection layer (enabled, tx_block,
# protect/trusted networks, rules) does it locally only, like the rights tables.
# 'web' (N51, SECURITY>PRP-4, WEB>PRP-1): TLS files, host/port, allow_plain, behind_proxy - local only.
# L17 (DEV-Rechte, KOORDINATION>PRP-24): routing (node, links, L3/L4 rights) and the station configs
# (own calls, CLI type, texts, passwords) - local only. The port block lists stay writable after login
# (KOORDINATION>PRP-25), but never against our own calls (cfg_apply.check_section).
# ft_cfg (KOORDINATION>CONFIG-32): file transfer settings (reception rule, rx_dir, file area) local only.
# One list, kept by DEV-Config (KOORDINATION>CONFIG-31, >PRP-30): cfg/schema LOCAL_ONLY_SECTIONS.
_PROTECTED_TOP_KEYS = frozenset(LOCAL_ONLY_SECTIONS)

# Sections a remote admin reads only partly: {key: fields kept per area}. 'web' (WEB>PRP-1): only
# enabled/port of each area (bbs/sys), no host, TLS paths or proxy settings.
_REMOTE_READ_FIELDS = {'web': ('enabled', 'port')}


def remote_view(key: str, value):
    """ the part of a top level section a remote admin may read """
    fields = _REMOTE_READ_FIELDS.get(key)
    if fields is None:
        return value
    if not isinstance(value, dict):
        return {}
    return {area: {f: sub[f] for f in fields if f in sub}
            for area, sub in value.items() if isinstance(sub, dict)}
# PRIO 76 (SKIZZE_PRIO76 §5): PRP over UI ('ui_enabled', burst settings) is switched on locally only
_PROTECTED_PRP_PREFIX = ('admin_run_cmd', 'ui_')


# B3 (R43, SECURITY>PRP-42, spec prp.md section 'local only'): of the local only stat_cfgs exactly the five
# station text files of an own station are writable remotely - not the calls, CLI type, passwords, utext or
# the text variants. They are files (<CALL>.<suffix>), never part of the stat_cfgs dict.
STAT_TEXT_SUFFIX = OrderedDict([
    ('stat_parm_ctext',  '.ctx'),
    ('stat_parm_btext',  '.btx'),
    ('stat_parm_itext',  '.itx'),
    ('stat_parm_litext', '.litx'),
    ('stat_parm_atext',  '.atx'),
])
STAT_TEXT_MAX_CHARS = 4096
STAT_TEXT_MAX_BYTES = 8192
STAT_TEXT_RATE_CONN = (5, 60.0)         # writes per connection and minute
STAT_TEXT_RATE_CALL = (20, 3600.0)      # writes per sender call and hour, over connections (MUSS 1)
_STAT_TEXT_CALLS = {}                   # sender call -> deque of write times
_STAT_TEXT_CALLS_MAX = 256
_STAT_TEXT_LOCK = threading.Lock()


def stat_text_target(key):
    """ (station call, field) if key is exactly 'stat_cfgs.<CALL>.<one of the five text fields>', else None """
    parts = str(key).split('.')
    if len(parts) != 3 or parts[0] != 'stat_cfgs' or parts[2] not in STAT_TEXT_SUFFIX:
        return None
    return parts[1], parts[2]


def clean_stat_text(value):
    """ -> (text, None) or (None, reason). CRLF becomes LF first, then every control character except CR,
    LF and TAB is refused (ESC, BEL, C1, DEL); limits on characters and UTF-8 bytes. """
    if not isinstance(value, str):
        return None, 'station text: expects a string'
    text = value.replace('\r\n', '\n')
    for ch in text:
        code = ord(ch)
        if (code < 32 and ch not in '\r\n\t') or 127 <= code < 160:
            return None, 'station text: control characters are not allowed'
    if len(text) > STAT_TEXT_MAX_CHARS:
        return None, f'station text: at most {STAT_TEXT_MAX_CHARS} characters'
    if len(text.encode('utf-8')) > STAT_TEXT_MAX_BYTES:
        return None, f'station text: at most {STAT_TEXT_MAX_BYTES} bytes'
    return text, None


def _rate_ok(times, limit, now) -> bool:
    count, window = limit
    while times and now - times[0] >= window:
        times.popleft()
    return len(times) < count


def protected_cfg_reason(key: str):
    """ -> None if a remote SET of key is allowed, else the reason """
    parts = str(key).split('.')
    reason = remote_write_refused(key)
    if reason:
        return reason
    if parts[0] == 'prp_cfg' and len(parts) > 1 and parts[1].startswith(_PROTECTED_PRP_PREFIX):
        return f"'{parts[1]}' is not writable remotely (RUN_COMMAND and PRP over UI are enabled locally only)"
    return None


# R17b: fields that name local files, directories or network endpoints are set locally only: a remote
# admin could otherwise read any file over the air (pipe TX file), write any file (pipe RX file,
# filetransfer rx_dir -> ~/.ssh/authorized_keys) or open TCP servers/clients and serial devices.
# Refused as a path and inside a whole section, if the value differs from the local one.
# The shared table cfg/schema LOCAL_FIELDS (also kept from a config import) plus fields that are local only
# for the remote admin, but wanted in an import (moving ports or forward partners).
_PRP_EXTRA_LOCAL_FIELDS = {
    # port_cfgs: binding to an external program, and (decision DEV-Koordination on SECURITY>PRP-3 KANN 2)
    # everything that names the device/address or decides whether the port works at all - locked remotely,
    # also with the access port rollback (PRIO 17 P3); opening a field only after acceptance by DEV-Security
    # (SECURITY>PRP-18), network services also need the user's decision.
    # 'name*' = every field starting with name. Still remote: name, colours, T2/T3/N2, PacLen, MaxFrame, TXD.
    # CORE>KOORDINATION-31: also the backend dicts of TELNET, TNC2-EMU (TCP bind/port, pty, serial device,
    # radio port), MESHTASTIC/MESHCORE (connection type) and the peer of an INTERN port pair.
    # R37 (KOORDINATION, on PRP>KOORDINATION-62): the TNC switches of KISS serial (PRIO 45a/45b: probe, KISS exit,
    # auto KISS, consent to commands the TNC stores) - local device matters behind a question in the port tab,
    # which a remote set would skip. 'parm_tnc_*' also takes later switches of the group (not parm_tnc2emu).
    'port_cfgs': frozenset({'parm_ext_instance', 'parm_PortNr', 'parm_PortTyp', 'parm_PortParm', 'parm_baud',
                            'parm_serial_*', 'parm_kiss_*', 'parm_set_kiss_param', 'parm_full_duplex',
                            'parm_StationCalls', 'parm_telnet', 'parm_axip_*', 'parm_tnc2emu',
                            'parm_meshtastic', 'parm_meshcore', 'parm_intern_peer', 'parm_tnc_*'}),
    # SECURITY-58 L4: the connect path of a forward partner (redirects the forward and its mail);
    # web_bl_dist: the distributors web users may write bulletins to, a permission of the sysop on site
    # (SECURITY>BBS-12, like the import B-0415); guest_sp_sysop: lets a Telnet guest without login write to the
    # sysop (MUSS, DEV-Koordination 22.12.), switched on only on site
    'bbs_main':  frozenset({'conn_script', 'web_bl_dist', 'guest_sp_sysop'}),
}
_LOCAL_ONLY_FIELDS = {section: frozenset(LOCAL_FIELDS.get(section, frozenset())
                                         | _PRP_EXTRA_LOCAL_FIELDS.get(section, frozenset()))
                      for section in set(LOCAL_FIELDS) | set(_PRP_EXTRA_LOCAL_FIELDS)}


def _is_field(key, fields) -> bool:
    if key in fields:
        return True
    return isinstance(key, str) and any(f.endswith('*') and key.startswith(f[:-1]) for f in fields)


def _cur_key(k, cur):
    if k not in cur and isinstance(k, str) and k.lstrip('-').isdigit():
        return int(k)                               # JSON keys are text, local ids may be int
    return k


def _in_siblings(k, v, siblings) -> bool:
    """ the value is already set locally in another entry of the same list (entries moved/deleted) """
    return any(isinstance(s, dict) and k in s and _plain(s[k]) == _plain(v) for s in siblings or ())


def _changed_fields(new, current, fields, found, siblings=None):
    """ local-only fields whose value differs from the local one; lists entry by entry (index to index,
    a new entry with a non-empty field counts as a change) """
    if isinstance(new, (list, tuple)):
        cur = list(current) if isinstance(current, (list, tuple)) else []
        for i, v in enumerate(new):
            _changed_fields(v, cur[i] if i < len(cur) else None, fields, found, cur)
    elif isinstance(new, dict):
        cur = current if isinstance(current, dict) else {}
        for k, v in new.items():
            ck = _cur_key(k, cur)
            if _is_field(k, fields):
                old = cur.get(ck)
                if _plain(v) != _plain(old) and (v or old) and not _in_siblings(k, v, siblings):
                    found.append(k)               # empty stays empty (new entries)
            else:
                _changed_fields(v, cur.get(ck), fields, found)
    return found


def _plain(value):
    """ compare as it travels: tuples as lists, bytes as the (lossy) text of _cfg_encode """
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, bytes):
        return value.decode('utf-8', errors='replace')
    return value


def keep_local_only(key: str, value, current_section):
    """ after local_only_reason() allowed it: local-only fields in value get the stored local value
    back (the transfer is lossy for non UTF-8 bytes, e.g. KISS commands; never write that back) """
    parts = str(key).split('.')
    fields = _LOCAL_ONLY_FIELDS.get(parts[0])
    if not fields:
        return value
    current = _nested_get(current_section, '.'.join(parts[1:])) if len(parts) > 1 else current_section
    return _restore_fields(value, current, fields)


def _restore_fields(new, current, fields, fill=True):
    """ unchanged local-only fields get the stored value; missing ones are filled in from it (R18 P4-S3:
    a port without parm_PortParm would lose its device) - in list entries only if no entry was added
    or removed, so a value never moves to another entry """
    if isinstance(new, list) and isinstance(current, (list, tuple)):
        same_len = len(new) == len(current)
        return [_restore_fields(v, current[i], fields, same_len) if i < len(current) else v
                for i, v in enumerate(new)]
    if not isinstance(new, dict) or not isinstance(current, dict):
        return new
    out = dict(new)
    for k, v in new.items():
        ck = _cur_key(k, current)
        if ck not in current:
            continue
        if _is_field(k, fields):
            if _plain(v) == _plain(current[ck]):
                out[k] = copy.deepcopy(current[ck])
        else:
            out[k] = _restore_fields(v, current[ck], fields)
    if fill:
        have = {str(k) for k in new}
        for ck, cv in current.items():
            if str(ck) not in have and _is_field(ck, fields):
                out[ck] = copy.deepcopy(cv)
    return out


# -- Allow list (skizze SKIZZE_FREIGABELISTE_REMOTE, pilot mh_cfg): in an area of cfg/schema
# REMOTE_ALLOWLIST_AREAS only schema entries with remote=True may change; cfg_schema.check_remote_set
# (DEV-Config) decides per changed leaf, checks the values and keeps runtime keys local.
def allowlist_areas() -> frozenset:
    return frozenset(getattr(cfg_schema_areas, 'REMOTE_ALLOWLIST_AREAS', ()) or ())


def below_schema_leaf(key: str):
    """ the schema leaf a path goes below (mh_cfg.parm_alarm_ports.0 -> 'mh_cfg.parm_alarm_ports'), else None:
    a list or other leaf is set as a whole only (CONFIG>PRP-12, test matrix A11) """
    parts = str(key).split('.')
    for i in range(2, len(parts)):
        prefix = '.'.join(parts[:i])
        if cfg_schema.find(prefix) is not None:
            return prefix
    return None


def _schema_error_text(error) -> str:
    """ one error of check_remote_set as English text, never with the refused value """
    path = ''
    if isinstance(error, (list, tuple)) and len(error) == 2 and isinstance(error[0], str) \
            and isinstance(error[1], (list, tuple)) and len(error[1]) == 2 and isinstance(error[1][0], str):
        path, error = error                                  # (path, (text key, params))
    if isinstance(error, (list, tuple)) and len(error) == 2 and isinstance(error[0], str):
        text_key, params = error
        texts = STR_TABLE_CONFIG.get(text_key)
        try:
            text = texts[1].format(*params) if texts else f'{text_key}'
        except (IndexError, KeyError, ValueError):
            text = texts[1] if texts else f'{text_key}'
    else:
        text = str(error)
    return f'{path}: {text}' if path else text


def allowlist_refusal(top_key: str, section, current, extra_local=None):
    """ -> (reason or None, allowed section). Fail closed: an allow list area without the check refuses. """
    check = getattr(cfg_schema, 'check_remote_set', None)
    if check is None:
        return f"'{top_key}': remote allow list not available", section
    try:
        allowed, refused, errors = check(top_key, section, current, extra_local=extra_local)
    except Exception as e:      # B-0318: an error never allows; the answer carries no exception text
        logger.error(f"AdminConfig: allow list check of '{top_key}' failed ({type(e).__name__})")
        return f"'{top_key}': remote allow list check failed", section
    reasons = []
    if refused:
        reasons.append('not writable remotely: ' + ', '.join(sorted(str(p) for p in refused)))
    reasons.extend(_schema_error_text(e) for e in errors or ())
    if reasons:
        return '; '.join(reasons), section
    return None, allowed


def local_only_reason(key: str, value, current_section):
    """ -> None if allowed, else the reason. current_section: the stored top level section """
    parts = str(key).split('.')
    fields = _LOCAL_ONLY_FIELDS.get(parts[0])
    if not fields:
        return None
    hit = [p for p in parts[1:] if _is_field(p, fields)]
    if not hit:
        current = _nested_get(current_section, '.'.join(parts[1:])) if len(parts) > 1 else current_section
        parent = _nested_get(current_section, '.'.join(parts[1:-1])) if len(parts) > 2 else current_section
        siblings = parent if len(parts) > 1 and isinstance(parent, (list, tuple)) else None
        hit = _changed_fields(value, current, fields, [], siblings)
    if hit:
        return f"{', '.join(sorted(set(hit)))}: set locally only (files, directories, network)"
    return None


def keep_local_prp_values(value, current):
    """ whole 'prp_cfg' from remote: the admin_run_cmd* and ui_* values stay as they are locally """
    if not isinstance(value, dict):
        return value
    value = {k: v for k, v in value.items() if not str(k).startswith(_PROTECTED_PRP_PREFIX)}
    for k, v in (current or {}).items():
        if str(k).startswith(_PROTECTED_PRP_PREFIX):
            value[k] = copy.deepcopy(v)
    return value


# R17 P-N8: secrets are never sent over the air when reading. Same key rule as the config export
# (cfg/cfg_transfer.SECRET_KEY, DEV-Config) plus *_pw/*_pwd. A SET that carries the mask back
# keeps the stored secret.
SECRET_MASK = '********'
# also password hashes/salts and private TLS keys (DEV-Koordination on SECURITY>PRP-4), wherever they are
_EXTRA_SECRET_KEY = re.compile(r'(^|_)(pw|pwd|hash|salt|tls_key|private_key|priv_key)($|_)', re.I)


def is_secret_key(key) -> bool:
    from cfg.cfg_transfer import SECRET_KEY
    return isinstance(key, str) and bool(SECRET_KEY.search(key) or _EXTRA_SECRET_KEY.search(key))


def mask_secrets(value, key=None):
    """ copy of value with every non-empty secret replaced by SECRET_MASK (types kept) """
    if is_secret_key(key) and value not in (None, '', b'') and not isinstance(value, (dict, list, tuple)):
        return SECRET_MASK
    if isinstance(value, dict):
        items = [(k, mask_secrets(v, k)) for k, v in value.items()]
        return OrderedDict(items) if isinstance(value, OrderedDict) else dict(items)
    if isinstance(value, tuple):
        return tuple(mask_secrets(v) for v in value)
    if isinstance(value, (list, deque)):
        return [mask_secrets(v) for v in value]
    return value


def unmask_secrets(new, current, key=None):
    """ SET: where new still holds SECRET_MASK for a secret, keep the stored value """
    if is_secret_key(key) and new == SECRET_MASK:
        return copy.deepcopy(current)
    if isinstance(new, dict) and isinstance(current, dict):
        return type(new)((k, unmask_secrets(v, current.get(k), k)) for k, v in new.items())
    if isinstance(new, list) and isinstance(current, (list, tuple)) and len(new) == len(current):
        return [unmask_secrets(n, c) for n, c in zip(new, current)]
    return new


# Type-annotation keys used in JSON to preserve Python type info
_TT = "__t__"
_TV = "v"
_T_TUPLE = "t"
_T_SET = "s"
_T_DATETIME = "dt"
_T_TIMEDELTA = "td"
_T_BYTES = "b"
_T_ORDEREDDICT = "od"


def _cfg_encode(value):
    if isinstance(value, OrderedDict):
        return {_TT: _T_ORDEREDDICT, _TV: [[_cfg_encode(k), _cfg_encode(v)]
                                           for k, v in value.items()]}
    if isinstance(value, tuple):
        return {_TT: _T_TUPLE, _TV: [_cfg_encode(x) for x in value]}
    if isinstance(value, set):
        return {_TT: _T_SET, _TV: [_cfg_encode(x) for x in value]}
    if isinstance(value, datetime):
        return {_TT: _T_DATETIME, _TV: value.isoformat()}
    if isinstance(value, timedelta):
        return {_TT: _T_TIMEDELTA, _TV: value.total_seconds()}
    if isinstance(value, bytes):
        return {_TT: _T_BYTES, _TV: value.decode('utf-8', errors='replace')}
    if isinstance(value, dict):
        return {_cfg_encode(k): _cfg_encode(v) for k, v in value.items()}
    if isinstance(value, deque):
        return [_cfg_encode(v) for v in value]
    if isinstance(value, (list,)):
        return [_cfg_encode(v) for v in value]
    return value


def _cfg_decode(value):
    if isinstance(value, dict) and _TT in value:
        t = value[_TT]
        v = value[_TV]
        if t == _T_TUPLE:
            return tuple(_cfg_decode(x) for x in v)
        if t == _T_SET:
            return set(_cfg_decode(x) for x in v)
        if t == _T_DATETIME:
            return datetime.fromisoformat(v)
        if t == _T_TIMEDELTA:
            return timedelta(seconds=v)
        if t == _T_BYTES:
            return v.encode('utf-8') if isinstance(v, str) else v
        if t == _T_ORDEREDDICT:
            return OrderedDict((_cfg_decode(k), _cfg_decode(x)) for k, x in v)
        return v
    if isinstance(value, dict):
        return {_cfg_decode(k): _cfg_decode(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_cfg_decode(x) for x in value]
    return value


def _nested_get(d, path):
    for part in path.split('.'):
        if isinstance(d, (list, tuple)):
            try:
                d = d[int(part)]
            except (ValueError, IndexError):
                return None
        elif isinstance(d, dict):
            if part in d:
                d = d[part]
            else:
                try:
                    d = d[int(part)]
                except (ValueError, KeyError, IndexError, TypeError):
                    return None
        else:
            return None
    return d



def _valid_call(call) -> bool:
    """ R17b P3-S1: station calls become folder and file names: only real AX.25 calls """
    try:
        return isinstance(call, str) and bool(validate_ax25Call(call))
    except ValueError:                  # more than one '-'
        return False


class AdminConfigModule(PRPAdminModuleBase):
    SUB_OP_ID = 0  # GET/SET_CONFIG

    def get_sub_op_id(self):
        return self.SUB_OP_ID

    def handle(self, payload: bytes):
        if not self.has_admin_rights:
            self.send_nack()
            return b""
        try:
            req = json.loads(payload.decode('utf-8'))
            op = req.get('op')

            if op == 'list':
                keys = sorted(POPT_CFG._default_cfg_tab.keys())
                return json.dumps({"status": "ok", "keys": keys}).encode('utf-8')

            if op == 'info':
                return self._handle_info(req)

            if op == 'reset':
                return self.login_refusal() or self._handle_reset(req)

            if op in ('confirm', 'pending'):
                # P3: confirm an access port change / list the open ones of this station (login)
                return self.login_refusal() or self._handle_guard_op(op, req)

            key = req.get('key', '')
            if not key:
                return json.dumps({"status": "error", "reason": "key fehlt"}).encode('utf-8')

            if op == 'get':
                if key == '*':
                    all_cfg = {}
                    for k in sorted(POPT_CFG._default_cfg_tab.keys()):
                        if k in _LARGE_NON_CFG_KEYS:
                            all_cfg[k] = None
                            continue
                        v = remote_view(k, self._section(k))
                        if v is not None:
                            all_cfg[k] = _cfg_encode(mask_secrets(v, k))
                    return json.dumps({"status": "ok", "key": "*", "value": all_cfg}).encode('utf-8')
                if key in _LARGE_NON_CFG_KEYS:
                    return json.dumps({"status": "error",
                                       "reason": f"'{key}' ist Laufzeitdaten/Statistik und kein Config-Wert – zu groß für PRP-Transfer"}).encode('utf-8')
                top_key = key.split('.')[0]
                if top_key in _LARGE_NON_CFG_KEYS:
                    return json.dumps({"status": "error",
                                       "reason": f"'{top_key}' ist Laufzeitdaten/Statistik – kann nicht übertragen werden"}).encode('utf-8')
                value = self._section(top_key)
                if value is None:
                    return json.dumps({"status": "error", "reason": f"key '{top_key}' nicht gefunden"}).encode('utf-8')
                value = remote_view(top_key, value)
                if top_key == 'stat_cfgs' and key.count('.') >= 1:
                    parts = key.split('.')
                    call = parts[1]
                    if len(parts) == 3 and parts[2] in self._TEXT_FILE_KEYS:
                        if not POPT_CFG.get_stat_CFG_fm_call(call):
                            return self._error(f"pfad '{key}' nicht gefunden")
                        path = self._stat_text_path(call, self._TEXT_FILE_KEYS[parts[2]])
                        text = get_str_fm_file(path) if os.path.isfile(path) else ''
                        return json.dumps({"status": "ok", "key": key, "value": text}).encode('utf-8')
                    cfg = _nested_get(value, call) if call else None
                    if cfg is None:
                        return json.dumps({"status": "error", "reason": f"pfad '{key}' nicht gefunden"}).encode('utf-8')
                    if len(parts) == 2:
                        cfg = self._augment_stat_cfg(call, dict(cfg) if isinstance(cfg, dict) else cfg)
                        return json.dumps({"status": "ok", "key": key,
                                           "value": _cfg_encode(mask_secrets(cfg))}).encode('utf-8')
                    rest = '.'.join(parts[2:])
                    sub = _nested_get(cfg, rest)
                    if sub is None:
                        return json.dumps({"status": "error", "reason": f"pfad '{key}' nicht gefunden"}).encode('utf-8')
                    return json.dumps({"status": "ok", "key": key,
                                       "value": _cfg_encode(mask_secrets(sub, parts[-1]))}).encode('utf-8')
                if '.' in key:
                    value = _nested_get(value, '.'.join(key.split('.')[1:]))
                    if value is None:
                        return json.dumps({"status": "error", "reason": f"pfad '{key}' nicht gefunden"}).encode('utf-8')
                return json.dumps({"status": "ok", "key": key,
                                   "value": _cfg_encode(mask_secrets(value, key.split('.')[-1]))}).encode('utf-8')

            elif op == 'set':
                refusal = self.login_refusal()
                if refusal:
                    return refusal
                target = stat_text_target(key)
                if target is not None:
                    # B3: the five station texts - own checks, everything else in stat_cfgs stays local
                    return self._handle_stat_text_set(target[0], target[1], _cfg_decode(req.get('value')))
                reason = protected_cfg_reason(key)
                if reason:
                    logger.warning(f"AdminConfig: SET {key} refused: {reason}")
                    return json.dumps({"status": "error", "reason": reason}).encode('utf-8')
                return self._handle_set(key, _cfg_decode(req.get('value')), req.get('guard'))

        except (json.JSONDecodeError, KeyError, TypeError, ValueError) as e:
            logger.error(f"AdminConfig: Fehler: {e}")
            return json.dumps({"status": "error", "reason": str(e)}).encode('utf-8')

        return json.dumps({"status": "error", "reason": "invalid_op"}).encode('utf-8')

    def _core(self):
        return getattr(self._prp_root, 'port_handler', None)

    def _section(self, top_key):
        """ the section as the running program has it (mcast_cfg: the MCast server's own copy) """
        return cfg_apply.live_section(self._core(), top_key, POPT_CFG)

    def _handle_set(self, key: str, value, guard=None) -> bytes:
        # mcast_cfg: under the server's state lock from reading to the reinit (KOORDINATION R27 race)
        with cfg_apply.section_lock(self._core(), key.split('.')[0]):
            reason = local_only_reason(key, value, self._section(key.split('.')[0]))
            if reason:
                logger.warning(f"AdminConfig: SET {key} refused: {reason}")
                return self._error(reason)
            value = keep_local_only(key, value, self._section(key.split('.')[0]))
            return self._handle_set_checked(key, value, guard)

    # ------------------------------------------------------------------
    # P3: protection of the access port (prp/prp_admin/port_guard.py)
    def _access_port_id(self):
        conn = getattr(self._prp_root, 'connection', None)
        return getattr(conn, 'port_id', None)

    def _guard_port_change(self, current, section, guard):
        """ -> (error answer or None, guard entry or None, changed port ids). Fail-closed: any error refuses. """
        try:
            changes = port_guard.port_changes(current, section)
            if not changes:
                return None, None, []
            busy = port_guard.GUARD.busy_ports() & set(changes)
            if busy:
                logger.warning(f"AdminConfig: SET port_cfgs refused: port(s) {sorted(busy)} wait for a confirmation")
                return self._error(port_guard.GUARD_BUSY), None, []
            access = port_guard.access_ports(self._core(), self._access_port_id())
            level, keys = port_guard.access_level(changes, access)
            if guard is None:
                if level >= port_guard.LEVEL_DANGER:
                    logger.warning(f"AdminConfig: SET port_cfgs refused: {port_guard.GUARD_REQUIRED} ({', '.join(keys)})")
                    return (json.dumps({'status': 'error', 'reason': port_guard.GUARD_REQUIRED, 'keys': keys,
                                        'level': level}).encode('utf-8'), None, [])
                return None, None, sorted(changes)
            if not isinstance(guard, dict):
                return self._error('guard: expects an object'), None, []
            entry = port_guard.GUARD.open(self._prp_admin_root.remote_key, guard.get('timeout'), changes)
            return None, entry, sorted(changes)
        except port_guard.GuardError as e:
            logger.warning(f"AdminConfig: SET port_cfgs refused: {e}")
            return self._error(str(e)), None, []
        except Exception as e:
            log_throttled(logger, logging.ERROR, 'prp_guard_set',
                          f"AdminConfig: port guard check failed ({type(e).__name__}), SET refused")
            return self._error('access port check failed, nothing changed'), None, []

    def _handle_guard_op(self, op, req) -> bytes:
        call = self._prp_admin_root.remote_key
        try:
            if op == 'pending':
                access = port_guard.access_ports(self._core(), self._access_port_id())
                return json.dumps({'status': 'ok', 'pending': port_guard.GUARD.pending(call),
                                   'access_ports': sorted(access) if access is not None else None,
                                   'timeout': {'default': port_guard.TIMEOUT_DEFAULT, 'min': port_guard.TIMEOUT_MIN,
                                               'max': port_guard.TIMEOUT_MAX}}).encode('utf-8')
            reason = port_guard.GUARD.confirm(call, str(req.get('id', '')))
        except Exception as e:
            log_throttled(logger, logging.ERROR, 'prp_guard_op',
                          f"AdminConfig: guard {op} failed ({type(e).__name__})")
            return self._error(f'{op} failed')
        if reason:
            logger.warning(f"AdminConfig: confirm by {call} refused: {reason}")
            return self._error(reason)
        return json.dumps({'status': 'ok', 'confirmed': str(req.get('id', ''))}).encode('utf-8')

    def _handle_set_checked(self, key: str, value, guard=None) -> bytes:
        """ P2: copy of the section -> change -> own setter -> save -> apply hook; the answer says
        whether the change is live or needs a restart (prp/prp_admin/cfg_apply.py) """
        parts = key.split('.')
        top_key = parts[0]
        reason = cfg_apply.refused_reason(top_key)
        if reason:
            logger.warning(f"AdminConfig: SET {key} refused: {reason}")
            return self._error(reason)
        current = self._section(top_key)
        if current is None:
            return self._error(f"key '{top_key}' nicht gefunden")
        target = _nested_get(current, '.'.join(parts[1:])) if len(parts) > 1 else current
        value = unmask_secrets(value, target, parts[-1])
        if key == 'prp_cfg':
            if not isinstance(value, dict):
                return self._error("'prp_cfg' expects an object")
            value = keep_local_prp_values(value, current)
        # never change the live object: other threads read it
        section = copy.deepcopy(current)
        if len(parts) > 1:
            try:
                section = cfg_apply.set_path(section, parts[1:], value)
            except (KeyError, ValueError, IndexError) as e:
                return self._error(f"pfad '{key}': {e}")
        else:
            section = cfg_apply.restore_int_keys(value, current)
        if type(section) is not type(current) and not (isinstance(section, dict) and isinstance(current, dict)):
            return self._error(f"'{top_key}' expects {type(current).__name__}")
        if top_key in allowlist_areas():
            leaf = below_schema_leaf(key)
            reason = f"{leaf}: only the whole value can be set" if leaf else None
            if reason is None:
                reason, section = allowlist_refusal(top_key, section, current, _PRP_EXTRA_LOCAL_FIELDS.get(top_key))
            if reason:
                logger.warning(f"AdminConfig: SET {key} refused: {reason}")
                return self._error(reason)
        section = cfg_apply.keep_runtime_subkeys(top_key, section, current)
        error = cfg_apply.check_section(self._core(), top_key, section, POPT_CFG)
        if error:
            logger.warning(f"AdminConfig: SET {key} refused: {error}")
            return self._error(error)
        if top_key == 'port_cfgs':
            return self._set_ports(key, current, section, guard)
        cfg_apply.write_section(POPT_CFG, top_key, section)
        POPT_CFG.save_MAIN_CFG_to_file()
        apply, note = cfg_apply.apply_section(self._core(), top_key, POPT_CFG)
        logger.info(f"AdminConfig: SET {key} stored, apply: {apply}{(' (' + note + ')') if note else ''}")
        resp = {"status": "ok", "apply": apply}
        if note:
            resp['note'] = note
        return json.dumps(resp).encode('utf-8')

    def _set_ports(self, key, current, section, guard) -> bytes:
        """ P3: access port check -> store -> apply the changed ports (restart after the answer went out) """
        before = copy.deepcopy(current)       # write_section replaces the port dicts of the live section
        with port_guard.GUARD.locked():
            refusal, entry, ports = self._guard_port_change(current, section, guard)
            if refusal:
                return refusal
            written = False
            try:
                cfg_apply.write_section(POPT_CFG, 'port_cfgs', section)
                written = True
                POPT_CFG.save_MAIN_CFG_to_file()
                # port configs live in data/port<N>.popt, not in the main config file
                POPT_CFG.save_PORT_CFG_to_file()
            except Exception:
                if not written:
                    if entry:
                        port_guard.GUARD.cancel(entry['id'])
                else:
                    # SECURITY>PRP-18 SOLL-1: port files may be half written. The old values go back into
                    # memory at once; a rollback entry stays, its tick saves and applies them (MUSS-1 path)
                    try:
                        cfg_apply.write_section(POPT_CFG, 'port_cfgs', before)
                    except Exception as e:
                        log_throttled(logger, logging.ERROR, 'prp_guard_restore',
                                      f"AdminConfig: old port settings not restored ({type(e).__name__})")
                raise
        # a port restart only after the answer went out (the access port may go down with it)
        applied = port_guard.apply_ports(self._core(), ports, getattr(self._prp_admin_root, 'schedule_after_tx', None))
        restart = sorted(p for p, r in applied.items() if r == 'reinit')
        stored = sorted(p for p, r in applied.items() if r == 'stored')
        if stored:
            apply, note = cfg_apply.APPLY_RESTART, 'port settings take effect after a restart of PoPT'
        elif restart:
            apply, note = cfg_apply.APPLY_LIVE, f"port(s) {', '.join(map(str, restart))} restart now"
        else:
            apply, note = cfg_apply.APPLY_LIVE, ''
        logger.info(f"AdminConfig: SET {key} stored, ports {applied}"
                    f"{', rollback ' + entry['id'] if entry else ''}")
        resp = {'status': 'ok', 'apply': apply}
        if note:
            resp['note'] = note
        if entry:
            # only a client that sent 'guard' gets this: confirm with op 'confirm' and this id before deadline
            resp['guard'] = {'id': entry['id'], 'deadline': entry['deadline'], 'timeout': entry['timeout']}
        return json.dumps(resp).encode('utf-8')

    _TEXT_FILE_KEYS = {
        'stat_parm_ctext': '.ctx',
        'stat_parm_btext': '.btx',
        'stat_parm_itext': '.itx',
        'stat_parm_litext': '.litx',
        'stat_parm_atext': '.atx',
    }

    @staticmethod
    def _error(reason: str) -> bytes:
        return json.dumps({"status": "error", "reason": reason}).encode('utf-8')

    @staticmethod
    def _stat_text_path(call, suffix):
        # R17b P3-S1: the call goes into a path - only a real AX.25 call (no '..', '/', '\\', ...)
        if not _valid_call(call):
            raise ValueError(f"invalid call '{call}'")
        return os.path.join(CFG_data_path, CFG_usertxt_path, call, f'{call}{suffix}')

    # ------------------------------------------------------------------
    # B3: station texts (R43, SECURITY>PRP-42)
    def _stat_text_audit(self, action, station, field, **detail):
        try:
            core = self._core()
            sec = core.get_security() if core is not None and hasattr(core, 'get_security') else None
            if sec is not None:
                sec.audit('prp', action, call=self._stat_text_sender(), station=station, field=field,
                          **detail)
        except Exception as ex:
            log_throttled(logger, logging.WARNING, 'prp_stat_text_audit',
                          f"AdminConfig: station text audit failed ({type(ex).__name__})")

    def _stat_text_refused(self, station, field, reason) -> bytes:
        log_throttled(logger, logging.WARNING, ('prp_stat_text_refused', self._stat_text_sender(), reason),
                      f"AdminConfig: station text {field} of {station} from {self._stat_text_sender()} "
                      f"refused: {reason}")
        self._stat_text_audit('stat_text_refused', station, field, reason=reason)
        return self._error(reason)

    def _stat_text_via(self) -> str:
        """ ' via <masked host>' of an AXIP link for the log, else '' - never the plain address """
        conn = getattr(self._prp_root, 'connection', None)
        host = getattr(conn, 'axip_add', None)
        if isinstance(host, (tuple, list)) and host and host[0]:
            return f' via {mask_host(host[0])}'
        return ''

    def _stat_text_sender(self) -> str:
        return str(getattr(self._prp_admin_root, 'remote_key', '') or '?')

    def _stat_text_attempt(self) -> bool:
        """ counts one attempt for this connection and the sender call; False if over a limit """
        sender = self._stat_text_sender()
        now = time.monotonic()
        with _STAT_TEXT_LOCK:
            conn_times = getattr(self._prp_admin_root, '_stat_text_times', None)
            if conn_times is None:
                conn_times = deque()
                self._prp_admin_root._stat_text_times = conn_times
            call_times = _STAT_TEXT_CALLS.get(sender)
            if call_times is None:
                if len(_STAT_TEXT_CALLS) >= _STAT_TEXT_CALLS_MAX:
                    oldest = min(_STAT_TEXT_CALLS,
                                 key=lambda c: _STAT_TEXT_CALLS[c][-1] if _STAT_TEXT_CALLS[c] else 0.0)
                    del _STAT_TEXT_CALLS[oldest]
                call_times = _STAT_TEXT_CALLS[sender] = deque()
            if not _rate_ok(conn_times, STAT_TEXT_RATE_CONN, now) or not _rate_ok(call_times, STAT_TEXT_RATE_CALL,
                                                                                    now):
                return False
            conn_times.append(now)
            call_times.append(now)
            return True

    def _handle_stat_text_set(self, station, field, value) -> bytes:
        """ B3: one station text file of an own station. Fail-closed: every check refuses with audit,
        the old file stays; the answer never names a path. """
        # spec c570aeb8 (2): every attempt counts, refused ones too - no unlimited probing with bad values
        if not self._stat_text_attempt():
            return self._stat_text_refused(station, field, 'rate')
        if not _valid_call(station) or not POPT_CFG.get_stat_CFG_fm_call(station):
            return self._stat_text_refused(station, field, 'station text: not an own station')
        text, reason = clean_stat_text(value)
        if reason:
            return self._stat_text_refused(station, field, reason)
        sender = self._stat_text_sender()
        try:
            path = self._stat_text_path(station, STAT_TEXT_SUFFIX[field])
            if not os.path.isdir(os.path.dirname(path)):
                return self._stat_text_refused(station, field, 'station text: no text folder for this station')
            old = None
            if os.path.isfile(path):
                with open(path, 'rb') as fh:
                    old = fh.read()
                mode = os.stat(path).st_mode & 0o777
                write_file_atomic(path + '.prev', lambda f, d=old: f.write(d), binary=True, mode=mode)
            write_file_atomic(path, lambda f: f.write(text), binary=False)
        except (OSError, ValueError) as ex:
            log_throttled(logger, logging.ERROR, ('prp_stat_text_write', type(ex).__name__),
                          f"AdminConfig: station text {field} of {station} not written ({type(ex).__name__})")
            self._stat_text_audit('stat_text_refused', station, field, reason='write failed')
            return self._error('station text: not written, the old text stays')
        new_bytes = text.encode('utf-8')
        self._stat_text_audit('stat_text_set', station, field, old_len=len(old) if old is not None else 0,
                              new_len=len(new_bytes), sha256=hashlib.sha256(new_bytes).hexdigest())
        logger.info(f"AdminConfig: station text {field} of {station} set remotely by {sender}"
                    f"{self._stat_text_via()} ({len(text)} characters)")
        return json.dumps({"status": "ok", "apply": "live"}).encode('utf-8')

    def _augment_stat_cfg(self, call, cfg_dict):
        if not isinstance(cfg_dict, dict):
            return cfg_dict
        for field, suffix in self._TEXT_FILE_KEYS.items():
            path = self._stat_text_path(call, suffix)
            if os.path.isfile(path):
                content = get_str_fm_file(path)
            else:
                content = ''
            cfg_dict[field] = content
        return cfg_dict

    def _entry_meta(self, value):
        typ = type(value).__name__
        if isinstance(value, dict):
            count = len(value)
        elif isinstance(value, (list, tuple, set, deque)):
            count = len(value)
        else:
            count = None
        raw_size = len(str(mask_secrets(value))) if value is not None else 0   # no secret lengths
        return {"type": typ, "entries": count, "raw_size": raw_size}

    def _handle_info(self, req):
        key = req.get('key', '*')
        if key == '*':
            sections = []
            for k in sorted(POPT_CFG._default_cfg_tab.keys()):
                v = remote_view(k, self._section(k))
                meta = self._entry_meta(v)
                meta['key'] = k
                meta['runtime'] = k in _LARGE_NON_CFG_KEYS
                sections.append(meta)
            cfg_file = os.path.join(CFG_data_path, 'popt_cfg.popt')
            file_size = os.path.getsize(cfg_file) if os.path.isfile(cfg_file) else 0
            return json.dumps({
                "status": "ok",
                "sections": sections,
                "total_sections": len(sections),
                "cfg_file_size": file_size,
            }).encode('utf-8')
        v = remote_view(key, self._section(key))
        if v is None:
            return json.dumps({"status": "error", "reason": f"key '{key}' nicht gefunden"}).encode('utf-8')
        meta = self._entry_meta(v)
        meta['key'] = key
        meta['runtime'] = key in _LARGE_NON_CFG_KEYS
        return json.dumps({"status": "ok", "section": meta}).encode('utf-8')

    def _handle_reset(self, req):
        key = req.get('key', '')
        if not key:
            return json.dumps({"status": "error", "reason": "key fehlt"}).encode('utf-8')
        if key not in _RESETTABLE_KEYS:
            return json.dumps({"status": "error",
                               "reason": f"'{key}' kann nicht zurückgesetzt werden (kein Laufzeitdatensatz)"}).encode('utf-8')
        if key == 'aprs_node_tab':
            # Gap audit B12: since autosave V2 the node and IGate tables live in the APRS runtime store, not in
            # POPT_CFG; emptied in place there (the running node tab holds these objects), the store saves itself
            try:
                dropped = aprs_runtime.reset_node_tabs()
            except Exception as ex:     # fail closed: report the error, never 'ok'
                log_throttled(logger, logging.WARNING, ('prp_admin_reset', key),
                              f"PRP Admin: reset {key} failed: {ex!r}")
                return json.dumps({"status": "error", "reason": f"reset fehlgeschlagen: {ex}"}).encode('utf-8')
            return json.dumps({"status": "ok", "reset": key, "dropped": dropped}).encode('utf-8')
        POPT_CFG._config[key] = POPT_CFG.get_default_CFG_by_key(key)
        POPT_CFG.save_MAIN_CFG_to_file()
        return json.dumps({"status": "ok", "reset": key}).encode('utf-8')
