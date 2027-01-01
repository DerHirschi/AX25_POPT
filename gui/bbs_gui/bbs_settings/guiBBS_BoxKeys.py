"""
The dialog 'Exchange / reroute ...' of the BBS settings (KOORDINATION>BBS-262 b): the box keys of
bbs/bbs_cfg_compat.NEW_KEYS that had no place in the GUI, in three groups - WP server, reroute (automatic reroute,
no-route reroute and block days), NETX for all partners (change update, quiet time, IP links, the automatic mode
of bbs_netx.md 3.6 as a list: off / suggest / apply with limits - the last asks first, 3.6.2 - and the button
'Automatic changes ...' of stage 2, guiBBS_AutoChanges). Opened by a button of
a tab (no new tab, the main frame never scrolls); the help of each field is its tooltip.

wp_server and netx_tell_ip_links share data of the station: a warning line under each (every change is audited,
bbs_share_audit - no step-up, user 29.12.). OK writes into the config of the settings window (the window saves it
over bbs.cfg_apply); K1: only a change is written. A number out of range keeps the window open with the error
line. Cancel / Escape drops the change. Model: box_keys_model (pure).
"""
import tkinter as tk
from tkinter import messagebox, ttk

from bbs.bbs_share_const import SHARING      # constants only (KOORDINATION>BBS-278, runtime_import)
from gui.bbs_gui.bbs_settings import box_keys_model as bm
from gui.bbs_gui.bbs_settings import k1_form
from gui.gui_classes.text_colors import hint_fg
from gui.gui_classes.guiCL_tooltip import attach_texts

WRAP = 760                              # R83: wider, fewer lines (fit at 1280x720 with the note)


class BBSBoxKeysDialog(tk.Toplevel):
    def __init__(self, tab, cfg: dict, tr, on_close=None, link=None):
        """ tab: the opening tab; cfg: the window's config copy (written by OK); tr: text getter; link: the
            BbsLink of the window (the list of 'Automatic changes ...') """
        tk.Toplevel.__init__(self, tab)
        self._cfg = cfg if isinstance(cfg, dict) else {}
        self._link = link
        self._auto_win = None
        self._tr = tr
        self._on_close = on_close
        self._tips = []
        self.title(tr('bbs_bk_title'))
        self.transient(tab.winfo_toplevel())
        self.protocol('WM_DELETE_WINDOW', self.close)
        self._vars = {}
        self._widgets = {}
        self._choices = {}
        self._last = {}                 # the choice shown before a pick (No of a question goes back)
        self._note = tk.StringVar(self, value='')
        self._build(bm.form_from_cfg(self._cfg))
        self.bind('<Escape>', lambda _e: self.close())

    def _build(self, form):
        page = ttk.Frame(self, padding=8)
        page.pack(fill=tk.BOTH, expand=True)
        page.columnconfigure(0, weight=1)
        for row, (group_key, keys) in enumerate(bm.GROUPS):
            group = ttk.LabelFrame(page, text=self._tr(group_key), padding=6)
            group.grid(row=row, column=0, sticky='we', pady=(0 if row == 0 else 6, 0))
            group.columnconfigure(0, weight=1)
            for line, key in enumerate(keys):
                self._field(group, key, form[key], 2 * line)
                if key in SHARING:              # the warning of the sharing switches (KOORDINATION>BBS-263)
                    ttk.Label(group, text=self._tr('bbs_share_warn'), foreground=hint_fg(group),
                              wraplength=WRAP - 20, justify=tk.LEFT) \
                        .grid(row=2 * line + 1, column=0, columnspan=2, sticky='w', padx=(20, 0))
        note = ttk.Label(page, textvariable=self._note, wraplength=WRAP, justify=tk.LEFT)
        note.grid(row=len(bm.GROUPS), column=0, sticky='w', pady=(6, 0))
        note.grid_remove()                      # only an error needs the line (fit at 1280x720)
        self._note.trace_add('write', lambda *_a: note.grid() if self._note.get() else note.grid_remove())
        btns = ttk.Frame(page)
        btns.grid(row=len(bm.GROUPS) + 1, column=0, sticky='e', pady=(8, 0))
        ttk.Button(btns, text=self._tr('OK'), command=self.ok).pack(side=tk.LEFT)
        ttk.Button(btns, text=self._tr('cancel'), command=self.close).pack(side=tk.LEFT, padx=(8, 0))

    def _field(self, group, key, value, line):
        if key in bm.CHOICES:                   # R83 A6: route_auto, a readonly list of texts
            texts = [self._tr(k) for k in bm.CHOICES[key]]
            self._choices[key] = texts
            var = tk.StringVar(self, value=texts[bm.choice_index(key, value)])
            label = ttk.Label(group, text=self._tr(bm.label_key(key)) + ':', wraplength=WRAP - 160, justify=tk.LEFT)
            label.grid(row=line, column=0, sticky='w', pady=2)
            cell = ttk.Frame(group)             # the list and, for route_auto, its button in one line (fit)
            cell.grid(row=line, column=1, sticky='e', padx=(6, 0), pady=2)
            widget = ttk.Combobox(cell, textvariable=var, values=texts, state='readonly',
                                  width=max(len(t) for t in texts) + 2)
            widget.pack(side=tk.LEFT)
            widget.bind('<<ComboboxSelected>>', lambda _e, k=key, v=value: self._chosen(k, v))
            self._last[key] = var.get()
            self._tips.append(attach_texts(label, self._tr(bm.tip_key(key))))
            if key == 'route_auto':             # 3.6.2: the list of stage 2, beside the choice
                btn = ttk.Button(cell, text=self._tr('bbs_bk_auto_btn'), command=self.open_auto_changes)
                btn.pack(side=tk.LEFT, padx=(6, 0))
                self._tips.append(attach_texts(btn, self._tr('bbs_bk_tip_auto_btn')))
        elif k1_form.is_number(key):
            low, high = k1_form.bounds(key)
            var = tk.StringVar(self, value=str(value))
            label = ttk.Label(group, text=self._tr(bm.label_key(key)) + ':', wraplength=WRAP - 90, justify=tk.LEFT)
            label.grid(row=line, column=0, sticky='w', pady=2)
            widget = ttk.Spinbox(group, from_=low, to=high, increment=1, width=5, textvariable=var)
            widget.grid(row=line, column=1, sticky='e', padx=(6, 0), pady=2)
            self._tips.append(attach_texts(label, self._tr(bm.tip_key(key))))
        else:
            var = tk.BooleanVar(self, value=value is True)
            widget = ttk.Checkbutton(group, text=self._tr(bm.label_key(key)), variable=var)
            widget.grid(row=line, column=0, columnspan=2, sticky='w', pady=2)
        self._tips.append(attach_texts(widget, self._tr(bm.tip_key(key))))
        self._vars[key] = var
        self._widgets[key] = widget

    def _chosen(self, key, stored) -> bool:
        """ a choice with a question (ASK_FIRST): asked when it is picked, not when it was stored so; No goes back """
        var = self._vars[key]
        index = self._value(key, var)
        ask = bm.ASK_FIRST.get((key, index))
        if ask and stored != index and var.get() != self._last.get(key):
            if not messagebox.askyesno(self._tr('bbs_bk_title'), self._tr(ask), parent=self):
                var.set(self._last.get(key, self._choices[key][0]))
                return False
        self._last[key] = var.get()
        return True

    def open_auto_changes(self):
        if self._auto_win is not None:
            self._auto_win.lift()
            return self._auto_win
        from gui.bbs_gui.bbs_settings.guiBBS_AutoChanges import BBSAutoChangesDialog
        self._auto_win = BBSAutoChangesDialog(self, self._link, self._tr, on_close=self._auto_closed)
        return self._auto_win

    def _auto_closed(self):
        self._auto_win = None

    def _value(self, key, var):
        if key in self._choices:
            texts = self._choices[key]
            return texts.index(var.get()) if var.get() in texts else 0
        return bool(var.get()) if isinstance(var, tk.BooleanVar) else var.get()

    def form_now(self) -> dict:
        return bm.form_from_widgets({key: self._value(key, var) for key, var in self._vars.items()})

    def ok(self) -> bool:
        form = self.form_now()
        errors = bm.check_form(form)
        if errors:
            key, text_key, value = errors[0]
            low, high = k1_form.bounds(key)
            self._note.set(f'{self._tr(bm.label_key(key))}: {self._tr(text_key)} ({value or "-"}; {low}-{high})')
            self._widgets[key].focus_set()
            return False
        bm.apply_form(self._cfg, form)
        self.close()
        return True

    def close(self):
        if self._auto_win is not None:
            self._auto_win.close()
        if callable(self._on_close):
            self._on_close()
        self.destroy()
