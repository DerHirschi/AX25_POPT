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

    @property
    def rights(self):
        return self._prp_root.prp_rights

    @property
    def has_admin_rights(self):
        return self._prp_admin_root.has_admin_access

    def send_response(self, data=b'', encrypted=False, sub_op_id=0):
        self._prp_admin_root.send_response(data, encrypted=encrypted,
                                           sub_op_id=sub_op_id, seq=self._request_seq)
        self._response_sent = True

    def send_nack(self):
        self._prp_admin_root.send_nack(seq=self._request_seq, sub_op_id=self.SUB_OP_ID)

    @abstractmethod
    def get_sub_op_id(self):
        pass

    @abstractmethod
    def handle(self, payload):
        pass
