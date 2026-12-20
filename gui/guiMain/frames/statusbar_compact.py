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
                pass
        stack.extend(w.winfo_children())
