"""
PRIO 104 K3: admin sub-op SHELL (18) - only a door to prp/prp_shell/server.py (checks, tags, the shell).
The shell exists only here, in the PRP admin handler: no web, headless or Telnet path reaches it.
"""
import json

from .prpAdminMod_Base import PRPAdminModuleBase, logger


class AdminShellModule(PRPAdminModuleBase):
    SUB_OP_ID = 18

    def get_sub_op_id(self):
        return self.SUB_OP_ID

    def handle(self, payload):
        try:
            req = json.loads(payload.decode('utf-8'))
        except (UnicodeDecodeError, json.JSONDecodeError):
            logger.warning(f"AdminShell [{self._uid}]: request is no JSON, refused")
            return json.dumps({"status": "error", "reason": "refused"}).encode('utf-8')
        if not isinstance(req, dict):
            return json.dumps({"status": "error", "reason": "refused"}).encode('utf-8')
        admin = self._prp_admin_root
        seq, sub_op_id = self._request_seq, self._sub_op_id
        self._response_sent = True                  # the answer may come later, from the output thread

        def reply(body):
            admin.send_response(json.dumps(body, separators=(',', ':')).encode('utf-8'),
                                sub_op_id=sub_op_id, seq=seq)

        admin.shell_server.handle(req, self._signed, reply)
        return b''
