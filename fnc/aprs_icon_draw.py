"""
    PoPT - APRS symbol icons drawn at runtime (Pillow only, no Tk).

    The icon set (data/image/APRS_icons, hessu/aprs-symbols) holds the primary '/' and alternate '\\' table
    and a few pre-rendered overlays (digi '#', gateway '&'). Every other overlay - alternate symbol with a
    character 0-9 / A-Z as "symbol table" - is drawn here: the alternate base icon plus the character in
    white with a black edge, as aprs.fi does. Codes without an icon file get a placeholder instead of nothing.
"""
import string

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:     # core-only install without Pillow (PRIO 166, A11): the symbol names (normalize_key,
    Image = ImageDraw = ImageFont = None    # icon_file_name) of the web map work; drawing is the GUI's, with Pillow

SYMBOL_CODES = ''.join(chr(c) for c in range(0x21, 0x7F))     # 94 codes per table
OVERLAY_CHARS = string.digits + string.ascii_uppercase          # 36 overlays (alternate table)
TABLES = ('/', '\\')
DRAW_PX = 128                       # drawn at this size, then scaled down (smooth edges at 16 px)

_FONTS = {}


def normalize_key(key):
    """ (table, code) or 'TC' -> (table, code), or None if it is no APRS symbol """
    if isinstance(key, str) and len(key) == 2:
        key = (key[0], key[1])
    if not isinstance(key, tuple) or len(key) != 2:
        return None
    table, code = key
    if not isinstance(table, str) or not isinstance(code, str) or len(table) != 1 or len(code) != 1:
        return None
    if code not in SYMBOL_CODES or (table not in TABLES and table not in OVERLAY_CHARS):
        return None
    return table, code


def icon_file_name(table: str, code: str) -> str:
    """ file of a base symbol: 0-NN primary, 1-NN alternate, NN = code - 0x20 """
    return f"{'0' if table == '/' else '1'}-{ord(code) - 0x20:02d}.png"


def _font(px: int):
    font = _FONTS.get(px)
    if font is None:
        try:
            font = ImageFont.load_default(size=px)      # scalable font (Pillow >= 10.1 with FreeType)
        except (TypeError, ValueError, OSError, AttributeError):
            font = ImageFont.load_default()             # small bitmap font: still readable when scaled
        _FONTS[px] = font
    return font


def _draw_char(img, char: str, rel_size: float, fill, edge):
    draw = ImageDraw.Draw(img)
    w, h = img.size
    font = _font(int(h * rel_size))
    stroke = max(1, h // 14)
    try:
        box = draw.textbbox((0, 0), char, font=font, stroke_width=stroke)
    except TypeError:                                    # bitmap font without stroke support
        stroke = 0
        box = draw.textbbox((0, 0), char, font=font)
    tw, th = box[2] - box[0], box[3] - box[1]
    if th < h * rel_size * 0.4:
        # bitmap fallback font: draw small and scale up, so the character is not a dot
        small = Image.new('RGBA', (tw + 2, th + 2), (0, 0, 0, 0))
        ImageDraw.Draw(small).text((1 - box[0], 1 - box[1]), char, font=font, fill=fill)
        scale = max(1, int(h * rel_size * 0.7 / max(1, th)))
        small = small.resize((small.width * scale, small.height * scale), Image.NEAREST)
        img.alpha_composite(small, ((w - small.width) // 2, (h - small.height) // 2))
        return img
    pos = ((w - tw) / 2 - box[0], (h - th) / 2 - box[1])
    draw.text(pos, char, font=font, fill=fill, stroke_width=stroke, stroke_fill=edge)
    return img


def _finish(img, size):
    if tuple(img.size) != tuple(size):
        img = img.resize(tuple(size), Image.LANCZOS)
    return img


def draw_overlay(base, char: str, size=(16, 16)):
    """ base: PIL image of the alternate symbol (None -> placeholder disc); returns RGBA image of size """
    if base is None:
        img = _disc()
    else:
        img = base.convert('RGBA').resize((DRAW_PX, DRAW_PX), Image.LANCZOS)
    _draw_char(img, str(char)[:1], 0.68, fill=(255, 255, 255, 255), edge=(0, 0, 0, 255))
    return _finish(img, size)


def _disc():
    img = Image.new('RGBA', (DRAW_PX, DRAW_PX), (0, 0, 0, 0))
    pad = DRAW_PX // 10
    ImageDraw.Draw(img).ellipse((pad, pad, DRAW_PX - pad, DRAW_PX - pad), fill=(150, 150, 150, 255),
                                outline=(60, 60, 60, 255), width=max(2, DRAW_PX // 20))
    return img


def draw_placeholder(size=(16, 16), char='?'):
    """ grey disc with a character: symbol code without an icon file (e.g. the reserved '|') """
    img = _disc()
    _draw_char(img, str(char)[:1] or '?', 0.6, fill=(255, 255, 255, 255), edge=(40, 40, 40, 255))
    return _finish(img, size)


def draw_own(key, size=(16, 16)):
    """ own icon of an APRS symbol, drawn in code only (KOORDINATION>APRS-32): the fallback of
    fnc/gui_fnc.APRSIconTab for a symbol without an icon file (or an overlay without its base file);
    primary table a disc, alternate table a rounded square, filled in the colour of the symbol group
    (ax25aprs/aprs_symbol.category), the symbol code (or the overlay character) in white on it.
    key: (table, code) or 'TC'; an invalid key gives the placeholder. """
    from ax25aprs.aprs_symbol import PRIMARY, color, overlay_of
    key = normalize_key(key)
    if key is None:
        return draw_placeholder(size)
    table, code = key
    fill = tuple(color(key)) + (255,)
    edge = tuple(max(0, c - 70) for c in fill[:3]) + (255,)
    img = Image.new('RGBA', (DRAW_PX, DRAW_PX), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    pad, width = DRAW_PX // 12, max(2, DRAW_PX // 20)
    box = (pad, pad, DRAW_PX - pad, DRAW_PX - pad)
    if table == PRIMARY:
        draw.ellipse(box, fill=fill, outline=edge, width=width)
    else:
        try:
            draw.rounded_rectangle(box, radius=DRAW_PX // 5, fill=fill, outline=edge, width=width)
        except AttributeError:                          # Pillow < 8.2
            draw.rectangle(box, fill=fill, outline=edge, width=width)
    _draw_char(img, overlay_of(key) or code, 0.62, fill=(255, 255, 255, 255), edge=edge)
    return _finish(img, size)
