"""
Tk-free part of the shared tooltip (PRIO 40, gui/gui_classes/guiCL_tooltip.py): where the tip goes on the
screen and how help texts are picked from a parameter reference.

Parameter reference format (agreed with DEV-NetRom, KOORDINATION>GUI-87): a dict per parameter key
    {'short': ('DE', 'EN'), 'long': ('DE', 'EN') or None, 'unit': 's', 'range': (min, max), 'default': value}
Other languages fall back to EN. Only 'short' is required.
"""

LANG_DE = 'DE'
OFFSET_X = 12           # px right of the widget's left edge
OFFSET_Y = 4            # px below the widget
MARGIN = 4              # px kept free at the screen edge


def tip_position(widget_x: int, widget_y: int, widget_h: int, tip_w: int, tip_h: int,
                 screen_w: int, screen_h: int) -> tuple:
    """ (x, y) of the tip: below the widget; above it if there is no room below; never off screen. """
    x = widget_x + OFFSET_X
    y = widget_y + widget_h + OFFSET_Y
    if y + tip_h + MARGIN > screen_h:
        y = widget_y - tip_h - OFFSET_Y
    x = min(x, screen_w - tip_w - MARGIN)
    return max(MARGIN, x), max(MARGIN, y)


def pick(pair, lang: str) -> str:
    """ Text of a ('DE', 'EN') pair or a plain string; languages other than DE get EN. """
    if pair is None:
        return ''
    if isinstance(pair, str):
        return pair
    try:
        de, en = pair[0], pair[1]
    except (IndexError, TypeError, KeyError):
        return ''
    return str((de if lang == LANG_DE else en) or en or de or '')


def _fmt(value) -> str:
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def facts_line(entry: dict, lang: str) -> str:
    """ 'Bereich 1–255 s · Vorgabe 30 s' from range/unit/default ('' if none of them is given). """
    unit = str(entry.get('unit') or '')
    suffix = f' {unit}' if unit else ''
    parts = []
    rng = entry.get('range')
    if rng and len(rng) == 2:
        word = 'Bereich' if lang == LANG_DE else 'Range'
        parts.append(f'{word} {_fmt(rng[0])}–{_fmt(rng[1])}{suffix}')
    if entry.get('default') is not None:
        word = 'Vorgabe' if lang == LANG_DE else 'Default'
        parts.append(f'{word} {_fmt(entry["default"])}{suffix}')
    return ' · '.join(parts)


def help_texts(reference: dict, key: str, lang: str) -> tuple:
    """ (short, long) for a parameter key. short is the tooltip, long the '?' help (short + facts if the
    reference has no long text); ('', '') for an unknown key. """
    entry = (reference or {}).get(key)
    if not isinstance(entry, dict):
        return '', ''
    short = pick(entry.get('short'), lang)
    long_text = pick(entry.get('long'), lang) or short
    facts = facts_line(entry, lang)
    if facts:
        long_text = f'{long_text}\n\n{facts}' if long_text else facts
    return short, long_text
