"""'Seen in the net' for one station (PRIO 63 round 3, planung/NETZ_LAGEBILD/SKIZZE.md section 6): a small read-only
summary of the inventory for the user DB window and the CLI. Tk-free, no thread, no write.

    seen_summary(store, call, now=None, days=7, sysop=True) -> dict | None
    seen_line(summary, now=None) -> str                         one line, language-neutral (numbers, codes)

store: the database object (net_station_info of DEV-DB). Every error means "nothing known" (None): the display must
never break the window or a CLI command. A hidden alias (alias_hidden) is only shown to the sysop.
"""
import time

from cfg.logger_config import logger
from core.net_inventory.validate import normalize_call

SUMMARY_KEYS = ('call', 'typ', 'software', 'alias', 'first_seen', 'last_seen', 'last_src', 'last_port',
                'days_seen', 'sightings', 'sources', 'ports', 'days')


def seen_summary(store, call, now=None, days: int = 7, sysop: bool = True):
    call = normalize_call(call)
    info_fn = getattr(store, 'net_station_info', None)
    if not call or not callable(info_fn):
        return None
    now = time.time() if now is None else now
    days = min(max(int(days), 1), 31)
    try:
        row = info_fn(call, days=days, now=now)
    except Exception as ex:     # display only: a DB error must not break the caller (logged, then nothing shown)
        logger.debug(f"NetInventory: seen summary not readable: {type(ex).__name__}")
        return None
    if not isinstance(row, dict):
        return None
    day_rows = [d for d in (row.get('days') or ()) if isinstance(d, dict)]
    hidden = bool(row.get('alias_hidden'))
    return {
        'call': call,
        'typ': row.get('typ') or '',
        'software': row.get('software') or '',
        'alias': (row.get('alias') or '') if (sysop or not hidden) else '',
        'first_seen': _int(row.get('first_seen')),
        'last_seen': _int(row.get('last_seen')),
        'last_src': row.get('last_src') or '',
        'last_port': _int(row.get('last_port')),
        'days_seen': len({d.get('day') for d in day_rows if d.get('day')}),
        'sightings': sum(_int(d.get('n')) or 0 for d in day_rows),
        'sources': sorted({str(d.get('src')) for d in day_rows if d.get('src')}),
        'ports': sorted({p for p in (_int(d.get('port_id')) for d in day_rows) if p is not None}),
        'days': days,
    }


def _int(value):
    if isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):     # NULL or broken column: shown as unknown
        return None


def _age(seconds) -> str:
    seconds = max(int(seconds), 0)
    for unit, size in (('d', 86400), ('h', 3600), ('min', 60)):
        if seconds >= size:
            return f'{seconds // size} {unit}'
    return f'{seconds} s'


def seen_line(summary, now=None) -> str:
    """ e.g. '-5 min · NODE · NR · Port 1 · 5/7 d · 812×' ; '' for no summary (caller shows its own 'unknown'). """
    if not summary or summary.get('last_seen') is None:
        return ''
    now = time.time() if now is None else now
    parts = ['-' + _age(now - summary['last_seen'])]
    for key in ('typ', 'last_src'):
        if summary.get(key):
            parts.append(summary[key])
    if summary.get('alias'):
        parts.append(summary['alias'])
    if summary.get('last_port') is not None:
        parts.append(f"Port {summary['last_port']}")
    parts.append(f"{summary.get('days_seen', 0)}/{summary.get('days', 7)} d")
    if summary.get('sightings'):
        parts.append(f"{summary['sightings']}×")
    return ' · '.join(parts)


def net_seen_line(port_handler, call, sysop=False, empty='---') -> str:
    """ The one entry for front ends (GUI, later CLI): the DB access stays in the core (B-0049).
        empty when the station is unknown, there is no port handler/DB yet or the inventory is off. """
    try:
        store = port_handler.get_database()
    except Exception as ex:     # no port handler or DB yet (window opened early): nothing to show
        logger.debug(f"NetInventory: seen line not readable: {type(ex).__name__}")
        return empty
    return seen_line(seen_summary(store, call, sysop=sysop)) or empty
