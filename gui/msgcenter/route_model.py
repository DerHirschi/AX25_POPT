"""
PRIO 86 E8 (user wish, KOORDINATION>GUI-149): the way of a mail as a small network plan, like the APRS chat.
Tk-free. Source: the R: lines of the mail header (read() of DEV-BBS' facade gives 'header' as bytes), split by the
BBS parser helpers of bbs/bbs_fnc (time and host part; parse_path_line itself logs an ERROR for a line with less
than three parts, the preview stays quiet). The newest R: line is on top, so the way in travel direction is the list
read from the bottom: origin BBS (sender), the BBSes it passed (digi), our own BBS at the end (own).
A mail without R: lines (our own, a draft, the forward queue) shows the planned way: own BBS -> forward partner ->
destination BBS, dashed (not used yet). The hops are those of ax25aprs/aprs_msg_route, so the APRS drawing
gui/aprs/guiAPRS_SMS/route_schema.RouteSchema draws them unchanged; the time of a hop goes under its call.
"""
from typing import List, Optional

from bbs.bbs_constant import STAMP
from bbs.bbs_fnc import parse_path_host, parse_path_timestamp

ROUTE_MAX_HOPS = 8              # a long forward chain: the origin, '…', the last hops (fits 1280 px with times)
TIME_FMT_IN = '%Y-%m-%d %H:%M:%S'


def _hop(call: str, kind: str, used: bool = True, time_text: str = '') -> dict:
    call = str(call or '').strip().upper()
    label = f'{call}\n{time_text}' if time_text else call
    return {'call': label, 'kind': kind, 'used': bool(used), 'pos': None, 'port': None, 'bbs': call}


def _short_time(stamp: str) -> str:
    """ '2026-12-23 18:04:00' -> '23.12. 18:04' (the R: stamp is UTC, written as in the header) """
    stamp = str(stamp or '')
    if len(stamp) < 16 or stamp[4] != '-' or stamp[13] != ':':
        return ''
    return f'{stamp[8:10]}.{stamp[5:7]}. {stamp[11:16]}'


def header_lines(header) -> List[bytes]:
    if isinstance(header, str):
        header = header.encode('ASCII', 'ignore')
    if not isinstance(header, (bytes, bytearray)):
        return []
    return [line.strip() for line in bytes(header).replace(b'\r\n', b'\r').replace(b'\n', b'\r').split(b'\r')]


def path_hops(header) -> List[dict]:
    """ the R: lines in travel direction (oldest first): [{'bbs', 'address', 'time'}]; lines the parser cannot
        read are left out (never an error log from the preview) """
    out = []
    for line in header_lines(header):
        parts = line.split()
        if not line.startswith(STAMP) or len(parts) < 2 or b'@' not in parts[1]:
            continue
        _bid, bbs_call, address = parse_path_host(parts[1])
        if bbs_call:
            out.append({'bbs': str(bbs_call).upper(), 'address': str(address or ''),
                        'time': _short_time(parse_path_timestamp(parts[0]))})
    out.reverse()
    return out


def mail_route(mail: dict, own_bbs: str = '', partner: str = '') -> list:
    """ [hops] for RouteSchema.set_routes(): one route. Received mail: R: lines + own BBS. Without R: lines:
        the planned way own -> partner -> destination BBS (dashed). [] when there is nothing to draw. """
    mail = mail or {}
    own = str(own_bbs or '').strip().upper().split('.')[0]
    seen = path_hops(mail.get('header'))
    hops = []
    for idx, hop in enumerate(seen):
        hops.append(_hop(hop['bbs'], 'sender' if idx == 0 else 'digi', True, hop['time']))
    if len(hops) > ROUTE_MAX_HOPS:
        hops = hops[:1] + [_hop('…', 'unused', False)] + hops[-(ROUTE_MAX_HOPS - 2):]
    dest = _text_call(mail.get('to_bbs') or mail.get('to_bbs_call'))
    partner = str(partner or mail.get('partner') or '').strip().upper()
    if hops:
        if own and hops[-1]['bbs'] != own:
            hops.append(_hop(own, 'own'))
        elif own:
            hops[-1]['kind'] = 'own'
        if partner and partner != own:                  # a mail passing through, waiting for its next BBS
            hops.append(_hop(partner, 'digi', used=False))
            if dest and dest not in (partner, own):
                hops.append(_hop(dest, 'dest', used=False))
        return [hops] if len(hops) > 1 else []
    if not own:
        return []
    planned = [_hop(own, 'own')]
    if partner and partner != own:
        planned.append(_hop(partner, 'digi', used=False))
    if dest and dest not in (own, partner):
        planned.append(_hop(dest, 'dest', used=False))
    return [planned] if len(planned) > 1 else []


def _text_call(value) -> str:
    if isinstance(value, (bytes, bytearray)):
        value = bytes(value).decode('ASCII', 'ignore')
    return str(value or '').strip().upper().split('.')[0]


def route_summary(routes: list) -> Optional[str]:
    """ 'MD5BBS → MD3BBS → MD1BBS' for a tooltip or a screen reader; None without a route """
    if not routes or not routes[0]:
        return None
    return ' → '.join(h['call'].replace('\n', ' ') for h in routes[0])
