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
    |E  |N  |V2 | Sub-OP-ID (0-31)  |
    +---+---+---+---+---+---+---+---+
    Bit 7 = S (Request: signiert, 4-Byte-HMAC am Ende, siehe prpAdmin_sig.py; früher E = Encrypted:
              Verschlüsselung ist im Amateurfunk unzulässig. Antworten: immer 0)
    Bit 6 = N (NACK: Antwort ist eine Ablehnung/Fehler, Payload ggf. leer)
    Bit 5 = V2 (Request: Client versteht v2-Antworten / Antwort: Payload ist v2, siehe prpAdmin_v2.py)
    Bit 4-0 = Sub-OP-ID (0-31 -> 32 Admin-Funktionen)

SEQ-Byte (Byte 6):
  - uint8, Modulo 256 (0-255)

PAYLOAD (ab Byte 7):
  - Variable Länge
  - Wenn S=1 -> die letzten 4 Byte sind das HMAC-Tag
  - Inhalt abhängig von Sub-OP-ID (z. B. binär, JSON, Text)


"""
import json
import logging
import threading
from collections import deque
from datetime import datetime

from cfg.log_helpers import log_throttled
from cfg.logger_config import PRP_ADMIN_LOG
from prp.prp_const import PRP_OPT_PRP_ADMIN, PRP_FNC_PRP_ADMIN
from core.security.remote_lock import is_remote_locked, refused as remote_lock_refused

from .prpAdmin_decoder import PRPAdminDecoder
from .prpAdmin_processor import PRPAdminProcessor
from .prpAdmin_sig import ADMIN_FLAG_SIG, SIG_MAX_FAILS, remote_supports_sig
from .prpAdmin_v2 import (ADMIN_FLAG_V2, PART_MIN, ST_ERROR, compact_json, result_to_body, encode_response,
                          parse_part, decode_body)

logger = PRP_ADMIN_LOG

# Antwort-Body (unkomprimiert): größer lohnt auf Funk nicht. 256 KB ≈ 40 KB komprimiert ≈ 10 min bei 600 Bd.
MAX_RESPONSE_BODY = 256 * 1024
ENCODE_INLINE_MAX = 4 * 1024       # bis hier im Port-Thread kodieren (wenige ms)


# Sub-OP-IDs (0-31): in admin_const since R62 (the admin window reads them there)
from .admin_const import ADMIN_SUB_OP, SUB_OP_CANCEL, SUB_OP_NAME  # noqa: E402

# Sub-OP-ID -> (Default-op, erlaubte ops)
# Die Sub-OP-ID im Admin-Flag ist maßgeblich (Lese-/Schreib-/Systemaktion). Das Feld
# 'op' im Payload ist optional und darf nur eine zur Sub-OP passende Variante wählen.
# So führt z.B. CLEAR_LOGS ohne 'op' kein GET aus und GET_LOGS mit op='clear' wird abgelehnt.
SUB_OP_OPS = {
    0:  ('get',            ('get', 'list', 'info')),    # GET_CONFIG
    1:  ('set',            ('set', 'reset',             # SET_CONFIG
                            'confirm', 'pending')),     # P3: access port change confirm / open ones
    2:  ('get',            ('get', 'list')),            # GET_USERDB
    3:  ('set',            ('set',)),                   # SET_USERDB
    4:  ('get',            ('get', 'list')),            # GET_STATS (list: nur die Calls)
    5:  ('clear',          ('clear',)),                 # CLEAR_STATS
    6:  ('get',            ('get', 'files', 'fetch')),  # GET_LOGS (files/fetch: log download, P4)
    7:  ('clear',          ('clear',)),                 # CLEAR_LOGS
    8:  ('disconnect_all', ('disconnect_all',)),        # DISCONNECT_ALL
    9:  ('restart',        ('restart',                  # RESTART_POPT
                            # P-11: managed external programs (core/ext_process), by name only
                            'extproc_start', 'extproc_stop', 'extproc_restart')),
    10: ('reboot',         ('reboot',)),                # REBOOT
    11: ('shutdown',       ('shutdown',)),              # SHUTDOWN
    12: ('info',           ('info', 'chunk', 'list')),  # FILE_DOWNLOAD (list: Dateibrowser)
    13: ('chunk',          ('chunk',)),                 # FILE_CHUNK_REQ
    14: ('sysinfo',        ('sysinfo', 'extproc_list')),  # SYS_INFO (extproc_list: login only, P-11)
    15: ('ping',           ('ping',)),                  # PING
    16: ('run',            ('run',)),                   # RUN_COMMAND
    17: ('cancel',         ('cancel',)),                # CANCEL
    18: ('poll',           ('open', 'line', 'intr', 'close', 'poll')),  # SHELL (PRIO 104)
}

# R17b P3-M1: allowed WITHOUT PRP login only these (sub-op, op) pairs - reading only, no state
# change. Everything else (also every new sub-op/op) needs a login on this connection, whatever the
# rights level says (no_login levels included). The modules keep their own checks as a second line.
NO_LOGIN_OPS = frozenset({
    (0, 'get'), (0, 'list'), (0, 'info'),       # GET_CONFIG (secrets masked)
    (4, 'get'), (4, 'list'),                    # GET_STATS
    # not GET_USERDB / GET_LOGS: data of third parties (calls, locations, partly IPs), decision
    # DEV-Koordination on SECURITY>PRP-3 KANN 2: only after login
    (14, 'sysinfo'),                            # SYS_INFO
    (15, 'ping'),                               # PING
})


def needs_login(sub_op_id: int, op: str) -> bool:
    return (sub_op_id, op) not in NO_LOGIN_OPS


# Max. Wartezeit (s), bis eine verzögerte Aktion (Restart/Reboot/Shutdown) auch ohne
# bestätigte Antwort ausgeführt wird. Bei 1200 Bd + Halbduplex großzügig bemessen.
ADMIN_DEFERRED_ACTION_TIMEOUT = 300

# Timeout in Sekunden für ausstehende Admin-Requests (600s = 10min bei 1200 Baud)
ADMIN_PENDING_TIMEOUT = 3600

# PRP-Header (7) + ADMIN-FLAG + SEQ: Overhead eines Admin-Frames auf dem Band
ADMIN_WIRE_OVERHEAD = 9


def escape_reserve(window: int) -> int:
    """ Bytes kept free in a part for the PRP escaping (0x8D/0x8F are doubled, spec 2.1): compressed or binary
    data has about 1 in 128 such bytes. Without it ~94 % of the parts were 1-10 bytes too long for one L2 window
    and every part cost an extra I frame with its own RR round trip (R42 bug hunt, pair test at PacLen 160 x 3) """
    return int(window) // 64 + 8


class AdminV2Result:
    """ Client: fertig zusammengesetzte v2-Antwort (statt JSON-Bytes) an den Callback """
    __slots__ = ('result', 'hash', 'wire')

    def __init__(self, result: dict, body_hash=None, wire=0):
        self.result = result
        self.hash   = body_hash
        self.wire   = wire

    def __len__(self):
        return self.wire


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

        # Verzögerte Aktionen (Server-Seite), z.B. Restart nach gesendeter Antwort
        self._deferred_actions = []
        self._deferred_lock    = threading.Lock()   # O17: Planen auch aus Hilfsthreads

        # v2 (Server): Requests, die v2 verstehen: seq -> {'h': Hash des Clients oder None}
        self._v2_req = {}
        self._req_signed = False      # laufende Anfrage signiert (N41)
        # v2 (Server): Antworten in Teilen, werden einzeln über die Stream-Queue gesendet
        self._out_parts = deque()            # [seq, sub_op_id, [teil, ...]]
        self._out_lock = threading.Lock()
        self._encoding = set()               # Seqs, deren Antwort gerade im Hintergrund komprimiert wird
        self._requeue_set = False

        self._shell = None                   # PRIO 104: ShellServer, made on the first SHELL request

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
        from .prp_admin_modules.prpAdminMod_shell import AdminShellModule
        log_mod = AdminLogModule(self)
        sys_mod = AdminSystemModule(self)
        file_mod = AdminFileModule(self)
        config_mod = AdminConfigModule(self)
        userdb_mod = AdminUserDBModule(self)
        stats_mod = AdminStatsModule(self)
        shell_mod = AdminShellModule(self)
        self._modules = [
            config_mod,
            log_mod,
            userdb_mod,
            stats_mod,
            sys_mod,
            file_mod,
            shell_mod,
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
        logger.debug('PRP Admin: %d sub-ops registered', len(self._module_map))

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
    def remote_logged_in(self) -> bool:
        """ Server: die Gegenstation hat sich auf dieser Verbindung angemeldet (Challenge/Response) und der
        Login gilt noch (P5/P6, SECURITY>PRP-51: über prp_auth.login_valid, nie login_ok direkt). """
        auth = getattr(self._prp_root, 'prp_auth', None)
        try:
            return auth is not None and auth.login_valid() is True
        except Exception as ex:     # B-0318 fail-closed: not logged in
            log_throttled(logger, logging.WARNING, ('prp_admin_login', self.uid),
                          f"PRP Admin [{self.uid}]: login check failed, not logged in: {ex!r}")
            return False

    @property
    def has_admin_access(self):
        if is_remote_locked():              # remote lock (KOORDINATION>SECURITY-43 point 5): no PRP-Admin at all
            remote_lock_refused('PRP-Admin', self._prp_root.to_call_str)
            return False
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
        expired = [seq for seq, p in list(self._pending_requests.items())
                   if (now - p['ts']).total_seconds() > ADMIN_PENDING_TIMEOUT]
        for seq in expired:
            logger.warning(f"PRP Admin [{self.uid}]: Pending-Request Seq {seq} timeout")
            self._pending_requests.pop(seq, None)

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
        if is_tx and not self._check_signature(decoded, payload):
            return
        data    = decoded['data']
        seq     = decoded['seq']
        sub_op_id = decoded['sub_op_id']

        if is_tx:
            if decoded.get('v2'):
                self._v2_req[seq] = {'h': None}
            else:
                self._v2_req.pop(seq, None)
            if not self.has_admin_access:
                self.send_nack(seq=seq, sub_op_id=sub_op_id)
                self._processor.consume(self.remote_key, seq)   # Seq verbraucht, sonst blockiert die Folge
                return
            # Signiert? (N41: RUN_COMMAND nur signiert) - process_request ruft execute_sub_op synchron auf
            self._req_signed = bool(decoded.get('signed'))
            try:
                self._processor.process_request(self.remote_key, decoded['sub_op_id'], seq, data)
            finally:
                self._req_signed = False
        else:
            self._handle_response(seq, sub_op_id, data, nack=decoded.get('nack', False), v2=decoded.get('v2', False))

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
    def send_admin_request(self, sub_op_id, payload=b'', callback=None):
        return self.send_admin_request_seq(sub_op_id, payload, callback) is not None

    def send_admin_request_seq(self, sub_op_id, payload=b'', callback=None, v2=False):
        """
        Wie send_admin_request, gibt aber die Seq (oder None) zurück - für Aufträge/Abbruch.
        v2=True: Bit V2 setzen, der Server darf schlank (v2) antworten. Ältere Server ignorieren das Bit.
        """
        if sub_op_id not in self._module_map:
            logger.error(f"PRP Admin: Unbekannte Sub-OP {sub_op_id}")
            return None
        seq = self._processor.get_next_seq(self.uid)
        admin_flag = (ADMIN_FLAG_V2 if v2 else 0x00) | (sub_op_id & 0x1F)

        full_payload = bytearray()
        full_payload.append(admin_flag)
        full_payload.append(seq)
        full_payload.extend(payload)

        # Erst eintragen, dann senden: die Antwort kann (lokal/AXIP) sehr schnell kommen
        self._pending_requests[seq] = {
            'op': sub_op_id,
            'ts': datetime.now(),
            'callback': callback or self._default_response_callback
        }
        if not self._send_admin_frame(request=True, data=bytes(full_payload)):
            self._pending_requests.pop(seq, None)
            return None
        return seq

    def cancel_request(self, seq, remote=False):
        """
        Client: Antwort auf diesen Request verwerfen.
        remote=True: zusätzlich CANCEL an die Gegenstation (nur v2-Server; ältere antworten mit NACK,
        das ohne offenen Request verworfen wird). Der Server sendet keine weiteren Teile mehr.
        """
        found = self._pending_requests.pop(seq, None) is not None
        if remote:
            cseq = self._processor.get_next_seq(self.uid)
            data = bytes([ADMIN_FLAG_V2 | SUB_OP_CANCEL, cseq]) + compact_json({'s': seq})
            self._send_admin_frame(request=True, data=data)
        return found

    def part_progress(self, seq):
        """ Client: (empfangene Bytes, geschätzte Gesamtbytes) einer Antwort in Teilen, sonst None """
        pending = self._pending_requests.get(seq)
        if not pending or not pending.get('total'):
            return None
        return pending['rx_bytes'], pending['part_len'] * pending['total']

    # ===================================================================
    # Server: Sub-OP ausfuehren
    # ===================================================================
    def execute_sub_op(self, uid, sub_op_id, payload, request_seq=0, signed=None):
        """ signed: Anfrage war signiert (None = laut laufendem handle_admin_frame) """
        if signed is None:
            signed = self._req_signed
        if sub_op_id == SUB_OP_CANCEL:
            self._v2_req.pop(request_seq, None)
            self._handle_cancel(uid, payload)
            return
        module = self._module_map.get(sub_op_id)
        if not module:
            logger.warning(f"PRP Admin [{uid}]: Unbekannte Sub-OP {sub_op_id}")
            self.send_nack(seq=request_seq, sub_op_id=sub_op_id)
            return

        if not self.has_admin_access:
            logger.warning(f"PRP Admin [{uid}]: Zugriff verweigert")
            self.send_nack(seq=request_seq, sub_op_id=sub_op_id)
            return

        payload = self._normalize_request(uid, sub_op_id, payload, request_seq)
        if payload is None:
            return
        op = json.loads(payload.decode('utf-8')).get('op')
        if needs_login(sub_op_id, op) and not self.remote_logged_in:
            logger.warning(f"PRP Admin [{uid}]: {SUB_OP_NAME.get(sub_op_id, sub_op_id)} '{op}' "
                           f"refused: login required")
            self._report_denied(sub_op_id)
            self.send_response(json.dumps({"status": "error", "reason": "login required"},
                                          separators=(',', ':')).encode('utf-8'),
                               sub_op_id=sub_op_id, seq=request_seq)
            return

        try:
            module._response_sent = False
            module._request_seq   = request_seq
            module._sub_op_id     = sub_op_id
            module._v2            = request_seq in self._v2_req
            module._signed        = bool(signed)
            response = module.handle(payload)
            if not module._response_sent:
                self.send_response(response or b'', sub_op_id=sub_op_id, seq=request_seq)
        except (TypeError, ValueError, OSError, AttributeError) as e:
            logger.error(f"PRP Admin [{uid}]: Sub-OP Fehler {sub_op_id}: {e}")
            self.send_nack(seq=request_seq, sub_op_id=sub_op_id)

    def _report_denied(self, sub_op_id):
        """ SECURITY>PRP-3 KANN 1: refused for missing login -> security event (rule cmd_probe counts it,
        the sysop sees probing in the security window). Never blocks, never raises. """
        try:
            from core.security import report_conn
            conn = getattr(self._prp_root, 'connection', None) or self._prp_root
            report_conn(conn, 'prp', 'cmd_denied', cmd=SUB_OP_NAME.get(sub_op_id, str(sub_op_id)))
        except Exception as ex:      # the security layer must never break the admin protocol
            # SECURITY>PRP-13 (3): visible, else cmd_probe silently stops counting
            log_throttled(logger, logging.WARNING, ('prp_report_denied', type(ex).__name__),
                          f"PRP Admin: security report cmd_denied failed ({type(ex).__name__})")

    def _normalize_request(self, uid, sub_op_id, payload, request_seq):
        """
        Setzt/prüft das 'op'-Feld anhand der Sub-OP-ID (B7).
        :return: JSON-Payload (bytes) mit passendem 'op' oder None (Antwort bereits gesendet)
        """
        default_op, allowed_ops = SUB_OP_OPS.get(sub_op_id, (None, ()))
        try:
            req = json.loads(payload.decode('utf-8')) if payload else {}
        except (UnicodeDecodeError, json.JSONDecodeError):
            logger.warning(f"PRP Admin [{uid}]: Sub-OP {sub_op_id}: Payload ist kein JSON")
            self.send_nack(seq=request_seq, sub_op_id=sub_op_id)
            return None
        if not isinstance(req, dict):
            self.send_nack(seq=request_seq, sub_op_id=sub_op_id)
            return None
        h = req.pop('h', None)
        if request_seq in self._v2_req and isinstance(h, int):
            self._v2_req[request_seq]['h'] = h
        op = req.get('op') or default_op
        if op not in allowed_ops:
            logger.warning(f"PRP Admin [{uid}]: op '{op}' passt nicht zu Sub-OP "
                           f"{SUB_OP_NAME.get(sub_op_id, sub_op_id)}")
            self.send_response(
                json.dumps({"status": "error",
                            "reason": f"op '{op}' not allowed for {SUB_OP_NAME.get(sub_op_id, sub_op_id)}"},
                           separators=(',', ':')).encode('utf-8'),
                sub_op_id=sub_op_id, seq=request_seq)
            return None
        req['op'] = op
        return json.dumps(req).encode('utf-8')

    def _handle_cancel(self, uid, payload):
        """ Server: CANCEL {"s": seq} - noch nicht gesendete Teile dieser Antwort verwerfen """
        try:
            target = int(json.loads(payload.decode('utf-8')).get('s'))
        except (UnicodeDecodeError, json.JSONDecodeError, AttributeError, TypeError, ValueError):
            logger.warning(f"PRP Admin [{uid}]: CANCEL ohne gültige Seq")
            return
        with self._out_lock:
            before = len(self._out_parts)
            self._out_parts = deque(e for e in self._out_parts if e[0] != target)
            dropped = before - len(self._out_parts)
            if target in self._encoding:
                self._encoding.discard(target)
                dropped += 1
        logger.info(f"PRP Admin [{uid}]: CANCEL Seq {target} ({'abgebrochen' if dropped else 'nichts offen'})")

    def abort_responses(self):
        """ Server: Logout/Disconnect - offene Teilantworten verwerfen """
        with self._out_lock:
            self._out_parts.clear()
            self._encoding.clear()
        self._v2_req.clear()

    @property
    def sending_parts(self):
        return bool(self._out_parts or self._encoding)

    # ===================================================================
    # Server: verzögerte Aktionen (B4)
    # ===================================================================
    def schedule_after_tx(self, name: str, action, timeout=ADMIN_DEFERRED_ACTION_TIMEOUT):
        """
        Führt action() aus, sobald die zuvor gesendete Antwort komplett raus *und* von der
        Gegenstelle bestätigt ist (PRP-TX-Buffer leer, L2 ohne unbestätigte I-Frames),
        spätestens aber nach timeout Sekunden. Kein sleep im Port-Thread.
        """
        with self._deferred_lock:
            self._deferred_actions.append({'name': name, 'action': action,
                                           'deadline': datetime.now().timestamp() + timeout})
        logger.info(f"PRP Admin [{self.uid}]: {name} geplant (nach TX, max. {timeout}s)")

    def drop_deferred(self, reason: str) -> int:
        """ Server, link end (PRPRemote.close): the actions still waiting for their answer to get through are
        not done - the admin did not get the 'ok' confirmed, so a later restart/shutdown would come as a surprise (and
        a handler tasked on after the link end would fire it at the deadline). Each one is logged, never silent.
        Never raises. -> number dropped """
        with self._deferred_lock:
            dropped, self._deferred_actions = self._deferred_actions, []
        for a in dropped:
            logger.warning(f"PRP Admin [{self.uid}]: {a['name']} not done: {reason} before the answer got through")
        return len(dropped)

    def _deferred_refusal(self) -> str:
        """ P9: a deferred action (restart, reboot, shutdown: all need admin and login) runs only if the lock,
        the admin right and the login still allow it when it is due. '' = allowed. Error -> refused (B-0318). """
        try:
            if not self.has_admin_access:
                return 'remote lock or admin right gone since the request'
            if not self.remote_logged_in:
                return 'login ended since the request'
        except Exception as ex:     # fail-closed: not done
            log_throttled(logger, logging.ERROR, ('prp_admin_deferred_check', self.uid),
                          f"PRP Admin [{self.uid}]: check before a deferred action failed: {ex!r}")
            return 'check failed'
        return ''

    def _is_tx_done(self):
        if self._prp_root.is_tx_buffer():
            return False
        conn = self._prp_root.connection
        if conn is None:
            return True
        # ax25Connection.is_tx_buff_empty ist eine Property (Methode bei anderen Verbindungstypen)
        empty = getattr(conn, 'is_tx_buff_empty', True)
        if callable(empty):
            try:
                empty = empty()
            except (AttributeError, TypeError):
                return True
        return bool(empty)

    def task(self):
        """ Called fm PRPremote.tasker() """
        self._feed_parts()
        self._shell_task()
        if not self._deferred_actions:
            return
        now = datetime.now().timestamp()
        tx_done = self._is_tx_done()
        with self._deferred_lock:
            due = [a for a in self._deferred_actions if tx_done or now >= a['deadline']]
            if not due:
                return
            self._deferred_actions = [a for a in self._deferred_actions if a not in due]
        for a in due:
            refusal = self._deferred_refusal()
            if refusal:
                # P9 (R43): lock, rights or login changed while the answer was on its way - not done
                logger.warning(f"PRP Admin [{self.uid}]: {a['name']} not done: {refusal}")
                continue
            logger.warning(f"PRP Admin [{self.uid}]: Führe {a['name']} aus "
                           f"({'TX fertig' if tx_done else 'Timeout'})")
            try:
                a['action']()
            except (OSError, ValueError, TypeError) as e:
                logger.error(f"PRP Admin [{self.uid}]: {a['name']} fehlgeschlagen: {e}")

    # == PRIO 77 shell (server side; created on the first SHELL request)
    @property
    def shell_server(self):
        if self._shell is None:
            from prp.prp_shell.server import ShellServer
            self._shell = ShellServer(self)
        return self._shell

    def shell_limits(self):
        """ B1 follow-up (R73): the limits of a running shell (idle, session length, switched off, logout, revoked,
        D.10) also while the PRP tasker of the connection stands (link, transfer, forward, pipe) - called from
        PRPremote.recheck_rights. It sends nothing itself; an end message waits in the PRP queue. Never raises. """
        self._shell_task()

    def _shell_task(self):
        if self._shell is None:
            return
        try:
            self._shell.task()
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('prp_shell_task_h', type(ex).__name__),
                          f"PRP Admin [{self.uid}]: shell check failed ({type(ex).__name__}), shell ends")
            self.close_shell('error')

    def close_shell(self, reason='close'):
        """ end a running shell of this connection (logout, link gone); never raises """
        if self._shell is None:
            return
        try:
            if reason == 'logout':
                self._shell.logout()
            else:
                self._shell.close(reason)
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('prp_shell_close_h', type(ex).__name__),
                          f"PRP Admin [{self.uid}]: closing the shell failed ({type(ex).__name__})")

    def _feed_parts(self):
        """
        Server: nächsten Teil einer großen v2-Antwort einreihen, sobald kein Admin-Frame mehr im
        TX-Puffer liegt. Teile laufen über die Stream-Queue: die normale CLI geht vor, ein
        angefangener Teil wird bei Vorrang abgebrochen und neu eingereiht (nie verworfen).
        """
        if not self._out_parts:
            return
        if not self._requeue_set:
            try:
                self._prp_root.prp_tx_buffer.requeue_opt_ids.add(PRP_OPT_PRP_ADMIN)
            except AttributeError:
                pass
            self._requeue_set = True
        if self._prp_root.is_prp_opt_id_in_tx_buff(PRP_OPT_PRP_ADMIN):
            return
        with self._out_lock:
            if not self._out_parts:
                return
            entry = self._out_parts[0]
            seq, sub_op_id, parts = entry
            part = parts.pop(0)
            if not parts:
                self._out_parts.popleft()
        flag = ADMIN_FLAG_V2 | (sub_op_id & 0x1F)
        self._send_admin_frame(request=False, data=bytes([flag, seq]) + part, prio=False)

    def _part_size(self):
        try:
            budget = int(self._prp_root.get_stream_frame_budget())
        except (AttributeError, TypeError, ValueError):
            budget = 256
        return max(PART_MIN, budget - ADMIN_WIRE_OVERHEAD - escape_reserve(budget))

    # ===================================================================
    # Client: Response empfangen
    # ===================================================================
    def _handle_response(self, seq, sub_op_id, payload, nack=False, v2=False):
        if v2 and not nack:
            self._handle_v2_response(seq, sub_op_id, payload)
            return
        pending = self._pending_requests.pop(seq, None)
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

        self._run_callback(pending, payload)

    def _run_callback(self, pending, payload):
        try:
            orig_op = pending['op']
            pending['callback'](orig_op, payload)
        except Exception as e:
            import traceback
            logger.error(f"PRP Admin [{self.uid}]: Callback-Fehler: {e}\n{traceback.format_exc()}")

    def _handle_v2_response(self, seq, sub_op_id, payload):
        """ Client: v2-Antwort bzw. Teil davon """
        pending = self._pending_requests.get(seq)
        if not pending:
            logger.debug(f"PRP Admin [{self.uid}]: Unerwartete v2-Response Seq {seq}")
            return
        wire = len(payload) + ADMIN_WIRE_OVERHEAD
        try:
            part = parse_part(payload)
        except ValueError as e:
            self._pending_requests.pop(seq, None)
            self._run_callback(pending, AdminV2Result({'status': 'error', 'reason': str(e)}, wire=wire))
            return
        if part['multi']:
            parts = pending.setdefault('parts', [])
            if part['idx'] != len(parts) or (parts and part['total'] != pending['total']):
                self._pending_requests.pop(seq, None)
                logger.warning(f"PRP Admin [{self.uid}]: Teil {part['idx']}/{part['total']} unerwartet (Seq {seq})")
                self._run_callback(pending, AdminV2Result(
                    {'status': 'error', 'reason': 'response part missing'}, wire=pending.get('rx_bytes', 0)))
                return
            if not parts:
                pending['total'] = part['total']
                pending['part_len'] = wire
                pending['rx_bytes'] = 0
            parts.append(part['data'])
            pending['rx_bytes'] += wire
            pending['ts'] = datetime.now()
            if len(parts) < part['total']:
                return
            data, wire = b''.join(parts), pending['rx_bytes']
        else:
            data = part['data']
        self._pending_requests.pop(seq, None)
        try:
            result, body_hash = decode_body(part['status'], part['z'], data)
        except (ValueError, IndexError, UnicodeDecodeError) as e:
            result, body_hash = {'status': 'error', 'reason': f'invalid v2 response: {e}'}, None
        self._run_callback(pending, AdminV2Result(result, body_hash, wire))

    # ===================================================================
    # Response/NACK senden (Server)
    # ===================================================================
    def send_response(self, data=b'', sub_op_id=0, seq=0):
        """
        Server: Antwort senden. data = JSON-Bytes (v1-Form mit "status") oder (dict, raw_bytes).
        Versteht der Client v2, geht sie schlank raus (Status-Byte, Hash, ggf. in Teilen), sonst
        als kompaktes JSON.
        """
        v2 = self._v2_req.pop(seq, None)
        result, raw = self._split_response(data)
        if v2 is None:
            if result is not None:
                if raw:
                    logger.error(f"PRP Admin [{self.uid}]: Binärantwort für v1-Client verworfen (Sub-OP {sub_op_id})")
                    result = {'status': 'error', 'reason': 'binary response needs v2'}
                data = compact_json(result)
            admin_flag = sub_op_id & 0x1F
            self._send_admin_frame(request=False, data=bytes([admin_flag, seq]) + bytes(data))
            return
        if result is None:
            status, body = ST_ERROR, b'invalid response'
        else:
            status, body = result_to_body(result, raw)
        if status != ST_ERROR and len(body) > MAX_RESPONSE_BODY:
            # Würde auf 1200 Bd Stunden dauern (und die Kompression den Rechner minutenlang beschäftigen)
            logger.warning(f"PRP Admin [{self.uid}]: Antwort Seq {seq} zu groß ({len(body)} B) - abgelehnt")
            status, body = ST_ERROR, (f'response too big ({len(body) // 1024} KB, max '
                                      f'{MAX_RESPONSE_BODY // 1024} KB): request a smaller part').encode('utf-8')
        part_size, client_hash = self._part_size(), v2.get('h')
        if len(body) <= ENCODE_INLINE_MAX:
            self._queue_response(seq, sub_op_id, encode_response(status, body, part_size, client_hash=client_hash))
            return
        # Kompression (reines Python) dauert bei großen Antworten Sekunden: nicht im Port-Thread
        with self._out_lock:
            self._encoding.add(seq)

        def _worker():
            try:
                parts = encode_response(status, body, part_size, client_hash=client_hash)
            except Exception as e:      # noqa: BLE001 - Thread darf nicht still sterben
                logger.exception(f"PRP Admin [{self.uid}]: Antwort Seq {seq} nicht kodierbar: {e}")
                parts = [bytes([ST_ERROR]) + b'encode failed']
            flag = ADMIN_FLAG_V2 | (sub_op_id & 0x1F)
            with self._out_lock:
                if seq not in self._encoding:
                    return              # inzwischen CANCEL/Logout/Disconnect
                if len(parts) > 1:
                    # In einem Schritt von 'kodiert' nach 'sendet': sonst war sending_parts kurz False
                    # (Lücke zwischen discard und append), und wer darauf wartet, hielt alles für fertig
                    self._out_parts.append([seq, sub_op_id, parts])
                self._encoding.discard(seq)
            if len(parts) > 1:
                logger.info(f"PRP Admin [{self.uid}]: Antwort Seq {seq} in {len(parts)} Teilen")
            else:
                self._send_admin_frame(request=False, data=bytes([flag, seq]) + parts[0])
        threading.Thread(target=_worker, name=f'prp_admin_enc_{seq}', daemon=True).start()

    def _queue_response(self, seq, sub_op_id, parts):
        flag = ADMIN_FLAG_V2 | (sub_op_id & 0x1F)
        if len(parts) == 1:
            self._send_admin_frame(request=False, data=bytes([flag, seq]) + parts[0])
            return
        logger.info(f"PRP Admin [{self.uid}]: Antwort Seq {seq} in {len(parts)} Teilen")
        with self._out_lock:
            self._out_parts.append([seq, sub_op_id, parts])

    @staticmethod
    def _split_response(data):
        """ -> (dict oder None, raw) aus Modul-Rückgabe """
        if isinstance(data, tuple):
            result, raw = data
            return dict(result), bytes(raw or b'')
        if isinstance(data, dict):
            return dict(data), b''
        if not data:
            return {'status': 'ok'}, b''
        try:
            result = json.loads(bytes(data).decode('utf-8'))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None, b''
        return (result, b'') if isinstance(result, dict) else (None, b'')

    def send_nack(self, seq=0, sub_op_id=0):
        # admin_flag mit NACK-Bit (0x40) + original sub_op_id, seq=<request_seq>
        self._v2_req.pop(seq, None)
        admin_flag = 0x40 | (sub_op_id & 0x1F)
        self._send_admin_frame(request=False, data=bytes([admin_flag, seq]))

    def _default_response_callback(self, sub_op_id, payload):
        op_name = SUB_OP_NAME.get(sub_op_id, "UNKNOWN_OP")
        logger.info(f"PRP Admin Response [{self.uid}]: {op_name} - {len(payload or b'')} Bytes")

    # ===================================================================
    # Frame senden
    # ===================================================================
    def _send_admin_frame(self, request, data, prio=True):
        if request:
            signer = self._signer
            if signer is not None and signer.can_sign and self._remote_signs:
                data = signer.sign(bytes(data))
        return self._prp_root.prp_tx_reliable(opt_id=PRP_OPT_PRP_ADMIN, tx_flag=request, data=data, prio=prio)

    # ===================================================================
    # Signatur (Phase 6, S2/S3)
    # ===================================================================
    @property
    def _signer(self):
        return getattr(getattr(self._prp_root, 'prp_auth', None), 'admin_sig', None)

    @property
    def _remote_signs(self):
        """ Gegenstation kennt signierte Anfragen (Version aus dem Handshake) """
        sm = getattr(self._prp_root, 'prp_state_manager', None)
        if sm is None:
            return False
        try:
            return remote_supports_sig(sm.get_remote('stat_identy'))
        except (AttributeError, KeyError):
            return False

    def _check_signature(self, decoded, payload) -> bool:
        """
        Server: signierte Anfrage prüfen (Tag abtrennen), unsignierte nur von Stationen akzeptieren,
        die noch nicht signieren können. False: abgelehnt (NACK ist raus).
        """
        signer = self._signer
        if not decoded['signed']:
            # Nur angemeldete Gegenstationen haben einen Schlüssel und müssen signieren. Ohne Login
            # (Rechtestufe mit no_login) bleibt es wie vor der Signatur: Rechte entscheiden allein.
            # L16: the requirement is sticky (fixed at login / after the first signed request); a later
            # claimed older version (handshake text) no longer lowers it
            if signer is not None and signer.has_rx_key and (signer.rx_sig_required or self._remote_signs):
                logger.warning(f"PRP-Admin [{self.uid}]: Unsignierte Anfrage von signierfähiger Station abgelehnt")
                self.send_nack(seq=decoded['seq'], sub_op_id=decoded['sub_op_id'])
                self._processor.consume(self.remote_key, decoded['seq'])   # Seq verbraucht, sonst blockiert die Folge
                return False
            return True
        data = signer.verify(payload) if signer is not None else None
        if data is None:
            logger.warning(f"PRP-Admin [{self.uid}]: Signatur falsch (Sub-OP {decoded['sub_op_id']}, "
                           f"Seq {decoded['seq']})")
            self.send_nack(seq=decoded['seq'], sub_op_id=decoded['sub_op_id'])
            self._processor.consume(self.remote_key, decoded['seq'])   # Seq verbraucht, sonst blockiert die Folge
            if signer is not None and signer.fails >= SIG_MAX_FAILS:
                auth = getattr(self._prp_root, 'prp_auth', None)
                if auth is not None:
                    auth.revoke_admin_login()
            return False
        decoded['data'] = data[2:]
        decoded['signed'] = bool(data[0] & ADMIN_FLAG_SIG)
        return True
