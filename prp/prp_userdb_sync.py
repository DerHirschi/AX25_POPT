"""
PRP transport for the user DB sync UDS1 (OPT 29, PRIO 91 S3e; spec doc/protokolle/userdb_sync.md 3.1/3.2, prp.md).

One OPT 29 frame carries exactly one UDS1 message, at most 2048 bytes on the wire (prp_wire_len), uncompressed
(UDS1 compresses itself), in the stream queue. There is no PRP ACK and no answer frame: the UDS1 messages (REQ,
DATA parts, NAK) are the whole dialogue. The extra cost on the wire is the plain PRP frame: 7 bytes plus escaping.

The link to the sync hub (UserDB/sync/hub.py) exists only while
- the peer is PoPT with at least PRP_VER_USERDB_SYNC (handshake), and
- there is a PRP login between the two stations: the peer logged in here (own 'login_ok') or we logged in there
  (remote 'login_ok').
Nothing runs in the background: the hub sends only when the local sysop starts a fetch or offer, or to answer the
partner. A received message counts as from a sysop (sysop_ok) only if the peer logged in here and has the PRP
right userdb_sync (level admin, refused while remote control is locked). A REQ (the peer wants our data) needs
exactly that. Our own login at the peer (remote login_ok) never counts alone: with it only the DATA/NAK answering
our own running fetch count, and an unasked offer (DATA) only from a partner with a key (the signature
decides). The hub
itself still checks the partner list, the key and the ranges. An error in any check counts as no (B-0318).
"""
import logging
import time
import weakref

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from prp.prp_const import PRP_OPT_USERDB_SYNC, PRP_VER_USERDB_SYNC, PRP_VER_UDS1_Z3, PRP_FNC_USERDB_SYNC, \
    PRP_USERDB_SYNC_MAX, PRP_USERDB_SYNC_WIRE_MAX, PRP_FRAME_OVERHEAD, PRP_FEND, PRP_FESC

HUB_TICK_S = 5.0        # hub timeouts (120 s) checked this often while a link is up


def prp_wire_len(payload: bytes) -> int:
    """ Bytes of the OPT 29 frame for this UDS1 message on the wire: head 7 (flag, OPT, length, CRC) plus the
    payload, each 0x8D/0x8F counted twice (escaping, prp.md 2.1). Pure, for DEV-UserDB to cut its parts so that
    prp_wire_len(part) <= PRP_USERDB_SYNC_WIRE_MAX (KOORDINATION 25.12.). """
    data = bytes(payload or b'')
    return PRP_FRAME_OVERHEAD + len(data) + data.count(PRP_FEND) + data.count(PRP_FESC)


def _version_tuple(text: str) -> tuple:
    return tuple(int(part) for part in str(text).split('.'))


def remote_supports_uds1_z3(remote_identy) -> bool:
    """ UDS1 z=3 (dictionary 3, userdb_sync.md 2.4) only towards PoPT from PRP_VER_UDS1_Z3; error, None or other
        software -> False (the partner gets z=1/z=2, as before) """
    if remote_identy is None or not str(getattr(remote_identy, 'software', '')).startswith('PoPT'):
        return False
    try:
        return _version_tuple(str(remote_identy.version)) >= _version_tuple(PRP_VER_UDS1_Z3)
    except (ValueError, AttributeError, TypeError):
        return False


def remote_supports_userdb_sync(remote_identy) -> bool:
    """ Older PoPT and other programs know no OPT 29: they get nothing. Error -> False. """
    if remote_identy is None or not str(getattr(remote_identy, 'software', '')).startswith('PoPT'):
        return False
    try:
        return _version_tuple(str(remote_identy.version)) >= _version_tuple(PRP_VER_USERDB_SYNC)
    except (ValueError, AttributeError, TypeError):
        return False


def is_request(payload: bytes) -> bool:
    """ the peer asks for our data (UDS1 REQ); a broken or unknown message counts as a request (fail closed) """
    words = bytes(payload or b'')[:16].split(b' ', 2)
    return len(words) < 2 or words[0] != b'UDS1' or words[1] not in (b'DATA', b'NAK')


def _default_hub():
    from UserDB.sync.hub import get_hub     # late: the UserDB package is not needed for PRP without sync
    return get_hub()


# R66 bug hunt: the hub keeps one sender per partner call. With two PRP links to the same partner (two ports,
# AXIP and RF) the second one overwrote the first one's sender, and closing either tore the other one down.
# Now the first link owns the partner in its hub until it goes down; a second link only hands frames to the hub.
# (id(hub), partner) -> PRPUserDBSync; weak: a link that is gone owns nothing
_OWNERS = weakref.WeakValueDictionary()


class PRPUserDBSync:
    """ OPT 29 on one PRP link. task() runs in the PRP tasker, handle_rx() for every OPT 29 frame. """

    def __init__(self, prp_root, hub_fn=None, clock=time.monotonic):
        self._prp_root  = prp_root
        self._hub_fn    = hub_fn or _default_hub
        self._clock     = clock
        self._linked    = ''            # partner call the hub has a sender for, '' = none
        self._last_tick = 0.0

    # ------------------------------------------------------------------ state
    def _uid(self) -> str:
        return str(getattr(self._prp_root, 'uid', '?'))

    def _partner(self) -> str:
        return str(getattr(self._prp_root, 'to_call_str', '') or '').strip().upper()

    def _own_call(self) -> str:
        conn = getattr(self._prp_root, 'connection', None)
        return str(getattr(conn, 'my_call_str', '') or '').strip().upper()

    def _states(self):
        return self._prp_root.prp_state_manager

    def peer_z3(self) -> bool:
        try:
            return remote_supports_uds1_z3(self._states().get_remote('stat_identy'))
        except Exception:           # fail closed: z=1/z=2 only, the link itself stays
            return False

    def peer_supported(self) -> bool:
        try:
            return remote_supports_userdb_sync(self._states().get_remote('stat_identy'))
        except Exception as ex:     # fail closed: unknown peer = no OPT 29
            log_throttled(logger, logging.WARNING, ('prp_uds_identy', self._uid()),
                          f"PRP [{self._uid()}]: peer identity unreadable, no user DB sync: {ex!r}")
            return False

    def _peer_logged_in(self) -> bool:
        """ the peer proved the password here (own login_ok, through the auth handler) """
        try:
            return self._prp_root.prp_auth.login_valid() is True
        except Exception as ex:     # fail closed
            log_throttled(logger, logging.WARNING, ('prp_uds_login', self._uid()),
                          f"PRP [{self._uid()}]: login state unreadable, no user DB sync: {ex!r}")
            return False

    def _we_logged_in(self) -> bool:
        """ we logged in at the peer (remote login_ok: the peer acknowledged our password) """
        try:
            return self._states().get_remote('login_ok') is True
        except Exception as ex:     # fail closed
            log_throttled(logger, logging.WARNING, ('prp_uds_login', self._uid()),
                          f"PRP [{self._uid()}]: login state unreadable, no user DB sync: {ex!r}")
            return False

    def _peer_right(self) -> bool:
        try:
            allowed = self._prp_root.prp_rights.is_function_allowed(self._partner(), PRP_FNC_USERDB_SYNC) is True
        except Exception as ex:     # fail closed (B-0318)
            log_throttled(logger, logging.WARNING, ('prp_uds_right', type(ex).__name__),
                          f"PRP [{self._uid()}]: right {PRP_FNC_USERDB_SYNC} unreadable, refused: {ex!r}")
            return False
        if not allowed:
            self._log_right_refused()
        return allowed

    def _log_right_refused(self):
        """ R83-2 D2: why the logged in partner has no right userdb_sync here - the call checked (the call at the
            link), its level and where it comes from (own entry, base call, default), the login. No secret. """
        call = self._partner()
        try:
            rights = self._prp_root.prp_rights
            level, custom = rights._get_user_level(call)
            base, entry = rights._rights_entries(call)
            source = 'own entry' if entry is not None and entry is not base and getattr(entry, 'rights', None) \
                else ('base call' if getattr(base, 'rights', None) else 'default level')
            auth = self._prp_root.prp_auth.is_authenticated(call) is True
            why = f"level {'custom' if custom else level} ({source}), PRP login {'yes' if auth else 'no'}"
        except Exception as ex:     # the refusal stands; only the reason is not known
            why = f"reason unreadable ({type(ex).__name__})"
        log_throttled(logger, logging.WARNING, ('prp_uds_right_refused', self._uid()),
                      f"PRP [{self._uid()}]: user DB sync refused for {call}: "
                      f"right {PRP_FNC_USERDB_SYNC} missing - {why}")

    def link_ok(self) -> bool:
        """ OPT 29 may run on this link now: peer version and a PRP login in either direction """
        if not self.peer_supported():
            return False
        return self._peer_logged_in() or self._we_logged_in()

    def _answer_or_signed(self, payload: bytes) -> bool:
        """ Our login there (remote login_ok) never counts alone: DATA/NAK count with it only as the answer to
        our own running fetch (hub waits for it), and an unasked DATA only from a
        partner with a key (the signature decides). An unasked offer without a key needs the peer's login here
        (SECURITY>PRP-56 SOLL 1): remote login_ok is the peer's word and proves nobody's identity. Error -> no. """
        if not self._linked:
            # a second PRP link to the partner (SECURITY>PRP-59 KANN 3a): our fetch runs on the first link,
            # so no answer path here, only the peer's login on this link counts (sysop_ok)
            return False
        hub = self._hub()
        try:
            if hub.link_state(self._linked).get('state') in ('requested', 'receiving'):
                return True                                 # the answer (DATA or NAK) to our own fetch
            if not bytes(payload or b'')[:10] == b'UDS1 DATA ':
                return False                                # an unasked NAK: our login there is not enough
            return hub.partners.get(self._linked).get('key_set') is True
        except Exception as ex:     # fail closed (B-0318)
            log_throttled(logger, logging.WARNING, ('prp_uds_offer_state', self._uid()),
                          f"PRP [{self._uid()}]: sync state unreadable, offer needs the login here: {ex!r}")
            return False

    def sysop_ok(self, payload: bytes = b'') -> bool:
        if not is_request(payload) and self._we_logged_in() and self._answer_or_signed(payload):
            return True
        return self._peer_logged_in() and self._peer_right()

    # ------------------------------------------------------------------ hub
    def _hub(self):
        try:
            return self._hub_fn()
        except Exception as ex:     # no hub: no sync on this link, PRP goes on
            log_throttled(logger, logging.WARNING, ('prp_uds_hub', type(ex).__name__),
                          f"PRP [{self._uid()}]: user DB sync not available: {ex!r}")
            return None

    def send(self, data: bytes) -> bool:
        """ the hub's sender for this link: one UDS1 message = one OPT 29 frame, stream queue. Never silent: a
        message not sent returns False to the hub (it ends its answer with the reason 'send') and logs. """
        if not self._linked or not self.link_ok():
            log_throttled(logger, logging.WARNING, ('prp_uds_tx_nolink', self._uid()),
                          f"PRP [{self._uid()}]: user DB sync message not sent: no OPT 29 link (login, version)")
            return False
        data = bytes(data or b'')
        if not data or len(data) > PRP_USERDB_SYNC_MAX or prp_wire_len(data) > PRP_USERDB_SYNC_WIRE_MAX:
            # TESTWACHE r64: a part cut too large was dropped without a word; it is a bug of the cutting side
            log_throttled(logger, logging.ERROR, ('prp_uds_tx_size', self._uid()),
                          f"PRP [{self._uid()}]: user DB sync message of {len(data)} bytes "
                          f"({prp_wire_len(data)} on the wire, max {PRP_USERDB_SYNC_WIRE_MAX}) not sent")
            return False
        return self._prp_root.prp_tx(PRP_OPT_USERDB_SYNC, True, data, prio=False, compress=False) is not False

    def _set_link(self, up: bool):
        hub = self._hub()
        partner = self._partner() if up else self._linked
        if hub is None or not partner:
            self._linked = ''
            return
        key = (id(hub), partner)
        owner = _OWNERS.get(key)
        if owner is not None and owner is not self:
            self._linked = ''
            if up:
                log_throttled(logger, logging.INFO, ('prp_uds_second', self._uid()),
                              f"PRP [{self._uid()}]: user DB sync with {partner} stays on its first PRP link")
            return                      # down: the other link still owns the partner, leave its sender alone
        try:
            if up:
                if self.peer_z3():      # z3= only when on: a hub (or stand-in) without it still links
                    hub.set_link(partner, self.send, self._own_call(), z3=True)
                else:
                    hub.set_link(partner, self.send, self._own_call())
                self._linked = partner
                _OWNERS[key] = self
            else:
                self._linked = ''
                _OWNERS.pop(key, None)
                hub.link_down(partner)
        except Exception as ex:     # the hub never raises by contract; if it does, the link stays down here
            self._linked = ''
            log_throttled(logger, logging.WARNING, ('prp_uds_link', self._uid()),
                          f"PRP [{self._uid()}]: user DB sync link not set: {ex!r}")

    def task(self):
        """ PRP tasker: follow login and handshake; check the hub's timeouts while linked. Never raises. """
        try:
            up = self.link_ok()
            if up and not self._linked:
                self._set_link(True)
            elif self._linked and (not up or self._linked != self._partner()):
                self._set_link(False)
            if self._linked:
                self._tell_login()
                now = self._clock()
                if now - self._last_tick >= HUB_TICK_S:
                    self._last_tick = now
                    hub = self._hub()
                    tick = getattr(hub, 'tick', None)
                    if callable(tick):
                        tick()
        except Exception as ex:     # never stop the PRP tasker
            log_throttled(logger, logging.WARNING, ('prp_uds_task', self._uid()),
                          f"PRP [{self._uid()}]: user DB sync task failed: {ex!r}")

    def _tell_login(self):
        """ R83-2 D3: the hub learns whether we are logged in at the partner (the window's not-partner text) """
        hub = self._hub()
        tell = getattr(hub, 'set_login', None)
        if callable(tell):
            tell(self._linked, self._we_logged_in())

    def close(self):
        """ link closed or logout: nothing half received is applied (hub.link_down). Never raises. """
        if self._linked:
            self._set_link(False)

    # ------------------------------------------------------------------ RX
    def handle_rx(self, tx: bool, payload: bytes):
        """ one OPT 29 frame. Dropped without answer: a response flag, no PRP login, an old peer, too large. """
        if not tx:
            return
        payload = bytes(payload or b'')
        if not payload or len(payload) > PRP_USERDB_SYNC_MAX:
            log_throttled(logger, logging.WARNING, ('prp_uds_rx_size', self._uid()),
                          f"PRP [{self._uid()}]: user DB sync frame of {len(payload)} bytes dropped")
            return
        if not self.link_ok():
            log_throttled(logger, logging.WARNING, ('prp_uds_rx_nolink', self._uid()),
                          f"PRP [{self._uid()}]: user DB sync frame without PRP login dropped")
            return
        if not self._linked:
            self._set_link(True)
        hub = self._hub()
        if hub is None:
            return
        partner = self._linked
        if not partner:
            # a second PRP link to a partner whose first link owns it: the frame still goes to the hub (the
            # answer leaves on the first link), with this link's own login check
            partner = self._partner()
            owner = _OWNERS.get((id(hub), partner)) if partner else None
            if owner is None or owner is self:
                return
        try:
            hub.on_payload(partner, payload, self.sysop_ok(payload))
        except Exception as ex:     # the hub never raises by contract
            log_throttled(logger, logging.WARNING, ('prp_uds_rx', self._uid()),
                          f"PRP [{self._uid()}]: user DB sync frame not handled: {ex!r}")
