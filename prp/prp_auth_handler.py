# prp/prp_auth_handler.py
import hashlib
import hmac
import os
import threading
import time
import weakref

from prp.prp_admin.prpAdmin_sig import AdminSigner, derive_key, remote_supports_sig
from cfg.logger_config import logger
from core.security import report_conn
from prp.prp_const import (
    PRP_OPT_LOGIN_REQ,
    PRP_OPT_LOGIN_RESP,
    PRP_OPT_LOGOUT,
    PRP_ACK,
    PRP_NACK,
)


# L1 (DEV-Rechte BESTAND_RECHTE.md): login reflection. Both directions use the same password and the
# response is SHA256(SHA256(pw) + nonce). An impostor sent our own challenge back to us as its challenge
# (while we logged in there, e.g. auto login), took our answer and returned it as its response -> login_ok
# without the password; also across two connections. Without a format change: every challenge we issue
# is registered for the whole PoPT instance, and our client never answers a challenge we issued.
# (Binding the role into the hash input changes the login format: comes with the v2 login, N43 f.)
NONCE_TTL_S  = 600
NONCE_MAX    = 1024


class _NonceRegistry:
    """ challenges this PoPT instance issued as server (all PRP connections), until verified/expired """
    def __init__(self):
        self._lock   = threading.Lock()
        self._issued = {}          # nonce -> expiry (monotonic)

    def _purge(self, now):
        for n in [n for n, exp in self._issued.items() if exp <= now]:
            del self._issued[n]
        while len(self._issued) > NONCE_MAX:
            del self._issued[next(iter(self._issued))]

    def issue(self, nonce: bytes):
        now = time.monotonic()
        with self._lock:
            self._purge(now)
            self._issued[bytes(nonce)] = now + NONCE_TTL_S

    def is_ours(self, nonce: bytes) -> bool:
        now = time.monotonic()
        with self._lock:
            self._purge(now)
            return bytes(nonce) in self._issued

    def done(self, nonce):
        # verified (or failed): stays a while as 'ours', so a late reflection is still refused
        if nonce is None:
            return
        with self._lock:
            if bytes(nonce) in self._issued:
                self._issued[bytes(nonce)] = time.monotonic() + NONCE_TTL_S


# L25: failed logins per base call (all SSIDs, all connections of this PoPT instance).
# FAIL_MAX wrong answers within FAIL_WINDOW_S -> no login for LOCK_S (values of the N43 f design).
FAIL_MAX      = 5
FAIL_WINDOW_S = 600
LOCK_S        = 1800


class _LoginFails:
    def __init__(self):
        self._lock  = threading.Lock()
        self._fails = {}           # base call -> [fail times]
        self._until = {}           # base call -> end of lockout (monotonic)

    @staticmethod
    def _base(call):
        return str(call).upper().split('-')[0]

    def locked_for(self, call) -> float:
        """ seconds left of a lockout, 0 = not locked """
        now = time.monotonic()
        with self._lock:
            left = self._until.get(self._base(call), 0) - now
            if left <= 0:
                self._until.pop(self._base(call), None)
                return 0.0
            return left

    def failed(self, call) -> bool:
        """ -> True if this failure starts a lockout """
        now, base = time.monotonic(), self._base(call)
        with self._lock:
            times = [t for t in self._fails.get(base, []) if now - t < FAIL_WINDOW_S] + [now]
            if len(times) >= FAIL_MAX:
                self._fails.pop(base, None)
                self._until[base] = now + LOCK_S
                return True
            self._fails[base] = times
            if len(self._fails) > NONCE_MAX:
                del self._fails[next(iter(self._fails))]
            return False

    def succeeded(self, call):
        with self._lock:
            self._fails.pop(self._base(call), None)


_INSTANCES = weakref.WeakKeyDictionary()      # PoPT core (port_handler) -> (_NonceRegistry, _LoginFails)
_REG_LOCK  = threading.Lock()


def _instance_state(prp_root):
    """ one nonce registry and fail counter per PoPT instance (all its PRP connections);
    without a core (tests): one per handler """
    core = getattr(prp_root, 'port_handler', None)
    if core is None:
        return _NonceRegistry(), _LoginFails()
    with _REG_LOCK:
        try:
            state = _INSTANCES.get(core)
            if state is None:
                state = _INSTANCES[core] = (_NonceRegistry(), _LoginFails())
            return state
        except TypeError:          # not weak-referenceable / not hashable
            return _NonceRegistry(), _LoginFails()


class PRPAuthHandler:
    """
    Verantwortlich für Authentifizierung (Login/Logout)
    - Challenge-Response mit SHA256(password + nonce)
    - Pending-ACK für login_ok State
    - OPT 23/24: Login
    - OPT 25: Logout
    """

    def __init__(self, prp_root):
        self._prp_root      = prp_root
        self._state_manager = prp_root.prp_state_manager

        # Call speichern zum Abgleich
        self._call          = str(prp_root.to_call_str)

        # Temporäre Auth-Daten - L1: getrennt je Rolle (vorher ein gemeinsamer Nonce)
        self._srv_nonce     = None         # Server: gesendete Challenge
        self._cli_nonce     = None         # Client: empfangene Challenge
        self._nonces, self._fails = _instance_state(prp_root)
        self._password_hash = None         # Client-seitig: hash(password)
        self._pending_key   = None         # Client: Signaturschlüssel bis zur Login-Bestätigung
        # Signierte Admin-Anfragen (Phase 6): Schlüssel aus dem Login, gilt bis Logout/Disco
        self.admin_sig      = AdminSigner()
    @property
    def _server_password(self):
        return self._prp_root.prp_rights.get_auth_password(self._call)

    def is_authenticated(self, call_str: str):
        if call_str != self._call:
            logger.warning(f"PRP Auth: call equals auth call ({self._prp_root.uid})")
            logger.warning(f"PRP Auth: Auth-Call: {self._call} <> Request-Call: {call_str}")
            return False
        return self._state_manager.get_own('login_ok')

    # ===================================================================
    # Öffentliche API
    # ===================================================================
    def request_login(self, password: str = None):
        """Client: Fordert Login an"""
        pwd = password or self._server_password
        if not pwd:
            # Ohne Passwort kein Login (vorher: AttributeError im GUI-Thread)
            logger.warning(f"PRP Auth: no password stored for {self._call}, login not possible")
            return False
        # Password-Handling (später aus GUI/DB)
        self._password_hash = hashlib.sha256(str(pwd).encode()).digest()

        # Pending für erfolgreichen Login
        self._state_manager.add_pending(PRP_OPT_LOGIN_RESP, {'login_ok': True})

        self._prp_root.prp_tx(opt_id=PRP_OPT_LOGIN_REQ, tx_flag=True, data=b'', prio=True)
        logger.info(f"PRP Auth: Login-Request gesendet – UID: {self._prp_root.uid}")
        return True

    def initiate_logout(self):
        """Client: Startet Logout"""
        self._state_manager.add_pending(PRP_OPT_LOGOUT, {'login_ok': False})
        self._prp_root.prp_tx(opt_id=PRP_OPT_LOGOUT, tx_flag=True, data=b'', prio=True)
        logger.info(f"PRP Auth: Logout gesendet – UID: {self._prp_root.uid}")
        return True

    # ===================================================================
    # Eingehende Nachrichten (vom ProtocolHandler aufgerufen)
    # ===================================================================
    def handle_login_req(self, tx: bool, payload: bytes):
        """OPT_LOGIN_REQ"""
        if tx:
            # Client hat Request gesendet → Server muss Challenge senden
            self._send_challenge()
        else:
            # Server hat Challenge empfangen → Client speichert Nonce
            self._receive_challenge(payload)

    def handle_login_resp(self, tx: bool, payload: bytes):
        """OPT_LOGIN_RESP"""
        if tx:
            # Client hat Response gesendet → Server prüft
            self._verify_response(payload)
        else:
            # Server hat ACK/NACK gesendet → Client verarbeitet
            self._handle_login_ack(payload)

    def handle_logout(self, tx: bool, payload: bytes):
        """OPT_LOGOUT"""
        if tx:
            # Client hat Logout gesendet → Server bestätigt
            self._confirm_logout()
        else:
            # Server hat Bestätigung gesendet → Client fertig
            self._finalize_logout()

    # ===================================================================
    # Interne Logik
    # ===================================================================
    def _login_refusal(self):
        """ L25: server checks before a challenge -> None or reason """
        if not getattr(self._prp_root, 'is_handshake', True):
            return 'no handshake'
        left = self._fails.locked_for(self._call)
        if left:
            return f'locked ({int(left)} s left)'
        rights = getattr(self._prp_root, 'prp_rights', None)
        is_blocked = getattr(rights, 'is_blocked', None)
        if callable(is_blocked):
            if is_blocked(self._call):
                return 'blocked'
        else:
            allowed = getattr(rights, 'is_remote_access_allowed', None)
            if callable(allowed) and not allowed(self._call):
                return 'blocked'
        return None

    def _send_challenge(self):
        """Server: Sendet Nonce als Challenge"""
        reason = self._login_refusal()
        if reason:
            logger.warning(f"PRP Auth: login request refused: {reason} ({self._prp_root.uid})")
            report_conn(self._sec_conn(), 'prp', 'login_fail', reason=reason)
            self._srv_nonce = None
            self._send_login_ack(False)
            return
        self._srv_nonce = os.urandom(16)
        self._nonces.issue(self._srv_nonce)
        self._prp_root.prp_tx(opt_id=PRP_OPT_LOGIN_REQ, tx_flag=False, data=self._srv_nonce, prio=True)
        logger.debug(f"PRP Auth: Challenge (Nonce) gesendet – UID: {self._prp_root.uid}")

    def _receive_challenge(self, nonce: bytes):
        """Client: Empfängt Nonce"""
        if len(nonce) != 16:
            logger.warning(f"PRP Auth: invalid nonce length ({self._prp_root.uid})")
            return

        if self._nonces.is_ours(nonce):
            # L1: our own challenge comes back as the other side's challenge - never answer it
            logger.warning(f"PRP Auth: challenge is one we issued ourselves (reflection), not answered "
                           f"({self._prp_root.uid})")
            report_conn(self._sec_conn(), 'prp', 'login_fail', reason='reflected challenge')
            self._cli_nonce = None
            return
        self._cli_nonce = bytes(nonce)
        logger.debug("PRP Auth: Challenge (Nonce) empfangen")

        # Sofort Response senden
        if self._password_hash:
            response = hashlib.sha256(self._password_hash + self._cli_nonce).digest()
            self._pending_key = derive_key(self._password_hash, self._cli_nonce)
            self._prp_root.prp_tx(opt_id=PRP_OPT_LOGIN_RESP, tx_flag=True, data=response, prio=True)
            logger.debug("PRP Auth: Login-Response gesendet")

    def _sec_conn(self):
        """ AX.25 connection of this PRP session (security report: call, port, AXIP address) """
        return getattr(self._prp_root, 'connection', None) or self._prp_root

    def _verify_response(self, response: bytes):
        """Server: Prüft Client-Response"""
        nonce, self._srv_nonce = self._srv_nonce, None      # one response per challenge
        if not nonce:
            logger.warning(f"PRP Auth: no nonce for verification ({self._prp_root.uid})")
            return
        self._nonces.done(nonce)

        server_pw = self._server_password
        if not server_pw:
            # Kein (oder leeres) Passwort für diese Station: Login ablehnen. Vorher AttributeError,
            # der den Port-Thread beendet hat; ein leeres Passwort hätte jeden durchgelassen.
            logger.warning(f"PRP Auth: no password stored for {self._call}, login refused "
                           f"(UID: {self._prp_root.uid})")
            report_conn(self._sec_conn(), 'prp', 'login_fail', reason='no password')
            self.admin_sig.set_rx_key(None)
            self._state_manager.set_own('login_ok', False)
            self._send_login_ack(False)
            return
        pw_hash  = hashlib.sha256(str(server_pw).encode()).digest()
        expected = hashlib.sha256(pw_hash + nonce).digest()
        if hmac.compare_digest(bytes(response), expected):
            logger.info(f"PRP Auth: Login erfolgreich – UID: {self._prp_root.uid}")
            report_conn(self._sec_conn(), 'prp', 'login_ok')
            self._fails.succeeded(self._call)
            self.admin_sig.set_rx_key(derive_key(pw_hash, nonce))
            if self._remote_signs_at_login():
                self.admin_sig.require_rx_sig()           # L16: fixed now, not by later version claims
            self._state_manager.set_own('login_ok', True)
            self._send_login_ack(True)
        else:
            logger.warning(f"PRP Auth: Login fehlgeschlagen – UID: {self._prp_root.uid}")
            report_conn(self._sec_conn(), 'prp', 'login_fail')
            if self._fails.failed(self._call):
                logger.warning(f"PRP Auth: {FAIL_MAX} failed logins of {self._call}, no login for "
                               f"{LOCK_S // 60} min")
                report_conn(self._sec_conn(), 'prp', 'login_fail_series', count=FAIL_MAX)
            self.admin_sig.set_rx_key(None)
            self._state_manager.set_own('login_ok', False)
            self._send_login_ack(False)

    def _remote_signs_at_login(self) -> bool:
        get_remote = getattr(self._state_manager, 'get_remote', None)
        if not callable(get_remote):
            return False
        try:
            return remote_supports_sig(get_remote('stat_identy'))
        except (AttributeError, KeyError, TypeError):
            return False

    def _send_login_ack(self, success: bool):
        """Server: Sendet ACK/NACK"""
        data = PRP_ACK if success else PRP_NACK
        self._prp_root.prp_tx(opt_id=PRP_OPT_LOGIN_RESP, tx_flag=False, data=data, prio=True)

    def _handle_login_ack(self, payload: bytes):
        """Client: Empfängt ACK/NACK"""
        success = payload == PRP_ACK
        if success:
            logger.info(f"PRP Auth: Login akzeptiert – UID: {self._prp_root.uid}")
            self.admin_sig.set_tx_key(self._pending_key)
            self._state_manager.set_remote('login_ok', True)
        else:
            logger.warning(f"PRP Auth: Login abgelehnt – UID: {self._prp_root.uid}")
            self.admin_sig.set_tx_key(None)
            self._state_manager.set_remote('login_ok', False)
        # Aufräumen
        self._password_hash = None
        self._cli_nonce = None
        self._pending_key = None

    def _confirm_logout(self):
        """Server: Bestätigt Logout"""
        self._state_manager.set_own('login_ok', False)
        self.admin_sig.set_rx_key(None)
        self._prp_root.prp_tx(opt_id=PRP_OPT_LOGOUT, tx_flag=False, data=b'', prio=True)
        logger.info(f"PRP Auth: logout confirmed ({self._prp_root.uid})")

    def _finalize_logout(self):
        """Client: Logout abgeschlossen"""
        self._state_manager.set_remote('login_ok', False)
        self.admin_sig.set_tx_key(None)
        logger.info(f"PRP Auth: Logout erfolgreich – UID: {self._prp_root.uid}")

    def revoke_admin_login(self):
        """ Server: zu viele falsche Signaturen - Anmeldung beenden (Client muss sich neu anmelden) """
        logger.warning(f"PRP Auth: Admin-Signatur wiederholt falsch, Anmeldung beendet – UID: {self._prp_root.uid}")
        self._confirm_logout()
