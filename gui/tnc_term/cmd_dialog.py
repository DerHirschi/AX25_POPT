"""
TNC terminal, dialog 'Commands ...' (KOORDINATION>DIREWOLF-73, R83 user find): the TF commands of the TNC2 emulator
(gui/tnc_term/tf_commands.COMMANDS = spec Tab. 5) with range and effect. Two lists side by side, so all of them fit
without a scroll bar; a double click (or Return) puts a command with ESC into the input line of the terminal.
Non-modal, one per terminal window; the window closes it with itself. Nothing is asked from the core.
"""
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk

from gui.tnc_term.tf_commands import rows
from gui.gui_classes.guiCL_wrap import follow_wrap

COLUMNS = ('cmd', 'range', 'effect')
HEADS = {'cmd': 't2e_term_cmds_col_cmd', 'range': 't2e_term_cmds_col_range', 'effect': 't2e_term_cmds_col_effect'}
PAD = 18                    # px beside a column's widest text (tree padding and the heading's sort space)


class TfCommandsDialog:
    def __init__(self, parent, tab, insert):
        self._insert = insert
        self.top = tk.Toplevel(parent)
        self.top.title(tab('t2e_term_cmds_title'))
        self.top.transient(parent)
        self.top.protocol('WM_DELETE_WINDOW', self.close)
        self.top.bind('<Escape>', lambda _e: self.close())
        body = ttk.Frame(self.top, padding=6)
        body.pack(fill='both', expand=True)
        self._hint = ttk.Label(body, text=tab('t2e_term_cmds_hint'))
        self._hint.pack(fill='x', pady=(0, 4))
        follow_wrap(self._hint, (self._hint,), lambda w: max(w, 100), add=None)
        lists = ttk.Frame(body)
        lists.pack(fill='both', expand=True)
        data = rows(tab)
        half = (len(data) + 1) // 2
        widths = self._widths(tab, data)
        self.trees = []
        for part in (data[:half], data[half:]):
            tree = ttk.Treeview(lists, columns=COLUMNS, show='headings', height=half, selectmode='browse')
            for col in COLUMNS:
                tree.heading(col, text=tab(HEADS[col]), anchor='w')
                tree.column(col, width=widths[col], minwidth=widths[col], stretch=col == 'effect', anchor='w')
            for cmd, rng, effect in part:
                tree.insert('', 'end', iid=cmd, values=(cmd, rng, effect))
            tree.bind('<Double-1>', lambda e, t=tree: self._take(t, e))
            tree.bind('<Return>', lambda _e, t=tree: self._take(t))
            tree.pack(side='left', fill='both', expand=True, padx=(0, 6) if not self.trees else 0)
            self.trees.append(tree)
        ttk.Button(body, text=tab('t2e_term_cmds_close'), command=self.close).pack(side='right', pady=(6, 0))

    def _widths(self, tab, data) -> dict:
        """ px per column: the widest text of the column (heading included), so nothing is cut in any language """
        font = tkfont.nametofont('TkDefaultFont')
        try:
            head = tkfont.nametofont('TkHeadingFont')
        except tk.TclError:
            head = font
        out = {}
        for index, col in enumerate(COLUMNS):
            texts = [row[index] for row in data]
            out[col] = max([font.measure(t) for t in texts] + [head.measure(tab(HEADS[col]))]) + PAD
        return out

    def _take(self, tree, event=None):
        item = tree.identify_row(event.y) if event is not None else tree.focus()
        if not item:
            return 'break'
        self._insert(item)
        return 'break'

    def alive(self) -> bool:
        try:
            return bool(self.top.winfo_exists())
        except tk.TclError:
            return False

    def close(self):
        try:
            self.top.destroy()
        except tk.TclError:
            pass
