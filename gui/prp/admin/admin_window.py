"""
PRP-Admin-Fenster (Phase 5, DESIGN_PRP_ADMIN_GUI.md)

    links   Stationen (nur echte PRP-Verbindungen) + Anmelden/Abmelden
    rechts  Stationskopf (Rufzeichen, Statusleuchten, Zustand in Worten, Linkrate) + Tabs
    unten   Kanalstreifen: was auf diesem Link unterwegs ist und wartet, in Sekunden; offene Aufträge

Lebenszyklus wie die übrigen PoPT-Fenster: ToplevelManager.prp_admin_win, tasker() alle 250 ms,
destroy_win(). PRP-Antworten kommen im RX-Thread an und werden über den Admin-Client im
Tk-Thread ausgeliefert (client.poll()). Remote-Monitor-Pakete und PRP-Antworten (Login/Logout) reicht
der ToplevelManager im Tk-Thread über rem_mon_update() / gui_prp_response_handler() herein.
"""
import time
import tkinter as tk
from tkinter import ttk

from cfg.bundled import bundled
from cfg.constant import SERVICE_CH_START
from gui.guiMain.ui_access import core_query, has_query
from prp.prp_const import PRP_OPT_STATE_UPDATE, PRP_VER_ADMIN
from prp.prp_remote import PRPremote, PRP_RM_RESP_LOGIN, PRP_RM_RESP_LOGOUT
from prp.prp_admin.prpAdmin_client import get_admin_client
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

STATION_REFRESH_S = 1.0
STATUS_HOLD_S     = 20.0
LOGIN_WAIT_S      = 120.0
FAIL_SHOW_S       = 30.0       # so lange blinkt eine Leuchte nach abgelehnter Anmeldung / gescheitertem Handshake




def _ident_typ(ident) -> str:
    return str(getattr(ident, 'typ', '') or '')


def controls_remote(prp) -> bool:
    """
    Gehört diese Verbindung in die Stationsliste? Gesteuert wird immer von einer Sysop-Station aus.
    Maßgeblich ist die Kennung der Gegenstation - aus dem PRP-Handshake, sonst die, die sie beim
    Connect geschickt hat (CLI). Richtung und eigene CLI-Kennung täuschen beim Loopback.
    - Gegenstation ist keine Sysop-Station (Node ...): wir steuern sie -> zeigen
    - Gegenstation ist Sysop: nur zeigen, wenn wir selbst Sysop sind (Loopback MD2SAW > MD2SAW-1)
    - Gegenstation unbekannt (kein PoPT erkannt): nur zeigen, wenn wir Sysop sind
    """
    cli = getattr(prp, 'cli', None)
    get_own = getattr(cli, 'get_own_stat_identy', None)
    try:
        own_typ = _ident_typ(get_own()) if callable(get_own) else ''
    except (AttributeError, TypeError, ValueError):
        own_typ = ''
    try:
        remote = prp.prp_state_manager.get_remote('stat_identy')
    except AttributeError:
        remote = None
    rem_typ = _ident_typ(remote) or _ident_typ(getattr(cli, 'stat_identifier', None))
    if rem_typ:
        return rem_typ != 'SYSOP' or own_typ == 'SYSOP'
    return own_typ == 'SYSOP'


def user_channel(conn) -> bool:
    """ Only user channels 1 .. SERVICE_CH_START - 1; service channels (forward, node internal ...) never
        (user wish R41). Unknown channel -> no. """
    try:
        ch = int(getattr(conn, 'ch_index', 0))
    except (TypeError, ValueError):
        return False
    return 0 < ch < SERVICE_CH_START


def prp_capable(prp) -> bool:
    """ The station speaks PRP: handshake done or running, or its identity (handshake, else the one it sent at
        connect via the CLI) is PoPT. Errors -> no. """
    try:
        if prp.is_handshake or prp.prp_handshake.is_pending:
            return True
    except AttributeError:
        pass        # PRP stub without handshake state: decide by the identity below
    try:
        remote = prp.prp_state_manager.get_remote('stat_identy')
    except AttributeError:
        remote = None
    if remote is None:
        remote = getattr(getattr(prp, 'cli', None), 'stat_identifier', None)
    return str(getattr(remote, 'software', '') or '').startswith('PoPT')


def _signs(prp) -> bool:
    """ Admin-Anfragen an diese Station gehen signiert raus (Schlüssel da, Gegenstelle kann es) """
    try:
        from prp.prp_admin.prpAdmin_sig import remote_supports_sig
        return bool(prp.prp_auth.admin_sig.can_sign and
                    remote_supports_sig(prp.prp_state_manager.get_remote('stat_identy')))
    except (AttributeError, KeyError):
        return False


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
            self.iconbitmap(bundled('favicon.ico'))
        except tk.TclError:
            try:
                self.iconphoto(False, tk.PhotoImage(file=bundled('popt.png')))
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
        self._login_failed = 0.0
        self._hs_failed = 0.0
        self._hs_was_pending = False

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
        # S2: query prp.chan (DEV-PRP), the PRP uid of the channel; until R54 brings it in, read directly
        if has_query('prp.chan'):
            ch_id = int(getattr(self._gui_root, 'channel_index', 0) or 0)
            link = core_query(self._gui_root, 'prp.chan', ch_id=ch_id) if ch_id else None
            return str(link['uid']) if link and link.get('uid') else None
        try:
            conn = self._gui_root.get_conn()
        except (AttributeError, TypeError):
            return None
        if conn is not None and isinstance(getattr(conn, 'prp', None), PRPremote):
            return str(conn.prp.uid)
        return None

    def _all_prp(self):
        ph = self._gui_root.get_PH_mainGUI()
        if not hasattr(ph, 'connection_manager'):
            return {}
        res = {}
        for conn in ph.connection_manager.get_all_connections(with_null=True).values():
            prp = getattr(conn, 'prp', None)
            if not isinstance(prp, PRPremote):     # NetRom-L4 hat ein Dummy ohne Admin
                continue
            if not controls_remote(prp):
                continue
            if not user_channel(conn) or not prp_capable(prp):
                continue
            # Schlüssel ist die PRP-UID: beim Loopback haben beide Verbindungen dieselbe
            # Verbindungs-UID (eine hätte die andere verdrängt), die PRP-UID ist eindeutig
            # und ist auch die, mit der PRP Monitor-Daten und Antworten meldet.
            res[str(prp.uid)] = (conn, prp)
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
                if (tree.item(uid, 'text') != text or tree.item(uid, 'tags') != (state,)
                        or tuple(tree.item(uid, 'values')) != (ch,)):
                    tree.item(uid, text=text, values=(ch,), tags=(state,))
            else:
                tree.insert('', 'end', iid=uid, text=text, values=(ch,), tags=(state,))
        self._stations = {uid: prp for uid, (_c, prp) in found.items()}
        if self._prp is not None and (self._uid not in found or found[self._uid][1] is not self._prp):
            self._poll_client()     # station gone or replaced: report its jobs ended by 'link closed' first
        if found:
            self._st_empty.grid_remove()
        else:
            self._st_empty.grid(row=1, column=0, sticky='nw', pady=(4, 0))
            self._st_empty.lift()
        if self._uid in found and found[self._uid][1] is not self._prp:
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
        self._client = get_admin_client(self._prp) if self._prp is not None else None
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
        elif self._client is not None and self._client.remote_too_old():
            view = 'old'        # PRP_VER_ADMIN: it would answer no request - no tabs, say why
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
        elif view == 'old':
            self._empty_title.configure(text=tr('prpa_old_title'))
            self._empty_text.configure(text=tr('prpa_old_text').format(self._client.remote_version(),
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
            self._login_failed = 0.0
            if prp.cmd_login_request():
                self._login_sent = time.time()
            else:
                # nichts gesendet (meist kein Passwort hinterlegt): sagen, statt 120 s zu warten
                self.set_status(tr('prpa_login_no_pw').format(prp.to_call_str), 'danger')
        else:
            prp.cmd_logout()
            if self._client is not None:
                self._client.admin_ok = None
        self._update_header()

    # ======================================================================
    # Statusleuchten
    # ======================================================================
    def _update_lights(self, now):
        prp, client, lights = self._prp, self._client, self._lights
        if prp is None:
            lights.grid_remove()
            return
        lights.grid()
        rem = prp.get_rem_states
        own = prp.get_own_states
        try:
            pending_states = dict(prp.prp_state_manager.pending_states).get(PRP_OPT_STATE_UPDATE) or {}
        except AttributeError:
            pending_states = {}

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
        auth = getattr(prp, 'prp_auth', None)
        if self._login_sent and getattr(auth, 'login_refusal', '') == 'own_route':
            self._login_sent = 0.0
            self._login_failed = now
            self.set_status(tr('prpa_login_own_route'), 'danger')
        login_ok = bool(rem.get('login_ok'))
        waiting = bool(self._login_sent) and now - self._login_sent < LOGIN_WAIT_S and not login_ok
        if not prp.is_handshake:
            lights.set('login', 'off', tip=tr('prpa_led_login_off'))
        elif login_ok and client is not None and client.admin_ok is False:
            lights.set('login', 'danger', tip=tr('prpa_led_login_nack'))
        elif login_ok:
            lights.set('login', 'ready', tip=tr('prpa_led_login_signed' if _signs(prp) else 'prpa_led_login_ok'))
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
        stream = getattr(prp, 'prp_log_stream', None)
        if not prp.is_handshake or stream is None or not stream.remote_supports():
            lights.set('log', 'off', tip=tr('prpa_led_log_off'))
        elif any(k.startswith('log_') for k in list(pending_states)):
            lights.set('log', 'air', 'slow', tr('prpa_led_log_wait'))
        elif rem.get('log_stream') and login_ok:
            lights.set('log', 'ready', tip=tr('prpa_led_log_on'))
        else:
            lights.set('log', 'off', tip=tr('prpa_led_log_off'))

        # == Offen: Admin-Aufträge, Zustandsänderungen, Anmeldung
        jobs = sum(1 for j in client.get_jobs() if not j.is_final) if client is not None else 0
        open_items = jobs + (1 if pending_states else 0) + (1 if waiting else 0)
        if open_items:
            lights.set('pending', 'queued', 'slow', tr('prpa_led_pending').format(open_items))
        else:
            lights.set('pending', 'off', tip=tr('prpa_led_pending_none'))
        lights.tick()

    # ======================================================================
    # Daten vom ToplevelManager (Tk-Thread)
    # ======================================================================
    def monitor_history(self, uid):
        try:
            buf = self._gui_root.get_remote_monitor_pack_buffer().get(uid)
        except AttributeError:
            return []
        return list(buf) if buf else []

    def _is_selected_prp(self, remote_uid) -> bool:
        """ PRP meldet mit der UID der PRP-Instanz (bei eingehenden Verbindungen umgekehrt zur
        Verbindungs-UID); die Stationsliste führt dieselbe PRP-UID """
        if remote_uid is None or self._prp is None:
            return False
        return str(remote_uid) == str(self._prp.uid)

    def rem_mon_update(self, rem_mon_ax25conf, remote_uid):
        if self._is_selected_prp(remote_uid):
            self._monitor_tab().add_packet(rem_mon_ax25conf)

    def gui_prp_response_handler(self, response, remote_uid):
        if not self._is_selected_prp(remote_uid):
            return
        if response == PRP_RM_RESP_LOGIN:
            self._login_sent = 0.0
            if not self._prp.get_rem_state_by_key('login_ok'):
                self._login_failed = time.time()
                self.set_status(tr('prpa_login_refused'), 'danger')
        elif response == PRP_RM_RESP_LOGOUT:
            self._login_sent = 0.0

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
        if now - self._last_station_scan >= STATION_REFRESH_S:
            self._scan_stations()
        self._poll_client()
        self._update_view()
        self._update_header()
        self._update_lights(now)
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

    def _poll_client(self):
        if self._client is not None:
            for job in self._client.poll():
                if job.unchanged:
                    # Hash passte: nichts übertragen, die Anzeige stammt aus dem Cache
                    self.set_status(tr('prpa_unchanged').format(job.label), 'ready')

    def destroy_win(self):
        for tab, _k in self._tabs:
            closing = getattr(tab, 'on_close', None)
            if callable(closing):
                try:
                    closing()
                except tk.TclError:
                    pass
        try:
            self._gui_root.toplevel_manager.prp_admin_win = None
        except AttributeError:
            pass
        tk.Toplevel.destroy(self)

    def close(self):
        self.destroy_win()
