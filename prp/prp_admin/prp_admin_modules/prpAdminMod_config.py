import json
import os
from collections import OrderedDict, deque
from datetime import datetime, timedelta
from cfg.logger_config import PRP_ADMIN_LOG
from cfg.popt_config import POPT_CFG
from cfg.constant import CFG_data_path
from .prpAdminMod_Base import PRPAdminModuleBase

logger = PRP_ADMIN_LOG

# Keys whose content is runtime data/statistics, not configuration.
# These can grow very large and would overflow the PRP frame (max 65535 bytes).
_LARGE_NON_CFG_KEYS = frozenset({
    'conn_history',
    'bbs_fwd_statistics',
    'aprs_node_tab',
    'netplan',
})

# Keys that are safe to reset to default (runtime data, not user config)
_RESETTABLE_KEYS = frozenset({
    'conn_history',
    'bbs_fwd_statistics',
    'aprs_node_tab',
    'netplan',
    'beacon_tasks',
})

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
        if isinstance(d, dict) and part in d:
            d = d[part]
        else:
            return None
    return d


def _nested_set(d, path, value):
    parts = path.split('.')
    for part in parts[:-1]:
        if part not in d or not isinstance(d[part], dict):
            d[part] = {}
        d = d[part]
    d[parts[-1]] = value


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
                return self._handle_reset(req)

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
                        v = POPT_CFG.get_CFG_by_key(k)
                        if v is not None:
                            all_cfg[k] = _cfg_encode(v)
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
                if '.' in key:
                    value = _nested_get(value, '.'.join(key.split('.')[1:]))
                    if value is None:
                        return json.dumps({"status": "error", "reason": f"pfad '{key}' nicht gefunden"}).encode('utf-8')
                return json.dumps({"status": "ok", "key": key, "value": _cfg_encode(value)}).encode('utf-8')

            elif op == 'set':
                value = _cfg_decode(req.get('value'))
                if '.' in key:
                    parts = key.split('.')
                    top_key = parts[0]
                    full_section = POPT_CFG.get_CFG_by_key(top_key)
                    if full_section is None:
                        return json.dumps({"status": "error", "reason": f"key '{top_key}' nicht gefunden"}).encode('utf-8')
                    _nested_set(full_section, '.'.join(parts[1:]), value)
                    POPT_CFG.set_CFG_by_key(top_key, full_section)
                else:
                    POPT_CFG.set_CFG_by_key(key, value)
                POPT_CFG.save_MAIN_CFG_to_file()
                return json.dumps({"status": "ok"}).encode('utf-8')

        except (json.JSONDecodeError, KeyError, TypeError, ValueError) as e:
            logger.error(f"AdminConfig: Fehler: {e}")
            return json.dumps({"status": "error", "reason": str(e)}).encode('utf-8')

        return json.dumps({"status": "error", "reason": "invalid_op"}).encode('utf-8')

    def _entry_meta(self, value):
        typ = type(value).__name__
        if isinstance(value, dict):
            count = len(value)
        elif isinstance(value, (list, tuple, set, deque)):
            count = len(value)
        else:
            count = None
        raw_size = len(str(value)) if value is not None else 0
        return {"type": typ, "entries": count, "raw_size": raw_size}

    def _handle_info(self, req):
        key = req.get('key', '*')
        if key == '*':
            sections = []
            for k in sorted(POPT_CFG._default_cfg_tab.keys()):
                v = POPT_CFG.get_CFG_by_key(k)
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
        v = POPT_CFG.get_CFG_by_key(key)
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
