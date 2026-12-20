import copy
import json
import os
import re
from collections import OrderedDict, deque
from datetime import datetime, timedelta
from cfg.logger_config import PRP_ADMIN_LOG
from cfg.popt_config import POPT_CFG
from cfg.constant import CFG_data_path, CFG_usertxt_path
from fnc.ax25_fnc import validate_ax25Call
from fnc.file_fnc import get_str_fm_file, save_str_to_file
from .prpAdminMod_Base import PRPAdminModuleBase
from .. import cfg_apply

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
_PROTECTED_TOP_KEYS = frozenset({'right_level_tab', 'glb_rights', 'global_rights',
                                 'ext_process', 'db_cfg', 'db_maint_cfg', 'security', 'web'})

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
_PROTECTED_PRP_PREFIX = 'admin_run_cmd'


def protected_cfg_reason(key: str):
    """ -> None if a remote SET of key is allowed, else the reason """
    parts = str(key).split('.')
    if parts[0] in _PROTECTED_TOP_KEYS:
        return f"'{parts[0]}' is not writable remotely"
    if parts[0] == 'prp_cfg' and len(parts) > 1 and parts[1].startswith(_PROTECTED_PRP_PREFIX):
        return f"'{parts[1]}' is not writable remotely (RUN_COMMAND is enabled locally only)"
    return None


# R17b: fields that name local files, directories or network endpoints are set locally only: a remote
# admin could otherwise read any file over the air (pipe TX file), write any file (pipe RX file,
# filetransfer rx_dir -> ~/.ssh/authorized_keys) or open TCP servers/clients and serial devices.
# Refused as a path and inside a whole section, if the value differs from the local one.
_LOCAL_ONLY_FIELDS = {
    'pipe_cfgs': frozenset({'pipe_parm_pipe_tx', 'pipe_parm_pipe_rx', 'pipe_parm_backend', 'pipe_be_c_address'}),
    'ft_cfg':    frozenset({'rx_dir'}),
    # port_cfgs: binding to an external program, and (decision DEV-Koordination on SECURITY>PRP-3 KANN 2)
    # everything that names the device/address or decides whether the port works at all - remotely
    # only with the access port protection and rollback (PRIO 17 P3), until then local only.
    # 'name*' = every field starting with name. Still remote: name, colours, T2/T3/N2, PacLen, MaxFrame, TXD.
    'port_cfgs': frozenset({'parm_ext_instance', 'parm_PortNr', 'parm_PortTyp', 'parm_PortParm', 'parm_baud',
                            'parm_serial_*', 'parm_kiss_*', 'parm_set_kiss_param', 'parm_full_duplex',
                            'parm_StationCalls', 'parm_telnet', 'parm_axip_*'}),
}


def _is_field(key, fields) -> bool:
    if key in fields:
        return True
    return isinstance(key, str) and any(f.endswith('*') and key.startswith(f[:-1]) for f in fields)


def _changed_fields(new, current, fields, found):
    if isinstance(new, dict):
        cur = current if isinstance(current, dict) else {}
        for k, v in new.items():
            ck = k
            if ck not in cur and isinstance(k, str) and k.lstrip('-').isdigit():
                ck = int(k)                         # JSON keys are text, local ids may be int
            if _is_field(k, fields):
                old = cur.get(ck)
                if _plain(v) != _plain(old) and (v or old):   # empty stays empty (new entries)
                    found.append(k)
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


def _restore_fields(new, current, fields):
    if not isinstance(new, dict) or not isinstance(current, dict):
        return new
    out = dict(new)
    for k, v in new.items():
        ck = k
        if ck not in current and isinstance(k, str) and k.lstrip('-').isdigit():
            ck = int(k)
        if ck not in current:
            continue
        if _is_field(k, fields):
            out[k] = copy.deepcopy(current[ck])
        else:
            out[k] = _restore_fields(v, current[ck], fields)
    return out


def local_only_reason(key: str, value, current_section):
    """ -> None if allowed, else the reason. current_section: the stored top level section """
    parts = str(key).split('.')
    fields = _LOCAL_ONLY_FIELDS.get(parts[0])
    if not fields:
        return None
    hit = [p for p in parts[1:] if _is_field(p, fields)]
    if not hit:
        current = _nested_get(current_section, '.'.join(parts[1:])) if len(parts) > 1 else current_section
        hit = _changed_fields(value, current, fields, [])
    if hit:
        return f"{', '.join(sorted(set(hit)))}: set locally only (files, directories, network)"
    return None


def keep_local_prp_values(value, current):
    """ whole 'prp_cfg' from remote: the admin_run_cmd* values stay as they are locally """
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
        if isinstance(d, dict):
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
                        v = remote_view(k, POPT_CFG.get_CFG_by_key(k))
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
                value = POPT_CFG.get_CFG_by_key(top_key)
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
                reason = protected_cfg_reason(key)
                if reason:
                    logger.warning(f"AdminConfig: SET {key} refused: {reason}")
                    return json.dumps({"status": "error", "reason": reason}).encode('utf-8')
                return self._handle_set(key, _cfg_decode(req.get('value')))

        except (json.JSONDecodeError, KeyError, TypeError, ValueError) as e:
            logger.error(f"AdminConfig: Fehler: {e}")
            return json.dumps({"status": "error", "reason": str(e)}).encode('utf-8')

        return json.dumps({"status": "error", "reason": "invalid_op"}).encode('utf-8')

    def _core(self):
        return getattr(self._prp_root, 'port_handler', None)

    def _handle_set(self, key: str, value) -> bytes:
        reason = local_only_reason(key, value, POPT_CFG.get_CFG_by_key(key.split('.')[0]))
        if reason:
            logger.warning(f"AdminConfig: SET {key} refused: {reason}")
            return self._error(reason)
        value = keep_local_only(key, value, POPT_CFG.get_CFG_by_key(key.split('.')[0]))
        return self._handle_set_checked(key, value)

    def _handle_set_checked(self, key: str, value) -> bytes:
        """ P2: copy of the section -> change -> own setter -> save -> apply hook; the answer says
        whether the change is live or needs a restart (prp/prp_admin/cfg_apply.py) """
        parts = key.split('.')
        top_key = parts[0]
        reason = cfg_apply.refused_reason(top_key)
        if reason:
            logger.warning(f"AdminConfig: SET {key} refused: {reason}")
            return self._error(reason)
        current = POPT_CFG.get_CFG_by_key(top_key)
        if current is None:
            return self._error(f"key '{top_key}' nicht gefunden")
        target = _nested_get(current, '.'.join(parts[1:])) if len(parts) > 1 else current
        value = unmask_secrets(value, target, parts[-1])
        if key == 'prp_cfg':
            if not isinstance(value, dict):
                return self._error("'prp_cfg' expects an object")
            value = keep_local_prp_values(value, current)
        if top_key == 'stat_cfgs':
            # Station configs live in their own files (data/userdata/<CALL>/stat<CALL>.popt);
            # save_MAIN_CFG_to_file() does not write them, so every change goes through
            # POPT_CFG.set_stat_CFG_fm_conf() (memory + station file).
            res = json.loads(self._set_stat_cfg(key, value))
            if res.get('status') == 'ok':
                res['apply'], res['note'] = cfg_apply.apply_section(self._core(), top_key, POPT_CFG)
            return json.dumps(res).encode('utf-8')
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
        section = cfg_apply.keep_runtime_subkeys(top_key, section, current)
        error = cfg_apply.check_section(self._core(), top_key, section)
        if error:
            logger.warning(f"AdminConfig: SET {key} refused: {error}")
            return self._error(error)
        cfg_apply.write_section(POPT_CFG, top_key, section)
        POPT_CFG.save_MAIN_CFG_to_file()
        if top_key == 'port_cfgs':
            # port configs live in data/port<N>.popt, not in the main config file
            POPT_CFG.save_PORT_CFG_to_file()
        apply, note = cfg_apply.apply_section(self._core(), top_key, POPT_CFG)
        logger.info(f"AdminConfig: SET {key} stored, apply: {apply}{(' (' + note + ')') if note else ''}")
        resp = {"status": "ok", "apply": apply}
        if note:
            resp['note'] = note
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

    def _store_station(self, call: str, cfg) -> bool:
        if not call or not isinstance(cfg, dict) or not _valid_call(call):
            return False                            # R17b P3-S1: the call names files and folders
        cfg = dict(cfg)
        cfg['stat_parm_Call'] = call                # texts are filed under this call
        cfg = self._save_stat_texts(cfg)
        return bool(POPT_CFG.set_stat_CFG_fm_conf(cfg))

    def _set_stat_cfg(self, key: str, value) -> bytes:
        """ SET for 'stat_cfgs', 'stat_cfgs.<CALL>', 'stat_cfgs.<CALL>.<field>[.<sub>…]'.
        Saves the station file; before, only the main config was saved and the change
        was lost on the next start. """
        parts = key.split('.')
        if len(parts) == 1:
            # all stations: {call: cfg}; stations that are not listed are kept
            if not isinstance(value, dict):
                return self._error("'stat_cfgs' erwartet {CALL: Konfiguration}")
            for call, cfg in value.items():
                if not self._store_station(str(call), cfg):
                    return self._error(f"Station '{call}' nicht gespeichert")
            return json.dumps({"status": "ok"}).encode('utf-8')
        call = parts[1]
        if len(parts) == 2:
            if not isinstance(value, dict):
                return self._error(f"'{key}' erwartet die ganze Stationskonfiguration")
            if not self._store_station(call, value):
                return self._error(f"Station '{call}' nicht gespeichert")
            return json.dumps({"status": "ok"}).encode('utf-8')
        if len(parts) == 3:
            suffix = self._TEXT_FILE_KEYS.get(parts[2])
            if suffix:
                if not POPT_CFG.get_stat_CFG_fm_call(call):
                    return self._error(f"Station '{call}' nicht gefunden")
                path = self._stat_text_path(call, suffix)
                os.makedirs(os.path.dirname(path), exist_ok=True)
                save_str_to_file(path, str(value))
                return json.dumps({"status": "ok"}).encode('utf-8')
        if parts[2] == 'stat_parm_Call':
            return self._error("'stat_parm_Call' kann nicht geändert werden")
        stat_cfg = copy.deepcopy(POPT_CFG.get_stat_CFG_fm_call(call))
        if not stat_cfg:
            return self._error(f"Station '{call}' nicht gefunden")
        try:
            stat_cfg = cfg_apply.set_path(stat_cfg, parts[2:], value)
        except (KeyError, ValueError, IndexError) as e:
            return self._error(f"pfad '{key}': {e}")
        if not POPT_CFG.set_stat_CFG_fm_conf(stat_cfg):
            return self._error(f"Station '{call}' nicht gespeichert")
        return json.dumps({"status": "ok"}).encode('utf-8')

    @staticmethod
    def _stat_text_path(call, suffix):
        # R17b P3-S1: the call goes into a path - only a real AX.25 call (no '..', '/', '\\', ...)
        if not _valid_call(call):
            raise ValueError(f"invalid call '{call}'")
        return os.path.join(CFG_data_path, CFG_usertxt_path, call, f'{call}{suffix}')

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

    def _save_stat_texts(self, cfg_dict):
        if not isinstance(cfg_dict, dict):
            return cfg_dict
        call = cfg_dict.get('stat_parm_Call', '')
        cleaned = {}
        for k, v in cfg_dict.items():
            suffix = self._TEXT_FILE_KEYS.get(k)
            if suffix and call:
                path = self._stat_text_path(call, suffix)
                os.makedirs(os.path.dirname(path), exist_ok=True)
                save_str_to_file(path, v)
            else:
                cleaned[k] = v
        return cleaned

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
                v = remote_view(k, POPT_CFG.get_CFG_by_key(k))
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
        v = remote_view(key, POPT_CFG.get_CFG_by_key(key))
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
        POPT_CFG._config[key] = POPT_CFG.get_default_CFG_by_key(key)
        POPT_CFG.save_MAIN_CFG_to_file()
        return json.dumps({"status": "ok", "reset": key}).encode('utf-8')
