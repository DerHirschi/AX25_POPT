"""Port group window, tab Settings (PG-1): members, primary, RX only, TX mode; advanced values on their own tab
(adv_page)."""
import tkinter as tk
from tkinter import ttk

from gui.portgroup import model as m


HINT_WRAP = 640     # px: hints wrap here (R42 fit)


class SettingsTab(ttk.Frame):
    """ Edits the selected group of win.form. Values of entries and spinboxes go into the form on
    focus-out/Return and in pull() (before check, save, group change); clicks go in at once. """

    NUM_FIELDS = ('hold_idle_s', 'best_window_min', 'dedup_ms', 'echo_ms', 'tx_guard_ms')

    def __init__(self, master, win):
        super().__init__(master)
        self._win = win
        self._tr = win.tr
        self._gid = None
        self._loading = False
        tr = self._tr
        self.columnconfigure(0, weight=1)

        top = ttk.Frame(self)
        top.grid(row=0, column=0, sticky='ew', padx=8, pady=(8, 4))
        ttk.Label(top, text=tr('pg_name')).pack(side=tk.LEFT)
        self.name_var = tk.StringVar(self)
        self.name_ent = ttk.Entry(top, textvariable=self.name_var, width=30)
        self.name_ent.pack(side=tk.LEFT, padx=6)
        for seq in ('<FocusOut>', '<Return>'):
            self.name_ent.bind(seq, lambda _e: self._set_name())

        self.ports_f = ttk.Frame(self)
        self.ports_f.grid(row=1, column=0, sticky='ew', padx=8, pady=4)
        self.radio_hint = ttk.Label(self, text='')
        self.radio_hint.grid(row=2, column=0, sticky='w', padx=8)

        tx_f = ttk.LabelFrame(self, text=tr('pg_tx'))
        tx_f.grid(row=3, column=0, sticky='ew', padx=8, pady=6)
        self.mode_var = tk.StringVar(self)
        self.fixed_var = tk.StringVar(self)
        self.fallback_var = tk.StringVar(self)
        self._mode_labels = [tr('pg_mode_' + mode) for mode in m.TX_MODES]
        self._fallback_labels = [tr('pg_mode_' + mode) for mode in m.FALLBACK_MODES]
        # R42 fit: one setting per row (label | field); four columns side by side were up to 1040 px wide in a
        # tab of about 770 px (+10 %, all languages). Hints wrap at HINT_WRAP, the two general ones in one label.
        ttk.Label(tx_f, text=tr('pg_tx_mode')).grid(row=0, column=0, sticky='w', padx=4, pady=2)
        self.mode_cb = ttk.Combobox(tx_f, textvariable=self.mode_var, values=self._mode_labels,
                                    state='readonly', width=30)
        self.mode_cb.grid(row=0, column=1, sticky='w', padx=4)
        self.mode_cb.bind('<<ComboboxSelected>>', lambda _e: self._set_mode())
        ttk.Label(tx_f, text=tr('pg_tx_fixed')).grid(row=1, column=0, sticky='w', padx=4, pady=2)
        self.fixed_cb = ttk.Combobox(tx_f, textvariable=self.fixed_var, state='readonly', width=10)
        self.fixed_cb.grid(row=1, column=1, sticky='w', padx=4)
        self.fixed_cb.bind('<<ComboboxSelected>>', lambda _e: self._set_fixed())
        ttk.Label(tx_f, text=tr('pg_fallback')).grid(row=2, column=0, sticky='w', padx=4, pady=2)
        self.fallback_cb = ttk.Combobox(tx_f, textvariable=self.fallback_var, values=self._fallback_labels,
                                        state='readonly', width=30)
        self.fallback_cb.grid(row=2, column=1, sticky='w', padx=4)
        self.fallback_cb.bind('<<ComboboxSelected>>', lambda _e: self._set_fallback())
        self._hint(tx_f, 'pg_fallback_hint').grid(row=3, column=0, columnspan=2, sticky='w', padx=4)
        self.num_vars = {key: tk.StringVar(self) for key in self.NUM_FIELDS}
        self.num_widgets = {}
        self._spin(tx_f, 'hold_idle_s', 'pg_hold_idle', 4, 0)
        self._spin(tx_f, 'best_window_min', 'pg_best_window', 5, 0)
        ttk.Label(tx_f, text=f"{tr('pg_hint_one_tx')} {tr('pg_hint_beacon')}", wraplength=HINT_WRAP,
                  justify=tk.LEFT).grid(row=6, column=0, columnspan=2, sticky='w', padx=4, pady=(6, 0))

        # R42 fit: the advanced values have a tab of their own (the window adds adv_page after this tab); below
        # the TX values the tab was 22-38 px too high in the themes alt/clam/classic
        self.adv_page = ttk.Frame(master)
        adv = ttk.Frame(self.adv_page)
        adv.pack(fill=tk.X, padx=8, pady=8)
        self._spin(adv, 'dedup_ms', 'pg_dedup', 0, 0)
        self._spin(adv, 'echo_ms', 'pg_echo', 0, 2)
        self._spin(adv, 'tx_guard_ms', 'pg_tx_guard', 1, 0)
        self._hint(adv, 'pg_tx_guard_hint').grid(row=2, column=0, columnspan=4, sticky='w', padx=4)
        self.member_vars = {}
        self.dist_vars = {}
        self.show(None)

    def _hint(self, master, key):
        return ttk.Label(master, text=self._tr(key), wraplength=HINT_WRAP, justify=tk.LEFT)

    def _spin(self, master, key, label, row, col):
        low, high = m.LIMITS[key]
        ttk.Label(master, text=self._tr(label)).grid(row=row, column=col, sticky='w', padx=4, pady=2)
        spin = ttk.Spinbox(master, from_=low, to=high, textvariable=self.num_vars[key], width=8,
                           command=lambda k=key: self._set_num(k))
        spin.grid(row=row, column=col + 1, sticky='w', padx=4)
        for seq in ('<FocusOut>', '<Return>'):
            spin.bind(seq, lambda _e, k=key: self._set_num(k))
        self.num_widgets[key] = spin

    # ------------------------------------------------------------ show
    def show(self, gid):
        self._gid = gid
        self._loading = True
        try:
            self._fill()
        finally:
            self._loading = False

    def _fill(self):
        form, tr, gid = self._win.form, self._tr, self._gid
        for child in self.ports_f.winfo_children():
            child.destroy()
        self.member_vars = {}
        self.dist_vars = {}
        if form.other_ports:
            self.radio_hint.configure(text=tr('pg_radio_only').format(', '.join(str(p) for p in form.other_ports)))
        else:
            self.radio_hint.configure(text=tr('pg_radio_only_all'))
        state = tk.NORMAL if gid is not None else tk.DISABLED
        for widget in [self.name_ent, *self.num_widgets.values()]:
            widget.configure(state=state)
        for widget in (self.mode_cb, self.fixed_cb, self.fallback_cb):
            widget.configure(state='readonly' if gid is not None else tk.DISABLED)
        if gid is None:
            self.name_var.set('')
            for var in (self.mode_var, self.fixed_var, self.fallback_var, *self.num_vars.values()):
                var.set('')
            if not form.ports:
                ttk.Label(self.ports_f, text=tr('pg_no_radio_ports')).grid(row=0, column=0, sticky='w')
            return
        cfg = form.cfg(gid)
        self.name_var.set(cfg['name'])
        self.mode_var.set(self._mode_labels[m.TX_MODES.index(cfg['tx_mode'])])
        self.fallback_var.set(self._fallback_labels[m.FALLBACK_MODES.index(cfg['distance_fallback'])])
        for key, var in self.num_vars.items():
            var.set(str(cfg[key]))
        self._fill_ports()
        self._fill_tx()

    def _fill_ports(self):
        form, tr, gid = self._win.form, self._tr, self._gid
        cfg = form.cfg(gid)
        heads = ('pg_col_port', 'pg_col_name', 'pg_col_typ', 'pg_col_member', 'pg_col_primary', 'pg_col_rx_only',
                 'pg_col_dist')
        for col, key in enumerate(heads):
            ttk.Label(self.ports_f, text=tr(key)).grid(row=0, column=col, columnspan=2 if col == 6 else 1,
                                                       sticky='w', padx=4)
        self.prim_var = tk.IntVar(self, value=cfg['primary'])
        distance = cfg['tx_mode'] == 'distance'
        for row_no, row in enumerate(form.member_rows(gid, tr), start=1):
            port_id = row['port']
            used = bool(row['used_by']) and not row['member']
            ttk.Label(self.ports_f, text=str(port_id)).grid(row=row_no, column=0, sticky='w', padx=4)
            ttk.Label(self.ports_f, text=row['name']).grid(row=row_no, column=1, sticky='w', padx=4)
            ttk.Label(self.ports_f, text=row['typ']).grid(row=row_no, column=2, sticky='w', padx=4)
            mem_var = tk.BooleanVar(self, value=row['member'])
            rx_var = tk.BooleanVar(self, value=row['rx_only'])
            self.member_vars[port_id] = (mem_var, rx_var)
            ttk.Checkbutton(self.ports_f, variable=mem_var, state=tk.DISABLED if used else tk.NORMAL,
                            command=lambda p=port_id: self._toggle_member(p)).grid(row=row_no, column=3, padx=4)
            ttk.Radiobutton(self.ports_f, variable=self.prim_var, value=port_id,
                            state=tk.DISABLED if used else tk.NORMAL,
                            command=lambda p=port_id: self._set_primary(p)).grid(row=row_no, column=4, padx=4)
            ttk.Checkbutton(self.ports_f, variable=rx_var,
                            state=tk.NORMAL if row['member'] and not row['primary'] else tk.DISABLED,
                            command=lambda p=port_id: self._toggle_rx(p)).grid(row=row_no, column=5, padx=4)
            dist_state = tk.NORMAL if row['member'] and distance else tk.DISABLED
            low_var, high_var = tk.StringVar(self, str(row['dist'][0])), tk.StringVar(self, str(row['dist'][1]))
            if row['member']:
                self.dist_vars[port_id] = (low_var, high_var)
            for col, var in ((6, low_var), (7, high_var)):
                spin = ttk.Spinbox(self.ports_f, from_=0, to=m.DIST_MAX_KM, increment=10, textvariable=var,
                                   width=6, state=dist_state,
                                   command=lambda p=port_id, a=low_var, b=high_var: self._set_dist(p, a, b))
                spin.grid(row=row_no, column=col, sticky='w', padx=2)
                for seq in ('<FocusOut>', '<Return>'):
                    spin.bind(seq, lambda _e, p=port_id, a=low_var, b=high_var: self._set_dist(p, a, b))
            if row['used_by']:
                ttk.Label(self.ports_f, text=row['used_by']).grid(row=row_no, column=8, sticky='w', padx=6)

    def _fill_tx(self):
        form, tr, gid = self._win.form, self._tr, self._gid
        cfg = form.cfg(gid)
        senders = form.senders(gid)
        self._fixed_ports = senders
        self.fixed_cb.configure(values=[tr('pg_port').format(p) for p in senders])
        self.fixed_var.set(tr('pg_port').format(cfg['tx_fixed']) if cfg['tx_fixed'] in senders else '')
        mode = cfg['tx_mode']
        self.fixed_cb.configure(state='readonly' if mode == 'fixed' else tk.DISABLED)
        self.fallback_cb.configure(state='readonly' if mode == 'distance' else tk.DISABLED)
        self.num_widgets['best_window_min'].configure(state=tk.NORMAL if mode == 'best' else tk.DISABLED)

    # ------------------------------------------------------------ changes
    def _changed(self, refill=False):
        if refill:
            self.show(self._gid)
        self._win.form_changed()

    def _toggle_member(self, port_id):
        if self._gid is None:
            return
        self._win.form.set_member(self._gid, port_id, self.member_vars[port_id][0].get())
        self._changed(refill=True)

    def _toggle_rx(self, port_id):
        if self._gid is None:
            return
        self._win.form.set_rx_only(self._gid, port_id, self.member_vars[port_id][1].get())
        self._changed(refill=True)

    def _set_primary(self, port_id):
        if self._gid is None:
            return
        self._win.form.set_primary(self._gid, port_id)
        self._changed(refill=True)

    def _set_name(self):
        if self._gid is None or self._loading:
            return
        if self._win.form.cfg(self._gid)['name'] != self.name_var.get().strip():
            self._win.form.set_field(self._gid, 'name', self.name_var.get())
            self._changed()

    def _set_num(self, key):
        if self._gid is None or self._loading:
            return
        before = self._win.form.cfg(self._gid)[key]
        value = self._win.form.set_field(self._gid, key, self.num_vars[key].get())
        self.num_vars[key].set(str(value))
        if key == 'dedup_ms':           # echo_ms never below dedup_ms
            self.num_vars['echo_ms'].set(str(self._win.form.cfg(self._gid)['echo_ms']))
        if value != before:
            self._changed()

    def _set_dist(self, port_id, low_var, high_var):
        if self._gid is None or self._loading:
            return
        before = self._win.form.cfg(self._gid)['dist_km'].get(port_id, [0, 0])
        low, high = self._win.form.set_dist(self._gid, port_id, low_var.get(), high_var.get())
        low_var.set(str(low))
        high_var.set(str(high))
        if [low, high] != list(before):
            self._changed()

    def _set_mode(self):
        if self._gid is None:
            return
        mode = m.TX_MODES[self._mode_labels.index(self.mode_var.get())]
        self._win.form.set_field(self._gid, 'tx_mode', mode)
        self._changed(refill=True)

    def _set_fixed(self):
        if self._gid is None or not self.fixed_var.get():
            return
        port_id = self._fixed_ports[self.fixed_cb.current()]
        self._win.form.set_field(self._gid, 'tx_fixed', port_id)
        self._changed()

    def _set_fallback(self):
        if self._gid is None:
            return
        mode = m.FALLBACK_MODES[self._fallback_labels.index(self.fallback_var.get())]
        self._win.form.set_field(self._gid, 'distance_fallback', mode)
        self._changed()

    def pull(self):
        """ Values still in entries/spinboxes (no focus-out yet) into the form """
        if self._gid is None or self._gid not in self._win.form.groups:
            return
        self._set_name()
        for key in self.NUM_FIELDS:
            self._set_num(key)
        if self._win.form.cfg(self._gid)['tx_mode'] == 'distance':
            for port_id, (low_var, high_var) in self.dist_vars.items():
                self._set_dist(port_id, low_var, high_var)
