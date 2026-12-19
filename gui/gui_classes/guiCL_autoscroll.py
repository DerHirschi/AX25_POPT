"""Autoscroll for the monitor, QSO and dual-port text windows (DEV-GUI G5).

Behaviour (question 8 of the GUI analysis):
* switch "always scroll" on  -> every insert jumps to the end (as before);
* switch off                -> follow while the end is visible; whoever scrolled up stays there and sees a
                               button "n new lines – to the end". Back at the end (scrolling or button), it
                               follows again.
Before, "off" decided by the INSERT mark (where the user last clicked), not by the visible area (M4).

``AutoScrollState`` (gui/gui_classes/autoscroll_model.py) is the Tk-free part; ``AutoScroll`` wires it to tk.Text.
Usage per insert::

    was_at_end = scroller.at_end()        # before inserting (kept for readability; state comes from the view)
    ... insert / tag / cut lines (cut with scroller.cut_top(n)) ...
    scroller.after_insert(was_at_end, new_lines)

and in the text's yscrollcommand: ``scroller.on_yview(first, last)`` – that report decides whether the user
follows (Tk updates yview() only on redraw, so asking the widget within one tick is not reliable).
"""
import tkinter as tk
from tkinter import ttk
from typing import Callable, Optional, Sequence

from gui.gui_classes.autoscroll_model import AutoScrollState, is_end

class AutoScroll:
    """Autoscroll for one text widget, or several scrolled together (dual-port monitor: first one decides)."""

    def __init__(self, texts: Sequence[tk.Text], always: Callable[[], bool],
                 hint_text: Callable[[int], str], hint_parent: Optional[tk.Widget] = None, hint_x: int = -20):
        self._texts = list(texts)
        self._always = always
        self._hint_text = hint_text
        self.state = AutoScrollState()
        parent = hint_parent or self._texts[0].master
        self._hint = ttk.Button(parent, command=self.to_end)
        self._hint_x = hint_x
        self._hint_shown = False
        for txt in self._texts:
            # size/layout changes (start, resize, sash) must not look like "the user scrolled up"
            txt.bind('<Configure>', self._on_configure, add='+')

    def _on_configure(self, _event=None):
        if self.state.following:
            self._see_end()

    # ------------------------------------------------------------ queries
    def at_end(self) -> bool:
        """Does the view follow the end (last view report)?"""
        return self.state.following

    @property
    def pending(self) -> int:
        return self.state.pending

    # ------------------------------------------------------------ actions
    def after_insert(self, _was_at_end: bool, new_lines: int):
        try:
            always = bool(self._always())
        except (tk.TclError, AttributeError):
            always = True
        if self.state.after_insert(always, new_lines):
            self._see_end()
            self._show_hint(False)
        else:
            self._show_hint(True)

    def cut_top(self, n_lines: int):
        """Delete the first n lines. A user who scrolled up keeps the lines they are reading in view."""
        if n_lines <= 0:
            return
        follow = self.state.following
        for txt in self._texts:
            try:
                top = int(txt.index('@0,0').split('.')[0])
                txt.delete('1.0', f'{n_lines + 1}.0')
                if not follow:
                    txt.yview(f'{max(1, top - n_lines)}.0')
            except tk.TclError:
                pass

    def to_end(self):
        self.state.at_end()
        self._see_end()
        self._show_hint(False)

    def reset(self):
        """New content (channel switch): at the end, no hint."""
        self.to_end()

    def on_yview(self, _first=None, last=None):
        """yscrollcommand hook: the user left the end (stop following) or is back (follow, hide the hint)."""
        self.state.view_changed(is_end(last))
        if self.state.following and self._hint_shown:
            self._show_hint(False)

    # ------------------------------------------------------------ internals
    def _see_end(self):
        for txt in self._texts:
            try:
                txt.see('end')
            except tk.TclError:
                pass

    def _show_hint(self, show: bool):
        try:
            if show:
                self._hint.configure(text=self._hint_text(self.state.pending))
                if not self._hint_shown:
                    self._hint.place(relx=1.0, rely=1.0, x=self._hint_x, y=-4, anchor='se')
                    self._hint_shown = True
            elif self._hint_shown:
                self._hint.place_forget()
                self._hint_shown = False
        except tk.TclError:
            pass
