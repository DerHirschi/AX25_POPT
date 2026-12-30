"""PRIO 184 (rest d, idea.txt line 39 'Freedom Units: Datum', sketch DEV-GUI/SKIZZE_P184_REST.md): the date format of
the GUI - Settings > General > Location & units, value unit_cfg['date_fmt']:

  de   31.12.26   31.12.2026   31.12.     (the factory, as before)
  iso  26-12-31   2026-12-31   12-31
  us   12/31/26   12/31/2026   12/31

Only what the GUI shows (KOORDINATION 30.12.): CLI answers, texts to a partner ($date), beacons, logs and file names
keep the German form - they never call this module. Each style is as wide as the German one or narrower, so no column
of a table gets too narrow. The GUI writes its dates with a German pattern as before; this module turns the date part
of the pattern into the chosen style - for strftime and for strptime (tables sorting by their date column read the
shown text back). Tk-free, Python 3.8.

    set_style(name)                 'de' | 'iso' | 'us' (anything else: 'de')
    style() -> str
    pattern(de_pattern) -> str      the pattern in the chosen style
    strftime(de_pattern, t=None)    t: datetime, date, struct_time, epoch seconds or None (now)
    strftime_in(name, de_pattern, t=None)   the same in a given style
    strptime(text, de_pattern)      datetime; also the German form (a text shown before the switch)
    de_str(dt=None)                 as fnc.str_fnc.conv_time_DE_str ('%d.%m.%y %H:%M:%S') in the chosen style
"""
import datetime
import time

DE = 'de'
ISO = 'iso'
US = 'us'
STYLES = (DE, ISO, US)
# the German date parts, longest first, and what each becomes
_PARTS = ('%d.%m.%Y', '%d.%m.%y', '%d.%m.')
_TABLE = {
    DE: {'%d.%m.%Y': '%d.%m.%Y', '%d.%m.%y': '%d.%m.%y', '%d.%m.': '%d.%m.'},
    ISO: {'%d.%m.%Y': '%Y-%m-%d', '%d.%m.%y': '%y-%m-%d', '%d.%m.': '%m-%d'},
    US: {'%d.%m.%Y': '%m/%d/%Y', '%d.%m.%y': '%m/%d/%y', '%d.%m.': '%m/%d'},
}
DE_STR = '%d.%m.%y %H:%M:%S'        # = fnc.str_fnc.conv_time_DE_str

_style = [DE]


def normalize(name) -> str:
    name = str(name or '').strip().lower()
    return name if name in STYLES else DE


def set_style(name):
    _style[0] = normalize(name)


def style() -> str:
    return _style[0]


def pattern(de_pattern: str, name: str = None) -> str:
    """ the date part of a German strftime pattern in the style (other parts as they are) """
    table = _TABLE[normalize(name) if name is not None else _style[0]]
    out, i = [], 0
    while i < len(de_pattern):
        for part in _PARTS:
            if de_pattern.startswith(part, i):
                out.append(table[part])
                i += len(part)
                break
        else:
            out.append(de_pattern[i])
            i += 1
    return ''.join(out)


def strftime(de_pattern: str, t=None) -> str:
    return strftime_in(None, de_pattern, t)


def strftime_in(name, de_pattern: str, t=None) -> str:
    """ strftime in a given style (None: the chosen one) - e.g. the example dates of the settings choice """
    fmt = pattern(de_pattern, name)
    if t is None:
        return time.strftime(fmt)
    if isinstance(t, (int, float)):
        return time.strftime(fmt, time.localtime(t))
    if isinstance(t, time.struct_time):
        return time.strftime(fmt, t)
    return t.strftime(fmt)


def strptime(text: str, de_pattern: str) -> datetime.datetime:
    """ the style's form first, then the German one; ValueError if neither fits """
    try:
        return datetime.datetime.strptime(text, pattern(de_pattern))
    except ValueError:
        return datetime.datetime.strptime(text, de_pattern)


def de_str(dt=None) -> str:
    """ conv_time_DE_str in the style: '---' for a value that is no date (as there), a text as it is """
    if isinstance(dt, str):
        return dt
    try:
        return strftime(DE_STR, dt if dt else datetime.datetime.now())
    except (AttributeError, ValueError, TypeError, OverflowError, OSError):
        return '---'
