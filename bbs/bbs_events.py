"""
BBS event log (PRIO 119 (b), user 28.12.): the BBS's own events for a log view in the GUI, as the NET/ROM window
has one. Today only the compact side frame view exists (bbs_status, last 50: fwd_now, fwd_end, error, block,
unblock). This log keeps more and more kinds; the GUI part comes with the BBS window (PRIO 120, sketch first).

* EventLog: a ring buffer in memory (EVENTS_LOG_MAX), thread safe, every entry with a running number (seq), so a
  view asks only for what is new (since_seq). Gone after a restart, as the overview events.
* Fed by the BBS (BBS.note_event) and by BBSStatus.event (the overview events go in too).
* query(): filter by kind, partner, severity and seq; plain dicts (JSON-able), the text cut to TEXT_MAX.

Tk-free, no DB, no thread of its own.
"""
import threading
import time
from collections import deque

EVENTS_LOG_MAX = 500
QUERY_MAX = 500
TEXT_MAX = 200
PARTNER_MAX = 12
BID_MAX = 12

# kinds of the log; the overview's kinds map onto them (KIND_OF)
K_FWD = 'fwd'               # forward started / ended
K_ERROR = 'error'           # forward or BBS error
K_BLOCK = 'block'           # forward blocked / released by the sysop
K_HOLD = 'hold'             # a mail held (rule, passive PN, no CRC)
K_RELEASE = 'release'       # held mails released by the sysop
K_DISCARD = 'discard'       # held mails discarded (trash)
K_RESTORE = 'restore'       # discarded held mails restored
K_REJECT = 'reject'         # a proposal refused by the reject table
K_PASSIVE = 'passive'       # a mail taken over by the passive forward
K_IMPORT = 'import'         # mails imported from the import folder
K_THEME = 'theme'           # PRIO 163: a rubric without a bulletin theme (once per rubric)
KINDS = (K_FWD, K_ERROR, K_BLOCK, K_HOLD, K_RELEASE, K_DISCARD, K_RESTORE, K_REJECT, K_PASSIVE, K_IMPORT, K_THEME)
KIND_OF = {'fwd_now': K_FWD, 'fwd_end': K_FWD, 'error': K_ERROR, 'block': K_BLOCK, 'unblock': K_BLOCK}
SEVERITIES = ('info', 'warn', 'error')


def _clean(value, limit: int) -> str:
    """ one line of printable text, at most limit characters """
    text = value.decode('latin-1', 'replace') if isinstance(value, (bytes, bytearray)) else str(value or '')
    return ''.join(ch if ch.isprintable() else '?' for ch in text)[:limit]


class EventLog:
    def __init__(self, size: int = EVENTS_LOG_MAX, clock=time.time):
        self._lock = threading.Lock()
        self._events = deque(maxlen=max(1, int(size)))
        self._seq = 0
        self._clock = clock

    def add(self, kind: str, partner: str = '', text: str = '', bid: str = '', severity: str = 'info',
            now=None, detail: str = '') -> int:
        """ one event; an unknown kind or severity is kept as 'error' / 'info' (never raises). Returns its seq """
        kind = KIND_OF.get(kind, kind)
        if kind not in KINDS:
            kind = K_ERROR
        if severity not in SEVERITIES:
            severity = 'info'
        entry = {'ts': float(self._clock() if now is None else now), 'kind': kind,
                 'partner': _clean(partner, PARTNER_MAX).upper(), 'bid': _clean(bid, BID_MAX),
                 'text': _clean(text, TEXT_MAX), 'severity': severity, 'detail': _clean(detail, 20)}
        with self._lock:
            self._seq += 1
            entry['seq'] = self._seq
            self._events.append(entry)
            return self._seq

    def last_seq(self) -> int:
        with self._lock:
            return self._seq

    def query(self, kinds=None, partner: str = '', severity: str = '', since_seq: int = 0,
              limit: int = 200, before_seq: int = 0) -> dict:
        """ {'events': [entry, oldest first], 'last_seq': n, 'more': bool, 'kinds': KINDS}: the newest `limit`
            events after since_seq (and before before_seq, 0 = no bound) that match; more: older ones that match
            are left out (ask again with before_seq = the first seq of the page). ValueError for a wrong argument
            (the facade answers it) """
        kinds = _kinds(kinds)
        if not isinstance(partner, str) or len(partner) > PARTNER_MAX:
            raise ValueError(f'partner: a call of at most {PARTNER_MAX} characters')
        if severity not in ('',) + SEVERITIES:
            raise ValueError(f'severity one of {SEVERITIES}')
        if isinstance(since_seq, bool) or not isinstance(since_seq, int) or since_seq < 0:
            raise ValueError('since_seq: a number >= 0')
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= QUERY_MAX:
            raise ValueError(f'limit: a number 1..{QUERY_MAX}')
        if isinstance(before_seq, bool) or not isinstance(before_seq, int) or before_seq < 0:
            raise ValueError('before_seq: a number >= 0')
        partner = partner.strip().upper()
        with self._lock:
            rows = [dict(e) for e in self._events if e['seq'] > since_seq and (not before_seq or e['seq'] < before_seq)
                    and (not kinds or e['kind'] in kinds)
                    and (not partner or e['partner'] == partner) and (not severity or e['severity'] == severity)]
            last = self._seq
        return {'events': rows[-limit:], 'last_seq': last, 'more': len(rows) > limit, 'kinds': list(KINDS)}


def _kinds(kinds) -> set:
    if kinds is None or kinds == '' or kinds == []:
        return set()
    if isinstance(kinds, str):
        kinds = [k for k in kinds.replace(' ', '').split(',') if k]
    if not isinstance(kinds, (list, tuple)) or len(kinds) > len(KINDS) or \
            not all(isinstance(k, str) and k in KINDS for k in kinds):
        raise ValueError(f'kinds: a list of {", ".join(KINDS)}')
    return set(kinds)
