"""
PRIO 86 M5 (KOORDINATION>GUI-170): the dialog 'Signatures...' of the message center, opened from the center and
from the compose window. List of the signatures (name, first line of the text, at most SIG_MAX), below it the
editor (name, text) with new / change / delete; the default per own call and type (PN/BL), '*' for all other
calls, '(none)' = no signature - one line (call chooser, PN, BL), so any number of own calls never needs a scroll;
the quote of a reply (on, leave out older quotes, lines at most).
Rules and limits: cfg/pms_compose_cfg (normalize_*) through gui/msgcenter/signature_model - nothing checked twice.
Save: both areas in one cfg.set_many (ui_access.cfg_areas_set, the facade of DEV-Core / DEV-Config) with the
versions read on opening; the GUI never writes the core config itself. No window scroll: the list scrolls in itself.
"""
import tkinter as tk
from tkinter import ttk

import cfg.pms_compose_cfg as pcc            # pure (IMPORT_PURE, R62)
from gui.guiMain.ui_access import cfg_area_version, cfg_areas_set
from gui.gui_classes.guiCL_tooltip import HelpButton, Tooltip
from gui.guiToplevelBase import PoPTToplevel
from gui.msgcenter import signature_model as sm

WIN_SIZE = (720, 540)
MIN_SIZE = (680, 460)              # GUI-176: the quote line in FR needs ~660 px with the DejaVu fonts of vps
FIRST_LINE_MAX = 80
HELP_TOPIC = 'signatures'


def help_text(lang, topic: str = HELP_TOPIC) -> str:
    """ the help page (data/help/<lang>/topics/<topic>.txt, missing language: en), '' without; also the
        attachment windows (topic 'attachments', PRIO 88 stage 5) """
    try:
        from cli.cli_help.help_store import HELP_STORE
        page = HELP_STORE.get_topic(topic, lang)
    except (ImportError, OSError):
        return ''
    if page is None:
        return ''
    # the file is wrapped at 79 columns for the console: here a line goes on in the next unless a sentence ends
    out = ''
    for line in page.main.body:
        line = line.strip()
        if line:
            out += line + ('\n' if line.endswith(('.', ':')) else ' ')
    return out.strip()


def own_station_calls(owner=None) -> list:
    """ the own calls of the stations (as the compose window offers them in 'from'), over the config mirror
        (R65 S2) """
    try:
        from cfg.constant import CLI_TYP_SYSOP
        from gui.guiMain.ui_access import mirror_of
        return list(mirror_of(owner).get_stat_CFGs_by_typ(CLI_TYP_SYSOP).keys())
    except (ImportError, AttributeError, KeyError, TypeError):
        return []


class SignatureWin(PoPTToplevel):
    def __init__(self, root_win, own_calls=(), on_saved=None):
        super().__init__(root_win, size=WIN_SIZE, offset=(70, 70), manager_attr='signature_win')
        self.title(self._getTabStr('mc_sig_title'))
        self.minsize(*MIN_SIZE)
        self._on_saved = on_saved           # callback() after a save went through (compose window: new menu)
        from gui.msgcenter.center_win import quote_cfg, signature_cfg
        self._bases = {pcc.SIG_KEY: cfg_area_version(root_win, pcc.SIG_KEY),
                       pcc.QUOTE_KEY: cfg_area_version(root_win, pcc.QUOTE_KEY)}
        self._sig = sm.norm(signature_cfg(root_win))
        quote = quote_cfg(root_win)
        self._own_calls = [c for c in list(own_calls or ()) + own_station_calls(root_win) if c]
        self._none = self._getTabStr('mc_sig_none')
        self._all = self._getTabStr('mc_sig_all')
        self._quote_on = tk.BooleanVar(self, quote['on'])
        self._cut_old = tk.BooleanVar(self, quote['cut_old'])
        self._max_lines = tk.StringVar(self, str(quote['max_lines']))
        self._busy = False
        self._build()
        self._show_list()
        self._show_defaults()

    # ------------------------------------------------------------------ build
    def _build(self):
        page = ttk.Frame(self, padding=(6, 4))
        page.pack(fill=tk.BOTH, expand=True)
        # bottom up: buttons, quote, defaults, editor - the list takes what is left
        foot = ttk.Frame(page)
        foot.pack(side=tk.BOTTOM, fill=tk.X, pady=(6, 0))
        ttk.Button(foot, text=self._getTabStr('close'), command=self.destroy_win).pack(side=tk.RIGHT)
        self._save_btn = ttk.Button(foot, text=self._getTabStr('save'), command=self.save)
        self._save_btn.pack(side=tk.RIGHT, padx=(0, 4))
        from cfg.popt_config import POPT_CFG
        HelpButton(foot, help_text(POPT_CFG.get_guiCFG_language()),
                   title=self._getTabStr('mc_sig_title')).pack(side=tk.LEFT, padx=(0, 6))
        self._state = ttk.Label(foot, anchor='w', width=1)
        self._state.pack(side=tk.LEFT, fill=tk.X, expand=True)

        quote = ttk.LabelFrame(page, text=self._getTabStr('mc_sig_quote'), padding=(6, 2))
        quote.pack(side=tk.BOTTOM, fill=tk.X, pady=(6, 0))
        ttk.Checkbutton(quote, text=self._getTabStr('mc_sig_quote_on'),
                        variable=self._quote_on).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Checkbutton(quote, text=self._getTabStr('mc_sig_cut_old'),
                        variable=self._cut_old).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Label(quote, text=self._getTabStr('mc_sig_max_lines')).pack(side=tk.LEFT)
        ttk.Spinbox(quote, textvariable=self._max_lines, from_=pcc.QUOTE_LINES_MIN, to=pcc.QUOTE_LINES_MAX,
                    width=5).pack(side=tk.LEFT, padx=(4, 0))

        dflt = ttk.LabelFrame(page, text=self._getTabStr('mc_sig_defaults'), padding=(6, 2))
        dflt.pack(side=tk.BOTTOM, fill=tk.X, pady=(6, 0))
        ttk.Label(dflt, text=self._getTabStr('mc_sig_call')).pack(side=tk.LEFT)
        self._call_var = tk.StringVar(self, self._all)
        # fit: small widths that grow with the window (the names may be 30 characters, the list shows them all)
        self._call_box = ttk.Combobox(dflt, textvariable=self._call_var, state='readonly', width=10)
        self._call_box.pack(side=tk.LEFT, padx=(4, 8), fill=tk.X, expand=True)
        self._call_box.bind('<<ComboboxSelected>>', lambda _e: self._show_defaults())
        self._type_vars, self._type_boxes = {}, {}
        for typ in pcc.SIG_TYPES:
            ttk.Label(dflt, text=typ).pack(side=tk.LEFT)
            var = tk.StringVar(self, self._none)
            box = ttk.Combobox(dflt, textvariable=var, state='readonly', width=8)
            box.pack(side=tk.LEFT, padx=(4, 8), fill=tk.X, expand=True)
            box.bind('<<ComboboxSelected>>', lambda _e, t=typ: self._default_chosen(t))
            self._type_vars[typ], self._type_boxes[typ] = var, box
        self._tip = Tooltip(dflt, self._getTabStr('mc_sig_tip_defaults'))

        edit = ttk.Frame(page)
        edit.pack(side=tk.BOTTOM, fill=tk.X, pady=(6, 0))
        ttk.Label(edit, text=self._getTabStr('mc_sig_name')).grid(row=0, column=0, sticky='w', padx=(0, 4))
        self._name_var = tk.StringVar(self)
        ttk.Entry(edit, textvariable=self._name_var, width=20).grid(row=0, column=1, sticky='w')
        ttk.Label(edit, text=self._getTabStr('mc_sig_text')).grid(row=1, column=0, sticky='nw', padx=(0, 4),
                                                                  pady=(4, 0))
        self._text = tk.Text(edit, height=4, width=40, wrap=tk.NONE, undo=True)
        self._text.grid(row=1, column=1, columnspan=2, sticky='we', pady=(4, 0))
        edit.columnconfigure(2, weight=1)
        btns = ttk.Frame(edit)
        btns.grid(row=2, column=1, columnspan=2, sticky='w', pady=(4, 0))
        self._btn = {}
        for key, cmd in (('new', self._add), ('mc_sig_change', self._change), ('delete', self._delete)):
            self._btn[key] = ttk.Button(btns, text=self._getTabStr(key), command=cmd)
            self._btn[key].pack(side=tk.LEFT, padx=(0, 4))

        box = ttk.Frame(page)
        box.pack(fill=tk.BOTH, expand=True)
        self._tree = ttk.Treeview(box, columns=('name', 'text'), show='headings', selectmode='browse', height=5)
        self._tree.heading('name', text=self._getTabStr('mc_sig_name'))
        self._tree.heading('text', text=self._getTabStr('mc_sig_text'))
        self._tree.column('name', width=160, stretch=False, minwidth=40)
        self._tree.column('text', width=300, stretch=True, minwidth=40)
        sb = ttk.Scrollbar(box, orient=tk.VERTICAL, command=self._tree.yview)
        self._tree.configure(yscrollcommand=sb.set)
        sb.pack(side=tk.RIGHT, fill=tk.Y)
        self._tree.pack(fill=tk.BOTH, expand=True)
        self._tree.bind('<<TreeviewSelect>>', self._selected)

    # ------------------------------------------------------------------ list / editor
    def _show_list(self, keep: str = ''):
        self._tree.delete(*self._tree.get_children())
        for i, sig in enumerate(self._sig['sigs']):
            first = (sig['text'].split('\n') or [''])[0][:FIRST_LINE_MAX]
            self._tree.insert('', 'end', iid=str(i), values=(sig['name'], first))
        for iid in self._tree.get_children():
            if keep and self._tree.set(iid, 'name') == keep:
                self._tree.selection_set(iid)
                self._tree.see(iid)
        self._update_buttons()

    def selected_name(self) -> str:
        sel = self._tree.selection()
        return self._tree.set(sel[0], 'name') if sel else ''

    def _selected(self, _event=None):
        name = self.selected_name()
        if name:
            self._name_var.set(name)
            self._text.delete('1.0', tk.END)
            self._text.insert('1.0', sm.text_of(self._sig, name))
        self._update_buttons()

    def _update_buttons(self):
        chosen = tk.NORMAL if self.selected_name() else tk.DISABLED
        self._btn['mc_sig_change'].configure(state=chosen)
        self._btn['delete'].configure(state=chosen)
        self._btn['new'].configure(state=tk.NORMAL if len(self._sig['sigs']) < pcc.SIG_MAX else tk.DISABLED)

    def _form(self) -> tuple:
        return self._name_var.get(), self._text.get('1.0', 'end-1c')

    def _refused(self, why: str):
        text = self._getTabStr(why)
        self._say(text.format(pcc.SIG_MAX) if '{}' in text else text)

    def _add(self):
        name, text = self._form()
        new, why = sm.add(self._sig, name, text)
        if why:
            return self._refused(why)
        self._sig = new
        self._show_list(keep=new['sigs'][-1]['name'])
        self._show_defaults()
        self._say('')

    def _change(self):
        name, text = self._form()
        new, why = sm.change(self._sig, self.selected_name(), name, text)
        if why:
            return self._refused(why)
        self._sig = new
        self._show_list(keep=name.strip()[:pcc.SIG_NAME_MAX])
        self._show_defaults()
        self._say('')

    def _delete(self):
        self._sig = sm.delete(self._sig, self.selected_name())
        self._name_var.set('')
        self._text.delete('1.0', tk.END)
        self._show_list()
        self._show_defaults()
        self._say('')

    # ------------------------------------------------------------------ defaults per call / type
    def _call_rows(self) -> dict:
        """ shown text -> call of the config ('*' shown as '* (all others)') """
        return {(self._all if call == pcc.ALL_CALLS else call): call for call in sm.rows(self._sig, self._own_calls)}

    def chosen_call(self) -> str:
        return self._call_rows().get(self._call_var.get(), pcc.ALL_CALLS)

    def _show_defaults(self):
        rows = self._call_rows()
        self._call_box.configure(values=list(rows))
        if self._call_var.get() not in rows:
            self._call_var.set(self._all)
        names = [self._none] + sm.names(self._sig)
        for typ in pcc.SIG_TYPES:
            self._type_boxes[typ].configure(values=names)
            self._type_vars[typ].set(sm.default_name(self._sig, self.chosen_call(), typ) or self._none)

    def _default_chosen(self, typ: str):
        shown = self._type_vars[typ].get()
        self._sig = sm.set_default(self._sig, self.chosen_call(), typ, '' if shown == self._none else shown)
        self._show_defaults()

    # ------------------------------------------------------------------ save
    def quote_value(self) -> dict:
        try:
            lines = int(self._max_lines.get())
        except ValueError:
            lines = None                    # normalize gives the factory value
        return pcc.normalize_pms_quote_cfg({'on': bool(self._quote_on.get()), 'cut_old': bool(self._cut_old.get()),
                                            'max_lines': lines})

    def save(self):
        if self._busy:
            return
        quote = self.quote_value()
        self._max_lines.set(str(quote['max_lines']))
        self._busy = True
        self._save_btn.configure(state=tk.DISABLED)
        cfg_areas_set(self._root_win, {pcc.SIG_KEY: sm.norm(self._sig), pcc.QUOTE_KEY: quote}, self._saved,
                      bases=self._bases)

    def _saved(self, ok: bool, error: str = ''):
        self._busy = False
        try:
            self._save_btn.configure(state=tk.NORMAL)
        except tk.TclError:
            return                          # closed meanwhile
        if not ok:
            stale = str(error or '').startswith('StaleVersion')
            self._say(self._getTabStr('mc_sig_stale' if stale else 'mc_sig_failed'))
            return
        self._bases = {area: cfg_area_version(self._root_win, area) for area in self._bases}
        self._say(self._getTabStr('mc_sig_saved'))
        if callable(self._on_saved):
            self._on_saved()

    def _say(self, text: str):
        self._state.configure(text=text)
