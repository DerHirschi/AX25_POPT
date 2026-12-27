"""
PRIO 112 (doc/protokolle/linkprobe_lmin.md): the quiet link probe in the GUI, Tk-free.

Link list (tab Links): an L- link carries probe_state, last_rtt_data (10 ms), probe_info (status fields of the
other side + 't') and probe_req_sent in its peer snapshot (core/routing/routing_db.Peer.snapshot); detail_line()
is its line in the detail box, error_text() the error text in the sysop's language ("data not acknowledged").
Window "Quiet link probe" (gui/routing/linkprobe_win.py): rows of the facade linkprobe.* and the counter link
(routing.link_put, typ L-) offered after an accept.
"""
import time

from core.routing.config import getNew_link_cfg

PROBE_TYPE = 'L-'
NOACK_ERROR = 'data not acknowledged'           # core/routing/local_measure.py: unconfirmed probe
NOTHING_HEARD = 'nothing heard'                 # 3.5: rx_timeout_min without a frame of the peer
RX_MODE_KEYS = {'ui': 'lp_rx_ui', 'any': 'lp_rx_any'}
STATES = ('', 'ok', 'text', 'requested', 'noack', 'foreign')
INFO_ORDER = ('sw', 'up', 'ports', 'lq', 'rx', 'rej')
COUNT_EVERY_S = 10.0                            # link list: linkprobe.requests asked again (button "Requests (n)")


def ms(value) -> str:
    """ a time in 10 ms ticks as ms, '-' for none """
    try:
        value = int(value)
    except (TypeError, ValueError):
        return '-'
    return str(value * 10) if value > 0 else '-'


def age_text(t, now=None) -> str:
    """ how long ago (s, min, h, d), '' for no time """
    try:
        t = float(t)
    except (TypeError, ValueError):
        return ''
    if t <= 0:
        return ''
    secs = max(0, int((time.time() if now is None else now) - t))
    if secs < 120:
        return f'{secs} s'
    if secs < 7200:
        return f'{secs // 60} min'
    if secs < 172800:
        return f'{secs // 3600} h'
    return f'{secs // 86400} d'


def when(t) -> str:
    try:
        t = float(t)
    except (TypeError, ValueError):
        return ''
    if t <= 0:
        return ''
    try:
        return time.strftime('%Y-%m-%d %H:%M', time.localtime(t))
    except (OverflowError, OSError, ValueError):
        return ''


def info_text(info, tr, now=None) -> str:
    """ the status fields of the other side's ACK (sw=… up=…h ports=a/b lq rx rej) and their age; '-' without """
    if not isinstance(info, dict):
        return '-'
    parts = []
    for key in INFO_ORDER:
        if key not in info:
            continue
        value = info[key]
        if key == 'ports' and isinstance(value, (list, tuple)) and len(value) == 2:
            value = f'{value[0]}/{value[1]}'
        elif key == 'up':
            value = f'{value} h'
        parts.append(f'{key}={value}')
    if not parts:
        return '-'
    age = age_text(info.get('t'), now)
    return ' '.join(parts) + (f" ({tr('lp_info_age').format(age=age)})" if age else '')


def state_text(state, tr) -> str:
    state = str(state or '')
    return tr(f'lp_state_{state}') if state in STATES else state


def is_probe_link(peer) -> bool:
    return str(peer.get('soll_typ') or peer.get('typ') or '') == PROBE_TYPE


def detail_line(peer, tr, now=None) -> str:
    """ the detail line of an L- link; '' for every other type """
    if not is_probe_link(peer):
        return ''
    req = peer.get('probe_req_sent') or 0
    return tr('lp_detail').format(state=state_text(peer.get('probe_state'), tr), rtt=ms(peer.get('last_rtt')),
                                  data=ms(peer.get('last_rtt_data')), info=info_text(peer.get('probe_info'), tr, now),
                                  req=(tr('lp_info_age').format(age=age_text(req, now)) if req else '-'))


def error_text(error, tr) -> str:
    """ the core's error text of a link, the unconfirmed probe in the sysop's language """
    error = str(error or '')
    if error == NOACK_ERROR:
        return tr('lp_state_noack')
    if error == NOTHING_HEARD:
        return tr('lp_err_nothing_heard')
    return error


def rx_waiting(peer) -> bool:
    """ 3.5: the link is due but waits for a frame of the peer """
    return bool(peer.get('rx_gate')) and bool(peer.get('rx_waiting'))


def rx_line(peer, tr, now=None) -> str:
    """ 3.5 (L+ / L- measured only after reception): mode, time-out, last heard, 'waiting'; '' when off """
    mode = str(peer.get('rx_gate') or '')
    if mode not in RX_MODE_KEYS:
        return ''
    heard = peer.get('heard_t') or 0
    heard_text = tr('lp_info_age').format(age=age_text(heard, now)) if heard else tr('lp_rx_never')
    waiting = f"  {tr('lp_rx_waiting')}" if rx_waiting(peer) else ''
    return tr('lp_rx_line').format(mode=tr(RX_MODE_KEYS[mode]), min=peer.get('rx_timeout_min') or '-',
                                   heard=heard_text, waiting=waiting)


# ------------------------------------------------------------------ window rows
def request_values(req) -> tuple:
    digis = ' '.join(req.get('digis') or ()) or '-'
    mess = req.get('mess') or 0
    return (str(req.get('call', '')), req.get('port_id', ''), digis, when(req.get('t')), f'{mess} s' if mess else '-')


def known_values(row) -> tuple:
    return str(row.get('call', '')), row.get('port_id', ''), when(row.get('since')), str(row.get('by', '') or '')


def blocked_values(row) -> tuple:
    return str(row.get('call', '')), when(row.get('until'))


def call_ok(text) -> bool:
    """ CALL or CALL-n (n 1..15) as the facade takes it (upper case, no -0); checked again by the core """
    text = str(text or '')
    if not text or text != text.strip().upper():
        return False
    call, sep, ssid = text.partition('-')
    if not (1 <= len(call) <= 6 and call.isalnum() and call.isascii() and any(c.isdigit() for c in call)):
        return False
    if not sep:
        return True
    return ssid.isdigit() and not ssid.startswith('0') and 1 <= int(ssid) <= 15


def node_call(call) -> str:
    """ the measurer's node call: the request's source address carries its test SSID (2.3: call without SSID) """
    return str(call or '').split('-')[0]


def counter_link(req) -> dict:
    """ the counter link offered after an accept: L- to the measurer's node on the request's port and digi path
        (the reverse path of its connect) """
    return dict(getNew_link_cfg(), call=node_call(req.get('call')), port_id=int(req.get('port_id') or 0),
                digis=[str(d) for d in (req.get('digis') or ())], typ=PROBE_TYPE)


def existing_link(peers, req):
    """ the link (peer snapshot) to the measurer's node on that port, None if there is none """
    node, port = node_call(req.get('call')), req.get('port_id')
    for peer in peers or ():
        if str(peer.get('call', '')) == node and peer.get('port_id') == port:
            return peer
    return None
