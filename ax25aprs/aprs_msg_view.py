"""
APRS messages: view model of the new message window (PRIO 32 M5, BESTAND_APRS_MSG §2.1). Core, no tkinter.

    conversations(messages, own_calls) -> one row per (own call, partner), newest first; messages between
                                          two other stations (heard only) form their own rows ('heard')
    thread(messages, own, peer, ...)   -> bubbles of one conversation, oldest first, with status and routes
    bubble_routes(msg, ...)            -> routes of one message (aprs_msg_route): the stored way first, then
                                          the copies (_note_copy); our own message: planned path, hops heard
                                          back marked used (_note_own_echo)
Read only: nothing here sends or changes a message.
"""
from datetime import datetime

from .aprs_msg_route import message_route, own_route
from .aprs_msg_store import msg_status, msg_status_text

THREAD_MAX = 500            # bubbles per conversation shown (the store itself is limited by Q6)


def _ts(msg: dict) -> float:
    for key in ('tx_time', 'rx_time'):
        val = msg.get(key)
        if hasattr(val, 'timestamp'):
            try:
                return val.timestamp()
            except (OverflowError, OSError, ValueError):
                continue
    return 0.0


def _side(msg: dict, own_calls) -> tuple:
    """ -> (own, peer, direction) ; direction 'out' | 'in' | 'heard' """
    frm, to = str(msg.get('from', '') or ''), str(msg.get('addresse', '') or '')
    if frm in own_calls:
        return frm, to, 'out'
    if to in own_calls:
        return to, frm, 'in'
    a, b = sorted((frm, to))
    return a, b, 'heard'


def conversations(messages, own_calls, read_until=None) -> list:
    """ read_until: {(own, peer): ts} - incoming messages newer than that count as new """
    own_calls = set(own_calls or ())
    read_until = read_until or {}
    rows = {}
    for msg in list(messages or []):
        if not isinstance(msg, dict) or msg.get('is_ack'):
            continue
        own, peer, direction = _side(msg, own_calls)
        if not peer:
            continue
        key = (own, peer)
        row = rows.get(key)
        if row is None:
            row = rows[key] = {'own': own, 'peer': peer, 'heard': direction == 'heard', 'count': 0, 'new': 0,
                               'last_ts': 0.0, 'last_text': ''}
        ts = _ts(msg)
        row['count'] += 1
        if direction == 'in' and ts > read_until.get(key, 0):
            row['new'] += 1
        if ts >= row['last_ts']:
            row['last_ts'], row['last_text'] = ts, str(msg.get('message_text', '') or '')
    return sorted(rows.values(), key=lambda r: (r['heard'], -r['last_ts']))


def bubble_routes(msg: dict, own_calls=(), positions=None) -> list:
    own_calls = set(own_calls or ())
    frm = str(msg.get('from', '') or '')
    if frm in own_calls:
        return [own_route(frm, msg.get('addresse', ''), msg.get('path', []), msg.get('port_id', ''),
                          heard=msg.get('heard', ()), positions=positions)]
    own, _peer, _d = _side(msg, own_calls)
    routes = [message_route(msg, own, positions)]
    for copy in list(msg.get('copies', []) or []):
        routes.append(message_route(dict(msg, path=copy.get('path', []), via=copy.get('via', ''),
                                         port_id=copy.get('port_id', '')), own, positions))
    return routes


def thread(messages, own: str, peer: str, own_calls=(), spooled=(), max_tries: int = 0) -> list:
    """ bubbles of one conversation (oldest first); spooled: msgNo still in the spooler """
    own_calls = set(own_calls or ()) | {own}
    spooled = {str(n) for n in (spooled or ())}
    out = []
    for msg in list(messages or []):
        if not isinstance(msg, dict) or msg.get('is_ack'):
            continue
        m_own, m_peer, direction = _side(msg, own_calls)
        if (m_own, m_peer) != (own, peer):
            continue
        mine = direction == 'out'
        in_spool = str(msg.get('msgNo', '')) in spooled
        ts = _ts(msg)
        out.append({
            'key': (msg.get('from', ''), msg.get('addresse', ''), str(msg.get('msgNo', '') or ''), ts),
            'dir': direction,
            'from': msg.get('from', ''),
            'text': str(msg.get('message_text', '') or ''),
            'ts': ts,
            'time': datetime.fromtimestamp(ts).strftime('%d.%m. %H:%M') if ts else '',
            'status': msg_status(msg, in_spool) if mine else '',
            'status_text': msg_status_text(msg, in_spool, max_tries) if mine else '',
            'port': str(msg.get('port_id', '') or ''),
            'via': str(msg.get('via', '') or ''),
            'dist': msg.get('distance', -1),
            'copies': len(msg.get('copies', []) or []),
            'msg': msg,
        })
    out.sort(key=lambda b: b['ts'])
    return out[-THREAD_MAX:]
