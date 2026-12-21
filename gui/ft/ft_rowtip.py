"""
Tooltip for the rows of a ttk.Treeview (FT windows; GUI>FILETRANSFER-2 KANN-3).

Built on the shared tooltip of DEV-GUI (gui/gui_classes/guiCL_tooltip.Tooltip), the same way as its HeadingTip:
text_of(item_id) gives the text of the row under the mouse ('' = no tip); moving to another row shows its text.
All Tk calls run in the Tk thread (events and after()).
"""
import tkinter as tk

from gui.gui_classes.guiCL_tooltip import Tooltip


class RowTip(Tooltip):

    def __init__(self, tree, text_of, **kw):
        self._text_of = text_of
        self._row = None
        self._pointer = (0, 0)
        super().__init__(tree, self._row_text, focus=False, **kw)
        tree.bind('<Motion>', self._motion, add='+')
        tree.bind('<Leave>', self._left, add='+')

    @property
    def row(self):
        """ the row the tip is (or would be) shown for, None outside the rows """
        return self._row

    def _row_text(self) -> str:
        if not self._row:
            return ''
        try:
            return str(self._text_of(self._row) or '')
        except (KeyError, LookupError):
            return ''

    def _motion(self, event):
        row = None
        try:
            if self._widget.identify_region(event.x, event.y) in ('cell', 'tree'):
                row = self._widget.identify_row(event.y) or None
        except tk.TclError:
            row = None
        self._pointer = (event.x, event.y)
        if row != self._row:
            self._row = row
            self._hide()
            if row:
                self._schedule()

    def _left(self, _event=None):
        self._row = None

    def _anchor(self) -> tuple:
        x, y = self._pointer
        return self._widget.winfo_rootx() + x, self._widget.winfo_rooty(), y + 20
