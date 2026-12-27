"""
PACSAT broadcast, stage 2: hole requests (doc/protokolle/PACSAT_BROADCAST.md 3.5, 2.5).

The planner is driven by the receiver (pb_rx.PacsatReceiver): every heard piece, every heard foreign request and
the receiver's housekeeping (about once a second) reach it. It never sends on its own account: start (CC = 0) and
stop (CC = 1) are never built, only hole lists (CC = 2), and only while

  * pb_req_enabled is on and the port is in pb_req_ports (off from the factory),
  * the port heard no foreign frame for pb_quiet_s and no connected frame of the port waits (3.5.4),
  * the limits of 3.5.3 allow it: one request per key per pb_req_min_gap_s, at most pb_req_max_per_hour per port in
    any 3600 s (sliding window), the hole list cut to PACLEN and 32 pairs, lowest offsets first.

NAK suppression [PB-24]: a planned request waits a random delay; a covering request of another station to the
same server, or a piece of the key with new bytes, cancels it. The idle time counts from the last new bytes. After a covering foreign request the key waits as if it had
asked itself (the gap applies).

No Tk, no port objects here: the receiver passes plain callables (send, quiet, connected, paclen).
"""
import collections

from ax25.ax25_ft.pacsat import pb_frame

PAIRS_MAX = 32                      # 3.5.3
HOUR_S = 3600
PAIR_LEN_MAX = 0xFFFF               # the length field of a pair has 16 bits
PACLEN_DEFAULT = 128

IDLE, WAITING = 'idle', 'waiting'
SERVERS_MAX = 256                   # heard sources remembered (UI calls are not proven: bounded, oldest out)

REQ_DEFAULTS = dict(
    pb_req_enabled=False, pb_req_ports=[], pb_req_idle_s=120, pb_req_delay_min=10, pb_req_delay_max=60,
    pb_req_min_gap_s=300, pb_req_max_per_hour=6, pb_req_min_hole=32, pb_req_server_seen_min=10, pb_req_dest={},
    pb_quiet_s=5,
)


def base_call(call: str) -> str:
    return str(call or '').split('-')[0].upper()


def merge_holes(holes, min_hole: int) -> list:
    """ [(start, end)] ascending -> neighbours merged when one of them is smaller than min_hole and the bytes
        between them are fewer than min_hole (3.5.3, measured in bytes) """
    out = []
    for lo, hi in holes:
        if out:
            p_lo, p_hi = out[-1]
            if lo - p_hi < min_hole and (p_hi - p_lo < min_hole or hi - lo < min_hole):
                out[-1] = (p_lo, hi)
                continue
        out.append((lo, hi))
    return out


def to_pairs(holes, paclen: int) -> list:
    """ [(start, end)] -> [(offset, length)] that fit into one request frame of PACLEN, lowest offsets first """
    room = max(0, (int(paclen) - pb_frame.REQ_HEADER_LEN) // pb_frame.PAIR_LEN)
    limit = min(PAIRS_MAX, room)
    pairs = []
    for lo, hi in holes:
        while lo < hi and len(pairs) < limit:
            length = min(hi - lo, PAIR_LEN_MAX)
            pairs.append((lo, length))
            lo += length
        if len(pairs) >= limit:
            break
    return pairs


def covers(theirs, ours) -> bool:
    """ True if the pairs theirs [(offset, length)] cover every hole of ours [(start, end)] """
    spans = sorted((off, off + ln) for off, ln in theirs)
    merged = []
    for lo, hi in spans:
        if merged and lo <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], hi))
        else:
            merged.append((lo, hi))
    return all(any(m_lo <= lo and hi <= m_hi for m_lo, m_hi in merged) for lo, hi in ours)


class _Plan:
    __slots__ = ('state', 'due', 'last_sent', 'held')

    def __init__(self):
        self.state = IDLE
        self.due = 0.0
        self.last_sent = None           # time of our request (or of a covering foreign one)
        self.held = False               # waiting at the hourly limit, counted once (req_hour_limit)


class RequestPlanner:
    """
    send(dest, pid, info, port, digis) puts a UI frame on the air (returns False if the port refused it);
    quiet(port) -> seconds since a foreign frame; connected(port) -> True while a connected frame waits;
    paclen(port) -> int; rng: random.Random (the delay); count(name) of the receiver.
    """

    def __init__(self, send, quiet, connected, paclen, rng, count):
        self._send = send
        self._quiet = quiet
        self._connected = connected
        self._paclen = paclen
        self._rng = rng
        self._count = count
        self.plans = {}                 # key -> _Plan
        self.sent_times = {}            # port -> deque of send times (sliding hour)
        self.server_seen = {}           # (port, source) -> last frame time

    # ------------------------------------------------------------ events of the receiver
    def heard(self, port_id, source: str, now: float):
        """ any PACSAT frame of a source (the server is still on the air) """
        where = (str(port_id), str(source or '').upper())
        if where not in self.server_seen and len(self.server_seen) >= SERVERS_MAX:
            del self.server_seen[min(self.server_seen, key=self.server_seen.get)]
        self.server_seen[where] = now

    def on_piece(self, key: str):
        """ a piece of this key brought new bytes: a waiting request is not needed [PB-24 b]; held bytes sent
            again do not call this (R72: an interleaving server would cancel every request) """
        plan = self.plans.get(key)
        if plan is not None and plan.state == WAITING:
            plan.state = IDLE
            self._count('req_cancel_piece')

    def on_foreign_request(self, cfg: dict, entries, port_id, from_call: str, to_call: str, req, own: set,
                           now: float):
        """ a request frame of another station [PB-24 a]: cancels our waiting plan for the same server and file if
            its hole list covers all our holes; the key then waits the gap as if we had asked """
        if req is None or req.cc != pb_frame.CC_HOLES or base_call(from_call) in own:
            return
        cfg = dict(REQ_DEFAULTS, **cfg)
        target = str(to_call or '').upper()
        for entry in entries:
            meta = entry.meta
            if str(meta.get('port')) != str(port_id) or int(meta.get('file_id', -1)) != req.file_id:
                continue
            plan = self.plans.get(entry.key)
            if plan is None or plan.state != WAITING:
                continue
            source = str(meta.get('source', '')).upper()
            if target not in (source, self.destination(cfg, source)):
                continue
            if covers(req.holes, self.holes(cfg, entry)):
                plan.state = IDLE
                plan.last_sent = now
                self._count('req_suppressed')

    # ------------------------------------------------------------ what to ask for
    @staticmethod
    def destination(cfg: dict, source: str) -> str:
        """ pb_req_dest: the call as heard (SSID) first, then the base call; else the source (3.5.6) """
        table = {str(k).upper(): str(v).upper() for k, v in (cfg.get('pb_req_dest') or {}).items() if v}
        source = str(source or '').upper()
        return table.get(source) or table.get(base_call(source)) or source

    @staticmethod
    def holes(cfg: dict, entry) -> list:
        """ [(start, end)] of a key: active -> all holes of the file; provisional -> the first hole (the PFH range,
            from offset 0) """
        meta = entry.meta
        if meta.get('state') == 'active' and meta.get('file_size'):
            return entry.intervals.missing(0, int(meta['file_size']))
        if meta.get('state') == 'provisional':
            end = entry.intervals.end()
            gaps = entry.intervals.missing(0, end) if end else []
            if gaps and gaps[0][0] < int(cfg.get('pfh_max', 1024)):
                return gaps[:1]
            prefix = entry.intervals.prefix_end()
            limit = int(cfg.get('pfh_max', 1024))
            return [(prefix, limit)] if prefix < limit else []
        return []

    def _eligible(self, cfg: dict, entry, now: float) -> bool:
        meta = entry.meta
        state = meta.get('state')
        if state == 'active':
            return True
        if state != 'provisional':
            return False
        seen = self.server_seen.get((str(meta.get('port')), str(meta.get('source', '')).upper()), 0.0)
        seen = max(seen, float(meta.get('last', 0) or 0))
        return now - seen <= int(cfg['pb_req_server_seen_min']) * 60

    # ------------------------------------------------------------ the clock
    def tick(self, cfg: dict, entries, now: float):
        """ plan and send; entries: the receiver's store entries (state in meta) """
        cfg = dict(REQ_DEFAULTS, **cfg)
        ports = {str(p) for p in cfg.get('pb_req_ports') or ()}
        live = set()
        for entry in entries:
            live.add(entry.key)
            if not cfg.get('pb_req_enabled') or str(entry.meta.get('port')) not in ports:
                continue
            self._tick_key(cfg, entry, now)
        for key in [k for k in self.plans if k not in live]:
            del self.plans[key]
        horizon = now - HOUR_S
        for times in self.sent_times.values():
            while times and times[0] <= horizon:
                times.popleft()

    def _tick_key(self, cfg: dict, entry, now: float):
        plan = self.plans.get(entry.key)
        if plan is None:
            plan = self.plans[entry.key] = _Plan()
        if not self._eligible(cfg, entry, now):
            plan.state = IDLE
            return
        # [PB-24]: idle since the last NEW bytes; an interleaving server rotating held bytes does not count
        last_piece = float(entry.meta.get('progress', entry.meta.get('last', 0)) or 0)
        if plan.state == IDLE:
            if now - last_piece < int(cfg['pb_req_idle_s']):
                return
            if plan.last_sent is not None and now - plan.last_sent < int(cfg['pb_req_min_gap_s']):
                return
            if not self.holes(cfg, entry):
                return
            lo, hi = float(cfg['pb_req_delay_min']), float(cfg['pb_req_delay_max'])
            plan.due = now + (self._rng.uniform(lo, max(lo, hi)) if self._rng is not None else lo)
            plan.state = WAITING
            return
        if now < plan.due:
            return
        self._try_send(cfg, entry, plan, now)

    def request_now(self, cfg: dict, entry, now: float) -> str:
        """ the sysop asks for this key now (stage 4): due at once; gap and holes still checked here, the hourly
            limit and the channel rules when it is sent. '' = planned, else the reason """
        plan = self.plans.setdefault(entry.key, _Plan())
        if plan.last_sent is not None and now - plan.last_sent < int(cfg['pb_req_min_gap_s']):
            return 'pb_req_gap'
        if not self.holes(cfg, entry):
            return 'pb_req_no_holes'
        plan.state = WAITING
        plan.due = now
        return ''

    def _try_send(self, cfg: dict, entry, plan, now: float):
        port = str(entry.meta.get('port'))
        times = self.sent_times.setdefault(port, collections.deque())
        if len(times) >= int(cfg['pb_req_max_per_hour']):
            if not plan.held:                       # once per plan, not on every tick while it waits
                plan.held = True
                self._count('req_hour_limit')
            return                                  # stays waiting until the window has room
        if self._quiet(port) < float(cfg['pb_quiet_s']) or self._connected(port):
            return                                  # channel busy or connected traffic first (3.5.4)
        paclen = int(self._paclen(port) or PACLEN_DEFAULT)
        pairs = to_pairs(merge_holes(self.holes(cfg, entry), int(cfg['pb_req_min_hole'])), paclen)
        if not pairs:
            plan.state = IDLE
            return
        info = pb_frame.build_request(int(entry.meta['file_id']), pb_frame.CC_HOLES, max(0, paclen - 13), pairs)
        dest = self.destination(cfg, entry.meta.get('source', ''))
        plan.state = IDLE
        plan.held = False
        plan.last_sent = now                        # also after a refusal: no retry storm
        times.append(now)
        if self._send(dest, pb_frame.PID_FILE, info, port, ()) is False:
            self._count('req_refused')
            return
        self._count('req_sent')
