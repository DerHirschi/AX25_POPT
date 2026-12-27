"""
PRIO 104 K2: session key and tags of the shell (plan §1/§8, SECURITY>PRP-29). No encryption: content stays
readable on the air, the tag only proves the origin.

    KS  = HMAC-SHA256(shell_key, "PRP-SHELL|v1|" ‖ SHA256(password) ‖ nonce ‖ client ‖ "|" ‖ server)
    TAG = HMAC-SHA256(KS, "PRP-SHELL-TAG|v1|" ‖ direction ‖ op ‖ counter(4, BE)
                          ‖ (00 | 01 ‖ request counter(4, BE)) ‖ data)[0:6]

- shell_key: 16 bytes of the pair admin call <-> own station (keys.py), generated at one end, pasted at the other (D.3).
- SHA256(password), nonce: of the PRP login of this connection; the nonce comes from the server, new random
  bytes (os.urandom(16)) per login; any other length gives no key. So KS is new per login, and both - key AND
  password - are needed.
- client, server: exact calls with SSID, upper case.
- direction b'C>S' (requests) / b'S>C' (answers); an answer also binds the counter of its request.
- Counters per session only (KS is new per login): no counter file. Each side counts its own sends from 1;
  a received counter must be above the last one. SIG_MAX_FAILS wrong tags close the signer (the session and
  the login end).
"""
import hashlib
import hmac
import logging
import threading

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

KS_LABEL      = b'PRP-SHELL|v1|'
TAG_LABEL     = b'PRP-SHELL-TAG|v1|'
TAG_LEN       = 6
CTR_MAX       = 0xFFFFFFFF
SIG_MAX_FAILS = 3
NONCE_LEN     = 16           # exactly the login nonce of spec 3.2 (SECURITY>PRP-64 SOLL 3)
TO_SERVER     = b'C>S'
TO_CLIENT     = b'S>C'


def _call(call) -> bytes:
    return str(call or '').strip().upper().encode('ascii', 'replace')


def derive_session_key(shell_key: bytes, pw_hash: bytes, nonce: bytes, client, server) -> bytes:
    """ ValueError for missing parts: no key without all of them """
    shell_key, pw_hash, nonce = bytes(shell_key or b''), bytes(pw_hash or b''), bytes(nonce or b'')
    if len(shell_key) != 16 or len(pw_hash) != 32 or len(nonce) != NONCE_LEN:
        raise ValueError('shell key, password hash or nonce missing')
    client, server = _call(client), _call(server)
    if not client or not server or client == server:
        raise ValueError('two different calls needed')
    return hmac.new(shell_key, KS_LABEL + pw_hash + nonce + client + b'|' + server, hashlib.sha256).digest()


def make_tag(ks: bytes, direction: bytes, op: int, counter: int, data: bytes, req_counter=None) -> bytes:
    msg = bytearray(TAG_LABEL)
    msg += bytes(direction) + bytes((int(op) & 0xFF,))
    msg += (int(counter) & CTR_MAX).to_bytes(4, 'big')
    if req_counter is None:
        msg += b'\x00'
    else:
        msg += b'\x01' + (int(req_counter) & CTR_MAX).to_bytes(4, 'big')
    msg += bytes(data or b'')
    return hmac.new(bytes(ks), bytes(msg), hashlib.sha256).digest()[:TAG_LEN]


class ShellSigner:
    """ one side of one session. side 'client' signs C>S and checks S>C, 'server' the other way round.
    Any error in verify(): False (fail closed). """

    def __init__(self, ks: bytes, side: str):
        if side not in ('client', 'server'):
            raise ValueError('side')
        self._ks = bytes(ks)
        self._tx_dir = TO_SERVER if side == 'client' else TO_CLIENT
        self._rx_dir = TO_CLIENT if side == 'client' else TO_SERVER
        self._lock = threading.Lock()
        self._tx_ctr = 0
        self._rx_last = 0
        self.fails = 0
        self.closed = False

    def sign(self, op: int, data: bytes, req_counter=None) -> tuple:
        """ -> (counter, tag); RuntimeError when closed or the counter is used up """
        with self._lock:
            if self.closed:
                raise RuntimeError('shell signer closed')
            if self._tx_ctr >= CTR_MAX:
                self.closed = True
                raise RuntimeError('counter used up')
            self._tx_ctr += 1
            return self._tx_ctr, make_tag(self._ks, self._tx_dir, op, self._tx_ctr, data, req_counter)

    def verify(self, op: int, counter: int, data: bytes, tag: bytes, req_counter=None) -> bool:
        """ True only for a valid tag with a counter above the last one. A wrong tag counts; after
        SIG_MAX_FAILS the signer is closed. An old counter with a valid tag (replay) counts too. """
        try:
            with self._lock:
                if self.closed:
                    return False
                want = make_tag(self._ks, self._rx_dir, op, counter, data, req_counter)
                if not isinstance(counter, int) or not hmac.compare_digest(want, bytes(tag or b'')) \
                        or counter <= self._rx_last or counter > CTR_MAX:
                    self._fail()
                    return False
                self._rx_last = counter
                return True
        except Exception as ex:
            log_throttled(logger, logging.WARNING, ('prp_shell_verify', type(ex).__name__),
                          f"PRP shell: tag check failed ({type(ex).__name__}), refused")
            with self._lock:
                self._fail()
            return False

    def _fail(self):
        self.fails += 1
        if self.fails >= SIG_MAX_FAILS:
            self.closed = True


def open_signer(admin_sig, side: str, client, server, store=None):
    """ the signer of a new shell session, or None (no login, no shell key, any error: no shell).
    admin_sig: AdminSigner of the PRP connection; side 'server' (the admin is logged in here) or 'client'. """
    try:
        login = admin_sig.shell_login(side)
        if not login:
            return None
        if store is None:
            from prp.prp_shell.keys import get_shell_store
            store = get_shell_store()
        key = store.key(client, server)
        if key is None:
            return None
        pw_hash, nonce = login
        return ShellSigner(derive_session_key(key, pw_hash, nonce, client, server), side)
    except Exception as ex:
        log_throttled(logger, logging.WARNING, ('prp_shell_open_sig', type(ex).__name__),
                      f"PRP shell: no session key ({type(ex).__name__}), no shell")
        return None
