"""
R63 (KOORDINATION>TNC): facade of the mesh chat console window ('mesh_chat', gui/mesh/guiMeshChat.py). The window
reaches the mesh ports and the chat log of the text bridges only through these queries and the one command:

    query   meshchat.ports()                         -> [[port_id, name, connected, bridge_on]]
    query   meshchat.dest_calls(port_id)             -> [call]: the port's table bridge_nodes
    query   meshchat.chunk_info(port_id, text)       -> [bytes, packets, bytes per packet]
    query   meshchat.since(cursor, limit)            -> {entries, cursor, gap, more}
    command meshchat.send(port_id, text, dest_call)  -> job_done.result: a SEND_* key (mesh_chat_const.py)

Rules (KOORDINATION>TNC R63 conditions):
  * local only (area meshchat. in LOCAL_ONLY_PREFIXES): the log holds texts of users. Reading: viewer, sending:
    operator.
  * The feed of meshchat.since is a ring in the core, bounded in entries (FEED_MAX) and in bytes (FEED_BYTES): the
    oldest go first. Each entry has a sequence number; the reader passes the cursor of its last answer. A cursor
    the ring no longer holds (too old, or from before a restart) is no error: the answer starts at the oldest entry
    and says gap=True. An answer carries at most SINCE_MAX entries ('more': read again at once).
  * The chat log calls the feed's listener in the port thread; it only stores (one lock). Nothing calls back into
    the GUI: the window reads with meshchat.since from its Tk loop.
  * meshchat.send: at most TEXT_MAX bytes and SEND_RATE_N sends of one client in SEND_RATE_S (with_client: the id
    the dispatcher passes). Refused sends answer SEND_TOO_LONG / SEND_RATE, they never reach the port. One audit
    line per send (security audit channel, service 'mesh_chat'): port, channel or direct, bytes, result ('error'
    if it raised) - never the text or the call. Entries go out without control characters, peer at most PEER_MAX.

Thread rule: queries and the command run in the core tasker. Plain data only. Tk-free (Python >= 3.8).
"""
import threading
import time
import weakref
from collections import deque

from cfg.logger_config import logger
from ax25.ax25_ports.mesh.mesh_chat_const import (
    SEND_EMPTY,
    SEND_RATE,
    SEND_RATE_N,
    SEND_RATE_S,
    SEND_TOO_LONG,
    TEXT_MAX,
)
from core.ui_port.commands import command
from core.ui_port.queries import query

FEED_MAX = 500                  # entries in the core's ring
FEED_BYTES = 262144             # bytes (texts UTF-8 plus ENTRY_COST each) in the ring
ENTRY_COST = 96                 # bytes counted for the fields of an entry besides its text
SINCE_MAX = 200                 # entries of one answer
RATE_CLIENTS_MAX = 64           # clients whose sends are counted (the oldest go first)
SERVICE = 'mesh_chat'
PEER_MAX = 16                   # characters of a peer (call or node id) in an answer
ENTRY_TEXT_MAX = 1000           # characters of a text in an answer
SEND_ERROR = 'error'            # audit result of a send that raised

_clock = time.monotonic         # tests set their own


class Feed:
    """ the core's ring of chat entries with sequence numbers, fed by the chat log's listener (port thread) """

    def __init__(self, log, maxlen: int = FEED_MAX, max_bytes: int = FEED_BYTES):
        self._lock = threading.Lock()
        self._items = deque()       # (seq, entry, cost)
        self._bytes = 0
        self._seq = 0
        self._maxlen = maxlen
        self._max_bytes = max_bytes
        with self._lock:
            for entry in log.lines():
                self._append(entry)
        log.add_listener(self._on_entry)

    @staticmethod
    def _cost(entry: dict) -> int:
        return len(str(entry.get('text', '')).encode('utf-8', 'replace')) + ENTRY_COST

    def _append(self, entry: dict):
        self._seq += 1
        cost = self._cost(entry)
        self._items.append((self._seq, dict(entry), cost))
        self._bytes += cost
        while self._items and (len(self._items) > self._maxlen or self._bytes > self._max_bytes):
            self._bytes -= self._items.popleft()[2]

    def _on_entry(self, entry: dict):
        # port thread: only store
        with self._lock:
            self._append(entry)

    def since(self, cursor: int, limit: int = SINCE_MAX) -> tuple:
        """ (entries after cursor, new cursor, gap, more); cursor 0: from the oldest, no gap """
        limit = max(1, min(int(limit), SINCE_MAX))
        with self._lock:
            oldest = self._items[0][0] if self._items else self._seq + 1
            gap = cursor > 0 and (cursor < oldest - 1 or cursor > self._seq)
            start = oldest - 1 if gap or cursor <= 0 else cursor
            newer = [(seq, entry) for seq, entry, _cost in self._items if seq > start]
            last = self._seq
        out = newer[:limit]
        return [dict(entry) for _seq, entry in out], (out[-1][0] if out else last), gap, len(newer) > limit

    def stats(self) -> tuple:
        with self._lock:
            return len(self._items), self._bytes, self._seq


_feeds = weakref.WeakKeyDictionary()     # chat log -> Feed
_feeds_lock = threading.Lock()


def _chat_log():
    from ax25.ax25_ports.mesh.text_bridge import get_chat_log
    return get_chat_log()


def feed_of(log=None) -> Feed:
    """ the feed of a chat log (the one of all mesh ports by default); made at the first read """
    log = log if log is not None else _chat_log()
    with _feeds_lock:
        feed = _feeds.get(log)
        if feed is None:
            feed = _feeds[log] = Feed(log)
        return feed


def _model(core):
    """ the core's MeshChatModel without a listener: ports, tables and sending of the CLI MESH """
    from ax25.ax25_ports.mesh.chat_model import MeshChatModel
    return MeshChatModel(core, chat_log=_chat_log())


def _clean(value, limit: int) -> str:
    """ text of a mesh entry for the window: no control characters (tab and line breaks become a space), bounded """
    out = ''.join(' ' if ch in '\t\r\n' else ch for ch in str(value or '')
                  if ch in '\t\r\n' or (ord(ch) >= 32 and not 0x7f <= ord(ch) < 0xa0))
    return out[:limit]


def _plain_entry(entry: dict, ports: dict) -> dict:
    """ an entry of the log for the window: plain fields, the peer's call resolved by the port's table """
    from ax25.ax25_ports.mesh.chat_model import call_of
    from ax25.ax25_ports.mesh.config import BROADCAST_ID
    port = ports.get(entry.get('port_id'))
    node = str(entry.get('node', '') or '')
    if entry.get('dir') == 'tx':
        peer = '' if node == BROADCAST_ID else (call_of(port, node) or node)
    else:
        peer = str(entry.get('call', '') or '') or call_of(port, node) or node
    return {'time': float(entry.get('time', 0.0) or 0.0), 'port_id': entry.get('port_id'),
            'dir': 'tx' if entry.get('dir') == 'tx' else 'rx', 'peer': _clean(peer, PEER_MAX),
            'text': _clean(entry.get('text', ''), ENTRY_TEXT_MAX),
            'direct': bool(entry.get('direct'))}


@query('meshchat.ports', role='viewer', local_only=True, args={})
def _ports(core):
    """ [[port_id, name, connected, bridge_on]] of all mesh ports """
    return [[int(pid), str(name), bool(up), bool(bridge)] for pid, name, up, bridge in _model(core).ports()]


@query('meshchat.dest_calls', role='viewer', local_only=True, args={'port_id': int})
def _dest_calls(core, port_id):
    """ [call]: the calls of the port's table bridge_nodes """
    return [str(call) for call in _model(core).dest_calls(port_id)]


@query('meshchat.chunk_info', role='viewer', local_only=True, args={'port_id': int, 'text': (str, '')})
def _chunk_info(core, port_id, text=''):
    """ [bytes, packets, bytes per packet] of a text for the port's backend """
    return [int(v) for v in _model(core).chunk_info(port_id, str(text)[:TEXT_MAX * 4])]


@query('meshchat.since', role='viewer', local_only=True, args={'cursor': (int, 0), 'limit': (int, SINCE_MAX)})
def _since(core, cursor=0, limit=SINCE_MAX):
    """ {entries, cursor, gap, more}: the chat entries after cursor (gap: older than the ring, from its start) """
    from ax25.ax25_ports.mesh.chat_model import mesh_ports
    entries, new_cursor, gap, more = feed_of().since(int(cursor), int(limit))
    ports = mesh_ports(core) if entries else {}
    return {'entries': [_plain_entry(entry, ports) for entry in entries], 'cursor': int(new_cursor),
            'gap': bool(gap), 'more': bool(more)}


class _Rate:
    """ sends per client in a sliding window (bounded number of clients) """

    def __init__(self):
        self._lock = threading.Lock()
        self._hits = {}

    def take(self, client: str, now: float) -> bool:
        with self._lock:
            hits = self._hits.pop(client, None) or deque()
            while hits and hits[0] <= now - SEND_RATE_S:
                hits.popleft()
            self._hits[client] = hits                   # newest last: the oldest client goes first
            while len(self._hits) > RATE_CLIENTS_MAX:
                self._hits.pop(next(iter(self._hits)))
            if len(hits) >= SEND_RATE_N:
                return False
            hits.append(now)
            return True


_rate = _Rate()


def _audit(port_id, direct: bool, size: int, result: str):
    """ one line in the security audit channel: port, channel or direct, bytes, result - never text or call """
    try:
        from core.security import get_security
        get_security().audit(SERVICE, 'send', port=port_id, to='direct' if direct else 'channel', size=size,
                             result=result)
    except Exception as ex:     # noqa: the audit never stops a send answer
        logger.warning(f'Mesh chat: audit failed: {ex!r}')


@command('meshchat.send', role='operator', local_only=True, result=True, with_client=True,
         args={'port_id': int, 'text': str, 'dest_call': (str, '')})
def _send(core, client, port_id, text, dest_call=''):
    """ the text to the port's channel (dest_call '') or to a call of its table bridge_nodes; a SEND_* key """
    text = str(text or '').strip()
    size = len(text.encode('utf-8', 'replace'))
    direct = bool(str(dest_call or '').strip())
    result = SEND_ERROR
    try:
        if not text:
            result = SEND_EMPTY
        elif size > TEXT_MAX:
            result = SEND_TOO_LONG
        elif not _rate.take(str(client), _clock()):
            result = SEND_RATE
        else:
            result = _model(core).send(port_id, text, str(dest_call or '')[:16])
    finally:
        _audit(port_id, direct, size, result)       # also when the send raised: result 'error'
    return result
