"""The one place that chooses the font of packet text (GUI-2-69, user: "a unicode font everywhere, also in the
message center, else the ASCII art breaks").

Packet text (QSO, monitor, input, mail text and preview, composer, signatures, templates, converse, BBS/PMS, PRP
logs, station texts, beacons, ...) is shown in a monospace font with good Unicode coverage: the family of the GUI
settings (gui_parm_text_font) if it is installed, else the first installed of CHAIN (DejaVu Sans Mono, Noto Sans
Mono, Liberation Mono, Consolas, Cascadia Mono, Menlo, Courier New), else Courier - no installation needed on
Windows (Consolas, Courier New), macOS (Menlo, Courier New) or Linux (DejaVu/Noto/Liberation).
The choice itself is gui/guiMain/frames/text_font.resolve (the settings page lists it); this module is what the
windows use:

    mono_family(widget)          the family
    mono(widget, size, *style)   a font tuple (family, size[, 'bold' ...]) for font=
    mono_font(widget, size)      a tkfont.Font of that family (A-/A+ change its size: configure(size=...))
    init(root)                   at the start and after the setting changed: the named font TkFixedFont (the
                                 default of every tk.Text) takes the family, cfg.constant.FONT names it

Trees, buttons and labels keep their fonts. tests/test_gui_mono_font_arch.py finds text widgets with packet content
that bypass this module.
"""
import tkinter as tk
import tkinter.font as tkfont

import cfg.constant as _constant
from gui.guiMain.frames import text_font as _text_font

CHAIN = _text_font.CHAIN
FIXED = 'TkFixedFont'


def _fixed(widget) -> tkfont.Font:
    """ the named font TkFixedFont of the widget's interpreter (Python 3.8: nametofont has no root) """
    return tkfont.Font(root=widget, name=FIXED, exists=True)


def mono_family(widget) -> str:
    """ the monospace family of packet text (settings, else the first installed of CHAIN) """
    try:
        return _text_font.resolve(widget)
    except (tk.TclError, AttributeError):       # no display / no widget: the old constant
        return _constant.FONT


def mono(widget, size: int = None, *style) -> tuple:
    """ font tuple for packet text; size None: the size of TkFixedFont """
    if size is None:
        try:
            size = abs(int(_fixed(widget).cget('size'))) or _constant.DEF_TEXTSIZE
        except (tk.TclError, TypeError, ValueError, AttributeError):
            size = _constant.DEF_TEXTSIZE
    return (mono_family(widget), int(size)) + tuple(style)


def mono_font(widget, size: int = None) -> tkfont.Font:
    """ a Font object of the packet text family (its size can change later: A-/A+) """
    family, size = mono(widget, size)[:2]
    return tkfont.Font(root=widget, family=family, size=size)


def init(root) -> str:
    """ TkFixedFont gets the packet text family (every tk.Text without font=, many entries); cfg.constant.FONT
    names it for code that reads it later. The family, or '' without a display. """
    _text_font.forget()
    try:
        family = _text_font.resolve(root)
        _fixed(root).configure(family=family)
    except (tk.TclError, AttributeError):
        return ''
    _constant.FONT = family
    return family
