"""
Tab Externe Programme (P-11): Programme, die PoPT auf der Gegenstation startet und überwacht
(z. B. Dire Wolf). Nur der Zustand sowie Starten, Stoppen und Neu starten nach Namen; jede Aktion
wird durch Eintippen des Rufzeichens bestätigt. Pfade, Argumente und Einstellungen sind aus der Ferne
weder sichtbar noch änderbar (Server: prpAdminMod_system, extproc_*).

Die Aktion läuft auf der Station im Hintergrund; die Antwort heißt nur "angestoßen". Das Ergebnis
zeigt das nächste Aktualisieren (kein automatischer Abruf: Sendezeit).
"""
import tkinter as tk
from tkinter import ttk

from .common import TabBase, confirm_by_call, wrap_to_width
from .theme import tr, fmt_duration
from . import row_menu as rmenu

CK_EXTPROC = ('extproc',)

SUB_OP_LIST = 'SYS_INFO'            # op extproc_list
SUB_OP_CTL  = 'RESTART_POPT'        # op extproc_start / extproc_stop / extproc_restart

# op, Knopf-Key, Folge-Key, Knopf-Stil
ACTIONS = (
    ('extproc_start',   'prpa_ext_start',   'prpa_ext_start_txt',   'TButton'),
    ('extproc_stop',    'prpa_ext_stop',    'prpa_ext_stop_txt',    'PRPDanger.TButton'),
    ('extproc_restart', 'prpa_ext_restart', 'prpa_ext_restart_txt', 'PRPDanger.TButton'),
)

STATES = ('stopped', 'starting', 'running', 'stopping', 'exited', 'crashed', 'given_up', 'foreign', 'failed')
RUNNING = ('starting', 'running')

# Antwort-Gründe des Servers -> Text
REASONS = {
    'unknown':        'prpa_ext_r_unknown',
    'busy':           'prpa_ext_r_busy',
    'unavailable':    'prpa_ext_r_unavailable',
    'failed':         'prpa_ext_r_failed',
}

COLUMNS = (
    # Spalte,     Key,                 Breite, Ausrichtung
    ('state',    'prpa_ext_col_state',    110, 'w'),
    ('pid',      'prpa_ext_col_pid',       70, 'e'),
    ('uptime',   'prpa_ext_col_uptime',    90, 'e'),
    ('restarts', 'prpa_ext_col_restarts',  80, 'e'),
    ('ready',    'prpa_ext_col_ready',     70, 'center'),
)


def allowed_actions(st) -> set:
    """ Welche Knöpfe für diesen Eintrag Sinn ergeben (der Server prüft selbst noch einmal) """
    if not st or st.get('busy'):
        return set()
    state = st.get('state')
    if state in ('stopping', 'foreign'):
        # fremde Instanz: beenden nur vor Ort ("Alte Instanz beenden" gibt es fern nicht)
        return set()
    out = {'extproc_restart'}
    if state in RUNNING or st.get('next_restart_in') is not None:
        out.add('extproc_stop')
    if state not in RUNNING:
        out.add('extproc_start')
    return out


def state_text(st) -> str:
    state = str(st.get('state') or '')
    text = tr(f'prpa_ext_st_{state}') if state in STATES else (state or '–')
    if st.get('busy'):
        text += ' …'
    return text


def detail_text(st) -> str:
    """ Zweite Zeile zum gewählten Programm: Fehler/Hinweis, nächster Neustart, Rest-Instanz """
    if not st:
        return ''
    parts = []
    if st.get('busy'):
        parts.append(tr('prpa_ext_busy'))
    if st.get('next_restart_in') is not None:
        parts.append(tr('prpa_ext_next_restart').format(fmt_duration(st['next_restart_in'])))
    if st.get('leftover_pid'):
        parts.append(tr('prpa_ext_leftover').format(st['leftover_pid']))
    if st.get('last_error'):
        parts.append(tr('prpa_ext_error').format(st['last_error']))
    elif st.get('note'):
        parts.append(str(st['note']))
    if st.get('last_rc') is not None and st.get('state') not in RUNNING:
        parts.append(tr('prpa_ext_rc').format(st['last_rc']))
    return '\n'.join(parts)


def reason_text(reason) -> str:
    reason = str(reason or '')
    if reason in REASONS:
        return tr(REASONS[reason])
    if 'not allowed' in reason:
        # ältere PoPT-Version: kennt die op-Namen noch nicht
        return tr('prpa_ext_r_old')
    return reason


class ExtProcTab(TabBase):
    def __init__(self, master, win):
        super().__init__(master, win)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(3, weight=1)
        self._rows = {}             # iid -> status dict
        self._sel_name = None

        head = ttk.Frame(self)
        head.grid(row=0, column=0, sticky='ew')
        head.columnconfigure(0, weight=1)
        ttk.Label(head, text=tr('prpa_ext_title'), style='PRPTitle.TLabel').grid(row=0, column=0, sticky='w')
        self._load_btn = ttk.Button(head, text=tr('prpa_load'), command=self._load)
        self._load_btn.grid(row=0, column=1, sticky='e')
        self._age = ttk.Label(self, style='PRPQuiet.TLabel')
        self._age.grid(row=1, column=0, sticky='w', pady=(2, 2))
        intro = ttk.Label(self, text=tr('prpa_ext_intro'), style='PRPQuiet.TLabel', justify='left')
        intro.grid(row=2, column=0, sticky='ew', pady=(0, 8))
        wrap_to_width(intro)

        # == Liste
        list_f = ttk.Frame(self)
        list_f.grid(row=3, column=0, sticky='nsew')
        list_f.columnconfigure(0, weight=1)
        list_f.rowconfigure(0, weight=1)
        self._tree = ttk.Treeview(list_f, columns=[c[0] for c in COLUMNS], show='tree headings',
                                  selectmode='browse', height=6)
        self._tree.heading('#0', text=tr('prpa_ext_col_name'), anchor='w')
        self._tree.column('#0', width=180, stretch=True)
        for col, key, width, anchor in COLUMNS:
            self._tree.heading(col, text=tr(key), anchor=anchor)
            self._tree.column(col, width=width, anchor=anchor, stretch=False)
        self._tree.grid(row=0, column=0, sticky='nsew')
        sb = ttk.Scrollbar(list_f, orient=tk.VERTICAL, command=self._tree.yview)
        sb.grid(row=0, column=1, sticky='ns')
        self._tree.configure(yscrollcommand=sb.set)
        self._tree.bind('<<TreeviewSelect>>', lambda e: self._on_select())
        rmenu.attach(self._tree, [rmenu.show_entry(self._tree, 'prpa_rm_show_program'), rmenu.name_entry(self._tree)])
        self._note = ttk.Label(list_f, style='PRPQuiet.TLabel', justify='left')
        self._note.grid(row=1, column=0, columnspan=2, sticky='ew', pady=(4, 0))
        wrap_to_width(self._note)

        # == Gewähltes Programm
        det = ttk.Frame(self)
        det.grid(row=4, column=0, sticky='ew', pady=(10, 0))
        det.columnconfigure(0, weight=1)
        self._detail = ttk.Label(det, justify='left')
        self._detail.grid(row=0, column=0, sticky='ew')
        wrap_to_width(self._detail)
        btns = ttk.Frame(det)
        btns.grid(row=1, column=0, sticky='w', pady=(8, 0))
        self._buttons = {}
        for op, title_k, txt_k, style in ACTIONS:
            btn = ttk.Button(btns, text=tr(title_k), style=style, state='disabled',
                             command=lambda o=op, t=title_k, c=txt_k: self._run_action(o, t, c))
            btn.pack(side=tk.LEFT, padx=(0, 8))
            self._buttons[op] = btn
        self._update_buttons()

    # ------------------------------------------------------------------
    def on_station(self):
        self._sel_name = None
        self._show([], None)
        if self.client is None:
            return
        entry = self.client.cached(CK_EXTPROC)
        if entry:
            self._show_result(entry['value'])

    def tick(self, now):
        if self.client is None:
            return
        self._age.configure(text=self.age_text(CK_EXTPROC))
        cost = self.cost_text(CK_EXTPROC)
        self._load_btn.configure(text=f"{tr('prpa_refresh')}  {cost}" if cost else tr('prpa_load'))

    # ------------------------------------------------------------------
    def _load(self):
        self.request(SUB_OP_LIST, {'op': 'extproc_list'}, label=tr('prpa_ext_job_list'), cache_key=CK_EXTPROC,
                     on_done=self._on_list)

    def _on_list(self, job):
        if job.ok:
            self._show_result(job.result)
            return
        reason = job.error or (job.result or {}).get('reason', '')
        if not job.nack and 'not allowed' in str(reason):
            self._show([], tr('prpa_ext_r_old'))
        self.win.report_error(job)

    def _show_result(self, result):
        result = result if isinstance(result, dict) else {}
        stats = [st for st in (result.get('extproc') or []) if isinstance(st, dict) and st.get('name')]
        if not result.get('available', True):
            note = tr('prpa_ext_none_mgr')
        elif not stats:
            note = tr('prpa_ext_none')
        else:
            note = None
        self._show(stats, note)

    def _show(self, stats, note):
        self._tree.delete(*self._tree.get_children(''))
        self._rows = {}
        select = None
        for i, st in enumerate(stats):
            iid = f'p{i}'
            self._rows[iid] = st
            uptime = st.get('uptime') if st.get('state') in RUNNING else None
            pid = st.get('pid')
            self._tree.insert('', tk.END, iid=iid, text=str(st.get('name')), values=(
                state_text(st),
                pid if pid else '–',
                fmt_duration(uptime) if uptime else '–',
                int(st.get('restarts') or 0),
                tr('prpa_yes') if st.get('ready') else tr('prpa_no'),
            ))
            if st.get('name') == self._sel_name:
                select = iid
        if select is None and len(stats) == 1:
            select = 'p0'
        if select is not None:
            self._tree.selection_set(select)
        self._note.configure(text=note or '')
        self._on_select()

    def _selected(self):
        sel = self._tree.selection()
        return self._rows.get(sel[0]) if sel else None

    def _on_select(self):
        st = self._selected()
        if st is not None:
            self._sel_name = st.get('name')
        self._detail.configure(text=detail_text(st))
        self._update_buttons()

    def _update_buttons(self):
        ok = allowed_actions(self._selected())
        for op, btn in self._buttons.items():
            btn.configure(state='normal' if op in ok else 'disabled')

    # ------------------------------------------------------------------
    def _run_action(self, op, title_k, txt_k):
        st = self._selected()
        if self.prp is None or st is None or op not in allowed_actions(st):
            return
        name = str(st.get('name'))
        title = f'{tr(title_k)}: {name}'
        if not confirm_by_call(self, self.fonts, self.call, title, tr(txt_k).format(name)):
            return
        self.request(SUB_OP_CTL, {'op': op, 'name': name}, label=f'{title} ({self.call})',
                     on_done=self._on_action)

    def _on_action(self, job):
        res = job.result or {}
        if job.ok:
            name = res.get('name') or job.args.get('name')
            self._mark_busy(name)
            self.win.set_status(tr('prpa_ext_sent').format(job.label), 'ready')
            return
        reason = job.error or res.get('reason', '')
        if job.nack or not reason:
            self.win.report_error(job)
            return
        self.win.set_status(tr('prpa_err_job').format(job.label, reason_text(reason)), 'danger')

    def _mark_busy(self, name):
        """ Bis zum nächsten Aktualisieren gilt das Programm als beschäftigt (Knöpfe aus) """
        if self.client is None:
            return
        entry = self.client.cached(CK_EXTPROC)
        if not entry or not isinstance(entry.get('value'), dict):
            return
        value = dict(entry['value'])
        value['extproc'] = [dict(st, busy=True) if st.get('name') == name else st
                            for st in value.get('extproc') or [] if isinstance(st, dict)]
        self.client.update_cache(CK_EXTPROC, value)
        self._show_result(value)
