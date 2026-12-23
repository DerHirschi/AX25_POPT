"""
Text bridge of a mesh port: chat text of the mesh (phone apps) <-> local console and a converse channel.
Tk free (B-0049): the console is a bounded chat log with listeners; a GUI or CLI view reads it.

Who may use the bridge (user decision N46, rights list L21, reviews R18/R19): only nodes of the sysop's local
table 'bridge_nodes' of the port config {'!0000abcd': 'MD1ABC'} whose callsign is in the UserDB, and only if
remote access is allowed for it (global switch, global and port block list, 'blocked' in the UserDB, see
call_blocked). Names from the mesh apps and calls seen in AX.25 frames are free to choose: they give no rights.
This identifies, it does not authenticate (same trust level as an AX.25 source address).

Limits: per sender and in total (lines per window, port config), over-long text is cut, converse output to the
mesh is split into UTF-8 chunks. Refusals go to the security system (service 'meshtastic', no IP) as events
'not_allowed' and 'rate_limit'. Message texts are user data: never logged.

Directions:
    mesh broadcast on the port's channel  -> console
    mesh direct message to our node       -> console and (if enabled) converse channel, one converse login per
                                             sender (idle logout); converse lines -> direct message to the sender
    sysop (console)                       -> mesh broadcast or direct message (send_text)
"""
import logging
import re
import threading
import time
from collections import OrderedDict, deque

from ax25.ax25_ports.mesh.codec import split_utf8
from ax25.ax25_ports.mesh.config import BROADCAST_ID, UNKNOWN_NODE
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

SERVICE = 'meshtastic'
MAX_TEXT = 500                  # bytes of one received mesh text that are used
REFUSED_SEEN_MAX = 256
BLOCKED_REPORT_SEC = 60.0        # one call_blocked event per call and minute (R41 S6, DEV-Security)
REFUSE_NOT_ALLOWED = 'not_allowed'
REFUSE_BLOCKED = 'blocked'
CHUNK = 200                     # bytes per mesh text packet sent by the bridge
CHAT_LOG_MAX = 300
CONVERSE_COMMANDS = ('who', 'w', 'quit', 'q', 'bye', 'help', 'h', 'channel', 'c', 'join', 'j')
QUIT_COMMANDS = ('quit', 'q', 'bye')
_CALL_RE = re.compile(r'^[A-Z0-9]{1,3}[0-9][A-Z0-9]{0,3}[A-Z](-([0-9]|1[0-5]))?$')


def looks_like_call(text: str) -> bool:
    return bool(_CALL_RE.match(str(text or '').upper()))


def clean_text(data: bytes) -> str:
    """ Mesh payload -> one line of text: UTF-8, control characters removed, at most MAX_TEXT bytes. """
    text = bytes(data[:MAX_TEXT]).decode('utf-8', 'ignore')
    return ''.join(ch if ch >= ' ' or ch == '\t' else ' ' for ch in text).strip()


class RateLimiter:
    """ Sliding window: at most per_key lines per key and total lines of all keys within window seconds. """

    def __init__(self, per_key: int, total: int, window: float, clock=time.monotonic):
        self.per_key, self.total, self.window = int(per_key), int(total), float(window)
        self._clock = clock
        self._keys = {}
        self._all = deque()
        self._lock = threading.Lock()

    def allow(self, key) -> str:
        """ '' = allowed (and counted), else 'sender' or 'total'. """
        now = self._clock()
        with self._lock:
            self._prune(self._all, now)
            hits = self._keys.get(key)
            if hits is not None:
                self._prune(hits, now)
                if not hits:
                    del self._keys[key]
                    hits = None
            if hits is not None and len(hits) >= self.per_key:
                return 'sender'
            if len(self._all) >= self.total:
                return 'total'
            self._keys.setdefault(key, deque()).append(now)
            self._all.append(now)
            if len(self._keys) > 1024:          # bounded: forget the quietest keys
                for old in [k for k, v in self._keys.items() if not v][:256]:
                    del self._keys[old]
            return ''

    def _prune(self, hits: deque, now: float):
        while hits and hits[0] <= now - self.window:
            hits.popleft()


class MeshChatLog:
    """ Console of the mesh text bridge: bounded history + listeners (GUI/CLI), thread safe. """

    def __init__(self, maxlen: int = CHAT_LOG_MAX):
        self._lines = deque(maxlen=maxlen)
        self._listeners = []
        self._lock = threading.Lock()

    def add(self, port_id: int, direction: str, node: str, call: str, text: str, direct: bool):
        entry = dict(time=time.time(), port_id=port_id, dir=direction, node=node, call=call, text=text, direct=direct)
        with self._lock:
            self._lines.append(entry)
            listeners = list(self._listeners)
        for listener in listeners:
            try:
                listener(dict(entry))
            except Exception as ex:
                logger.error(f'Mesh chat log: listener failed: {ex!r}', exc_info=True)

    def lines(self, port_id=None) -> list:
        with self._lock:
            return [dict(e) for e in self._lines if port_id is None or e['port_id'] == port_id]

    def add_listener(self, listener):
        with self._lock:
            if listener not in self._listeners:
                self._listeners.append(listener)

    def remove_listener(self, listener):
        with self._lock:
            if listener in self._listeners:
                self._listeners.remove(listener)


_CHAT_LOG = MeshChatLog()


def get_chat_log() -> MeshChatLog:
    """ The one console of all mesh ports (for GUI/CLI views). """
    return _CHAT_LOG


class MeshConverseUser:
    """ Converse handle of one mesh sender (the engine keys users by handle). """

    def __init__(self, bridge, node: str, call: str, now: float):
        self.bridge = bridge
        self.node = node
        self.call = call
        self.last_input = now
        self.to_call_str = call          # read by converse helpers that expect a connection-like handle

    def sink(self, data: bytes):
        self.bridge.converse_output(self, data)

    def __repr__(self):
        return f'MeshConverseUser({self.call}, {self.node})'


def _flag(entry) -> bool:
    return entry is not None and bool(getattr(entry, 'blocked', False))


def call_blocked(call: str, user_db, global_rights=None) -> bool:
    """ Remote access check of PoPT for a mesh sender (rights list L21, review R19 S-M1), the same rules as
    RightsManager.is_remote_access_allowed(): the global switch remote_access_allowed, the global block list
    (call or base call) and 'blocked' on the base or SSID entry of the user DB. The block part uses
    UserDB.rights_manager.blocked_reason() once it exists (feature/userdb, board B-0140); until then the same
    rules here. Fails closed on errors. """
    call = str(call or '').upper()
    base = call.split('-')[0]
    try:
        if global_rights is None:
            from cfg.popt_config import POPT_CFG
            global_rights = POPT_CFG.global_rights
        if not (global_rights or {}).get('remote_access_allowed', True):
            return True         # remote access switched off globally: no mesh sender either
        from UserDB import rights_manager
        reason_fn = getattr(rights_manager, 'blocked_reason', None)
        if reason_fn is not None:
            return bool(reason_fn(call, user_db=user_db, global_rights=global_rights))
        block_list = {str(c).upper() for c in (global_rights or {}).get('block_list', []) or []}
        if call in block_list or base in block_list:
            return True
        return _flag(user_db.get_entry(base, add_new=False)) or _flag(user_db.get_entry(call, add_new=False))
    except Exception as ex:
        logger.error(f'Mesh text bridge: block check for a sender failed: {ex!r}')
        return True


class TextBridge:
    def __init__(self, port_id: int, cfg: dict, send_fn, user_db=None, converse_getter=None, security_getter=None,
                 block_getter=None, chat_log: MeshChatLog = None, clock=time.monotonic,
                 chunk: int = CHUNK, blocked_fn=None):
        """
        send_fn(payload: bytes, dest: str) -> bool        queue one mesh text packet (never blocks)
        user_db                                            object with get_entry(call, add_new=False)
        converse_getter() -> LocalConverse or None        (bridge_login / bridge_input / bridge_logout)
        security_getter() -> security API (core.security.get_security); also reads the call block list of
                             this port (call_match, R41 S6: patterns like 'MD2*')
        block_getter() -> {call: state} of this port      (POPT_CFG block list: exact entries, read first, so
                             they work without the security system too - like AX25 and Telnet)
        chunk                                              bytes per text packet of the backend
        blocked_fn(call, user_db) -> bool                  PoPT block check (default call_blocked)
        """
        self.port_id = port_id
        self.cfg = dict(cfg)
        self._send = send_fn
        self._user_db = user_db
        self._converse_getter = converse_getter or (lambda: None)
        self._security_getter = security_getter
        self._block_getter = block_getter or (lambda: {})
        self._blocked_fn = blocked_fn or call_blocked
        self.chat_log = chat_log if chat_log is not None else get_chat_log()
        self._clock = clock
        self._chunk = max(16, int(chunk))
        window = cfg.get('bridge_rate_window', 60)
        self._rx_limit = RateLimiter(cfg.get('bridge_rate_lines', 3), cfg.get('bridge_total_lines', 20), window,
                                     clock)
        self._tx_limit = RateLimiter(cfg.get('bridge_total_lines', 20), cfg.get('bridge_total_lines', 20), window,
                                     clock)
        self._users = {}                 # node -> MeshConverseUser
        self._lock = threading.Lock()    # _users (converse output comes from other port threads)
        self.stats = dict(rx=0, rx_refused=0, rx_limited=0, to_console=0, to_converse=0, tx=0, tx_limited=0,
                          tx_failed=0)
        self._refused_seen = OrderedDict()      # node -> time of the last not_allowed event (bounded)
        self._blocked_seen = OrderedDict()      # call -> time of the last call_blocked event (bounded)

    # ------------------------------------------------------------------ identity and rights
    def resolve_call(self, node: str) -> str:
        """ Callsign of a mesh sender: ONLY the sysop's local table bridge_nodes (rights list L21, review R18
        S1/S5). Names of the mesh apps and calls seen in AX.25 frames are free to choose: they give no rights.
        The placeholder of an anonymous sender never gets a call. """
        if not node or node == UNKNOWN_NODE:
            return ''
        return (self.cfg.get('bridge_nodes') or {}).get(node, '')

    def _refusal(self, call: str) -> str:
        """ '' = allowed, REFUSE_BLOCKED = port block list hit (reported as call_blocked), REFUSE_NOT_ALLOWED
        = anything else (no bridge_nodes entry, not in the UserDB, global block check). """
        if not call or self._user_db is None:
            return REFUSE_NOT_ALLOWED
        try:
            if self._user_db.get_entry(call, add_new=False) is None:
                return REFUSE_NOT_ALLOWED
        except Exception as ex:
            logger.error(f'Port {self.port_id}: mesh text bridge: UserDB lookup failed: {ex!r}')
            return REFUSE_NOT_ALLOWED
        state, entry = self._call_match(call)           # block list of this port (exact or pattern)
        if state:
            self._report_call_blocked(call, state, entry)
            return REFUSE_BLOCKED
        if self._blocked_fn(call, self._user_db):      # global block list, 'blocked' in the user DB
            return REFUSE_NOT_ALLOWED
        return ''

    def _call_match(self, call: str) -> tuple:
        """ (state, entry) of the port's call block list (R41 S6): exact entries from POPT_CFG first (also
        without the security system, DEV-Security SOLL), then sec.call_match for patterns. Like the API itself
        a failure counts as 'not blocked' (logged): the global block check after it stays fail-closed. """
        try:
            blocked = self._block_getter() or {}        # exact call or base call first (POPT_CFG)
            for key in (call, call.split('-')[0]):
                state = int(blocked.get(key, 0) or 0)
                if state:
                    return state, key
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('mesh_bridge_block_list', self.port_id),
                          f'Port {self.port_id}: mesh text bridge: port block list not readable: '
                          f'{type(ex).__name__}')
        if self._security_getter is None:
            return 0, ''
        try:
            state, entry = self._security_getter().call_match(self.port_id, call)     # patterns
            return int(state or 0), str(entry or '')
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('mesh_bridge_call_match', self.port_id),
                          f'Port {self.port_id}: mesh text bridge: call block list not readable: '
                          f'{type(ex).__name__}')
            return 0, ''

    def _report_call_blocked(self, call: str, state: int, entry: str):
        """ Block list hit -> security event 'call_blocked' (like ax25Port), at most one per call and
        BLOCKED_REPORT_SEC: a text flood on the mesh must not fill the event list (DEV-Security). """
        now = self._clock()
        last = self._blocked_seen.pop(call, None)
        if last is not None and now - last < BLOCKED_REPORT_SEC:
            self._blocked_seen[call] = last
            return
        self._blocked_seen[call] = now
        while len(self._blocked_seen) > REFUSED_SEEN_MAX:
            self._blocked_seen.popitem(last=False)
        detail = dict(call=call, action='ignore' if state == 1 else 'reject')
        if '*' in entry or '?' in entry:
            detail['pattern'] = entry                   # the hit counts at the pattern entry
        self._report('call_blocked', **detail)

    def _first_in_window(self, node: str) -> bool:
        now = self._clock()
        window = self.cfg.get('bridge_rate_window', 60)
        last = self._refused_seen.pop(node, None)
        first = last is None or now - last >= window
        self._refused_seen[node] = now if first else last
        while len(self._refused_seen) > REFUSED_SEEN_MAX:
            self._refused_seen.popitem(last=False)
        return first

    def _count(self, rx: int = 0, tx: int = 0):
        """ Byte counter of the security statistics (service 'meshtastic', no IP). """
        if self._security_getter is None:
            return
        try:
            self._security_getter().count(SERVICE, '', rx=rx, tx=tx, port_id=self.port_id)
        except Exception as ex:
            logger.debug(f'Port {self.port_id}: mesh text bridge: security count: {ex!r}')

    def _report(self, kind: str, **detail):
        if self._security_getter is None:
            return
        try:
            detail = {key: str(value)[:12] for key, value in detail.items()}     # short details only (Security)
            self._security_getter().report(SERVICE, '', kind, port_id=self.port_id, **detail)
        except Exception as ex:
            logger.debug(f'Port {self.port_id}: mesh text bridge: security report: {ex!r}')

    # ------------------------------------------------------------------ mesh -> PoPT (port thread)
    def on_text(self, pkt):
        self.stats['rx'] += 1
        text = clean_text(pkt.payload)
        if not text:
            return
        call = self.resolve_call(pkt.from_id)
        refusal = self._refusal(call)
        if refusal:
            self.stats['rx_refused'] += 1
            # public channels: one event per node and window; a block list hit was reported as call_blocked
            if refusal == REFUSE_NOT_ALLOWED and self._first_in_window(pkt.from_id):
                self._report('not_allowed', node=pkt.from_id, call=call or '-')
            return
        limited = self._rx_limit.allow(pkt.from_id)
        if limited:
            self.stats['rx_limited'] += 1
            self._report('rate_limit', node=pkt.from_id, call=call, reason=limited)
            return
        self._count(rx=len(pkt.payload))
        direct = not pkt.broadcast
        if self.cfg.get('bridge_console'):
            self.stats['to_console'] += 1
            self.chat_log.add(self.port_id, 'rx', pkt.from_id, call, text, direct)
        if direct and self.cfg.get('bridge_converse'):
            self._to_converse(pkt.from_id, call, text)

    def _to_converse(self, node: str, call: str, text: str):
        converse = self._converse_getter()
        if converse is None:
            return
        now = self._clock()
        with self._lock:
            user = self._users.get(node)
        if user is None:
            user = MeshConverseUser(self, node, call, now)
            channel = int(self.cfg.get('converse_channel', 0))
            # the converse bridge API checks the block list itself (fail-closed, CONVERSE>MESHTASTIC-2);
            # False (blocked, double login, closed) is not explained to the sender
            if not converse.bridge_login(user, call, user.sink, channel=channel, encoding='UTF-8', bridge='mesh'):
                return
            with self._lock:
                self._users[node] = user
            logger.info(f'Port {self.port_id}: mesh text bridge: {call} joined converse channel {channel}')
        user.last_input = now
        if text.startswith('/'):
            command = text[1:].split(' ')[0].lower()
            if command not in CONVERSE_COMMANDS:
                user.sink(b'*** Command not available over the mesh.\r')
                return
        self.stats['to_converse'] += 1
        if not converse.bridge_input(user, text.encode('utf-8')):
            self._drop_user(node, logout=False)

    # ------------------------------------------------------------------ PoPT -> mesh (any thread)
    def converse_output(self, user: MeshConverseUser, data: bytes):
        """ One converse delivery -> as few mesh packets as fit: its lines joined with '\\n' and cut into
        chunks (Fehlerjagd R42 F3). Converse wraps at the user's width (80): one packet per screen line would
        cost airtime and the line budget. Control characters (bell) are dropped. """
        text = bytes(data).decode('utf-8', 'replace').replace('\n', '\r')
        lines = []
        for line in text.split('\r'):
            line = ''.join(ch for ch in line if ch >= ' ' or ch == '\t').strip()
            if line:
                lines.append(line)
        if lines:
            self._send_text('\n'.join(lines), user.node)

    def send_text(self, text: str, dest: str = BROADCAST_ID) -> bool:
        """ Sysop console -> mesh. False if refused (limit, device). """
        text = str(text or '').strip()
        if not text:
            return False
        ok = self._send_text(text, dest)
        if ok:
            self.chat_log.add(self.port_id, 'tx', dest, '', text, dest != BROADCAST_ID)
        return ok

    def _send_text(self, text: str, dest: str) -> bool:
        """ Text -> chunks. The first refused chunk (limit, queue full, device gone) ends the text: the rest
        would arrive with a gap in the middle (Fehlerjagd R42 F4). """
        for chunk in split_utf8(text, self._chunk):
            if self._tx_limit.allow(dest):
                self.stats['tx_limited'] += 1
                return False
            if not self._send(chunk, dest):
                self.stats['tx_failed'] += 1
                return False
            self.stats['tx'] += 1
            self._count(tx=len(chunk))
        return True

    # ------------------------------------------------------------------ housekeeping (port thread)
    def tick(self):
        idle = float(self.cfg.get('bridge_idle_logout', 1800))
        now = self._clock()
        with self._lock:
            gone = [node for node, user in self._users.items() if now - user.last_input > idle]
        for node in gone:
            self._drop_user(node, logout=True, reason='/quit idle')

    def _drop_user(self, node: str, logout: bool, reason: str = '/quit'):
        with self._lock:
            user = self._users.pop(node, None)
        if user is None or not logout:
            return
        converse = self._converse_getter()
        if converse is not None:
            converse.bridge_logout(user, reason)

    def converse_users(self) -> list:
        with self._lock:
            return [dict(call=u.call, node=u.node) for u in self._users.values()]

    def shutdown(self):
        with self._lock:
            nodes = list(self._users)
        for node in nodes:
            self._drop_user(node, logout=True, reason='/quit shutdown')
