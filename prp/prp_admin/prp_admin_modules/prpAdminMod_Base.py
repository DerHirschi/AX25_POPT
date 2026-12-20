# prp/prp_admin/prp_admin_modules/prpAdminMod_Base.py
from abc import ABC, abstractmethod
from cfg.logger_config import PRP_ADMIN_LOG

logger = PRP_ADMIN_LOG


class PRPAdminModuleBase(ABC):
    def __init__(self, admin_handler):
        self._prp_admin_root = admin_handler
        self._prp_root = admin_handler.prp_root
        self._uid = admin_handler.uid
        self._response_sent = False
        self._request_seq = 0
        self._v2 = False        # Client versteht v2: Antwort darf (dict, raw_bytes) sein
        self._signed = False    # Anfrage war signiert (setzt execute_sub_op)
        self._sub_op_id = getattr(self, 'SUB_OP_ID', 0)  # angefragte Sub-OP (setzt execute_sub_op)

    @property
    def rights(self):
        return self._prp_root.prp_rights

    @property
    def has_admin_rights(self):
        return self._prp_admin_root.has_admin_access

    def login_refusal(self):
        """ P-M1: write access only after PRP login on this connection, whatever the rights level
        allows without login (sender calls are not authenticated in AX.25).
        -> None if logged in, else the error answer """
        if getattr(self._prp_admin_root, 'remote_logged_in', False):
            return None
        import json
        logger.warning(f"PRP Admin [{self._uid}]: write request without login refused ({type(self).__name__})")
        return json.dumps({"status": "error", "reason": "login required"}).encode('utf-8')

    def send_response(self, data=b'', sub_op_id=None):
        if sub_op_id is None:
            sub_op_id = self._sub_op_id
        self._prp_admin_root.send_response(data,
                                           sub_op_id=sub_op_id, seq=self._request_seq)
        self._response_sent = True

    def send_nack(self):
        self._prp_admin_root.send_nack(seq=self._request_seq, sub_op_id=self._sub_op_id)
        self._response_sent = True

    @abstractmethod
    def get_sub_op_id(self):
        pass

    @abstractmethod
    def handle(self, payload):
        pass
