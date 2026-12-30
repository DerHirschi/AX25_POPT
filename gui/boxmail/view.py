""" Box mail list: side tab 'Box-Mails' and the reading window (Tk thread only).

The table shows the list of one box as the observer kept it (core.boxmail); a double click opens a local copy or,
with a connection to that box on the active channel, sends exactly one 'R n' line (user decision 22.12.: at once,
no question). The right-click menu only opens and copies (rule N5); reading and deleting are buttons.
R62b (BBS-146): the lists and copies come from the core's hub over the facade (boxmail.boxes / list / read,
boxmail.delete), asked while the tab is shown, at most one question at a time (SOURCE: the seam of the tests). """
import codecs
import time
import tkinter as tk
from types import SimpleNamespace
from tkinter import messagebox, ttk

from core.boxmail.box_const import MAX_BOXES   # constants only (S2, R62)
from gui.boxmail import model
from gui.boxmail import hook
from gui.guiMain import ui_access
from gui.gui_classes.guiCL_row_menu import RowMenu
from gui.gui_classes.guiCL_tooltip import Tooltip
from gui.guiMain.chan_refusal import chan_call
from gui.guiMain.ui_access import channel_snap, channel_state

WRAP = 280
POLL_S = 2.0            # the list of the shown box is asked again after this (boxmail_changed: at most every 2 s)
BOXES_S = 10.0          # the box list of the combobox


class PortSource:
    """ the facade: done(ok, error, answer) in the Tk thread. The reads are slow queries - asked only through
        ui_access.core_query_then (its job_done.result, through the beat slow_takt), never synchronously """

    def __init__(self, gui_root):
        self._root = gui_root

    def boxes(self, done):
        if not ui_access.core_query_then(self._root, 'boxmail.boxes', done):
            done(False, 'refused', None)

    def rows(self, own: str, box: str, done):
        if not ui_access.core_query_then(self._root, 'boxmail.list', done, own=own, box=box):
            done(False, 'refused', None)

    def read(self, own: str, box: str, nr: int, done):
        if not ui_access.core_query_then(self._root, 'boxmail.read', done, own=own, box=box, nr=nr):
            done(False, 'refused', None)

    def delete(self, own: str, box: str, nr: int, done):
        if not ui_access.core_call_then(self._root, 'boxmail.delete', lambda ok, err: done(ok, err, ok),
                                        own=own, box=box, nr=nr):
            done(False, 'refused', None)


class BoxMailView(ttk.Frame):
    SOURCE = PortSource
    def __init__(self, parent, gui_root, tr, height=12):
        super().__init__(parent)
        self._gui_root = gui_root
        self._tr = tr
        self._src = self.SOURCE(gui_root)
        self._boxes = []                # [(own, box)] in the combobox
        self._known = []                # [(own, box)] the core keeps lists of (boxmail.boxes)
        self._box = ('', '')            # shown box
        self._rows_now = {}             # {nr: row} of the shown box (boxmail.list)
        self._rows_box = ('', '')       # ... of this box
        self._unstored = False
        self._asking = 0                # questions on their way
        self._next_list = self._next_boxes = 0.0
        self._seen_conn = None
        self._read_win = None
        self._build(height)

    # ------------------------------------------------------------------ build
    def _build(self, height):
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        self._box_var = tk.StringVar(self)
        self._combo = ttk.Combobox(self, textvariable=self._box_var, state='readonly', width=24)
        self._combo.grid(row=0, column=0, columnspan=2, sticky='we', padx=2, pady=(2, 4))
        self._combo.bind('<<ComboboxSelected>>', self._on_combo)
        Tooltip(self._combo, lambda: self._tr('bxm_box_tip'))

        cols = ('nr', 'st', 'frm', 'title')
        tree = ttk.Treeview(self, columns=cols, show='headings', selectmode='browse', height=height)
        for col, key, width, stretch in zip(cols, ('bxm_col_nr', 'bxm_col_st', 'bxm_from', 'bxm_col_title'),
                                            (52, 40, 64, 120), (False, False, False, True)):
            tree.heading(col, text=self._tr(key))
            tree.column(col, width=width, minwidth=30, stretch=stretch)
        bar = ttk.Scrollbar(self, orient=tk.VERTICAL, command=tree.yview)
        tree.configure(yscrollcommand=bar.set)
        tree.grid(row=1, column=0, sticky='nsew')
        bar.grid(row=1, column=1, sticky='ns')
        tree.bind('<Double-1>', self._on_double)
        tree.bind('<Return>', self._on_double)
        tree.bind('<<TreeviewSelect>>', lambda _e: self._update_buttons())
        self._tree = tree
        self._row_tip = Tooltip(tree, self._tip_text)
        RowMenu(tree, (('action', 'bxm_open', lambda iid: self._open(int(iid)), '#iid',
                        lambda v: self._is_stored(v.get('#iid'))),), self._tr)

        flt = ttk.Frame(self)
        flt.grid(row=2, column=0, columnspan=2, sticky='w', pady=(2, 0))
        self._flt = flt
        self._only_local = tk.BooleanVar(self, value=False)
        self._only_new = tk.BooleanVar(self, value=False)
        ttk.Checkbutton(flt, text=self._tr('bxm_only_local'), variable=self._only_local,
                        command=self._refresh).pack(side=tk.LEFT)
        ttk.Checkbutton(flt, text=self._tr('bxm_only_new'), variable=self._only_new,
                        command=self._refresh).pack(side=tk.LEFT, padx=(8, 0))

        btns = ttk.Frame(self)
        btns.grid(row=3, column=0, columnspan=2, sticky='we', pady=(2, 0))
        self._btn_read = ttk.Button(btns, text=self._tr('bxm_read'), command=self._read)
        self._btn_open = ttk.Button(btns, text=self._tr('bxm_open'), command=self._open_selected)
        self._btn_del = ttk.Button(btns, text=self._tr('bxm_delete'), command=self._delete)
        self._btns = btns
        self.buttons_wrapped = None
        self._place_buttons(False)
        self._why = ''
        Tooltip(self._btn_read, lambda: self._tr(self._why) if self._why else self._tr('bxm_read_tip'))
        Tooltip(self._btn_del, lambda: self._tr('bxm_delete_tip'))

        self._state = ttk.Label(self, wraplength=WRAP, justify='left')
        self._state.grid(row=4, column=0, columnspan=2, sticky='we', pady=(2, 0))

        # KOORDINATION>GUI-107 / DOKU>GUI-6: the switch gui_parm_boxmail_on (schema 'Keep the box mail list');
        # R65 (fit of the upper side frame at 1280x720): right in the filter row when it has room, else its own line
        self._on = tk.BooleanVar(self, value=hook.is_enabled(self._gui_root))
        self._on_box = ttk.Checkbutton(self, text=self._tr('bxm_switch'), variable=self._on, command=self._on_switch)
        self.switch_inline = None
        self._place_switch(False)
        self.bind('<Configure>', self._on_resize, add='+')
        # a font change (size, Windows scaling) changes the widths without resizing the view: look again then
        for widget in (self._flt, self._on_box, self._btn_read, self._btn_open, self._btn_del):
            widget.bind('<Configure>', self._on_resize, add='+')
        Tooltip(self._on_box, lambda: self._tr('bxm_switch_tip'))

    def _place_switch(self, inline: bool):
        """ the box switch right in the filter row (inline) or on a line of its own below the state """
        if inline == self.switch_inline:
            return
        self.switch_inline = inline
        if inline:
            self._on_box.grid(row=2, column=0, columnspan=2, sticky='e', pady=(2, 0))
        else:
            self._on_box.grid(row=5, column=0, columnspan=2, sticky='w', pady=(4, 0))

    def _place_buttons(self, wrapped: bool):
        """ KOORDINATION>BBS-268 (Windows font, 150 %): the three buttons in one row, or 'Delete' on a second row
            when the row is wider than the view """
        if wrapped == self.buttons_wrapped:
            return
        self.buttons_wrapped = wrapped
        spots = ((0, 0), (0, 1), (1, 0)) if wrapped else ((0, 0), (0, 1), (0, 2))
        for btn, (row, col) in zip((self._btn_read, self._btn_open, self._btn_del), spots):
            btn.grid(row=row, column=col, columnspan=2 if wrapped and row == 1 else 1, sticky='we', padx=(0, 4),
                     pady=(2, 0) if row else 0)
        for col in range(3):
            self._btns.columnconfigure(col, weight=1 if col < 2 or not wrapped else 0)

    def _buttons_width(self) -> int:
        return sum(btn.winfo_reqwidth() + 4 for btn in (self._btn_read, self._btn_open, self._btn_del))

    def _on_resize(self, _event=None):
        """ inline only when the filter checks and the switch fit side by side; one switch per crossing. The
            buttons wrap when their row does not fit """
        width = self.winfo_width()
        if width > 1:
            self._place_switch(self._flt.winfo_reqwidth() + 12 + self._on_box.winfo_reqwidth() <= width)
            self._place_buttons(self._buttons_width() > width)

    def _on_switch(self):
        hook.set_enabled(self._on.get(), owner=self._gui_root)

    # ------------------------------------------------------------------ data
    def _rows(self) -> dict:
        return self._rows_now if self._rows_box == self._box else {}

    def _ask(self, ask, done, *args):
        self._asking += 1

        def back(ok, error, answer):
            self._asking -= 1
            if self.winfo_exists():
                done(answer if ok else None)
        ask(*args, back)

    def _ask_boxes(self):
        self._next_boxes = time.monotonic() + BOXES_S
        self._ask(self._src.boxes, self._boxes_done)

    def _boxes_done(self, answer):
        if isinstance(answer, list):
            known = [tuple(p) for p in answer if isinstance(p, (list, tuple)) and len(p) == 2]
            if known != self._known:
                self._known = known
                self._fill_combo()

    def _ask_list(self):
        own, box = self._box
        self._next_list = time.monotonic() + POLL_S
        if own and box:
            self._ask(self._src.rows, lambda a, k=(own, box): self._list_done(k, a), own, box)

    def _list_done(self, key, answer):
        if not isinstance(answer, dict):
            return
        rows = {}
        for nr, row in (answer.get('rows') or {}).items():
            try:
                rows[int(nr)] = dict(row)
            except (TypeError, ValueError):
                continue
        changed = (key, rows, bool(answer.get('unstored'))) != (self._rows_box, self._rows_now, self._unstored)
        self._rows_box, self._rows_now, self._unstored = key, rows, bool(answer.get('unstored'))
        if changed and key == self._box:
            self._refresh()

    def _selected(self):
        sel = self._tree.selection()
        return int(sel[0]) if sel else None

    def _is_stored(self, iid) -> bool:
        try:
            return bool(self._rows().get(int(iid), {}).get('stored'))
        except (TypeError, ValueError):
            return False

    def _conn_box(self) -> tuple:
        """ S2: (own, box) of the channel's connection, from the snapshot channels """
        row = channel_snap(self._gui_root, self._gui_root.channel_index)
        if not row:
            return '', ''
        return model.conn_box(SimpleNamespace(my_call_str=row.get('my_call', ''), to_call_str=row.get('to_call', '')))

    # ------------------------------------------------------------------ tasker
    def tasker(self) -> bool:
        """ called while the tab is shown """
        conn_box = self._conn_box()
        if conn_box != self._seen_conn:
            self._seen_conn = conn_box
            if conn_box[1]:
                self._box = conn_box            # follow the active channel
            self._fill_combo()
            self._refresh()
            self._next_list = 0.0
        else:
            self._update_buttons()
        if not self._asking:
            now = time.monotonic()
            if now >= self._next_boxes:
                self._ask_boxes()
            if now >= self._next_list:
                self._ask_list()
        return False

    def _fill_combo(self):
        boxes = list(self._known)
        if self._box[1] and self._box not in boxes:
            boxes.append(self._box)
        if not self._box[1] and boxes:
            self._box = boxes[0]
        self._boxes = boxes
        self._combo.configure(values=[model.box_label(o, b) for o, b in boxes])
        self._box_var.set(model.box_label(*self._box) if self._box[1] else '')

    def _on_combo(self, _event=None):
        i = self._combo.current()
        if 0 <= i < len(self._boxes):
            self._box = self._boxes[i]
            self._refresh()
            self._ask_list()

    def _refresh(self):
        sel = self._selected()
        self._tree.delete(*self._tree.get_children())
        rows = model.table_rows(self._rows(), self._only_local.get(), self._only_new.get())
        for nr, values in rows:
            self._tree.insert('', tk.END, iid=str(nr), values=values)
        if sel is not None and self._tree.exists(str(sel)):
            self._tree.selection_set(str(sel))
        if not self._box[1]:
            self._state.configure(text=self._tr('bxm_empty'))
        elif not self._rows():                  # connected, nothing seen yet: say what to do (KOORDINATION>GUI-97)
            self._state.configure(text=self._tr('bxm_none_yet').format(self._box[1]))
        else:
            self._state.configure(text=self._tr('bxm_count').format(len(rows)))
        if self._box[1] and self._rows_box == self._box and self._unstored:
            # gap audit R42 L30: no room for a new box folder - say it here, not only in the log
            text = self._tr('bxm_unstored').format(MAX_BOXES)
            self._state.configure(text=f"{self._state.cget('text')}\n{text}")
        self._update_buttons()

    def _update_buttons(self):
        nr = self._selected()
        self._why = model.can_read(nr, self._box, self._conn_box())
        self._btn_read.state(['disabled'] if self._why else ['!disabled'])
        stored = nr is not None and self._is_stored(nr)
        for btn in (self._btn_open, self._btn_del):
            btn.state(['!disabled'] if stored else ['disabled'])

    def _tip_text(self) -> str:
        nr = self._selected()
        return model.row_tip(self._rows().get(nr), self._tr) if nr is not None else ''

    # ------------------------------------------------------------------ actions
    def _on_double(self, _event=None):
        nr = self._selected()
        if nr is None:
            return 'break'
        if self._is_stored(nr):
            self._open(nr)
        else:
            self._read()
        return 'break'

    def _read(self):
        nr = self._selected()
        if model.can_read(nr, self._box, self._conn_box()):
            return
        # S2: command chan.send in the station's encoding (channel_states; an unknown one: UTF-8, as before)
        ch_id = int(self._gui_root.channel_index)
        enc = str((channel_state(self._gui_root, ch_id) or {}).get('encoding') or 'UTF-8')
        try:
            codecs.lookup(enc)
        except LookupError:
            enc = 'UTF-8'
        # the TX echo starts collecting (observer)
        chan_call(self._gui_root, 'chan.send', ch_id=ch_id, text=model.read_command(nr), encoding=enc, use_prp=True)
        self._state.configure(text=self._tr('bxm_read_sent').format(nr))

    def _open_selected(self):
        nr = self._selected()
        if nr is not None and self._is_stored(nr):
            self._open(nr)

    def _open(self, nr: int):
        own, box = self._box
        if not box:
            return
        self._ask(self._src.read, lambda text, k=(own, box): self._show(k, nr, text), own, box, nr)

    def _show(self, key, nr: int, answer):
        if isinstance(answer, dict):                    # {text, cut} (boxmail.read, SECURITY>BBS-59 K1)
            text = str(answer.get('text') or '') + ('\n…' if answer.get('cut') else '')
        else:
            text = answer
        if text is None or key != self._box:
            return
        row = self._rows().get(nr, {})
        if self._read_win is None or not self._read_win.winfo_exists():
            self._read_win = BoxMailReadWin(self, self._tr)
        title = self._tr('bxm_read_title').format(nr, self._box[1])
        if row.get('stored') and not row.get('complete'):
            title += ' ' + self._tr('bxm_incomplete')
        self._read_win.show(title, text)

    def _delete(self):
        nr = self._selected()
        if nr is None or not self._box[1] or not self._is_stored(nr):
            return
        if not messagebox.askyesno(self._tr('bxm_delete'), self._tr('bxm_delete_ask').format(nr, self._box[1]),
                                   icon='warning', parent=self.winfo_toplevel()):
            return
        self._src.delete(self._box[0], self._box[1], nr, lambda ok, err, _a: self._ask_list())


class BoxMailReadWin(tk.Toplevel):
    """ one reading window, reused for the next mail """
    def __init__(self, master, tr):
        super().__init__(master)
        self._tr = tr
        self.geometry('640x480')
        self.minsize(360, 240)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self._text = tk.Text(self, wrap='word', state='disabled', width=80, height=24)
        bar = ttk.Scrollbar(self, orient=tk.VERTICAL, command=self._text.yview)
        self._text.configure(yscrollcommand=bar.set)
        self._text.grid(row=0, column=0, sticky='nsew')
        bar.grid(row=0, column=1, sticky='ns')
        btns = ttk.Frame(self, padding=6)
        btns.grid(row=1, column=0, columnspan=2, sticky='e')
        ttk.Button(btns, text=self._tr('bxm_copy'), command=self._copy).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(btns, text=self._tr('bxm_close'), command=self.destroy).pack(side=tk.LEFT)
        self.bind('<Escape>', lambda _e: self.destroy())

    def show(self, title: str, text: str):
        self.title(title)
        self._text.configure(state='normal')
        self._text.delete('1.0', tk.END)
        self._text.insert('1.0', text)
        self._text.configure(state='disabled')
        self.deiconify()
        self.lift()

    def _copy(self):
        self.clipboard_clear()
        self.clipboard_append(self._text.get('1.0', 'end-1c'))
