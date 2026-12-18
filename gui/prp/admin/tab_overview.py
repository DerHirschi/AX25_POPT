"""
Tab Übersicht: Systemdaten der Gegenstation (gecacht, mit Alter und Abrufkosten),
Laufzeitmessung (Ping) und PRP-Zustand dieses Links.
"""
import time
import tkinter as tk
from tkinter import ttk

from prp.prp_const import PRP_OPT_STATE_UPDATE

from .common import TabBase, KeyValueGrid
from .theme import tr, fmt_duration, fmt_bytes

CK_SYSINFO = ('sysinfo',)


class OverviewTab(TabBase):
    def __init__(self, master, win):
        super().__init__(master, win)
        self.columnconfigure(0, weight=1)
        self.columnconfigure(1, weight=1)

        # == Station
        sys_f = ttk.Frame(self)
        sys_f.grid(row=0, column=0, sticky='nsew', padx=(0, 24))
        head = ttk.Frame(sys_f)
        head.pack(fill=tk.X)
        ttk.Label(head, text=tr('prpa_ov_system'), style='PRPTitle.TLabel').pack(side=tk.LEFT)
        self._sys_btn = ttk.Button(head, text=tr('prpa_refresh'), command=self._load_sysinfo)
        self._sys_btn.pack(side=tk.RIGHT)
        self._sys_age = ttk.Label(sys_f, style='PRPQuiet.TLabel')
        self._sys_age.pack(anchor='w', pady=(2, 8))
        self._sys = KeyValueGrid(sys_f, self.fonts, [
            ('popt_version', tr('prpa_ov_popt')),
            ('hostname',     tr('prpa_ov_host')),
            ('platform',     tr('prpa_ov_platform')),
            ('python',       'Python'),
            ('uptime',       tr('prpa_ov_uptime')),
            ('memory',       tr('prpa_ov_memory')),
            ('disk',         tr('prpa_ov_disk')),
        ])
        self._sys.pack(fill=tk.X)

        # == Link
        link_f = ttk.Frame(self)
        link_f.grid(row=0, column=1, sticky='nsew')
        head = ttk.Frame(link_f)
        head.pack(fill=tk.X)
        ttk.Label(head, text=tr('prpa_ov_link'), style='PRPTitle.TLabel').pack(side=tk.LEFT)
        self._ping_btn = ttk.Button(head, text=tr('prpa_ov_ping'), command=self._ping)
        self._ping_btn.pack(side=tk.RIGHT)
        self._ping_hint = ttk.Label(link_f, text=tr('prpa_ov_ping_hint'), style='PRPQuiet.TLabel',
                                    wraplength=360, justify='left')
        self._ping_hint.pack(anchor='w', pady=(2, 8))
        self._link = KeyValueGrid(link_f, self.fonts, [
            ('rtt',      tr('prpa_ov_rtt')),
            ('clock',    tr('prpa_ov_clock')),
            ('tx_saved', tr('prpa_ov_tx')),
            ('dropped',  tr('prpa_ov_stream')),
        ])
        self._link.pack(fill=tk.X)
        # CLI-ESC: Konsolen-Ausgabe komprimiert über die Prio-Queue (beide Seiten schalten es ein)
        self._esc_var = tk.BooleanVar(self, value=False)
        self._esc_chk = ttk.Checkbutton(link_f, text=tr('prpa_ov_cli_esc'), variable=self._esc_var,
                                        command=self._toggle_esc)
        self._esc_chk.pack(anchor='w', pady=(10, 0))
        ttk.Label(link_f, text=tr('prpa_ov_esc_hint'), style='PRPQuiet.TLabel', wraplength=360,
                  justify='left').pack(anchor='w', pady=(2, 0))
        self._last_ping = None

    # ------------------------------------------------------------------
    def on_station(self):
        self._sys.clear()
        self._link.clear()
        self._last_ping = None
        if self.client is None:
            return
        entry = self.client.cached(CK_SYSINFO)
        if entry:
            self._show_sysinfo(entry['value'])

    def tick(self, now):
        if self.client is None:
            return
        self._sys_age.configure(text=self.age_text(CK_SYSINFO))
        cost = self.cost_text(CK_SYSINFO)
        self._sys_btn.configure(text=f"{tr('prpa_refresh')}  {cost}" if cost else tr('prpa_load'))
        rem = self.prp.get_rem_states
        own = self.prp.get_own_states
        esc = bool(own.get('cli_esc')) and bool(rem.get('cli_esc'))
        pending = self._esc_pending()
        self._esc_chk.configure(state='disabled' if pending else 'normal')
        if not pending and self._esc_var.get() != esc:
            self._esc_var.set(esc)
        meta = self.prp.prp_rx_processor.last_pack_meta
        if meta and meta[0]:
            org, comp = meta
            self._link.set('tx_saved', tr('prpa_ov_tx_val').format(fmt_bytes(comp), fmt_bytes(org),
                                                                    round(100 - comp / org * 100)))
        st = self.client.tx_stats()
        if st.get('preempt_count') or st.get('dropped_frames'):
            self._link.set('dropped', tr('prpa_ov_stream_val').format(st['preempt_count'], st['dropped_frames']))
        else:
            self._link.set('dropped', tr('prpa_ov_stream_none'))

    # ------------------------------------------------------------------
    def _esc_pending(self):
        try:
            return 'cli_esc' in (self.prp.prp_state_manager.pending_states.get(PRP_OPT_STATE_UPDATE) or {})
        except AttributeError:
            return False

    def _toggle_esc(self):
        if self.prp is None:
            return
        value = bool(self._esc_var.get())
        self.prp.update_own_states({'cli_esc': value})
        self.prp.send_remote_state_update({'cli_esc': value})

    def _load_sysinfo(self):
        self.request('SYS_INFO', {}, label=tr('prpa_job_sysinfo'), cache_key=CK_SYSINFO,
                     on_done=self._on_sysinfo)

    def _on_sysinfo(self, job):
        if job.ok:
            self._show_sysinfo(job.result)
        else:
            self.win.report_error(job)

    def _show_sysinfo(self, result):
        info = result.get('sysinfo', {}) if isinstance(result, dict) else {}
        for key in ('popt_version', 'hostname', 'platform', 'python'):
            self._sys.set(key, info.get(key))
        self._sys.set('uptime', self._fmt_uptime(info.get('uptime', '')))
        mem = info.get('memory') or {}
        if mem.get('total_kb'):
            self._sys.set('memory', tr('prpa_ov_free_of').format(
                fmt_bytes(mem.get('available_kb', 0) * 1024), fmt_bytes(mem['total_kb'] * 1024)))
        disks = info.get('disk') or []
        if disks:
            d = disks[0]
            self._sys.set('disk', tr('prpa_ov_free_of').format(
                fmt_bytes(d.get('free_bytes', 0)), fmt_bytes(d.get('total_bytes', 0))) + f"  ({d.get('mount', '')})")

    @staticmethod
    def _fmt_uptime(text):
        # Server liefert "3 days, 4:05"
        try:
            days, hm = text.split(' days, ')
            return tr('prpa_ov_uptime_val').format(int(days), hm)
        except (ValueError, AttributeError):
            return text

    def _ping(self):
        self.request('PING', {'ts': time.time()}, label=tr('prpa_job_ping'), on_done=self._on_ping)

    def _on_ping(self, job):
        if not job.ok:
            self.win.report_error(job)
            return
        now = time.time()
        rtt = now - float(job.args.get('ts', now))
        self._link.set('rtt', fmt_duration(rtt) if rtt >= 10 else f'{rtt:.1f} s'.replace('.', tr('prpa_decimal_sep')))
        try:
            # Laufzeit hin ≈ rtt/2: Uhrabweichung der Gegenstation grob
            delta = float(job.result['ts_server']) - (float(job.args['ts']) + rtt / 2)
            self._link.set('clock', tr('prpa_ov_clock_val').format(f'{delta:+.0f}'))
        except (KeyError, TypeError, ValueError):
            pass
