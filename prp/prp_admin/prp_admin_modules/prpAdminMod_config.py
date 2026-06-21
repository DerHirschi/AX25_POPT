import json
from collections import OrderedDict
from datetime import datetime, timedelta
from cfg.logger_config import PRP_ADMIN_LOG
from cfg.popt_config import POPT_CFG
from .prpAdminMod_Base import PRPAdminModuleBase

logger = PRP_ADMIN_LOG


def _json_clean(obj):
    if isinstance(obj, (datetime,)):
        return obj.isoformat()
    if isinstance(obj, (timedelta,)):
        return obj.total_seconds()
    if isinstance(obj, (OrderedDict,)):
        return {k: _json_clean(v) for k, v in obj.items()}
    if isinstance(obj, (tuple, set,)):
        return [_json_clean(v) for v in obj]
    if isinstance(obj, bytes):
        return obj.decode('utf-8', errors='replace')
    if isinstance(obj, dict):
        return {k: _json_clean(v) for k, v in obj.items()}
    if isinstance(obj, (list,)):
        return [_json_clean(v) for v in obj]
    if obj is None:
        return None
    if isinstance(obj, (str, int, float, bool)):
        return obj
    # Fallback: anything else (e.g. custom objects) -> string repr
    return str(obj)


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

            key = req.get('key', '')
            if not key:
                return json.dumps({"status": "error", "reason": "key fehlt"}).encode('utf-8')

            if op == 'get':
                top_key = key.split('.')[0]
                value = POPT_CFG.get_CFG_by_key(top_key)
                if value is None:
                    return json.dumps({"status": "error", "reason": f"key '{top_key}' nicht gefunden"}).encode('utf-8')
                if '.' in key:
                    value = _nested_get(value, '.'.join(key.split('.')[1:]))
                    if value is None:
                        return json.dumps({"status": "error", "reason": f"pfad '{key}' nicht gefunden"}).encode('utf-8')
                return json.dumps({"status": "ok", "key": key, "value": _json_clean(value)}).encode('utf-8')

            elif op == 'set':
                value = req.get('value')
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

        except Exception as e:
            logger.error(f"AdminConfig: Fehler: {e}")
            return json.dumps({"status": "error", "reason": str(e)}).encode('utf-8')

        return json.dumps({"status": "error", "reason": "invalid_op"}).encode('utf-8')
