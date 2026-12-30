import json
import logging

from cfg.log_helpers import log_throttled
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

# U11 (DEV-UserDB R1): 'set' only for these fields, with type check. Before, any attribute could be set
# (auth_password, telnet_pw_hash, sys_pw, prp_* ...), call_str/Call/SSID included. Identity fields and
# secrets are not settable; rights and blocked stay (sysop function of the admin client).
_STR, _LIST, _BOOL, _INT = (str,), (list,), (bool,), (int,)
_SET_FIELDS = {
    'Name': _STR, 'Land': _STR, 'ZIP': _STR, 'QTH': _STR, 'LOC': _STR, 'PRmail': _STR, 'Email': _STR,
    'HTTP': _STR, 'Info': _STR, 'Encoding': _STR, 'Software': _STR, 'Alias': _STR,
    'QRG1': _STR, 'QRG2': _STR, 'QRG3': _STR, 'QRG4': _STR, 'QRG5': _STR,
    'NODE': _LIST, 'BBS': _LIST, 'Other': _LIST,
    # 'rights': (str, dict, type(None)),   R17 P-M1: not remotely until N43 f (decision DEV-Koordination)
    # 'TYP': L15 (DEV-Rechte, KOORDINATION>PRP-27): the station type switches rights and BBS behaviour
    # (BOX commands, C text, forward) - local only
    'blocked': _BOOL, 'bbs_newUser': _BOOL,
    'Connects': _INT, 'Language': _INT,
}


def _set_value_ok(key: str, val) -> bool:
    types = _SET_FIELDS.get(key)
    if types is None:
        return False
    if isinstance(val, bool) and bool not in types:
        return False                                    # bool is an int, but not for Connects/Language
    if not isinstance(val, types):
        return False
    if isinstance(val, list):
        return all(isinstance(x, str) for x in val)
    return True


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
                # R17 P-M1: write access only after PRP login (also for no_login levels)
                return self.login_refusal() or self._handle_set(req)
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

        data = req.get('data', {})
        merge = req.get('merge', False)
        if not isinstance(data, dict):
            return json.dumps({"status": "error", "reason": "data is no dict"}).encode('utf-8')
        decoded = {key: _cfg_decode(val) for key, val in data.items()}
        rejected = sorted(str(key) for key, val in decoded.items() if not _set_value_ok(key, val))
        if rejected:
            # all or nothing: nothing is changed when one field is not allowed
            logger.warning(f"AdminUserDB: set {call} rejected, fields not allowed: {', '.join(rejected)}")
            return json.dumps({"status": "error", "reason": "fields not allowed", "call": call,
                               "rejected": rejected}).encode('utf-8')

        from UserDB.rights_manager import own_station_call
        if decoded.get('blocked') and own_station_call(call):
            # E12.58, handbook: an own call is never blocked (all or nothing: no field changed)
            logger.warning(f"AdminUserDB: set {call} rejected, an own call is never blocked")
            return json.dumps({"status": "error", "reason": "own call cannot be blocked", "call": call}).encode('utf-8')
        entry = USER_DB.get_entry(call, add_new=True)
        if not entry:
            return json.dumps({"status": "error", "reason": "user konnte nicht angelegt werden"}).encode('utf-8')

        for key, val in decoded.items():
            if not hasattr(entry, key):
                continue
            if merge:
                existing = getattr(entry, key, None)
                if isinstance(existing, dict) and isinstance(val, dict):
                    existing.update(val)
                else:
                    setattr(entry, key, val)
            else:
                setattr(entry, key, val)

        # DEV-UserDB A3 S0 (USERDB>PRP-4): a PRP admin is the sysop - his fields count as kept (source M),
        # a later sync never overwrites them. Without it they would be taken as imported (I) on saving.
        note = getattr(USER_DB, 'note_local_edit', None)
        if callable(note):
            try:
                note(call, 'M')
            except Exception as ex:
                log_throttled(logger, logging.WARNING, ('prp_userdb_note', type(ex).__name__),
                              f"AdminUserDB: source of {call} not noted ({type(ex).__name__}), saved anyway")
        USER_DB.save_data()
        return json.dumps({"status": "ok", "updated": call}).encode('utf-8')
