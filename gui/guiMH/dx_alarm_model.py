"""Rows of the DX alarm table in the MH window (DEV-GUI G7) – Tk-free.

Input: one entry of MH.dx_alarm_perma_hist (built by get_dx_tx_alarm_his_pack) and, if known, the MyHeard
entry of that call. The alarm time ('ts') and the reason are new columns. The reason comes from the field
REASON_KEY (proposed to DEV-Statistik, G7); entries without it (older ones) show an empty reason,
APRS tracer entries (typ 'TRACE') show "APRS tracer".
"""
from datetime import datetime
from typing import Callable, Optional

from cfg.units import to_display_distance, from_display_distance

REASON_KEY       = 'reason'          # 'new' | 'lastseen' | 'dist'
UNSEEN_DAYS_KEY  = 'unseen_days'
REASON_TEXT_KEYS = {
    'new':      'dxa_reason_new',
    'lastseen': 'dxa_reason_lastseen',
    'dist':     'dxa_reason_dist',
}
TRACE_TEXT_KEY   = 'dxa_reason_trace'


def reason_text(ent: dict, tr: Callable[[str], str]) -> str:
    reason = ent.get(REASON_KEY)
    key = REASON_TEXT_KEYS.get(reason)
    if key:
        text = tr(key)
        if reason == 'lastseen':
            try:
                return text.format(int(ent.get(UNSEEN_DAYS_KEY, 0) or 0))
            except (TypeError, ValueError):
                return text.format(0)
        return text
    if ent.get('typ') == 'TRACE':
        return tr(TRACE_TEXT_KEY)
    return ''


def alarm_row(ent: dict, mh_ent, tr: Callable[[str], str], fmt_time: Callable[[Optional[datetime]], str],
              unit_cfg=None) -> tuple:
    """Values for the alarm tree; column order: call, alarm time, reason, port, loc, km, packets, route,
    first seen, last seen (the call stays first: the map uses column 0). The distance is shown in the unit of
    cfg/units.py (unit_cfg=None: POPT_CFG)."""
    pac_n, first_seen, last_seen = 'n/a', 'n/a', 'n/a'
    if mh_ent:
        pac_n      = mh_ent.pac_n
        first_seen = fmt_time(mh_ent.first_seen)
        last_seen  = fmt_time(mh_ent.last_seen)
    ts = ent.get('ts')
    return (
        f"{ent.get('call_str', '')}",
        fmt_time(ts) if isinstance(ts, datetime) else '',
        reason_text(ent, tr),
        f"{ent.get('port_id', -1)}",
        f"{ent.get('loc', '')}",
        display_distance(ent.get('dist', 'n/a'), unit_cfg),
        f"{pac_n}",
        f"{' '.join(ent.get('path', []))}",
        first_seen,
        last_seen,
    )


# ---------------------------------------------------------------- settings (GUI-27)
def parse_int_field(text, lo: int, hi: int) -> Optional[int]:
    """Value of a typed/spun number field, clamped to lo..hi; None while it is not a number (being typed)."""
    try:
        value = int(str(text).strip())
    except ValueError:
        return None
    return max(lo, min(hi, value))


def alarm_ports(checked: dict) -> list:
    """{port_id: bool} of the port check boxes -> sorted list of the real port ids (MH.parm_alarm_ports).
    The check boxes are keyed by port id, not by their position: ports need not be 0..n-1."""
    return sorted(int(port_id) for port_id, on in checked.items() if on)


# ---------------------------------------------------------------- units (GUI-27)
def display_distance(km, unit_cfg=None) -> str:
    """History/MH distance (whole km, stored metric) in the display unit, whole numbers; text ('n/a') stays.
    A number <= 0 means unknown (DEV-Statistik: 0 = UserDB entry without distance, -1 = no locator)."""
    if isinstance(km, bool) or not isinstance(km, (int, float)):
        return f'{km}'
    if km <= 0:
        return 'n/a'
    return f'{round(to_display_distance(km, unit_cfg))}'


def distance_setting_km(text, current_km: int, unit_cfg=None) -> Optional[int]:
    """Distance alarm field (display unit) -> whole km to store, or None to keep current_km: not a number,
    or the value shown for current_km (avoids drift km -> mi -> km when the field only loses focus)."""
    value = parse_int_field(text, 0, 20000)
    if value is None or value == round(to_display_distance(current_km, unit_cfg)):
        return None
    return int(round(from_display_distance(value, unit_cfg)))
