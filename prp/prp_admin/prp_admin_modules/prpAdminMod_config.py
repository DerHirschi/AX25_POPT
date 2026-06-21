# prp/prp_admin/prp_admin_modules/prpAdminMod_config.py

from cfg.logger_config import PRP_ADMIN_LOG
from cfg.popt_config import POPT_CFG
from .prpAdminMod_Base import PRPAdminModuleBase
import json

logger = PRP_ADMIN_LOG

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
            key = req.get('key', '')

            if not key:
                return json.dumps({"status": "error", "reason": "key fehlt"}).encode('utf-8')

            if op == 'get':
                value = POPT_CFG.get_CFG_by_key(key)
                if value is None:
                    return json.dumps({"status": "error", "reason": f"key '{key}' nicht gefunden"}).encode('utf-8')
                return json.dumps({"status": "ok", "key": key, "value": value}).encode('utf-8')
            elif op == 'set':
                POPT_CFG.set_CFG_by_key(key, req.get('value'))
                POPT_CFG.save_MAIN_CFG_to_file()
                return json.dumps({"status": "ok"}).encode('utf-8')
        except Exception as e:
            logger.error(f"AdminConfig: Fehler: {e}")
            self.send_nack()
            return b""

        return json.dumps({"status": "error", "reason": "invalid_op"}).encode('utf-8')