"""
    PoPT - APRS monitor: detail view of one packet (PRIO 23 G4, SKIZZE_APRS_GUI §3.4) - Tk-free part.

    RAW split into header, path and info field, the path hop by hop, how often the packet was seen in the
    last 30 s (RF / APRS-IS, from the monitor's RX buffer, read only), all decoded fields and the decisions
    of the own IGate and digi (display only, ax25aprs/aprs_decisions.py).
"""
from datetime import datetime, timedelta

from ax25aprs.aprs_constant import APRS_INET_PORT_ID
from ax25aprs.aprs_decisions import is_sent

SEEN_WINDOW_S = 30
ALIASES = ('WIDE', 'TRACE', 'RELAY', 'TEMP')
IS_MARKS = ('TCPIP', 'TCPXX')
FIELD_MAX = 200                  # characters per value in "all fields"
HIDDEN_FIELDS = ('raw',)         # shown above already


def split_raw(raw: str):
    """ 'SRC>DST,P1,P2:info' -> ('SRC>DST', ['P1', 'P2'], 'info'); anything odd -> (raw, [], '') """
    raw = str(raw or '')
    if ':' not in raw or '>' not in raw.split(':', 1)[0]:
        return raw, [], ''
    header, info = raw.split(':', 1)
    parts = header.split(',')
    return parts[0], [p for p in parts[1:] if p], info


def path_hops(path) -> list:
    """ [{'call', 'used', 'kind'}]; kind: 'digi' | 'alias' | 'q' | 'igate' | 'is'.
    In TNC2 only the last repeated hop carries '*': every hop up to it was used. """
    path = [str(p) for p in (path or [])]
    last_used = max((i for i, p in enumerate(path) if p.endswith('*')), default=-1)
    hops = []
    after_q = False
    for i, hop in enumerate(path):
        call = hop.rstrip('*')
        upper = call.upper()
        if upper.startswith('QA') and len(upper) == 3:
            kind, after_q = 'q', True
        elif after_q:
            kind = 'igate'
        elif upper in IS_MARKS:
            kind = 'is'
        elif upper.startswith(ALIASES):
            kind = 'alias'
        else:
            kind = 'digi'
        hops.append({'call': call, 'used': i <= last_used, 'kind': kind})
    return hops


def hops_used(path) -> int:
    return sum(1 for h in path_hops(path) if h['used'] and h['kind'] in ('digi', 'alias'))


def _info(pack: dict) -> str:
    return split_raw(pack.get('raw', ''))[2]


def seen(pack: dict, buffer, window_s: float = SEEN_WINDOW_S) -> dict:
    """ the same packet (same sender and info field) in the RX buffer within +-window_s of this one """
    out = {'total': 0, 'rf': 0, 'is': 0}
    frm, info, when = pack.get('from', ''), _info(pack), pack.get('rx_time')
    if not frm or not info:
        return out
    window = timedelta(seconds=window_s)
    for other in list(buffer or ()):
        if not isinstance(other, dict) or other.get('from') != frm or _info(other) != info:
            continue
        other_time = other.get('rx_time')
        if isinstance(when, datetime) and isinstance(other_time, datetime) and abs(other_time - when) > window:
            continue
        out['total'] += 1
        out['is' if str(other.get('port_id', '')) == APRS_INET_PORT_ID else 'rf'] += 1
    return out


def newest_packet_of(call: str, buffer):
    """ station/object tables hold no packet: the newest one of that call in the buffer """
    for other in reversed(list(buffer or ())):
        if isinstance(other, dict) and other.get('from') == call:
            return other
    return None


def fields(pack: dict) -> list:
    """ [(key, text)], sorted, values shortened """
    out = []
    for key in sorted(pack, key=str):
        if key in HIDDEN_FIELDS:
            continue
        value = pack[key]
        if isinstance(value, datetime):
            text = value.strftime('%Y-%m-%d %H:%M:%S')
        elif isinstance(value, (list, tuple)):
            text = ', '.join(str(v) for v in value)
        else:
            text = str(value)
        if len(text) > FIELD_MAX:
            text = text[:FIELD_MAX] + '…'
        out.append((str(key), text))
    return out


def decision_lines(decisions: dict, tr) -> list:
    """ {'igate': [...], 'digi': [...]} -> [(part, sent, text)] newest last, part 'igate' | 'digi' """
    out = []
    for part in ('igate', 'digi'):
        for when, code, detail in (decisions or {}).get(part, ()):
            stamp = datetime.fromtimestamp(when).strftime('%H:%M:%S')
            text = tr(f'aprs_dec_{code}')
            if detail:
                text = f'{text} ({detail})'
            out.append((part, is_sent(code), f'{stamp} {text}'))
    return out


def detail_rows(pack: dict, buffer, decisions: dict, tr) -> list:
    """ [(label, value)] for the detail view (label already translated) """
    if not pack:
        return []
    rows = []
    when = pack.get('rx_time')
    source = 'APRS-IS' if str(pack.get('port_id', '')) == APRS_INET_PORT_ID else f"RF Port {pack.get('port_id', '')}"
    rows.append((tr('aprs_det_packet'), ' · '.join(x for x in (
        when.strftime('%H:%M:%S') if isinstance(when, datetime) else '', source, str(pack.get('format', ''))) if x)))
    rows.append((tr('aprs_mon_c_from'), f"{pack.get('from', '')}  →  {pack.get('to', '')}"))
    hops = path_hops(pack.get('path'))
    if hops:
        text = ' → '.join(h['call'] + ('*' if h['used'] else '') for h in hops)
        rows.append((tr('aprs_mon_c_path'), f"{text}   ({tr('aprs_det_hops').format(n=hops_used(pack.get('path')))})"))
    symbol = f"{pack.get('symbol_table', '')}{pack.get('symbol', '')}"
    if symbol.strip():
        rows.append((tr('aprs_det_symbol'), symbol))
    if 'latitude' in pack and 'longitude' in pack:
        try:
            pos = f"{float(pack['latitude']):.4f} {float(pack['longitude']):.4f}"
        except (TypeError, ValueError):
            pos = f"{pack['latitude']} {pack['longitude']}"
        extra = [str(pack.get('locator', '') or '')]
        try:
            if float(pack.get('distance', -1)) >= 0:
                extra.append(f"{float(pack['distance']):.1f} km")
        except (TypeError, ValueError):
            pass
        rows.append((tr('aprs_det_position'), ' · '.join([pos] + [e for e in extra if e])))
    comment = pack.get('comment') or pack.get('status') or pack.get('message_text') or ''
    if comment:
        rows.append((tr('aprs_mon_c_text'), str(comment)))
    count = seen(pack, buffer)
    if count['total']:
        rows.append((tr('aprs_det_seen'), tr('aprs_det_seen_fmt').format(
            n=count['total'], s=SEEN_WINDOW_S, rf=count['rf'], is_=count['is'])))
    for part, _sent, text in decision_lines(decisions, tr):
        rows.append(('IGate' if part == 'igate' else 'Digi', text))
    if not (decisions or {}).get('igate') and not (decisions or {}).get('digi'):
        rows.append((tr('aprs_det_own'), tr('aprs_det_no_decision')))
    return rows
