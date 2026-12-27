# prp/prp_admin/prpAdmin_sig.py
"""
Signierte Admin-Anfragen (Phase 6, Befund S2/S3). Keine Verschlüsselung: im Amateurfunk unzulässig.
Der Inhalt bleibt lesbar, nur die Herkunft wird belegt.

Schlüssel: nach erfolgreichem Login auf beiden Seiten
    K = HMAC-SHA256(SHA256(passwort), "PRP-ADM-SIG" ‖ nonce)
Die Login-Antwort SHA256(SHA256(pw) ‖ nonce) ist auf dem Band sichtbar, K nicht.

Anfrage mit ADMIN-FLAG Bit 7 (S): Payload = FLAG SEQ BODY TAG(4)
    TAG = HMAC-SHA256(K, ZÄHLER(4, LE) ‖ FLAG ‖ SEQ ‖ BODY)[:4]
Der Zähler steht nicht im Frame. Client zählt jede signierte Anfrage, der Server akzeptiert den
erwarteten Zähler oder bis zu SIG_LOOKAHEAD darüber und setzt danach fort: alte Anfragen lassen sich
nicht wiederholen. Nach SIG_MAX_FAILS falschen Tags wird die Anmeldung beendet.

Aushandlung über die Version (Handshake-Identität): Kann die Gegenstation signieren, verlangt der
Server die Signatur; ältere Clients arbeiten unsigniert weiter wie bisher.
"""
import hashlib
import hmac
import logging
import threading

from cfg.log_helpers import log_throttled
from cfg.logger_config import PRP_ADMIN_LOG
from fnc.str_fnc import version_key, version_tuple
from prp.prp_const import PRP_VER_ADM_SIG

ADMIN_FLAG_SIG = 0x80
SIG_LEN        = 4
SIG_LOOKAHEAD  = 8
SIG_MAX_FAILS  = 3
_KDF_LABEL     = b'PRP-ADM-SIG'


def derive_key(pw_hash: bytes, nonce: bytes) -> bytes:
    return hmac.new(pw_hash, _KDF_LABEL + nonce, hashlib.sha256).digest()


def make_tag(key: bytes, counter: int, data: bytes) -> bytes:
    return hmac.new(key, (counter & 0xFFFFFFFF).to_bytes(4, 'little') + bytes(data),
                    hashlib.sha256).digest()[:SIG_LEN]


def remote_supports_sig(remote_identy) -> bool:
    # Jede PoPT-Kennung (PoPT, PoPTNode, PoPTBOX, PoPTMCast) ist dasselbe Programm in derselben Version.
    # Vorher nur 'PoPT': an eine Node gingen Anfragen unsigniert raus, die Node verlangt aber
    # Signaturen vom Sysop -> jede Admin-Anfrage an eine Node wurde abgelehnt.
    if remote_identy is None or not str(getattr(remote_identy, 'software', '')).startswith('PoPT'):
        return False
    # bug hunt 22.12.: by the leading digits like the admin client (one rule: fnc.str_fnc.version_key). Before,
    # version_tuple() refused a version with an appendix ('2.128.0-dev', '2.127.15b'): such a station never
    # signed and was never asked to - the protection against injected admin frames was off without a word,
    # while the admin client still sent it requests.
    key = version_key(getattr(remote_identy, 'version', None))
    if key is None:
        # SECURITY>PRP-13 (2): no signature asked for - visible in the log (L16 fixes it after the first signed
        # request; the version comes from the handshake)
        log_throttled(PRP_ADMIN_LOG, logging.WARNING, ('prp_sig_version', 'unreadable'),
                      "PRP Admin: remote version not readable, no signature required")
        return False
    return key >= version_tuple(PRP_VER_ADM_SIG)


class AdminSigner:
    """ Zustand je Verbindung; Client- und Serverseite in einem Objekt (eine Station kann beides sein) """

    def __init__(self):
        self._lock = threading.Lock()
        self._tx_key = None      # Client: wir sind bei der Gegenstation angemeldet
        self._rx_key = None      # Server: die Gegenstation ist bei uns angemeldet
        self._tx_ctr = 0
        self._rx_ctr = 0
        self.fails = 0
        # L16: once the logged-in station could sign (version at login) or did sign, unsigned admin
        # requests stay refused until logout - a later claimed older version does not lower it
        self._rx_sig_required = False
        # PRIO 104 K2: (SHA256(password), login nonce) of the login for the shell session key; gone with the key
        self._tx_login = None
        self._rx_login = None

    # == Schlüssel
    def set_tx_key(self, key, login=None):
        with self._lock:
            self._tx_key, self._tx_ctr = key, 0
            self._tx_login = login if key is not None else None

    def set_rx_key(self, key, login=None):
        with self._lock:
            self._rx_key, self._rx_ctr, self.fails = key, 0, 0
            self._rx_sig_required = False
            self._rx_login = login if key is not None else None

    def shell_login(self, side: str):
        """ (SHA256(password), nonce) of the current login - 'client': we are logged in there, 'server': the
        other station is logged in here; None without a login """
        with self._lock:
            return self._tx_login if side == 'client' else self._rx_login

    def require_rx_sig(self):
        """ Server: from now on (until logout/new login) only signed admin requests """
        with self._lock:
            if self._rx_key is not None:
                self._rx_sig_required = True

    @property
    def rx_sig_required(self):
        return self._rx_sig_required

    @property
    def can_sign(self):
        return self._tx_key is not None

    @property
    def has_rx_key(self):
        return self._rx_key is not None

    # == Client
    def sign(self, payload: bytes) -> bytes:
        """ payload = FLAG SEQ BODY -> mit gesetztem S-Bit und Tag """
        with self._lock:
            data = bytes([payload[0] | ADMIN_FLAG_SIG]) + bytes(payload[1:])
            tag = make_tag(self._tx_key, self._tx_ctr, data)
            self._tx_ctr += 1
        return data + tag

    # == Server
    def verify(self, payload: bytes):
        """ -> Payload ohne Tag (S-Bit bleibt) oder None """
        with self._lock:
            if self._rx_key is None or len(payload) < 2 + SIG_LEN:
                self.fails += 1
                return None
            data, tag = bytes(payload[:-SIG_LEN]), bytes(payload[-SIG_LEN:])
            for ctr in range(self._rx_ctr, self._rx_ctr + SIG_LOOKAHEAD + 1):
                if hmac.compare_digest(make_tag(self._rx_key, ctr, data), tag):
                    self._rx_ctr = ctr + 1
                    self.fails = 0
                    self._rx_sig_required = True        # L16: it signs - never accept unsigned again
                    return data
            self.fails += 1
            return None
