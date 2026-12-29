"""
Reach proof: does a station hear US? (decision P181, N21/27, BERICHT_AX25_ANALYSE.md 8.11.1; PRP-122/123 for NET/ROM)

Protection against over-reach (tropo, sporadic E, HF): hearing a station alone never counts - a station only
counts once it proved the other direction, and the proof runs out after `lost_s`. Shared by the DAMA slave (which
frames are a proof: PROOF_FLAGS, is_proof_frame) and the NET/ROM routing (N- links and autorouting neighbours:
ReachProof).

Kinds of proof (ReachProof.proof):
    'l2'     an L2 frame of the station to one of our calls (UA/DM on our SABM, I/RR/RNR/REJ/SREJ: it acknowledges
             our frames), heard over the link's own path
    'nodes'  its NODES broadcast names us as a destination whose best neighbour is us (it heard our broadcast)
    'probe'  the answer to our own short L2 probe (SABM -> UA)
Hearing ('seen') only keeps an entry alive for the diagnosis.

Distance (PRIO 46, KOORDINATION>PRP-126): distance_km / default_locate (own locator from the station settings, the
station's from the UserDB) and distance_reason(km, max_km, unknown_ok) - one rule for the autorouting and the DAMA
slave; 0 = no limit, an unknown distance passes only with unknown_ok.

Tk-free, no thread of its own; thread-safe (port threads report, the routing worker asks). Python >= 3.8.
"""
import threading
import time

PROOF_FLAGS = ('UA', 'DM', 'I', 'RR', 'RNR', 'REJ', 'SREJ')
KINDS = ('l2', 'nodes', 'probe')
ENTRIES_MAX = 500           # stations kept; the one heard longest ago goes first (a burst of strangers)

R_OK = ''
R_NEVER = 'never heard'
R_NO_ANSWER = 'no answer to us'
R_EXPIRED = 'proof expired'
R_TOO_FAR = 'too far'
R_UNKNOWN_KM = 'distance unknown'


def default_locate(call: str) -> tuple:
    """ (own_locator, station_locator) or ('', '') - station settings and UserDB of PoPT; never raises """
    try:
        from cfg.popt_config import POPT_CFG
        from UserDB.UserDBmain import USER_DB
        return POPT_CFG.get_guiCFG_locator(), USER_DB.get_locator(call)
    except Exception:       # noqa: BLE001  no settings / no UserDB (tests, start-up): distance unknown
        return '', ''


def distance_km(own_loc: str, loc: str):
    """ km between two locators, None when one of them is missing or invalid """
    if not own_loc or not loc:
        return None
    try:
        from fnc.loc_fnc import locator_distance
        return float(locator_distance(own_loc, loc))
    except Exception:       # noqa: BLE001  an invalid locator: distance unknown
        return None


def distance_reason(km, max_km, unknown_ok: bool) -> str:
    """ '' if the distance passes: max_km 0 = no limit; unknown (None) passes only with unknown_ok """
    if km is None:
        return R_OK if unknown_ok else R_UNKNOWN_KM
    return R_TOO_FAR if max_km and km > max_km else R_OK


def is_proof_frame(flag: str, to_us: bool) -> bool:
    """ an L2 frame to one of our calls with which the other side answers or acknowledges us """
    return bool(to_us) and str(flag) in PROOF_FLAGS


def path_ok(digis, via_c_bit) -> bool:
    """ heard over exactly the link's path: without digis directly (no digi repeated), with digis over them in the
    reverse order, all repeated (like local_measure.counts) """
    via = list(via_c_bit or [])
    if digis:
        return [str(call).upper() for call, _bit in via] == [str(d).upper() for d in reversed(digis)] \
            and all(bit for _call, bit in via)
    return not any(bit for _call, bit in via)


class _Entry:
    __slots__ = ('seen', 'proof', 'kind', 'count')

    def __init__(self):
        self.seen = 0.0
        self.proof = 0.0
        self.kind = ''
        self.count = 0


class ReachProof:
    """ per (call, port) the time of the last proof; state() says whether it is still valid """

    def __init__(self, lost_s: float = 5400.0, clock=time.monotonic, entries_max: int = ENTRIES_MAX):
        self._lock = threading.Lock()
        self._clock = clock
        self.lost_s = float(lost_s)
        self.entries_max = int(entries_max)
        self._e = {}

    @staticmethod
    def key(call, port_id) -> tuple:
        return str(call or '').upper(), int(port_id) if port_id is not None else -1

    def _entry(self, key):
        entry = self._e.get(key)
        if entry is None:
            if len(self._e) >= self.entries_max:
                oldest = min(self._e, key=lambda k: max(self._e[k].seen, self._e[k].proof))
                del self._e[oldest]
            entry = self._e[key] = _Entry()
        return entry

    def seen(self, call, port_id, now: float = None):
        now = self._clock() if now is None else now
        with self._lock:
            self._entry(self.key(call, port_id)).seen = now

    def proof(self, call, port_id, kind: str, now: float = None):
        if kind not in KINDS:
            raise ValueError(f'unknown kind of proof: {kind!r}')
        now = self._clock() if now is None else now
        with self._lock:
            entry = self._entry(self.key(call, port_id))
            entry.seen = max(entry.seen, now)
            entry.proof, entry.kind = now, kind
            entry.count += 1

    def state(self, call, port_id, now: float = None) -> tuple:
        """ (True, '') while a proof younger than lost_s exists, else (False, reason) """
        now = self._clock() if now is None else now
        with self._lock:
            entry = self._e.get(self.key(call, port_id))
            if entry is None:
                return False, R_NEVER
            if not entry.proof:
                return False, R_NO_ANSWER
            if now - entry.proof > self.lost_s:
                return False, R_EXPIRED
            return True, R_OK

    def is_reachable(self, call, port_id, now: float = None) -> bool:
        return self.state(call, port_id, now)[0]

    def reach_info(self, call, port_id, now: float = None):
        """ the snapshot entry of one station, None if never heard """
        key = self.key(call, port_id)
        for item in self.snapshot(now):
            if (item['call'], item['port_id']) == key:
                return item
        return None

    def age(self, call, port_id, now: float = None):
        """ s since the last proof, None without one """
        now = self._clock() if now is None else now
        with self._lock:
            entry = self._e.get(self.key(call, port_id))
            return None if entry is None or not entry.proof else now - entry.proof

    def forget(self, call, port_id):
        with self._lock:
            self._e.pop(self.key(call, port_id), None)

    def snapshot(self, now: float = None) -> list:
        """ for the diagnosis: one dict per station, plain values """
        now = self._clock() if now is None else now
        with self._lock:
            items = list(self._e.items())
            lost = self.lost_s
        out = []
        for (call, port_id), e in sorted(items):
            if not e.proof:
                ok, reason = False, R_NO_ANSWER
            elif now - e.proof > lost:
                ok, reason = False, R_EXPIRED
            else:
                ok, reason = True, R_OK
            out.append(dict(call=call, port_id=port_id, ok=ok, reason=reason, kind=e.kind, proofs=e.count,
                            proof_age_s=round(now - e.proof, 1) if e.proof else None,
                            seen_age_s=round(now - e.seen, 1) if e.seen else None))
        return out
