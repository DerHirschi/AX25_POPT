"""
NETX S2 (bbs_netx.md 3.4): report store - one SQLite file data/netrep.db (0600), Tk-free, thread safe (one lock,
one short connection per call). Rows: (call, kind, period) with gen, received, via, signed and the reported values
as JSON. Nothing here is executed or used as a path; the values are only shown ("reported by MD2BBS ...").

Kinds and how many periods a station keeps (oldest out first):
    status_m   monthly POPT-STATUS report (period YYYY-MM)        13
    status_w   weekly POPT-STATUS report  (period YYYY-Www)       26
    netx_routes / netx_links  NETX runs (period = the seq, 4 base-36 digits, zero padded)   4
                              (bbs/bbs_netx_reader.py; a part of a run already stored is merged: same gen)
At most STATIONS_MAX stations; a new one over the limit pushes out the station heard of longest ago. One partner
(via) brings at most VIA_STATIONS_MAX stations: over that its own oldest goes, not the reports other partners
brought (SECURITY>BBS-108 SOLL 2). A gen more than GEN_AHEAD_S ahead of the clock is refused, else a report from
'2099' would hold its period for ever (SOLL 1). Every dropped row or station is counted (truncated) and shown by
list(), never hidden.
"""
import calendar
import json
import os
import re
import sqlite3
import threading
import time

FILE_NAME = 'netrep.db'
STATIONS_MAX = 500
VIA_STATIONS_MAX = 250        # stations one partner may bring (SECURITY>BBS-108 SOLL 2)
GEN_AHEAD_S = 2 * 86400       # gen at most 2 days ahead, as in NETX (SECURITY>BBS-108 SOLL 1)
KEEP = {'status_m': 13, 'status_w': 26, 'netx_routes': 4, 'netx_links': 4}
DATA_MAX = 16 * 1024            # JSON of one report (a status block is at most 4 KiB)
DATA_MAX_KIND = {'netx_routes': 64 * 1024, 'netx_links': 32 * 1024}    # 400 / 200 rows of a NETX run (5.1)
PAGE_MAX = 100                  # stations per list() page (answer well below the 256 KiB of the remote GUI)
CALL_RE = re.compile(r'^[A-Z0-9]{1,6}(?:-[0-9]{1,2})?\Z')
PERIOD_RE = {'status_m': re.compile(r'^[0-9]{4}-(?:0[1-9]|1[0-2])\Z'),
             'status_w': re.compile(r'^[0-9]{4}-W(?:0[1-9]|[1-4][0-9]|5[0-3])\Z'),
             'netx_routes': re.compile(r'^[0-9a-z]{4}\Z'), 'netx_links': re.compile(r'^[0-9a-z]{4}\Z')}
GEN_RE = re.compile(r'^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}Z\Z')

_SCHEMA = ("CREATE TABLE IF NOT EXISTS reports (call TEXT NOT NULL, kind TEXT NOT NULL, period TEXT NOT NULL, "
           "gen TEXT NOT NULL, received REAL NOT NULL, via TEXT NOT NULL, signed INTEGER NOT NULL, "
           "data TEXT NOT NULL, PRIMARY KEY (call, kind, period))",
           "CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value INTEGER NOT NULL)")


def gen_epoch(gen: str):
    """ UTC seconds of a gen 'YYYY-MM-DDTHH:MMZ', None when it is no real time """
    try:
        return calendar.timegm(time.strptime(str(gen), '%Y-%m-%dT%H:%MZ'))
    except (TypeError, ValueError, OverflowError):
        return None


def clean_call(call) -> str:
    call = str(call or '').strip().upper()
    return call if CALL_RE.match(call) else ''


class NetRepStore:
    def __init__(self, folder: str, clock=time.time):
        self._path = os.path.join(folder, FILE_NAME)
        self._folder = folder
        self._clock = clock
        self._lock = threading.Lock()
        self._ready = False

    # ------------------------------------------------------------------ db
    def _connect(self):
        if not self._ready:
            os.makedirs(self._folder, exist_ok=True)
            if not os.path.exists(self._path):
                os.close(os.open(self._path, os.O_CREAT | os.O_WRONLY, 0o600))
            con = sqlite3.connect(self._path, timeout=5)
            for sql in _SCHEMA:
                con.execute(sql)
            con.commit()
            self._ready = True
            return con
        return sqlite3.connect(self._path, timeout=5)

    def _bump(self, con, key: str, n: int):
        con.execute("INSERT OR IGNORE INTO meta (key, value) VALUES (?, 0)", (key,))     # no UPSERT: old SQLite
        con.execute("UPDATE meta SET value = value + ? WHERE key = ?", (n, key))

    # ------------------------------------------------------------------ write
    def put(self, call, kind: str, period: str, gen: str, data: dict, via: str = '', signed: bool = False,
            received: float = None, same_gen: bool = False) -> str:
        """ 'stored' (new), 'replaced' (a younger gen of the same period), 'older' (kept the one we have) or
            'refused' (bad call / kind / period / gen / data). same_gen: the same gen replaces too (a NETX part
            merged into its run) """
        call, via = clean_call(call), clean_call(via)
        if not call or kind not in KEEP or not PERIOD_RE[kind].match(str(period or '')) \
                or not GEN_RE.match(str(gen or '')) or not isinstance(data, dict):
            return 'refused'
        try:
            text = json.dumps(data, sort_keys=True, separators=(',', ':'), ensure_ascii=True)
        except (TypeError, ValueError):
            return 'refused'
        if len(text) > DATA_MAX_KIND.get(kind, DATA_MAX):
            return 'refused'
        stamp = gen_epoch(gen)
        if stamp is None or stamp - self._clock() > GEN_AHEAD_S:
            return 'refused'
        received = self._clock() if received is None else float(received)
        with self._lock:
            con = self._connect()
            try:
                old = con.execute("SELECT gen FROM reports WHERE call = ? AND kind = ? AND period = ?",
                                  (call, kind, period)).fetchone()
                if old is not None and (str(old[0]) > gen or (str(old[0]) == gen and not same_gen)):
                    return 'older'
                con.execute("INSERT OR REPLACE INTO reports (call, kind, period, gen, received, via, signed, data) "
                            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (call, kind, period, gen, received, via,
                                                                int(bool(signed)), text))
                self._trim(con, call, kind)
                self._limit_via(con, via, call)
                self._limit_stations(con, call)
                con.commit()
            finally:
                con.close()
        return 'replaced' if old is not None else 'stored'

    def _trim(self, con, call: str, kind: str):
        rows = con.execute("SELECT period FROM reports WHERE call = ? AND kind = ? ORDER BY period DESC",
                           (call, kind)).fetchall()
        drop = [r[0] for r in rows[KEEP[kind]:]]
        for period in drop:
            con.execute("DELETE FROM reports WHERE call = ? AND kind = ? AND period = ?", (call, kind, period))
        if drop:
            self._bump(con, 'truncated_rows', len(drop))

    def _limit_via(self, con, via: str, keep: str):
        """ one partner brings at most VIA_STATIONS_MAX stations; over that ITS OWN rows of its oldest station
            go (a row another partner brought stays) """
        if not via:
            return
        while True:
            rows = con.execute("SELECT call, MAX(received) AS last FROM reports WHERE via = ? GROUP BY call "
                               "ORDER BY last ASC, call ASC", (via,)).fetchall()
            if len(rows) <= VIA_STATIONS_MAX:
                return
            victim = next(r[0] for r in rows if r[0] != keep)
            con.execute("DELETE FROM reports WHERE call = ? AND via = ?", (victim, via))
            self._bump(con, 'truncated_via', 1)

    def _limit_stations(self, con, keep: str):
        while True:
            rows = con.execute("SELECT call, MAX(received) AS last FROM reports GROUP BY call "
                               "ORDER BY last ASC, call ASC").fetchall()
            if len(rows) <= STATIONS_MAX:
                return
            victim = next(r[0] for r in rows if r[0] != keep)
            con.execute("DELETE FROM reports WHERE call = ?", (victim,))
            self._bump(con, 'truncated_stations', 1)

    # ------------------------------------------------------------------ read
    def list(self, offset: int = 0, limit: int = PAGE_MAX) -> dict:
        """ {'stations': [{call, last, via, kinds: {kind: {period, gen, n}}}], 'total', 'next' (offset or None),
            'truncated': {'rows', 'stations', 'via'}} - newest report first """
        offset, limit = max(0, int(offset)), max(1, min(PAGE_MAX, int(limit)))
        with self._lock:
            con = self._connect()
            try:
                total = con.execute("SELECT COUNT(DISTINCT call) FROM reports").fetchone()[0]
                calls = con.execute("SELECT call, MAX(received) AS last FROM reports GROUP BY call "
                                    "ORDER BY last DESC, call ASC LIMIT ? OFFSET ?", (limit, offset)).fetchall()
                out = []
                for call, last in calls:
                    kinds, via = {}, ''
                    for kind, period, n in con.execute(
                            "SELECT kind, MAX(period), COUNT(*) FROM reports WHERE call = ? GROUP BY kind ORDER BY kind",
                            (call,)).fetchall():
                        newest = con.execute("SELECT gen, via FROM reports WHERE call = ? AND kind = ? AND "
                                             "period = ?", (call, kind, period)).fetchone()
                        kinds[kind] = {'period': period, 'gen': newest[0], 'n': n}
                        via = via or newest[1]
                    out.append({'call': call, 'last': last, 'via': via, 'kinds': kinds})
                meta = dict(con.execute("SELECT key, value FROM meta").fetchall())
            finally:
                con.close()
        nxt = offset + len(out) if offset + len(out) < total else None
        return {'stations': out, 'total': total, 'next': nxt,
                'truncated': {'rows': int(meta.get('truncated_rows', 0)),
                              'stations': int(meta.get('truncated_stations', 0)),
                              'via': int(meta.get('truncated_via', 0))}}

    def periods(self, call, kind: str) -> list:
        """ the stored periods of call and kind, newest first (NETX auto mode, bbs_netx_auto: runs in a row) """
        call = clean_call(call)
        if not call or kind not in KEEP:
            return []
        with self._lock:
            con = self._connect()
            try:
                rows = con.execute("SELECT period FROM reports WHERE call = ? AND kind = ? ORDER BY period DESC",
                                   (call, kind)).fetchall()
            finally:
                con.close()
        return [r[0] for r in rows]

    def get(self, call, kind: str, period: str = '') -> dict:
        """ one report ({call, kind, period, gen, received, via, signed, data}) - the newest period without
            period; None if there is none """
        call = clean_call(call)
        if not call or kind not in KEEP:
            return None
        with self._lock:
            con = self._connect()
            try:
                if period:
                    row = con.execute("SELECT period, gen, received, via, signed, data FROM reports WHERE call = ? "
                                      "AND kind = ? AND period = ?", (call, kind, str(period))).fetchone()
                else:
                    row = con.execute("SELECT period, gen, received, via, signed, data FROM reports WHERE call = ? "
                                      "AND kind = ? ORDER BY period DESC LIMIT 1", (call, kind)).fetchone()
            finally:
                con.close()
        if row is None:
            return None
        return {'call': call, 'kind': kind, 'period': row[0], 'gen': row[1], 'received': row[2], 'via': row[3],
                'signed': bool(row[4]), 'data': json.loads(row[5])}


_STORE = None
_STORE_LOCK = threading.Lock()


def get_store(folder: str = None) -> NetRepStore:
    """ the store of this station (data/netrep.db) """
    global _STORE
    with _STORE_LOCK:
        if _STORE is None:
            from cfg.constant import CFG_data_path
            _STORE = NetRepStore(folder or CFG_data_path)
        return _STORE
