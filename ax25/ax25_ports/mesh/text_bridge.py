"""
Text bridge of a mesh port: chat text of the mesh (phone apps) <-> local console and a converse channel.
Tk free (B-0049): the console is a bounded chat log with listeners; a GUI or CLI view reads it.

Who may use the bridge (user decision N46, analysis §4.4): only senders whose callsign is in the UserDB and not
blocked on this port. The callsign of a mesh node comes from (first match wins)
    1. the manual table 'bridge_nodes' of the port config   {'!0000abcd': 'MD1ABC'}
    2. AX.25 frames this node sent over the port (learned node table)
    3. the first word of the node's long name, if it looks like a callsign (ham mode sets it to the call)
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
import re
import threading
import time
from collections import OrderedDict, deque

from ax25.ax25_ports.mesh.codec import split_utf8
from ax25.ax25_ports.mesh.config import BROADCAST_ID, UNKNOWN_NODE
from cfg.logger_config import logger

SERVICE = 'meshtastic'
MAX_TEXT = 500                  # bytes of one received mesh text that are used
REFUSED_SEEN_MAX = 256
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


class TextBridge:
    def __init__(self, port_id: int, cfg: dict, send_fn, user_db=None, converse_getter=None, security_getter=None,
                 block_getter=None, node_call_getter=None, chat_log: MeshChatLog = None, clock=time.monotonic,
                 chunk: int = CHUNK):
        """
        send_fn(payload: bytes, dest: str) -> bool        queue one mesh text packet (never blocks)
        user_db                                            object with get_entry(call, add_new=False)
        converse_getter() -> LocalConverse or None        (engine property)
        security_getter() -> security API (core.security.get_security)
        block_getter() -> {call: state} of this port      (POPT_CFG block list)
        node_call_getter(node) -> call learned from AX.25 frames of this node ('' if none)
        chunk                                              bytes per text packet of the backend
        """
        self.port_id = port_id
        self.cfg = dict(cfg)
        self._send = send_fn
        self._user_db = user_db
        self._converse_getter = converse_getter or (lambda: None)
        self._security_getter = security_getter
        self._block_getter = block_getter or (lambda: {})
        self._node_call_getter = node_call_getter or (lambda node: '')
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
                          tx_failed=0, converse_refused=0)
        self._refused_seen = OrderedDict()      # node -> time of the last not_allowed event (bounded)

    # ------------------------------------------------------------------ identity and rights
    def resolve_call(self, node: str, long_name: str = '', manual_only: bool = False) -> str:
        """ Callsign of a mesh sender: bridge_nodes, else the call of its AX.25 frames, else (only with
        bridge_trust_names) the first word of its free-text name. manual_only: bridge_nodes only (converse). """
        if not node or node == UNKNOWN_NODE:
            return ''           # anonymous sender: no callsign, no rights (review R18 S1)
        manual = (self.cfg.get('bridge_nodes') or {}).get(node, '')
        if manual or manual_only:
            return manual
        learned = self._node_call_getter(node)
        if learned:
            return learned
        if not self.cfg.get('bridge_trust_names'):
            return ''           # names are free text, anyone can claim a call (review R18 S5)
        first = str(long_name or '').strip().split(' ')[0].upper() if long_name else ''
        return first if looks_like_call(first) else ''

    def sender_allowed(self, call: str) -> bool:
        if not call or self._user_db is None:
            return False
        try:
            if self._user_db.get_entry(call, add_new=False) is None:
                return False
        except Exception as ex:
            logger.error(f'Port {self.port_id}: mesh text bridge: UserDB lookup failed: {ex!r}')
            return False
        blocked = self._block_getter() or {}
        base = call.split('-')[0]
        return not (blocked.get(call) or blocked.get(base))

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
    def on_text(self, pkt, long_name: str = ''):
        self.stats['rx'] += 1
        text = clean_text(pkt.payload)
        if not text:
            return
        call = self.resolve_call(pkt.from_id, long_name)
        if not self.sender_allowed(call):
            self.stats['rx_refused'] += 1
            if self._first_in_window(pkt.from_id):          # public channels: one event per node and window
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
            converse_call = self.resolve_call(pkt.from_id, long_name, manual_only=True)
            if converse_call and self.sender_allowed(converse_call):
                self._to_converse(pkt.from_id, converse_call, text)
            else:
                self.stats['converse_refused'] += 1

    def _to_converse(self, node: str, call: str, text: str):
        converse = self._converse_getter()
        engine = getattr(converse, 'engine', None)
        if engine is None:
            return
        now = self._clock()
        with self._lock:
            user = self._users.get(node)
        if user is None:
            user = MeshConverseUser(self, node, call, now)
            channel = int(self.cfg.get('converse_channel', 0))
            if not engine.login(user, call, user.sink, encoding='UTF-8', channel=channel):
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
        if not engine.on_line(user, text.encode('utf-8')):
            self._drop_user(node, logout=False)

    # ------------------------------------------------------------------ PoPT -> mesh (any thread)
    def converse_output(self, user: MeshConverseUser, data: bytes):
        text = bytes(data).decode('utf-8', 'replace').replace('\n', '\r')
        for line in text.split('\r'):
            line = line.strip()
            if line:
                self._send_text(line, user.node)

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
        ok = True
        for chunk in split_utf8(text, self._chunk):
            if self._tx_limit.allow(dest):
                self.stats['tx_limited'] += 1
                return False
            if self._send(chunk, dest):
                self.stats['tx'] += 1
                self._count(tx=len(chunk))
            else:
                self.stats['tx_failed'] += 1
                ok = False
        return ok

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
        engine = getattr(self._converse_getter(), 'engine', None)
        if engine is not None:
            engine.logout(user, reason)

    def converse_users(self) -> list:
        with self._lock:
            return [dict(call=u.call, node=u.node) for u in self._users.values()]

    def shutdown(self):
        with self._lock:
            nodes = list(self._users)
        for node in nodes:
            self._drop_user(node, logout=True, reason='/quit shutdown')
