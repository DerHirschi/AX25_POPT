# prp/prp_admin/prpAdmin_handler.py
"""
PRP-Admin-Paket:
Frame-Struktur (nach bestehender PRP-Spec):
+--------+--------+--------+--------+--------+-----------+-------+----- ~ ----------------+--------+--------+
|  FLAG  |  FLAG  | OPTBYTE|   LEN (2B LE)   | ADMIN-FLAG|  SEQ  |        PAYLOAD         | CRC16  | CRC16  |
|  0x8D  |  0x81  |   27   |   LSB  MSB      |  (1 Byte) | (1B)  |    (var, opt. enc)     | low    | high   |
+--------+--------+--------+--------+--------+-----------+-------+----- ~ ----------------+--------+--------+

OPTBYTE (wie bei allen PRP-Steuerbefehlen):
    Bit 7 6 5 4 3 2 1 0
    +---+---+---+---+---+---+---+---+
    |F2 |F1 | 0   1   1   0   1   1 |   <-- 27 = 0x1B -> Bits 0-5 = 011011
    +---+---+---+---+---+---+---+---+
    Bit 7 = F2 (Compressed)
    Bit 6 = F1 (TX=1 = Request, TX=0 = Response)
    Bits 5-0 = 27 (0x1B)


PRP-ADMIN-FLAG-Byte (Byte 5):
Bit 7 6 5 4 3 2 1 0
    +---+---+---+---+---+---+---+---+
    |E  |R  |R  | Sub-OP-ID (0-31)  |
    +---+---+---+---+---+---+---+---+
    Bit 7 = E (Encrypted: Payload ab Byte 7 verschlüsselt)
    Bit 6 = N (NACK: Antwort ist eine Ablehnung/Fehler, Payload ggf. leer)
    Bit 5 = Reserved (für Zukunft: Multi-Part, Priority, etc.)
    Bit 4-0 = Sub-OP-ID (0-31 -> 32 Admin-Funktionen)

SEQ-Byte (Byte 6):
  - uint8, Modulo 256 (0-255)

PAYLOAD (ab Byte 7):
  - Variable Länge
  - Wenn E=1 -> verschlüsselt
  - Inhalt abhängig von Sub-OP-ID (z. B. binär, JSON, Text)


"""
import json
from datetime import datetime

from cfg.logger_config import PRP_ADMIN_LOG
from prp.prp_const import PRP_OPT_PRP_ADMIN, PRP_FNC_PRP_ADMIN

from .prpAdmin_decoder import PRPAdminDecoder
from .prpAdmin_processor import PRPAdminProcessor

logger = PRP_ADMIN_LOG


# Sub-OP-IDs (0-31)
ADMIN_SUB_OP = {
    'GET_CONFIG':       0,
    'SET_CONFIG':       1,
    'GET_USERDB':       2,
    'SET_USERDB':       3,
    'GET_STATS':        4,
    'CLEAR_STATS':      5,
    'GET_LOGS':         6,
    'CLEAR_LOGS':       7,
    'DISCONNECT_ALL':   8,
    'RESTART_POPT':     9,
    'REBOOT':           10,
    'SHUTDOWN':         11,
    'FILE_DOWNLOAD':    12,
    'FILE_CHUNK_REQ':   13,
    'SYS_INFO':         14,
    'PING':             15,
    'RUN_COMMAND':      16,
}

SUB_OP_NAME = {v: k for k, v in ADMIN_SUB_OP.items()}

# Timeout in Sekunden für ausstehende Admin-Requests (600s = 10min bei 1200 Baud)
ADMIN_PENDING_TIMEOUT = 3600


class PRPAdminHandler:
    def __init__(self, prp_root):
        self._prp_root              = prp_root
        self._init_client_call      = str(self._prp_root.to_call_str)

        self._prp_rights_manager    = prp_root.prp_rights

        # PRP-Admin Classes
        self._decoder   = PRPAdminDecoder()
        self._processor = PRPAdminProcessor(self)

        # Module
        self._modules = []
        self._module_map = {}
        self._register_modules()

        # Pending Requests (Client-Seite)
        self._pending_requests = {}
        self._cleanup_interval = 30  # seconds
        self._last_cleanup = datetime.now()

    def _register_modules(self):
        from .prp_admin_modules.prpAdminMod_config import AdminConfigModule
        from .prp_admin_modules.prpAdminMod_log import AdminLogModule
        from .prp_admin_modules.prpAdminMod_userdb import AdminUserDBModule
        from .prp_admin_modules.prpAdminMod_stats import AdminStatsModule
        from .prp_admin_modules.prpAdminMod_system import AdminSystemModule
        from .prp_admin_modules.prpAdminMod_files import AdminFileModule
        log_mod = AdminLogModule(self)
        sys_mod = AdminSystemModule(self)
        file_mod = AdminFileModule(self)
        config_mod = AdminConfigModule(self)
        userdb_mod = AdminUserDBModule(self)
        stats_mod = AdminStatsModule(self)
        self._modules = [
            config_mod,
            log_mod,
            userdb_mod,
            stats_mod,
            sys_mod,
            file_mod,
        ]
        self._module_map = {mod.get_sub_op_id(): mod for mod in self._modules}
        self._module_map[1] = config_mod  # SET_CONFIG
        self._module_map[3] = userdb_mod  # SET_USERDB
        self._module_map[5] = stats_mod   # CLEAR_STATS
        self._module_map[7] = log_mod     # CLEAR_LOGS
        self._module_map[9] = sys_mod     # RESTART_POPT
        self._module_map[10] = sys_mod    # REBOOT
        self._module_map[11] = sys_mod    # SHUTDOWN
        self._module_map[13] = file_mod   # FILE_CHUNK_REQ
        self._module_map[14] = sys_mod    # SYS_INFO
        self._module_map[15] = sys_mod    # PING
        self._module_map[16] = sys_mod    # RUN_COMMAND
        logger.info(f"PRP Admin: {len(self._module_map)} Sub-OPs registriert")

    @property
    def prp_root(self):
        return self._prp_root

    @property
    def uid(self):
        return str(self._prp_root.uid)

    @property
    def remote_key(self):
        return str(self._prp_root.to_call_str)

    @property
    def has_admin_access(self):
        if self._init_client_call != self._prp_root.to_call_str:
            logger.error(
                f"PRP Admin [{self.uid}]: Zugriff Verweigert! Client Call hat sich geaendert! {self._init_client_call} > {self._prp_root.to_call_str}")
            return False
        return self._prp_rights_manager.is_function_allowed(self._prp_root.to_call_str, PRP_FNC_PRP_ADMIN)

    def _cleanup_pending(self):
        now = datetime.now()
        if (now - self._last_cleanup).total_seconds() < self._cleanup_interval:
            return
        self._last_cleanup = now
        expired = [seq for seq, p in self._pending_requests.items()
                   if (now - p['ts']).total_seconds() > ADMIN_PENDING_TIMEOUT]
        for seq in expired:
            logger.warning(f"PRP Admin [{self.uid}]: Pending-Request Seq {seq} timeout")
            del self._pending_requests[seq]

    # ===================================================================
    # Oeffentliche API
    # ===================================================================
    def handle_admin_frame(self, payload: bytes, is_tx: bool, prio=True):
        """is_tx = True -> eingehender Request (Server), False -> Response (Client)"""
        self._cleanup_pending()
        try:
            decoded = self._decoder.decode_payload(payload)
        except ValueError:
            logger.warning(f"PRP-Admin [{self.uid}]: Ungueltiges Payload")
            return
        data    = decoded['data']
        seq     = decoded['seq']
        sub_op_id = decoded['sub_op_id']

        if decoded['encrypted']:
            # Es gibt (noch) keinen Crypto-Backend/Key-Austausch im PRP-Stack.
            # Statt mit AttributeError im RX-Task abzustuerzen, sauber ablehnen.
            logger.error(f"PRP-Admin [{self.uid}]: Verschuesselte Admin-Frames werden nicht unterstuetzt")
            if is_tx:
                self.send_nack(seq=seq, sub_op_id=sub_op_id)
            return

        if is_tx:
            if not self.has_admin_access:
                self.send_nack(seq=seq, sub_op_id=sub_op_id)
                return
            self._processor.process_request(self.remote_key, decoded['sub_op_id'], seq, data)
        else:
            self._handle_response(seq, sub_op_id, data, nack=decoded.get('nack', False))

    def handle_cli_input(self, payload):
        if not self.has_admin_access:
            logger.warning(f"PRP Admin [{self.uid}]: Zugriff verweigert (keine Admin-Rechte)")
            return ''
        try:
            import json
            msg = json.loads(payload) if isinstance(payload, (str, bytes)) else payload
            sub_op_name = msg.get('sub_op', '').upper()
            sub_op_id = ADMIN_SUB_OP.get(sub_op_name)
            if sub_op_id is None:
                return json.dumps({"status": "error", "reason": f"unbekannte Sub-OP: {sub_op_name}"})
            payload_bytes = json.dumps(msg.get('args', {})).encode('utf-8')
            ok = self.send_admin_request(sub_op_id, payload_bytes)
            return json.dumps({"status": "ok" if ok else "error"})
        except (json.JSONDecodeError, KeyError, TypeError, ValueError) as e:
            logger.error(f"PRP Admin CLI [{self.uid}]: Fehler: {e}")
            return ''

    # ===================================================================
    # Client: Admin-Request senden
    # ===================================================================
    def send_admin_request(self, sub_op_id, payload=b'', encrypted=False, callback=None):
        if sub_op_id not in self._module_map:
            logger.error(f"PRP Admin: Unbekannte Sub-OP {sub_op_id}")
            return False
        if encrypted:
            logger.error("PRP Admin: Verschuesselung wird nicht unterstuetzt (kein Crypto-Backend)")
            return False

        seq = self._processor.get_next_seq(self.uid)
        admin_flag = (0x80 if encrypted else 0x00) | (sub_op_id & 0x1F)

        full_payload = bytearray()
        full_payload.append(admin_flag)
        full_payload.append(seq)
        full_payload.extend(payload)

        success = self._send_admin_frame(request=True, data=bytes(full_payload))

        if success:
            self._pending_requests[seq] = {
                'op': sub_op_id,
                'ts': datetime.now(),
                'callback': callback or self._default_response_callback
            }

        return success

    # ===================================================================
    # Server: Sub-OP ausfuehren
    # ===================================================================
    def execute_sub_op(self, uid, sub_op_id, payload, request_seq=0):
        module = self._module_map.get(sub_op_id)
        if not module:
            logger.warning(f"PRP Admin [{uid}]: Unbekannte Sub-OP {sub_op_id}")
            self.send_nack(seq=request_seq, sub_op_id=sub_op_id)
            return

        if not self.has_admin_access:
            logger.warning(f"PRP Admin [{uid}]: Zugriff verweigert")
            self.send_nack(seq=request_seq, sub_op_id=sub_op_id)
            return

        try:
            module._response_sent = False
            module._request_seq = request_seq
            response = module.handle(payload)
            if not module._response_sent:
                self.send_response(response, sub_op_id=sub_op_id, seq=request_seq)
        except (TypeError, ValueError, OSError, AttributeError) as e:
            logger.error(f"PRP Admin [{uid}]: Sub-OP Fehler {sub_op_id}: {e}")
            self.send_nack(seq=request_seq, sub_op_id=sub_op_id)

    # ===================================================================
    # Client: Response empfangen
    # ===================================================================
    def _handle_response(self, seq, sub_op_id, payload, nack=False):
        pending = self._pending_requests.get(seq)
        if not pending:
            logger.debug(f"PRP Admin [{self.uid}]: Unerwartete Response Seq {seq}")
            return

        if nack:
            logger.warning(f"PRP Admin [{self.uid}]: NACK fuer Sub-OP {sub_op_id} (Seq {seq})")
            payload = json.dumps({
                "status": "error",
                "reason": SUB_OP_NAME.get(sub_op_id, "unknown") + ": NACK (Zugriff verweigert oder Fehler)",
                "nack": True,
            }).encode('utf-8')

        try:
            orig_op = pending['op']
            pending['callback'](orig_op, payload)
        except Exception as e:
            import traceback
            logger.error(f"PRP Admin [{self.uid}]: Callback-Fehler: {e}\n{traceback.format_exc()}")

        del self._pending_requests[seq]

    # ===================================================================
    # Response/NACK senden (Server)
    # ===================================================================
    def send_response(self, data=b'', encrypted=False, sub_op_id=0, seq=0):
        admin_flag = (0x80 if encrypted else 0x00) | (sub_op_id & 0x1F)
        full_payload = bytearray([admin_flag, seq]) + data
        self._send_admin_frame(request=False, data=bytes(full_payload))

    def send_nack(self, seq=0, sub_op_id=0):
        # admin_flag mit NACK-Bit (0x40) + original sub_op_id, seq=<request_seq>
        admin_flag = 0x40 | (sub_op_id & 0x1F)
        self._send_admin_frame(request=False, data=bytes([admin_flag, seq]))

    def _default_response_callback(self, sub_op_id, payload):
        op_name = SUB_OP_NAME.get(sub_op_id, "UNKNOWN_OP")
        logger.info(f"PRP Admin Response [{self.uid}]: {op_name} - {len(payload)} Bytes")

    # ===================================================================
    # Frame senden
    # ===================================================================
    def _send_admin_frame(self, request, data, prio=True):
        return self._prp_root.prp_tx_reliable(opt_id=PRP_OPT_PRP_ADMIN, tx_flag=request, data=data, prio=prio)
