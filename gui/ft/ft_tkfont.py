"""
Column widths of the FT windows from the text width (GUI>FILETRANSFER-2 SOLL-2): other languages and fonts are
often wider than German, a fixed pixel width cuts them.

    text_width(widget, texts, minimum)    pixels for the widest text (row font and heading font), at least minimum
"""
import tkinter as tk
from tkinter import font as tkfont

PAD = 24        # cell padding and a little air (the theme draws a separator and a margin)


def _fonts(widget):
    out = []
    for name in ('TkDefaultFont', 'TkHeadingFont'):
        try:
            out.append(tkfont.Font(root=widget, name=name, exists=True))
        except tk.TclError:
            pass
    return out


def text_width(widget, texts, minimum: int = 0, pad: int = PAD) -> int:
    widest = 0
    fonts = _fonts(widget)
    for text in texts or ():
        for fnt in fonts:
            try:
                widest = max(widest, fnt.measure(str(text)))
            except tk.TclError:
                pass
    return max(int(minimum), widest + pad if widest else 0)
