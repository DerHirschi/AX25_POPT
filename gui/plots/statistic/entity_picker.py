"""
    PoPT - statistics window: selection of the entities (links, ports, partners …) of a view (R48, user find:
    with about 20 links the row of check boxes ran out of the window and could not be used any more).

    EntityPicker   small popup below the 'Selection (n/N) ▾' button: search field, list with check marks
                   (scrolls, any number of entries), All / None / Top n / Close. Every change is applied at
                   once through on_change(ids); with nothing ticked nothing is applied (a chart without any
                   entity makes no sense) and a hint asks for at least one.
    summary()      short text of the chosen labels for the bar, cut to a number of characters.
"""
import tkinter as tk
from tkinter import ttk

CHECK_ON = '☑'
CHECK_OFF = '☐'
LIST_ROWS = 14              # visible rows of the list (it scrolls beyond)
SUMMARY_CHARS = 60          # characters of the chosen labels in the bar (then '…')


def summary(labels, limit=SUMMARY_CHARS) -> str:
    """ 'a, b, c …' within limit characters (at least the first label, cut) """
    out = ''
    for idx, label in enumerate(labels):
        part = label if not out else f'{out}, {label}'
        if len(part) > limit:
            if not out:
                return label[:max(1, limit - 1)] + '…'
            rest = len(labels) - idx
            return f'{out} … (+{rest})'
        out = part
    return out


class EntityPicker(tk.Toplevel):
    def __init__(self, master, entities, chosen, tr, on_change, top_n=5):
        """ entities: [(id, label)] in the provider's order (most active / worst first); chosen: set of ids;
        on_change(ids) with at least one id """
        super().__init__(master)
        self.withdraw()
        self.title(tr('stat_win_pick_title'))
        self.transient(master.winfo_toplevel())
        self._entities = list(entities)
        self._labels = dict(self._entities)
        self._chosen = {eid for eid in chosen if eid in self._labels}
        self._tr = tr
        self._on_change = on_change
        self._top_n = top_n
        frame = ttk.Frame(self, padding=6)
        frame.pack(fill=tk.BOTH, expand=True)
        top = ttk.Frame(frame)
        top.pack(fill=tk.X)
        ttk.Label(top, text=tr('stat_win_pick_search')).pack(side=tk.LEFT)
        self.search_var = tk.StringVar(self)
        self.search = ttk.Entry(top, textvariable=self.search_var, width=24)
        self.search.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(4, 0))
        self._trace = self.search_var.trace_add('write', lambda *_a: self._fill())
        body = ttk.Frame(frame)
        body.pack(fill=tk.BOTH, expand=True, pady=4)
        self.tree = ttk.Treeview(body, show='tree', selectmode='none', height=LIST_ROWS)
        bar = ttk.Scrollbar(body, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscrollcommand=bar.set)
        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        bar.pack(side=tk.LEFT, fill=tk.Y)
        self.tree.bind('<ButtonRelease-1>', self._clicked)
        self.tree.bind('<space>', lambda _e: self._toggle(self.tree.focus()))
        self.hint = ttk.Label(frame, text='', foreground='red')
        self.hint.pack(fill=tk.X)
        btns = ttk.Frame(frame)
        btns.pack(fill=tk.X)
        ttk.Button(btns, text=tr('stat_win_all_entities'), command=self.select_all).pack(side=tk.LEFT)
        ttk.Button(btns, text=tr('stat_win_pick_none'), command=self.select_none).pack(side=tk.LEFT, padx=(4, 0))
        ttk.Button(btns, text=tr('stat_win_pick_top').format(top_n), command=self.select_top).pack(
            side=tk.LEFT, padx=(4, 0))
        ttk.Button(btns, text=tr('stat_win_pick_close'), command=self.close).pack(side=tk.RIGHT)
        self.protocol('WM_DELETE_WINDOW', self.close)
        self.bind('<Escape>', lambda _e: self.close())
        self._fill()

    def set_entities(self, entities, chosen):
        """ new data of the window (period, refresh): list and ticks follow, the search stays """
        self._entities = list(entities)
        self._labels = dict(self._entities)
        if self._chosen:                # 'None' pressed and nothing ticked yet: the user is still choosing
            self._chosen = {eid for eid in chosen if eid in self._labels}
        self._fill()

    # ---------------------------------------------------------------- list
    def visible_ids(self) -> list:
        text = self.search_var.get().strip().lower()
        return [eid for eid, label in self._entities if not text or text in label.lower() or text in eid.lower()]

    def _fill(self):
        self.tree.delete(*self.tree.get_children())
        for eid in self.visible_ids():
            mark = CHECK_ON if eid in self._chosen else CHECK_OFF
            self.tree.insert('', tk.END, iid=eid, text=f'{mark} {self._labels[eid]}')

    def _clicked(self, event):
        if self.tree.identify_region(event.x, event.y) in ('tree', 'cell'):
            self._toggle(self.tree.identify_row(event.y))

    def _toggle(self, eid):
        if not eid or eid not in self._labels:
            return
        self._chosen ^= {eid}
        self._changed()

    # ---------------------------------------------------------------- buttons
    def select_all(self):
        self._chosen = set(self._labels)
        self._changed()

    def select_none(self):
        self._chosen = set()
        self._changed()

    def select_top(self):
        self._chosen = {eid for eid, _label in self._entities[:self._top_n]}
        self._changed()

    def chosen(self) -> list:
        """ chosen ids in the provider's order """
        return [eid for eid, _label in self._entities if eid in self._chosen]

    def _changed(self):
        self._fill()
        if not self._chosen:
            self.hint.configure(text=self._tr('stat_win_pick_min_one'))
            return
        self.hint.configure(text='')
        self._on_change(self.chosen())

    def show_below(self, widget):
        """ open under the button, inside the screen """
        self.update_idletasks()
        x, y = widget.winfo_rootx(), widget.winfo_rooty() + widget.winfo_height()
        width, height = self.winfo_reqwidth(), self.winfo_reqheight()
        x = max(0, min(x, self.winfo_screenwidth() - width))
        y = max(0, min(y, self.winfo_screenheight() - height))
        self.geometry(f'+{x}+{y}')
        self.deiconify()
        self.lift()
        self.search.focus_set()

    def close(self):
        if not self.winfo_exists():
            return
        try:
            self.search_var.trace_remove('write', self._trace)
        except tk.TclError:     # variable already gone with the window
            pass
        self.destroy()
