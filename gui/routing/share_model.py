"""Several node programs behind one AXIP address (NETROM-107, R48) in the routing window. Tk-free.

Data: the link rows of the engine snapshot carry share_state ('' / 'warn' / 'locked'), share_reason (English,
internal: 'N anomalies (kind, kind)' or 'same AXIP address'), share_calls, share_next_check (epoch s, 0 = none)
and share_hint (German fallback). The GUI shows its own texts in the eleven languages; a reason it does not know
is shown as it comes. Release by hand: engine action 'axip_unlock' (call, port_id), CLI ROUTING UNLOCK.
Settings: routing['axip_share'] (core/routing/config.py AXIP_SHARE_LIMITS / AXIP_SHARE_SWITCHES, allow: bridges).
"""
from __future__ import annotations

import re
import time

from core.routing.config import AXIP_SHARE_ALLOW_MAX, AXIP_SHARE_LIMITS, AXIP_SHARE_SWITCHES, \
    norm_share_addr, normalize_axip_share_cfg
import fnc.date_fmt as date_fmt  # PRIO 184 (rest d): the date format of the GUI

SWITCHES = ('enabled', 'lock', 'lock_fixed')
VALUES = ('anomalies', 'window', 'recheck_1', 'recheck_2', 'recheck_3')
KINDS = ('l3rtt_timeout', 'cross_down', 'foreign_l3')
_ANOMALIES = re.compile(r'^\s*(\d+)\s+anomal(?:y|ies)\s*\((.*)\)\s*\Z')
assert set(SWITCHES) == set(AXIP_SHARE_SWITCHES) and set(VALUES) == set(AXIP_SHARE_LIMITS)


def doc_key(key: str) -> str:
    """param_doc key of a setting (tooltip)"""
    return f'axip_share.{key}'


def limits(key: str) -> tuple:
    """(low, high) of a number setting"""
    return tuple(AXIP_SHARE_LIMITS[key][1:])


def form(cfg) -> dict:
    """widget values of routing['axip_share']: bools for the switches, text for the numbers, 'allow' the list of
    allowed addresses (bridges, 'ip:port')"""
    share = normalize_axip_share_cfg(cfg)
    result = {key: bool(share[key]) for key in SWITCHES}
    result.update({key: str(share[key]) for key in VALUES})
    result['allow'] = list(share['allow'])
    return result


def add_allowed(allowed: list, text) -> tuple:
    """(new list, normalized address or '' when invalid); a known address is not added twice, at most
    AXIP_SHARE_ALLOW_MAX entries"""
    addr = norm_share_addr(text)
    allowed = list(allowed or [])
    if addr and addr not in allowed and len(allowed) < AXIP_SHARE_ALLOW_MAX:
        allowed.append(addr)
    return allowed, addr


def collect(values: dict) -> dict:
    """routing['axip_share'] from the widget values; numbers are clamped like the core does it"""
    return normalize_axip_share_cfg(dict(values or {}))


def state(peer) -> str:
    return str((peer or {}).get('share_state') or '')


def is_locked(peer) -> bool:
    return state(peer) == 'locked'


def reason_text(reason, s) -> str:
    """the internal English reason in the GUI language"""
    reason = str(reason or '').strip()
    if not reason:
        return ''
    if reason == 'same AXIP address':
        return s('rt_share_reason_same')
    match = _ANOMALIES.match(reason)
    if match is None:
        return reason
    kinds = [k.strip() for k in match.group(2).split(',') if k.strip()]
    names = [s(f'rt_share_kind_{k}') if k in KINDS else k for k in kinds]
    return s('rt_share_reason_anomalies').format(num=int(match.group(1)), kinds=', '.join(names))


def fmt_check(ts, now: float) -> str:
    """HH:MM today, else DD.MM. HH:MM ('' for none)"""
    try:
        ts = float(ts or 0)
    except (TypeError, ValueError):
        return ''
    if ts <= 0:
        return ''
    local = time.localtime(ts)
    if time.localtime(now)[:3] == local[:3]:
        return time.strftime('%H:%M', local)
    return date_fmt.strftime('%d.%m. %H:%M', local)


def state_line(peer, s, now: float | None = None) -> str:
    """'locked: <reason>, next check hh:mm' / 'Warning: <hint>' / '' for the link row"""
    now = time.time() if now is None else now
    kind = state(peer)
    if kind == 'locked':
        text = s('rt_share_locked').format(reason=reason_text(peer.get('share_reason'), s)
                                           or s('rt_share_reason_same'))
        check = fmt_check(peer.get('share_next_check'), now)
        if check:
            text += ', ' + s('rt_share_next_check').format(time=check)
        return text
    if kind == 'warn':
        return s('rt_share_warn').format(hint=s('rt_share_sysop_hint'))
    return ''


def detail_lines(peer, s, now: float | None = None) -> list:
    """lines for the link detail: state, the calls at the address and, when locked, the sysop hint"""
    line = state_line(peer, s, now)
    if not line:
        return []
    calls = ' '.join(str(c) for c in (peer.get('share_calls') or [])) or '-'
    lines = [s('rt_share_detail').format(state=line, calls=calls)]
    if is_locked(peer):
        lines.append('  ' + s('rt_share_sysop_hint'))
    return lines
