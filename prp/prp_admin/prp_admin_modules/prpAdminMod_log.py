import os
import json
from cfg.logger_config import PRP_ADMIN_LOG
from cfg.constant import CFG_logging_path
from .prpAdminMod_Base import PRPAdminModuleBase

logger = PRP_ADMIN_LOG

class AdminLogModule(PRPAdminModuleBase):
    SUB_OP_ID = 6  # GET_LOGS

    def get_sub_op_id(self):
        return self.SUB_OP_ID

    def handle(self, payload: bytes):
        if not self.has_admin_rights:
            self.send_nack()
            return b""
        try:
            req = json.loads(payload.decode('utf-8'))
            log_name = req.get('log', 'admin')
            lines = min(int(req.get('lines', 50)), 500)

            log_files = {
                'admin': sorted(f for f in os.listdir(CFG_logging_path) if f.startswith('admin')),
                'popt':  sorted(f for f in os.listdir(CFG_logging_path) if f.startswith('popt') and f.endswith('.log')),
                'bbs':   sorted(f for f in os.listdir(CFG_logging_path) if f.startswith('bbs')),
            }
            files = log_files.get(log_name, log_files['admin'])
            if not files:
                return json.dumps({"status": "ok", "log": log_name, "lines": []}).encode('utf-8')

            log_path = os.path.join(CFG_logging_path, files[-1])
            with open(log_path, 'r', errors='replace') as fh:
                tail = fh.readlines()[-lines:]
                return json.dumps({"status": "ok", "file": files[-1], "lines": tail}).encode('utf-8')

        except Exception as e:
            logger.error(f"AdminLog: Fehler: {e}")
            self.send_nack()
            return b""
