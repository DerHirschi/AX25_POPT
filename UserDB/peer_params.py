"""
Peer parameters, estimated passively (R43): record format, merge, confidence and the read/display API.

Specification: doc/protokolle/AX25_GEGENSTATION_PARAMETER.md (sections 2, 4, 6, 7). Roles: DEV-AX25 measures
in the core (ax25/ax25_l3/peer_params.py) and hands one record per finished link to PeerParamsStore.put_link();
DEV-DB owns the table (db methods below); this module is the single place of the record semantics, so the
writer, the courtesy (AX25_RNR_HOEFLICHKEIT.md 3.4a) and the display read the same thing.

Record (a plain dict, JSON-safe):
    ver 1, call (with SSID), port (port id), first_seen, last_seen (wall time, Unix s), links (count)
    samples: {param: [[value, weight, ts, link], ...]}   param in SAMPLE_KINDS (PARAMS + RX_PARAMS: reception
        level and FEC kind, P99 DW_EMPFANGSGUETE 5, from part records rx_part()), ring of RING_LEN (newest last)
        weight 1.0, or 0.5 for a sample with queue time in it (no TX confirmation, spec 4)
        link   number of the link inside this record that gave the sample (0 .. links-1)
    maxframe_min, paclen_min (highest seen, lower bounds), modulo (8/128/None), dama (True/False/None),
    xid (dict of decode_xid_info(), {} = none), sw (text <= SW_MAX)

A link record (from the core) has links=1 and link number 0 in every sample; merge_records() moves it behind the
links already stored. A part record of a link already written (next_part(), every 10 min on a long link) has
links=0: its samples go to the last link counted, so a link is never counted twice. Derived values (med, lo, hi, n, last, adaptive, level) are never stored as truth: they
are computed from the ring, so a merge can never leave them stale.

DB methods of DEV-DB (sql_db/db_peer_params.py; rows are dicts, see record_to_row / row_to_record):
    peer_params_get(call, port=None) -> list of rows (all ports when port is None), [] / None (DB off)
    peer_params_put(rows) -> rows written or None; one transaction; enforces the limit (evicts oldest last_seen)
    peer_params_update(call, port, fn) -> fn(old row or None) -> new row, read and write in ONE transaction
        (two links of the same peer ending at once lose nothing); put_link() uses it when the DB has it
    peer_params_delete(call, port=None) -> rows deleted or None
Thread safety: PeerParamsStore keeps no state of its own but the PacLen cache (C4, under its own lock); it relies
on the DB methods, which lock themselves.
C4 (KOORDINATION>CORE-237): paclen_learned(call, port) - the learnt paclen_min of a peer seen on at least
PACLEN_MIN_LINKS links, from memory only (the port thread reads it at link start, R52: no DB there). Filled by
paclen_fill() at the start (a thread of start_peer_params) and by every put_link; at most PACLEN_CACHE_MAX.
The record semantics: UserDB/peer_params_model.py (pure). No Tk, no I/O at import. Never raises on broken stored data: such a record is ignored (spec 7).
"""
import threading
import time

from cfg.logger_config import logger
from UserDB.peer_params_model import (  # noqa: F401  (the record semantics, pure; names kept here)
    RECORD_VER, RING_LEN, SW_MAX, PARAMS, RANGES, PACLEN_RANGE, MAXFRAME_RANGE, AGE_DOWNGRADE_S,
    ADAPTIVE_MIN_SAMPLES, ADAPTIVE_RATIO, RX_PARAMS, SAMPLE_KINDS, rx_part, rx_stats, LEVEL_UNKNOWN, LEVEL_WEAK, LEVEL_USABLE, LEVEL_SURE, LEVELS,
    empty_record, in_range, normalize, merge_records, next_part, param_stats, t1_adaptive, xid_value, level,
    level_at_least, value, display_rows, ROW_COLUMNS, record_to_row, row_to_record, _num, _int)


PACLEN_CACHE_MAX = 20000       # C4: entries of the PacLen cache (the station limit)
PACLEN_MIN_LINKS = 2            # C4: 'usable' for a bound - seen on several links (spec 4)


class PeerParamsStore:
    """
    Read/display API over the DB (DEV-DB table). `db` is the PoPT DB object or anything with the three
    peer_params_* methods; None or a DB without them -> every read gives None, every write None.
    Not for the port thread: the core collects per link and writes bundled (spec 5).
    """

    def __init__(self, db, max_rows=None):
        """ max_rows: limit of the table (setting peer_params_max, DEV-Config), an int or a function that
            returns it (read at every write, so a changed setting counts at once); None or not a number >= 1
            -> the DB default (5000) """
        self._db = db
        self._max_rows = max_rows
        self._paclen = {}                   # C4: (call, port) -> learnt paclen_min, newest set last
        self._paclen_lock = threading.Lock()

    def max_rows(self):
        value = self._max_rows
        if callable(value):
            try:
                value = value()
            except Exception as ex:     # noqa: a broken setting must not stop the write
                logger.warning(f'peer_params: peer_params_max not readable: {ex!r}')
                return None
        value = _int(value)
        return value if value is not None and value >= 1 else None

    def close(self):
        """ End of PoPT (close_peer_params, after the ports and before the DB closes): later reads give None, writes are
            dropped - a link ending during the exit never writes into a closing DB. The store keeps no data of
            its own, so nothing is lost here. """
        self._db = None

    @property
    def closed(self) -> bool:
        return self._db is None

    def _call(self, name, *args, **kwargs):
        fnc = getattr(self._db, name, None)
        if fnc is None:
            return None
        try:
            return fnc(*args, **kwargs)
        except Exception as ex:     # noqa: a DB error must not reach the link or the GUI
            logger.warning(f'peer_params: {name}: {ex}')
            return None

    def available(self) -> bool:
        return all(callable(getattr(self._db, n, None))
                   for n in ('peer_params_get', 'peer_params_put', 'peer_params_delete'))

    def get(self, call: str, port) -> dict:
        """ record of call (with SSID) on port id, None when unknown or broken """
        rows = self._call('peer_params_get', str(call or '').upper(), port) or []
        for row in rows:
            rec = row_to_record(row)
            if rec is not None and rec['port'] == _int(port):
                return rec
        return None

    def get_all_ports(self, call: str) -> list:
        """ records of call on every port, newest first """
        recs = [row_to_record(r) for r in self._call('peer_params_get', str(call or '').upper(), None) or []]
        return sorted((r for r in recs if r is not None), key=lambda r: -r['last_seen'])

    # ------------------------------------------------------------ C4: PacLen cache
    def paclen_learned(self, call: str, port):
        """ the peer's learnt paclen_min (int) or None - memory only, for the port thread at link start """
        with self._paclen_lock:
            return self._paclen.get((str(call or '').upper(), _int(port)))

    def _paclen_note(self, call, port, paclen, links, last_seen, now=None):
        key = (str(call or '').upper(), _int(port))
        paclen, links, last_seen = _int(paclen), _int(links) or 0, _num(last_seen) or 0.0
        now = time.time() if now is None else now
        ok = (paclen is not None and PACLEN_RANGE[0] <= paclen <= PACLEN_RANGE[1] and links >= PACLEN_MIN_LINKS
              and now - last_seen <= AGE_DOWNGRADE_S)
        with self._paclen_lock:
            self._paclen.pop(key, None)             # re-set: newest last, the oldest goes first when full
            if not ok:
                return
            while len(self._paclen) >= PACLEN_CACHE_MAX:
                self._paclen.pop(next(iter(self._paclen)))
            self._paclen[key] = paclen

    def paclen_fill(self) -> int:
        """ start: the cache from the table (newest first, at most PACLEN_CACHE_MAX); entries in the DB order """
        rows = self._call('peer_params_paclen_rows', PACLEN_CACHE_MAX, PACLEN_MIN_LINKS) or []
        n = 0
        for call, port, paclen, links, last_seen in reversed(list(rows)):
            if (call, port) and self.paclen_learned(call, port) is None:     # a put_link meanwhile wins
                self._paclen_note(call, port, paclen, links, last_seen)
                n += 1
        return n

    def put_link(self, link_rec) -> dict:
        """ merge a finished link's record into the stored one and write it; returns the merged record or None """
        link_rec = normalize(link_rec)
        if link_rec is None:
            return None
        limit = self.max_rows()
        kw = {} if limit is None else {'max_rows': limit}
        if callable(getattr(self._db, 'peer_params_update', None)):
            done = []

            def _merge(old_row):
                old = row_to_record(old_row) if old_row else None
                if old is not None and old['port'] != link_rec['port']:
                    old = None
                done.append(merge_records(old, link_rec))
                return record_to_row(done[-1])
            if self._call('peer_params_update', link_rec['call'], link_rec['port'], _merge, **kw) is None \
                    or not done:
                return None
            self._paclen_rec(done[-1])
            return done[-1]
        merged = merge_records(self.get(link_rec['call'], link_rec['port']), link_rec)
        if self._call('peer_params_put', [record_to_row(merged)], **kw) is None:
            return None
        self._paclen_rec(merged)
        return merged

    def _paclen_rec(self, rec):
        try:
            self._paclen_note(rec['call'], rec['port'], rec.get('paclen_min'), rec.get('links'), rec.get('last_seen'))
        except Exception as ex:     # noqa: BLE001 - the cache never stops the write
            logger.warning(f'peer_params: PacLen cache not updated: {ex!r}')

    def delete(self, call: str, port=None):
        """ station info 'delete' (spec 5): one port or all ports of call """
        return self._call('peer_params_delete', str(call or '').upper(), port)


# ---------------------------------------------------------------- runtime (KOORDINATION, R43)
def max_rows_from_cfg():
    """ setting db_maint_cfg.peer_params_max (page 'Database', DEV-DB/DEV-Config); None = DB default (5000).
        Read at every write, so a change counts at once. """
    from cfg.popt_config import POPT_CFG
    return POPT_CFG.get_db_maint_cfg().get('peer_params_max')


def start_peer_params(handler, shutdown=None):
    """ Core start: the store over the PoPT DB (handler.get_database()) with the limit of the settings. Never
        raises: None on error. R49 (AX25>USERDB-3): no shutdown step any more - the store stays open until the
        ports are closed, so the records of links that end during the exit are written too; the core closes it
        with close_peer_params() after the peer_params writer and before 'save'/'database'. shutdown is kept
        for older callers and not used. """
    try:
        store = PeerParamsStore(handler.get_database(), max_rows=max_rows_from_cfg)
    except Exception as ex:     # noqa: never stops the core start
        logger.error(f'peer_params: store not started: {ex!r}')
        return None
    logger.info(f"peer_params: store {'ready' if store.available() else 'without DB methods (reads None)'}")
    threading.Thread(target=_paclen_fill, args=(store,), name='PeerParams-PacLen', daemon=True).start()
    return store


def _paclen_fill(store):
    """ C4: the PacLen cache at the start, in its own thread (one read; never slows the core start) """
    try:
        n = store.paclen_fill()
        if n:
            logger.info(f'peer_params: PacLen of {n} peers learnt')
    except Exception as ex:     # noqa: BLE001 - without the cache links start with their own PacLen
        logger.warning(f'peer_params: PacLen cache not filled: {ex!r}')


def close_peer_params(store):
    """ End of PoPT, core step 'peer_params store': after the ports closed and the writer wrote the outbox,
        before the DB closes. Later reads give None, writes are dropped. None-safe, closing twice is fine. """
    if store is not None:
        store.close()
