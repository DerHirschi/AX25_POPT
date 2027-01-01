"""
UiEvents: the core publishes screen state, user interfaces collect it in their own thread (S1, KOORDINATION>CORE-19).

    events = UiEvents()
    sub = events.subscribe(handler, name='tk')          # handler(kind, fields); owner = the calling thread
    events.publish('alarm', name='dx', on=True)         # any thread, never blocks, never raises
    sub.drain()                                         # in the owner thread: delivers what other threads sent

Rules (thread rule 1/4 of the sketch):
  * The core never calls a user interface, it only publishes.
  * A subscriber's handler runs only in its owner thread: published in that thread it is delivered at once
    (exactly like the direct call it replaces), from any other thread it waits in the subscriber's queue
    until the owner drains it.
  * Fields are plain data (str, int, float, bool, None, lists/tuples/dicts of these), never core or GUI objects.
  * Bounded queues: an overflow is counted and logged once (throttled), never dropped silently.
  * State refreshes listed in COALESCE wait at most once per key in a queue (the refresh reads the current state).
  * After an overflow the subscriber gets one 'resync' event (dropped=n) once its queue is empty: it should read
    the current state again instead of trusting the events it saw (WEB>CORE-5 W2).
  * KINDS is the catalogue of event kinds and their fields; publishing a kind not in it is logged once (W5).
  * A collector in its own thread can block in sub.wait(timeout) instead of polling drain() (W1).

Tk-free, standard library only (Python >= 3.8).
"""
import logging
import threading
import time
from collections import deque

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from core.ui_port.plain import plain
from core.ui_port import leaks
from core.ui_port.roles import may_receive, rank

QUEUE_MAX = 2000            # events waiting per subscriber
DRAIN_BUDGET_S = 0.05       # one drain() call: at most this long (the rest waits for the next round)
DRAIN_MAX = 500             # ... and at most this many events
RESULTS_WAITING_MAX = 2     # job_done with a slow query's result waiting unread per subscription (each <= 192 KiB;
                            # SECURITY>KOORDINATION-261 S3): a further one comes without its result

# Event kinds and their fields (WEB>CORE-5 W5). Fields are plain data. Optional fields in brackets in the comment.
KINDS = {
    'alarm':           ('name', 'on'),                      # [ch_id, text] for name='bell'
    'sysmsg':          ('text', 'target'),                  # target 'monitor'|'qso', [ch_id] for qso; [uid, gen]
                                                            # of the connection it is about (P151)
    'channel_changed': ('what',),                           # 'status'|'buttons'|'channel'
    'livepath':        ('ch_id',),                          # node, port_id, path | reset=True [uid, gen: P151]
    'port_block_hit':  ('port_id',),
    'job_done':        ('name', 'ok', 'error', 'id', 'tag'),    # error: for the sysop, not for end users (W4);
                                                                # the Tk window shows none on purpose; [result]
                                                                # of a slow query: only to client tag (CORE-94);
                                                                # [secret] True: a revealed answer (S4 secret_read)
    'resync':          ('dropped',),                        # only from the bus itself, after an overflow
    'prp':             ('kind', 'uid'),                     # kind 'init'|'remote_mon'|'response', [data] (U3, U6)
    # APRS (U7). Known exception to plain data: the packs carry rx_time as datetime (the Tk monitor needs it).
    # GCV-30: a client's subscription gets them in the APRS wire form (WIRE_KINDS, to_client_wire); the net
    # client turns them back (from_client_wire) - the remote window sees the types of the local one
    'aprs_monitor':    ('pack',),                           # one APRS packet for the monitor
    'aprs_tree':       ('tree', 'pack'),                    # tree 'igate'|'digi'
    'aprs_tab':        ('tab',),                            # tab 'node': node, obj (flat copies, obj may be None)
                                                            # | tab 'igate': call
    'aprs_msg':        ('pack',),                           # message / ack for the message window
    'aprs_ais_changed': (),                                 # the APRS-IS object was built anew
    'save_all':        (),                                  # autosave: the window stores its own state (U3)
    'snapshot_changed': ('name', 'version'),               # S2: a snapshot query has a new version
    'cfg_changed':     ('area', 'version'),                 # S2: an area of the main config changed (coalesced)
    'qso_new':         ('ch_id', 'seq'),                    # S2: the QSO stream of a channel has new entries
    'mon_new':         ('seq',),                            # S2: the monitor stream has new frames
    'pre_changed':     ('ch_id', 'rev', 'by', 'sent'),      # A12: the pre-write text of a channel (pre.get reads it)
    'port_cfg_applied': ('port_id', 'result', 'connections', 'effect', 'keys'),   # S2 + PRIO 157 (effect, keys)
    'bbs_attach_changed': (),                               # S2 (DEV-BBS, PRIO 88): attachment index/pending
    'bbs_changed':     ('what',),                           # S2 (DEV-BBS): forward partners / status changed
    'bbs_msg_saved':   ('mid', 'sent'),                     # S2 (DEV-BBS): answer to bbs.msg_save/msg_send
    'stats_ready':     ('kind', 'provider'),                # S2 (DEV-Statistik): a stats.cached refresh is done
    'station_dump_done': ('call', 'path', 'error'),         # S2: answer to station.dump (local windows only)
    'boxmail_changed': ('own', 'box'),                      # S2 (DEV-BBS, R62b): a box mail list changed
    'cmd_log':         ('row', 'dropped'),                  # PRIO 184 (rest c): a CLI command (cmdlog_ui_port)
    'text_variant':    ('call', 'variant', 'origin'),       # PRIO 184 (rest b1): active station text variant
    'peer_ansi':       ('ch_id',),                          # R82: the peer shows ANSI (A, user DB yes); [uid, gen]
    'charset_auto':    ('call', 'enc'),                     # GCV-55: the charset of a station was found (text)
    'notify_waiting':  ('n',),                              # S3.4b: messages wait for the popup (notify.popup_take)
}

# GCV-30 (KOORDINATION>CORE-GCV30 31.12.): kinds whose fields are not plain data. For a client's subscription
# they travel in the wire form of the APRS queries (ax25aprs/aprs_wire.py: the recipient keys renamed, so the
# leak rule stays strict - 'addresse' is a call, no address; core/ui_port/streams.pack: datetime and bytes
# tagged); core/ui_port/net/client.py turns them back before a handler sees them
WIRE_KINDS = frozenset({'aprs_monitor', 'aprs_tree', 'aprs_tab', 'aprs_msg'})


def to_client_wire(kind: str, fields: dict) -> dict:
    """ the fields of an event for a client's subscription: WIRE_KINDS packed, every other kind as it is.
    TypeError for a value that cannot be packed """
    if kind not in WIRE_KINDS:
        return fields
    from ax25aprs.aprs_wire import to_wire
    from core.ui_port.streams import pack
    return pack(to_wire(fields))


def from_client_wire(kind: str, fields: dict) -> dict:
    """ the way back of to_client_wire (the net client): the local window's types again """
    if kind not in WIRE_KINDS or not isinstance(fields, dict):
        return fields
    from ax25aprs.aprs_wire import from_wire
    from core.ui_port.streams import unpack
    return from_wire(unpack(fields))


def _snapshot_of(name):
    """ snapshot_changed: the registered snapshot query, None for an unknown name (fail-closed) """
    from core.ui_port.queries import SNAPSHOTS     # late: queries is built on top of this module's users
    return SNAPSHOTS.get(name) if isinstance(name, str) else None


# kind -> field that makes up the coalesce key (None: one per kind)
COALESCE = {
    'channel_changed': 'what',
    'port_block_hit': None,
    'cfg_changed': 'area',
    'qso_new': 'ch_id',
    'mon_new': None,
    'bbs_attach_changed': None,
    'bbs_changed': 'what',
    'notify_waiting': None,
}


def coalesce_key(kind: str, fields: dict):
    if kind not in COALESCE:
        return None
    field = COALESCE[kind]
    return kind, (fields.get(field) if field else None)


class Subscription:
    """ One user interface (Tk, web, tests). Built by UiEvents.subscribe(). """

    def __init__(self, handler, name: str, owner: threading.Thread, maxlen: int = QUEUE_MAX, client=None,
                 kinds=None, role=None, origin='net', gate=None, record=None):
        self.handler = handler
        # PRIO 137: the client's ClientRecord - an admin on a safe transport gets its events plain (secret_gate.standing)
        self.record = record
        # PRIO 108 (SECURITY>CORE-106 MUSS 1/2): bus -> its channel_gate(client, ch_id) for a net client below admin
        self._gate = gate
        self.name = str(name)
        # S2: client id of a UiClient (job_done only for its own jobs, tag == client); kinds: filter at the source
        self.client = None if client is None else str(client)
        self.kinds = None if kinds is None else frozenset(kinds)
        # M1 (security review): a client's subscription gets only the kinds its role may see (roles.KIND_ROLE)
        if self.client is not None:
            rank(role)
        self.role = role
        self.origin = 'local' if origin == 'local' else 'net'      # from the client registry (LOCAL_KINDS)
        self.owner = owner
        # live (v.100, 'snapshots' full (2000) for hours): a subscription of the core round itself (the snapshots)
        # belongs to whichever thread beats the core now - R81 moves the beat between the Tk thread and the own
        # core_tasker thread (close the GUI only / it comes back); drain_owned takes it over (UiEvents.subscribe)
        self.follow_round = False
        self.maxlen = int(maxlen)
        self.delivered = 0
        self.dropped = 0
        self.failed = 0
        self._q = deque()
        self._pending = set()           # coalesce keys waiting in _q
        self._lock = threading.Lock()
        self._ready = threading.Event()  # set while events wait (wait())
        self._resync = 0                # events dropped since the last 'resync' event
        self._results = 0               # queued job_done events that carry a result (RESULTS_WAITING_MAX)
        self.active = True

    def __repr__(self):
        return f"Subscription({self.name!r}, waiting={len(self._q)})"

    # ------------------------------------------------------------ publisher side
    def _wants(self, kind: str, fields: dict) -> bool:
        """ S2: filter per subscription at the source; 'resync' always comes """
        if self.kinds is not None and kind not in self.kinds:
            return False
        if self.client is not None and not may_receive(self.role, kind, self.origin):
            return False                    # allow-list per role (M1)
        if kind == 'job_done' and self.client is not None and fields.get('tag') != self.client:
            return False                    # job_done only to the sender's subscription (M3)
        if kind == 'snapshot_changed' and self.client is not None and not self._may_see_snapshot(fields.get('name')):
            return False
        if self.client is not None and self.origin != 'local' and not self._channel_ok(kind, fields):
            return False
        return True

    def _channel_ok(self, kind: str, fields: dict) -> bool:
        """ PRIO 108: a net client below admin gets an event of a channel (any kind with the field ch_id: sysmsg,
        qso_new, alarm of the bell, livepath ...) only for a channel it may read (net_chan); a sysmsg only for a
        QSO of such a channel (the monitor ones and those without a channel stay with admin). Fail closed """
        try:
            if rank(self.role) >= rank('admin'):
                return True
            if kind == 'sysmsg' and (fields.get('target') != 'qso' or 'ch_id' not in fields):
                return False
            if 'ch_id' not in fields:
                return True
            gate = self._gate() if callable(self._gate) else None
            return bool(gate is not None and gate(self.client, fields.get('ch_id')))
        except Exception:       # noqa: BLE001  fail closed: not delivered
            return False

    def _may_see_snapshot(self, name) -> bool:
        """ snapshot_changed to a client that may read the snapshot - the same check as reading it
            (queries.may_read_snapshot: role SECURITY>CORE-36, local_only R66 - open to a network admin as far as
            the net_admin table allows, GCV-26 / KOORDINATION>CORE-GCV26 -, no secret answer to the net). Unknown
            name or role: nobody but local admin """
        if _snapshot_of(name) is None:
            try:
                return self.origin == 'local' and rank(self.role) >= rank('admin')
            except ValueError:
                return False
        from core.ui_port.queries import may_read_snapshot      # late, as _snapshot_of
        return may_read_snapshot(name, self.origin, self.role)

    def _fields_for(self, kind: str, fields: dict) -> dict:
        """ a slow query's result goes only to the asking client (CORE-94): a subscription without a client (the
        Tk collector, the snapshots, a log) gets its job_done without it """
        if kind == 'job_done' and 'result' in fields and self.client is None:
            return {k: v for k, v in fields.items() if k != 'result'}
        return fields

    def _offer(self, kind: str, fields: dict) -> bool:
        if not self._wants(kind, fields):
            return False
        fields = self._fields_for(kind, fields)
        if self.client is not None and kind in WIRE_KINDS:
            try:                            # GCV-30: before the redaction (renamed recipient keys)
                fields = to_client_wire(kind, fields)
            except (TypeError, ValueError) as ex:
                log_throttled(logger, logging.ERROR, ('ui_events_wire', kind),
                              f"UI events: '{kind}' not delivered to client subscriptions: {ex}")
                return False
        if self.client is not None and self.origin != 'local' and not (kind == 'job_done' and fields.get('secret')):
            # S4 (SECURITY>CORE-70 SOLL B): what a network client gets of an event is redacted like an answer (421);
            # a revealed job_done (secret_read) stays as it is. Events have no reveal: ask with a query
            try:
                from core.ui_port import secret_gate
                shown = secret_gate.standing(self.record, self.origin, self.role)     # PRIO 137, read at each event
                fields = shown.out(fields) if shown is not None else leaks.redact_result(fields)
            except Exception as ex:     # noqa: BLE001  fail-closed: an event that cannot be redacted is not sent
                log_throttled(logger, logging.ERROR, ('ui_events_redact', kind),
                              f"UI events: '{kind}' not delivered to a network client: {ex!r}")
                return False
        if self.client is not None:
            # a client's subscription gets a plain copy, made now (R53 security SOLL 1): no live object, and a
            # later change of the published dict cannot reach it; not plain -> not delivered
            try:
                fields = plain(fields)
            except TypeError as ex:
                log_throttled(logger, logging.ERROR, ('ui_events_not_plain', kind),
                              f"UI events: '{kind}' not delivered to client subscriptions: {ex}")
                return False
        key = coalesce_key(kind, fields)
        with self._lock:
            # owner thread: at once, but only if nothing older waits; else it queues behind the older events,
            # so the order of states stays (alarm on from a worker, then off from Tk: off must win; GUI-2>CORE-1)
            inline = threading.current_thread() is self.owner and not self._q and not self._resync
        if inline:
            self._deliver(kind, fields)
            return True
        with self._lock:
            if key is not None and key in self._pending:
                return True
            carries = kind == 'job_done' and fields.get('result') is not None
            if carries and self._results >= RESULTS_WAITING_MAX:
                fields = dict(fields, ok=False, result=None,
                              error=f'result not delivered: {self._results} earlier results not read yet')
                carries = False
            if len(self._q) >= self.maxlen:
                self.dropped += 1
                self._resync += 1
                dropped = self.dropped
                self._ready.set()           # the resync waits for its collector, too
            else:
                self._q.append((kind, fields, key))
                if key is not None:
                    self._pending.add(key)
                if carries:
                    self._results += 1
                self._ready.set()
                return True
        log_throttled(logger, logging.WARNING, ('ui_events_full', self.name),
                      f"UI events: queue of '{self.name}' full ({self.maxlen}), '{kind}' dropped "
                      f"({dropped} dropped so far) - is its collector still running?")
        return False

    # ------------------------------------------------------------ owner side
    def waiting(self) -> int:
        return len(self._q)

    def has_work(self) -> bool:
        """ events queued or a resync still to deliver (GUI-2>CORE-1: a resync must not wait for the next event) """
        return bool(self._q or self._resync)

    def wait(self, timeout: float = None) -> bool:
        """ A collector in its own thread: blocks until events wait (True) or timeout (False). Then drain() """
        return self._ready.wait(timeout)

    def drain(self, budget_s: float = DRAIN_BUDGET_S, max_n: int = DRAIN_MAX) -> int:
        """ Owner thread: delivers queued events in order; stops after budget_s / max_n (at least one event) """
        if threading.current_thread() is not self.owner:
            log_throttled(logger, logging.ERROR, ('ui_events_foreign_drain', self.name),
                          f"UI events: drain of '{self.name}' from thread "
                          f"'{threading.current_thread().name}', owner is '{self.owner.name}': not drained")
            return 0
        deadline = time.monotonic() + budget_s
        n = 0
        while n < max_n:
            with self._lock:
                if not self._q:
                    self._ready.clear()     # under the lock: an _offer after this sets it again
                    resync, self._resync = self._resync, 0
                    if not resync:
                        break
                    kind, fields = 'resync', {'dropped': resync}
                else:
                    kind, fields, key = self._q.popleft()
                    if key is not None:
                        self._pending.discard(key)
                    if kind == 'job_done' and fields.get('result') is not None:
                        self._results = max(0, self._results - 1)
            self._deliver(kind, fields)
            n += 1
            if time.monotonic() >= deadline:
                break
        return n

    def _deliver(self, kind: str, fields: dict):
        if not self.active:
            return
        try:
            self.handler(kind, fields)
            self.delivered += 1
        except Exception as ex:
            self.failed += 1
            log_throttled(logger, logging.ERROR, ('ui_events_handler', self.name, kind),
                          f"UI events: '{self.name}' failed on '{kind}': {ex!r}", exc_info=True)

    def stats(self) -> dict:
        return {'name': self.name, 'owner': self.owner.name, 'waiting': len(self._q),
                'delivered': self.delivered, 'dropped': self.dropped, 'failed': self.failed}


class UiEvents:
    """ The bus. publish() from any thread; subscribers collect in their own thread. """

    def __init__(self, maxlen: int = QUEUE_MAX):
        self._maxlen = int(maxlen)
        self._subs = ()                 # copy on write: publish() reads it without a lock
        # PRIO 108: channel_gate(client, ch_id) -> may this client see the channel (the core sets net_chan.readable);
        # None: a net client below admin gets no event of a channel at all (fail closed)
        self.channel_gate = None
        self._lock = threading.Lock()
        self.published = 0

    def subscribe(self, handler, name: str = 'ui', owner: threading.Thread = None, client=None,
                  kinds=None, role=None, origin='net', record=None, follow_round: bool = False) -> Subscription:
        """ client: a UiClient's id (issued by the core) - it gets job_done only of its own jobs (tag == client),
        and only the kinds its role may see (role required, roles.KIND_ROLE); kinds: only these kinds reach it
        (resync always). Without client: an in-process collector (the Tk window), every kind """
        sub = Subscription(handler, name, owner or threading.current_thread(), self._maxlen, client=client,
                           kinds=kinds, role=role, origin=origin, gate=lambda: self.channel_gate, record=record)
        # follow_round: drained by the core round (drain_owned) in whichever thread it runs - never a client's
        sub.follow_round = bool(follow_round) and client is None
        with self._lock:
            self._subs = self._subs + (sub,)
        logger.info(f"UI events: '{sub.name}' subscribed (thread '{sub.owner.name}')")
        return sub

    def unsubscribe(self, sub: Subscription):
        sub.active = False
        with self._lock:
            self._subs = tuple(s for s in self._subs if s is not sub)

    def subscribers(self) -> tuple:
        return self._subs

    def publish(self, kind: str, /, **fields) -> int:
        # kind is positional only: an event may have a field named 'kind' (prp, aprs_tree; PRP>CORE-3)
        """ Any thread, never blocks on a user interface, never raises. Returns the number of subscribers reached.
        Field values are handed over as they are (no copy): a list or dict must not be changed after publish. """
        self.published += 1
        if kind not in KINDS:
            log_throttled(logger, logging.WARNING, ('ui_events_kind', kind),
                          f"UI events: kind '{kind}' is not in core/ui_port/events.KINDS")
        n = 0
        for sub in self._subs:
            try:
                n += sub._offer(kind, fields)
            except Exception as ex:     # pragma: no cover - _offer handles its own errors
                log_throttled(logger, logging.ERROR, ('ui_events_publish', kind),
                              f"UI events: publish '{kind}' failed: {ex!r}", exc_info=True)
        return n

    def drain_owned(self, budget_s: float = DRAIN_BUDGET_S, skip=()) -> int:
        """ Drains every subscriber owned by the calling thread (the core tasker in the Tk thread), except those
        in skip (drained by their own collector, U8b) """
        me = threading.current_thread()
        for sub in self._subs:
            if sub.follow_round and sub.owner is not me and not any(sub is s for s in skip):
                logger.info(f"UI events: '{sub.name}' follows the core round to thread '{me.name}' "
                            f"(was '{getattr(sub.owner, 'name', '?')}')")
                sub.owner = me          # the beat moved (R81): its queue is this thread's now
        return sum(sub.drain(budget_s) for sub in self._subs
                   if sub.owner is me and not any(sub is s for s in skip) and sub.has_work())

    def stats(self) -> list:
        return [sub.stats() for sub in self._subs]
