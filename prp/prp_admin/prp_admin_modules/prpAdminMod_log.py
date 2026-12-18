import os
import json
import logging
from cfg.logger_config import PRP_ADMIN_LOG
from cfg.constant import CFG_logging_path
from .prpAdminMod_Base import PRPAdminModuleBase

logger = PRP_ADMIN_LOG

class AdminLogModule(PRPAdminModuleBase):
    SUB_OP_ID = 6  # GET_LOGS / CLEAR_LOGS (Sub-OP 7 via op-Parameter)

    def get_sub_op_id(self):
        return self.SUB_OP_ID

    @staticmethod
    def _get_log_files(log_name):
        return {
            'admin': sorted(f for f in os.listdir(CFG_logging_path) if f.startswith('admin') and f.endswith('.log')),
            'popt':  sorted(f for f in os.listdir(CFG_logging_path) if f.startswith('popt') and f.endswith('.log')),
            'bbs':   sorted(f for f in os.listdir(CFG_logging_path) if f.startswith('bbs') and f.endswith('.log')),
        }.get(log_name, [])

    def handle(self, payload: bytes):
        if not self.has_admin_rights:
            self.send_nack()
            return b""
        try:
            req = json.loads(payload.decode('utf-8'))
            op = req.get('op', 'get')

            if op == 'get':
                return self._handle_get(req)
            elif op == 'clear':
                return self._handle_clear(req)
            else:
                return json.dumps({"status": "error", "reason": f"unbekannte op: {op}"}).encode('utf-8')
        except (json.JSONDecodeError, KeyError, TypeError, ValueError) as e:
            logger.error(f"AdminLog: Fehler: {e}")
            self.send_nack()
            return b""


    def _handle_get(self, req):
        log_name = req.get('log', 'admin')
        lines = min(int(req.get('lines', 50)), 500)

        files = self._get_log_files(log_name)
        if not files:
            return json.dumps({"status": "ok", "log": log_name, "lines": []}).encode('utf-8')

        log_path = os.path.join(CFG_logging_path, files[-1])
        with open(log_path, 'r', errors='replace') as fh:
            tail = fh.readlines()[-lines:]
            return json.dumps({"status": "ok", "file": files[-1], "lines": tail}).encode('utf-8')

    @staticmethod
    def _open_log_files():
        """ Dateinamen (basename) aller Logdateien, in die gerade ein FileHandler schreibt. """
        loggers = [logging.getLogger()] + [l for l in logging.root.manager.loggerDict.values()
                                           if isinstance(l, logging.Logger)]
        open_files = set()
        for lg in loggers:
            for h in lg.handlers:
                path = getattr(h, 'baseFilename', None)
                if path:
                    open_files.add(os.path.basename(path))
        return open_files

    def _handle_clear(self, req):
        log_name = req.get('log', 'admin')
        date_filter = req.get('date', '')

        all_files = self._get_log_files(log_name)
        if date_filter:
            to_delete = [f for f in all_files if date_filter in f]
        else:
            to_delete = all_files
        # S4: Das aktuell offene Log (FileHandler aktiv) niemals löschen
        open_files = self._open_log_files()
        skipped    = [f for f in to_delete if f in open_files]
        to_delete  = [f for f in to_delete if f not in open_files]

        deleted = 0
        for fname in to_delete:
            try:
                os.remove(os.path.join(CFG_logging_path, fname))
                deleted += 1
            except OSError as e:
                logger.warning(f"AdminLog: Konnte {fname} nicht löschen: {e}")

        resp = {"status": "ok", "deleted": deleted, "files": to_delete}
        if skipped:
            resp['skipped_open'] = skipped
        return json.dumps(resp).encode('utf-8')
