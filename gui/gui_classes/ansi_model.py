"""ANSI colours for the QSO window (DEV-GUI G8, question 13; R82 GUI-2-161: styles, 256 colours, RGB) – Tk-free.

Only SGR (ESC [ ... m) is interpreted: 0 reset, 1 bold, 2 dim (the text colour halfway to the background),
3 italic, 4 underline, 7 inverse (text and background colour swapped), 9 crossed out, with their resets 22 (bold
and dim), 23, 24, 27, 29; 5/6 (blink) and 25 are swallowed (nothing blinks), 8 (hidden) as well (no hidden text);
30-37/90-97 foreground, 40-47/100-107 background, 39/49 default; 38;5;n / 48;5;n the xterm 256 colours,
38;2;r;g;b / 48;2;r;g;b RGB as a Tk colour #rrggbb (each channel rounded to 4 bits, RGB_STEP: fewer tags).
Every other escape sequence is removed and never executed: other CSI (cursor, erase, modes, device status –
PoPT never answers), OSC (title, hyperlink, clipboard) up to BEL/ST, DCS/APC/PM/SOS up to ST, single ESC.
Limits: CSI at most CSI_MAX chars between '[' and the final byte (64: the longest SGR that SGR_MAX_PARAMS allows,
16 x 3 digits + 15 ';' = 63, fits - R82 SECURITY>GUI-2-31) and SGR_MAX_PARAMS parameters with at most 3 digits, strings at most
STR_MAX chars; a sequence beyond a limit is dropped. A sequence split over several packets is kept per
decoder (one per channel) with the same limits.
8-bit C1 controls (CSI 0x9b, OSC 0x9d, DCS 0x90, SOS 0x98, PM 0x9e, APC 0x9f, ST 0x9c) are handled like their
ESC forms. Hidden text is not possible: when the text colour equals the background (or has almost no
contrast to it), the text colour of the station tag is used instead (DEV-Security, SECURITY>GUI-2).

AnsiDecoder.feed(text) -> [(segment, style)], style None = default, else (fg, bg, flags): fg/bg None, an index
0..255 or '#rrggbb'; flags the bits BOLD DIM ITALIC UNDERLINE INVERSE STRIKE (BOLD = 1: the older (fg, bg, True)
is the same style). style_tag(base, style) gives one combined Tk tag name per (base tag, style), so the QSO window
keeps exactly one tag per text piece (the inactive-channel buffer ChVars.new_tags relies on that); the tags of
older versions (fg.bg.0|1) still parse.
TagBudget: at most TAGS_MAX fine and COARSE_MAX coarse (16 colours, bold) combined tags per QSO window, the rest
in the base tag - with RGB the number of tags could grow without end (GUI-2-161).
"""
from functools import lru_cache
from typing import List, Optional, Tuple, Union

ESC = '\x1b'
BEL = '\x07'
CSI_MAX = 64                    # chars between '[' and the final byte (R82: was 32 counted from ESC)
SGR_MAX_PARAMS = 16
STR_MAX = 256

# xterm default 16 colours
PALETTE = (
    '#000000', '#cd0000', '#00cd00', '#cdcd00', '#0000ee', '#cd00cd', '#00cdcd', '#e5e5e5',
    '#7f7f7f', '#ff0000', '#00ff00', '#ffff00', '#5c5cff', '#ff00ff', '#00ffff', '#ffffff',
)
TAG_SEP = '~a'
_C1_TO_ESC = {'\x9b': ESC + '[', '\x9d': ESC + ']', '\x90': ESC + 'P', '\x98': ESC + 'X', '\x9e': ESC + '^',
              '\x9f': ESC + '_', '\x9c': ESC + '\\'}
_C1_TABLE = str.maketrans(_C1_TO_ESC)
MIN_CONTRAST = 3.0              # WCAG contrast ratio below which a text colour is replaced (R82: was 1.5)

BOLD, DIM, ITALIC, UNDERLINE, INVERSE, STRIKE = 1, 2, 4, 8, 16, 32
FLAGS_ALL = 63
_SET = {1: BOLD, 2: DIM, 3: ITALIC, 4: UNDERLINE, 7: INVERSE, 9: STRIKE}
_CLEAR = {22: BOLD | DIM, 23: ITALIC, 24: UNDERLINE, 27: INVERSE, 29: STRIKE}
_SWALLOW = {5, 6, 8, 21, 25, 28}           # blink, hidden, double underline: no effect, no error
RGB_STEP = 17                               # 0x11: an RGB channel rounded to 16 steps (#rgb as #rrggbb)
DIM_MIX = 0.5                               # dim: the text colour this far to the background
TAGS_MAX = 256                              # fine combined tags per QSO window (TagBudget)
COARSE_MAX = 128                            # beyond: 16 colours + bold, then the base tag
PRUNE_EVERY = 64                            # a full pool asks live() again only after this many misses

Colour = Union[None, int, str]
Style = Optional[Tuple[Colour, Colour, int]]


def xterm_colour(n: int) -> str:
    """ #rrggbb of the xterm 256 colour n: 0..15 PALETTE, 16..231 the 6x6x6 cube, 232..255 grey """
    if n < 16:
        return PALETTE[n]
    if n < 232:
        n -= 16
        lv = (0, 95, 135, 175, 215, 255)
        return '#%02x%02x%02x' % (lv[n // 36], lv[n // 6 % 6], lv[n % 6])
    g = 8 + 10 * (n - 232)
    return '#%02x%02x%02x' % (g, g, g)


def rgb_colour(r: int, g: int, b: int) -> str:
    """ #rrggbb, each channel rounded to RGB_STEP """
    return '#' + ''.join('%02x' % (round(c / RGB_STEP) * RGB_STEP) for c in (r, g, b))


def colour_of(c: Colour) -> Optional[str]:
    """ the Tk colour of an ANSI colour (None: default) """
    if c is None:
        return None
    if isinstance(c, str):
        return c
    return xterm_colour(c)


class AnsiDecoder:
    def __init__(self):
        self.fg: Colour = None
        self.bg: Colour = None
        self.flags = 0
        self._pending = ''          # unfinished escape sequence from the previous packet

    # ------------------------------------------------------------ state
    @property
    def bold(self) -> bool:
        return bool(self.flags & BOLD)

    def reset(self):
        self.fg, self.bg, self.flags = None, None, 0
        self._pending = ''

    @property
    def style(self) -> Style:
        if self.fg is None and self.bg is None and not self.flags:
            return None
        return self.fg, self.bg, self.flags

    # ------------------------------------------------------------ input
    def feed(self, text: str) -> List[Tuple[str, Style]]:
        text = self._pending + (text or '').translate(_C1_TABLE)
        self._pending = ''
        out: List[Tuple[str, Style]] = []
        buf = []
        i, n = 0, len(text)

        def flush():
            if buf:
                seg = ''.join(buf)
                buf.clear()
                if out and out[-1][1] == self.style:
                    out[-1] = (out[-1][0] + seg, self.style)
                else:
                    out.append((seg, self.style))

        while i < n:
            ch = text[i]
            if ch != ESC:
                buf.append(ch)
                i += 1
                continue
            end, kind = self._scan(text, i)
            if end is None:                     # incomplete at the end: keep for the next packet
                if n - i <= max(CSI_MAX, STR_MAX):
                    self._pending = text[i:]
                i = n
                break
            if kind is not None:                # SGR parameters
                flush()
                self._apply_sgr(kind)
            i = end
        flush()
        return out

    # ------------------------------------------------------------ parsing
    @staticmethod
    def _scan(text: str, i: int):
        """ESC at i -> (index after the sequence, SGR params or None); (None, None) if unfinished."""
        n = len(text)
        if i + 1 >= n:
            return None, None
        nxt = text[i + 1]
        if nxt == '[':                                          # CSI
            j = i + 2
            while j < n and j - (i + 2) <= CSI_MAX:
                c = text[j]
                if '\x40' <= c <= '\x7e':                       # final byte
                    params = text[i + 2:j]
                    if c == 'm' and all(p in '0123456789;' for p in params):
                        return j + 1, params
                    return j + 1, None
                if not ('\x20' <= c <= '\x3f'):                 # not a parameter/intermediate byte
                    return j, None                              # broken sequence: drop ESC [ ...
                j += 1
            if j - (i + 2) > CSI_MAX:
                return j, None                                  # too long: drop what was read
            return None, None
        if nxt in ']PX^_':                                      # OSC, DCS, SOS, PM, APC: string up to BEL/ST
            j = i + 2
            while j < n and j - i <= STR_MAX:
                if text[j] == BEL:
                    return j + 1, None
                if text[j] == ESC:
                    if j + 1 >= n:
                        return None, None
                    if text[j + 1] == '\\':
                        return j + 2, None
                j += 1
            if j - i > STR_MAX:
                return j, None
            return None, None
        return i + 2, None                                      # ESC + one char (e.g. ESC c, ESC 7)

    def _apply_sgr(self, params: str):
        parts = params.split(';') if params else ['0']
        if len(parts) > SGR_MAX_PARAMS:
            return
        nums = []
        for p in parts:
            if len(p) > 3:
                return
            nums.append(int(p) if p else 0)
        k = 0
        while k < len(nums):
            v = nums[k]
            if v == 0:
                self.fg, self.bg, self.flags = None, None, 0
            elif v in _SET:
                self.flags |= _SET[v]
            elif v in _CLEAR:
                self.flags &= ~_CLEAR[v]
            elif v in _SWALLOW:
                pass
            elif 30 <= v <= 37:
                self.fg = v - 30
            elif 90 <= v <= 97:
                self.fg = v - 90 + 8
            elif v == 39:
                self.fg = None
            elif 40 <= v <= 47:
                self.bg = v - 40
            elif 100 <= v <= 107:
                self.bg = v - 100 + 8
            elif v == 49:
                self.bg = None
            elif v in (38, 48):                                 # extended colour: 5;n or 2;r;g;b
                col, used = None, 0
                if k + 1 < len(nums) and nums[k + 1] == 5:
                    used = 2
                    if k + 2 < len(nums) and nums[k + 2] <= 255:
                        col = nums[k + 2]
                elif k + 1 < len(nums) and nums[k + 1] == 2:
                    used = 4
                    rgb = nums[k + 2:k + 5]
                    if len(rgb) == 3 and max(rgb) <= 255:
                        col = rgb_colour(*rgb)
                else:
                    return                                      # unknown kind: its length unknown, rest ignored
                if col is not None:
                    if v == 38:
                        self.fg = col
                    else:
                        self.bg = col
                k += used
            k += 1


def strip_ansi(text: str) -> str:
    """Text without any escape sequence (styles dropped)."""
    return ''.join(seg for seg, _style in AnsiDecoder().feed(text))


def _code(c: Colour) -> str:
    if c is None:
        return ''
    if isinstance(c, str):
        return 'x' + c[1:]
    return str(c)


def _colour_code(s: str) -> Colour:
    """ '' None, 0..255, x + 6 hex digits '#rrggbb'; ValueError otherwise """
    if not s:
        return None
    if s[0] == 'x':
        if len(s) != 7 or any(ch not in '0123456789abcdef' for ch in s[1:]):
            raise ValueError(s)
        return '#' + s[1:]
    if not s.isdigit() or len(s) > 3 or not 0 <= int(s) <= 255:
        raise ValueError(s)
    return int(s)


def style_tag(base: str, style: Style) -> str:
    """Combined Tk tag for base tag + style; the base tag itself for the default style."""
    if style is None:
        return base
    fg, bg, flags = style
    return f"{base}{TAG_SEP}{_code(fg)}.{_code(bg)}.{int(flags)}"


def parse_style_tag(tag: str):
    """Combined tag -> (base, style); (tag, None) for an ordinary tag or a broken code. Tags of older versions
    (fg.bg.0|1, 16 colours) give the same style."""
    if TAG_SEP not in tag:
        return tag, None
    base, _sep, code = tag.rpartition(TAG_SEP)
    try:
        fg_s, bg_s, flags_s = code.split('.')
        fg, bg = _colour_code(fg_s), _colour_code(bg_s)
        if not flags_s.isdigit() or len(flags_s) > 2 or int(flags_s) > FLAGS_ALL:
            return tag, None
        return base, (fg, bg, int(flags_s))
    except ValueError:
        return tag, None


@lru_cache(maxsize=8192)
def _nearest16_of(col: str) -> int:
    rgb = _rgb(col) or (0, 0, 0)
    return min(range(16), key=lambda i: sum((a - b) ** 2 for a, b in zip(rgb, _PALETTE_RGB[i])))


def _nearest16(c: Colour) -> Optional[int]:
    """ the nearest of the 16 colours (cached: RGB_STEP leaves 4096 colours, the 256 table 240) """
    if c is None or (isinstance(c, int) and c < 16):
        return c
    return _nearest16_of(colour_of(c))


def coarse(style: Style) -> Style:
    """ the style in 16 colours and bold only (TagBudget beyond TAGS_MAX) """
    if style is None:
        return None
    fg, bg, flags = style
    out = (_nearest16(fg), _nearest16(bg), flags & BOLD)
    return None if out == (None, None, 0) else out


class TagBudget:
    """ the combined tags one QSO window hands out: at most limit fine ones and coarse_max coarse ones (coarse());
    a style beyond both goes into the base tag (plain text). live(): the combined tag names still in use (the
    widget and the channel buffers) - asked when a pool is full, the others are given back. Without live the
    pools only fill (still bounded). """

    def __init__(self, limit: int = TAGS_MAX, coarse_max: int = COARSE_MAX, live=None):
        self.limit, self.coarse_max, self._live = limit, coarse_max, live
        self.fine, self.rough = set(), set()
        self._misses = 0            # styles that found a full pool since the last prune (PRUNE_EVERY)
        self.prunes = 0

    def __len__(self):
        return len(self.fine) + len(self.rough)

    def _room(self, pool: set, limit: int, tag: str) -> bool:
        if tag in pool:
            return True
        if len(pool) >= limit and self._live is not None:
            if self._misses % PRUNE_EVERY == 0:
                self.prune(self._live())
            self._misses += 1
        if len(pool) < limit:
            pool.add(tag)
            return True
        return False

    def tag(self, base: str, style: Style) -> str:
        if style is None:
            return base
        tag = style_tag(base, style)
        if self._room(self.fine, self.limit, tag):
            return tag
        rough = coarse(style)
        if rough is None:
            return base
        tag = style_tag(base, rough)
        if tag in self.fine or self._room(self.rough, self.coarse_max, tag):
            return tag
        return base

    def prune(self, live):
        live = set(live)
        self.fine &= live
        self.rough &= live
        self.prunes += 1
        if len(self.fine) < self.limit and len(self.rough) < self.coarse_max:
            self._misses = 0


def _rgb(col: str):
    """ (r, g, b) 0..255 of #rrggbb, None otherwise """
    col = (col or '').strip()
    if len(col) != 7 or not col.startswith('#'):
        return None
    try:
        return tuple(int(col[i:i + 2], 16) for i in (1, 3, 5))
    except ValueError:
        return None


_PALETTE_RGB = tuple(_rgb(c) for c in PALETTE)


def _luminance(col: str) -> Optional[float]:
    rgb = _rgb(col)
    if rgb is None:
        return None
    rgb = [c / 255 for c in rgb]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast(col_a: str, col_b: str) -> float:
    """WCAG contrast ratio of two #rrggbb colours; 1.0 for equal ones, large when unknown (named colours)."""
    if (col_a or '').lower() == (col_b or '').lower():
        return 1.0
    la, lb = _luminance(col_a), _luminance(col_b)
    if la is None or lb is None:
        return 21.0
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def mix(col_a: str, col_b: str, part: float) -> str:
    """ col_a moved part of the way to col_b (#rrggbb); col_a if either is not #rrggbb (a named colour) """
    a, b = _rgb(col_a), _rgb(col_b)
    if a is None or b is None:
        return col_a
    return '#%02x%02x%02x' % tuple(round(x + (y - x) * part) for x, y in zip(a, b))


def tag_options(style: Style, base_fg: str, base_bg: str) -> dict:
    """Tk tag options for a combined tag: ANSI colours, else the colours of the base tag; inverse swaps them,
    dim moves the text colour towards the background; underline / overstrike. The font (bold, italic) is the
    window's (QsoFrame). A text colour without contrast to the background is replaced (no hidden text)."""
    fg, bg, flags = style
    flags = int(flags)
    fg_col = colour_of(fg) or base_fg
    bg_col = colour_of(bg) or base_bg
    if flags & INVERSE:
        fg_col, bg_col = bg_col, fg_col
    if flags & DIM:
        fg_col = mix(fg_col, bg_col, DIM_MIX)
    if contrast(fg_col, bg_col) < MIN_CONTRAST:
        fg_col = base_fg
        if contrast(fg_col, bg_col) < MIN_CONTRAST:          # ANSI background = station text colour
            fg_col = base_bg if contrast(base_bg, bg_col) >= MIN_CONTRAST else \
                max(('#ffffff', '#000000'), key=lambda c: contrast(c, bg_col))     # one of them >= 4.5
    opts = {'foreground': fg_col, 'background': bg_col, 'selectforeground': bg_col, 'selectbackground': fg_col}
    if flags & UNDERLINE:
        opts['underline'] = 1
    if flags & STRIKE:
        opts['overstrike'] = 1
    return opts


def wrap_segments(segments, wrapped: str, eol: str = '\n'):
    """Map styled segments onto the wrapped plain text.

    wrapped is zeilenumbruch_lines(''.join(segments)): it only replaces a space by eol or inserts eol.
    Returns [(text, style)] with the same styles and the wrapped text (eol goes to the segment it is in)."""
    out = []
    j = 0
    for seg, style in segments:
        piece = []
        for ch in seg:
            while j < len(wrapped) and wrapped[j] != ch:
                if ch == ' ' and wrapped.startswith(eol, j):        # space replaced by the line break
                    piece.append(eol)
                    j += len(eol)
                    break
                if wrapped.startswith(eol, j):                       # hard break inserted
                    piece.append(eol)
                    j += len(eol)
                    continue
                j += 1                                               # not expected; stay aligned
            else:
                piece.append(ch)
                j += 1
        if piece:
            out.append((''.join(piece), style))
    if j < len(wrapped) and out:                                     # trailing break(s)
        out[-1] = (out[-1][0] + wrapped[j:], out[-1][1])
    return out
