"""
R62b (KOORDINATION>TNC-32): facade of the TNC terminal window (berichte/ENTWURF_R62B_TNC_TERM_FASSADE.md). The window
reaches the targets (core/tnc_term_targets.py: a TNC2-EMU port as its local client, a real TNC on a serial KISS port
lent from PoPT) only through these queries and commands:

    query   tncterm.targets()                  -> {port_id: {kind, label, exclusive, occupant, tap, mycalls}}
    query   tncterm.confirm(port_id)           -> [text key, args] to ask before attach, [] = no question
    command tncterm.attach(port_id, token)     the session of this client and token; the answer comes with read
    query   tncterm.read(token, since)         -> {state, seq, data, more, dropped, pending, closed, mode, channel,
                                                    channels, returned}
    command tncterm.send(token, data)          at most SEND_MAX characters (latin-1: one byte per character)
    command tncterm.detach(token)
    command tncterm.tap_start(port_id, token)  read-only copy of the host mode traffic (TNC2-EMU ports)
    query   tncterm.tap_read(token, since)     -> {state, seq, chunks: [[direction, data]], more, dropped, closed,
                                                    mode}
    command tncterm.tap_stop(token)

Rules (KOORDINATION>TNC-32 conditions):
  * admin, local only (area tncterm. in LOCAL_ONLY_PREFIXES): lending ends services and links of a port, the data
    can hold texts of users.
  * A session belongs to the client that opened it (with_client: the id the dispatcher passes, never an argument)
    and its token: another client with the same token gets the reason 'session gone', never an exception. At most
    one session per port (terminal or tap): a second attach is refused with the reason 'busy'.
  * Every read, tap_read and send is a sign of life. A session without one for LEASE_S is ended by the core: the
    serial port goes back to PoPT (also while it is still being lent), the emulator client is released, the tap
    stopped (watchdog thread, runs only while there are sessions).
  * Bounded: send at most SEND_MAX characters a call; what the port sent waits in a ring of at most RING_MAX
    characters per session (older goes first, counted in 'dropped'); an answer carries at most READ_MAX characters
    ('more': the next read follows at once). The reader passes the 'seq' of its last answer as 'since', what it
    got is then forgotten.
  * attach and detach (window, lease, shutdown, port gone) write one audit line each: port id, kind and reason,
    no data (security audit channel, service 'tnc_term').

Thread rule: queries and commands run in the core tasker; the watchdog ends sessions from its own thread. The
session table has one lock, each session its own; the targets are thread safe as they are (LocalTransport, the
lock of SerialTncTarget). Plain data only: text as latin-1 str, messages as [text key, [args]].
Tk-free (Python >= 3.8).
"""
import threading
import time
import weakref
from collections import OrderedDict, deque

from cfg.logger_config import logger
from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import query

SEND_MAX = 1024                 # characters per send
READ_MAX = 16384                # characters per read answer
RING_MAX = 65536                # characters waiting per session (terminal output or tap copy)
LEASE_S = 10.0                  # no read/tap_read/send this long: the core ends the session
WATCH_S = 1.0                   # watchdog round
TOKEN_MAX = 64
SESSIONS_MAX = 32               # sessions of all clients (ended ones until their last read included)
REFUSED_MAX = 16                # refused attach answers kept apart (oldest go first; SECURITY>KOORDINATION-306)

ENCODING = 'latin-1'
GONE = ['t2e_term_session_gone', []]
SERVICE = 'tnc_term'

_clock = time.monotonic         # tests set their own


def _plain_msg(msg) -> list:
    """ (text key, args) -> [key, [args]]; () -> [] """
    if not msg:
        return []
    key, args = msg
    return [str(key), [a if isinstance(a, (int, float, str, bool)) or a is None else str(a) for a in args]]


def _text(data: bytes) -> str:
    return bytes(data or b'').decode(ENCODING)


def _audit(action: str, port_id, kind: str, reason: str):
    """ one line in the security audit channel: port, kind, reason - never data """
    try:
        from core.security import get_security
        get_security().audit(SERVICE, action, port_id=int(port_id), kind=str(kind), reason=str(reason))
    except Exception as ex:     # noqa: the audit never breaks the terminal
        logger.error(f'TNC terminal: audit {action} failed: {ex!r}')


class _Ring:
    """ text chunks with a running sequence number (from 1), bounded in characters """

    def __init__(self, max_chars: int = RING_MAX):
        self.max_chars = int(max_chars)
        self._items = deque()           # (seq, payload, size)
        self._seq = 0
        self._size = 0
        self.dropped = 0

    def put(self, payload, size: int):
        if size <= 0:
            return
        self._seq += 1
        self._items.append((self._seq, payload, size))
        self._size += size
        while self._size > self.max_chars and len(self._items) > 1:
            _seq, _payload, old = self._items.popleft()
            self._size -= old
            self.dropped += old

    def read(self, since: int, limit: int = READ_MAX):
        """ forgets what the reader has (seq <= since); -> (items after since up to limit, seq of the last, more) """
        while self._items and self._items[0][0] <= since:
            _seq, _payload, size = self._items.popleft()
            self._size -= size
        out, used, last = [], 0, since
        for seq, payload, size in self._items:
            if out and used + size > limit:
                return out, last, True
            out.append(payload)
            used += size
            last = seq
        return out, last, False


class _Table:
    """ the sessions of one core (client ids are issued per core) """
    def __init__(self):
        self.sessions = {}          # (client, token) -> _Session
        self.by_port = {}           # port_id -> (client, token) of the session that holds the port
        self.refused = OrderedDict()    # (client, token) -> _Session of a refused attach: told once, bounded,
        #                                 never counted against SESSIONS_MAX (R62b KANN 3)


class _Session:
    def __init__(self, table: _Table, client: str, token: str, port_id: int, kind: str):
        self.table = table
        self.client, self.token, self.port_id, self.kind = client, token, int(port_id), kind
        self.target = None
        self.tap = None
        self.state = 'attaching'        # attaching, open, refused, closed, ended
        self.closed = ()                # (key, args) why it ended
        self.ring = _Ring()
        self.lock = threading.Lock()
        self.last = _clock()
        self.ended = False

    def alive(self):
        self.last = _clock()


_lock = threading.Lock()                # all tables
_tables = weakref.WeakSet()             # the tables of the cores (watchdog)
_watch = {'thread': None}
TABLE_ATTR = 'ui_tncterm_sessions'


def _table(core) -> _Table:
    with _lock:
        table = getattr(core, TABLE_ATTR, None)
        if table is None:
            table = _Table()
            setattr(core, TABLE_ATTR, table)
            _tables.add(table)
        return table


def _check_token(token: str):
    if not token or len(token) > TOKEN_MAX:
        raise ValueError(f'token: 1 to {TOKEN_MAX} characters')


def _get(core, client, token):
    table = _table(core)
    with _lock:
        return table.sessions.get((client, token)) or table.refused.get((client, token))


def _targets(core) -> dict:
    from core.tnc_term_targets import find_targets
    return find_targets(core)


def _end(sess: _Session, reason: str):
    """ ends the session's hold of the port (once): detach the target / stop the tap, free the port, audit """
    with sess.lock:
        if sess.ended:
            return
        sess.ended = True
        target, tap, sess.tap = sess.target, sess.tap, None
        if sess.state in ('attaching', 'open'):
            sess.state = 'ended'
    _free_port(sess)
    try:
        if tap is not None and target is not None:
            target.stop_tap(tap)
        elif target is not None:
            target.detach()
    except Exception as ex:     # noqa: the port side failed - the session is ended anyway
        logger.error(f'Port {sess.port_id}: TNC terminal: ending the session failed: {ex!r}')
    _audit('detach', sess.port_id, sess.kind, reason)


def _free_port(sess: _Session):
    with _lock:
        if sess.table.by_port.get(sess.port_id) == (sess.client, sess.token):
            del sess.table.by_port[sess.port_id]


def _forget(sess: _Session):
    with _lock:
        key = (sess.client, sess.token)
        for place in (sess.table.sessions, sess.table.refused):
            if place.get(key) is sess:
                del place[key]


def expire(core=None, now=None) -> int:
    """ ends and forgets the sessions without a sign of life for LEASE_S (of one core, or of all: the
    watchdog); how many """
    now = _clock() if now is None else now
    tables = [_table(core)] if core is not None else None
    with _lock:
        tables = tables or list(_tables)
        old = [s for table in tables for s in table.sessions.values() if now - s.last > LEASE_S]
        for table in tables:            # refused answers nobody read: forgotten, not counted
            for key in [k for k, s in table.refused.items() if now - s.last > LEASE_S]:
                del table.refused[key]
    for sess in old:
        _end(sess, 'lease')
        _forget(sess)
    return len(old)


def _watchdog():
    while True:
        time.sleep(WATCH_S)
        try:
            expire()
        except Exception as ex:     # noqa: the watchdog must keep running while sessions exist
            logger.error(f'TNC terminal: lease watchdog: {ex!r}')
        with _lock:
            if not any(table.sessions for table in list(_tables)):
                _watch['thread'] = None
                return


def _ensure_watchdog():
    with _lock:
        if _watch['thread'] is None:
            thread = threading.Thread(target=_watchdog, name='tnc_term_lease', daemon=True)
            _watch['thread'] = thread
            thread.start()


def _open_session(core, client, token, port_id, kind):
    """ a new session holding port_id, or the reason it cannot: (session, ()) / (None, (key, args)) """
    key, table = (client, token), _table(core)
    with _lock:
        if key in table.sessions:
            return None, ('t2e_term_session_twice', ())
        if port_id in table.by_port:
            return None, ('t2e_term_busy', (port_id, 'PoPT'))
        if len(table.sessions) >= SESSIONS_MAX:
            return None, ('t2e_term_busy', (port_id, 'PoPT'))
        sess = _Session(table, client, token, port_id, kind)
        table.sessions[key] = sess
        table.by_port[port_id] = key
    _ensure_watchdog()
    return sess, ()


def _refused(core, client, token, port_id, msg):
    """ an attach that did not happen: a session that only tells why (read once, then forgotten) """
    table = _table(core)
    sess = _Session(table, client, token, port_id, '')
    sess.state, sess.closed, sess.ended = 'refused', msg, True
    _keep_refused(sess)


def _keep_refused(sess: _Session):
    """ a refused attach leaves table.sessions; its answer waits apart (at most REFUSED_MAX, oldest go first) """
    key, table = (sess.client, sess.token), sess.table
    with _lock:
        if table.sessions.get(key) is sess:
            del table.sessions[key]
        if key in table.sessions:           # a running session of this client and token stays as it is
            return
        table.refused[key] = sess
        table.refused.move_to_end(key)
        while len(table.refused) > REFUSED_MAX:
            table.refused.popitem(last=False)


# ---------------------------------------------------------------------------------------------- queries

@query('tncterm.targets', role='admin', local_only=True, args={})
def _q_targets(core):
    """ the ports the window can be the terminal of: {port_id: {kind, label, exclusive, occupant, tap, mycalls}};
    label: str, or [text key, args] (a stopped serial port); mycalls: the own calls I takes (DIREWOLF-74) """
    out = {}
    for port_id, target in _targets(core).items():
        label = target.label
        out[int(port_id)] = {'kind': target.kind, 'label': label if isinstance(label, str) else _plain_msg(label),
                             'exclusive': bool(target.exclusive), 'occupant': str(target.occupant() or ''),
                             'tap': bool(target.supports_tap), 'mycalls': list(target.mycalls())}
    return out


@query('tncterm.confirm', role='admin', local_only=True, args={'port_id': int})
def _q_confirm(core, port_id):
    """ [text key, args] the window asks before attach (an exclusive target: PoPT loses the device), [] = none """
    target = _targets(core).get(port_id)
    return _plain_msg(target.confirm_text()) if target is not None and target.exclusive else []


@query('tncterm.read', role='admin', local_only=True, args={'token': str, 'since': (int, 0)}, with_client=True)
def _q_read(core, client, token, since):
    """ output of the session since 'since' and its state (a sign of life); state 'gone': no such session of this
    client (unknown, foreign or expired token) """
    _check_token(token)
    sess = _get(core, client, token)
    if sess is None:
        return {'state': 'gone', 'seq': since, 'data': '', 'more': False, 'dropped': 0, 'pending': [],
                'closed': GONE, 'mode': '', 'channel': 0, 'channels': 0, 'returned': None}
    sess.alive()
    closed_now = False
    with sess.lock:
        target = sess.target
        if target is not None and sess.tap is None and sess.state == 'open':
            text = _text(target.take())
            sess.ring.put(text, len(text))
            if target.closed:
                sess.closed, sess.state = target.closed_message(), 'closed'
                closed_now = not target.exclusive
    if closed_now:
        # DIREWOLF-74: the port side ended the client (port stopped or restarted, a TCP client came first): the
        # port is free at once, with the real reason - before, it stayed held until the lease ended it 10 s later,
        # and every new attach meanwhile was refused 'busy'. A lent serial port is given back by the window's detach
        _end(sess, 'closed')
    with sess.lock:
        chunks, seq, more = sess.ring.read(since)
        answer = {'state': sess.state, 'seq': seq, 'data': ''.join(chunks), 'more': more,
                  'dropped': sess.ring.dropped, 'pending': _plain_msg(target.pending()) if target else [],
                  'closed': _plain_msg(sess.closed), 'mode': str(target.mode()) if target else '',
                  'channel': int(target.channel()) if target else 0,
                  'channels': int(target.channel_count()) if target else 0, 'returned': None}
        returned = getattr(target, 'return_message', None) if sess.ended else None
    if returned is not None:
        result = returned()
        answer['returned'] = None if result is None else _plain_msg(result)
    if sess.state == 'refused' or (sess.ended and (target is None or not target.exclusive
                                                   or answer['returned'] is not None)):
        _forget(sess)        # told once
    return answer


@query('tncterm.tap_read', role='admin', local_only=True, args={'token': str, 'since': (int, 0)},
       with_client=True)
def _q_tap_read(core, client, token, since):
    """ host mode copy of the tap session since 'since': chunks [[direction, data]] (a sign of life) """
    _check_token(token)
    sess = _get(core, client, token)
    if sess is None:
        return {'state': 'gone', 'seq': since, 'chunks': [], 'more': False, 'dropped': 0, 'closed': GONE,
                'mode': ''}
    sess.alive()
    closed_now = False
    with sess.lock:
        tap, target = sess.tap, sess.target
        if tap is not None:
            for direction, data in tap.take():
                text = _text(data)
                sess.ring.put([str(direction), text], len(text))
            if tap.stopped and sess.state == 'open':
                sess.closed, sess.state = ('t2e_term_closed', (sess.port_id,)), 'closed'
                closed_now = True
    if closed_now:
        _end(sess, 'closed')            # DIREWOLF-74: the port free at once (see _q_read)
    with sess.lock:
        chunks, seq, more = sess.ring.read(since)
        dropped = sess.ring.dropped + int(getattr(tap, 'dropped', 0) or 0)
        answer = {'state': sess.state, 'seq': seq, 'chunks': chunks, 'more': more, 'dropped': dropped,
                  'closed': _plain_msg(sess.closed), 'mode': str(target.mode()) if target is not None else ''}
    if sess.state in ('refused', 'ended') or (sess.ended and sess.state == 'closed'):
        _forget(sess)        # told once
    return answer


# ---------------------------------------------------------------------------------------------- commands

@command('tncterm.attach', role='admin', local_only=True, args={'port_id': int, 'token': str}, with_client=True)
def _c_attach(core, client, port_id, token):
    """ the window becomes the terminal of port_id (a serial port: lent from PoPT first, see read 'pending') """
    _check_token(token)
    target = _targets(core).get(port_id)
    if target is None:
        _refused(core, client, token, port_id, ('t2e_term_stopped', (port_id,)))
        return
    sess, why = _open_session(core, client, token, port_id, target.kind)
    if sess is None:
        _refused(core, client, token, port_id, why)
        return
    with sess.lock:
        sess.target = target
        if getattr(target, 'exclusive', False):
            target.on_end = lambda reason, s=sess: _on_target_end(s, reason)
        refused = target.attach()
        if refused:
            sess.state, sess.closed, sess.ended = 'refused', refused, True
        else:
            sess.state = 'open'
    if refused:
        _free_port(sess)
        _keep_refused(sess)
        return
    _audit('attach', port_id, target.kind, 'window')


def _on_target_end(sess: _Session, reason: str):
    """ the port side ended a lent port (PoPT ends): the line is closed already, nothing to give back """
    with sess.lock:
        if sess.ended:
            return
        sess.ended, sess.state, sess.closed = True, 'closed', ('t2e_term_closed', (sess.port_id,))
    _free_port(sess)
    _audit('detach', sess.port_id, sess.kind, reason)


@command('tncterm.send', role='admin', local_only=True, args={'token': str, 'data': str}, with_client=True)
def _c_send(core, client, token, data):
    """ data (latin-1 text, at most SEND_MAX characters) to the target (a sign of life) """
    _check_token(token)
    if len(data) > SEND_MAX:
        raise JobFailed(f'data: at most {SEND_MAX} characters')
    sess = _get(core, client, token)
    if sess is None:
        return
    sess.alive()
    with sess.lock:
        target = sess.target if sess.state == 'open' and sess.tap is None else None
    if target is not None:
        target.send(data.encode(ENCODING, 'replace'))


@command('tncterm.detach', role='admin', local_only=True, args={'token': str}, with_client=True)
def _c_detach(core, client, token):
    """ the window is no longer the terminal; a lent serial port goes back to PoPT """
    _check_token(token)
    sess = _get(core, client, token)
    if sess is None:
        return
    reason = 'closed' if sess.state == 'closed' else 'window'
    _end(sess, reason)
    sess.alive()                        # the window reads the result of the return (lease frees it otherwise)


@command('tncterm.tap_start', role='admin', local_only=True, args={'port_id': int, 'token': str},
         with_client=True)
def _c_tap_start(core, client, port_id, token):
    """ read-only copy of the host mode traffic of a TNC2-EMU port (kept in memory only, bounded) """
    _check_token(token)
    target = _targets(core).get(port_id)
    if target is None or not target.supports_tap:
        _refused(core, client, token, port_id, ('t2e_term_stopped', (port_id,)))
        return
    sess, why = _open_session(core, client, token, port_id, 'tap')
    if sess is None:
        _refused(core, client, token, port_id, why)
        return
    with sess.lock:
        tap = target.start_tap()
        sess.target, sess.tap = target, tap
        sess.state = 'open' if tap is not None else 'refused'
        if tap is None:
            sess.closed, sess.ended = ('t2e_term_stopped', (port_id,)), True
    if tap is None:
        _free_port(sess)
        _keep_refused(sess)
        return
    _audit('attach', port_id, 'tap', 'window')


@command('tncterm.tap_stop', role='admin', local_only=True, args={'token': str}, with_client=True)
def _c_tap_stop(core, client, token):
    """ stops the copy; what is pending is forgotten """
    _check_token(token)
    sess = _get(core, client, token)
    if sess is None:
        return
    _end(sess, 'window')
    _forget(sess)
