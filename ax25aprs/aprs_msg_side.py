"""
APRS messages: model of the side tab 'APRS' (user wish 22.12., KOORDINATION>APRS-31). Core, no tkinter.

The tab lists the messages of the message pool like the BBS tab lists mails: time, from, to, text (cut),
status. A double click opens the message window on that conversation; nothing here sends or changes a
message (the send behaviour stays in the message window).

    ReadMarks                 -> which incoming messages are read: per conversation (own, peer) the time
                                 up to which the message window showed it. The core keeps the one shared
                                 by the window and the tab (aprs_read_marks.READ_MARKS; the GUI reaches it
                                 over aprs.read_marks / aprs.read_mark, R58). Messages from before the
                                 start of PoPT count as read.
    side_rows(messages, ...)  -> rows of the tab, newest first, at most SIDE_MAX rows
    rows_key(rows)            -> cheap change key: the tab redraws only when it changes
"""
import time
from datetime import datetime

from .aprs_msg_store import msg_status
from .aprs_msg_view import _side, _ts

SIDE_MAX = 200              # rows in the tab (the pool itself is limited by Q6)
TEXT_MAX = 40               # characters of the text column; the full text is in the tooltip
CUT_MARK = '…'

# status of a row -> (symbol, string key); 'read' (incoming, seen) and 'heard' (between two other stations)
# have no status text
STATUS = {
    'new': ('●', 'aprs_side_st_new'),
    'open': ('⏳', 'aprs_side_st_open'),
    'ack': ('✔', 'aprs_side_st_ack'),
    'rej': ('⛔', 'aprs_side_st_rej'),
    'timeout': ('❌', 'aprs_side_st_timeout'),
    'noack': ('', 'aprs_side_st_noack'),
    'unsent': ('⚠', 'aprs_side_st_unsent'),
    'read': ('', ''),
    'heard': ('', ''),
}
_OWN_STATE = {'queued': 'open', 'sent': 'open', 'resent': 'open', 'ack': 'ack', 'old': 'ack',
              'rej': 'rej', 'timeout': 'timeout', 'noack': 'noack', 'unsent': 'unsent'}


class ReadMarks:
    """ read state of incoming messages per conversation (memory only) """
    def __init__(self, since: float = None):
        self.since = time.time() if since is None else float(since)
        self._until = {}

    def until(self, key) -> float:
        return max(self._until.get(tuple(key), 0.0), self.since)

    def mark(self, key, ts: float = None):
        """ conversation key (own, peer) is read up to ts (default: now) """
        key = tuple(key)
        ts = time.time() if ts is None else float(ts)
        if ts > self._until.get(key, 0.0):
            self._until[key] = ts

    def get(self, key, _default=0.0) -> float:
        """ mapping view for aprs_msg_view.conversations(read_until=...) """
        return self.until(key)

    def is_new(self, key, ts: float) -> bool:
        return ts > self.until(key)

    def to_plain(self) -> dict:
        """ {'since': ts, 'until': [[own, peer, ts], ...]} (answer of aprs.read_marks) """
        return {'since': self.since, 'until': [[k[0], k[1], ts] for k, ts in list(self._until.items())]}

    @classmethod
    def from_plain(cls, value):
        """ the way of to_plain() back; unreadable entries are left out """
        value = value if isinstance(value, dict) else {}
        try:
            marks = cls(since=float(value.get('since') or 0.0))
        except (TypeError, ValueError):
            marks = cls(since=0.0)
        for entry in value.get('until') or ():
            try:
                own, peer, ts = entry
                marks.mark((str(own), str(peer)), float(ts))
            except (TypeError, ValueError):
                continue
        return marks


def cut_text(text, limit: int = TEXT_MAX) -> str:
    text = ' '.join(str(text or '').split())
    if len(text) <= limit:
        return text
    return text[:max(limit - 1, 0)].rstrip() + CUT_MARK


def row_status(msg: dict, direction: str, ts: float, key, marks: ReadMarks) -> str:
    if direction == 'out':
        return _OWN_STATE.get(msg_status(msg), 'open')
    if direction == 'heard':
        return 'heard'
    return 'new' if marks.is_new(key, ts) else 'read'


def side_rows(messages, own_calls, marks: ReadMarks = None, limit: int = SIDE_MAX,
              text_max: int = TEXT_MAX) -> list:
    """ one row per message (acks left out), newest first:
        {'iid', 'own', 'peer', 'dir', 'ts', 'time', 'from', 'to', 'text', 'full_text', 'status'} """
    own_calls = set(own_calls or ())
    marks = ReadMarks() if marks is None else marks       # none given: read is what came before now
    rows = []
    for msg in list(messages or []):
        if not isinstance(msg, dict) or msg.get('is_ack'):
            continue
        own, peer, direction = _side(msg, own_calls)
        if not peer:
            continue
        ts = _ts(msg)
        full = str(msg.get('message_text', '') or '')
        rows.append({
            'own': own, 'peer': peer, 'dir': direction, 'ts': ts,
            'time': datetime.fromtimestamp(ts).strftime('%d.%m. %H:%M') if ts else '',
            'from': str(msg.get('from', '') or ''), 'to': str(msg.get('addresse', '') or ''),
            'text': cut_text(full, text_max), 'full_text': full,
            'msg_no': str(msg.get('msgNo', '') or ''),
            'status': row_status(msg, direction, ts, (own, peer), marks),
        })
    rows.sort(key=lambda r: -r['ts'])
    rows = rows[:max(int(limit), 0)]
    seen = {}
    for row in rows:
        base = f"{row['own']}|{row['peer']}|{row['msg_no']}|{row['ts']:.3f}"
        n = seen.get(base, 0)
        seen[base] = n + 1
        row['iid'] = base if not n else f'{base}#{n}'
    return rows


def new_count(rows) -> int:
    return sum(1 for row in rows or () if row.get('status') == 'new')


def status_cell(status: str, tr) -> str:
    """ symbol and short word of a status for the table (tr: string table lookup) """
    symbol, key = STATUS.get(status, ('', ''))
    word = tr(key) if key else ''
    return f'{symbol} {word}'.strip()


def rows_key(rows) -> tuple:
    return tuple((row['iid'], row['status']) for row in rows or ())


def conv_of(iid: str) -> tuple:
    """ row iid -> conversation key (own, peer) """
    parts = str(iid or '').split('|')
    return (parts[0], parts[1]) if len(parts) >= 2 else ('', '')
