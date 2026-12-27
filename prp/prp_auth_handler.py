# prp/prp_auth_handler.py
import hashlib
import hmac
import logging
import os
import threading
import time
import weakref

from prp.prp_admin.prpAdmin_sig import AdminSigner, derive_key, remote_supports_sig
from cfg.logger_config import logger
from cfg.log_helpers import log_throttled
from core.security import get_security, report_conn
from core.security.remote_lock import is_remote_locked, lock_generation, refused as remote_lock_refused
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
LOGIN_WAIT_S = 300.0      # Client: our login without ACK/NACK ends after this (SECURITY>PRP-61 KANN 1); a hidden
#                           station on a slow radio link needed 85 s (test_proto_funk_l4), so 60 s was too short


# R19 (KOORDINATION>PRP-28): the registry must not be emptied by a flood of LOGIN requests (over 1024 our
# old challenge was evicted and could be reflected again). It holds only challenges still pending on a
# server handler and never evicts one: when full, or too many/too fast for one base call, a new challenge is
# refused. Answered/replaced challenges are accepted nowhere any more; they stay in a separate list for a while
# (still refused as reflection), which may be evicted - that is harmless.
# Nutzerbefund R37 (PRP>KOORDINATION-64): a login from one own station to another own station of the same
# instance (admin client and server in one PoPT) got its server's challenge refused as a reflection. Our
# client answers an own challenge only when it provably went out on the other end of this very link:
# (a) the client has a login pending, (b) the challenge is still open, (c) it was issued on another
# connection, (d) that connection's calls are ours crosswise (its own call = our peer, its peer = our own
# call, exactly with SSID) - the L2 addresses of the link (to_call_str_add), never the call a node reported
# with '*** connected to' (to_call_str, written by the node itself), no fallback when they are empty - and
# the same digi path (the server's incoming path is the reverse of ours), (e) that server handler still holds
# it. Anything else stays a reflection.
# Not a channel binding (SECURITY>PRP-21): a full man in the middle who appears at our server as our own call
# and diverts our client's login to himself can pass a login through - as with any login A->B, which this
# challenge-response never protected against. The pairing opens no new way.
# Over a foreign node (d) never holds: refused with a clear message, and when the issuing connection's peer
# is our own base call no login_fail (the user must not lock himself out) but a security notice.
REFLECT_PAIRED   = 'paired'
REFLECT_OWN      = 'own_route'
REFLECT_FOREIGN  = 'reflection'

NONCE_PER_CALL = 4         # pending challenges per base call (connections)
NONCE_RATE     = 10        # challenges per base call ...
NONCE_RATE_S   = 60.0      # ... within this time


def stored_prp_hash(rights, call):
    """ N169 (doc/protokolle/prp.md 3.2a): H = SHA256(PRP password) of call as stored (32 bytes), or None.
    Only get_prp_secret of the rights object counts; without it there is no PRP secret (fail closed, never the
    SYS field). Anything but 32 bytes or an error means no secret either. The log lines are throttled
    (_server_password is read at every login check) and never carry a value. """
    getter = getattr(rights, 'get_prp_secret', None)
    if not callable(getter):
        log_throttled(logger, logging.ERROR, ('prp_secret_getter', type(rights).__name__),
                      f"PRP Auth: rights object without get_prp_secret ({type(rights).__name__}), no PRP login")
        return None
    try:
        value = getter(call)
    except Exception as ex:
        log_throttled(logger, logging.WARNING, ('prp_secret_read', type(ex).__name__),
                      f"PRP Auth: stored PRP secret not readable ({type(ex).__name__}), no PRP login")
        return None
    if isinstance(value, (bytes, bytearray)) and len(value) == 32:
        return bytes(value)
    if value not in (None, b''):
        log_throttled(logger, logging.WARNING, ('prp_secret_form', type(value).__name__),
                      "PRP Auth: stored PRP secret has a wrong form, no PRP login")
    return None


def _base_call(call) -> str:
    return str(call or '').strip().upper().split('-')[0][:10]


class _NonceRegistry:
    """ challenges this PoPT instance issued as server (all PRP connections), while they can be answered """
    def __init__(self):
        self._lock   = threading.Lock()
        self._issued = {}          # nonce -> (expiry (monotonic), base call) - open, never evicted
        self._issuer = {}          # open nonce -> (weakref to the server handler, its own call, its peer call)
        self._used   = {}          # nonce -> expiry - answered/replaced, may be evicted
        self._rate   = {}          # base call -> [times of the last challenges]

    def _purge(self, now):
        for n in [n for n, (exp, _c) in self._issued.items() if exp <= now]:
            del self._issued[n]
            self._issuer.pop(n, None)
        for n in [n for n, exp in self._used.items() if exp <= now]:
            del self._used[n]
        for c in [c for c, times in self._rate.items() if not times or now - times[-1] >= NONCE_RATE_S]:
            del self._rate[c]

    def issue(self, nonce: bytes, call='', issuer=None, calls=('', '', ())) -> str:
        """ registers a new challenge -> '' or the reason it is refused (nothing is evicted).
        issuer: the server handler, calls: (own call, peer call, digis) of its connection """
        now, base = time.monotonic(), _base_call(call)
        with self._lock:
            self._purge(now)
            if len(self._issued) >= NONCE_MAX or (base not in self._rate and len(self._rate) >= NONCE_MAX):
                return 'too many open logins'
            if sum(1 for _e, c in self._issued.values() if c == base) >= NONCE_PER_CALL:
                return 'too many open logins of this call'
            times = [t for t in self._rate.get(base, ()) if now - t < NONCE_RATE_S]
            if len(times) >= NONCE_RATE:
                return 'too many login requests'
            self._rate[base] = times + [now]
            self._issued[bytes(nonce)] = (now + NONCE_TTL_S, base)
            if issuer is not None:
                self._issuer[bytes(nonce)] = (weakref.ref(issuer), calls)
            return ''

    def issuer_of(self, nonce: bytes):
        """ (server handler or None, its link calls (own, peer, digis)) of an OPEN challenge, else None """
        with self._lock:
            if bytes(nonce) not in self._issued:
                return None
            entry = self._issuer.get(bytes(nonce))
        if entry is None:
            return None
        ref, calls = entry
        return ref(), calls

    def is_ours(self, nonce: bytes) -> bool:
        now = time.monotonic()
        with self._lock:
            self._purge(now)
            return bytes(nonce) in self._issued or bytes(nonce) in self._used

    def is_open(self, nonce: bytes) -> bool:
        with self._lock:
            return bytes(nonce) in self._issued

    def done(self, nonce):
        """ answered, replaced or connection gone: no server accepts it any more """
        if nonce is None:
            return
        with self._lock:
            self._issuer.pop(bytes(nonce), None)
            if self._issued.pop(bytes(nonce), None) is not None:
                self._used[bytes(nonce)] = time.monotonic() + NONCE_TTL_S
                while len(self._used) > NONCE_MAX:
                    del self._used[next(iter(self._used))]


# L25: failed PRP logins slow the next attempt down. One counter (KOORDINATION>PRP-26): the login wait of
# the security system, sec.login_wait('prp', call), fed by our login_fail/login_ok reports, shown and lifted
# by the sysop (SEC WAITS / SEC UNLOCK). Without an active security system the same pattern locally:
# after FAIL_FREE failures WAIT_BASE s, doubled per failure up to WAIT_MAX s, forgotten after WAIT_FORGET s.
# A wait, not a hard lock: calls are easy to fake on radio (N43 f).
FAIL_FREE   = 5
WAIT_BASE   = 30.0
WAIT_MAX    = 900.0
WAIT_FORGET = 3600.0
WAIT_ENTRIES = 10000


def _sec_login_wait(call):
    """ seconds from the security system, or None if it is not active (then the local fallback counts) """
    sec = get_security()
    fnc = getattr(sec, 'login_wait', None)
    if not getattr(sec, 'active', False) or not callable(fnc) \
            or not getattr(getattr(sec, 'engine', None), 'enabled', False):
        return None
    try:
        return max(0.0, float(fnc('prp', call)))
    except Exception as ex:     # B-0318: the local counter takes over (never 'no wait'); one line per minute
        log_throttled(logger, logging.ERROR, ('prp_sec_login_wait', type(ex).__name__),
                      f"PRP Auth: login_wait failed ({type(ex).__name__}), using the local login counter")
        return None


class _LoginWait:
    """ local fallback, same pattern as the security login wait (per call) """
    def __init__(self):
        self._lock  = threading.Lock()
        self._fails = {}           # call -> [count, time of the last failure]

    @staticmethod
    def _key(call):
        return _base_call(call)                  # R19: per base call (all SSIDs)

    @staticmethod
    def _delay(count) -> float:
        over = count - FAIL_FREE
        return 0.0 if over < 0 else min(WAIT_MAX, WAIT_BASE * (2 ** min(over, 30)))

    def _get(self, key, now):
        rec = self._fails.get(key)
        if rec is not None and now - rec[1] > max(WAIT_FORGET, self._delay(rec[0])):
            del self._fails[key]
            return None
        return rec

    def wait(self, call) -> float:
        now = time.monotonic()
        with self._lock:
            rec = self._get(self._key(call), now)
            return 0.0 if rec is None else max(0.0, rec[1] + self._delay(rec[0]) - now)

    def fail(self, call):
        key, now = self._key(call), time.monotonic()
        with self._lock:
            rec = self._get(key, now)
            if rec is None:
                if len(self._fails) >= WAIT_ENTRIES and not self._make_room(now):
                    logger.error(f"PRP Auth: login wait table full, failure of {key} not counted")
                    return
                rec = self._fails[key] = [0, now]
            rec[0] += 1
            rec[1] = now

    def _make_room(self, now) -> bool:
        """ R19: only entries without a running wait go (oldest first) - a flood of other calls never
        lifts the wait of a call """
        for key in list(self._fails):
            rec = self._get(key, now)
            if rec is not None and rec[1] + self._delay(rec[0]) <= now:
                del self._fails[key]
            if len(self._fails) < WAIT_ENTRIES:
                return True
        return len(self._fails) < WAIT_ENTRIES

    def ok(self, call):
        with self._lock:
            self._fails.pop(self._key(call), None)


_INSTANCES = weakref.WeakKeyDictionary()      # PoPT core (port_handler) -> (_NonceRegistry, _LoginWait)
_REG_LOCK  = threading.Lock()
# B-0318 / SECURITY>PRP-13 (1): a core that cannot be a weak key shares this one state. A new state per
# connection would never count up: no login brake (the security wait may be down too) and no replay check.
_FALLBACK_STATE = (_NonceRegistry(), _LoginWait())


def _instance_state(prp_root):
    """ one nonce registry and fail counter per PoPT instance (all its PRP connections);
    without a core (tests): one per handler """
    core = getattr(prp_root, 'port_handler', None)
    if core is None:
        return _NonceRegistry(), _LoginWait()
    with _REG_LOCK:
        try:
            state = _INSTANCES.get(core)
            if state is None:
                state = _INSTANCES[core] = (_NonceRegistry(), _LoginWait())
            return state
        except TypeError:          # not weak-referenceable / not hashable
            log_throttled(logger, logging.ERROR, 'prp_auth_state',
                          f"PRP Auth: core {type(core).__name__} has no own login state, using the shared one")
            return _FALLBACK_STATE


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
        self._login_since   = None         # Client: monotonic time of our login request (LOGIN_WAIT_S)
        self._pending_login = None         # Client: (SHA256(pw), nonce) for the shell key (PRIO 104), same life
        self.login_refusal  = ''           # Client: REFLECT_OWN when our own server's challenge came by a foreign way
        # Signierte Admin-Anfragen (Phase 6): Schlüssel aus dem Login, gilt bis Logout/Disco
        self.admin_sig      = AdminSigner()
        # P5/P6 (SECURITY>PRP-51): what the login was made under; a change ends it
        self._login_gen     = None         # Server: lock_generation() at the login
        self._fp_salt       = os.urandom(16)
        self._login_pw_fp   = None         # Server: HMAC(salt, password) at the login, never the password

    @property
    def _server_password(self):
        """ N169: the stored PRP secret H = SHA256(password) of the peer (bytes) or None; never the password """
        return stored_prp_hash(self._prp_root.prp_rights, self._call)

    def is_authenticated(self, call_str: str):
        if call_str != self._call:
            logger.warning(f"PRP Auth: call equals auth call ({self._prp_root.uid})")
            logger.warning(f"PRP Auth: Auth-Call: {self._call} <> Request-Call: {call_str}")
            return False
        return self.login_valid()

    def login_valid(self) -> bool:
        """ Server: the other station proved the password on this link and the login still holds. Every
        reader of own 'login_ok' goes through here (SECURITY>PRP-51 MUSS 3).
        P5: a remote lock (now, or one in between: lock_generation changed) ends the login for good, like a
        logout - after unlocking a new login is needed (as SYS and SYS-Web).
        P6: a changed or removed PRP password ends it too.
        B-0318: an unreadable state counts as not logged in. """
        try:
            if self._state_manager.get_own('login_ok') is not True:
                return False
        except Exception as ex:     # fail-closed: unknown state = not logged in
            log_throttled(logger, logging.WARNING, ('prp_auth_state', self._prp_root.uid),
                          f"PRP Auth: login state unreadable, not logged in ({self._prp_root.uid}): {ex!r}")
            return False
        reason = self._login_end_reason()
        if not reason:
            return True
        self._end_login(reason)
        return False

    def _login_end_reason(self) -> str:
        """ '' while the login holds, else why it ends """
        try:
            if is_remote_locked():
                # remote lock (KOORDINATION>SECURITY-43 point 5): a PRP login of the remote station no longer counts
                remote_lock_refused('PRP login', self._call)
                return 'remote lock'
            if self._login_gen is None or lock_generation() != self._login_gen:
                return 'remote lock since the login'
            if self._login_pw_fp is None or self._pw_fingerprint(self._server_password) != self._login_pw_fp:
                return 'PRP password changed or removed'
        except Exception as ex:     # fail-closed (MUSS 4): what cannot be checked ends the login
            log_throttled(logger, logging.WARNING, ('prp_auth_valid', self._prp_root.uid),
                          f"PRP Auth: login check failed, login ended ({self._prp_root.uid}): {ex!r}")
            return 'login check failed'
        return ''

    def _pw_fingerprint(self, password):
        """ HMAC with a per-link random salt: comparable, never the password, worthless off this link """
        if not password:
            return None
        return hmac.new(self._fp_salt, password if isinstance(password, bytes) else str(password).encode(),
                        hashlib.sha256).digest()

    def _end_login(self, reason: str):
        """ Server: the login ends as with a logout (key, session data, subscriptions); the other station is
        told with the logout confirmation. Never raises. """
        logger.warning(f"PRP Auth: login of {self._call} ended: {reason} - a new login is needed "
                       f"({self._prp_root.uid})")
        try:
            self._confirm_logout()
        except Exception as ex:     # the login must end anyway: at least the state and the key
            log_throttled(logger, logging.ERROR, ('prp_auth_end', self._prp_root.uid),
                          f"PRP Auth: ending the login failed, state and key cleared ({self._prp_root.uid}): {ex!r}")
            self._clear_login()

    # ===================================================================
    # Öffentliche API
    # ===================================================================
    def request_login(self, password: str = None):
        """Client: Fordert Login an"""
        pwd = hashlib.sha256(str(password).encode()).digest() if password else self._server_password    # N169: H
        if not pwd:
            # Ohne Passwort kein Login (vorher: AttributeError im GUI-Thread)
            logger.warning(f"PRP Auth: no password stored for {self._call}, login not possible")
            return False
        # Password-Handling (später aus GUI/DB)
        # a new request starts clean: the first challenge after it gets the one answer (SECURITY>PRP-61 KANN 1)
        self._cli_nonce = None
        self._pending_key = None
        self._password_hash = pwd               # N169: already H (hashed above or the stored PRP secret)
        self._login_since = time.monotonic()
        self.login_refusal = ''

        # Pending für erfolgreichen Login
        self._state_manager.add_pending(PRP_OPT_LOGIN_RESP, {'login_ok': True})

        self._prp_root.prp_tx(opt_id=PRP_OPT_LOGIN_REQ, tx_flag=True, data=b'', prio=True)
        logger.info(f"PRP Auth: Login-Request gesendet – UID: {self._prp_root.uid}")
        return True

    def _drop_own_login(self):
        """ Client: a login of ours that is still on its way ends here (logout, answer done): a late ACK for it
        must not set remote login_ok again, and the pending LOGIN_RESP must not block the next (auto) login """
        self._password_hash = None
        self._cli_nonce = None
        self._pending_key = None
        self._login_since = None
        self._state_manager.del_pending(PRP_OPT_LOGIN_RESP)

    def link_closed(self):
        """ the link ended (PRPremote.close): our open challenge as server is no longer answerable here - it is
        given back to the registry at once, else it counted NONCE_TTL_S (600 s) against NONCE_PER_CALL and a
        station on a flaky link was refused 'too many open logins of this call' (R72 load bug hunt L4); a login of
        ours on its way ends too. Never raises. """
        try:
            self._nonces.done(getattr(self, '_srv_nonce', None))
            self._srv_nonce = None
            if getattr(self, '_login_since', None) is not None or getattr(self, '_password_hash', None) is not None:
                self._drop_own_login()
        except Exception as ex:     # the link is gone anyway; the challenge then ends after NONCE_TTL_S
            log_throttled(logger, logging.WARNING, ('prp_auth_link_closed', type(ex).__name__),
                          f"PRP Auth: login state at the end of the link not released ({type(ex).__name__})")

    def task(self, now: float = None):
        """ Client (PRP tasker): a login of ours without ACK/NACK after LOGIN_WAIT_S ends, so the password hash
        does not stay without a time limit and the next (auto) login is not blocked (SECURITY>PRP-61 KANN 1) """
        since = getattr(self, '_login_since', None)     # getattr: instances built without __init__
        if since is None:
            return
        now = time.monotonic() if now is None else now
        if now - since < LOGIN_WAIT_S:
            return
        logger.warning(f"PRP Auth: no answer to our login within {LOGIN_WAIT_S:.0f} s, login dropped "
                       f"({self._prp_root.uid})")
        self._drop_own_login()

    def initiate_logout(self):
        """Client: Startet Logout"""
        self._drop_own_login()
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
    def _wait_refusal(self):
        left = _sec_login_wait(self._call)
        if left is None:
            left = self._fails.wait(self._call)
        if left > 0:
            return f'login wait ({int(left) + 1} s left)'
        return None

    def _login_refusal(self):
        """ L25: server checks before a challenge -> None or reason """
        if not getattr(self._prp_root, 'is_handshake', True):
            return 'no handshake'
        if is_remote_locked():
            return 'remote control locked'
        wait = self._wait_refusal()
        if wait:
            return wait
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
            # SECURITY>PRP-6: no login_fail - nothing was checked (would only lengthen the wait)
            # LOGS>PRP-7: triggered from outside (a foreign station can repeat it): throttled per uid
            log_throttled(logger, logging.WARNING, ('prp_auth_refused', str(self._prp_root.uid)),
                          f"PRP Auth: login request refused: {reason} ({self._prp_root.uid})")
            self._nonces.done(self._srv_nonce)
            self._srv_nonce = None
            self._send_login_ack(False)
            return
        self._nonces.done(self._srv_nonce)                   # a new challenge replaces the open one
        self._srv_nonce = None
        nonce = os.urandom(16)
        refused = self._nonces.issue(nonce, self._call, issuer=self, calls=self._link_calls())
        if refused:
            log_throttled(logger, logging.WARNING, ('prp_auth_refused', str(self._prp_root.uid)),
                          f"PRP Auth: login request refused: {refused} ({self._prp_root.uid})")
            self._send_login_ack(False)
            return
        self._srv_nonce = nonce
        self._prp_root.prp_tx(opt_id=PRP_OPT_LOGIN_REQ, tx_flag=False, data=self._srv_nonce, prio=True)
        logger.debug(f"PRP Auth: Challenge (Nonce) gesendet – UID: {self._prp_root.uid}")

    def _receive_challenge(self, nonce: bytes):
        """Client: Empfängt Nonce"""
        if len(nonce) != 16:
            logger.warning(f"PRP Auth: invalid nonce length ({self._prp_root.uid})")
            return
        if self._password_hash is not None and self._pending_key is not None:
            # SECURITY>PRP-61 KANN 1: one answer per login request; every further challenge would give the
            # other end one more response to a nonce it picked
            log_throttled(logger, logging.WARNING, ('prp_auth_second_challenge', self._prp_root.uid),
                          f"PRP Auth: further challenge for the same login request dropped, answered once "
                          f"({self._prp_root.uid})")
            return

        if self._nonces.is_ours(nonce):
            verdict = self._own_challenge(nonce)
            if verdict != REFLECT_PAIRED:
                self._refuse_own_challenge(verdict)
                return
            logger.info(f"PRP Auth: challenge of our own station on the other end of this link, answered "
                        f"({self._prp_root.uid})")
        self._cli_nonce = bytes(nonce)
        logger.debug("PRP Auth: Challenge (Nonce) empfangen")

        # Sofort Response senden
        if self._password_hash:
            response = hashlib.sha256(self._password_hash + self._cli_nonce).digest()
            self._pending_key = derive_key(self._password_hash, self._cli_nonce)
            self._pending_login = (bytes(self._password_hash), bytes(self._cli_nonce))   # PRIO 77 shell key
            self._prp_root.prp_tx(opt_id=PRP_OPT_LOGIN_RESP, tx_flag=True, data=response, prio=True)
            logger.debug("PRP Auth: Login-Response gesendet")

    def _link_calls(self) -> tuple:
        """ (own call, peer call, digis in path order) of this PRP connection from its L2 addresses only, upper
        case with SSID; '' when unknown (then never paired). No fallback to to_call_str: over a node it is the
        call the node reported (SECURITY>PRP-21 SOLL-1). """
        conn = getattr(self._prp_root, 'connection', None)
        own = str(getattr(conn, 'my_call_str_add', '') or '').strip().upper()
        peer = str(getattr(conn, 'to_call_str_add', '') or '').strip().upper()
        digis = tuple(str(c).strip().upper() for c in (getattr(conn, 'via_calls', None) or ()))
        return own, peer, digis

    def _own_challenge(self, nonce: bytes) -> str:
        """ Client: a challenge this instance issued -> REFLECT_PAIRED (answer), REFLECT_OWN or REFLECT_FOREIGN.
        B-0318: any error is a reflection. """
        try:
            own, peer, digis = self._link_calls()
            found = self._nonces.issuer_of(nonce)                                # (b) still open
            if found is None:
                return REFLECT_FOREIGN
            server, (s_own, s_peer, s_digis) = found
            if (self._password_hash is not None                                  # (a) our login is pending
                    and server is not None and server is not self               # (c) another connection ...
                    and getattr(server, '_prp_root', None) is not self._prp_root
                    and own and peer and s_own == peer and s_peer == own        # (d) ... crosswise ours
                    and tuple(reversed(s_digis)) == digis                       #     same digi path
                    and getattr(server, '_srv_nonce', None) == bytes(nonce)):   # (e) still held there
                return REFLECT_PAIRED
            if own and s_peer and _base_call(s_peer) == _base_call(own):
                return REFLECT_OWN
            return REFLECT_FOREIGN
        except Exception as ex:
            log_throttled(logger, logging.WARNING, 'prp_auth_own_challenge',
                          f"PRP Auth: own challenge not checkable ({type(ex).__name__}), refused as reflection")
            return REFLECT_FOREIGN

    def _refuse_own_challenge(self, verdict: str):
        self._cli_nonce = None
        if verdict == REFLECT_OWN:
            # our own login over a foreign way (node): not provable, refused - no login_fail, no login wait,
            # but a notice: someone forging our call shows up there too
            self.login_refusal = REFLECT_OWN
            log_throttled(logger, logging.WARNING, 'prp_auth_reflect_own',
                          f"PRP Auth: login to an own station over a foreign way not possible, connect directly "
                          f"({self._prp_root.uid})")
            try:
                own, peer, _digis = self._link_calls()
                get_security().notice('prp', 'prp_reflect_own', severity='info', ref=f'call:{_base_call(own)}',
                                      text=f'PRP login of own station {own} to {peer} came back over a foreign '
                                           f'way and was refused (reflection check)')
            except Exception as ex:
                log_throttled(logger, logging.WARNING, 'prp_auth_reflect_notice',
                              f"PRP Auth: security notice failed ({type(ex).__name__})")
            return
        # L1: our own challenge comes back as the other side's challenge - never answer it
        logger.warning(f"PRP Auth: challenge is one we issued ourselves (reflection), not answered "
                       f"({self._prp_root.uid})")
        report_conn(self._sec_conn(), 'prp', 'login_fail', reason='reflected challenge')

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
        # R19: the wait also before the check - challenges fetched on several connections before the
        # failures counted are not checked while the call waits (not counted, nothing was checked)
        wait = self._wait_refusal()
        if wait:
            logger.warning(f"PRP Auth: login response not checked: {wait} ({self._prp_root.uid})")
            self.admin_sig.set_rx_key(None)
            self._state_manager.set_own('login_ok', False)
            self._send_login_ack(False)
            return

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
        pw_hash  = server_pw                                # N169: stored as H already
        expected = hashlib.sha256(pw_hash + nonce).digest()
        if hmac.compare_digest(bytes(response), expected):
            logger.info(f"PRP Auth: Login erfolgreich – UID: {self._prp_root.uid}")
            report_conn(self._sec_conn(), 'prp', 'login_ok')
            self._fails.ok(self._call)
            self.admin_sig.set_rx_key(derive_key(pw_hash, nonce), login=(pw_hash, bytes(nonce)))
            if self._remote_signs_at_login():
                self.admin_sig.require_rx_sig()           # L16: fixed now, not by later version claims
            self._login_gen   = lock_generation()
            self._login_pw_fp = self._pw_fingerprint(server_pw)
            self._state_manager.set_own('login_ok', True)
            self._send_login_ack(True)
        else:
            logger.warning(f"PRP Auth: Login fehlgeschlagen – UID: {self._prp_root.uid}")
            report_conn(self._sec_conn(), 'prp', 'login_fail')
            if _sec_login_wait(self._call) is None:          # the security system counts the report itself
                self._fails.fail(self._call)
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
        """Client: Empfängt ACK/NACK. An ACK counts only while our own login response waits for it
        (_pending_key is set exactly when we sent one): an unasked ACK would set remote login_ok without any
        login (SECURITY>PRP-56 MUSS 1, KOORDINATION 25.12.). An ACK counts only after our response with the
        password went out (_pending_key): a challenge alone sets _cli_nonce and proves nothing (SECURITY>PRP-57).
        A NACK counts while any login of ours waits (request, challenge or response); it only sets False.
        B3 (R72 bug hunt): the server refuses a request at once with a NACK, before any challenge ('no handshake',
        'blocked'); dropped, our login waited LOGIN_WAIT_S and blocked the next (auto) login. """
        success = payload == PRP_ACK
        asked = self._cli_nonce is not None or getattr(self, '_login_since', None) is not None
        if self._pending_key is None and (success or not asked):
            log_throttled(logger, logging.WARNING, ('prp_auth_unasked_ack', self._prp_root.uid),
                          f"PRP Auth: login {'ACK' if success else 'NACK'} without our own login request dropped"
                          f" - UID: {self._prp_root.uid}")
            return
        if success:
            logger.info(f"PRP Auth: Login akzeptiert – UID: {self._prp_root.uid}")
            self.admin_sig.set_tx_key(self._pending_key, login=self._pending_login)
            self._state_manager.set_remote('login_ok', True)
        else:
            logger.warning(f"PRP Auth: Login abgelehnt – UID: {self._prp_root.uid}")
            self.admin_sig.set_tx_key(None)
            self._state_manager.set_remote('login_ok', False)
        # Aufräumen
        self._drop_own_login()
        self._pending_login = None

    def _confirm_logout(self):
        """Server: Bestätigt Logout"""
        self._nonces.done(self._srv_nonce)
        self._srv_nonce = None
        self._clear_login()
        self._prp_root.prp_tx(opt_id=PRP_OPT_LOGOUT, tx_flag=False, data=b'', prio=True)
        logger.info(f"PRP Auth: logout confirmed ({self._prp_root.uid})")
        # R34: subscriptions that needed the login (remote monitor, log stream, CLI-ESC) end with it
        try:
            self._state_manager.drop_unallowed()
        except Exception as ex:
            log_throttled(logger, logging.ERROR, 'prp_logout_drop',
                          f"PRP Auth: ending subscriptions after logout failed, all switched off: {ex!r}")
            own = getattr(self._state_manager, 'own', None)
            for key in ('gui_rem_mon', 'cli_rem_mon', 'cli_esc', 'log_stream'):
                if isinstance(own, dict) and key in own:
                    own[key] = False

    def _clear_login(self):
        self._login_gen = self._login_pw_fp = None
        self._state_manager.set_own('login_ok', False)
        self.admin_sig.set_rx_key(None)
        admin = getattr(self._prp_root, 'prp_admin', None)
        if admin is not None and hasattr(admin, 'close_shell'):
            admin.close_shell('logout')            # PRIO 104: no shell without the login (never raises)

    def _finalize_logout(self):
        """Client: Logout abgeschlossen"""
        self._drop_own_login()
        self._state_manager.set_remote('login_ok', False)
        self.admin_sig.set_tx_key(None)
        logger.info(f"PRP Auth: Logout erfolgreich – UID: {self._prp_root.uid}")

    def revoke_admin_login(self):
        """ Server: zu viele falsche Signaturen - Anmeldung beenden (Client muss sich neu anmelden) """
        logger.warning(f"PRP Auth: Admin-Signatur wiederholt falsch, Anmeldung beendet – UID: {self._prp_root.uid}")
        self._confirm_logout()
