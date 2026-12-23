"""
APRS symbols for the text monitor (KOORDINATION>APRS-32 item 6). Core, no tkinter, no Pillow.

    symbol_of(pack)   -> (table, code) of a decoded APRS packet (aprslib dict: position, Mic-E, object,
                         item, weather with position) or None. An overlay comes as table '0'-'9' / 'A'-'Z'
                         (alternate symbol with that character, APRS 1.01 ch. 20), like fnc/aprs_icon_draw.
    base_of(key)      -> (table, code) of the base symbol: an overlay stands on the alternate table '\\'
    overlay_of(key)   -> the overlay character or ''
    category(key)     -> rough group of the symbol (vehicle, air, water, home, infra, weather, emergency,
                         other); it picks the colour of the own drawn icon (fnc/aprs_icon_draw.draw_own)
    COLORS            -> RGB of each group

The monitor shows the same icons as MH and the map (Koordination 22.12.): the image is
root.guiIcon.get_aprs_icon_tab_16().get(symbol_of(pack)) - the icon files, overlays drawn on them, and the
own icon only where a file is missing. The groups follow the symbol meanings of APRS 1.01 appendix 2.
"""
import string

ALT = '\\'
PRIMARY = '/'
SYMBOL_CODES = ''.join(chr(c) for c in range(0x21, 0x7F))      # same sets as fnc/aprs_icon_draw (Pillow)
OVERLAY_CHARS = string.digits + string.ascii_uppercase

# APRS 1.01 appendix 2: meaning -> group (primary table '/')
_PRIMARY = {
    'vehicle': '>kuvjR<bU=fa',
    'air': "^'XOg",
    'water': 'sYC',
    'home': '-y[l$',
    'infra': '#&rnImK',
    'weather': '_W',
    'emergency': 'oh+d:!P',
}
# alternate table '\\' (and overlays on it)
_ALTERNATE = {
    'vehicle': '>kuvjb',
    'air': "^'O",
    'water': 'sC',
    'home': '-',
    'infra': '#&nr',
    'weather': '_WFUTt@',
    'emergency': '!:hz',
}
CATEGORIES = ('vehicle', 'air', 'water', 'home', 'infra', 'weather', 'emergency', 'other')
COLORS = {
    'vehicle': (30, 90, 200),
    'air': (0, 150, 190),
    'water': (0, 120, 120),
    'home': (40, 140, 40),
    'infra': (120, 60, 160),
    'weather': (215, 120, 0),
    'emergency': (200, 30, 30),
    'other': (110, 110, 110),
}


def _index(table: dict) -> dict:
    out = {}
    for group, codes in table.items():
        for code in codes:
            out.setdefault(code, group)
    return out


_INDEX = {PRIMARY: _index(_PRIMARY), ALT: _index(_ALTERNATE)}


def normalize_key(key):
    """ (table, code) or 'TC' -> (table, code), or None (same rule as fnc/aprs_icon_draw.normalize_key) """
    if isinstance(key, str) and len(key) == 2:
        key = (key[0], key[1])
    if not isinstance(key, tuple) or len(key) != 2:
        return None
    table, code = key
    if not isinstance(table, str) or not isinstance(code, str) or len(table) != 1 or len(code) != 1:
        return None
    if code not in SYMBOL_CODES or (table not in (PRIMARY, ALT) and table not in OVERLAY_CHARS):
        return None
    return table, code


def symbol_of(pack):
    """ decoded packet -> (table, code) or None """
    if not isinstance(pack, dict):
        return None
    table, code = pack.get('symbol_table'), pack.get('symbol')
    if not table or not code:
        return None
    return normalize_key((str(table), str(code)))


def base_of(key):
    key = normalize_key(key)
    if key is None:
        return None
    table, code = key
    return (table if table in (PRIMARY, ALT) else ALT), code


def overlay_of(key) -> str:
    key = normalize_key(key)
    if key is None or key[0] in (PRIMARY, ALT):
        return ''
    return key[0]


def category(key) -> str:
    base = base_of(key)
    if base is None:
        return 'other'
    table, code = base
    return _INDEX[table].get(code, 'other')


def color(key) -> tuple:
    return COLORS[category(key)]
