"""
PRP-Admin-Fenster (Phase 5, DESIGN_PRP_ADMIN_GUI.md)

    links   Stationen (nur echte PRP-Verbindungen) + Anmelden/Abmelden
    rechts  Stationskopf (Rufzeichen, Statusleuchten, Zustand in Worten, Linkrate) + Tabs
    unten   Kanalstreifen: was auf diesem Link unterwegs ist und wartet, in Sekunden; offene Aufträge

Lebenszyklus wie die übrigen PoPT-Fenster: ToplevelManager.prp_admin_win, tasker() alle 250 ms,
destroy_win(). PRP-Antworten (Login/Logout) reicht der ToplevelManager im Tk-Thread über
gui_prp_response_handler() herein; die Remote-Monitor-Pakete holt der Tasker über prp.mon_lines.

R56 Schritt 1 (KOORDINATION>PRP-58): Stationen, Zustand, Leuchten und Anmeldung nur über die Fassade
(prp/prp_ui_port.py): Momentaufnahme prp.station_states, Befehle prp.handshake / login / logout /
state_update / rem_mon_wish. Jede Station ist ein StationProxy (station_proxy.py).
R56 Schritt 2a: die Verwaltungsaufträge laufen im Kern (prp/prp_ui_port_admin.py), das Fenster sieht sie über
einen ClientProxy (client_proxy.py) je Station; Downloads schreibt der Kern (prp.file_save), das Live-Log kommt
über prp.log_lines. Kein lebendes PRP-Objekt mehr im Fenster.
"""
import time
import tkinter as tk
from tkinter import ttk

from cfg.bundled import bundled
from cfg.logger_config import logger
from cfg.constant import SERVICE_CH_START
from core.ui_port.plain import thaw
from gui.guiMain.ui_access import core_queries_forget, snapshot, snapshot_version
from prp.prp_const import PRP_VER_ADMIN, PRP_RM_RESP_LOGIN, PRP_RM_RESP_LOGOUT
from .common import first_field
from .client_proxy import ClientProxy
from .station_proxy import StationProxy
from .theme import tr, Fonts, setup_styles, theme_bg, STATION_SYMBOL
from . import row_menu as rmenu
from .channel_strip import ChannelStrip
from .status_lights import StatusLights
from .tab_overview import OverviewTab
from .tab_monitor import MonitorTab
from .tab_editor import EditorTab, MODE_CONFIG, MODE_USERDB
from .tab_logs import LogsTab
from .tab_files import FilesTab
from .tab_system import SystemTab
from .tab_console import ConsoleTab
from .tab_extproc import ExtProcTab

MON_HISTORY       = 50         # frames shown when a station is chosen (prp.mon_text: at most MON_LINES_MAX)
LOGIN_GRACE_S     = 1.0        # nach der Login-Antwort: so lange, bis login_ok in der Momentaufnahme stehen muss
STATUS_HOLD_S     = 20.0
LOGIN_WAIT_S      = 120.0
FAIL_SHOW_S       = 30.0       # so lange blinkt eine Leuchte nach abgelehnter Anmeldung / gescheitertem Handshake




def _ch_of(row) -> int:
    try:
        return int(row.get('ch_id') or 0)
    except (TypeError, ValueError):
        return 0


class PRPAdminWindow(tk.Toplevel):
    def __init__(self, root_cl):
        super().__init__(master=root_cl.main_win)
        self._gui_root = root_cl
        self.title(tr('prpa_win_title'))
        main = root_cl.main_win
        self.geometry(f'1100x720+{main.winfo_x() + 60}+{main.winfo_y() + 60}')
        self.minsize(760, 460)          # 7"-Display am Raspberry Pi: 800x480
        self.protocol('WM_DELETE_WINDOW', self.destroy_win)
        # R77: whatever destroys the window (Tk destroy, its master, a failed close): it leaves the manager, else
        # the manager's 250 ms tasker kept calling the dead window (TclError 'bad window path name', ~94/min)
        self.bind('<Destroy>', self._on_destroy, add='+')
        try:
            self.iconbitmap(bundled('favicon.ico'))
        except tk.TclError:
            try:
                self.iconphoto(False, tk.PhotoImage(file=bundled('popt.png')))
            except tk.TclError:
                pass

        self.fonts = Fonts(self)
        self.pal = setup_styles(self, self.fonts)
        self.configure(background=theme_bg(self))      # tk.Toplevel ist kein ttk-Widget
        self._stations = {}          # uid -> StationProxy
        self._uid = None
        self._prp = None
        self._client = None
        self._clients = {}           # uid -> ClientProxy (lives as long as its StationProxy)
        self._mon_uid, self._mon_seq = None, 0       # remote monitor: station and last frame shown
        self._mon_inst = None
        self._mon_ticket = 0                         # PRIO 167: prp.mon_text on the way (core_query_async)
        self._status_until = 0.0
        self._login_sent = 0.0
        self._view = None
        self._login_failed = 0.0
        self._hs_failed = 0.0
        self._hs_was_pending = False
        self._snap_seen = None        # version of prp.station_states the list was built from
        self._login_check = 0.0       # time of the last login answer: login_ok must show within LOGIN_GRACE_S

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
        rmenu.attach(self._st_tree, [rmenu.show_entry(self._st_tree, 'prpa_rm_open_station'),
                                     rmenu.name_entry(self._st_tree)])
        self._st_tree.tag_configure('none', foreground=self.pal['quiet'])
        # empty list: short text instead of an empty area (shown over the tree, same cell)
        self._st_empty = ttk.Label(side, style='PRPQuiet.TLabel', wraplength=190, justify='left',
                                   text=tr('prpa_stations_empty').format(SERVICE_CH_START - 1))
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
        self._lights = StatusLights(head, self.fonts)
        self._lights.grid(row=0, column=1, sticky='e')
        self._state_lbl = ttk.Label(head)
        self._state_lbl.grid(row=1, column=0, sticky='w', pady=(2, 0))
        self._rate_lbl = ttk.Label(head, style='PRPQuiet.TLabel')
        self._rate_lbl.grid(row=1, column=1, sticky='e', pady=(2, 0))

        self._nb = ttk.Notebook(work)
        self._nb.grid(row=2, column=0, sticky='nsew', pady=(12, 0))
        self._nb.enable_traversal()
        self._tabs = [
            (OverviewTab(self._nb, self), 'prpa_tab_overview'),
            (MonitorTab(self._nb, self), 'prpa_tab_monitor'),
            (EditorTab(self._nb, self, MODE_CONFIG), 'prpa_tab_config'),
            (EditorTab(self._nb, self, MODE_USERDB), 'prpa_tab_users'),
            (LogsTab(self._nb, self), 'prpa_tab_logs'),
            (FilesTab(self._nb, self), 'prpa_tab_files'),
            (SystemTab(self._nb, self), 'prpa_tab_system'),
            (ConsoleTab(self._nb, self), 'prpa_tab_console'),
            (ExtProcTab(self._nb, self), 'prpa_tab_extproc'),     # P-11, last: indices/Ctrl keys stay
        ]
        for tab, key in self._tabs:
            self._nb.add(tab, text=tr(key))
        for i in range(len(self._tabs)):
            self.bind(f'<Control-Key-{i + 1}>', lambda e, n=i: self._nb.select(n))
        # R66 (KOORDINATION, keyboard sweep): the active tab's input takes the focus on opening and on every tab
        # change; Esc deliberately does not close the admin window (it would end the whole admin session)
        self._nb.bind('<<NotebookTabChanged>>', lambda _e: self.after_idle(self.focus_tab))
        self.after_idle(self.focus_tab)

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
    @staticmethod
    def _dialog_open(widget) -> bool:
        """ a dialog of this window (a Toplevel below it, also one not mapped yet: its focus waits for the map)
        is open: it keeps the keyboard """
        for child in widget.winfo_children():
            if isinstance(child, tk.Toplevel) and child.wm_state() != 'withdrawn':
                return True
            if PRPAdminWindow._dialog_open(child):
                return True
        return False

    def focus_tab(self):
        """ the console's input, else the first field of the active tab, else the tab bar """
        try:
            if not self.winfo_exists():
                return
            tab = self._nb.nametowidget(self._nb.select())
            owner = self.focus_get()
        except (tk.TclError, KeyError):
            return                      # closed, or no tab selected yet
        if (owner is not None and owner.winfo_toplevel() is not self) or self._dialog_open(self):
            return                      # a dialog (or another window) has the focus: never take it away
        focus = getattr(tab, 'focus_input', None)
        if callable(focus):
            focus()
            return
        field = first_field(tab)
        # no field (yet): the tab bar, so the focus never stays in a tab that is hidden now
        (field if field is not None else self._nb).focus_set()

    def _current_channel_uid(self):
        """ the PRP uid of the channel open in the main window, None without - A15 (N165, R83): from the snapshot
        prp.station_states (its rows carry ch_id), no waiting query prp.chan (~0.4 s frozen at 200 ms) """
        ch_id = int(getattr(self._gui_root, 'channel_index', 0) or 0)
        if not ch_id:
            return None
        return next((str(row.get('uid') or uid) for uid, row in sorted(self._all_prp().items())
                     if _ch_of(row) == ch_id), None)

    def _all_prp(self):
        """ {uid: row} of the snapshot prp.station_states (the station rule is prp_station_view's) """
        rows = thaw(snapshot(self._gui_root, 'prp.station_states') or {})     # frozen in the core: a copy
        return {str(uid): row for uid, row in rows.items() if isinstance(row, dict)}

    @staticmethod
    def _station_state(prp):
        return str(prp.row.get('state') or 'none')

    def _scan_stations(self, prefer=None):
        rows = self._all_prp()
        found = {}
        for uid, row in rows.items():
            proxy = self._stations.get(uid)
            if proxy is None or proxy.inst != row.get('inst'):
                proxy = StationProxy(self._gui_root, row)       # new or replaced link (same uid, new PRP)
                proxy.on_failed = self._command_failed
            else:
                proxy.update(row)
            found[uid] = proxy
        tree = self._st_tree
        for uid in [u for u in tree.get_children('') if u not in found]:
            tree.delete(uid)
        for uid, prp in sorted(found.items(), key=lambda kv: kv[1].ch_id):
            state = self._station_state(prp)
            symbol = STATION_SYMBOL[state][0]
            text = f'{symbol} {prp.to_call_str}'
            ch = tr('prpa_ch').format(prp.ch_id)
            if tree.exists(uid):
                if (tree.item(uid, 'text') != text or tree.item(uid, 'tags') != (state,)
                        or tuple(tree.item(uid, 'values')) != (ch,)):
                    tree.item(uid, text=text, values=(ch,), tags=(state,))
            else:
                tree.insert('', 'end', iid=uid, text=text, values=(ch,), tags=(state,))
        self._stations = found
        for uid in [u for u, c in self._clients.items() if found.get(u) is not c.station]:
            # station gone or replaced: its open jobs end with 'link closed' (their answer can never come)
            self._report_done(self._clients.pop(uid).link_closed())
        if found:
            self._st_empty.grid_remove()
        else:
            self._st_empty.grid(row=1, column=0, sticky='nw', pady=(4, 0))
            self._st_empty.lift()
        if self._uid in found and found[self._uid] is not self._prp:
            # Schnell neu verbunden, gleiche UID: neue PRP-Instanz übernehmen (die alte ist tot)
            self._select(self._uid)
        elif self._uid not in found:
            target = prefer if prefer in found else (next(iter(sorted(found))) if found else None)
            if target:
                tree.selection_set(target)
                tree.focus(target)
            self._select(target)
        elif prefer in found and prefer != self._uid:
            tree.selection_set(prefer)

    def select_station(self, uid):
        """ Von außen (PRP-Seitenleiste): diese Verbindung auswählen (PRP-UID) """
        uid = str(uid) if uid else uid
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
        self._client = None
        if self._prp is not None:
            self._client = self._clients.get(uid)
            if self._client is None:
                self._client = self._clients[uid] = ClientProxy(self._gui_root, self._prp)
        self._login_sent = 0.0
        self._login_failed = 0.0
        self._hs_failed = 0.0
        self._hs_was_pending = False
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
        elif self._prp.row.get('remote_too_old'):
            view = 'old'        # PRP_VER_ADMIN: it would answer no request - no tabs, say why
        else:
            view = 'tabs'
        if view == self._view:
            return
        self._view = view
        if view == 'tabs':
            self._empty.grid_remove()
            self._nb.grid()
            self.after_idle(self.focus_tab)     # R66: the tabs appear (handshake): focus as on opening
            return
        self._nb.grid_remove()
        if view == 'empty':
            self._empty_title.configure(text=tr('prpa_empty_title'))
            self._empty_text.configure(text=tr('prpa_empty_text'))
            self._empty.grid(row=0, column=0, rowspan=3, sticky='nw', pady=(4, 0))
        elif view == 'old':
            self._empty_title.configure(text=tr('prpa_old_title'))
            self._empty_text.configure(text=tr('prpa_old_text').format(self._prp.row.get('remote_version'),
                                                                       PRP_VER_ADMIN))
            self._empty.grid(row=2, column=0, sticky='nw', pady=(18, 0))
        else:
            self._empty_title.configure(text=tr('prpa_gate_title'))
            self._empty_text.configure(text=tr('prpa_gate_text'))
            self._empty.grid(row=2, column=0, sticky='nw', pady=(18, 0))

    # ======================================================================
    # Kopf / Anmeldung
    # ======================================================================
    def _update_header(self):
        prp = self._prp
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
            admin_ok = prp.row.get('admin_ok')
            if admin_ok is True:
                text = tr('prpa_state_admin_ok')
                style = 'PRPReady.TLabel'
            elif admin_ok is False:
                text = tr('prpa_state_admin_nack')
                style = 'PRPDanger.TLabel'
            else:
                text = tr('prpa_state_logged_in')
                style = 'PRPReady.TLabel'
        if self._state_lbl.cget('text') != text:
            self._state_lbl.configure(text=text, style=style)
        rate, measured = (prp.row.get('link_rate') or [0.0, False])[:2]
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
            self._login_failed = 0.0
            self._login_sent = time.time()

            def done(ok, _error, _prp=prp):
                if not ok and self._prp is _prp:
                    # nichts gesendet (meist kein Passwort hinterlegt): sagen, statt 120 s zu warten
                    self._login_sent = 0.0
                    self.set_status(tr('prpa_login_no_pw').format(_prp.to_call_str), 'danger')
            if not prp.cmd_login_request(done):
                self._login_sent = 0.0
        else:
            prp.cmd_logout()        # the core resets the admin answer state (prp.logout)
        self._update_header()

    def _command_failed(self, name, error):
        """ a prp.* command the core did not do (job_done not ok): say it in the status line """
        if self._prp is not None:
            self.set_status(f'{name}: {error}' if error else name, 'danger')

    # ======================================================================
    # Statusleuchten
    # ======================================================================
    def _update_lights(self, now):
        prp, lights = self._prp, self._lights
        if prp is None:
            lights.grid_remove()
            return
        lights.grid()
        rem = prp.get_rem_states
        own = prp.get_own_states
        pending_states = set(prp.row.get('pending') or ())

        # == Handshake
        hs_pending = bool(prp.is_handshake_pending)
        if self._hs_was_pending and not hs_pending and not prp.is_handshake:
            self._hs_failed = now
        self._hs_was_pending = hs_pending
        if prp.is_handshake:
            self._hs_failed = 0.0
            lights.set('handshake', 'ready', tip=tr('prpa_led_hs_ok'))
        elif hs_pending:
            lights.set('handshake', 'air', 'slow', tr('prpa_led_hs_wait'))
        elif self._hs_failed and now - self._hs_failed < FAIL_SHOW_S:
            lights.set('handshake', 'danger', 'fast', tr('prpa_led_hs_fail'))
        else:
            lights.set('handshake', 'off', tip=tr('prpa_led_hs_off'))

        # == Anmeldung
        # R37: our own server's challenge came over a foreign way (node): no answer comes, say why now
        if self._login_sent and prp.row.get('login_refusal') == 'own_route':
            self._login_sent = 0.0
            self._login_failed = now
            self.set_status(tr('prpa_login_own_route'), 'danger')
        login_ok = bool(rem.get('login_ok'))
        waiting = bool(self._login_sent) and now - self._login_sent < LOGIN_WAIT_S and not login_ok
        if not prp.is_handshake:
            lights.set('login', 'off', tip=tr('prpa_led_login_off'))
        elif login_ok and prp.row.get('admin_ok') is False:
            lights.set('login', 'danger', tip=tr('prpa_led_login_nack'))
        elif login_ok:
            lights.set('login', 'ready', tip=tr('prpa_led_login_signed' if prp.row.get('signs')
                                                else 'prpa_led_login_ok'))
        elif waiting:
            lights.set('login', 'air', 'slow', tr('prpa_led_login_wait'))
        elif self._login_failed and now - self._login_failed < FAIL_SHOW_S:
            lights.set('login', 'danger', 'fast', tr('prpa_led_login_fail'))
        else:
            lights.set('login', 'off', tip=tr('prpa_led_login_off'))

        # == CLI-ESC (beide Seiten müssen es eingeschaltet haben)
        if not prp.is_handshake:
            lights.set('cli_esc', 'off', tip=tr('prpa_led_esc_off'))
        elif 'cli_esc' in pending_states:
            lights.set('cli_esc', 'air', 'slow', tr('prpa_led_esc_wait'))
        elif own.get('cli_esc') and rem.get('cli_esc'):
            lights.set('cli_esc', 'ready', tip=tr('prpa_led_esc_on'))
        else:
            lights.set('cli_esc', 'off', tip=tr('prpa_led_esc_off'))

        # == Remote-Monitor
        if not prp.is_handshake:
            lights.set('monitor', 'off', tip=tr('prpa_led_mon_off'))
        elif 'gui_rem_mon' in pending_states:
            lights.set('monitor', 'air', 'slow', tr('prpa_led_mon_wait'))
        elif rem.get('gui_rem_mon'):
            lights.set('monitor', 'ready', tip=tr('prpa_led_mon_on'))
        else:
            lights.set('monitor', 'off', tip=tr('prpa_led_mon_off'))

        # == Log-Stream
        if not prp.is_handshake or not prp.row.get('log_supported'):
            lights.set('log', 'off', tip=tr('prpa_led_log_off'))
        elif any(k.startswith('log_') for k in list(pending_states)):
            lights.set('log', 'air', 'slow', tr('prpa_led_log_wait'))
        elif rem.get('log_stream') and login_ok:
            lights.set('log', 'ready', tip=tr('prpa_led_log_on'))
        else:
            lights.set('log', 'off', tip=tr('prpa_led_log_off'))

        # == Offen: Admin-Aufträge, Zustandsänderungen, Anmeldung
        jobs = int(prp.row.get('open_jobs') or 0)
        open_items = jobs + (1 if pending_states else 0) + (1 if waiting else 0)
        if open_items:
            lights.set('pending', 'queued', 'slow', tr('prpa_led_pending').format(open_items))
        else:
            lights.set('pending', 'off', tip=tr('prpa_led_pending_none'))
        lights.tick()

    # ======================================================================
    # Remote-Monitor (R56 2b: prp.mon_lines, der Kern hält die Pakete je Verbindung)
    # ======================================================================
    def monitor_history(self, uid, n=MON_HISTORY):
        """ die letzten n Pakete der Station als (Paket, Text); danach holt der Tasker die neuen (_pull_monitor) """
        prp = self._stations.get(str(uid)) if uid else None
        if prp is None:
            return []
        tab = self._monitor_tab()
        self._mon_seq, pairs, _more = prp.mon_text_since(0, last=n, mon_cfg=tab.mon_cfg() if tab else None)
        self._mon_uid, self._mon_inst = prp.uid, prp.inst
        return pairs

    def _pull_monitor(self):
        prp = self._prp
        if prp is None or self._mon_uid != prp.uid:
            return
        if self._mon_inst != prp.inst:
            self._mon_seq, self._mon_inst = 0, prp.inst     # reconnected, same uid: a new ring, from its start
        if getattr(self, '_mon_ticket', 0):
            return                          # PRIO 167 / audit 122 C: one prp.mon_text at a time, without waiting
        tab = self._monitor_tab()
        uid, inst = prp.uid, prp.inst

        def done(seq, pairs, more):
            self._mon_ticket = 0
            now = self._prp
            if now is None or now.uid != uid or self._mon_uid != uid or self._mon_inst != inst:
                return                      # another station (or a new ring) meanwhile: not these frames
            self._mon_seq = seq
            shown = self._monitor_tab()
            try:
                for frame, text in pairs:
                    shown.add_packet(frame, text)
            except tk.TclError:
                return                      # the tab is gone meanwhile: nothing to show on
            if more:
                self._pull_monitor()        # the next page at once (it comes in a later round)
        self._mon_ticket = prp.mon_text_async(self._mon_seq, done, mon_cfg=tab.mon_cfg() if tab else None)

    def _is_selected_prp(self, remote_uid) -> bool:
        """ PRP meldet mit der UID der PRP-Instanz (bei eingehenden Verbindungen umgekehrt zur
        Verbindungs-UID); die Stationsliste führt dieselbe PRP-UID """
        if remote_uid is None or self._prp is None:
            return False
        return str(remote_uid) == str(self._prp.uid)

    def gui_prp_response_handler(self, response, remote_uid):
        if not self._is_selected_prp(remote_uid):
            return
        if response == PRP_RM_RESP_LOGIN:
            self._login_sent = 0.0
            # login_ok reaches the snapshot within a core round (0.2 s): look a little later, not now
            self._login_check = time.time()
        elif response == PRP_RM_RESP_LOGOUT:
            self._login_sent = 0.0

    def _snap_version(self) -> int:
        return int(snapshot_version(self._gui_root, 'prp.station_states') or 0)

    def _check_login(self):
        """ after a login answer: login_ok in the snapshot - fine; still not there after LOGIN_GRACE_S - refused
        (a refusal changes nothing in the snapshot, so there is no newer version to wait for) """
        if not self._login_check:
            return
        prp = self._prp
        if prp is None or prp.get_rem_state_by_key('login_ok'):
            self._login_check = 0.0
            return
        if time.time() - self._login_check < LOGIN_GRACE_S:
            return
        self._login_check = 0.0
        self._login_failed = time.time()
        self.set_status(tr('prpa_login_refused'), 'danger')

    def _monitor_tab(self):
        return self._tabs[1][0]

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
        version = self._snap_version()
        if version != self._snap_seen or not version:
            self._snap_seen = version
            self._scan_stations()       # only for a new version of the snapshot
        self._check_login()
        self._poll_client()
        self._pull_monitor()
        self._update_view()
        self._update_header()
        self._update_lights(now)
        self._strip.tick()
        for tab, *_rest in self._tabs:
            background = getattr(tab, 'background', None)
            if callable(background):
                background(now)         # work that runs while another tab is shown (the log fetch)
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

    def _poll_client(self):
        if self._client is not None:
            self._report_done(self._client.poll())

    def _report_done(self, jobs):
        for job in jobs:
            if job.unchanged:
                # Hash passte: nichts übertragen, die Anzeige stammt aus dem Cache
                self.set_status(tr('prpa_unchanged').format(job.label), 'ready')

    def _unregister(self):
        """ the manager stops calling this window (only if it still holds this one, not a newer window) """
        manager = getattr(self._gui_root, 'toplevel_manager', None)
        if getattr(manager, 'prp_admin_win', None) is self:
            manager.prp_admin_win = None

    def _on_destroy(self, event):
        if event.widget is self:        # <Destroy> also comes for every child widget
            self._unregister()

    def destroy_win(self):
        try:
            for tab, _k in self._tabs:
                closing = getattr(tab, 'on_close', None)
                if callable(closing):
                    try:
                        closing()
                    except tk.TclError:
                        pass        # the tab's widgets are gone already: nothing left to stop there
                    except Exception as ex:     # noqa: BLE001 - one tab's close must not keep the window open
                        logger.error(f"PRP-Admin: closing tab {type(tab).__name__} failed: {ex!r}", exc_info=True)
        finally:
            core_queries_forget(self)       # PRIO 167: no prp.mon_text answer after this
            self._unregister()
            tk.Toplevel.destroy(self)

    def close(self):
        self.destroy_win()
