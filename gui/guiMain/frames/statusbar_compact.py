"""GUI-79 (a): the channel status bars a little smaller, without losing content.

One point smaller font (STAT_BAR_SIZE) and no vertical padding in the classic tk widgets of the bars
(Label, Checkbutton, OptionMenu): their default pady is what makes the bars taller than the text.
"""
import tkinter as tk

from cfg.constant import TEXT_SIZE_STATUS

STAT_BAR_SIZE = TEXT_SIZE_STATUS - 1
_COMPACT = (tk.Label, tk.Checkbutton, tk.Menubutton)


def compact(widget):
    """ pady=0 for every classic tk Label/Checkbutton/OptionMenu below widget. """
    stack = [widget]
    while stack:
        w = stack.pop()
        if isinstance(w, _COMPACT):
            try:
                w.configure(pady=0)
            except tk.TclError:
                pass            # no pady option: nothing to compact
        stack.extend(w.winfo_children())


# ---------------------------------------------------------------------- adjustable size (user, 22.12.)
# Font size and padding top/bottom of the upper (AX25StatusFrame) and the lower (ConnStatusBar) bar, from the GUI
# config, applied at once (no restart). Default = the size before (STAT_BAR_SIZE, pady 0).
# Limits: DEV-Config cfg/schema/gui.py; the upper ends keep the main frame from scrolling at 1280x720 (guiCL_fit).
try:
    from cfg.schema.gui import STAT_BAR_SIZE_RANGE, STAT_BAR_PAD_RANGE
except ImportError:             # config without the keys yet (DEV-Config ad0e0982)
    STAT_BAR_SIZE_RANGE, STAT_BAR_PAD_RANGE = (7, 14), (0, 6)

BARS = ('top', 'bottom')
_ATTR = '_popt_sb_font'         # per widget: (family, offset to the bar size, styles) of the font as built


def cfg_key(bar: str, what: str) -> str:
    return f'gui_parm_stat_bar_{bar}_{what}'


def _clamp(value, low_high, default):
    try:
        value = int(value)
    except (TypeError, ValueError):
        return default
    return min(max(value, low_high[0]), low_high[1])


def bar_cfg(bar: str, get=None) -> tuple:
    """ (font size, padding) of 'top' or 'bottom', from the config, within the limits """
    if get is None:
        from cfg.popt_config import POPT_CFG
        get = POPT_CFG.get_guiPARM_main_param_by_key
    return (_clamp(get(cfg_key(bar, 'size')), STAT_BAR_SIZE_RANGE, STAT_BAR_SIZE),
            _clamp(get(cfg_key(bar, 'pad')), STAT_BAR_PAD_RANGE, 0))


def _font_parts(w):
    """ (family, size, styles) of a widget's own font tuple, or None (named font, no font option) """
    try:
        parts = w.tk.splitlist(w.cget('font'))
    except tk.TclError:
        return None
    if len(parts) < 2:
        return None
    try:
        return str(parts[0]), int(parts[1]), tuple(str(p) for p in parts[2:])
    except ValueError:
        return None


def fit_size(bar, size: int, pad: int, width_of=None) -> tuple:
    """ KOORDINATION 22.12.: the size the main frame can take - the bar must not be wider than the room it has
    (at 1280x720 the upper bar is full at the default size already). Applies the largest size <= size that fits
    (never below STAT_BAR_SIZE) and returns (applied size, largest size that fits now). width_of(bar): the width
    measured (default its requested width; GUI-2-200: the connection bar measures one line without packing it) """
    width_of = width_of or (lambda b: b.winfo_reqwidth())
    try:
        room = bar.winfo_width()
    except tk.TclError:
        room = 0
    if room <= 1:                       # not laid out yet: no limit known, as asked
        apply_size(bar, size, pad)
        return size, STAT_BAR_SIZE_RANGE[1]

    def fits(s):
        apply_size(bar, s, pad)
        bar.update_idletasks()
        return width_of(bar) <= room

    limit = STAT_BAR_SIZE
    for s in range(STAT_BAR_SIZE_RANGE[1], STAT_BAR_SIZE, -1):
        if fits(s):
            limit = s
            break
    applied = max(min(size, limit), min(size, STAT_BAR_SIZE))
    apply_size(bar, applied, pad)
    return applied, limit


def apply_size(widget, size: int, pad: int):
    """ font size and padding for every widget of a bar; fonts keep their family, style and offset
        (e.g. the encoding menu one point smaller) """
    stack = [widget]
    while stack:
        w = stack.pop()
        stack.extend(w.winfo_children())
        base = getattr(w, _ATTR, None)
        if base is None:
            parts = _font_parts(w)
            if parts is not None:
                base = (parts[0], parts[1] - STAT_BAR_SIZE, parts[2])
                setattr(w, _ATTR, base)
        try:
            if base is not None:
                w.configure(font=(base[0], max(1, size + base[1])) + base[2])
            if isinstance(w, _COMPACT):
                w.configure(pady=pad)
        except tk.TclError:
            pass                # a widget without these options: nothing to size
