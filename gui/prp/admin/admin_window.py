"""
PRP-Admin-Fenster (Phase 5, DESIGN_PRP_ADMIN_GUI.md)

    links   Stationen (nur echte PRP-Verbindungen) + Anmelden/Abmelden
    rechts  Stationskopf (Rufzeichen, Zustand in Worten, Linkrate) + Tabs
    unten   Kanalstreifen: was auf diesem Link unterwegs ist und wartet, in Sekunden; offene Aufträge

Lebenszyklus wie die übrigen PoPT-Fenster: ToplevelManager.prp_admin_win, tasker() alle 250 ms,
destroy_win(). PRP-Antworten kommen im RX-Thread an und werden über den Admin-Client im
Tk-Thread ausgeliefert (client.poll()).
"""
import time
import tkinter as tk
from tkinter import ttk

from prp.prp_remote import PRPremote
from prp.prp_admin.prpAdmin_client import get_admin_client
from .theme import tr, Fonts, setup_styles, theme_bg, STATION_SYMBOL
from .channel_strip import ChannelStrip
from .tab_overview import OverviewTab
from .tab_editor import EditorTab, MODE_CONFIG, MODE_USERDB
from .tab_logs import LogsTab
from .tab_files import FilesTab
from .tab_system import SystemTab
from .tab_console import ConsoleTab

STATION_REFRESH_S = 1.0
STATUS_HOLD_S     = 20.0
LOGIN_WAIT_S      = 120.0


class PRPAdminWindow(tk.Toplevel):
    def __init__(self, root_cl):
        super().__init__(master=root_cl.main_win)
        self._gui_root = root_cl
        self.title(tr('prpa_win_title'))
        main = root_cl.main_win
        self.geometry(f'1100x720+{main.winfo_x() + 60}+{main.winfo_y() + 60}')
        self.minsize(760, 460)          # 7"-Display am Raspberry Pi: 800x480
        self.protocol('WM_DELETE_WINDOW', self.destroy_win)
        try:
            self.iconbitmap('favicon.ico')
        except tk.TclError:
            try:
                self.iconphoto(False, tk.PhotoImage(file='popt.png'))
            except tk.TclError:
                pass

        self.fonts = Fonts(self)
        self.pal = setup_styles(self, self.fonts)
        self.configure(background=theme_bg(self))      # tk.Toplevel ist kein ttk-Widget
        self._stations = {}          # uid -> PRPremote
        self._uid = None
        self._prp = None
        self._client = None
        self._last_station_scan = 0.0
        self._status_until = 0.0
        self._login_sent = 0.0
        self._view = None

        self._build()
        self._scan_stations(prefer=self._current_channel_uid())
        root_cl.toplevel_manager.prp_admin_win = self
        self.lift()

    # ======================================================================
    # Aufbau
    # ======================================================================
    def _build(self):
        # Kanalstreifen zuerst (unten) packen: bei wenig Höhe schrumpft der Arbeitsbereich, nicht der Streifen
        self._strip = ChannelStrip(self, self.fonts)
        self._strip.pack(side=tk.BOTTOM, fill=tk.X, padx=12, pady=(8, 10))
        ttk.Separator(self).pack(side=tk.BOTTOM, fill=tk.X)
        outer = ttk.Frame(self)
        outer.pack(fill=tk.BOTH, expand=True)
        outer.columnconfigure(1, weight=1)
        outer.rowconfigure(0, weight=1)

        # == Stationen
        side = ttk.Frame(outer, padding=(12, 12, 0, 12))
        side.grid(row=0, column=0, sticky='ns')
        side.rowconfigure(1, weight=1)
        ttk.Label(side, text=tr('prpa_stations'), style='PRPTitle.TLabel').grid(row=0, column=0, sticky='w',
                                                                                pady=(0, 6))
        self._st_tree = ttk.Treeview(side, columns=('ch',), show='tree', selectmode='browse',
                                     style='PRPStations.Treeview', height=12)
        self._st_tree.column('#0', width=150, stretch=True)
        self._st_tree.column('ch', width=48, anchor='e', stretch=False)
        self._st_tree.grid(row=1, column=0, sticky='ns')
        self._st_tree.bind('<<TreeviewSelect>>', self._on_station_select)
        self._st_tree.tag_configure('none', foreground=self.pal['quiet'])
        self._auth_btn = ttk.Button(side, command=self._auth_action)
        self._auth_btn.grid(row=3, column=0, sticky='ew', pady=(10, 0))
        self._auth_hint = ttk.Label(side, style='PRPQuiet.TLabel', wraplength=190, justify='left')
        self._auth_hint.grid(row=4, column=0, sticky='w', pady=(4, 0))

        ttk.Separator(outer, orient=tk.VERTICAL).grid(row=0, column=1, sticky='nsw', padx=(12, 0))

        # == Arbeitsbereich
        work = ttk.Frame(outer, padding=(16, 12, 14, 8))
        work.grid(row=0, column=1, sticky='nsew', padx=(13, 0))
        work.columnconfigure(0, weight=1)
        work.rowconfigure(2, weight=1)
        head = ttk.Frame(work)
        head.grid(row=0, column=0, sticky='ew')
        head.columnconfigure(0, weight=1)
        self._call_lbl = ttk.Label(head, style='PRPCall.TLabel')
        self._call_lbl.grid(row=0, column=0, sticky='w')
        self._rate_lbl = ttk.Label(head, style='PRPQuiet.TLabel')
        self._rate_lbl.grid(row=0, column=1, sticky='se')
        self._state_lbl = ttk.Label(head)
        self._state_lbl.grid(row=1, column=0, columnspan=2, sticky='w', pady=(2, 0))

        self._nb = ttk.Notebook(work)
        self._nb.grid(row=2, column=0, sticky='nsew', pady=(12, 0))
        self._nb.enable_traversal()
        self._tabs = [
            (OverviewTab(self._nb, self), 'prpa_tab_overview'),
            (EditorTab(self._nb, self, MODE_CONFIG), 'prpa_tab_config'),
            (EditorTab(self._nb, self, MODE_USERDB), 'prpa_tab_users'),
            (LogsTab(self._nb, self), 'prpa_tab_logs'),
            (FilesTab(self._nb, self), 'prpa_tab_files'),
            (SystemTab(self._nb, self), 'prpa_tab_system'),
            (ConsoleTab(self._nb, self), 'prpa_tab_console'),
        ]
        for tab, key in self._tabs:
            self._nb.add(tab, text=tr(key))
        for i in range(len(self._tabs)):
            self.bind(f'<Control-Key-{i + 1}>', lambda e, n=i: self._nb.select(n))

        self._status = ttk.Label(work, style='PRPQuiet.TLabel')
        self._status.grid(row=3, column=0, sticky='w', pady=(6, 0))

        # Leerer Zustand des Arbeitsbereichs
        # Hinweisfläche statt Tabs: keine Station / Station ohne Handshake
        self._empty = ttk.Frame(work)
        self._empty_title = ttk.Label(self._empty, style='PRPTitle.TLabel')
        self._empty_title.pack(anchor='w')
        self._empty_text = ttk.Label(self._empty, wraplength=560, justify='left')
        self._empty_text.pack(anchor='w',
                                                                                               pady=(6, 0))

    # ======================================================================
    # Stationen
    # ======================================================================
    def _current_channel_uid(self):
        try:
            conn = self._gui_root.get_conn()
        except (AttributeError, TypeError):
            return None
        if conn is not None and isinstance(getattr(conn, 'prp', None), PRPremote):
            return str(conn.uid)
        return None

    def _all_prp(self):
        ph = self._gui_root.get_PH_mainGUI()
        if not hasattr(ph, 'connection_manager'):
            return {}
        res = {}
        for conn in ph.connection_manager.get_all_connections(with_null=True).values():
            prp = getattr(conn, 'prp', None)
            if isinstance(prp, PRPremote):         # NetRom-L4 hat ein Dummy ohne Admin
                res[str(conn.uid)] = (conn, prp)
        return res

    @staticmethod
    def _station_state(prp):
        if not prp.is_handshake:
            return 'none'
        if prp.get_rem_state_by_key('login_ok'):
            return 'admin'
        return 'handshake'

    def _scan_stations(self, prefer=None):
        self._last_station_scan = time.time()
        found = self._all_prp()
        tree = self._st_tree
        for uid in [u for u in tree.get_children('') if u not in found]:
            tree.delete(uid)
        for uid, (conn, prp) in sorted(found.items(), key=lambda kv: int(getattr(kv[1][0], 'ch_index', 0))):
            state = self._station_state(prp)
            symbol = STATION_SYMBOL[state][0]
            text = f'{symbol} {prp.to_call_str}'
            ch = tr('prpa_ch').format(int(getattr(conn, 'ch_index', 0)))
            if tree.exists(uid):
                if tree.item(uid, 'text') != text or tree.item(uid, 'tags') != (state,):
                    tree.item(uid, text=text, values=(ch,), tags=(state,))
            else:
                tree.insert('', 'end', iid=uid, text=text, values=(ch,), tags=(state,))
        self._stations = {uid: prp for uid, (_c, prp) in found.items()}
        if self._uid not in found:
            target = prefer if prefer in found else (next(iter(sorted(found))) if found else None)
            if target:
                tree.selection_set(target)
                tree.focus(target)
            self._select(target)
        elif prefer in found and prefer != self._uid:
            tree.selection_set(prefer)

    def select_station(self, uid):
        """ Von außen (PRP-Seitenleiste): diese Verbindung auswählen """
        self._scan_stations(prefer=uid)
        if self._st_tree.exists(uid):
            self._st_tree.selection_set(uid)
            self._st_tree.see(uid)
        self.lift()

    def _on_station_select(self, _event=None):
        sel = self._st_tree.selection()
        uid = sel[0] if sel else None
        if uid != self._uid:
            self._select(uid)

    def _select(self, uid):
        self._uid = uid
        self._prp = self._stations.get(uid) if uid else None
        self._client = get_admin_client(self._prp) if self._prp is not None else None
        self._login_sent = 0.0
        for tab, _k in self._tabs:
            tab.set_station(self._prp, self._client)
        self._strip.set_station(self._prp, self._client)
        self._call_lbl.configure(text=self._prp.to_call_str if self._prp is not None else '')
        if self._prp is None:
            self._state_lbl.configure(text='')
            self._rate_lbl.configure(text='')
        self._view = None
        self._update_view()
        self._update_header()

    def _update_view(self):
        """ Tabs nur, wenn Anfragen möglich sind (Handshake); sonst ein Hinweis, was zu tun ist """
        if self._prp is None:
            view = 'empty'
        elif not self._prp.is_handshake:
            view = 'gate'
        else:
            view = 'tabs'
        if view == self._view:
            return
        self._view = view
        if view == 'tabs':
            self._empty.grid_remove()
            self._nb.grid()
            return
        self._nb.grid_remove()
        if view == 'empty':
            self._empty_title.configure(text=tr('prpa_empty_title'))
            self._empty_text.configure(text=tr('prpa_empty_text'))
            self._empty.grid(row=0, column=0, rowspan=3, sticky='nw', pady=(4, 0))
        else:
            self._empty_title.configure(text=tr('prpa_gate_title'))
            self._empty_text.configure(text=tr('prpa_gate_text'))
            self._empty.grid(row=2, column=0, sticky='nw', pady=(18, 0))

    # ======================================================================
    # Kopf / Anmeldung
    # ======================================================================
    def _update_header(self):
        prp, client = self._prp, self._client
        if prp is None:
            self._auth_btn.grid_remove()
            self._auth_hint.configure(text='')
            return
        state = self._station_state(prp)
        if state == 'none':
            text = tr('prpa_state_none')
            style = 'PRPQuiet.TLabel'
        elif state == 'handshake':
            text = tr('prpa_state_handshake')
            style = 'TLabel'
        else:
            if client.admin_ok is True:
                text = tr('prpa_state_admin_ok')
                style = 'PRPReady.TLabel'
            elif client.admin_ok is False:
                text = tr('prpa_state_admin_nack')
                style = 'PRPDanger.TLabel'
            else:
                text = tr('prpa_state_logged_in')
                style = 'PRPReady.TLabel'
        if self._state_lbl.cget('text') != text:
            self._state_lbl.configure(text=text, style=style)
        rate, measured = client.link_rate()
        self._rate_lbl.configure(text=tr('prpa_rate_measured' if measured else 'prpa_rate_estimated')
                                 .format(int(round(rate * 8))))
        # Anmelde-Knopf je nach Zustand
        self._auth_btn.grid()
        waiting = self._login_sent and time.time() - self._login_sent < LOGIN_WAIT_S and state == 'handshake'
        if state == 'none':
            btn, hint, st = tr('prpa_btn_handshake'), '', 'normal'
            if prp.is_handshake_pending:
                btn, hint, st = tr('prpa_btn_handshake'), tr('prpa_hint_handshake_wait'), 'disabled'
        elif state == 'handshake':
            btn, hint, st = tr('prpa_btn_login'), tr('prpa_hint_login'), 'normal'
            if waiting:
                hint, st = tr('prpa_hint_login_wait'), 'disabled'
        else:
            btn, hint, st = tr('prpa_btn_logout'), '', 'normal'
        self._auth_btn.configure(text=btn, state=st)
        self._auth_hint.configure(text=hint)

    def _auth_action(self):
        prp = self._prp
        if prp is None:
            return
        state = self._station_state(prp)
        if state == 'none':
            prp.manual_handshake()
        elif state == 'handshake':
            self._login_sent = time.time()
            prp.cmd_login_request()
        else:
            prp.cmd_logout()
            if self._client is not None:
                self._client.admin_ok = None
        self._update_header()

    # ======================================================================
    # Status / Fehler (für die Tabs)
    # ======================================================================
    def set_status(self, text, token='quiet'):
        style = {'ready': 'PRPReady.TLabel', 'danger': 'PRPDanger.TLabel', 'air': 'PRPAir.TLabel'}.get(
            token, 'PRPQuiet.TLabel')
        self._status.configure(text=text, style=style)
        self._status_until = time.time() + STATUS_HOLD_S

    def report_error(self, job):
        if job.state == 'cancelled':
            self.set_status(tr('prpa_job_cancelled').format(job.label), 'quiet')
            return
        if job.nack:
            self.set_status(tr('prpa_err_nack').format(job.label), 'danger')
            return
        reason = job.error or (job.result or {}).get('reason', '')
        self.set_status(tr('prpa_err_job').format(job.label, reason), 'danger')

    # ======================================================================
    # Tasker (250 ms, Tk-Thread)
    # ======================================================================
    def tasker(self):
        now = time.time()
        if now - self._last_station_scan >= STATION_REFRESH_S:
            self._scan_stations()
        if self._client is not None:
            self._client.poll()
        self._update_view()
        self._update_header()
        self._strip.tick()
        try:
            current = self._nb.nametowidget(self._nb.select()) if self._prp is not None else None
        except (tk.TclError, KeyError):
            current = None
        if current is not None:
            current.tick(now)
        if self._status_until and now > self._status_until:
            self._status.configure(text='')
            self._status_until = 0.0
        return False

    def destroy_win(self):
        try:
            self._gui_root.toplevel_manager.prp_admin_win = None
        except AttributeError:
            pass
        tk.Toplevel.destroy(self)

    def close(self):
        self.destroy_win()
