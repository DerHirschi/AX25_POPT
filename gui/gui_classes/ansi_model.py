"""ANSI colours for the QSO window (DEV-GUI G8, question 13) – Tk-free.

Only SGR (ESC [ ... m) is interpreted: 0 reset, 1 bold, 22 normal, 30-37/90-97 foreground, 40-47/100-107
background, 39/49 default; 38/48 (256 colours / RGB) are consumed with their parameters and ignored.
Every other escape sequence is removed and never executed: other CSI (cursor, erase, modes, device status –
PoPT never answers), OSC (title, hyperlink, clipboard) up to BEL/ST, DCS/APC/PM/SOS up to ST, single ESC.
Limits: CSI at most CSI_MAX chars and SGR_MAX_PARAMS parameters with at most 3 digits, strings at most
STR_MAX chars; a sequence beyond a limit is dropped. A sequence split over several packets is kept per
decoder (one per channel) with the same limits.
8-bit C1 controls (CSI 0x9b, OSC 0x9d, DCS 0x90, SOS 0x98, PM 0x9e, APC 0x9f, ST 0x9c) are handled like their
ESC forms. Hidden text is not possible: when the text colour equals the background (or has almost no
contrast to it), the text colour of the station tag is used instead (DEV-Security, SECURITY>GUI-2).

AnsiDecoder.feed(text) -> [(segment, style)], style None = default, else (fg, bg, bold) with fg/bg an index
0..15 or None. style_tag(base, style) gives one combined Tk tag name per (base tag, style), so the QSO window
keeps exactly one tag per text piece (the inactive-channel buffer ChVars.new_tags relies on that).
"""
from typing import List, Optional, Tuple

ESC = '\x1b'
BEL = '\x07'
CSI_MAX = 32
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
MIN_CONTRAST = 1.5              # WCAG contrast ratio below which a text colour counts as hidden

Style = Optional[Tuple[Optional[int], Optional[int], bool]]


class AnsiDecoder:
    def __init__(self):
        self.fg: Optional[int] = None
        self.bg: Optional[int] = None
        self.bold = False
        self._pending = ''          # unfinished escape sequence from the previous packet

    # ------------------------------------------------------------ state
    def reset(self):
        self.fg, self.bg, self.bold = None, None, False
        self._pending = ''

    @property
    def style(self) -> Style:
        if self.fg is None and self.bg is None and not self.bold:
            return None
        return self.fg, self.bg, self.bold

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
            while j < n and j - i <= CSI_MAX:
                c = text[j]
                if '\x40' <= c <= '\x7e':                       # final byte
                    params = text[i + 2:j]
                    if c == 'm' and all(p in '0123456789;' for p in params):
                        return j + 1, params
                    return j + 1, None
                if not ('\x20' <= c <= '\x3f'):                 # not a parameter/intermediate byte
                    return j, None                              # broken sequence: drop ESC [ ...
                j += 1
            if j - i > CSI_MAX:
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
                self.fg, self.bg, self.bold = None, None, False
            elif v == 1:
                self.bold = True
            elif v == 22:
                self.bold = False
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
            elif v in (38, 48):                                 # extended colour: skip its parameters
                if k + 1 < len(nums) and nums[k + 1] == 5:
                    k += 2
                elif k + 1 < len(nums) and nums[k + 1] == 2:
                    k += 4
            k += 1


def strip_ansi(text: str) -> str:
    """Text without any escape sequence (styles dropped)."""
    return ''.join(seg for seg, _style in AnsiDecoder().feed(text))


def style_tag(base: str, style: Style) -> str:
    """Combined Tk tag for base tag + style; the base tag itself for the default style."""
    if style is None:
        return base
    fg, bg, bold = style
    return f"{base}{TAG_SEP}{'' if fg is None else fg}.{'' if bg is None else bg}.{1 if bold else 0}"


def parse_style_tag(tag: str):
    """Combined tag -> (base, style); (tag, None) for an ordinary tag."""
    if TAG_SEP not in tag:
        return tag, None
    base, _sep, code = tag.rpartition(TAG_SEP)
    try:
        fg_s, bg_s, bold_s = code.split('.')
        fg = int(fg_s) if fg_s else None
        bg = int(bg_s) if bg_s else None
        if (fg is not None and not 0 <= fg < 16) or (bg is not None and not 0 <= bg < 16):
            return tag, None
        return base, (fg, bg, bold_s == '1')
    except ValueError:
        return tag, None


def _luminance(col: str) -> Optional[float]:
    col = (col or '').strip()
    if len(col) != 7 or not col.startswith('#'):
        return None
    try:
        rgb = [int(col[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    except ValueError:
        return None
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


def tag_options(style: Style, base_fg: str, base_bg: str) -> dict:
    """Tk tag options for a combined tag: ANSI colours, else the colours of the base tag.
    A text colour without contrast to the background is replaced (no hidden text)."""
    fg, bg, _bold = style
    fg_col = PALETTE[fg] if fg is not None else base_fg
    bg_col = PALETTE[bg] if bg is not None else base_bg
    if contrast(fg_col, bg_col) < MIN_CONTRAST:
        fg_col = base_fg
        if contrast(fg_col, bg_col) < MIN_CONTRAST:          # ANSI background = station text colour
            fg_col = base_bg if contrast(base_bg, bg_col) >= MIN_CONTRAST else \
                ('#ffffff' if (_luminance(bg_col) or 0) < 0.2 else '#000000')
    return {'foreground': fg_col, 'background': bg_col, 'selectforeground': bg_col, 'selectbackground': fg_col}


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
