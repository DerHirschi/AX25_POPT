"""
Security window: tab 'Own calls' (Security Center C7, berichte/SKIZZE_SECURITY_CENTER.md §5).

Left the directory of own calls per area (stations, node, BBS, pipes ... - the providers of
core/security/own_calls.py), right the observations of the last 7 days (call, path, port, source,
strength, count, last), below the known devices (A8) with duration and note.
Reads only the published snapshot ('own_call'); writes are security.* commands (win.do, R63 C):
security.own_call_known / security.own_call_known_remove, both audited by the admin (who='GUI').
The switches (measure, notices) stay under Rules > System; this tab only points there.
No scrolling main frame (B-0400): the lists shrink, the form keeps its size.
"""
import tkinter as tk
from tkinter import messagebox, ttk

from gui.routing.common import SortableTree, Tooltip
from gui.security import row_menus as rmenu
from gui.security import model
from gui.security.model import tr
from gui.security.widgets import apply_tags, sec_palette


def _tree(master, columns, height):
    tree = SortableTree(master, columns, height=height, translate=False)
    apply_tags(tree.tree, master)
    return tree


class OwnCallsTab(ttk.Frame):
    def __init__(self, master, win):
        super().__init__(master, padding=8)
        self._win = win
        self.pending_select = ''
        self._seen = {}                 # 'CALL|path' -> observation (snapshot)
        self._known = {}                # 'CALL|path' -> known device (snapshot)
        self.columnconfigure(1, weight=1)
        self.rowconfigure(2, weight=1)
        self._sentence = ttk.Label(self, text='', wraplength=1000, justify=tk.LEFT)
        self._sentence.grid(row=0, column=0, columnspan=2, sticky='w')
        bar = ttk.Frame(self)
        bar.grid(row=1, column=0, columnspan=2, sticky='ew', pady=(2, 6))
        ttk.Label(bar, text=tr('sec_oc_intro'), wraplength=860, justify=tk.LEFT).pack(side=tk.LEFT, anchor='w')
        ttk.Button(bar, text=tr('sec_oc_btn_switch'), command=self._open_switch).pack(side=tk.RIGHT, anchor='n')
        # ---- left: directory of own calls per area
        area_box = ttk.LabelFrame(self, text=tr('sec_oc_areas'), padding=4)
        area_box.grid(row=2, column=0, sticky='nsew', padx=(0, 8))
        area_box.rowconfigure(0, weight=1)
        area_box.columnconfigure(0, weight=1)
        self._areas = _tree(area_box, [('area', tr('sec_oc_col_area'), 90), ('call', tr('sec_col_call'), 90)], 6)
        self._areas.row_menu([rmenu.open_userdb(win, self._areas)])
        self._areas.grid(row=0, column=0, sticky='nsew')
        self._areas_empty = ttk.Label(area_box, text=tr('sec_oc_areas_empty'), wraplength=200, justify=tk.LEFT)
        # ---- right: observations of the last 7 days
        seen_box = ttk.LabelFrame(self, text=tr('sec_oc_seen').format(model.OWN_CALL_DAYS), padding=4)
        seen_box.grid(row=2, column=1, sticky='nsew')
        seen_box.rowconfigure(0, weight=1)
        seen_box.columnconfigure(0, weight=1)
        self._tree = _tree(seen_box, [
            ('call', tr('sec_col_call'), 85), ('path', tr('sec_oc_col_path'), 200), ('port', tr('sec_col_port'), 40),
            ('kind', tr('sec_oc_col_kind'), 110), ('level', tr('sec_oc_col_level'), 90),
            ('n', tr('sec_oc_col_n'), 50, tk.E), ('last', tr('sec_oc_col_last'), 90)], 6)
        self._tree.grid(row=0, column=0, sticky='nsew')
        self._tree.tree.bind('<<TreeviewSelect>>', lambda _e: self._fill_form())
        self._tree.row_menu([rmenu.open_userdb(win, self._tree)])
        self._seen_empty = ttk.Label(seen_box, text='', wraplength=560, justify=tk.LEFT)
        # ---- below: known devices (A8) and the form to add one
        known_box = ttk.LabelFrame(self, text=tr('sec_oc_known'), padding=4)
        known_box.grid(row=3, column=0, columnspan=2, sticky='nsew', pady=(8, 0))
        known_box.columnconfigure(0, weight=1)
        self._known_tree = _tree(known_box, [
            ('call', tr('sec_col_call'), 85), ('path', tr('sec_oc_col_path'), 200),
            ('until', tr('sec_oc_col_until'), 150), ('note', tr('sec_oc_col_note'), 200)], 4)
        self._known_tree.grid(row=0, column=0, rowspan=2, sticky='nsew')
        self._known_tree.row_menu([rmenu.open_userdb(win, self._known_tree)])
        ttk.Button(known_box, text=tr('sec_oc_btn_remove'), command=self._remove).grid(
            row=2, column=0, sticky='w', pady=(4, 0))
        form = ttk.Frame(known_box, padding=(10, 0, 0, 0))
        form.grid(row=0, column=1, rowspan=3, sticky='nw')
        ttk.Label(form, text=tr('sec_oc_form_title'), wraplength=330, justify=tk.LEFT).grid(
            row=0, column=0, columnspan=2, sticky='w')
        self._call = tk.StringVar(self)
        self._path = ''
        ttk.Label(form, text=tr('sec_lbl_call')).grid(row=1, column=0, sticky='w', pady=(4, 0))
        ttk.Entry(form, textvariable=self._call, font='TkFixedFont', width=12).grid(
            row=1, column=1, sticky='w', pady=(4, 0))
        self._this_path = tk.BooleanVar(self, value=False)       # no row picked yet: every path
        self._path_btn = ttk.Radiobutton(form, text=tr('sec_oc_this_path').format('-'), variable=self._this_path,
                                         value=True, state=tk.DISABLED)
        self._path_btn.grid(row=2, column=0, columnspan=2, sticky='w')
        ttk.Radiobutton(form, text=tr('sec_oc_every_path'), variable=self._this_path, value=False).grid(
            row=3, column=0, columnspan=2, sticky='w')
        ttk.Label(form, text=tr('sec_lbl_duration')).grid(row=4, column=0, sticky='w', pady=(4, 0))
        self._hours = ttk.Combobox(form, state='readonly', width=12,
                                   values=[tr(f'sec_oc_hours_{h}') for h in model.KNOWN_HOURS])
        self._hours.current(0)
        self._hours.grid(row=4, column=1, sticky='w', pady=(4, 0))
        ttk.Label(form, text=tr('sec_oc_col_note')).grid(row=5, column=0, sticky='w', pady=(4, 0))
        self._note = tk.StringVar(self)
        note = ttk.Entry(form, textvariable=self._note, width=26)
        note.grid(row=5, column=1, sticky='w', pady=(4, 0))
        Tooltip(note, tr('sec_oc_note_hint'))
        ttk.Button(form, text=tr('sec_oc_btn_known'), command=self._add).grid(
            row=6, column=0, columnspan=2, sticky='e', pady=(6, 0))

    # ------------------------------------------------------------------ snapshot
    def update_snapshot(self, snap: dict):
        oc = snap.get('own_call')
        open_ntc = sum(1 for n in snap.get('notices') or []
                       if n.get('area') == 'own_call' and n.get('state', 'open') == 'open')
        text, tag = model.own_call_sentence(oc, open_ntc)
        self._sentence.configure(text=text, foreground=sec_palette(self._sentence).get(tag, ''))
        oc = oc if isinstance(oc, dict) else {}
        rows = model.own_call_area_rows(oc)
        self._areas.set_rows(rows)
        self._show_empty(self._areas_empty, not rows)
        self._seen = {f"{e.get('call', '')}|{e.get('path', '')}": e for e in model.own_call_seen(oc)}
        rows = model.own_call_seen_rows(oc)
        self._tree.set_rows(rows)
        if rows:
            self._show_empty(self._seen_empty, False)
        else:
            self._seen_empty.configure(text=tr('sec_oc_seen_empty' if oc.get('on') else 'sec_oc_seen_off'))
            self._show_empty(self._seen_empty, True)
        known = oc.get('known') or []
        self._known = {f"{k.get('call', '')}|{k.get('path', '') or ''}": k for k in known}
        self._known_tree.set_rows(model.own_call_known_rows(known))

    @staticmethod
    def _show_empty(label, show: bool):
        if show:
            label.grid(row=1, column=0, sticky='w', pady=(4, 0))
        else:
            label.grid_forget()

    def select_item(self, key: str) -> bool:
        """ notice 'Zur Ursache' -> the observation 'CALL|path'; False while it is not there yet """
        if self._tree.tree.exists(key):
            self._tree.tree.selection_set(key)
            self._tree.tree.see(key)
            self._fill_form()
            return True
        return False

    # ------------------------------------------------------------------ form
    def _fill_form(self):
        ent = self._seen.get(self._tree.selected())
        if not ent:
            return
        self._call.set(ent.get('call', ''))
        self._path = ent.get('path', '') or ''
        self._this_path.set(bool(self._path))
        self._path_btn.configure(text=tr('sec_oc_this_path').format(self._path or '-'),
                                 state=tk.NORMAL if self._path else tk.DISABLED)

    def _add(self):
        call = self._call.get().strip().upper()
        if not call:
            self._win.set_status(tr('sec_oc_err_no_call'), 'knock')
            return
        path = self._path if self._this_path.get() and self._path else ''
        if path and self._seen.get(self._tree.selected(), {}).get('call') != call:
            path = ''                   # call typed by hand: the path of the selected row is not its path
        hours = model.KNOWN_HOURS[max(0, self._hours.current())]

        def done(result, error):
            errors = (result or {}).get('errors') if error is None else None
            if errors:
                self._win.set_status(tr('sec_err_cfg').format(errors[0][1]), 'login')

        self._win.do('security.own_call_known', call=call, path=path, hours=float(hours),
                     note=self._note.get().strip(), done_text=tr('sec_done_own_call_known').format(call), on_done=done)

    def _remove(self):
        ent = self._known.get(self._known_tree.selected())
        if not ent:
            self._win.set_status(tr('sec_oc_err_no_known'), 'knock')
            return
        call, path = ent.get('call', ''), ent.get('path', '') or ''
        if not messagebox.askyesno(tr('sec_confirm_title'), tr('sec_oc_remove_confirm').format(
                call=call, path=path or tr('sec_oc_every_path')), parent=self):
            return
        self._win.do('security.own_call_known_remove', call=call, path=path,
                     done_text=tr('sec_oc_done_remove').format(call))

    def _open_switch(self):
        self._win.show('rules', section='system')
