"""
PRIO 144 A16 (R83, sketch DEV-Plan-Wizard/berichte/SKIZZE_PRIO144_AX25_CONNECT_KETTE.md, decisions F1-F4): one
panel for a chain of connects, the same in the NET/ROM frame of the Lagebild (net.nr_route) and in the route
audit's AX.25 area (the way of the route itself and the ways of net.route). Nothing is sent from here:

    chain list      a combobox, 'chain i: ...' (Chain.title)
    link table      the columns of the caller (NET/ROM: command / alias / certainty / reason; AX.25: link /
                    certainty / reason)
    Copy            the chain's text to the clipboard (Chain.copy)
    Connect...      the connect dialog prefilled with the whole first connect - 'CALL DIGI1 DIGI2' and its port
                    (Chain.dial); before, the NET/ROM frame passed only the call and the digis of the first link
                    were lost. Sending stays with the user in the dialog
    check button    optional (on_check): NET/ROM the NRR check, AX.25 'check way' (asks the core again)
    label           the connect text, or a note (no chain, only admin, waiting ...)

Tk thread; Python >= 3.8.
"""
import tkinter as tk
from dataclasses import dataclass, field
from tkinter import ttk

TREE_ROWS = 4
LABEL_WRAP = 420


@dataclass
class Chain:
    title: str                                  # the line of the chain list
    rows: list = field(default_factory=list)    # rows of the link table (tuples of the caller's columns)
    calls: list = field(default_factory=list)   # the call of each row (for a check of the way)
    dial: str = ''                              # 'CALL DIGI1 DIGI2' for the connect dialog; '' = no connect
    port: int = -1
    copy: str = ''                              # text for the clipboard
    text: str = ''                              # the label under the table


def dial_of(connect) -> str:
    """ 'C MD7USR via MD9DIG MD8DIG' -> 'MD7USR MD9DIG MD8DIG' (the connect dialog's form) """
    parts = str(connect or '').split()
    if parts and parts[0].upper() in ('C', 'CONNECT'):
        parts = parts[1:]
    return ' '.join(p.upper() for p in parts if p.lower() != 'via')


def _tree(master, cols, height):
    tree = ttk.Treeview(master, columns=[c[0] for c in cols], show='headings', height=height, selectmode='browse')
    for cid, text, width, *anchor in cols:
        tree.heading(cid, text=text)
        tree.column(cid, width=width, anchor=anchor[0] if anchor else tk.W, stretch=cid == cols[0][0])   # as gui/netmap/frames._tree
    return tree


class ChainPanel(ttk.LabelFrame):
    def __init__(self, master, title: str, columns, copy_text: str, connect_text: str, root_win=None,
                 check_text: str = '', on_check=None, on_select=None, height: int = TREE_ROWS, box_width: int = 26):
        super().__init__(master, text=title)
        self._root_win = root_win
        self._on_select = on_select
        self.chains = []
        self.index = -1
        top = ttk.Frame(self)
        top.pack(fill=tk.X)
        self.chain_var = tk.StringVar(self)
        self.chain_box = ttk.Combobox(top, textvariable=self.chain_var, state='readonly', width=box_width)
        self.chain_box.pack(side=tk.LEFT)
        self.chain_box.bind('<<ComboboxSelected>>', lambda _e: self.show(self.chain_box.current()))
        self.check_btn = None
        if check_text:
            self.check_btn = ttk.Button(top, text=check_text, command=on_check, state='disabled')
            self.check_btn.pack(side=tk.RIGHT)
        self.tree = _tree(self, columns, height)
        self.tree.pack(fill=tk.BOTH, expand=True)
        row = ttk.Frame(self)
        row.pack(fill=tk.X)
        self.copy_btn = ttk.Button(row, text=copy_text, command=self.copy, state='disabled')
        self.copy_btn.pack(side=tk.LEFT)
        self.connect_btn = ttk.Button(row, text=connect_text, command=self.connect, state='disabled')
        self.connect_btn.pack(side=tk.LEFT, padx=(4, 0))
        # wrapped from the start: a long chain never asks the window for more width (fit tests)
        self.label = ttk.Label(row, text='', anchor=tk.W, justify=tk.LEFT, wraplength=LABEL_WRAP)
        self.label.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=4)
        row.bind('<Configure>', lambda e: self.label.configure(wraplength=max(120, e.width - self._buttons_w())),
                 add='+')

    def _buttons_w(self) -> int:
        return self.copy_btn.winfo_width() + self.connect_btn.winfo_width() + 16

    # ------------------------------------------------------------------ content
    def set_chains(self, chains, note: str = ''):
        """ the chains to choose from; none: the table empty and note in the label """
        self.chains = list(chains or ())
        self.chain_box.configure(values=[c.title for c in self.chains])
        if not self.chains:
            self.clear(note)
            return
        self.chain_box.current(0)
        self.show(0)

    def clear(self, note: str = ''):
        self.index = -1
        self.chain_var.set('')
        self.tree.delete(*self.tree.get_children(''))
        for btn in (self.copy_btn, self.connect_btn):
            btn.configure(state='disabled')
        self.label.configure(text=note)

    def set_note(self, text: str):
        self.label.configure(text=text)

    def show(self, index: int):
        if not 0 <= index < len(self.chains):
            return
        self.index = index
        chain = self.chains[index]
        self.tree.delete(*self.tree.get_children(''))
        for i, row in enumerate(chain.rows):
            self.tree.insert('', tk.END, iid=str(i), values=row)
        self.copy_btn.configure(state='normal' if chain.copy else 'disabled')
        self.connect_btn.configure(state='normal' if chain.dial else 'disabled')
        self.label.configure(text=chain.text)
        if self._on_select is not None:
            self._on_select(index)

    @property
    def current(self):
        return self.chains[self.index] if 0 <= self.index < len(self.chains) else None

    def replace(self, index: int, chain: Chain):
        """ a chain changed (a check of the way): shown again when it is the current one """
        if 0 <= index < len(self.chains):
            self.chains[index] = chain
            if index == self.index:
                self.show(index)

    def set_check(self, on: bool):
        if self.check_btn is not None:
            self.check_btn.configure(state='normal' if on else 'disabled')

    # ------------------------------------------------------------------ buttons (nothing is sent)
    def copy(self) -> str:
        chain = self.current
        if chain is None or not chain.copy:
            return ''
        self.clipboard_clear()
        self.clipboard_append(chain.copy)
        return chain.copy

    def connect(self) -> bool:
        """ the connect dialog prefilled - only opened, the user sends """
        chain = self.current
        if chain is None or not chain.dial:
            return False
        from gui.netmap.open import connect_dialog
        return connect_dialog(self._root_win, chain.dial, chain.port)
