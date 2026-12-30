"""
PRIO 153 T4 (bbs_netx.md 3.11.1 / 3.11.3, SECURITY>BBS-117): the WP server - PoPT answers WP requests.

A PN to WP@<own box>, one request a line: '<CALL> ?', '<PATTERN> ?' (a prefix of 1 to 3 characters, then '*') or
'?' alone (all). Every other line (WP updates, text) is no request. The answer is ONE PN to the sender in the FBB
answer form, at most ANSWER_MAX lines, the trailer '[ From WP @ <own> ]' last; the way back is the caller's (the
session that brought the request, never an address of the mail).

    parse_request(text) -> ['MD2ABC' | 'MD2*' | '?', ...]
    WpServer(rows_fnc, clock=time.time, own='').answer(text, sender, session_call, local=False)
        -> (lines, 'ok') | (None, reason)

rows_fnc() gives the rows WP out may send (source U/M, public fields only: the user DB's wp_rows); a row is
dict(call, haddr, zip, name, qth, changed_date=epoch). Only these fields are ever written - never the locator, never
field A, whatever else a row carries.

Limits (SECURITY>BBS-117 SOLL 1): keyed to `session_call` - the call of the forward session that brought the
request, or the local login call - never to the sender or a BBS of the head or the R: lines (forgeable): at most
SESSION_DAY answers a UTC day with SESSION_GAP_S between, in all ALL_DAY a UTC day; at most LINES_MAX request lines
a mail, a mail over MAIL_MAX bytes is not answered. Memory only (a restart forgets them: at most one more day).
Pure apart from the clock given; thread-safe.
"""
import re
import threading
import time

from bbs.bbs_wp import _CALL, ascii7

ANSWER_MAX = 100
LINES_MAX = 20
MAIL_MAX = 4 * 1024
SESSION_DAY = 6
SESSION_GAP_S = 3600
ALL_DAY = 20
SINCE_DAYS = 30
NAME_MAX = 12
QTH_MAX = 30
SENDERS_MAX = 2000          # memory of "last answer per sender" (30-day changes), the oldest go first

OK, SIZE, NO_REQUEST, RATE_GAP, RATE_SESSION, RATE_ALL = 'ok', 'size', 'no_request', 'rate_gap', 'rate_session', \
    'rate_all'

_REQ_CALL = re.compile(r'^(' + _CALL + r')(?:-\d{1,2})? \?\Z')
_REQ_PATTERN = re.compile(r'^([A-Z0-9]{1,3})\* \?\Z')
_FIELD_BAD = re.compile(r'[^\x21-\x7e]')


def parse_request(text) -> list:
    """ the request lines of a mail, upper case, in order, each once """
    if isinstance(text, (bytes, bytearray)):
        text = bytes(text).decode('latin-1')
    out = []
    for line in str(text or '').replace('\r\n', '\r').replace('\n', '\r').split('\r'):
        line = ' '.join(line.strip().upper().split())
        if line == '?':
            req = '?'
        else:
            m = _REQ_PATTERN.match(line)
            if m:
                req = m.group(1) + '*'
            else:
                m = _REQ_CALL.match(line)
                req = m.group(1) if m else ''
        if req and req not in out:
            out.append(req)
    return out


def _field(value, size: int, one_word: bool) -> str:
    # KOORDINATION>BBS-290: 'Jürgen' -> 'Juergen', not 'Jrgen' (the answer is 7-bit); a CR is a blank first
    text = ascii7(' '.join(str(value or '').split()))
    if one_word:
        text = text.split(' ')[0] if text else ''
    else:
        text = ' '.join(text.split())
    text = _FIELD_BAD.sub('', text) if one_word else ''.join(c for c in text if 0x20 <= ord(c) <= 0x7e)
    return text[:size] or '?'


def _day(ts: float) -> int:
    return int(ts // 86400)


def wp_line(row: dict) -> str:
    """ one row in the FBB answer form; only call, H address, zip, name, qth """
    ts = row.get('changed_date') or 0
    try:
        date = time.strftime('%y%m%d', time.gmtime(float(ts)))
    except (TypeError, ValueError, OverflowError, OSError):
        date = '000101'
    return (f"On {date} {_field(row.get('call'), 9, True).upper()} @ {_field(row.get('haddr'), 64, True).upper()} "
            f"zip {_field(row.get('zip'), 10, True)} {_field(row.get('name'), NAME_MAX, True)} "
            f"{_field(row.get('qth'), QTH_MAX, False)}")


class WpServer:
    def __init__(self, rows_fnc, clock=time.time, own: str = ''):
        self._rows = rows_fnc
        self._clock = clock
        self.own = str(own or '').upper()
        self._lock = threading.Lock()
        self._session = {}          # session call -> (day, count, last ts)
        self._all = (None, 0)       # (day, count)
        self._sender = {}           # sender -> ts of its last '?' answer

    def _limits(self, session: str, now: float) -> str:
        day = _day(now)
        s_day, s_count, s_last = self._session.get(session, (day, 0, 0.0))
        if s_day != day:
            s_count = 0
        if s_last and now - s_last < SESSION_GAP_S:
            return RATE_GAP
        if s_count >= SESSION_DAY:
            return RATE_SESSION
        a_day, a_count = self._all
        if a_day == day and a_count >= ALL_DAY:
            return RATE_ALL
        return OK

    def _count(self, session: str, now: float):
        day = _day(now)
        s_day, s_count, _last = self._session.get(session, (day, 0, 0.0))
        self._session[session] = (day, (s_count if s_day == day else 0) + 1, now)
        a_day, a_count = self._all
        self._all = (day, (a_count if a_day == day else 0) + 1)

    def answer(self, text, sender: str, session_call: str, local: bool = False):
        """ (lines, 'ok') or (None, reason); lines = the body of the 'WP Reply' PN """
        raw = text.encode('latin-1', 'replace') if isinstance(text, str) else bytes(text or b'')
        if len(raw) > MAIL_MAX:
            return None, SIZE
        requests = parse_request(raw)[:LINES_MAX]
        if not requests:
            return None, NO_REQUEST
        session = str(session_call or '').strip().upper().split('-')[0]
        sender = str(sender or '').strip().upper()
        now = self._clock()
        with self._lock:
            why = self._limits(session, now)
            if why != OK:
                return None, why
            self._count(session, now)
            since = self._sender.get(sender, 0.0) if '?' in requests else 0.0
            if since and now - since > SINCE_DAYS * 86400:
                since = 0.0
            if '?' in requests:
                self._sender[sender] = now
                while len(self._sender) > SENDERS_MAX:
                    self._sender.pop(min(self._sender, key=self._sender.get))
        return self._build(requests, since), OK

    def _build(self, requests: list, since: float) -> list:
        rows = sorted((r for r in (self._rows() or []) if isinstance(r, dict) and r.get('call')),
                      key=lambda r: -float(r.get('changed_date') or 0))
        lines, seen = [], set()

        def take(row):
            call = str(row['call']).upper()
            if call in seen or len(seen) >= ANSWER_MAX:
                return
            seen.add(call)
            lines.append(wp_line(row))
        for req in requests:
            if req == '?':
                for row in rows:
                    if not since or float(row.get('changed_date') or 0) > since:
                        take(row)
            elif req.endswith('*'):
                for row in rows:
                    if str(row['call']).upper().startswith(req[:-1]):
                        take(row)
            else:
                hits = [r for r in rows if str(r['call']).upper().split('-')[0] == req]
                for row in hits:
                    take(row)
                if not hits:
                    lines.append(f'***  {req} not found.')
        lines.append(f'[ From WP @ {self.own} ]')
        return lines
