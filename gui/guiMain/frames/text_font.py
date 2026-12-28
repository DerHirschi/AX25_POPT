"""Main window (sketch accepted by the user 22.12.): the font of the text windows (QSO, monitor, input).

Before, they used "Courier", which Tk maps to a font without arrows, card symbols and many other Unicode signs;
Tk then takes those from a proportional font and the columns of tables and ASCII art shift. Now a Unicode capable
monospace font is used: the one set in the GUI settings (gui_parm_text_font) if it is installed, else the first
of CHAIN that is, else Courier as before.
"""
import tkinter as tk
import tkinter.font as tkfont

from cfg.constant import FONT

CFG_KEY = 'gui_parm_text_font'
CHAIN = ('DejaVu Sans Mono', 'Noto Sans Mono', 'Liberation Mono', 'Consolas', 'Cascadia Mono', 'Menlo',
         'Courier New', FONT)

_cache = {}         # (Tk interpreter, wanted) -> family
_choices = {}       # GUI-255: Tk interpreter -> (the installed families, the monospace choices of them)


def wanted_family() -> str:
    """ the family from the GUI settings, '' = automatic """
    try:
        from cfg.popt_config import POPT_CFG
        value = POPT_CFG.load_guiPARM_main().get(CFG_KEY, '')
    except (ImportError, AttributeError, KeyError):
        return ''
    return str(value or '').strip()


def installed(widget) -> set:
    try:
        return {f.lower() for f in tkfont.families(widget)}
    except tk.TclError:
        return set()


def resolve(widget, wanted: str = None) -> str:
    """ the family the text windows use; wanted None = from the settings """
    wanted = wanted_family() if wanted is None else (wanted or '').strip()
    key = (str(widget.tk), wanted)
    if key in _cache:
        return _cache[key]
    have = installed(widget)
    family = FONT
    for name in ((wanted,) if wanted else ()) + CHAIN:
        if name and name.lower() in have:
            family = name
            break
    _cache[key] = family
    return family


def choices(widget) -> list:
    """ monospace families for the settings: the chain first (installed ones), then the other fixed fonts.
    GUI-255 (Mac, Tk 9 aqua: 2.2 s per settings window, Linux 0.5 s): one Font and metrics('fixed') per installed
    family - kept per Tk interpreter and built again only when the installed families changed (a new font) """
    try:
        families = tuple(sorted(set(tkfont.families(widget))))
    except tk.TclError:
        families = ()           # no display
    key = str(widget.tk)
    got = _choices.get(key)
    if got is not None and got[0] == families:
        return list(got[1])
    names = _build_choices(widget, families)
    _choices[key] = (families, tuple(names))
    return names


def _build_choices(widget, families) -> list:
    have = {f.lower() for f in families}
    first = [n for n in CHAIN if n.lower() in have]
    others = []
    try:
        for fam in families:
            if fam in first or fam.startswith('@'):
                continue
            try:
                if tkfont.Font(root=widget, family=fam, size=10).metrics('fixed'):
                    others.append(fam)
            except tk.TclError:
                pass        # a family Tk lists but cannot open
    except tk.TclError:
        pass                # no display
    return first + others


def forget():
    """ after the setting changed """
    _cache.clear()
    _choices.clear()
