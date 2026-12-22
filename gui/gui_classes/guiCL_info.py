"""ⓘ beside a field: the long help text as a tooltip instead of a paragraph in the form (user 22.12., settings
without scroll bars: the forms fit at 1280x720). The text stays the same string key, only its place changes."""
from tkinter import ttk

from gui.gui_classes.guiCL_tooltip import Tooltip

INFO = 'ⓘ'


def info_icon(parent, text, **kw) -> ttk.Label:
    """ a small ⓘ label with text (str or function returning it) as tooltip; place it with grid/pack """
    label = ttk.Label(parent, text=INFO, cursor='question_arrow', **kw)
    label.info_text = text
    Tooltip(label, text)
    return label


def elide(label, text: str, room: int) -> str:
    """ text cut with … so that it fits room px in the font of label (KOORDINATION 22.12.: wider fonts such as
    DejaVu Sans on Debian); the full text stays for a tooltip. Returns the text set. """
    import tkinter.font as tkfont
    try:
        font = tkfont.nametofont(str(label.cget('font') or 'TkDefaultFont'))
    except Exception:           # a font given as a tuple or description, not a named font
        font = tkfont.Font(root=label, font=label.cget('font') or 'TkDefaultFont')
    shown = text
    if room > 1 and font.measure(text) > room:
        while shown and font.measure(shown + '…') > room:
            shown = shown[:-1]
        shown = shown.rstrip() + '…'
    label.configure(text=shown)
    return shown
