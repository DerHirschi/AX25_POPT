# prp/prp_auth_handler.py
import hashlib
import hmac
import os
import threading
import time
import weakref

from prp.prp_admin.prpAdmin_sig import AdminSigner, derive_key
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


_REGISTRIES = weakref.WeakKeyDictionary()     # PoPT core (port_handler) -> _NonceRegistry
_REG_LOCK   = threading.Lock()


def _registry_for(prp_root):
    """ one registry per PoPT instance (all its PRP connections); without a core: one per handler """
    core = getattr(prp_root, 'port_handler', None)
    if core is None:
        return _NonceRegistry()
    with _REG_LOCK:
        try:
            reg = _REGISTRIES.get(core)
            if reg is None:
                reg = _REGISTRIES[core] = _NonceRegistry()
            return reg
        except TypeError:          # not weak-referenceable / not hashable
            return _NonceRegistry()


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
        self._nonces        = _registry_for(prp_root)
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
    def _send_challenge(self):
        """Server: Sendet Nonce als Challenge"""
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
            self.admin_sig.set_rx_key(derive_key(pw_hash, nonce))
            self._state_manager.set_own('login_ok', True)
            self._send_login_ack(True)
        else:
            logger.warning(f"PRP Auth: Login fehlgeschlagen – UID: {self._prp_root.uid}")
            report_conn(self._sec_conn(), 'prp', 'login_fail')
            self.admin_sig.set_rx_key(None)
            self._state_manager.set_own('login_ok', False)
            self._send_login_ack(False)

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
