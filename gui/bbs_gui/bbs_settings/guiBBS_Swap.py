"""
The dialog 'SWAP rules ...' of the BBS settings (PRIO 185 S3, plan BBS B, spec bbs_forward 3.28): the rules that
rewrite To / @BBS of a mail. Opened by a button of the Reject / Hold tab (no new tab, KOORDINATION; the main frame
never scrolls - the list has its own bar). A list (the order counts: the first matching rule wins), a form below
it, the buttons Add / Set / Delete / up / down. OK writes the list into the config of the settings window (the
window saves it over bbs.cfg_apply: bbs_cfg_check, one audit line with the rule numbers, SECURITY>BBS-144 b); K1:
only a change is written. Cancel / Escape drops it. Model: swap_model (pure).
"""
import tkinter as tk
from tkinter import ttk

from gui.bbs_gui.bbs_settings import swap_model as smod
from gui.gui_classes.text_colors import hint_fg
from gui.gui_classes.guiCL_tooltip import attach_texts

WRAP = 520
_COL_WIDTH = {'nr': 30, 'typ': 45, 'from': 70, 'to': 70, 'via': 80, 'new_to': 70, 'new_via': 90, 'transit': 55}
# (field, text key, row, column): the conditions in rows 1-2, the new values in row 3
_FORM = (('from_call', 'bbs_swap_from', 1, 0), ('to_call', 'bbs_swap_to', 1, 2), ('via', 'bbs_swap_via', 2, 0),
         ('new_to', 'bbs_swap_new_to', 3, 0), ('new_via', 'bbs_swap_new_via', 3, 2))


class BBSSwapDialog(tk.Toplevel):
    def __init__(self, tab, cfg: dict, tr, on_close=None):
        """ tab: the opening tab; cfg: the window's config copy (written by OK); tr: text getter """
        tk.Toplevel.__init__(self, tab)
        self._cfg = cfg if isinstance(cfg, dict) else {}
        self._tr = tr
        self._on_close = on_close
        self._tips = []
        self._rules = smod.rules_of(self._cfg)
        self.title(tr('bbs_swap_title'))
        self.transient(tab.winfo_toplevel())
        self.protocol('WM_DELETE_WINDOW', self.close)
        self._vars = {f[0]: tk.StringVar(self, value='') for f in _FORM}
        self._typ = tk.StringVar(self, value=tr('bbs_swap_both'))
        self._transit = tk.BooleanVar(self, value=True)
        self._note = tk.StringVar(self, value='')
        self._build()
        self._refresh()
        self.bind('<Escape>', lambda _e: self.close())

    # ------------------------------------------------------------ build
    def _build(self):
        page = ttk.Frame(self, padding=8)
        page.pack(fill=tk.BOTH, expand=True)
        page.columnconfigure(0, weight=1)
        ttk.Label(page, text=self._tr('bbs_swap_hint'), foreground=hint_fg(page), wraplength=WRAP,
                  justify=tk.LEFT).grid(row=0, column=0, sticky='w')
        lst = ttk.Frame(page)
        lst.grid(row=1, column=0, sticky='nsew', pady=(6, 0))
        page.rowconfigure(1, weight=1)
        lst.columnconfigure(0, weight=1)
        lst.rowconfigure(0, weight=1)
        self._tree = ttk.Treeview(lst, columns=smod.COLUMNS, show='headings', height=6, selectmode='browse')
        for col in smod.COLUMNS:
            self._tree.heading(col, text=self._tr('bbs_swap_col_' + col))
            self._tree.column(col, width=_COL_WIDTH[col], minwidth=_COL_WIDTH[col], stretch=col != 'nr',
                              anchor=tk.W if col not in ('nr', 'typ', 'transit') else tk.CENTER)
        bar = ttk.Scrollbar(lst, orient=tk.VERTICAL, command=self._tree.yview)
        self._tree.configure(yscrollcommand=bar.set)
        self._tree.grid(row=0, column=0, sticky='nsew')
        bar.grid(row=0, column=1, sticky='ns')
        self._tree.bind('<<TreeviewSelect>>', lambda _e: self._selected())
        side = ttk.Frame(lst)
        side.grid(row=0, column=2, sticky='n', padx=(6, 0))
        for text, cmd in (('▲', lambda: self.move(-1)), ('▼', lambda: self.move(1))):
            ttk.Button(side, text=text, width=3, command=cmd).pack(side=tk.TOP, pady=(0, 4))

        form = ttk.LabelFrame(page, text=self._tr('bbs_swap_rule'), padding=6)
        form.grid(row=2, column=0, sticky='we', pady=(8, 0))
        for col in (1, 3):
            form.columnconfigure(col, weight=1)
        ttk.Label(form, text=self._tr('bbs_swap_typ') + ':').grid(row=0, column=0, sticky='w', pady=2)
        typ = ttk.Combobox(form, textvariable=self._typ, state='readonly', width=7,
                           values=(self._tr('bbs_swap_both'), 'P', 'B'))
        typ.grid(row=0, column=1, sticky='w', padx=(6, 12), pady=2)
        transit = ttk.Checkbutton(form, text=self._tr('bbs_swap_transit'), variable=self._transit)
        transit.grid(row=0, column=2, columnspan=2, sticky='w', pady=2)
        self._tips.append(attach_texts(transit, self._tr('bbs_swap_transit_tip')))
        self._entries = {}
        for key, text_key, r, c in _FORM:
            label = ttk.Label(form, text=self._tr(text_key) + ':')
            label.grid(row=r, column=c, sticky='w', pady=2)
            entry = ttk.Entry(form, textvariable=self._vars[key], width=14)
            entry.grid(row=r, column=c + 1, sticky='we', padx=(6, 12), pady=2)
            self._tips.append(attach_texts(label, self._tr(text_key + '_tip')))
            self._entries[key] = entry
        btns = ttk.Frame(form)
        btns.grid(row=4, column=0, columnspan=4, sticky='w', pady=(6, 0))
        ttk.Button(btns, text=self._tr('bbs_swap_add'), command=self.add_rule).pack(side=tk.LEFT)
        ttk.Button(btns, text=self._tr('bbs_swap_set'), command=self.set_rule).pack(side=tk.LEFT, padx=(8, 0))
        ttk.Button(btns, text=self._tr('delete'), command=self.del_rule).pack(side=tk.LEFT, padx=(8, 0))

        ttk.Label(page, textvariable=self._note, wraplength=WRAP, justify=tk.LEFT) \
            .grid(row=3, column=0, sticky='w', pady=(6, 0))
        end = ttk.Frame(page)
        end.grid(row=4, column=0, sticky='e', pady=(8, 0))
        ttk.Button(end, text=self._tr('OK'), command=self.ok).pack(side=tk.LEFT)
        ttk.Button(end, text=self._tr('cancel'), command=self.close).pack(side=tk.LEFT, padx=(8, 0))

    # ------------------------------------------------------------ list
    def _refresh(self, select=None):
        both, yes, no = self._tr('bbs_swap_both'), self._tr('bbs_swap_yes'), self._tr('bbs_swap_no')
        self._tree.delete(*self._tree.get_children())
        for index, rule in enumerate(self._rules):
            self._tree.insert('', tk.END, iid=str(index), values=smod.row(index, rule, both, yes, no))
        if isinstance(select, int) and 0 <= select < len(self._rules):
            self._tree.selection_set(str(select))
            self._tree.see(str(select))

    def _index(self):
        sel = self._tree.selection()
        return int(sel[0]) if sel else None

    def _selected(self):
        index = self._index()
        if index is None:
            return
        form = smod.form_of(self._rules[index])
        for key, var in self._vars.items():
            var.set(form[key])
        self._typ.set(form['msg_typ'] or self._tr('bbs_swap_both'))
        self._transit.set(form['transit'])

    def form_now(self) -> dict:
        form = {key: var.get() for key, var in self._vars.items()}
        typ = self._typ.get()
        form['msg_typ'] = typ if typ in ('P', 'B') else ''
        form['transit'] = bool(self._transit.get())
        return form

    def _say(self, err: str):
        self._note.set(self._tr(err) if err else '')

    def add_rule(self) -> bool:
        self._rules, err, index = smod.add(self._rules, smod.rule_of(self.form_now()))
        self._say(err)
        if not err:
            self._refresh(index)
        return not err

    def set_rule(self) -> bool:
        index = self._index()
        self._rules, err = smod.put(self._rules, index, smod.rule_of(self.form_now()))
        self._say(err)
        if not err:
            self._refresh(index)
        return not err

    def del_rule(self):
        index = self._index()
        self._rules = smod.delete(self._rules, index)
        self._say('')
        self._refresh(min(index, len(self._rules) - 1) if isinstance(index, int) else None)

    def move(self, step: int):
        self._rules, index = smod.move(self._rules, self._index(), step)
        self._refresh(index)

    # ------------------------------------------------------------ end
    def ok(self) -> bool:
        bad = [i for i, rule in enumerate(self._rules) if smod.check(rule)]
        if bad:
            self._refresh(bad[0])
            self._selected()
            self._say(smod.check(self._rules[bad[0]]))
            return False
        smod.write(self._cfg, self._rules)
        self.close()
        return True

    def close(self):
        if callable(self._on_close):
            self._on_close()
        self.destroy()
