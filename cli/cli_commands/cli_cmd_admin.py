import json
import threading
from cli.cli_modulBase import CliModulBase
from cfg.logger_config import logger
from prp.prp_admin.prpAdmin_handler import ADMIN_SUB_OP


class CliCmdAdmin(CliModulBase):
    def __init__(self, cli_main):
        super().__init__(cli_main=cli_main)
        self._response_event = threading.Event()
        self._response_data = None

    def _on_response(self, sub_op_id, payload):
        self._response_data = {'sub_op_id': sub_op_id, 'payload': payload}
        self._response_event.set()

    def cmd_admin(self):
        self._decode_param()
        if not self._parameter:
            return "\r # Usage: ADMIN <sub_op> [key=value ...]\r"

        sub_op_name = self._parameter[0].upper()
        sub_op_id = ADMIN_SUB_OP.get(sub_op_name)
        if sub_op_id is None:
            return f"\r # Unbekannte Sub-OP: {sub_op_name}\r"

        payload = {}
        for arg in self._parameter[1:]:
            if '=' in arg:
                k, v = arg.split('=', 1)
                payload[k] = v

        prp_root = self._connection.prp
        if not prp_root:
            return "\r # Keine PRP-Verbindung\r"

        self._response_event.clear()
        self._response_data = None

        ok = prp_root.prp_admin.send_admin_request(
            sub_op_id, json.dumps(payload).encode('utf-8'),
            callback=self._on_response
        )
        if not ok:
            return "\r # Fehler beim Senden des Admin-Requests\r"

        if self._response_event.wait(timeout=30):
            resp = self._response_data
            try:
                text = json.loads(resp['payload'].decode('utf-8'))
                return "\r # " + json.dumps(text, indent=2, default=str).replace('\n', '\r # ') + "\r"
            except Exception:
                return f"\r # Antwort ({len(resp['payload'])} Bytes)\r"
        else:
            return "\r # Timeout – keine Antwort innerhalb 30s\r"
