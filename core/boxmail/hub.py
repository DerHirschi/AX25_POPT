"""
Box mail hub of the core (R62b BBS-146, Fern-GUI S2): the observer and the stores of core.boxmail live in the core
process, the GUI reads over the facade (core/boxmail/boxmail_ui_port.py) and is told by the event boxmail_changed.

    attach(core)                    the core's start: one hub, its switch read from the config
    boxmail_link_end(conn)          the end of a connection (GCV-59): queued behind its last data; its channel is
                                    closed then - full rows kept, the cut line after the last line end dropped
    boxmail_tap(conn, kind, data)   the connections' QSO RX/TX path (kind 'RX' / 'TX', data bytes): while the hub
                                    is off or not attached only one flag check; on: one append to a bounded queue
                                    (Q_MAX items, Q_BYTES_MAX bytes; a drop is counted and logged throttled);
                                    never raises
    tick()                          the core's 1 s round: decodes and parses the queue in its order, settles
                                    finished reads, follows the switch
    detach()                        the core's end

The switch is the GUI parameter gui_parm_boxmail_on (missing = on): read in tick, not per frame. Stored as before:
data/userdata/<CALL>/boxmail (core.boxmail.store, same files and paths). Only boxes we connected to are observed (an
incoming station is no box, security hunt r42). boxmail_changed carries own and box only, no text, at most once
per CHANGED_GAP_S per box (the GUI reads the box again then).
Thread rule: the tap runs in the port / L4 thread and only appends; decoding and parsing run in tick (core tasker),
the reads in the worker: one lock around the observer and the stores, one short lock for the queue. Tk-free (Python >= 3.8).
"""
import codecs
import logging
import os
import threading
import time
from collections import deque

from cfg.cfg_fnc import is_safe_call_dirname
from cfg.constant import CFG_data_path, CFG_usertxt_path
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from core.boxmail.box_const import box_key
from core.boxmail.observer import BoxMailObserver
from core.boxmail.store import BoxMailStore, root_for

CFG_KEY = 'gui_parm_boxmail_on'
CHANGED_GAP_S = 2.0             # boxmail_changed: at most once per box in this time
Q_MAX = 2000                    # tap items waiting for the tick (about 2 s of busy QSO data)
Q_BYTES_MAX = 4 * 1024 * 1024   # ... and their bytes (SECURITY>BBS-59 K2: big L4 packets)
PENDING_MAX = 64                # boxes waiting for their boxmail_changed

_HUB = None                     # the attached hub; None = the tap does nothing


def _cfg_enabled() -> bool:
    from cfg.popt_config import POPT_CFG
    return POPT_CFG.get_guiPARM_main_param_by_key(CFG_KEY) is not False


def _publish_of(core):
    events = getattr(core, 'ui_events', None)
    publish = getattr(events, 'publish', None)
    return publish if callable(publish) else (lambda kind, **fields: 0)


class BoxMailHub:
    def __init__(self, enabled=_cfg_enabled, publish=None, store_for=None, clock=time.monotonic):
        self._enabled = enabled
        self._publish = publish or (lambda kind, **fields: 0)
        self._clock = clock
        self._lock = threading.RLock()
        self._stores = {}
        self._store_for = store_for or self._make_store
        self._seen = 0
        self._last_sent = {}            # (own, box) -> clock of the last boxmail_changed
        self._pending = {}              # (own, box) -> True: a change waiting for its gap
        self.on = False
        self._q_lock = threading.Lock()
        self._q = deque()
        self._q_bytes = 0
        self._decoders = {}                 # channel -> ((own, box, encoding), {rx: incremental decoder}) GCV-58
        self.dropped = 0                    # tap items dropped because the queue was full
        self.observer = BoxMailObserver(self.store_for, enabled=lambda: self.on)
        self.refresh_switch()

    # ------------------------------------------------------------------ stores
    def _make_store(self, own: str):
        root = root_for(own)
        return BoxMailStore(root) if root else None

    def store_for(self, own_call: str):
        own = str(own_call or '').upper()
        with self._lock:
            if own not in self._stores:
                self._stores[own] = self._store_for(own)
            return self._stores[own]

    # ------------------------------------------------------------------ switch
    def refresh_switch(self):
        try:
            self.on = bool(self._enabled())
        except Exception as ex:      # noqa: BLE001 - a config read must not stop the hub's round
            log_throttled(logger, logging.WARNING, 'boxmail_hub_switch', f"Box mail: switch not read: {ex!r}")

    # ------------------------------------------------------------------ feeding (port thread)
    def feed(self, conn, kind: str, data):
        if not self.on or not isinstance(data, (bytes, bytearray)) or _incoming(conn):
            return
        enc = 'UTF-8'
        ent = getattr(conn, 'user_db_ent', None)
        if ent:
            enc = str(getattr(ent, 'Encoding', '') or 'UTF-8')
        item = (conn.ch_index, str(conn.my_call_str), str(conn.to_call_str), kind == 'RX', enc, bytes(data))
        with self._q_lock:                  # only this append in the RX/TX thread (DEV-NetRom, R62b)
            if len(self._q) >= Q_MAX or self._q_bytes + len(item[5]) > Q_BYTES_MAX:
                self.dropped += 1
                dropped = True
            else:
                self._q.append(item)
                self._q_bytes += len(item[5])
                dropped = False
        if dropped:
            log_throttled(logger, logging.WARNING, 'boxmail_hub_q_full',
                          f"Box mail: queue full ({Q_MAX} items / {Q_BYTES_MAX} bytes), data dropped "
                          f"({self.dropped} so far)")

    def link_end(self, conn):
        """ port thread: the connection ended; behind its data in the queue (an end is never dropped) """
        if not self.on:
            return
        with self._q_lock:
            self._q.append((conn.ch_index, '', '', None, '', b''))

    def _drain(self):
        """ core tasker: decode and parse what the tap queued, in its order (RX/TX per connection kept) """
        with self._q_lock:
            items, self._q, self._q_bytes = self._q, deque(), 0
        for key, own, box, rx, enc, raw in items:
            if rx is None:                  # GCV-59: the link ended
                with self._lock:
                    self._decoders.pop(key, None)
                    self.observer.close(key)
                    self._note_change()
                continue
            with self._lock:
                text = self._decode(key, (own, box, enc), rx, raw)
                if rx:
                    self.observer.feed_rx(key, own, box, text)
                else:
                    self.observer.feed_tx(key, own, box, text)
                self._note_change()

    def _decode(self, key, who: tuple, rx: bool, raw: bytes) -> str:
        """ under the lock. GCV-58: one incremental decoder per channel and direction, so a character whose bytes a
            frame border cuts (UTF-8 umlaut) is decoded with the next frame instead of dropped; the station's
            Encoding as before (bytes it cannot decode are still dropped). Another own call, box or encoding on
            the channel starts fresh decoders """
        known = self._decoders.get(key)
        if known is None or known[0] != who:
            known = (who, {})
            self._decoders[key] = known
        dec = known[1].get(rx)
        if dec is None:
            try:
                dec = codecs.getincrementaldecoder(who[2])('ignore')
            except LookupError:
                dec = codecs.getincrementaldecoder('UTF-8')('ignore')
            known[1][rx] = dec
        return dec.decode(raw)

    def _note_change(self):
        """ under the lock: a new change of the observer waits for its boxmail_changed """
        if self.observer.changes == self._seen:
            return
        self._seen = self.observer.changes
        own, box = self.observer.last_box
        if box and len(self._pending) < PENDING_MAX:
            self._pending[(box_key(own), box_key(box))] = True

    # ------------------------------------------------------------------ round (core tasker)
    def tick(self):
        self.refresh_switch()
        self._drain()
        with self._lock:
            if self.on:
                self.observer.tick()
            self._note_change()
            now = self._clock()
            due = [k for k in self._pending if now - self._last_sent.get(k, -CHANGED_GAP_S) >= CHANGED_GAP_S]
            for k in due:
                del self._pending[k]
                self._last_sent[k] = now
        for own, box in due:
            self._publish('boxmail_changed', own=own, box=box)

    # ------------------------------------------------------------------ reads (facade)
    def boxes(self) -> list:
        """ [[own, box]] of every stored list """
        return [list(pair) for pair in known_boxes()]

    def rows(self, own: str, box: str) -> tuple:
        """ ({nr: row}, unstored) of one box """
        with self._lock:
            store = self.store_for(own)
            if store is None:
                return {}, False
            return dict(store.rows(box)), bool(store.is_unstored(box))

    def read(self, own: str, box: str, nr: int) -> str:
        with self._lock:
            store = self.store_for(own)
            return store.read_msg(box, nr) if store is not None else ''

    def delete(self, own: str, box: str, nr: int) -> bool:
        with self._lock:
            store = self.store_for(own)
            if store is None:
                return False
            store.delete_msg(box, nr)
            self._pending[(box_key(own), box_key(box))] = True
            return True


def known_boxes(base: str = '') -> list:
    """ [(own, box)] of every stored list, own calls from data/userdata/<CALL>/boxmail (was gui/boxmail/model) """
    base = base or os.path.join(CFG_data_path, CFG_usertxt_path)
    out = []
    try:
        owns = sorted(os.listdir(base))
    except OSError:
        return out
    for own in owns:
        root = os.path.join(base, own, 'boxmail')
        if not is_safe_call_dirname(own) or not os.path.isdir(root):
            continue
        for box in sorted(os.listdir(root)):
            if is_safe_call_dirname(box) and os.path.isfile(os.path.join(root, box, 'index.json')):
                out.append((own, box))
    return out


def _incoming(conn) -> bool:
    flag = getattr(conn, 'is_incoming_conn', False)
    try:
        return bool(flag() if callable(flag) else flag)
    except Exception:            # noqa: BLE001 - unknown: not observed (fail closed, SECURITY>GUI-21)
        return True


def boxmail_tap(conn, kind: str, data):
    """ the QSO RX/TX path of a connection: one flag check while off, never raises """
    hub = _HUB
    if hub is None or not hub.on:
        return
    try:
        hub.feed(conn, kind, data)
    except Exception as ex:      # noqa: BLE001 - must not break the RX/TX path
        log_throttled(logger, logging.WARNING, 'boxmail_hub_feed', f"Box mail: observer failed: {ex!r}")


def boxmail_link_end(conn):
    """ the end of a connection (GCV-59): one flag check while off, never raises """
    hub = _HUB
    if hub is None or not hub.on:
        return
    try:
        hub.link_end(conn)
    except Exception as ex:      # noqa: BLE001 - must not break the end of the link
        log_throttled(logger, logging.WARNING, 'boxmail_hub_end', f"Box mail: link end failed: {ex!r}")


def tick():
    hub = _HUB
    if hub is None:
        return
    try:
        hub.tick()
    except Exception as ex:      # noqa: BLE001 - must not break the core round
        log_throttled(logger, logging.WARNING, 'boxmail_hub_tick', f"Box mail: tick failed: {ex!r}")


def attach(core, hub=None) -> BoxMailHub:
    global _HUB
    _HUB = hub or BoxMailHub(publish=_publish_of(core))
    return _HUB


def detach():
    global _HUB
    _HUB = None


def get_hub():
    return _HUB
