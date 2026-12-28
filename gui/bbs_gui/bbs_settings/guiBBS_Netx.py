"""
NETX T1 GUI (bbs_netx.md 3.9.4, KOORDINATION>BBS-195/201): window 'NETX exchange' of one forward partner, opened by
the button in the partner tab (no new tab, the main frame never scrolls). So far the WP part: WP out off / on / auto,
interval daily / weekly (for on), the help says that name, QTH and zip of the own users go public (SECURITY>BBS-94
KANN 1). The NETX kinds follow with S2/S6. OK writes into the partner of the settings window's config (saved with
the window, like the schedule); Cancel / Escape drops the change. Model: netx_model (pure).
"""
import tkinter as tk
from tkinter import ttk

from gui.bbs_gui.bbs_settings import netx_model as nm

WRAP = 460


class BBSNetxDialog(tk.Toplevel):
    def __init__(self, tab, call: str, tr):
        """ tab: BBSPartnerSettings (_pms_cfg, netx_closed); call: the partner; tr: text getter """
        tk.Toplevel.__init__(self, tab)
        self._tab = tab
        self._call = str(call or '')
        self._tr = tr
        self.title(tr('bbs_netx_title').format(self._call))
        self.transient(tab.winfo_toplevel())
        self.protocol('WM_DELETE_WINDOW', self.close)
        form = nm.form_from_entry(self._entry())
        self._mode = tk.StringVar(self, value=form['wp_out'])
        self._interval = tk.StringVar(self, value=tr('bbs_netx_' + form['wp_out_interval']))
        self._build()
        self._mode_changed()
        self.bind('<Escape>', lambda _e: self.close())

    def _entry(self) -> dict:
        partners = (getattr(self._tab, '_pms_cfg', None) or {}).get('fwd_bbs_cfg') or {}
        entry = partners.get(self._call)
        return entry if isinstance(entry, dict) else {}

    # ------------------------------------------------------------------ build
    def _build(self):
        page = ttk.Frame(self, padding=8)
        page.pack(fill=tk.BOTH, expand=True)
        page.columnconfigure(0, weight=1)
        ttk.Label(page, text=self._tr('bbs_netx_hint'), wraplength=WRAP, justify=tk.LEFT) \
            .grid(row=0, column=0, sticky='w', pady=(0, 6))
        wp = ttk.LabelFrame(page, text=self._tr('bbs_netx_wp_group'), padding=6)
        wp.grid(row=1, column=0, sticky='we')
        modes = ttk.Frame(wp)
        modes.grid(row=0, column=0, columnspan=2, sticky='w')
        self._radios = {}
        for i, mode in enumerate(nm.WP_MODES):
            rb = ttk.Radiobutton(modes, text=self._tr('bbs_netx_wp_' + mode), value=mode, variable=self._mode,
                                 command=self._mode_changed)
            rb.grid(row=0, column=i, sticky='w', padx=(0, 12))
            self._radios[mode] = rb
        ttk.Label(wp, text=self._tr('bbs_netx_interval') + ':').grid(row=1, column=0, sticky='w', pady=(6, 0))
        self._intervals = {self._tr('bbs_netx_' + v): v for v in nm.WP_INTERVALS}
        self._combo = ttk.Combobox(wp, textvariable=self._interval, values=list(self._intervals),
                                   state='readonly', width=12)
        self._combo.grid(row=1, column=1, sticky='w', padx=(6, 0), pady=(6, 0))
        ttk.Label(wp, text=self._tr('bbs_netx_wp_help'), wraplength=WRAP, justify=tk.LEFT) \
            .grid(row=2, column=0, columnspan=2, sticky='w', pady=(6, 0))
        btns = ttk.Frame(page)
        btns.grid(row=2, column=0, sticky='e', pady=(8, 0))
        ttk.Button(btns, text=self._tr('OK'), command=self.ok).pack(side=tk.LEFT)
        ttk.Button(btns, text=self._tr('cancel'), command=self.close).pack(side=tk.LEFT, padx=(8, 0))

    def _mode_changed(self):
        on = nm.interval_active(self.form_now())
        self._combo.configure(state='readonly' if on else 'disabled')

    # ------------------------------------------------------------------ form
    def form_now(self) -> dict:
        return {'wp_out': self._mode.get(),
                'wp_out_interval': self._intervals.get(self._interval.get(), nm.WP_INTERVALS[0])}

    def ok(self):
        entry = self._entry()
        if entry:
            nm.apply_form(entry, self.form_now())
        self.close()

    def close(self):
        closed = getattr(self._tab, 'netx_closed', None)
        if callable(closed):
            closed()
        self.destroy()
