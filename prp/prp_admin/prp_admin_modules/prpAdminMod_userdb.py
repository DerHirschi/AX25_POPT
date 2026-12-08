import json
from cfg.logger_config import PRP_ADMIN_LOG
from UserDB.UserDBmain import USER_DB
from .prpAdminMod_Base import PRPAdminModuleBase
from .prpAdminMod_config import _cfg_decode

logger = PRP_ADMIN_LOG

_CLIENT_ATTRS = [
    'call_str', 'Call', 'SSID', 'Name', 'Land', 'ZIP', 'QTH', 'LOC',
    'PRmail', 'Email', 'HTTP', 'Info', 'NODE', 'BBS', 'Other',
    'rights', 'blocked', 'Encoding', 'Language', 'bbs_newUser',
    'Connects', 'Software', 'QRG1', 'QRG2', 'QRG3', 'QRG4', 'QRG5',
    'Alias', 'TYP',
]


class AdminUserDBModule(PRPAdminModuleBase):
    SUB_OP_ID = 2  # GET_USERDB / SET_USERDB (Sub-OP 3 via op-Parameter)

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
                db = USER_DB.get_database()
                calls = sorted(db.keys())
                return json.dumps({"status": "ok", "count": len(calls), "calls": calls}).encode('utf-8')

            if op == 'get':
                return self._handle_get(req)
            elif op == 'set':
                return self._handle_set(req)
            else:
                return json.dumps({"status": "error", "reason": f"unbekannte op: {op}"}).encode('utf-8')

        except (json.JSONDecodeError, KeyError, TypeError, ValueError) as e:
            logger.error(f"AdminUserDB: Fehler: {e}")
            self.send_nack()
            return b""

    @staticmethod
    def _client_to_dict(client):
        result = {}
        for attr in _CLIENT_ATTRS:
            val = getattr(client, attr, None)
            if val is not None:
                result[attr] = val
        return result

    def _handle_get(self, req):
        call_filter = req.get('call', '').upper()

        if call_filter:
            entry = USER_DB.get_entry(call_filter, add_new=False)
            if entry is None:
                return json.dumps({"status": "error", "reason": "user not found", "call": call_filter}).encode('utf-8')
            return json.dumps({"status": "ok", "user": self._client_to_dict(entry)}).encode('utf-8')

        db = USER_DB.get_database()
        users = []
        for call_str, client in db.items():
            users.append(self._client_to_dict(client))
        return json.dumps({"status": "ok", "count": len(users), "users": users}).encode('utf-8')

    @staticmethod
    def _handle_set(req):
        call = req.get('call', '').upper()
        if not call:
            return json.dumps({"status": "error", "reason": "call fehlt"}).encode('utf-8')

        entry = USER_DB.get_entry(call, add_new=True)
        if not entry:
            return json.dumps({"status": "error", "reason": "user konnte nicht angelegt werden"}).encode('utf-8')

        data = req.get('data', {})
        merge = req.get('merge', False)

        for key, val in data.items():
            if not hasattr(entry, key):
                continue
            val = _cfg_decode(val)
            if merge:
                existing = getattr(entry, key, None)
                if isinstance(existing, dict) and isinstance(val, dict):
                    existing.update(val)
                else:
                    setattr(entry, key, val)
            else:
                setattr(entry, key, val)

        USER_DB.save_data()
        return json.dumps({"status": "ok", "updated": call}).encode('utf-8')
