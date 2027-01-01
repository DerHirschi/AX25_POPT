"""
PRIO 163 (user F5/F6): the dialog "Bulletin themes" (sketch DEV-BBS/planung/SKIZZE_P163_THEMEN.md 4.2), opened by
'Themes ...' on BBS settings > General. Left the themes in their order with counts (New, Rename, Delete, Up, Down;
id, name, default), in the middle the rubrics and patterns of the chosen theme with what they hit, right the
rubrics without a theme (they go to the default theme) with a filter. '<' / '>' (several at once), a double click
and a drag move rubrics; Delete takes entries out of the theme. 'Preview: tree' shows the themes as the message
center, NNTP and LT will. No frame scrolling: the lists have a fixed number of rows and scroll in themselves.

Data only over the facade of DEV-BBS (doc/protokolle/bbs_themes.md 5/5a, local and remote GUI alike):
bbs.themes_preview(themes) for the lists, bbs.themes_parse(text) for the import (the file is read on THIS
computer), saving with bbs.cfg_apply - the one save path. With the BBS off the preview is computed here without
counts (bbs_themes.preview) and cfg_apply saves offline. The editing is gui/bbs_gui/bbs_settings/themes_model.py.
"""
import copy
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.bbs_gui.bbs_settings import themes_model as tm
from gui.bbs_gui.bbs_settings.bbs_link import BBS_OFF, when_done
from gui.bbs_gui.bbs_settings.bbs_settings_save import error_line, wire_error
from gui.gui_classes.guiCL_tooltip import attach_texts
from gui.gui_classes.guiCL_wrap import follow_wrap

LIST_ROWS = 10              # rows of each list (they scroll in themselves; the frame never does)
PREVIEW_DELAY_MS = 300      # a change asks bbs.themes_preview after this pause (typing in the filter / pattern)
NOTE_WRAP = 760
FILE_MAX = 64 * 1024        # bbs.themes_parse takes at most 64 KiB (spec 5a)
GREY = '#888888'


def open_themes_dialog(parent, link, base_cfg, on_saved=None):
    """ one dialog per settings window: a second click lifts it """
    old = getattr(parent, '_themes_dialog', None)
    try:
        if old is not None and old.winfo_exists():
            old.lift()
            return old
    except tk.TclError:
        pass
    dlg = ThemesDialog(parent, link, base_cfg, on_saved)
    parent._themes_dialog = dlg
    return dlg


class ThemesDialog(tk.Toplevel):
    def __init__(self, parent, link, base_cfg, on_saved=None, lang=None):
        tk.Toplevel.__init__(self, parent)
        self._lang = POPT_CFG.get_guiCFG_language() if lang is None else lang
        self.title(self._t('bbs_th_title'))
        self._link, self._base_cfg = link, base_cfg
        self._on_saved = on_saved or (lambda _value: None)
        cfg = base_cfg() if callable(base_cfg) else {}
        self.edit = tm.ThemesEdit(copy.deepcopy((cfg or {}).get('bl_themes') or {}))
        self.preview = {}               # the last answer of bbs.themes_preview (or the offline one)
        self._asked = 0                 # number of the last preview asked; older answers are dropped
        self._after = None
        self._busy = False
        self._off = False               # the BBS is off: no counts
        self._drag = None               # (source list, items) while a drag runs
        self._tips = []
        self._build()
        self.protocol('WM_DELETE_WINDOW', self.cancel)
        self.bind('<Escape>', lambda _e: self.cancel())
        try:
            self.transient(parent.winfo_toplevel())
        except tk.TclError:
            pass
        self.refresh()
        self.ask_preview(now=True)

    # ------------------------------------------------------------------ texts
    def _t(self, key: str) -> str:
        return get_strTab(key, self._lang)

    def _opt(self, key: str) -> str:
        text = get_strTab(key, self._lang, warning=False)
        return '' if text == key else text

    def _tip(self, widget, key: str):
        text = self._opt(key)
        if text:
            self._tips.append(attach_texts(widget, text))
        return widget

    # ------------------------------------------------------------------ build
    def _build(self):
        page = ttk.Frame(self, padding=(10, 8))
        page.pack(fill=tk.BOTH, expand=True)
        page.columnconfigure(0, weight=3)
        page.columnconfigure(1, weight=2)
        page.columnconfigure(3, weight=2)
        page.rowconfigure(0, weight=1)
        self._build_themes(page)
        self._build_entries(page)
        arrows = ttk.Frame(page)
        arrows.grid(row=0, column=2, sticky='ns', padx=4)
        self._assign_b = ttk.Button(arrows, text='<', width=3, command=self.assign_selected)
        self._assign_b.pack(side=tk.TOP, pady=(40, 4))
        self._tip(self._assign_b, 'bbs_th_tip_assign')
        self._unassign_b = ttk.Button(arrows, text='>', width=3, command=self.unassign_selected)
        self._unassign_b.pack(side=tk.TOP)
        self._tip(self._unassign_b, 'bbs_th_tip_unassign')
        self._arrows = arrows
        self._build_free(page)
        self._build_tree(page)
        bar = ttk.Frame(page)
        bar.grid(row=1, column=0, columnspan=4, sticky='we', pady=(8, 0))
        ttk.Button(bar, text=self._t('bbs_th_factory'), command=self.load_factory).pack(side=tk.LEFT)
        ttk.Button(bar, text=self._t('bbs_th_import'), command=self.import_file).pack(side=tk.LEFT, padx=(6, 0))
        self._tree_var = tk.BooleanVar(self, value=False)
        ttk.Checkbutton(bar, text=self._t('bbs_th_tree'), variable=self._tree_var,
                        command=self.show_tree).pack(side=tk.LEFT, padx=(12, 0))
        ttk.Button(bar, text=self._t('bbs_th_cancel'), command=self.cancel).pack(side=tk.RIGHT)
        self._apply_b = ttk.Button(bar, text=self._t('bbs_th_apply'), command=self.apply)
        self._apply_b.pack(side=tk.RIGHT, padx=(0, 6))
        self._note = ttk.Label(page, text='', justify='left', wraplength=NOTE_WRAP)
        self._note.grid(row=2, column=0, columnspan=4, sticky='we', pady=(6, 0))
        follow_wrap(page, (self._note,), lambda w: max(300, w - 24))

    def _list(self, parent, columns, widths, stretch: str):
        """ a list with a fixed number of rows and its own scroll bar; the column 'stretch' takes the width """
        frame = ttk.Frame(parent)
        tree = ttk.Treeview(frame, columns=columns, show='headings', height=LIST_ROWS, selectmode='extended')
        for col, (key, width) in zip(columns, widths):
            tree.heading(col, text=self._t(key) if key else '')
            tree.column(col, width=width, minwidth=24, stretch=col == stretch)
        bar = ttk.Scrollbar(frame, orient=tk.VERTICAL, command=tree.yview)     # the list, never the frame
        tree.configure(yscrollcommand=bar.set)
        tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        bar.pack(side=tk.LEFT, fill=tk.Y)
        tree.tag_configure('lost', foreground=GREY)
        return frame, tree

    def _build_themes(self, page):
        box = ttk.Frame(page)
        box.grid(row=0, column=0, sticky='nsew')
        box.columnconfigure(0, weight=1)
        ttk.Label(box, text=self._t('bbs_th_themes')).grid(row=0, column=0, sticky='w')
        frame, self.themes_list = self._list(
            box, ('pos', 'id', 'name', 'count'),
            (('', 28), ('bbs_th_col_id', 76), ('bbs_th_col_name', 140), ('bbs_th_col_count', 54)), 'name')
        self.themes_list.configure(selectmode='browse')
        frame.grid(row=1, column=0, sticky='nsew')
        box.rowconfigure(1, weight=1)
        self.themes_list.bind('<<TreeviewSelect>>', lambda _e: self._theme_chosen())
        btns = ttk.Frame(box)
        btns.grid(row=2, column=0, sticky='w', pady=(4, 0))
        for key, fnc in (('bbs_th_new', self.new_theme), ('bbs_th_rename', self.rename_theme),
                         ('bbs_th_delete', self.delete_theme), ('bbs_th_up', lambda: self.move_theme(-1)),
                         ('bbs_th_down', lambda: self.move_theme(1))):
            ttk.Button(btns, text=self._t(key), command=fnc, padding=(3, 0)).pack(side=tk.LEFT, padx=(0, 3))
        line = ttk.Frame(box)
        line.grid(row=3, column=0, sticky='we', pady=(4, 0))
        self._id_var, self._name_var = tk.StringVar(self), tk.StringVar(self)
        self._default_var = tk.StringVar(self)
        ttk.Label(line, text=self._t('bbs_th_id')).pack(side=tk.LEFT)
        self._id_entry = ttk.Entry(line, textvariable=self._id_var, width=9)
        self._id_entry.pack(side=tk.LEFT, padx=(2, 6))
        ttk.Label(line, text=self._t('bbs_th_name')).pack(side=tk.LEFT)
        self._name_entry = ttk.Entry(line, textvariable=self._name_var, width=14)
        self._name_entry.pack(side=tk.LEFT, padx=(2, 6), fill=tk.X, expand=True)
        for entry in (self._id_entry, self._name_entry):
            entry.bind('<Return>', lambda _e: self.take_fields())
            entry.bind('<FocusOut>', lambda _e: self.take_fields())
        ttk.Label(line, text=self._t('bbs_th_default')).pack(side=tk.LEFT)
        self._default_box = ttk.Combobox(line, textvariable=self._default_var, width=9, state='readonly')
        self._default_box.pack(side=tk.LEFT, padx=(2, 0))
        self._default_box.bind('<<ComboboxSelected>>', lambda _e: self._default_chosen())

    def _build_entries(self, page):
        box = ttk.Frame(page)
        box.grid(row=0, column=1, sticky='nsew')
        box.columnconfigure(0, weight=1)
        box.rowconfigure(1, weight=1)
        self._entries_box = box
        self._entries_title = ttk.Label(box, text=self._t('bbs_th_entries'))
        self._entries_title.grid(row=0, column=0, sticky='w')
        frame, self.entries_list = self._list(
            box, ('entry', 'count', 'hits'),
            (('bbs_th_col_entry', 84), ('bbs_th_col_count', 54), ('bbs_th_col_hits', 110)), 'hits')
        frame.grid(row=1, column=0, sticky='nsew')
        self.entries_list.bind('<Delete>', lambda _e: self.unassign_selected())
        self.entries_list.bind('<Double-1>', lambda _e: self.unassign_selected())
        self._drag_source(self.entries_list)
        line = ttk.Frame(box)
        line.grid(row=2, column=0, sticky='we', pady=(4, 0))
        ttk.Label(line, text=self._t('bbs_th_pattern')).pack(side=tk.LEFT)
        self._pattern_var = tk.StringVar(self)
        entry = ttk.Entry(line, textvariable=self._pattern_var, width=10)
        entry.pack(side=tk.LEFT, padx=(2, 4), fill=tk.X, expand=True)
        entry.bind('<Return>', lambda _e: self.add_pattern())
        self._tip(entry, 'bbs_th_tip_pattern')
        ttk.Button(line, text='+', width=3, command=self.add_pattern).pack(side=tk.LEFT)

    def _build_free(self, page):
        box = ttk.Frame(page)
        box.grid(row=0, column=3, sticky='nsew')
        box.columnconfigure(0, weight=1)
        box.rowconfigure(1, weight=1)
        self._free_box = box
        self._free_title = ttk.Label(box, text=self._t('bbs_th_free').format(0))
        self._free_title.grid(row=0, column=0, sticky='w')
        frame, self.free_list = self._list(box, ('rubric', 'count'),
                                           (('bbs_th_col_rubric', 90), ('bbs_th_col_count', 54)), 'rubric')
        frame.grid(row=1, column=0, sticky='nsew')
        self.free_list.bind('<Double-1>', lambda _e: self.assign_selected())
        self._drag_source(self.free_list)
        line = ttk.Frame(box)
        line.grid(row=2, column=0, sticky='we', pady=(4, 0))
        ttk.Label(line, text=self._t('bbs_th_filter')).pack(side=tk.LEFT)
        self._filter_var = tk.StringVar(self)
        ttk.Entry(line, textvariable=self._filter_var, width=10).pack(side=tk.LEFT, padx=(2, 0), fill=tk.X,
                                                                     expand=True)
        self._filter_var.trace_add('write', lambda *_a: self._fill_free())

    def _build_tree(self, page):
        """ 'Preview: tree' in place of the middle and right lists """
        frame = ttk.Frame(page)
        self.tree = ttk.Treeview(frame, columns=('group',), show='tree headings', height=LIST_ROWS + 2)
        self.tree.heading('#0', text=self._t('bbs_th_themes'))
        self.tree.heading('group', text=self._t('bbs_th_group'))
        self.tree.column('#0', width=260, stretch=True)
        self.tree.column('group', width=120, stretch=False)
        bar = ttk.Scrollbar(frame, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscrollcommand=bar.set)
        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        bar.pack(side=tk.LEFT, fill=tk.Y)
        self._tree_frame = frame

    # ------------------------------------------------------------------ show
    def _say(self, text: str, warn: bool = True):
        self._note.configure(text=(('⚠ ' if warn else '') + text) if text else '')

    def _theme_index(self) -> int:
        sel = self.themes_list.selection()
        return self.edit.index_of(sel[0]) if sel else -1

    def refresh(self, select: str = ''):
        """ all lists from the edit and the last preview; select: the theme to choose (else as it was) """
        keep = select or (self.themes_list.selection() or ('',))[0]
        self.themes_list.delete(*self.themes_list.get_children())
        for pos, tid, name, count, default in tm.theme_rows(self.preview, self.edit, self._opt):
            self.themes_list.insert('', tk.END, iid=tid, values=(pos, tid, name + (' (D)' if default else ''),
                                                                   count))
        ids = self.edit.ids()
        self._default_box.configure(values=ids)
        self._default_var.set(self.edit.default)
        if ids:
            choose = keep if keep in ids else ids[0]
            self.themes_list.selection_set(choose)
            self.themes_list.see(choose)
        self._theme_chosen()
        self._fill_free()
        if self._tree_var.get():
            self._fill_tree()

    def _theme_chosen(self):
        n = self._theme_index()
        theme = self.edit.themes[n] if n >= 0 else None
        self._id_var.set(theme['id'] if theme else '')
        self._name_var.set(theme['label'] if theme else '')
        self.entries_list.delete(*self.entries_list.get_children())
        if theme is None:
            return
        for entry, count, hits, lost in tm.entry_rows(self.preview, self.edit, n):
            text = hits
            if lost and not hits and count in ('', 0):
                text = self._t('bbs_th_in').format(', '.join(lost))
            self.entries_list.insert('', tk.END, iid=entry, values=(entry, count, text),
                                     tags=('lost',) if lost and count in ('', 0) else ())

    def _fill_free(self):
        rows = tm.free_rows(self.preview, self._filter_var.get())
        self.free_list.delete(*self.free_list.get_children())
        for rubric, count in rows:
            self.free_list.insert('', tk.END, iid=rubric, values=(rubric, count))
        total = len(tm.free_rows(self.preview))
        title = self._t('bbs_th_free').format(total)
        if self._off:
            title += ' – ' + self._t('bbs_th_off')
        self._free_title.configure(text=title)

    def _fill_tree(self):
        self.tree.delete(*self.tree.get_children())
        for n, (line, group, rubrics) in enumerate(tm.tree_rows(self.preview, self.edit, self._opt)):
            node = self.tree.insert('', tk.END, iid=f'theme:{n}', text=line, values=(group,), open=n < 3)
            for rubric in rubrics:
                self.tree.insert(node, tk.END, text=rubric, values=('',))

    def show_tree(self):
        """ the switch 'Preview: tree': the tree in place of the middle and right lists """
        if self._tree_var.get():
            for widget in (self._entries_box, self._arrows, self._free_box):
                widget.grid_remove()
            self._tree_frame.grid(row=0, column=1, columnspan=3, sticky='nsew')
            self._fill_tree()
        else:
            self._tree_frame.grid_remove()
            for widget in (self._entries_box, self._arrows, self._free_box):
                widget.grid()

    # ------------------------------------------------------------------ preview (facade)
    def ask_preview(self, now: bool = False):
        """ after a change: bbs.themes_preview of the unsaved value (after a short pause), older answers dropped """
        if self._after is not None:
            try:
                self.after_cancel(self._after)
            except tk.TclError:
                pass
            self._after = None
        if now:
            self._send_preview()
            return
        try:
            self._after = self.after(PREVIEW_DELAY_MS, self._send_preview)
        except tk.TclError:
            pass

    def _send_preview(self):
        self._after = None
        self._asked += 1
        asked, value = self._asked, self.edit.value()
        if self.edit.errors():                  # a value the core would refuse: lists without counts, the reason
            self._say(self._error_text(self.edit.errors()[0]))
            return
        req = self._link.request('bbs.themes_preview', themes=value)
        when_done(self, req, lambda res: self._preview_came(asked, value, res))

    def _preview_came(self, asked: int, value: dict, res):
        try:
            if asked != self._asked or not self.winfo_exists():
                return
        except tk.TclError:
            return
        kind, answer = res
        if kind != 'ok' and BBS_OFF in str(answer):
            self._off, answer = True, tm.offline_preview(value)
        elif kind != 'ok' or not isinstance(answer, dict):
            self._say(self._t('bbs_th_no_preview').format(answer or '-'))
            return
        else:
            self._off = False
        if not answer.get('ok'):
            errors = [wire_error(e) for e in answer.get('errors') or ()]
            self._say(self._error_text(errors[0]) if errors else '-')
            return
        self.preview = answer
        self._say('')
        self.refresh()

    @staticmethod
    def _fill(text: str, where) -> str:
        try:
            return text.format(where) if '{}' in text else text
        except (IndexError, KeyError, ValueError):
            return text

    def _error_text(self, error) -> str:
        """ an error (bl_themes, text key, 'where: value') of bbs_themes.norm / bbs.cfg_apply as a sentence; an
            error of another field (the rest of the config) as the settings window says it """
        field, key, where = (tuple(error) + ('', '', ''))[:3]
        if field != 'bl_themes':
            return error_line(error, self._lang)
        return self._fill(self._t(str(key)), where)

    # ------------------------------------------------------------------ editing
    def _changed(self, err: str = '', select: str = '', where: str = ''):
        """ after an edit: its refusal in the note line (where: the theme it names), else all lists again """
        if err:
            if not where:
                n = self._theme_index()
                where = self.edit.themes[n]['id'] if n >= 0 else ''
            self._say(self._fill(self._t(err), where))
            return
        self._say('')
        self.refresh(select)
        self.ask_preview()

    def new_theme(self):
        tid = tm.new_id(self.edit)
        self._changed(self.edit.add(tid), select=tid)
        self._id_entry.focus_set()
        self._id_entry.select_range(0, tk.END)

    def rename_theme(self):
        self._name_entry.focus_set()
        self._name_entry.select_range(0, tk.END)

    def take_fields(self):
        """ id and name of the chosen theme from the two fields (Return or leaving a field) """
        n = self._theme_index()
        if n < 0:
            return
        theme = self.edit.themes[n]
        new_id = self._id_var.get().strip().upper()
        label = self._name_var.get()
        if new_id == theme['id'] and label == theme['label']:
            return                      # nothing changed (leaving a field)
        if new_id != theme['id']:
            if self.edit.id_saved(n) and not messagebox.askyesno(self._t('bbs_th_title'), self._t('bbs_th_id_ask'),
                                                                 parent=self):
                self._id_var.set(theme['id'])
                return
            err = self.edit.set_id(n, new_id)
            if err:
                self._changed(err, where=new_id)
                return
        if label != theme['label']:
            err = self.edit.rename(n, label)
            if err:
                self._changed(err, where=self.edit.themes[n]['id'])
                return
        self._changed(select=self.edit.themes[n]['id'])

    def delete_theme(self):
        n = self._theme_index()
        self._changed(self.edit.delete(n) if n >= 0 else 'bbs_th_err_none')

    def move_theme(self, step: int):
        n = self._theme_index()
        if n < 0:
            return
        to = self.edit.move(n, step)
        if to != n:
            self._changed(select=self.edit.themes[to]['id'])

    def _default_chosen(self):
        self._changed(self.edit.set_default(self._default_var.get()))

    def add_pattern(self):
        n = self._theme_index()
        if n < 0:
            self._changed('bbs_th_err_none')
            return
        err = self.edit.add_entry(n, self._pattern_var.get())
        where = f"{self.edit.themes[n]['id']}: {self._pattern_var.get().strip()}" if err else ''
        if not err:
            self._pattern_var.set('')
        self._changed(err, select=self.edit.themes[n]['id'], where=where)

    def assign_selected(self, rubrics=None, to: int = -1):
        """ '<' / double click / a drag: rubrics without a theme (or given ones) into the chosen theme (or to) """
        n = to if to >= 0 else self._theme_index()
        rubrics = list(rubrics if rubrics is not None else self.free_list.selection())
        if n < 0:
            self._changed('bbs_th_err_none')
            return
        if rubrics:
            self._changed(self.edit.assign(n, rubrics), select=self.edit.themes[n]['id'])

    def unassign_selected(self, entries=None):
        """ '>' / Delete / double click: entries out of the chosen theme """
        n = self._theme_index()
        entries = list(entries if entries is not None else self.entries_list.selection())
        if n >= 0 and entries and self.edit.remove_entries(n, entries):
            self._changed(select=self.edit.themes[n]['id'])

    # ------------------------------------------------------------------ drag (between the lists)
    def _drag_source(self, tree):
        tree.bind('<ButtonPress-1>', lambda e, t=tree: self._drag_start(t, e), add='+')
        tree.bind('<B1-Motion>', lambda e: self._drag_move(e), add='+')
        tree.bind('<ButtonRelease-1>', lambda e: self._drag_drop(e), add='+')

    def _drag_start(self, tree, event):
        row = tree.identify_row(event.y)
        items = tuple(tree.selection()) if row in tree.selection() else ((row,) if row else ())
        self._drag = [tree, items, event.x_root, event.y_root, False]

    def _drag_move(self, event):
        if self._drag and not self._drag[4] and (abs(event.x_root - self._drag[2]) > 6 or
                                                 abs(event.y_root - self._drag[3]) > 6):
            self._drag[4] = True
            self._drag[0].configure(cursor='hand2')

    def _drag_drop(self, event):
        drag, self._drag = self._drag, None
        if not drag or not drag[4] or not drag[1]:
            return
        source, items = drag[0], drag[1]
        source.configure(cursor='')
        self.drop(source, items, self.winfo_containing(event.x_root, event.y_root), event.y_root)

    def drop(self, source, items, target, y_root: int = 0):
        """ a drag ended over target: on a theme (left) - to that theme; on the middle list - to the chosen theme;
            entries dropped on the right list leave their theme """
        if target is self.themes_list and source is self.free_list:
            row = self.themes_list.identify_row(y_root - self.themes_list.winfo_rooty())
            if row:
                self.assign_selected(items, to=self.edit.index_of(row))
        elif target is self.entries_list and source is self.free_list:
            self.assign_selected(items)
        elif target is self.free_list and source is self.entries_list:
            self.unassign_selected(items)

    # ------------------------------------------------------------------ bottom bar
    def load_factory(self):
        if self.edit.themes and not messagebox.askyesno(self._t('bbs_th_title'), self._t('bbs_th_factory_ask'),
                                                        parent=self):
            return
        self.edit.load(tm.factory())
        self._changed()

    def import_file(self, path: str = ''):
        """ THEMES.SYS of an FBB box: read on THIS computer, parsed by the core (bbs.themes_parse), shown with its
            hints - saved only with Apply """
        path = path or filedialog.askopenfilename(parent=self, title=self._t('bbs_th_import'))
        if not path:
            return
        try:
            with open(path, 'rb') as f:
                raw = f.read(FILE_MAX + 1)
        except OSError as ex:
            self._say(str(ex))
            return
        if len(raw) > FILE_MAX:
            self._say(self._t('bbs_th_import_big'))
            return
        try:
            text = raw.decode('utf-8')
        except UnicodeDecodeError:
            text = raw.decode('latin-1')
        req = self._link.request('bbs.themes_parse', text=text)
        when_done(self, req, self._imported)

    def _imported(self, res):
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        kind, answer = res
        if kind != 'ok' or not isinstance(answer, dict):
            self._say(str(answer or '-'))
            return
        hints = [str(h) for h in answer.get('hints') or ()]
        if not answer.get('ok'):
            self._say('\n'.join([self._fill(self._t(str(answer.get('error') or 'bbs_err_themes_form')), '')] +
                                 hints))
            return
        self.edit.load(answer.get('value') or {})
        self._changed()
        self._say('\n'.join([self._t('bbs_th_import_done').format(int(answer.get('lines') or 0))] + hints),
                  warn=bool(hints))

    def apply(self):
        """ the themes into the BBS config: bbs.cfg_apply (the one save path, offline too), close on success """
        if self._busy:
            return
        self.take_fields()
        errors = self.edit.errors()
        if errors:
            self._say(self._error_text(errors[0]))
            return
        cfg = copy.deepcopy(self._base_cfg() if callable(self._base_cfg) else {}) or {}
        value = self.edit.value()
        cfg['bl_themes'] = value
        self._busy = True
        self._apply_b.state(['disabled'])
        when_done(self, self._link.request('bbs.cfg_apply', cfg=cfg), lambda res: self._applied(value, res))

    def _applied(self, value, res):
        self._busy = False
        try:
            if not self.winfo_exists():
                return
            self._apply_b.state(['!disabled'])
        except tk.TclError:
            return
        kind, answer = res
        if kind != 'ok' or not isinstance(answer, dict):
            self._say(str(answer or '-'))
            return
        if not answer.get('ok'):
            errors = [wire_error(e) for e in answer.get('errors') or ()]
            self._say(self._error_text(errors[0]) if errors else '-')
            return
        self.edit.mark_saved()
        try:
            self._on_saved(value)
        except Exception as ex:     # noqa: BLE001 - the settings window is gone: the core has it saved anyway
            logger.warning(f'BBS themes: settings window not updated: {ex!r}')
        self.destroy()

    def destroy(self):
        """ the waiting preview ask goes with the dialog (no Tcl 'invalid command name' after it) """
        if self._after is not None:
            try:
                self.after_cancel(self._after)
            except tk.TclError:
                pass
            self._after = None
        tk.Toplevel.destroy(self)

    def cancel(self):
        if self.edit.changed() and not messagebox.askyesno(self._t('bbs_th_title'), self._t('bbs_th_discard'),
                                                           parent=self):
            return
        self.destroy()
