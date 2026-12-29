"""
B20 (audit, PRIO 122 S3b, USERDB>APRS-5): which calls this station saw working as an APRS IGate or digi - read
only, no transmission changes. UserDB/sync feeds them into AprsSeen.note(role, call, source, day).
- IGATE: the call right after qAR / qAo (an RF packet gated by that call); qAC, qAS, qAX, qAU ... never.
- APRS-DIGI: every station marked as repeated ('*', H bit) before the q construct.
- never: pseudo calls (WIDEn-N, TRACEn-N, RELAY, TEMP, ECHO, GATE, TCPIP, TCPXX, NOGATE, RFONLY, q*), invalid calls, and every own call with any SSID.
One entry per (role, call, source, via, UTC day); via 'rf' (heard on a radio port) or 'is' (APRS-IS: from all
over the world, UserDB counts digis only via rf). Bounded like AprsSeen: at most MAX_CALLS (role, call), each at
most MAX_SOURCES sources, days of the last KEEP_DAYS only; full means nothing new is noted. Memory only.
Pure module: no Tk, no core state.
"""
import re
import threading
import time
from datetime import datetime, timezone

MAX_CALLS = 2000
MAX_SOURCES = 50
KEEP_DAYS = 14
ROLE_IGATE = 'IGATE'
ROLE_DIGI = 'APRS-DIGI'
_GATE_Q = ('QAR', 'QAO')
_CALL = re.compile(r'^[A-Z0-9]{1,6}(-\d{1,2})?\Z')
_PSEUDO = ('WIDE', 'TRACE', 'RELAY', 'TEMP', 'ECHO', 'GATE', 'TCPIP', 'TCPXX', 'NOGATE', 'RFONLY')


def _norm(call) -> str:
    return str(call or '').strip().upper()


def _real(call: str) -> bool:
    """ a station call: call form with a digit in the base, no pseudo call, no q construct. APRS destinations
    (APZPOP ...) never stand in the path; an AP... with a digit (APDW16) there would count like any call. """
    if not _CALL.match(call):
        return False
    base = call.split('-')[0]
    if not any(ch.isdigit() for ch in base) or base.startswith(_PSEUDO):
        return False
    return not (len(base) == 3 and base.startswith('Q'))


def infra_of_path(path, own_bases=()) -> list:
    """ [(role, call)] of one packet path (aprslib form: 'MD2DIG*', 'WIDE2-1', 'qAR', 'MD3GAT'), no doubles """
    own = {_norm(b).split('-')[0] for b in own_bases if b}
    out, seen = [], set()
    hops = [_norm(h) for h in (path or [])]
    for i, hop in enumerate(hops):
        if hop.startswith('Q') and len(hop) == 3:           # q construct: the next one is the gate (qAR/qAo)
            if hop in _GATE_Q and i + 1 < len(hops):
                _add(out, seen, own, ROLE_IGATE, hops[i + 1])
            break
        if hop.endswith('*'):
            _add(out, seen, own, ROLE_DIGI, hop[:-1])
    return out


def _add(out, seen, own, role, call):
    if not _real(call) or call.split('-')[0] in own or (role, call) in seen:
        return
    seen.add((role, call))
    out.append((role, call))


def _day(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime('%y%m%d')


class InfraSeen:
    """ bounded store of the sightings; thread safe (RF and IS receive in different threads) """

    def __init__(self, clock=time.time):
        self._lock = threading.Lock()
        self._clock = clock
        self._seen = {}             # (role, call) -> {source: {(via, day): last epoch}}

    def note_packet(self, source, path, via: str, own_bases=()):
        items = infra_of_path(path, own_bases)
        src = _norm(source)
        if not items or not _CALL.match(src):
            return
        now = self._clock()
        day = _day(now)
        with self._lock:
            for key in items:
                if key not in self._seen and len(self._seen) >= MAX_CALLS:
                    continue
                sources = self._seen.setdefault(key, {})
                if src not in sources and len(sources) >= MAX_SOURCES:
                    continue
                sources.setdefault(src, {})[(via, day)] = now

    def snapshot(self) -> list:
        """ copy: [{role, call, source, via, day, last}], days older than KEEP_DAYS dropped (here, on read) """
        oldest = _day(self._clock() - KEEP_DAYS * 86400)
        out = []
        with self._lock:
            for key in list(self._seen):
                sources = self._seen[key]
                for src in list(sources):
                    days = {k: v for k, v in sources[src].items() if k[1] > oldest}
                    if days:
                        sources[src] = days
                    else:
                        del sources[src]
                if not sources:
                    del self._seen[key]
                    continue
                for src, days in sources.items():
                    for (via, day), last in days.items():
                        out.append({'role': key[0], 'call': key[1], 'source': src, 'via': via, 'day': day,
                                    'last': last})
        return out
