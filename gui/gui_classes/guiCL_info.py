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
