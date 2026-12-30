"""Routing locks for the routing window (PRIO 10, sketch DEV-GUI/berichte/SKIZZE_PRIO10_SPERREN.md). Tk-free.

Data: snapshot part 'locks' of the routing engine (DEV-NetRom, core/routing/locks.py). The columns show the
short marks of the core ('E< E> T R2 P1', the same as CLI ROUTING LOCKS, user decision N89), the tooltips and
the link detail one line per lock with source and time. Changing a lock stays where it is today (link dialog,
tab Check): the window only points there.
"""
import time

from core.routing.locks import (ALL, EXPORT, FLAP, PENALTY, ROUTE, SRC_AUTO, SRC_CHECK, SRC_FLAP, SRC_LINK_CFG,
                                SRC_MANUAL, SRC_PROBATION, TRANSIT, for_dest, for_link)
import fnc.date_fmt as date_fmt  # PRIO 184 (rest d): the date format of the GUI

SOURCE_KEYS = {
    SRC_LINK_CFG: 'rtl_src_link_cfg',
    SRC_AUTO: 'rtl_src_auto',
    SRC_MANUAL: 'rtl_src_manual',
    SRC_CHECK: 'rtl_src_check',
    SRC_PROBATION: 'rtl_src_probation',
    SRC_FLAP: 'rtl_src_flap',
}


def link_codes(locks: dict, call: str) -> str:
    return str(((locks or {}).get('links') or {}).get(call, {}).get('codes', '') or '')


def dest_codes(locks: dict, call: str) -> str:
    return str(((locks or {}).get('dests') or {}).get(call, {}).get('codes', '') or '')


def fmt_time(ts, now: float) -> str:
    """ HH:MM today, else DD.MM. HH:MM ('' for none) """
    if not ts:
        return ''
    local = time.localtime(ts)
    if time.localtime(now)[:3] == local[:3]:
        return time.strftime('%H:%M', local)
    return date_fmt.strftime('%d.%m. %H:%M', local)


def lock_what(entry: dict, tr) -> str:
    """ What is locked, in words """
    kind, link, other = entry.get('kind'), entry.get('link', ''), entry.get('other', '')
    if kind == EXPORT and entry.get('self_only'):
        return tr('rtl_export_self_only').format(other)
    if kind == EXPORT and other == ALL:
        return tr('rtl_export_all_both' if entry.get('both') else 'rtl_export_all').format(link)
    if kind == EXPORT:
        return tr('rtl_export_both' if entry.get('both') else 'rtl_export').format(link, other)
    if kind == TRANSIT and entry.get('self_only'):
        return tr('rtl_transit_self_only').format(link)
    if kind == TRANSIT and other == ALL:
        return tr('rtl_transit_all').format(link)
    if kind == TRANSIT:
        return tr('rtl_transit').format(link, other)
    if kind == PENALTY:
        return tr('rtl_penalty').format(entry.get('dest', ''), entry.get('via', ''), entry.get('factor', 0))
    if kind == FLAP:
        return tr('rtl_flap').format(link, entry.get('factor', 0))
    if kind == ROUTE:
        return tr('rtl_route').format(entry.get('dest', ''), entry.get('via', ''))
    return str(kind)


def lock_when(entry: dict, tr, now: float) -> str:
    """ 'seit Start' / 'seit 14:02', plus ', bis 15:02' for route check locks """
    since = entry.get('since')
    text = tr('rtl_since_start') if since is None else (tr('rtl_since').format(fmt_time(since, now)) if since else '')
    until = entry.get('until') or 0.0
    if entry.get('source') in (SRC_CHECK, SRC_FLAP) and until:
        text = (text + ', ' if text else '') + tr('rtl_until').format(fmt_time(until, now))
    return text


def lock_line(entry: dict, tr, now: float = None) -> str:
    """ One lock: what, source (manual/automatic and where), time """
    now = time.time() if now is None else now
    source = tr(SOURCE_KEYS[entry['source']]) if entry.get('source') in SOURCE_KEYS else str(entry.get('source', ''))
    when = lock_when(entry, tr, now)
    return f"{lock_what(entry, tr)} – {source}" + (f", {when}" if when else '')


def _hint(entries: list, tr) -> list:
    """ Where a lock is changed (the window does not change locks itself, N89) """
    out = []
    if any(e.get('kind') in (EXPORT, TRANSIT) and e.get('source') == SRC_LINK_CFG for e in entries):
        out.append(tr('rtl_hint_link'))
    if any(e.get('kind') in (EXPORT, TRANSIT) and e.get('source') == SRC_AUTO for e in entries):
        out.append(tr('rtl_hint_auto'))
    if any(e.get('kind') in (ROUTE, PENALTY, FLAP) for e in entries):
        out.append(tr('rtl_hint_check'))
    return out


def link_lines(locks: dict, call: str, tr, now: float = None) -> list:
    """ Tooltip / link detail: every lock that concerns this link, then where to change it """
    entries = for_link(locks or {}, call)
    return [lock_line(e, tr, now) for e in entries] + _hint(entries, tr)


def dest_lines(locks: dict, call: str, tr, now: float = None) -> list:
    """ Tooltip for a destination: its blocked ways and ways on probation """
    entries = for_dest(locks or {}, call)
    return [lock_line(e, tr, now) for e in entries] + _hint(entries, tr)


def counts(locks: dict) -> dict:
    """ Number of locks per kind (summary line / system schema) """
    out = {EXPORT: 0, TRANSIT: 0, ROUTE: 0, PENALTY: 0}
    for entry in (locks or {}).get('entries', []):
        if entry.get('kind') in out:
            out[entry['kind']] += 1
    return out
