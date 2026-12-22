"""Command rights as a list instead of a grid of check boxes (user 22.12., settings without scroll bars: the forms fit
at 1280x720; SKIZZE_EINSTELLUNGEN_OHNE_SCROLL §4 step 4, built by DEV-Rechte, owner of the pattern DEV-GUI).

    box = CmdRights(parent, rows=[(key, group), ...], checked={...}, get_text=None, on_change=None, tr=None)
    box.get() -> set                 the checked keys (in rows; keys not in rows are never touched)
    box.set(checked)                 check exactly these keys (no on_change)
    box.set_disabled(keys)           rows shown as given elsewhere (e.g. already without login): not switchable
    on_change(changed: set)          after the user switched rows (double click, space, all/none)

A Treeview with the columns command, group and ✓. Double click or space switches the selected rows (all on if one of
them is off, else all off). Above it: filter (key, text or group, any case), a group choice and 'all'/'none' for the
rows shown. Only the list scrolls, never the window. Knows nothing of rights: keys, groups and texts come from the
caller (rights level editor, later the User-DB remote rights). No context menu (N5: switching only by double click /
space). Texts: tr(key) -> str (default get_strTab in the GUI language).
"""
import tkinter as tk
from tkinter import ttk

from gui.gui_classes.guiCL_info import info_icon

CHECK = '✓'
GIVEN = '(✓)'           # set_disabled: given elsewhere
ALL_GROUPS = ''         # group choice value: every group


def _default_tr(key: str) -> str:
    from cfg.popt_config import POPT_CFG
    from fnc.str_fnc import get_strTab
    return get_strTab(key, POPT_CFG.get_guiCFG_language())


def confirm_no_login(parent, rights, tr=None, get_text=None, ask=None) -> bool:
    """ F-RM1: asks once whether the writing function rights `rights` may stand without login (they count
    without a password on every way; a call can be faked on radio/AXIP). True = keep them. ask: the dialog
    (messagebox.askyesno, replaceable in tests); an error of the dialog keeps nothing (fail closed). """
    if not rights:
        return True
    tr = tr or _default_tr
    get_text = get_text or str
    if ask is None:
        from tkinter import messagebox
        ask = messagebox.askyesno
    names = '\n'.join('  - ' + str(get_text(right)) for right in rights)
    try:
        return ask(tr('rights_no_login_write_title'),
                   tr('rights_no_login_write_ask').format(names), parent=parent, icon='warning') is True
    except Exception:   # no dialog possible (window gone, no display): fail closed, the right stays out
        return False


def matches(text: str, needle: str) -> bool:
    """ filter rule: every word of needle is in text, any case """
    text = (text or '').lower()
    return all(word in text for word in (needle or '').lower().split())


class CmdRights(ttk.Frame):
    def __init__(self, parent, rows, checked=(), get_text=None, on_change=None, tr=None, height=10, **kw):
        super().__init__(parent, **kw)
        self._tr = tr or _default_tr
        self._get_text = get_text or (lambda key: key)
        self._on_change = on_change
        self._rows = []                 # [(key, group)] in the given order, keys unique
        seen = set()
        for key, group in rows:
            if key not in seen:
                seen.add(key)
                self._rows.append((key, str(group or '')))
        self._checked = {key for key in checked if key in seen}
        self._disabled = set()
        self._groups = []
        for _key, group in self._rows:
            if group not in self._groups:
                self._groups.append(group)

        self._filter_var = tk.StringVar()
        self._group_var = tk.StringVar(value=self._tr('cmd_rights_all_groups'))
        self._build(height)
        self._filter_var.trace_add('write', lambda *_: self._refill())
        self._refill()

    # ------------------------------------------------------------------ widgets
    def _build(self, height: int):
        bar = ttk.Frame(self)
        bar.pack(fill='x', pady=(0, 4))
        ttk.Label(bar, text=self._tr('cmd_rights_filter')).pack(side='left')
        self.filter_entry = ttk.Entry(bar, textvariable=self._filter_var, width=16)
        self.filter_entry.pack(side='left', padx=(4, 10))
        self.group_combo = ttk.Combobox(bar, textvariable=self._group_var, state='readonly', width=18,
                                        values=[self._tr('cmd_rights_all_groups')] + self._groups)
        self.group_combo.pack(side='left')
        self.group_combo.bind('<<ComboboxSelected>>', lambda e: self._refill())
        self.all_btn = ttk.Button(bar, text=self._tr('cmd_rights_all'), command=lambda: self._set_shown(True))
        self.all_btn.pack(side='left', padx=(10, 2))
        self.none_btn = ttk.Button(bar, text=self._tr('cmd_rights_none'), command=lambda: self._set_shown(False))
        self.none_btn.pack(side='left', padx=2)
        info_icon(bar, self._tr('cmd_rights_info')).pack(side='left', padx=(8, 0))
        self.count_label = ttk.Label(bar)
        self.count_label.pack(side='right')

        body = ttk.Frame(self)
        body.pack(fill='both', expand=True)
        self.tree = ttk.Treeview(body, columns=('group', 'check'), show='tree headings', height=height,
                                 selectmode='extended')
        self.tree.heading('#0', text=self._tr('cmd_rights_col_cmd'), anchor='w')
        self.tree.heading('group', text=self._tr('cmd_rights_col_group'), anchor='w')
        self.tree.heading('check', text=CHECK)
        self.tree.column('#0', width=260, minwidth=120, stretch=True)
        self.tree.column('group', width=150, minwidth=80, stretch=False)
        self.tree.column('check', width=48, minwidth=40, stretch=False, anchor='center')
        self.tree.tag_configure('given', foreground='gray50')
        bar_y = ttk.Scrollbar(body, orient='vertical', command=self.tree.yview)
        self.tree.configure(yscrollcommand=bar_y.set)
        bar_y.pack(side='right', fill='y')
        self.tree.pack(side='left', fill='both', expand=True)
        self.tree.bind('<Double-1>', self._on_double)
        self.tree.bind('<space>', lambda e: (self.toggle(self.tree.selection()), 'break')[1])

    # ------------------------------------------------------------------ model
    def shown(self) -> list:
        """ keys of the rows the filter and the group choice let through, in order """
        group = self._group_var.get()
        if group == self._tr('cmd_rights_all_groups'):
            group = ALL_GROUPS
        needle = self._filter_var.get()
        return [key for key, grp in self._rows
                if (group == ALL_GROUPS or grp == group)
                and matches(f'{key} {self._get_text(key)} {grp}', needle)]

    def get(self) -> set:
        return set(self._checked)

    def set(self, checked):
        keys = {key for key, _grp in self._rows}
        self._checked = {key for key in checked if key in keys}
        self._update_rows()

    def set_disabled(self, keys):
        self._disabled = set(keys)
        self._update_rows()

    def toggle(self, keys):
        """ switch keys (the selection): all on if one of them is off, else all off; disabled ones stay """
        keys = [k for k in keys if k not in self._disabled and self.tree.exists(k)]
        if not keys:
            return
        self._switch(keys, not all(k in self._checked for k in keys))

    def _set_shown(self, value: bool):
        self._switch([k for k in self.shown() if k not in self._disabled], value)

    def _switch(self, keys, value: bool):
        changed = {k for k in keys if (k in self._checked) != value}
        if not changed:
            return
        if value:
            self._checked |= changed
        else:
            self._checked -= changed
        self._update_rows()
        if callable(self._on_change):
            self._on_change(changed)

    # ------------------------------------------------------------------ view
    def _mark(self, key: str) -> str:
        if key in self._disabled:
            return GIVEN
        return CHECK if key in self._checked else ''

    def _refill(self):
        selection = set(self.tree.selection())
        self.tree.delete(*self.tree.get_children())
        groups = dict(self._rows)
        for key in self.shown():
            self.tree.insert('', 'end', iid=key, text=self._get_text(key),
                             values=(groups[key], self._mark(key)),
                             tags=('given',) if key in self._disabled else ())
        keep = [k for k in selection if self.tree.exists(k)]
        if keep:
            self.tree.selection_set(keep)
        self._update_count()

    def _update_rows(self):
        for key in self.tree.get_children():
            self.tree.set(key, 'check', self._mark(key))
            self.tree.item(key, tags=('given',) if key in self._disabled else ())
        self._update_count()

    def _update_count(self):
        self.count_label.configure(text=self._tr('cmd_rights_count').format(len(self._checked), len(self._rows)))

    def _on_double(self, event):
        row = self.tree.identify_row(event.y)
        if not row:
            return None
        if row not in self.tree.selection():
            self.tree.selection_set(row)
        self.toggle(self.tree.selection())
        return 'break'
