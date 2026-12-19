"""
ASCII building blocks for the CLI status/statistics outputs (STATUS, FWDINFO STATUS, STAT).

Agreed with DEV-NetRom, DEV-BBS and DEV-Statistik (DEV-CLI/berichte/ABSTIMMUNG_CLI_STATUSAUSGABEN.md):
  * 7-bit ASCII only, at most 79 characters per line, lines end with '\\r' when joined
  * fixed short English keywords (user decision, KOORDINATION>CLI-17)
  * one symbol table for node and BBS (SYM); the GUI column lives at DEV-GUI
  * numbers with a decimal point; units only through cfg/units.py
  * fields marked 'sysop_only' by the model/provider are dropped for other users without a gap
The area formatters (node: DEV-NetRom, BBS: DEV-BBS) build their lines with these helpers; the CLI
commands stay thin. Core module: no GUI, no I/O, Python 3.8.
"""
import math
import time

from cfg import units

LINE_WIDTH = 79
BAR_WIDTH  = 10
NONE_TXT   = '-'

# Meaning -> ASCII (agreement §2). Keys are what models/providers put into their snapshots.
SYM = {
    'ok':        'on',      # good / on
    'degraded':  '~',       # limited
    'error':     '!!',      # error
    'off':       'off',     # off
    'out':       '==>',     # L2 connected, we built it up
    'in':        '<==',     # L2 connected, the other side built it up
    'setup':     '..>',     # link setup (BBS: also SID exchange)
    'teardown':  '<..',     # link teardown
    'through':   '<=>',     # through the node
    'send':      '>>',      # BBS sends
    'recv':      '<<',      # BBS receives
    'nego':      '<>',      # BBS negotiation (SID, FS)
    'idle':      '--',      # resting / waiting
    'disabled':  'xx',      # switched off by profile, lock or setting
    'warn':      '!',       # warning (line prefix)
}

SEVERITY_PREFIX = {'info': '', 'ok': '', 'warn': '! ', 'alarm': '!! '}


def sym(key: str) -> str:
    """ ASCII symbol for a meaning key; unknown keys give '?'. """
    return SYM.get(key, '?')


def digi(call: str) -> str:
    """ Digi path element: '-> (DIGI MD1NOD-2) ->'. """
    return '-> (DIGI {}) ->'.format(ascii_only(call))


def severity_prefix(severity) -> str:
    return SEVERITY_PREFIX.get(severity, '')


# ---------------------------------------------------------------------------
# text safety

def ascii_only(text) -> str:
    """ str() of text, every non-printable / non-ASCII character replaced by '?'. """
    if text is None:
        return ''
    return ''.join(c if ' ' <= c <= '~' else '?' for c in str(text))


def clip(text, width: int = LINE_WIDTH) -> str:
    """ ASCII text cut to width (no wrap). """
    text = ascii_only(text)
    return text[:max(0, width)]


# ---------------------------------------------------------------------------
# numbers

def _num(value):
    """ float/int or None (bool, NaN, inf and junk are None). """
    if isinstance(value, bool):
        return None
    if not isinstance(value, (int, float)):
        try:
            value = float(value)
        except (TypeError, ValueError):
            return None
    if math.isnan(value) or math.isinf(value):
        return None
    return value


def fmt_bytes(n) -> str:
    """ 840, 3.2k, 12k, 1.1M, 2.0G (1k = 1024); '-' if unknown. """
    value = _num(n)
    if value is None or value < 0:
        return NONE_TXT
    for suffix in ('', 'k', 'M', 'G', 'T'):
        if value < 1024 or suffix == 'T':
            if not suffix:
                return str(int(value))
            return '{:.1f}{}'.format(value, suffix) if value < 10 else '{}{}'.format(int(value), suffix)
        value /= 1024.0
    return NONE_TXT     # pragma: no cover


def fmt_rate(bytes_s) -> str:
    """ bytes per second: '3.2k/s'. """
    text = fmt_bytes(bytes_s)
    return text if text == NONE_TXT else text + '/s'


def fmt_pct(value) -> str:
    """ whole percent: '31%'. """
    value = _num(value)
    if value is None:
        return NONE_TXT
    return '{}%'.format(int(round(value)))


def fmt_delta(pct) -> str:
    """ change compared with the previous period: '+12%', '-3%', '+0%'. """
    value = _num(pct)
    if value is None:
        return NONE_TXT
    value = int(round(value))
    return '{}{}%'.format('+' if value >= 0 else '', value)


def fmt_ms(value) -> str:
    """ milliseconds: '840ms'. """
    value = _num(value)
    if value is None or value < 0:
        return NONE_TXT
    return '{}ms'.format(int(round(value)))


def fmt_count(value) -> str:
    value = _num(value)
    if value is None:
        return NONE_TXT
    if value == int(value):
        return str(int(value))
    return '{:.1f}'.format(value)


def fmt_age(seconds) -> str:
    """ age/duration in one unit: '4s', '12m', '3h', '2d'. """
    value = _num(seconds)
    if value is None or value < 0:
        return NONE_TXT
    value = int(value)
    if value < 60:
        return '{}s'.format(value)
    if value < 3600:
        return '{}m'.format(value // 60)
    if value < 86400:
        return '{}h'.format(value // 3600)
    return '{}d'.format(value // 86400)


def fmt_uptime(seconds) -> str:
    """ uptime with two units: '3d04h', '4h12m', '12m'. """
    value = _num(seconds)
    if value is None or value < 0:
        return NONE_TXT
    value = int(value)
    days, rest = divmod(value, 86400)
    hours, rest = divmod(rest, 3600)
    minutes = rest // 60
    if days:
        return '{}d{:02d}h'.format(days, hours)
    if hours:
        return '{}h{:02d}m'.format(hours, minutes)
    return '{}m'.format(minutes)


def fmt_clock(ts) -> str:
    """ local time 'HH:MM' of a unix timestamp. """
    value = _num(ts)
    if value is None or value <= 0:
        return NONE_TXT
    return time.strftime('%H:%M', time.localtime(value))


def bar(value, width: int = BAR_WIDTH) -> str:
    """ load/progress bar '[###.......]'; value 0..100 (percent). """
    pct = _num(value)
    if pct is None:
        return NONE_TXT
    pct = min(100.0, max(0.0, pct))
    filled = int(round(pct * width / 100.0))
    return '[{}{}]'.format('#' * filled, '.' * (width - filled))


def fmt_value(value, unit: str = 'count', cfg=None) -> str:
    """ value by statistics unit (MetricDef/ColumnDef.unit); physical units through cfg/units.py.
        Returns '-' for unknown values. """
    if _num(value) is None:
        return NONE_TXT
    if unit == 'bytes':
        return fmt_bytes(value)
    if unit == 'bytes_s':
        return fmt_rate(value)
    if unit in ('percent', 'humidity'):
        return fmt_pct(value)
    if unit == 'ms':
        return fmt_ms(value)
    if unit == 's':
        return fmt_age(value)
    unit_fnc = {
        'distance':    lambda v, c: units.fmt_distance(v, c, decimals=0),   # as LMH/DXLIST
        'altitude':    units.fmt_altitude,
        'speed':       units.fmt_speed,
        'wind':        units.fmt_wind,
        'temperature': units.fmt_temperature,
        'rain':        units.fmt_rain,
        'pressure':    units.fmt_pressure,
    }.get(unit)
    if unit_fnc is not None:
        text = unit_fnc(value, cfg)
        return ascii_only(text.replace('\u00b0', '')).replace(' ', '') if text else NONE_TXT   # 21.5C
    return fmt_count(value)


# ---------------------------------------------------------------------------
# rights

def visible(item, sysop: bool) -> bool:
    """ False for an item marked sysop_only (dict key or attribute) when the user is no sysop. """
    if sysop:
        return True
    if isinstance(item, dict):
        return not item.get('sysop_only', False)
    return not getattr(item, 'sysop_only', False)


def filter_visible(items, sysop: bool) -> list:
    return [item for item in items if visible(item, sysop)]


# ---------------------------------------------------------------------------
# lines and tables

class Column:
    """ One table column. align '<' left, '>' right. """
    __slots__ = ('title', 'width', 'align', 'sysop_only')

    def __init__(self, title: str, width: int, align: str = '<', sysop_only: bool = False):
        self.title      = title
        self.width      = int(width)
        self.align      = align
        self.sysop_only = bool(sysop_only)


def _cell(text, col: Column) -> str:
    text = clip(text, col.width)
    return text.rjust(col.width) if col.align == '>' else text.ljust(col.width)


def table(columns, rows, sysop: bool = True, header: bool = True) -> list:
    """ Fixed-width lines: one header line (no underline), one line per row.
        rows: sequences in column order; sysop_only columns are dropped for non-sysops. """
    keep = [i for i, col in enumerate(columns) if visible(col, sysop)]
    cols = [columns[i] for i in keep]
    lines = []
    if header:
        lines.append(clip(' '.join(_cell(c.title, c) for c in cols).rstrip()))
    for row in rows:
        cells = [row[i] if i < len(row) else '' for i in keep]
        lines.append(clip(' '.join(_cell(v, c) for v, c in zip(cells, cols)).rstrip()))
    return lines


def header_line(left: str, right: str = '', width: int = LINE_WIDTH) -> str:
    """ Head line with the right part (usually the clock) aligned to the right edge. """
    left, right = ascii_only(left), ascii_only(right)
    if not right:
        return clip(left, width)
    room = width - len(right) - 1
    return clip(left, room).ljust(room) + ' ' + right


def limit(lines, max_lines: int, more_cmd: str = '') -> list:
    """ First max_lines lines plus '+n more (more_cmd)' if lines were left out. """
    lines = list(lines)
    if max_lines < 0 or len(lines) <= max_lines:
        return lines
    rest = len(lines) - max_lines
    hint = '+{} more'.format(rest) + (' ({})'.format(more_cmd) if more_cmd else '')
    return lines[:max_lines] + [clip(hint)]


def not_available(area: str) -> str:
    return clip('{}: not available'.format(area))


def to_text(lines) -> str:
    """ Lines to CLI text: each line clipped to 79 ASCII characters, '\\r' line ends. """
    return ''.join(clip(line) + '\r' for line in lines)
