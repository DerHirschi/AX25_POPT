import json
from cfg.logger_config import PRP_ADMIN_LOG
from cfg.popt_config import POPT_CFG
from cfg.default_config import getNew_fwdStatistic_cfg
from .prpAdminMod_Base import PRPAdminModuleBase

logger = PRP_ADMIN_LOG


class AdminStatsModule(PRPAdminModuleBase):
    SUB_OP_ID = 4  # GET_STATS / CLEAR_STATS (Sub-OP 5 via op-Parameter)

    def get_sub_op_id(self):
        return self.SUB_OP_ID

    def handle(self, payload: bytes):
        if not self.has_admin_rights:
            self.send_nack()
            return b""
        try:
            req = json.loads(payload.decode('utf-8'))
            op = req.get('op', 'get')

            if op == 'list':
                calls = sorted(POPT_CFG._config.get('bbs_fwd_statistics', {}).keys())
                return json.dumps({"status": "ok", "calls": calls}).encode('utf-8')
            if op == 'get':
                return self._handle_get(req)
            elif op == 'clear':
                # R17b P3-M1: changes state - only after PRP login (also checked in the handler)
                return self.login_refusal() or self._handle_clear(req)
            else:
                return json.dumps({"status": "error", "reason": f"unbekannte op: {op}"}).encode('utf-8')

        except (json.JSONDecodeError, KeyError, TypeError, ValueError) as e:
            logger.error(f"AdminStats: Fehler: {e}")
            self.send_nack()
            return b""

    def _handle_get(self, req):
        call = req.get('call', '')
        if call:
            stats = POPT_CFG.get_fwd_statistics(call)
            return json.dumps({"status": "ok", "call": call, "stats": stats}).encode('utf-8')
        else:
            all_stats = POPT_CFG._config.get('bbs_fwd_statistics', {})
            entries = len(all_stats)
            total_raw = len(str(all_stats))
            return json.dumps({
                "status": "ok",
                "meta": {
                    "entries": entries,
                    "total_size": total_raw,
                },
                "stats": all_stats,
            }).encode('utf-8')

    def _handle_clear(self, req):
        call = req.get('call', '')
        if not call:
            return json.dumps({"status": "error", "reason": "call fehlt"}).encode('utf-8')

        fresh = getNew_fwdStatistic_cfg()
        POPT_CFG.set_fwd_statistics(call, fresh)
        POPT_CFG.save_MAIN_CFG_to_file()
        return json.dumps({"status": "ok", "cleared": call}).encode('utf-8')
