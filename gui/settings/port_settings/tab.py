"""
Port settings – one port tab (T5.2/T5.3).

Layout with grid and field groups instead of place(x, y). Which groups a port type shows and
what is saved comes from model.py; this module only builds widgets and moves values between
the widgets and the form dict. On a type change the body is built again from the form.

Public API (used by PortSettingsWin and GuiKissSettings, unchanged from the old PortSetTab):
    tab, port_setting, kiss_toplevel, set_vars_to_cfg(), need_reinit(), set_need_reinit(),
    disable_mcast(disable), is_multiport_master(), get_multiport_master()
New: errors (after set_vars_to_cfg), destroy_win().
"""
import copy
import tkinter as tk
from collections.abc import Mapping
from tkinter import ttk, messagebox
from tkinter.colorchooser import askcolor

from ax25.ax25_ports import PORT_TYPES     # names only: no port driver is loaded (R59)
from ax25.ax25_ports.telnet.config import TELNET_LIMITS, FIXED_PORT_PARAMS
from cfg.constant import DEF_PORT_MON_TX_COL, DEF_PORT_MON_BG_COL, DEF_PORT_MON_RX_COL, MULTI_CH_TNC_DEV
from cfg.popt_config import POPT_CFG  # noqa: F401  (cfg_tx without the main window writes this module's config)
from gui.settings.cfg_write import cfg_tx
from fnc.os_fnc import is_linux, is_macos
from cfg.default_config import getNew_station_cfg, getNew_port_cfg
from cfg.logger_config import logger
from fnc.str_fnc import get_strTab
from gui.settings.guiKISS_Settings import GuiKissSettings
from gui.settings.port_settings import model, mesh_model, direwolf_model, agw_model, device_model, protocol_model
from gui.settings.port_settings import link_model
from gui.settings.port_settings import axip_block_model
from gui.gui_classes.guiCL_tooltip import Tooltip
from gui.gui_classes.guiCL_scroll_notebook import ScrollNotebook
from gui.gui_classes import guiCL_wheel
from gui.gui_classes.guiCL_bind import trace_owned
from gui.gui_classes.guiCL_flow import FlowColumns
from gui.gui_classes.guiCL_info import info_icon, elide
from gui.settings.port_settings.common import show_state, state_color, text_colors
from gui.settings.port_settings import tnc2emu_model
from core.ext_process.direwolf_setup import instance_in_use, release_port_instance
from gui.settings import core_link
from gui.settings.port_settings.tnc2emu_views import Tnc2EmuView, FIELD_LABELS as TNC2EMU_LABELS
from gui.settings.cfg_source import LocalCfgSource

FIELD_LABELS = dict(txd='pset_txd', baud='pset_baud_timer', t2='pset_t2', t3='pset_t3', n2='pset_n2',
                    paclen='pset_paclen', maxframe='pset_maxframe', station='tn_station')
FIELD_LABELS.update({key: f'tn_lim_{key}' for key in TELNET_LIMITS})
FIELD_LABELS.update(mesh_model.FIELD_LABELS)
FIELD_LABELS.update(direwolf_model.FIELD_LABELS)
FIELD_LABELS.update(TNC2EMU_LABELS)
FIELD_LABELS.update(agw_model.FIELD_LABELS)
FIELD_LABELS.update(link_model.FIELD_LABELS)
FIELD_LABELS.update(axip_block_model.FIELD_LABELS)
FIELD_LABELS.update(device_model.FIELD_LABELS)
FIELD_LABELS.update(protocol_model.FIELD_LABELS)


# PRIO 17 P1b: groups shown in the PRP admin window (remote source). The others hold only keys the other
# station refuses remotely (device, address, type, stations, Telnet/Mesh/Direwolf/TNC2-EMU backends): they
# are not built, a 🔒 note says so; 'conn' is shown read only.
REMOTE_GROUPS = frozenset({'conn', 'param2', 'mcast', 'serial', 'kiss', 'ax25', 'colors'})
REMOTE_READ_ONLY = frozenset({'conn'})
_UNSET = object()            # GCV-13: a key the loaded config did not have
STATE_ASK_MS = 10000         # GCV-11: an unanswered state question is asked again after this at the latest


def _disable_all(widget):
    """ P1b: a read only frame (remote source) - every child that has a state """
    for child in widget.winfo_children():
        try:
            child.configure(state='disabled')
        except tk.TclError:  # expected: frames/labels without a 'state' option stay as they are
            pass
        _disable_all(child)


def _platform() -> str:
    if is_macos():
        return 'macos'
    if is_linux():
        return 'linux'
    return 'windows'


EXPERT_LABEL_WRAP = 220     # px: labels of the expert groups wrap here, so three groups fit side by side
EXPERT_RIGHT = 8            # px right of a widget in the expert groups (16 elsewhere)
# R82 Mac F11 (KOORDINATION>GUI-2-171): characters of a number field in the expert groups (7 elsewhere) - on aqua
# at +10 % the three columns needed 940 px of the 936 the tab has (1280x720), two were 151 px too high; the values
# there have at most 6 characters (86400, 3600.5: protocol_model.range_of)
EXPERT_ENTRY_WIDTH = 6
TYPE_HINT_WRAP = 520    # B25: the type change hint beside its button in the connection group
def short_label(text: str) -> str:
    """ 'Baud (for timers):' -> 'Baud:' (the bracket part goes to a tooltip); the label's own ':' / ' :' stays """
    head, sep, _rest = str(text).partition(' (')
    if not sep or not head.strip():
        return text
    return head.rstrip() + (' :' if str(text).rstrip().endswith(' :') else ':')


AX25_FIELD_RIGHT = 10       # px right of a field of the AX.25 group (R82 GUI-2-169: was 16, RU awdark 24 px too wide)
DW_HINT_WRAP = 520          # px: the Dire Wolf pin hint (one line) has at least this; a wider group gives more
DW_HINT_MARGIN = 40         # px of the AX.25 group's width the hint leaves free (padding, border)
AX25_ROW_PADY = 1           # px above / below each row of the AX.25 group (GUI-2-152 A1: 2 made it 10 px too high)
TN_WRAP = 360             # px: hints on the Telnet pages wrap here (two columns at 1280x720, themes +10 %, GUI-2>TELNET-1)
TN_LABEL_WRAP = 300       # px: labels of the Telnet limits wrap here (RU; less: too high in clam)
# room the protocol box takes around its expert groups (padding and border of the LabelFrame)
_PROTO_PAD = 30



# gap audit r53: (row, column) of the RNR courtesy fields in their expert group (protocol_model.EXPERT_RNR order)
RNR_GRID = ((0, 0), (1, 0), (1, 2), (2, 0), (2, 2), (3, 0), (3, 2))

def _text_chars(texts, font='TkTextFont') -> int:
    """ KOORDINATION>GUI-2-171 (Mac F11): the width in characters a combobox needs for its longest text, measured
        in its font - len() counts every letter as wide as '0' (the unit of width=) and made 'Port: statistics' of
        TELNET 10 px too wide on aqua at +10 %; one character of room for the field's own padding """
    import math
    import tkinter.font as tkfont
    texts = [str(text) for text in texts] or ['']
    try:
        named = tkfont.nametofont(font)
        unit = named.measure('0') or 1
        return max(1, math.ceil(max(named.measure(text) for text in texts) / unit) + 1)
    except (tk.TclError, RuntimeError):     # no Tk root yet: the count of letters as before
        return max(len(text) for text in texts)


class PortSetTab:
    def __init__(self, main_stt_win, new_settings, tabclt: ttk.Notebook, port_id: int, source=None):
        """ source: config source (gui/settings/cfg_source.py); None = this PoPT (POPT_CFG, running ports).
        A remote source (PRP admin, P1b) never writes: collect_remote() gives the new config. """
        self._main_cl = main_stt_win
        # R56: the running port comes from the core (settings.port_live over the main window's client)
        self._src = source if source is not None else LocalCfgSource(main_stt_win)
        self._remote = bool(getattr(self._src, 'remote', False))
        self._port_id = port_id
        self.kiss_toplevel = None
        self._get = lambda key: get_strTab(key, self._src.language())
        self._need_reinit = False
        self.errors = []
        self.port_setting: dict = new_settings
        self._is_new = port_id < 0
        self._mcast_locked = False          # another tab took the multicast port
        self._vars = {}
        self._body = None
        self._inner_nb = None           # 'General' | 'EAX.25 / DAMA' when the port has protocol fields
        self._telnet_views = []
        self._mesh_view = None
        self._dw_view = None
        self._tnc2emu_view = None

        port_nr = self.port_setting.get('parm_PortNr', -1)
        self._port_obj = self._src.port_obj(port_nr)
        # Multiport TNC: master ports to choose, slave of a master
        self._master_ids = self._src.multi_ch_master_ids()
        slave_of = self.port_setting.get('parm_kiss_multi_master', -1)
        self._choices = model.type_choices(list(PORT_TYPES), self._master_ids, slave_of)
        # Dual port: a secondary port shows no station list (and saves none, like before)
        self._dual_primary = self._src.dual_primary_of(port_nr)
        self._all_stat_cfgs = self._src.stat_cfgs()
        self._station_keys = list(self._all_stat_cfgs.keys())
        if self._remote:
            # the other station's calls of this port count as known (its station list is not loaded)
            self._station_keys += [call for call in self.port_setting.get('parm_StationCalls', []) or []
                                   if call not in self._station_keys]
        self._form = model.form_from_cfg(self.port_setting, _platform(), self._station_keys,
                                         station_list=self._dual_primary is None,
                                         ext_cfgs=getattr(self._src, 'ext_cfgs', list)())
        if self._is_new and not self._remote:
            self._type_defaults()

        self.tab = ttk.Frame(tabclt, padding=(10, 6))
        self.tab.columnconfigure(0, weight=1)
        self.tab.rowconfigure(1, weight=1)
        self.tab.bind('<Destroy>', self._on_destroy, add='+')
        self._build_header()
        self._error_label = ttk.Label(self.tab, anchor='w', justify='left', wraplength=960)
        self._error_label.grid(row=2, column=0, sticky='we', pady=(4, 0))
        # user 22.12. (settings without scroll bars): no scroll frame - the groups are on inner tabs that fit at
        # 1280x720 (R33 had a ScrollFrame here for DIREWOLF, AGWPE, KISS)
        self._host = ttk.Frame(self.tab)
        self._host.grid(row=1, column=0, sticky='nsew')
        self._host.columnconfigure(0, weight=1)
        self._host.rowconfigure(0, weight=1)
        self._proto_flow = None         # expert groups that wrap (guiCL_flow)
        self._proto_page = None
        self._build_body()
        # P1b: the start values of a remote tab, collected once (collect() fills in defaults; comparing
        # against this keeps those out of the changes)
        self._remote_base = self.collect_remote()[0] if self._remote else None
        # GCV-13 (KOORDINATION>GUI-323): OK writes only what the user changed. collect() normalizes (AXIP: baud
        # 115200, KISS from the type ...): a stored port that differs from that got rewritten - and restarted - by an
        # OK without any input. The form and its collected config as loaded are the base of every later save.
        self._load_form = self._load_cfg = self._load_setting = None
        if not self._remote and not self._is_new:
            self._take_load_base()

    # ================================================================== header
    def _build_header(self):
        head = ttk.Frame(self.tab)
        head.grid(row=0, column=0, sticky='we', pady=(0, 6))
        head.columnconfigure(4, weight=1)
        # short label, the long one as tooltip: the state on the right had too little room (RU 40 px at +10 %,
        # KOORDINATION>DIREWOLF-65)
        name_label = ttk.Label(head, text=self._get('port_name_short'))
        name_label.grid(row=0, column=0, sticky='w')
        Tooltip(name_label, self._get('port_cfg_port_name').rstrip(' :'))
        self._name_var = tk.StringVar(self.tab, value=self._form['name'])
        ttk.Entry(head, textvariable=self._name_var, width=6).grid(row=0, column=1, sticky='w', padx=(6, 18))
        ttk.Label(head, text=self._get('pset_type')).grid(row=0, column=2, sticky='w')
        self._type_var = tk.StringVar(self.tab, value=self._form['choice'])
        # as wide as the longest type (was 26 characters: ~90 px the state on the right needs, KOORDINATION>DIREWOLF-65)
        type_box = ttk.Combobox(head, textvariable=self._type_var, values=self._choices, state='readonly',
                                width=max([len(str(c)) for c in self._choices] + [10]) + 2)
        type_box.grid(row=0, column=3, sticky='w', padx=(6, 18))
        type_box.bind('<<ComboboxSelected>>', self._on_type_change)
        # the state takes the room that is left and is cut with … (full text as tooltip): with wider fonts
        # (DejaVu Sans on Debian, KOORDINATION 22.12.) it was 35 px too wide at 1280x720
        self._state_label = ttk.Label(head, anchor='e', width=1)
        self._state_label.grid(row=0, column=4, sticky='we')
        self._state_full = ''
        Tooltip(self._state_label, lambda: self._state_full)
        head.bind('<Configure>', lambda _e=None: self._fit_state(), add='+')
        self._head = head
        if self._remote:
            type_box.configure(state='disabled')        # the port type is set at the station only
            show_state(self._state_label, 'off', self._get('prpa_mask_remote_state'))
            self._state_full = self._state_label.cget('text')
            return
        self._show_port_state()

    def _fit_state(self):
        head, label = getattr(self, '_head', None), self._state_label
        try:
            if head is None or not label.winfo_exists() or not self._state_full:
                return
            x, _y, w, _h = head.grid_bbox(0, 0, 3, 0)
            elide(label, self._state_full, head.winfo_width() - x - w - 4)
        except tk.TclError:
            pass        # tab rebuilt or closed meanwhile

    def _show_port_state(self):
        """ header state; while the device restarts it follows the attempts (U2c B1, every 2 s) """
        label = self._state_label
        try:
            if not label.winfo_exists():
                return
        except tk.TclError:
            return
        unknown = self._state_unknown()
        tag, key = model.port_state(self._port_obj, self._is_new, unknown)
        show_state(label, tag, self._get(key).format(*model.port_state_args(self._port_obj)))
        self._state_full = label.cget('text')
        self._fit_state()
        if unknown:
            self._ask_port_state()
        if tag == 'wait':
            label.after(2000, self._show_port_state)

    def _state_unknown(self) -> bool:
        """ GCV-11: the core gave no answer for this port (remote GUI under load) """
        if self._port_obj is not None or self._is_new:
            return False
        known = getattr(self._src, 'state_unknown', None)
        return bool(callable(known) and known(self.port_setting.get('parm_PortNr', -1)))

    def _ask_port_state(self):
        """ GCV-11: asked again without waiting (never a blocking query from the Tk thread); one at a time,
        the 2 s round of a 'wait' state asks again while there is no answer """
        ask = getattr(self._src, 'ask_port_later', None)
        if getattr(self, '_asking_state', False) or not callable(ask):
            return

        def done(port):
            self._asking_state = False
            self._port_obj = port
            self._show_port_state()
        self._asking_state = bool(ask(self.port_setting.get('parm_PortNr', -1), done))
        if self._asking_state:
            self._state_label.after(STATE_ASK_MS, self._ask_timed_out)

    def _ask_timed_out(self):
        self._asking_state = False          # no answer at all (a lost one): the next round asks again

    # ================================================================== body
    def _kind(self) -> str:
        return model.kind_of(self._form['choice'])

    def _build_body(self, sync: bool = True):
        """ sync=False: the caller has just synced the form and set new values in it (type change);
        a second sync would write the old widget values back over them (MESHTASTIC>TELNET-2). """
        if self._body is not None:
            if sync:
                self._sync_form()
            for view in self._telnet_views:
                view.stop()
            self._telnet_views = []
            self._stop_mesh_view()
            self._stop_dw_view()
            self._body.destroy()
        self._tnc2emu_view = None
        self._vars = {}
        self._proto_flow = None
        self._proto_page = None
        self._inner_nb = None
        self._body = ttk.Frame(self._host)
        self._body.grid(row=0, column=0, sticky='nsew')
        groups = model.groups_of(self._form['choice'])
        if self._remote:
            hidden = set(groups) - REMOTE_GROUPS
            groups = set(groups) & REMOTE_GROUPS
            if hidden:
                ttk.Label(self._body, text=self._get('prpa_mask_locked_note'), wraplength=900, justify='left'
                          ).grid(row=1, column=0, columnspan=2, sticky='w', pady=(8, 0))
        if 'telnet' in groups:
            self._build_telnet_body(self._body, groups)
            return

        # user 22.12. (settings without scroll bars, approved sketch): one inner tab per group - connection, AX.25,
        # EAX.25 / DAMA, stations, monitor, Direwolf; each fits at 1280x720 / 1536x810 without a scroll frame
        self._body.columnconfigure(0, weight=1)
        self._body.rowconfigure(0, weight=1)
        # GUI-2-154: a tab row wider than the page (Direwolf with expert, RU / +10 %) pages with arrows instead of
        # being cut (ScrollNotebook, a ttk.Notebook otherwise)
        self._inner_nb = ScrollNotebook(self._body)
        self._inner_nb.grid(row=0, column=0, sticky='nsew')
        self._inner_pages = {}

        def page(key, title=None):
            """ title: text key of a shorter tab text than the group's (key stays the page's name) """
            frame = ttk.Frame(self._inner_nb, padding=(4, 6))
            frame.columnconfigure(0, weight=1)
            self._inner_nb.add(frame, text=self._get(title or key))
            self._inner_pages[key] = frame
            return frame

        if 'mesh' in groups:
            from gui.settings.port_settings.mesh_views import MeshSettingsView
            self._mesh_view = MeshSettingsView(self, self._body, groups, page=page)
            return
        if 'tnc2emu' in groups or 'conn' in groups:
            conn_page = page('pset_grp_conn')
            row = 0
            if 'tnc2emu' in groups:
                choices = tnc2emu_model.radio_port_choices(self._src.port_cfgs(),
                                                           self.port_setting.get('parm_PortNr', -1),
                                                           intern_label=self._get('t2e_radio_intern'))
                on_terminal = self._open_tnc_terminal if not self._is_new else None
                self._tnc_env_into_form()
                self._tnc2emu_view = Tnc2EmuView(conn_page, self._form['tnc2emu'], self._get, choices,
                                                 self.set_need_reinit, on_terminal=on_terminal,
                                                 tnc_parent=page('t2e_grp_tnc'),
                                                 live=tnc2emu_model.live_device(getattr(self, '_port_obj', None)))
                self._tnc2emu_view.frame.grid(row=row, column=0, sticky='nwe')
                row += 1
            if 'conn' in groups:
                conn = self._build_conn(conn_page, groups)
                conn.grid(row=row, column=0, sticky='nwe', pady=(0, 6))
                if self._remote:
                    _disable_all(conn)
        if 'ax25' in groups:
            ax25_page = page('pset_grp_ax25')
            self._build_ax25(ax25_page, groups).grid(row=0, column=0, sticky='nw')
            if 'direwolf' in groups and not self._is_new:
                # P99 (2) DEV-Direwolf: timing proposal from the port's own Dire Wolf measurements (no new tab)
                from gui.settings.port_settings.timing_advice_view import TimingAdviceView
                self._timing_view = TimingAdviceView(ax25_page, self)
                # below the AX.25 group, one line: three lines were 42-69 px too high (ws), beside it 32-69 px too
                # wide (vps fonts) - small room, +10 %
                self._timing_view.frame.grid(row=1, column=0, sticky='nwe', pady=(4, 0))
        if protocol_model.shows(groups):
            main = page('t2e_grp_protocol')
            # the expert groups on an inner tab of their own, shown while 'expert values' is on (reserve for
            # wider fonts, KOORDINATION 22.12.: with them on the EAX.25 tab it was 36 px too high at +10 %)
            self._proto_page = page('ptab_expert', 'port_tab_expert')       # short tab text (DIREWOLF-66)
            self._build_protocol(main, self._proto_page).grid(row=0, column=0, sticky='nwe')
            self._proto_page.bind('<Configure>', lambda e: self._reflow(e.width), add='+')
            self._show_proto_expert()
        if 'stations' in groups or 'colors' in groups:
            st_page = page('pset_grp_stations') if 'stations' in groups else None
            if st_page is not None:
                self._build_stations(st_page).grid(row=0, column=0, sticky='nw', pady=(0, 8))
            if 'colors' in groups:
                self._build_colors(page('mon_color')).grid(row=0, column=0, sticky='nw')
            if st_page is not None and 'colors' in groups:
                self._build_port_kind(st_page, row=1)
        if 'direwolf' in groups:
            from gui.settings.port_settings.direwolf_views import DirewolfView
            # program on one inner tab, state and log on the next (both together were ~85 px too high)
            prog = page('ptab_direwolf')
            # short tab texts: with the expert tab the 9 tabs were up to 88 px wider than the page (RU,
            # KOORDINATION>DIREWOLF-66); the groups on them keep the long titles
            gen = page('dw_grp_gen', 'dw_tab_gen')          # only in the mode 'PoPT writes the conf'
            status = page('dw_grp_status', 'dw_tab_status')
            status.rowconfigure(2, weight=1)

            def show_gen(on, nb=self._inner_nb):
                try:
                    nb.tab(gen, state='normal' if on else 'hidden')
                except tk.TclError:
                    pass        # notebook rebuilt meanwhile
            self._dw_view = DirewolfView(self, prog, status, 0, self._form['direwolf'], gen_page=gen,
                                         show_page=show_gen)

    def _reflow(self, width: int):
        """ the expert groups of EAX.25 / DAMA in as many columns as the inner tab is wide (guiCL_flow) """
        flow = self._proto_flow
        if flow is None or not width or width <= 1:
            return
        try:
            if flow.frame.winfo_exists():
                # on the expert tab the groups sit right on the page (padding 4 + 4); _PROTO_PAD is the frame of
                # the protocol box around them, there only (it cost the third column at +10 % fonts, 22.12.)
                on_tab = flow.frame.master is self._proto_page
                flow.reflow(width - 8 - (0 if on_tab else _PROTO_PAD))
        except tk.TclError:
            pass        # tab rebuilt or closed meanwhile

    def _open_tnc_terminal(self):
        """ TNC terminal window on this TNC2-EMU port (PRIO 35, DEV-TNC). """
        get_root = getattr(getattr(self._main_cl, 'setting_win_root', None), 'get_root_gui', None)
        if get_root is not None:
            from gui.tnc_term.term_win import open_tnc_term
            open_tnc_term(get_root(), self._port_id)

    def _var(self, name, cls, value):
        var = cls(self.tab, value=value)
        self._vars[name] = var
        return var

    # ------------------------------------------------------------------ connection
    def _build_conn(self, parent, groups):
        kind = self._kind()
        frame = ttk.LabelFrame(parent, text=self._get('pset_grp_conn'), padding=(10, 4))
        if kind in ('master', 'slave'):
            ttk.Label(frame, text=self._get('pset_slave_of').format(model.parse_multiport(self._form['choice']))
                      ).grid(row=0, column=0, sticky='w')
        else:
            p1_key, p2_key = model.PARAM_LABELS.get(kind, ('', ''))
            ttk.Label(frame, text=self._label(p1_key)).grid(row=0, column=0, sticky='w', pady=3)
            p1 = self._var('param1', tk.StringVar, self._form['param1'])
            if kind in ('serial', 'sixpack') and _platform() == 'windows':
                widget = ttk.Combobox(frame, textvariable=p1, width=8, values=[f'COM{x}' for x in range(1, 100)])
            else:
                widget = ttk.Entry(frame, textvariable=p1, width=28 if kind in ('tcp', 'axip') else 18)
            widget.grid(row=0, column=1, sticky='w', padx=(6, 18), pady=3)
            widget.bind('<KeyRelease>', self.set_need_reinit)
            # telnet: the group sits in half of the tab, the TCP port goes under the address (one row was up to
            # 76 px too wide at 1280x720 in FR/CZ/PT/IT/RU/UA/ES, test_telnet_settings_fit_langs)
            p2_row, p2_col = (1, 0) if kind == 'telnet' else (0, 2)
            if 'param2' in groups and p2_key:
                ttk.Label(frame, text=self._label(p2_key)).grid(row=p2_row, column=p2_col, sticky='w', pady=3)
                p2 = self._var('param2', tk.StringVar, self._form['param2'])
                entry = ttk.Entry(frame, textvariable=p2, width=8)
                entry.grid(row=p2_row, column=p2_col + 1, sticky='w', padx=(6, 0), pady=3)
                entry.bind('<KeyRelease>', self.set_need_reinit)
            if kind == 'telnet':
                self._bind_hint = ttk.Label(frame, wraplength=440, justify='left')
                self._bind_hint.grid(row=2, column=0, columnspan=4, sticky='w', pady=(4, 0))
                trace_owned(frame, p1, 'write', lambda *_a: self._show_bind_hint())
                self._show_bind_hint()
        extra = ttk.Frame(frame)
        extra.grid(row=3, column=0, columnspan=4, sticky='w', pady=(4, 0))
        col = 0
        if 'mcast' in groups:
            enabled, checked = self._mcast_values()
            var = self._var('mcast', tk.BooleanVar, checked)
            box = ttk.Checkbutton(extra, text=self._get('pset_mcast'), variable=var, command=self._on_mcast)
            box.configure(state='normal' if enabled and not self._mcast_locked else 'disabled')
            box.grid(row=0, column=col, sticky='w', padx=(0, 18))
            self._mcast_box = box
            col += 1
        if 'serial' in groups:
            ttk.Label(extra, text=self._get('pset_serial_flow')).grid(row=0, column=col, sticky='w', padx=(0, 6))
            col += 1
            for name, text in (('dtr', 'DTR'), ('rts', 'RTS'), ('xonxoff', 'XON/XOFF')):
                ttk.Checkbutton(extra, text=text, variable=self._var(name, tk.BooleanVar, self._form[name])
                                ).grid(row=0, column=col, sticky='w', padx=(0, 10))
                col += 1
        if device_model.GROUP_LINES in groups:
            form = self._device_form()
            box = ttk.Checkbutton(extra, text=self._get('t2e_serial_apply_lines'), command=self.set_need_reinit,
                                  variable=self._var('serial_apply_lines', tk.BooleanVar, form['serial_apply_lines']))
            box.grid(row=0, column=col, sticky='w', padx=(0, 10))
            Tooltip(box, self._get('t2e_serial_apply_lines_tip'))
            col += 1
        if 'kiss' in groups:
            ttk.Button(extra, text=self._get('pset_kiss_btn'), command=self._open_kiss_cfg_toplevel
                       ).grid(row=0, column=col, sticky='w', padx=(8, 0))
        if agw_model.GROUP in groups:
            self._build_agw(frame).grid(row=3, column=0, columnspan=4, sticky='w', pady=(4, 0))
        if device_model.GROUP_DEVICE in groups:
            self._build_device(frame, groups).grid(row=4, column=0, columnspan=4, sticky='w', pady=(4, 0))
        if device_model.GROUP_TNC in groups:
            self._build_tnc_probe(frame).grid(row=5, column=0, columnspan=4, sticky='w', pady=(4, 0))
        if groups & {link_model.GROUP_AXIP, link_model.GROUP_KERNEL}:
            self._build_link(frame, groups).grid(row=6, column=0, columnspan=4, sticky='w', pady=(4, 0))
        if device_model.GROUP_FORMAT in groups:
            self._build_serial_format(frame).grid(row=7, column=0, columnspan=4, sticky='w', pady=(4, 0))
        if getattr(self, '_type_hint', None):
            self._build_type_hint(frame).grid(row=8, column=0, columnspan=4, sticky='w', pady=(6, 0))
        return frame

    def _build_serial_format(self, parent):
        """ B25 (DEV-AX25 AX25>GUI-2-12): line format, RTS/CTS and write timeout of a serial TNC in one line
        (values: device_model; factory 8 N 1, no RTS/CTS, write timeout 0 = from the baud rate) """
        form = self._device_form()
        row = ttk.Frame(parent)
        tip = self._get('pset_serial_format_tip')
        col = 0
        for field, _key, _group, choices in device_model.CHOICE_FIELDS:
            label = ttk.Label(row, text=self._get(device_model.FIELD_LABELS[field]))
            label.grid(row=0, column=col, sticky='w', padx=(0, 4))
            box = ttk.Combobox(row, textvariable=self._var(field, tk.StringVar, form[field]), state='readonly',
                               width=_text_chars(choices), values=list(choices))
            box.grid(row=0, column=col + 1, sticky='w', padx=(0, 12))
            box.bind('<<ComboboxSelected>>', self.set_need_reinit)
            for widget in (label, box):
                Tooltip(widget, tip)
            col += 2
        box = ttk.Checkbutton(row, text='RTS/CTS', command=self.set_need_reinit,
                              variable=self._var('serial_rtscts', tk.BooleanVar, form['serial_rtscts']))
        box.grid(row=0, column=col, sticky='w', padx=(0, 12))
        Tooltip(box, self._get('pset_serial_rtscts_tip'))
        self._device_entry(row, 'serial_write_timeout', 0, col + 1, width=4)
        return row

    def _device_entry(self, row, field: str, r: int, c: int, width: int = 5, gap: int = 0, pady=0):
        """ B25: label + entry of a whole number of device_model (tooltip '<label key>_tip') """
        form = self._device_form()
        key = device_model.FIELD_LABELS[field]
        label = ttk.Label(row, text=self._get(key))
        label.grid(row=r, column=c, sticky='w', padx=(gap, 6), pady=pady)
        entry = ttk.Entry(row, width=width, textvariable=self._var(field, tk.StringVar, form[field]))
        entry.grid(row=r, column=c + 1, sticky='w', pady=pady)
        entry.bind('<KeyRelease>', self.set_need_reinit)
        for widget in (label, entry):
            Tooltip(widget, self._get(key + '_tip'))
        return entry

    def _build_type_hint(self, parent):
        """ B25 (DEV-AX25: suggest, never overwrite): a saved port changed its type and its channel access values
        differ from the factory values of the new type - a hint line with a button that takes them """
        hint = self._type_hint
        row = ttk.Frame(parent)
        names = {'parm_kiss_TXD': 'TXD', 'parm_kiss_Pers': 'Pers', 'parm_kiss_Slot': 'Slot', 'parm_kiss_Tail': 'Tail'}
        want = ' '.join(f'{names[k]} {v}' for k, v in hint['values'].items())
        have = ' '.join(f"{names[k]} {self.port_setting.get(k, '-')}" for k in hint['values'])
        ttk.Label(row, text=self._get('pset_type_access_hint').format(hint['type'], want, have),
                  wraplength=TYPE_HINT_WRAP, justify='left').grid(row=0, column=0, sticky='w', padx=(0, 8))
        ttk.Button(row, text=self._get('pset_type_access_apply'), command=self._take_type_values
                   ).grid(row=0, column=1, sticky='w')
        return row

    def _take_type_values(self):
        hint = getattr(self, '_type_hint', None)
        if not hint:
            return
        self.port_setting.update(hint['values'])
        self._type_hint = None
        self.set_need_reinit()
        self._build_body()

    def _link_form(self) -> dict:
        return self._form.setdefault('link', link_model.form_of(self.port_setting))

    def _build_link(self, parent, groups):
        """ U4: AXIP full duplex and watch, kernel foreign frames (values: link_model) """
        form = self._link_form()
        row = ttk.Frame(parent)
        if link_model.GROUP_AXIP in groups:
            for col, (field, _key) in enumerate(link_model.BOOL_FIELDS):
                box = ttk.Checkbutton(row, text=self._get(link_model.FIELD_LABELS[field]),
                                      variable=self._var(field, tk.BooleanVar, form[field]))
                box.grid(row=0, column=col, sticky='w', padx=(0, 18))
                Tooltip(box, self._get(link_model.FIELD_LABELS[field] + '_tip'))
            field = link_model.DUPE_FIELD[0]
            label = ttk.Label(row, text=self._get(link_model.FIELD_LABELS[field]))
            label.grid(row=0, column=2, sticky='w', padx=(0, 6))
            entry = ttk.Entry(row, width=4, textvariable=self._var(field, tk.StringVar, form[field]))
            entry.grid(row=0, column=3, sticky='w')
            ttk.Label(row, text='s').grid(row=0, column=4, sticky='w', padx=(3, 0))
            for widget in (label, entry):
                Tooltip(widget, self._get(link_model.FIELD_LABELS[field] + '_tip'))
            self._build_axip_block(row).grid(row=1, column=0, columnspan=5, sticky='w', pady=(4, 0))
        if link_model.GROUP_KERNEL in groups:
            field = link_model.KERNEL_FIELD[0]
            ttk.Label(row, text=self._get(link_model.FIELD_LABELS[field])).grid(row=0, column=0, sticky='w',
                                                                                padx=(0, 6))
            self._kernel_out_names = [(mode, self._get(label)) for mode, label in link_model.MODE_LABELS.items()]
            var = self._var(field, tk.StringVar, dict(self._kernel_out_names)[form[field]])
            box = ttk.Combobox(row, textvariable=var, state='readonly', width=16,
                               values=[text for _mode, text in self._kernel_out_names])
            box.grid(row=0, column=1, sticky='w')
            box.bind('<<ComboboxSelected>>', self.set_need_reinit)
            Tooltip(box, self._get(link_model.FIELD_LABELS[field] + '_tip'))
        return row

    def _axip_block_form(self) -> dict:
        return self._form.setdefault('axip_block', axip_block_model.form_of(self.port_setting))

    def _build_axip_block(self, parent):
        """ R46: AXIP block of a peer reachable only after its own transmission, and its three times (values:
        axip_block_model); the times are greyed out while the block is off """
        form = self._axip_block_form()
        labels = axip_block_model.FIELD_LABELS
        row = ttk.Frame(parent)
        field = axip_block_model.BOOL_FIELD[0]
        var = self._var(field, tk.BooleanVar, form[field])
        box = ttk.Checkbutton(row, text=self._get(labels[field]), variable=var)
        box.grid(row=0, column=0, sticky='w', padx=(0, 12))
        Tooltip(box, self._get(labels[field] + '_tip'))
        entries = []
        col = 1
        for field, _key, unit in axip_block_model.INT_FIELDS:
            label = ttk.Label(row, text=self._get(labels[field]))
            label.grid(row=0, column=col, sticky='w', padx=(0, 4))
            entry = ttk.Entry(row, width=5, textvariable=self._var(field, tk.StringVar, form[field]))
            entry.grid(row=0, column=col + 1, sticky='w')
            ttk.Label(row, text=unit).grid(row=0, column=col + 2, sticky='w', padx=(3, 12))
            for widget in (label, entry):
                Tooltip(widget, self._get(labels[field] + '_tip'))
            entries.append(entry)
            col += 3

        def grey(*_args):
            for entry in entries:
                entry.state(['!disabled'] if var.get() else ['disabled'])
        box.configure(command=grey)
        grey()
        return row

    def _device_form(self) -> dict:
        return self._form.setdefault('device', device_model.form_of(self.port_setting))

    def _build_device(self, parent, groups=()):
        """ R34: device restart after a loss (values: device_model); a TCP port also the connect timeout (TNC S2,
        R78) in a second line """
        form = self._device_form()
        row = ttk.Frame(parent)
        box = ttk.Checkbutton(row, text=self._get('t2e_dev_reconnect'), command=self._on_dev_reconnect,
                              variable=self._var('dev_reconnect', tk.BooleanVar, form['dev_reconnect']))
        box.grid(row=0, column=0, sticky='w', padx=(0, 18))
        Tooltip(box, self._get('t2e_dev_reconnect_tip'))
        ttk.Label(row, text=self._get('t2e_dev_backoff')).grid(row=0, column=1, sticky='w', padx=(0, 6))
        self._dev_backoff = ttk.Entry(row, width=5,
                                      textvariable=self._var('dev_backoff', tk.StringVar, form['dev_backoff']))
        self._dev_backoff.grid(row=0, column=2, sticky='w')
        self._dev_backoff.bind('<KeyRelease>', self.set_need_reinit)
        Tooltip(self._dev_backoff, self._get('t2e_dev_backoff_tip'))
        self._dev_backoff_state()
        if device_model.GROUP_TCP in groups:
            # R78 review (GUI-2): under 'longest pause' - the two numbers in one column, the checkbox column keeps its
            # width (the label is longer than 'Reopen device' in every language)
            ttk.Label(row, text=self._get('t2e_tcp_connect')).grid(row=1, column=1, sticky='w', padx=(0, 6),
                                                                    pady=(2, 0))
            entry = ttk.Entry(row, width=5, textvariable=self._var('tcp_connect', tk.StringVar, form['tcp_connect']))
            entry.grid(row=1, column=2, sticky='w', pady=(2, 0))
            entry.bind('<KeyRelease>', self.set_need_reinit)
            Tooltip(entry, self._get('t2e_tcp_connect_tip'))
        if device_model.GROUP_TCP_SEND in groups:       # B25: beside the connect timeout, no line of its own
            self._device_entry(row, 'tcp_send', 1, 3, gap=18, pady=(2, 0))
        if device_model.GROUP_KISS_WAIT in groups:      # B25: KISS serial, both waits in the second line
            self._device_entry(row, 'kiss_banner_wait', 1, 1, width=6, pady=(2, 0))
            self._device_entry(row, 'kiss_close_wait', 1, 3, width=6, gap=18, pady=(2, 0))
        return row

    def _build_tnc_probe(self, parent):
        """ PRIO 45a: probe the TNC when the port opens (values: device_model), last result of the running port """
        form = self._device_form()
        row = ttk.Frame(parent)
        box = ttk.Checkbutton(row, text=self._get('t2e_tnc_probe'), command=self._on_tnc_probe,
                              variable=self._var('tnc_probe', tk.BooleanVar, form['tnc_probe']))
        box.grid(row=0, column=0, sticky='w', padx=(0, 18))
        Tooltip(box, self._get('t2e_tnc_probe_tip'))
        self._tnc_exit_box = ttk.Checkbutton(row, text=self._get('t2e_tnc_probe_kiss_exit'),
                                             command=self.set_need_reinit,
                                             variable=self._var('tnc_probe_kiss_exit', tk.BooleanVar,
                                                                form['tnc_probe_kiss_exit']))
        self._tnc_exit_box.grid(row=0, column=1, sticky='w')
        Tooltip(self._tnc_exit_box, self._get('t2e_tnc_probe_kiss_exit_tip'))
        self._tnc_auto_box = ttk.Checkbutton(row, text=self._get('t2e_tnc_auto_kiss'), command=self.set_need_reinit,
                                             variable=self._var('tnc_auto_kiss', tk.BooleanVar, form['tnc_auto_kiss']))
        self._tnc_auto_box.grid(row=1, column=0, sticky='w', padx=(0, 18), pady=(2, 0))
        Tooltip(self._tnc_auto_box, self._get('t2e_tnc_auto_kiss_tip'))
        store = ttk.Checkbutton(row, text=self._get('t2e_tnc_store_ok'), command=self._on_tnc_store_ok,
                                variable=self._var('tnc_store_ok', tk.BooleanVar, form['tnc_store_ok']))
        store.grid(row=1, column=1, sticky='w', pady=(2, 0))
        Tooltip(store, self._get('t2e_tnc_store_ok_tip'))
        found = device_model.probe_text(getattr(self, '_port_obj', None))
        if found:
            ttk.Label(row, text=self._get('t2e_tnc_probe_found').format(found)).grid(
                row=2, column=0, columnspan=2, sticky='w', pady=(2, 0))
        self._tnc_exit_state()
        return row

    def _tnc_exit_state(self):
        var = self._vars.get('tnc_probe')
        if var is not None and getattr(self, '_tnc_exit_box', None) is not None:
            on = device_model.kiss_exit_enabled(dict(tnc_probe=var.get()))
            for box in (self._tnc_exit_box, getattr(self, '_tnc_auto_box', None)):
                if box is not None:
                    box.configure(state='normal' if on else 'disabled')

    def _on_tnc_store_ok(self):
        """ PRIO 45b: switching the consent on asks first (once per port, kept); switching it off takes it back """
        var = self._vars.get('tnc_store_ok')
        if var is not None and var.get():
            if not messagebox.askokcancel(self._get('t2e_tnc_store_ok'), self._get('t2e_tnc_store_ok_ask'),
                                          parent=self._main_cl):
                var.set(False)
                return
        self.set_need_reinit()

    def _on_tnc_probe(self):
        """ 45a (coordination): switching the probe on asks first, Cancel is the default: with a COMMAND
            character other than ^C a TAPR-like TNC could send the probe bytes """
        var = self._vars.get('tnc_probe')
        if var is not None and var.get():
            if not messagebox.askokcancel(self._get('t2e_tnc_probe'), self._get('t2e_tnc_probe_ask'),
                                          default=messagebox.CANCEL, parent=self._main_cl):
                var.set(False)
                self._tnc_exit_state()
                return
        self._tnc_exit_state()
        self.set_need_reinit()

    def _dev_backoff_state(self):
        var = self._vars.get('dev_reconnect')
        if var is not None and getattr(self, '_dev_backoff', None) is not None:
            on = device_model.backoff_enabled(dict(dev_reconnect=var.get()))
            self._dev_backoff.configure(state='normal' if on else 'disabled')

    def _on_dev_reconnect(self):
        self._dev_backoff_state()
        self.set_need_reinit()

    def _build_agw(self, parent):
        """ PRIO 39 G6: AGW port and flow control of an AGWPE-TCP port (values: agw_model) """
        form = self._form.setdefault('agw', agw_model.form_of(self.port_setting))
        row = ttk.Frame(parent)
        ttk.Label(row, text=self._get('t2e_agw_port')).grid(row=0, column=0, sticky='w', padx=(0, 6))
        port = ttk.Entry(row, textvariable=self._var('agw_port', tk.StringVar, form['agw_port']), width=5)
        port.grid(row=0, column=1, sticky='w', padx=(0, 18))
        port.bind('<KeyRelease>', self.set_need_reinit)
        Tooltip(port, self._get('t2e_agw_port_tip'))
        flow_var = self._var('agw_flow', tk.BooleanVar, form['agw_flow'])
        flow = ttk.Checkbutton(row, text=self._get('t2e_agw_flow'), variable=flow_var,
                               command=self._on_agw_flow)
        flow.grid(row=0, column=2, sticky='w', padx=(0, 10))
        Tooltip(flow, self._get('t2e_agw_flow_tip'))
        ttk.Label(row, text=self._get('t2e_agw_outstanding')).grid(row=0, column=3, sticky='w', padx=(0, 6))
        self._agw_out = ttk.Entry(row, width=4,
                                  textvariable=self._var('agw_outstanding', tk.StringVar, form['agw_outstanding']))
        self._agw_out.grid(row=0, column=4, sticky='w')
        Tooltip(self._agw_out, self._get('t2e_agw_flow_tip'))
        missing = agw_model.port_missing(getattr(self, '_port_obj', None))
        if missing:
            ttk.Label(row, text=self._get('t2e_agw_port_missing_hint').format(*missing)).grid(
                row=1, column=0, columnspan=5, sticky='w', pady=(2, 0))
        self._agw_out_state()
        return row

    def _agw_out_state(self):
        var = self._vars.get('agw_flow')
        if var is not None and getattr(self, '_agw_out', None) is not None:
            on = agw_model.outstanding_enabled(dict(agw_flow=var.get()))
            self._agw_out.configure(state='normal' if on else 'disabled')

    def _on_agw_flow(self):
        self._agw_out_state()
        self.set_need_reinit()

    def _label(self, key: str) -> str:
        if not key:
            return ''
        text = self._get(key)
        return text if text.endswith(':') else f'{text}:'

    def _show_bind_hint(self):
        var = self._vars.get('param1')
        if var is None:
            return
        tag, key = model.bind_hint(var.get())
        show_state(self._bind_hint, tag, self._get(key))

    def _mcast_values(self):
        if self._remote:
            return False, bool(self.port_setting.get('parm_axip_Multicast', False))
        mcast_id = self._src.mcast_port_id()
        return model.mcast_state(self.port_setting.get('parm_PortNr', -1), mcast_id,
                                 self.port_setting.get('parm_axip_Multicast', False))

    # ------------------------------------------------------------------ AX.25 parameters
    def _build_ax25(self, parent, groups=()):
        frame = ttk.LabelFrame(parent, text=self._get('pset_grp_ax25'), padding=(10, 4))
        # GUI-2-152 A1: the rows 1 px apart (pady 1, was 2) - with a PTT pin the page was 10 px too high at 1200x660
        # (clam, DE, +10 %; R81 list: classic 36, clam 10, awthemes 6)
        pady = AX25_ROW_PADY
        # user 22.12.: the long help texts as ⓘ tooltips (same string keys)
        # both ⓘ of row 1 in one cell of column 4: the PTT GPIO block below them uses the same column (1200 px wide
        # window: a column of its own made the AX.25 page 9 px too wide, KOORDINATION>DIREWOLF-43)
        icons = ttk.Frame(frame)
        icons.grid(row=1, column=4, sticky='w')
        info_icon(icons, self._get('port_cfg_std_parm')).pack(side=tk.RIGHT, padx=(4, 0))

        def label(key, row, col):
            ttk.Label(frame, text=self._label(key)).grid(row=row, column=col, sticky='w')

        def entry(name, row, col, width):
            widget = ttk.Entry(frame, textvariable=self._var(name, tk.StringVar, self._form[name]), width=width)
            widget.grid(row=row, column=col, sticky='w', padx=(6, AX25_FIELD_RIGHT), pady=pady)
            return widget

        label('pset_txd', 1, 0)
        entry('txd', 1, 1, 7)
        # R82 (GUI-2-169, vps awdark ES 48 px too wide at 1200 px): 'Baud (for timers):' set the width of column 2;
        # the part in brackets is the tooltip of label and field now (short_label)
        full = self._label('pset_baud_timer')
        baud_label = ttk.Label(frame, text=short_label(full))
        baud_label.grid(row=1, column=2, sticky='w')
        baud_text, baud_editable = model.baud_value(self._kind(), self.port_setting)
        if not baud_editable:
            self._form['baud'] = baud_text
        baud = entry('baud', 1, 3, 9)
        if short_label(full) != full:
            Tooltip(baud_label, full)
            Tooltip(baud, full)
        if not baud_editable:
            baud.configure(state='disabled')
        info_icon(icons, self._get('port_cfg_psd_txd')).pack(side=tk.LEFT)
        # R41 B-0465 / R42 B-0475, AX-HT1 (DEV-AX25): T1 at least / at most / random addition; label, help and unit
        # from the config schema; field, unit and ⓘ in one cell
        lang = self._src.language()

        def t1_field(field, row, col):
            texts = model.t1_texts(field, lang)
            ttk.Label(frame, text=f"{texts['label']}:").grid(row=row, column=col, sticky='w')
            cell = ttk.Frame(frame)
            cell.grid(row=row, column=col + 1, sticky='w', padx=(6, AX25_FIELD_RIGHT), pady=pady)
            width = 4 if field == 't1_jitter' else 7
            ttk.Entry(cell, textvariable=self._var(field, tk.StringVar, self._form[field]), width=width
                      ).pack(side=tk.LEFT)
            ttk.Label(cell, text=texts['unit']).pack(side=tk.LEFT, padx=(4, 0))
            info_icon(cell, texts['help']).pack(side=tk.LEFT, padx=(4, 0))

        t1_field('t1_min', 2, 0)
        t1_field('t1_max', 2, 2)
        # R83 N3 (KOORDINATION): carrier protection in row 2, column 4 (free there; a new row would not fit the page
        # at 1200x660); the button opens the state of every port and the release of a locked one. GCV-85: 3 digits
        # (0-600 s) and small gaps - with 4 and 4/6 px the page was 11 px too wide at 1200x660 (vps, de/nl/pt/ru/es)
        cell = self._carrier_cell = ttk.Frame(frame)
        cell.grid(row=2, column=4, columnspan=2, sticky='w', pady=pady)
        # R83 fit (KOORDINATION>GUI-2-195, vps/pi2 NL clam +10 %: 25 px too wide): side by side the cell widened
        # columns 4/5 to 282 px - only then the entry, s and the button go under the label (one line higher; stacked
        # always made the page 8 px too high on ws2, DE clam)
        entry_w = self._proto_widget(cell, 'carrier_max', 0, 0, pady=0, right=0, entry_width=3)
        unit = ttk.Label(cell, text='s')
        button = ttk.Button(cell, text=self._get('cg_btn'), style='Toolbutton', command=self.open_carrier)
        self._carrier_parts = (cell.grid_slaves(row=0, column=0), entry_w, unit, button)
        self._carrier_stacked = None
        self._carrier_layout(False)
        self._carrier_frame = frame
        widget = frame
        while widget is not None and not isinstance(widget, (tk.Tk, tk.Toplevel)):
            # the group is as wide as it asks for - the room shows in the frames around it (the page, the window)
            widget.bind('<Configure>', lambda e, w=widget: e.widget is w and self._carrier_fit(), add='+')
            widget = widget.master
        t1_field('t1_jitter', 3, 0)
        # gap audit R71: rule 7, T1 held on a foreign carrier (port switch, protocol form, tooltip: Dire Wolf DCD)
        hold = self._proto_widget(frame, 't1_hold_dcd', 3, 2, right=0)
        hold.grid_configure(columnspan=3)       # R82: column 4 is free in row 3 - it no longer widens columns 2/3
        label('pset_t2', 4, 0)
        self._t2_entry = entry('t2', 4, 1, 7)
        ttk.Checkbutton(frame, text=self._get('pset_t2_auto'),
                        variable=self._var('t2_auto', tk.BooleanVar, self._form['t2_auto']),
                        command=self._t2_auto_check).grid(row=4, column=2, columnspan=2, sticky='w')
        self._t2_auto_check()
        label('pset_t3', 5, 0)
        entry('t3', 5, 1, 7)
        label('pset_n2', 5, 2)
        entry('n2', 5, 3, 5)
        label('pset_paclen', 6, 0)
        # C4 (CORE>GUI-55): beside PacLen its automatic upper bound; the range text of PacLen in an ⓘ
        cell = ttk.Frame(frame)
        cell.grid(row=6, column=1, sticky='w', padx=(6, AX25_FIELD_RIGHT), pady=2)
        ttk.Entry(cell, textvariable=self._var('paclen', tk.StringVar, self._form['paclen']), width=7
                  ).pack(side=tk.LEFT)
        info_icon(cell, self._get('port_cfg_pac_len')).pack(side=tk.LEFT, padx=(4, 0))
        texts = model.paclen_auto_texts(lang)
        ttk.Label(frame, text=f"{texts['label']}:").grid(row=6, column=2, sticky='w')
        cell = self._paclen_auto_cell = ttk.Frame(frame)
        cell.grid(row=6, column=3, sticky='w', padx=(6, AX25_FIELD_RIGHT), pady=2)
        ttk.Entry(cell, textvariable=self._var('paclen_auto_max', tk.StringVar, self._form['paclen_auto_max']),
                  width=4).pack(side=tk.LEFT)
        info_icon(cell, texts['help']).pack(side=tk.LEFT, padx=(4, 0))
        label('pset_maxframe', 7, 0)
        ttk.Combobox(frame, textvariable=self._var('maxframe', tk.StringVar, self._form['maxframe']),
                     values=[str(x) for x in range(1, 8)], state='readonly', width=4
                     ).grid(row=7, column=1, sticky='w', padx=(6, AX25_FIELD_RIGHT), pady=pady)
        ttk.Checkbutton(frame, text=self._get('pset_maxframe_auto'),
                        variable=self._var('maxframe_auto', tk.BooleanVar, self._form['maxframe_auto'])
                        ).grid(row=7, column=2, columnspan=2, sticky='w')
        if protocol_model.dcd_shows(groups):
            self._build_dcd(frame, 8)
        return frame

    def _carrier_layout(self, stacked: bool):
        """ the carrier cell side by side (label, entry, s, button in one row) or entry, s, button under the label """
        if stacked == self._carrier_stacked:
            return
        self._carrier_stacked = stacked
        labels, entry_w, unit, button = self._carrier_parts
        for widget in labels:
            widget.grid_configure(row=0, column=0, columnspan=3 if stacked else 1)
        row, col = (1, 0) if stacked else (0, 1)
        entry_w.grid_configure(row=row, column=col, padx=(0, 0) if stacked else (6, 0))
        unit.grid(row=row, column=col + 1, sticky='w', padx=(2, 0))
        button.grid(row=row, column=col + 2, sticky='w', padx=(2, 0))

    def _carrier_fit(self):
        """ stacked while a frame around the AX.25 group (page, window) is narrower than it asks for; back side by
        side only when every one of them has the width stacking saved to spare. The choice depends on the widths
        alone and switching back needs that margin - stacking cannot make it switch back (no <Configure> loop,
        GUI-2-200) """
        frame = getattr(self, '_carrier_frame', None)
        if frame is None or not getattr(self, '_carrier_parts', None):
            return
        try:
            chain, widget = [], frame
            while widget is not None and not isinstance(widget, (tk.Tk, tk.Toplevel)):
                chain.append(widget)
                widget = widget.master
            if widget is not None:
                chain.append(widget)
            if any(w.winfo_width() <= 1 for w in chain):
                return                  # not laid out yet
            spare = min(w.winfo_width() - w.winfo_reqwidth() for w in chain)
            if not self._carrier_stacked:
                if spare < -1:
                    self._carrier_side_w = frame.winfo_reqwidth()
                    self._carrier_layout(True)
            else:
                gain = getattr(self, '_carrier_side_w', 0) - frame.winfo_reqwidth()
                if spare >= gain + 2:
                    self._carrier_layout(False)
        except tk.TclError:
            return

    def open_carrier(self):
        """ R83 N3: the dialog with the carrier protection of every port (carrier_views) -> the dialog """
        from gui.settings.port_settings import carrier_views
        return carrier_views.open_dialog(self._carrier_cell, self._get, self._main_cl)

    def _build_dcd(self, frame, row):
        """ P99 B: source "channel busy" (Dire Wolf's DCD lines, a GPIO input, off) and the GPIO values, shown only
            with 'gpio'. Not Dire Wolf's own DCD output (direwolf_model dcd_gpio) """
        line = ttk.Frame(frame)
        line.grid(row=row, column=0, columnspan=6, sticky='w', pady=(4, 0))
        self._proto_widget(line, 'dcd_source', 0, 0, right=12)
        # two lines: one was too wide at 1280x720 with 10 % wider fonts (NL, DE); the second only with 'gpio'
        box = self._dcd_box = ttk.Frame(line)
        box.grid(row=0, column=2, sticky='w')
        self._proto_widget(box, 'dcd_pin', 0, 0, right=0)
        box2 = self._dcd_box2 = ttk.Frame(line)
        box2.grid(row=1, column=0, columnspan=3, sticky='w')
        self._proto_widget(box2, 'dcd_active_low', 0, 0, right=12)
        self._proto_widget(box2, 'dcd_debounce', 0, 2, right=8)
        self._proto_widget(box2, 'dcd_hold', 0, 4, right=0)
        # Dire Wolf's pins, also of an own direwolf.conf (ext.dw_gpio_pins, slow): unknown is a hint, never 'free'
        # GUI-2-152 A1: one line, cut with … to the group's width; the whole sentence (with the core's reason) is
        # its tooltip - two lines at 520 px made the AX.25 page 24-36 px too high at 1200x660 (classic, +10 %)
        self._dw_hint = ttk.Label(box2, justify='left')
        self._dw_hint.grid(row=1, column=0, columnspan=6, sticky='w')
        self._dw_hint_full = ''
        self._dw_hint_room = DW_HINT_WRAP
        self._dw_hint_tip = Tooltip(self._dw_hint, '')
        frame.bind('<Configure>', lambda e: self._fit_dw_hint(int(e.width) - DW_HINT_MARGIN), add='+')
        self._build_ptt(frame)
        self._dw_report = None
        self._ask_dw_report()
        self._dcd_state()

    def _build_ptt(self, frame):
        """ R79 S2: the radio's PTT line on a GPIO input as the TX confirmation (pin -1 = off); the other values
            only with a pin. Greyed when the port's managed Dire Wolf keys the PTT through GPIO itself.
            KOORDINATION>DIREWOLF-38: right of the rows, not a line of its own under the DCD source (that made the
            page 12 px too high: ws, classic, +10 %); in the column of the ⓘ of row 1 (DIREWOLF-43: a column of its
            own was 9 px too wide in the 1200 px window); DIREWOLF-44: four rows from T2 on (free in this column),
            the debounce label over its entry - side by side, with a pin set, FR/PT were up to 29 px too wide """
        ptt = ttk.Frame(frame)
        ptt.grid(row=4, column=4, rowspan=4, sticky='nw')
        # narrow (FR was 45 px too wide with label and pin side by side): the label over both columns, the pin
        # and its polarity in the second row, debounce in the third
        pin = self._proto_widget(ptt, 'ptt_pin', 0, 0, right=0)
        for widget in ptt.grid_slaves(row=0, column=0):
            widget.grid_configure(columnspan=2)
        pin.grid_configure(row=1, column=0, padx=(0, 4))
        pin.configure(width=4)                  # -1 .. 511; debounce 0 .. 1000: 4 digits (DIREWOLF-43, 1200 px)
        low = self._proto_widget(ptt, 'ptt_active_low', 1, 1, right=0)
        debounce = self._proto_widget(ptt, 'ptt_debounce', 2, 0, right=0)
        # the label over both columns, the entry under it (under the pin): side by side it was the widest row
        deb_label = ptt.grid_slaves(row=2, column=0)
        for widget in deb_label:
            widget.grid_configure(columnspan=2)
        debounce.grid_configure(row=3, column=0, padx=(0, 4))
        debounce.configure(width=4)
        self._ptt_more = [low, debounce] + deb_label
        var = self._vars.get('p_ptt_pin')
        if var is not None:
            trace_owned(ptt, var, 'write', lambda *_a: self._ptt_state())
        ext = getattr(getattr(self, '_src', None), 'ext_cfgs', list)()
        if protocol_model.ptt_dw_keys_gpio(self.port_setting, ext):
            for child in ptt.winfo_children():
                if isinstance(child, (ttk.Entry, ttk.Checkbutton)):
                    child.configure(state='disabled')
            Tooltip(ptt, self._get('t2e_err_ptt_dw'))
        self._ptt_state()

    def _ptt_state(self):
        more = getattr(self, '_ptt_more', None)
        if not more:
            return
        self._sync_protocol()
        on = protocol_model.ptt_gpio_on(self._protocol_form(), self.port_setting)     # F1: a masked pin
        for widget in more:
            if on:
                widget.grid()
            else:
                widget.grid_remove()

    def _ask_dw_report(self):
        """ P99 B: the core's ext.dw_gpio_pins once per tab, again after a failure when GPIO is chosen again. A slow
            query: asked asynchronously (core_query_then, its answer is job_done.result - test_gui_slow_query_async);
            until it is there the hint says the pins are not checked yet, saving checks without them """
        self._dw_report = None

        def done(ok, error, answer=None):
            self._dw_report = answer if ok and isinstance(answer, Mapping) else str(error or core_link.NO_CORE)
            self._show_dw_hint()
        if not core_link.query_then(self._main_cl, 'ext.dw_gpio_pins', done):
            self._dw_report = core_link.NO_CORE     # not sent: no client / collector (a refusal comes in done)
        self._show_dw_hint()

    def _fit_dw_hint(self, room=None):
        """ the hint in one line: cut with … to room px (the group's width), the whole text in the tooltip """
        label = getattr(self, '_dw_hint', None)
        if label is None:
            return
        if room is not None:
            self._dw_hint_room = max(DW_HINT_WRAP, room)
        full = getattr(self, '_dw_hint_full', '')
        try:
            elide(label, full, self._dw_hint_room)
            self._dw_hint_tip.set_text(full)
        except tk.TclError:
            pass

    def _show_dw_hint(self):
        label = getattr(self, '_dw_hint', None)
        if label is None:
            return
        tag, key, args = protocol_model.dw_report_hint(self._dw_report)
        show_state(label, tag, self._get(key).format(*args) if key else '')
        try:
            self._dw_hint_full = str(label.cget('text'))      # symbol + sentence, as show_state set it
        except tk.TclError:
            return
        self._fit_dw_hint()

    def _dcd_state(self):
        box = getattr(self, '_dcd_box', None)
        if box is None:
            return
        self._sync_protocol()
        on = protocol_model.dcd_gpio_on(self._protocol_form())
        for widget in (box, self._dcd_box2):
            if on:
                widget.grid()
            else:
                widget.grid_remove()
        was_on, self._dcd_was_on = getattr(self, '_dcd_was_on', on), on
        if on and not was_on and isinstance(getattr(self, '_dw_report', None), str):
            self._ask_dw_report()               # failed before: ask again when GPIO is chosen anew

    # ------------------------------------------------------------------ EAX.25 / DAMA (R35)
    def _protocol_form(self) -> dict:
        form = self._form.setdefault('protocol', protocol_model.form_of(self.port_setting))
        if 'expert_open' not in form:
            form['expert_open'] = protocol_model.expert_changed(self.port_setting)
        return form

    def _proto_widget(self, parent, field, row, col, stacked=False, pady=2, wrap=0, right=16, entry_width=7):
        """ label + widget of one protocol field at (row, col); tooltip from the schema help.
            stacked: a choice under its label (row + 1), so the group stays narrow; pady: space above and below;
            wrap: the label wraps at this many px (0: never); right: space right of the widget """
        form = self._protocol_form()
        typ = protocol_model.type_of(field)
        tip = self._get(f't2e_{field}_tip')
        if typ == 'bool':
            widget = ttk.Checkbutton(parent, text=self._get(f't2e_{field}'), command=self._on_protocol,
                                     variable=self._var(f'p_{field}', tk.BooleanVar, form[field]))
            widget.grid(row=row, column=col, columnspan=2, sticky='w', padx=(0, right), pady=pady)
        else:
            ttk.Label(parent, text=self._label(f't2e_{field}'), wraplength=wrap, justify=tk.LEFT).grid(
                row=row, column=col, sticky='w', pady=pady)
            if typ == 'choice':
                names = [self._get(f't2e_{field}_{value}') for value in protocol_model.CHOICES[field]]
                var = self._var(f'p_{field}', tk.StringVar, names[protocol_model.CHOICES[field].index(form[field])])
                widget = ttk.Combobox(parent, textvariable=var, values=names, state='readonly', width=20)
                widget.bind('<<ComboboxSelected>>', self._on_protocol)
            else:
                width = 24 if typ == 'list' else entry_width
                widget = ttk.Entry(parent, width=width,
                                   textvariable=self._var(f'p_{field}', tk.StringVar, form[field]))
                widget.bind('<KeyRelease>', self.set_need_reinit)
            if stacked and typ == 'choice':
                widget.grid(row=row + 1, column=col, columnspan=2, sticky='w', padx=(0, right), pady=(0, pady))
            else:
                widget.grid(row=row, column=col + 1, sticky='w', padx=(6, right), pady=pady)
        Tooltip(widget, tip)
        return widget

    def _build_protocol(self, parent, expert_parent=None):
        """ R35: EAX.25 and DAMA; fine values behind the expert switch (values: protocol_model).
        expert_parent: frame of the inner tab for the expert groups (user 22.12.); without it below the switch """
        form = self._protocol_form()
        # on its own tab now: the tab carries the title, a LabelFrame would only repeat it (and cost a line)
        frame = ttk.Frame(parent, padding=(10, 0))
        self._proto_main = frame
        self._proto_widgets = {}
        for row, (field, _key) in enumerate(protocol_model.MAIN[:2]):
            self._proto_widgets[field] = self._proto_widget(frame, field, row, 0)
        self._proto_widgets['dama_masters'] = self._proto_widget(frame, 'dama_masters', 1, 2)
        self._proto_widgets['dama_master'] = self._proto_widget(frame, 'dama_master', 2, 0)
        self._dama_master_hint = ttk.Label(frame, wraplength=520, justify='left')
        self._dama_master_hint.grid(row=3, column=0, columnspan=4, sticky='w')
        # gap audit r53 (KOORDINATION>GUI-2-66 point 4): RNR courtesy on the main page (the expert page is full)
        rnr = ttk.LabelFrame(frame, text=self._get('t2e_grp_rnr'), padding=(6, 2))
        rnr.grid(row=6, column=0, columnspan=4, sticky='w', pady=(8, 0))
        for field, (row, col) in zip((f for f, _k in protocol_model.EXPERT_RNR), RNR_GRID):
            self._proto_widgets[field] = self._proto_widget(rnr, field, row, col, pady=1)
        expert_var = self._var('p_expert', tk.BooleanVar, form['expert_open'])
        ttk.Checkbutton(frame, text=self._get('t2e_proto_expert'), variable=expert_var,
                        command=self._show_proto_expert).grid(row=4, column=0, columnspan=4, sticky='w', pady=(4, 0))
        # GUI>AX25-12 order; with three columns the tall DAMA master group keeps its column, Acknowledge and the
        # UI gateway fill the gaps below; narrower: two columns or one (user report 1536x810)
        self._proto_flow = FlowColumns(frame if expert_parent is None else expert_parent, max_cols=3)
        self._proto_expert = self._proto_flow.frame
        for col, (title, fields) in enumerate((('t2e_grp_eax', protocol_model.EXPERT_EAX),
                                               ('t2e_grp_dama_slave', protocol_model.EXPERT_SLAVE),
                                               ('t2e_grp_dama_master', protocol_model.EXPERT_MASTER),
                                               ('t2e_grp_ack', protocol_model.EXPERT_ACK),
                                               ('t2e_grp_gateway', protocol_model.EXPERT_GW),
                                               ('t2e_grp_digi', protocol_model.EXPERT_DIGI))):
            sub = self._proto_flow.add(ttk.LabelFrame(self._proto_expert, text=self._get(title), padding=(6, 2)))
            # R42 fit: two columns were up to 60 px too high at 1280x720 (themes classic/clam, +10 %), three were
            # too wide in PL/RU/UA (up to 1173 px): labels wrap at EXPERT_LABEL_WRAP, rows 1 px apart, and
            # 'Acknowledge' with its choice under the label (beside it the group was 388-428 px wide)
            stacked = title == 't2e_grp_ack'
            row = 0
            for field, _key in fields:
                # R51: 8 px right instead of 16 - with DejaVu (vps) RU was 6 px short of three columns in
                # clam/classic (two were 93 px too high); a narrower label wrap cost Noto a line instead
                self._proto_widgets[field] = self._proto_widget(sub, field, row, 0, stacked=stacked, pady=1,
                                                                wrap=EXPERT_LABEL_WRAP, right=EXPERT_RIGHT,
                                                                entry_width=EXPERT_ENTRY_WIDTH)
                row += 2 if stacked and protocol_model.type_of(field) == 'choice' else 1
        self._proto_flow.reflow(10 ** 6)     # all side by side until the first _reflow() knows the width
        self._show_proto_expert()
        self._protocol_state()
        return frame

    def _show_proto_expert(self):
        var = self._vars.get('p_expert')
        if var is None:
            return
        self._protocol_form()['expert_open'] = bool(var.get())
        on_tab = self._proto_expert.master is not getattr(self, '_proto_main', None)
        if var.get():
            self._proto_expert.grid(row=0 if on_tab else 5, column=0, columnspan=4, sticky='nw',
                                    pady=(0 if on_tab else 4, 0))
        else:
            self._proto_expert.grid_remove()
        nb, page = self._inner_nb, self._proto_page
        if nb is not None and page is not None and on_tab:
            try:
                nb.tab(page, state='normal' if var.get() else 'hidden')
            except tk.TclError:
                pass        # notebook rebuilt meanwhile
        page = self._proto_page
        if page is not None and page.winfo_width() > 1:
            self.tab.after_idle(self._reflow, page.winfo_width())

    def _protocol_state(self):
        """ EAX is off on a DAMA master port, the master is off with a slave mode: say so under the switch """
        if getattr(self, '_dama_master_hint', None) is None:
            return
        self._sync_protocol()
        form = self._protocol_form()
        if form['dama_master'] and not protocol_model.dama_master_effective(form):
            show_state(self._dama_master_hint, 'wait', self._get('t2e_dama_master_slave_wins'))
        elif form['dama_master']:
            show_state(self._dama_master_hint, 'wait', self._get('t2e_dama_master_on'))
        else:
            show_state(self._dama_master_hint, 'off', '')

    def _on_protocol(self, _event=None):
        self._protocol_state()
        self._dcd_state()
        self.set_need_reinit()

    def _sync_protocol(self):
        form = self._form.get('protocol')
        if form is None:
            return
        for field, _key in protocol_model.FIELDS:
            var = self._vars.get(f'p_{field}')
            if var is None:
                continue
            typ = protocol_model.type_of(field)
            if typ == 'bool':
                form[field] = bool(var.get())
            elif typ == 'choice':
                names = [self._get(f't2e_{field}_{value}') for value in protocol_model.CHOICES[field]]
                text = var.get()
                if text in names:
                    form[field] = protocol_model.CHOICES[field][names.index(text)]
            else:
                form[field] = var.get()

    def _dcd_errors(self, tx) -> list:
        """ P99 B: the GPIO DCD pin against the automation GPIO, Dire Wolf's PTT/DCD pins and the other ports
            (protocol_model.dcd_pin_errors; nothing is switched) """
        try:
            return protocol_model.dcd_pin_errors(
                self.port_setting.get('parm_PortNr', -1), self._protocol_form(), self.port_setting,
                tx.get_port_CFGs(), tx.get_gpio_cfg(), tx.get_automation_rules_cfg(), tx.get_ext_process_cfg(),
                get=self._get, dw_report=getattr(self, '_dw_report', None))
        except Exception as ex:     # noqa: BLE001 - a config not readable: the core checks again at its start
            logger.warning(f'port settings: GPIO DCD pin not checked: {ex!r}')
            return []

    def _ptt_errors(self, tx) -> list:
        """ R79 S2: the GPIO PTT pin, checked as the DCD pin (protocol_model.ptt_pin_errors) """
        try:
            return protocol_model.ptt_pin_errors(
                self.port_setting.get('parm_PortNr', -1), self._protocol_form(), self.port_setting,
                tx.get_port_CFGs(), tx.get_gpio_cfg(), tx.get_automation_rules_cfg(), tx.get_ext_process_cfg(),
                get=self._get, dw_report=getattr(self, '_dw_report', None))
        except Exception as ex:     # noqa: BLE001 - a config not readable: the core checks again at its start
            logger.warning(f'port settings: GPIO PTT pin not checked: {ex!r}')
            return []

    def _t2_auto_check(self):
        var = self._vars.get('t2_auto')
        if var is not None:
            self._t2_entry.configure(state='disabled' if var.get() else 'normal')

    # ------------------------------------------------------------------ stations
    def _build_stations(self, parent):
        frame = ttk.LabelFrame(parent, text=self._get('pset_grp_stations'), padding=(10, 6))
        self._station_vars = {}
        if self._dual_primary is not None:
            ttk.Label(frame, text=self._get('pset_dual_secondary').format(
                self.port_setting.get('parm_PortNr', -1), self._dual_primary), wraplength=360, justify='left'
            ).grid(row=0, column=0, sticky='w')
            return frame
        if not self._station_keys:
            ttk.Label(frame, text=self._get('pset_no_stations'), wraplength=360, justify='left'
                      ).grid(row=0, column=0, sticky='w')
            return frame
        for index, call in enumerate(self._station_keys):
            var = tk.BooleanVar(self.tab, value=call in self._form['stations'])
            self._station_vars[call] = var
            ttk.Checkbutton(frame, text=call, variable=var).grid(row=index % 4, column=index // 4, sticky='w',
                                                                padx=(0, 16), pady=2)
        return frame

    # ------------------------------------------------------------------ monitor colours
    def _build_port_kind(self, parent, row):
        """ PRIO 43: 'port counts as' auto/radio/IP - statistics only, never remote (DEV-Config, port.stat) """
        if self._remote:
            return None
        lang = self._src.language()
        texts = model.port_kind_texts(lang)
        self._port_kind_choices = model.port_kind_choices(self._form['choice'], self.port_setting, lang)
        shown = dict(self._port_kind_choices)
        frame = ttk.LabelFrame(parent, text=texts['group'], padding=(10, 4))
        frame.grid(row=row, column=0, sticky='we', pady=(8, 0))
        ttk.Label(frame, text=texts['label']).grid(row=0, column=0, sticky='w', padx=(0, 6))
        var = self._var('port_kind', tk.StringVar, shown[self._form.get('port_kind', 'auto')])
        texts_shown = [text for _value, text in self._port_kind_choices]
        ttk.Combobox(frame, textvariable=var, state='readonly', values=texts_shown,
                     width=_text_chars(texts_shown)).grid(row=0, column=1, sticky='w')
        # the explanation behind ⓘ: as a grey line it cut the stations tab of TELNET by 17 px at +10 % (22.12.)
        info_icon(frame, texts['help']).grid(row=0, column=2, sticky='w', padx=(6, 0))
        return frame

    def _build_colors(self, parent):
        frame = ttk.LabelFrame(parent, text=self._get('mon_color'), padding=(10, 6))
        buttons = ttk.Frame(frame)
        buttons.grid(row=0, column=0, sticky='nw', padx=(0, 10))
        for text, which in (('TX', 'TX'), ('RX', 'RX'), (self._get('pset_bg'), 'BG')):
            ttk.Button(buttons, text=text, width=12, command=lambda w=which: self._choose_color(w)
                       ).pack(anchor='w', pady=1)
        self._color_preview = tk.Text(frame, height=3, width=30, font='TkFixedFont', relief='flat',
                                      highlightthickness=0, cursor='arrow')
        self._color_preview.grid(row=0, column=1, sticky='nsew')
        self._color_preview.insert('end', 'TX> Test TEXT. 1234. 73...\n', 'tx')
        self._color_preview.insert('end', 'RX> Test TEXT. 1234. 73...', 'rx')
        self._color_preview.configure(state='disabled')
        self._show_colors()
        return frame

    def _show_colors(self):
        cfg = self.port_setting
        self._color_preview.configure(bg=cfg.get('parm_mon_clr_bg', DEF_PORT_MON_BG_COL))
        self._color_preview.tag_configure('tx', foreground=cfg.get('parm_mon_clr_tx', DEF_PORT_MON_TX_COL))
        self._color_preview.tag_configure('rx', foreground=cfg.get('parm_mon_clr_rx', DEF_PORT_MON_RX_COL))

    def _choose_color(self, which: str):
        key, default, title = dict(TX=('parm_mon_clr_tx', DEF_PORT_MON_TX_COL, 'TX'),
                                   RX=('parm_mon_clr_rx', DEF_PORT_MON_RX_COL, 'RX'),
                                   BG=('parm_mon_clr_bg', DEF_PORT_MON_BG_COL, self._get('bg_color')))[which]
        col = askcolor(self.port_setting.get(key, default), parent=self._main_cl, title=title)
        if col and col[1] is not None:
            if col[1] != self.port_setting.get(key, default):
                # set_vars_to_cfg() only sees form fields: mark the change, else save_config skips this port
                self.set_need_reinit()
            self.port_setting[key] = col[1]
            self._show_colors()

    # ------------------------------------------------------------------ telnet
    def _build_telnet_body(self, body, groups):
        from gui.settings.port_settings.telnet_views import TelnetSessionsView, TelnetLogView
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)
        inner = ttk.Notebook(body)
        inner.grid(row=0, column=0, sticky='nsew')
        self._inner = inner
        settings = self._two_columns(inner, 'tn_tab_settings')
        limits = self._two_columns(inner, 'tn_tab_limits')
        port_nr = self.port_setting.get('parm_PortNr', -1)
        sessions = TelnetSessionsView(inner, self._get, self._live_port, self._set_sessions_title)
        inner.add(sessions.frame, text=self._get('tn_tab_sessions').format(sessions.count))
        log = TelnetLogView(inner, self._get, self._live_port, port_nr, win=self)
        inner.add(log.frame, text=self._get('tn_tab_log'))
        self._telnet_views = [sessions, log]
        inner.bind('<<NotebookTabChanged>>', self._on_inner_tab, add='+')

        left, right = settings
        self._build_conn(left, groups).grid(row=0, column=0, sticky='we', pady=(0, 4))
        self._build_telnet_access(left).grid(row=1, column=0, sticky='we')
        self._build_telnet_banner(right).grid(row=0, column=0, sticky='we', pady=(0, 6))
        self._build_colors(right).grid(row=1, column=0, sticky='we')
        self._build_port_kind(right, row=2)
        left, right = limits
        self._build_telnet_limits(left).grid(row=0, column=0, sticky='we')
        self._build_telnet_links(right).grid(row=0, column=0, sticky='we', pady=(0, 6))
        fixed = ', '.join(f"{key.replace('parm_', '')} {FIXED_PORT_PARAMS[key]}"
                          for key in ('parm_PacLen', 'parm_MaxFrame', 'parm_TXD'))
        ttk.Label(right, text=self._get('tn_fixed_hint').format(fixed), wraplength=TN_WRAP, justify='left'
                  ).grid(row=1, column=0, sticky='w')

    def _two_columns(self, notebook, title_key):
        page = ttk.Frame(notebook, padding=(8, 6))
        notebook.add(page, text=self._get(title_key))
        columns = []
        for col in (0, 1):
            page.columnconfigure(col, weight=1, uniform='tn')
            frame = ttk.Frame(page)
            frame.grid(row=0, column=col, sticky='nsew', padx=(0, 8) if col == 0 else 0)
            frame.columnconfigure(0, weight=1)
            columns.append(frame)
        return columns

    def _live_port(self):
        port_nr = self.port_setting.get('parm_PortNr', -1)
        try:
            return self._src.port_obj(port_nr)
        except AttributeError:
            return None

    def _set_sessions_title(self, count: int):
        try:
            self._inner.tab(2, text=self._get('tn_tab_sessions').format(count))
        except (tk.TclError, AttributeError):
            pass

    def _on_inner_tab(self, _event=None):
        try:
            index = self._inner.index('current')
        except tk.TclError:
            return
        for number, view in enumerate(self._telnet_views, start=2):
            view.set_visible(number == index)

    def _build_telnet_access(self, parent):
        tn = self._form['telnet']
        self._tn_flag_boxes = {}
        # compact (padding 4, no gap between the flags): 10 px too high in clam at 1280x720 (GUI-2>TELNET-1)
        frame = ttk.LabelFrame(parent, text=self._get('tn_grp_access'), padding=(10, 4))
        frame.columnconfigure(1, weight=1)
        nodes = model.node_stations(self._all_stat_cfgs)
        station = tn['station']
        ttk.Label(frame, text=self._label('tn_station')).grid(row=0, column=0, sticky='w', pady=2)
        ttk.Combobox(frame, textvariable=self._var('tn_station', tk.StringVar, station), values=nodes,
                     state='readonly', width=12).grid(row=0, column=1, sticky='w', padx=(6, 0), pady=2)
        row = 1
        if not nodes:
            hint = ttk.Label(frame, wraplength=440, justify='left')
            hint.grid(row=row, column=0, columnspan=2, sticky='w', pady=(0, 4))
            show_state(hint, 'down', self._get('tn_no_node'))
            row += 1
        # the text wraps beside the box (a ttk.Checkbutton cannot wrap): up to 64 px too wide at 1280x720 in
        # NL/FR/PT/IT/RU/ES (KOORDINATION 22.12., test_telnet_settings_fit_langs)
        for key in model.TELNET_FLAGS:
            line = ttk.Frame(frame)
            line.grid(row=row, column=0, columnspan=2, sticky='w')
            box = ttk.Checkbutton(line, variable=self._var(f'tn_{key}', tk.BooleanVar, tn[key]))
            box.pack(side=tk.LEFT, anchor='n')
            text = ttk.Label(line, text=self._get(f'tn_{key}'), wraplength=400, justify=tk.LEFT)
            text.pack(side=tk.LEFT)
            text.bind('<Button-1>', lambda _e, b=box: b.invoke())
            self._tn_flag_boxes[key] = box
            row += 1
        return frame

    def _build_telnet_banner(self, parent):
        frame = ttk.LabelFrame(parent, text=self._get('tn_grp_banner'), padding=(10, 6))
        frame.columnconfigure(0, weight=1)
        fg, bg, cursor = text_colors(frame)
        self._banner_text = tk.Text(frame, height=4, width=40, wrap='word', relief='flat', highlightthickness=1,
                                    fg=fg, bg=bg, insertbackground=cursor)
        self._banner_text.grid(row=0, column=0, sticky='nsew')
        self._banner_text.insert('1.0', self._form['telnet']['banner'])
        # N203: the core cuts at 2000 characters - a counter (red above), counted only: the text is never
        # rewritten, the cursor stays (unlike the old beacon text, 1cd8582aa)
        self._banner_count = ttk.Label(frame)
        self._banner_count.grid(row=1, column=0, sticky='e')
        self._banner_text.edit_modified(False)
        self._banner_text.bind('<<Modified>>', self._banner_changed, add='+')
        self._show_banner_count()
        return frame

    def _banner_changed(self, _event=None):
        try:
            self._banner_text.edit_modified(False)      # <<Modified>> comes again on the next change
            self._show_banner_count()
        except tk.TclError:
            pass

    def _show_banner_count(self):
        n, over = model.banner_count(self._banner_text.get('1.0', 'end-1c'))
        self._banner_count.configure(text=self._get('tn_banner_count').format(n, model.BANNER_MAX),
                                     foreground=state_color(self._banner_count, 'down') if over else '')

    def _banner_cut_hint(self):
        """ N203: saving a longer greeting - the core keeps the first 2000 characters, say so """
        text = getattr(self, '_banner_text', None)
        if text is None or 'tn_station' not in self._vars:
            return
        try:
            n, over = model.banner_count(text.get('1.0', 'end-1c'))
        except tk.TclError:
            return
        if over:
            messagebox.showwarning(self._get('tn_grp_banner'),
                                   self._get('tn_banner_cut').format(n, model.BANNER_MAX), parent=text)

    def _build_telnet_limits(self, parent):
        tn = self._form['telnet']
        # GUI-2-101: rows without spacing - FR was 9-17 px too tall (awdark/awlight, ws and vps)
        frame = ttk.LabelFrame(parent, text=self._get('tn_grp_limits'), padding=(10, 3))
        for row, key in enumerate(model.LIMIT_KEYS):
            _default, low, high = TELNET_LIMITS[key]
            ttk.Label(frame, text=self._label(f'tn_lim_{key}'), wraplength=TN_LABEL_WRAP, justify='left'
                      ).grid(row=row, column=0, sticky='w')
            ttk.Spinbox(frame, from_=low, to=high, width=7, textvariable=self._var(f'tn_{key}', tk.StringVar, tn[key])
                        ).grid(row=row, column=1, sticky='w', padx=(6, 6))
            unit = model.LIMIT_UNITS.get(key)
            if unit:
                ttk.Label(frame, text=self._get(unit)).grid(row=row, column=2, sticky='w')
        ttk.Label(frame, text=self._get('tn_lock_hint'), wraplength=TN_WRAP, justify='left'
                  ).grid(row=len(model.LIMIT_KEYS), column=0, columnspan=3, sticky='w', pady=(3, 0))
        return frame

    def _build_telnet_links(self, parent):
        tn = self._form['telnet']
        frame = ttk.LabelFrame(parent, text=self._get('tn_grp_link'), padding=(10, 6))
        choices = model.link_port_choices(self._src.port_cfgs(), self.port_setting.get('parm_PortNr', -1))
        mode = self._var('tn_link_all', tk.BooleanVar, tn['link_all'])
        ttk.Radiobutton(frame, text=self._get('tn_link_all'), variable=mode, value=True,
                        command=self._link_mode_changed).grid(row=0, column=0, sticky='w')
        ttk.Radiobutton(frame, text=self._get('tn_link_some'), variable=mode, value=False,
                        command=self._link_mode_changed).grid(row=1, column=0, sticky='w')
        self._link_vars = {}
        self._link_boxes = {}
        self._guest_vars = {}
        self._guest_boxes = {}
        ports = self._port_list(frame, len(choices))
        if choices:
            ttk.Label(ports, text=self._get('tn_guest_col')).grid(row=0, column=1, sticky='w', padx=(0, 16))
        guest_ports = [port_id for port_id, _label in choices] if tn.get('guest_all') else tn['guest_ports']
        for index, (port_id, label) in enumerate(choices):
            row, col = index + 1, 0
            var = tk.BooleanVar(self.tab, value=port_id in tn['link_ports'])
            self._link_vars[port_id] = var
            box = ttk.Checkbutton(ports, text=label, variable=var, command=self._link_mode_changed)
            box.grid(row=row, column=col, sticky='w', padx=(0, 8), pady=1)
            self._link_boxes[port_id] = box
            guest_var = tk.BooleanVar(self.tab, value=port_id in guest_ports)
            self._guest_vars[port_id] = guest_var
            guest_box = ttk.Checkbutton(ports, variable=guest_var, command=self._link_mode_changed)
            guest_box.grid(row=row, column=col + 1, sticky='w', padx=(0, 16), pady=1)
            self._guest_boxes[port_id] = guest_box
        if not choices:
            ttk.Label(ports, text=self._get('tn_link_no_ports'), wraplength=TN_WRAP, justify='left'
                      ).grid(row=0, column=0, sticky='w')
        self._guest_hint = ttk.Label(frame, wraplength=TN_WRAP, justify='left')
        self._guest_hint.grid(row=3, column=0, sticky='w', pady=(6, 0))
        self._link_mode_changed()
        return frame

    def _port_list(self, frame, count: int):
        """ Port list (port | guests too) in row 2; scrolls when there are more ports than fit (fixed
        notebook height). Returns the inner frame. """
        rows_visible = 5
        outer = ttk.Frame(frame)
        outer.grid(row=2, column=0, sticky='w', padx=(22, 0))
        if count <= rows_visible:
            return outer
        background = ttk.Style().lookup('TFrame', 'background') or None
        canvas = tk.Canvas(outer, highlightthickness=0, borderwidth=0, background=background)
        bar = ttk.Scrollbar(outer, orient='vertical', command=canvas.yview)
        inner = ttk.Frame(canvas)
        canvas.create_window((0, 0), window=inner, anchor='nw')
        canvas.configure(yscrollcommand=bar.set)
        canvas.grid(row=0, column=0, sticky='nw')
        bar.grid(row=0, column=1, sticky='ns')

        def fit(_event=None):
            inner.update_idletasks()
            row_h = max(1, inner.winfo_reqheight() // (count + 1))
            canvas.configure(width=inner.winfo_reqwidth(), height=row_h * (rows_visible + 1),
                             scrollregion=(0, 0, inner.winfo_reqwidth(), inner.winfo_reqheight()))

        def wheel(step: int) -> bool:
            canvas.yview_scroll(step, 'units')
            return True

        inner.bind('<Configure>', fit)
        # one wheel for all windows: over the list only the list scrolls, the page around it stays (user bug R38;
        # before, bind_all on <Enter> and unbind_all on <Leave> took the page's wheel away)
        guiCL_wheel.register(canvas, wheel)
        self._port_canvas = canvas
        return inner

    def _link_mode_changed(self):
        link_all = self._vars['tn_link_all'].get()
        for port_id, box in self._link_boxes.items():
            box.configure(state='disabled' if link_all else 'normal')
            allowed = link_all or self._link_vars[port_id].get()
            self._guest_boxes[port_id].configure(state='normal' if allowed else 'disabled')
        form = dict(link_all=link_all,
                    link_ports=[port_id for port_id, var in self._link_vars.items() if var.get()],
                    guest_ports=[port_id for port_id, var in self._guest_vars.items() if var.get()])
        tag, key, args = model.guest_hint(form)
        show_state(self._guest_hint, tag, self._get(key).format(*args))

    # ================================================================== form <-> widgets
    def _sync_form(self):
        form = self._form
        form['name'] = self._name_var.get()
        form['choice'] = self._type_var.get()
        for name in ('param1', 'param2', 'txd', 'baud', 't1_min', 't1_max', 't1_jitter', 't2', 't3', 'n2', 'paclen',
                     'paclen_auto_max', 'maxframe'):
            if name in self._vars:
                form[name] = self._vars[name].get()
        for name in ('t2_auto', 'maxframe_auto', 'dtr', 'rts', 'xonxoff', 'mcast'):
            if name in self._vars:
                form[name] = bool(self._vars[name].get())
        if getattr(self, '_station_vars', None) and self._dual_primary is None:
            form['stations'] = [call for call, var in self._station_vars.items() if var.get()]
        tn = form['telnet']
        for key in model.LIMIT_KEYS + model.TELNET_FLAGS + ('station', 'link_all'):
            var = self._vars.get(f'tn_{key}')
            if var is not None:
                tn[key] = var.get()
        if 'tn_link_all' in self._vars:
            tn['link_ports'] = [port_id for port_id, var in self._link_vars.items() if var.get()]
            tn['guest_ports'] = [port_id for port_id, var in self._guest_vars.items() if var.get()]
            tn['guest_all'] = False
        if 'tn_station' in self._vars:
            tn['banner'] = self._banner_text.get('1.0', 'end-1c')
        if self._mesh_view is not None:
            self._mesh_view.sync(form['mesh'])
        if self._dw_view is not None:
            self._dw_view.sync(form['direwolf'])
        if self._tnc2emu_view is not None:
            self._tnc2emu_view.sync()
        if 'agw_flow' in self._vars:
            agw = form.setdefault('agw', agw_model.form_of(self.port_setting))
            agw['agw_port'] = self._vars['agw_port'].get()
            agw['agw_flow'] = bool(self._vars['agw_flow'].get())
            agw['agw_outstanding'] = self._vars['agw_outstanding'].get()
        self._sync_protocol()
        if 'port_kind' in self._vars:
            by_text = {text: value for value, text in getattr(self, '_port_kind_choices', ())}
            form['port_kind'] = by_text.get(self._vars['port_kind'].get(), form.get('port_kind', 'auto'))
        device = self._device_form()
        for name in ('serial_apply_lines', 'dev_reconnect', 'tnc_probe', 'tnc_probe_kiss_exit', 'tnc_auto_kiss',
                     'tnc_store_ok'):
            if name in self._vars:
                device[name] = bool(self._vars[name].get())
        if 'serial_rtscts' in self._vars:
            device['serial_rtscts'] = bool(self._vars['serial_rtscts'].get())
        for name in ('dev_backoff', 'tcp_connect', 'serial_write_timeout', 'kiss_banner_wait', 'kiss_close_wait',
                     'tcp_send', 'serial_bytesize', 'serial_parity', 'serial_stopbits'):
            if name in self._vars:
                device[name] = self._vars[name].get()
        link = self._link_form()
        for field, _key in link_model.BOOL_FIELDS:
            if field in self._vars:
                link[field] = bool(self._vars[field].get())
        if link_model.DUPE_FIELD[0] in self._vars:
            link[link_model.DUPE_FIELD[0]] = self._vars[link_model.DUPE_FIELD[0]].get()
        block = self._axip_block_form()
        if axip_block_model.BOOL_FIELD[0] in self._vars:
            block[axip_block_model.BOOL_FIELD[0]] = bool(self._vars[axip_block_model.BOOL_FIELD[0]].get())
        for field, _key, _unit in axip_block_model.INT_FIELDS:
            if field in self._vars:
                block[field] = self._vars[field].get()
        field = link_model.KERNEL_FIELD[0]
        if field in self._vars:
            by_text = {text: mode for mode, text in getattr(self, '_kernel_out_names', ())}
            link[field] = by_text.get(self._vars[field].get(), link.get(field))

    def _type_defaults(self):
        """ U2c B3: a NEW port takes the factory values of the chosen type; R42 B-0141: the TX confirmation of
        the Dire Wolf view shows them (a new KISS port gets 'ptt', AXIP 'off', DEV-AX25 294445e7) """
        model.apply_type_defaults(self.port_setting, self._form.get('choice', ''))
        self._form['direwolf']['port_tx_confirm'] = model.tx_confirm_of(self.port_setting)

    def _on_type_change(self, _event=None):
        self._sync_form()
        if self._is_new and not self._remote:
            self._type_defaults()
        elif not self._remote:
            # B25: a saved port keeps its channel access values; differ they from the new type's: offered only
            choice = self._form.get('choice', '')
            values = device_model.type_change_hint(model.defaults_type(self.port_setting.get('parm_PortTyp', '')),
                                                   model.defaults_type(choice), self.port_setting)
            self._type_hint = dict(type=choice, values=values) if values else None
        kind = self._kind()
        param1, param2 = model.connection_values(kind, self.port_setting, _platform())
        if param1 is not None:
            self._form['param1'] = param1
            self._form['param2'] = param2
        if kind != 'axip':
            self._form['mcast'] = False
        baud_text, editable = model.baud_value(kind, self.port_setting)
        self._form['baud'] = baud_text
        if kind != 'telnet':
            model.leave_telnet(self._form, self.port_setting)      # saved Telnet port: defaults again (T10)
            if not editable:
                self._form['baud'] = baud_text
        self._build_body(sync=False)        # synced above; keep the values of the new type
        self.set_need_reinit()

    # ================================================================== multicast (AXIP)
    def _on_mcast(self):
        if self._remote:
            return
        self._main_cl.switch_mcast_chb(self._vars['mcast'].get(), self.port_setting.get('parm_PortNr', -1))

    def disable_mcast(self, disable):
        self._mcast_locked = bool(disable)
        box = getattr(self, '_mcast_box', None)
        if box is None or 'mcast' not in self._vars:
            return
        try:
            box.configure(state='disabled' if disable else 'normal')
        except tk.TclError:
            pass

    # ================================================================== save
    def collect_remote(self):
        """ P1b: widgets -> (new config, errors) without writing anything (remote source) """
        self._sync_form()
        self._tnc_env_into_form()
        new_cfg, errors = model.collect(self.port_setting, self._form, self._src.port_cfg, self._station_keys)
        self.errors = errors
        self._show_errors()
        return new_cfg, errors

    def remote_denied_keys(self) -> set:
        """ P1b: keys of the field groups this type has but the remote form does not show (45a TNC probe,
        device restart, AGW ...): a change of them is refused, not taken over """
        return model.keys_of_groups(set(model.groups_of(self._form['choice'])) - REMOTE_GROUPS)

    def remote_changes(self) -> tuple:
        """ P1b: ({key: new value} the user changed in this remote tab, errors) """
        new_cfg, errors = self.collect_remote()
        if errors:
            return {}, errors
        self._banner_cut_hint()         # N203: the remote core cuts too
        from gui.settings.port_settings.model import mask_changes
        return mask_changes(self._remote_base or {}, new_cfg), []

    def set_vars_to_cfg(self, event=None):
        """ Widgets -> self.port_setting -> config (Fern-GUI S2: the settings window's transaction, cfg.set).
        With errors nothing is changed (self.errors). """
        if self._remote:
            return False            # P1b: a remote tab never writes the local config
        self._banner_cut_hint()
        with cfg_tx(self) as tx:
            return self._set_vars_to_cfg(tx)

    def _form_view(self) -> dict:
        """ the user's input of the form (synced): without what the core's computer offers (tnc2emu CORE_KEY) """
        view = copy.deepcopy(self._form)
        tnc = view.get('tnc2emu')
        if isinstance(tnc, dict):
            tnc.pop(tnc2emu_model.CORE_KEY, None)
        return view

    def _take_load_base(self):
        """ GCV-13: the form as shown and the config collect() makes of it, before the user typed anything """
        self._sync_form()
        self._load_form = self._form_view()
        self._load_setting = copy.deepcopy(self.port_setting)      # dialogs (KISS ...) write it directly
        self._load_cfg, _errors = model.collect(self.port_setting, self._form, self._src.port_cfg,
                                                self._station_keys)

    def user_changed(self) -> bool:
        """ GCV-13: input differs from the port as loaded (a new port always counts as changed); a key typed
            that left the value as it was is no change """
        if self._load_form is None or self._is_new:
            return True
        self._sync_form()
        return self._form_view() != self._load_form or self.port_setting != self._load_setting

    def _set_vars_to_cfg(self, tx):
        if not self.user_changed():
            # GCV-13: nothing typed, no type change - nothing written, the port is not applied again
            self.errors = []
            self._need_reinit = False
            self._show_errors()
            return True
        self._sync_form()
        self._tnc_env_into_form()
        old_cfg = dict(self.port_setting)
        new_cfg, self.errors = model.collect(self.port_setting, self._form, tx.get_port_CFG_fm_id,
                                             self._station_keys)
        tnc2emu = self._kind() == 'tnc2emu'
        if tnc2emu and not self.errors:
            # TNC2-EMU: callsigns -> PoPT stations (CLI TNC) on the radio port; check before saving
            self.errors = tnc2emu_model.apply_mycalls(tx, new_cfg['parm_tnc2emu'], getNew_station_cfg,
                                                      dry_run=True)
        if not self.errors and getattr(self, '_dcd_box', None) is not None:
            self.errors = self._dcd_errors(tx) or self._ptt_errors(tx)
        if self._tnc2emu_view is not None:
            self._tnc2emu_view.set_errors(self.errors)
        self._show_errors()
        if self.errors:
            return False
        intern_ids = None
        if tnc2emu and new_cfg['parm_tnc2emu'].get('radio_port') == tnc2emu_model.INTERN_RADIO:
            # T11: 'internal (no radio)' - create the INTERN port pair, its TNC side becomes the radio port
            intern_ids = self._create_intern_pair(new_cfg['parm_tnc2emu'])
            if intern_ids is None:
                self.errors = [('radio_port', 't2e_err_no_free_port', ())]
                if self._tnc2emu_view is not None:
                    self._tnc2emu_view.set_errors(self.errors)
                self._show_errors()
                return False
        dw_changed = False
        if self._kind() == direwolf_model.KIND:
            try:
                dw_changed = direwolf_model.save_instance(self._form, cfg=tx,
                                                          port_cfg=dict(self.port_setting, **new_cfg))
            except direwolf_model.InstanceRefused as ex:
                # R77: the config refused the instance (audio check): shown at the field, nothing saved
                self.errors = [direwolf_model.dmsg.check_msg(str(ex))]
                self._show_errors()
                return False
        base_cfg = self._load_cfg
        if base_cfg is not None:
            # GCV-13: only the keys the user's input changed; what collect() only normalized stays as stored
            new_cfg = {key: value for key, value in new_cfg.items() if base_cfg.get(key, _UNSET) != value}
        self.port_setting.update(new_cfg)
        if dw_changed:
            self._need_reinit = True        # program settings changed: port reinit restarts it
        self._save_cfg_to_poptCFG()
        old_dw = old_cfg.get('parm_ext_instance') or ''
        if old_dw and old_dw != (self.port_setting.get('parm_ext_instance') or ''):
            # U8: no Direwolf-Port any more (or another instance): the old instance leaves the config with this save,
            # its program stops once the core stored it (ext.release; another port naming it keeps both)
            if not instance_in_use(tx, old_dw):
                release_port_instance(tx, old_dw, None)
                tx.on_done(lambda failed, name=old_dw: None if failed else
                           core_link.call(self._main_cl, 'ext.release', name=name))
        if tnc2emu:
            tnc2emu_model.apply_mycalls(tx, new_cfg['parm_tnc2emu'], getNew_station_cfg)
        if intern_ids is not None:
            self._start_intern_pair(intern_ids, new_cfg['parm_tnc2emu'], tx)
        if model.needs_reinit(old_cfg, self.port_setting):
            self._need_reinit = True
        self._is_new = False                # saved: a later type change keeps the values (U2c B3, CONFIG>TNC-3)
        self._take_load_base()              # GCV-13: the next OK compares against what is stored now
        return True

    def _tnc_env_into_form(self):
        """ R58 (CONFIG-87 C4): the TNC form gets the ports of this window's source (clash check) and, for the own
        station, what the core's computer offers (port.tnc_env: pty, whitelist) - asked once per tab """
        form = self._form.get('tnc2emu')
        if not isinstance(form, dict) or self._kind() != 'tnc2emu':
            return
        env = dict(tnc2emu_model.core_env(form))
        env['port_cfgs'] = self._src.port_cfgs()
        if not self._remote and 'pty_available' not in env:
            answer = core_link.query(self._main_cl, 'port.tnc_env')
            if isinstance(answer, dict):
                env.update(pty_available=bool(answer.get('pty_available')),
                           whitelist_active=bool(answer.get('whitelist_active')))
        form[tnc2emu_model.CORE_KEY] = env

    def _create_intern_pair(self, parm: dict):
        """ T11: INTERN pair A (PoPT side) / B (radio port of this emulator) -> (a, b) or None """
        own = self.port_setting.get('parm_PortNr', -1)
        names = (self._get('t2e_intern_name_a').format(own), self._get('t2e_intern_name_b').format(own))
        with cfg_tx(self) as tx:
            return tnc2emu_model.create_intern_pair(tx, parm, own, getNew_port_cfg, names)

    def _start_intern_pair(self, ids, parm: dict, tx):
        """ Starts the new ports once the core stored them (they have no tab yet: the window redraws its tabs
        after saving) """
        win = self._main_cl

        def start(failed):
            if failed:
                return
            for port_id in ids:
                core_link.call(win, 'port.reinit', port_id=int(port_id))      # R56: the core starts them
        tx.on_done(start)
        if hasattr(win, '_need_GUI_reinit'):
            win._need_GUI_reinit = True
        own = self.port_setting.get('parm_PortNr', -1)
        calls = ', '.join(parm.get('mycalls', []))
        messagebox.showinfo(self._get('t2e_radio_intern'),
                            self._get('t2e_intern_done').format(own, own, ids[0], ids[1], calls, ids[0]),
                            parent=win)

    def error_lines(self) -> list:
        lines = []
        for field, error, args in self.errors:
            if field == 'param2':
                label = model.PARAM_LABELS.get(self._kind(), ('', ''))[1]
            elif field in model.T1_KEYS:
                lines.append(f"{model.t1_texts(field, self._src.language())['label']}: {self._get(error).format(*args)}")
                continue
            elif field == 'paclen_auto_max':        # C4: label from the config schema
                lines.append(f"{model.paclen_auto_texts(self._src.language())['label']}: "
                             f"{self._get(error).format(*args)}")
                continue
            else:
                label = FIELD_LABELS.get(field, field)
            lines.append(f"{self._get(label).rstrip(':')}: {self._get(error).format(*args)}")
        return lines

    def _show_errors(self):
        lines = self.error_lines()
        show_state(self._error_label, 'down' if lines else 'off', '  '.join(lines) if lines else '')
        if not lines:
            self._error_label.configure(text='')

    def need_reinit(self):
        return self._need_reinit

    def set_need_reinit(self, event=None):
        self._need_reinit = True

    def _save_cfg_to_poptCFG(self):
        if not self.port_setting.get('parm_PortTyp'):
            return False
        with cfg_tx(self) as tx:
            tx.set_port_CFG_fm_id(self.port_setting.get('parm_PortNr', -1), self.port_setting)
        return True

    def _open_kiss_cfg_toplevel(self):
        if hasattr(self.kiss_toplevel, 'lift'):
            self.kiss_toplevel.lift()
            return
        self.kiss_toplevel = GuiKissSettings(self._main_cl, self)

    # ================================================================== Multiport
    def is_multiport_master(self):
        return bool(self._type_var.get() in MULTI_CH_TNC_DEV)

    def get_multiport_master(self):
        port_id = model.parse_multiport(self._type_var.get())
        if port_id is None or not self._type_var.get().startswith(model.MASTER_PREFIX):
            return -1
        return port_id

    # ================================================================== lifetime
    def _on_destroy(self, event=None):
        if event is not None and event.widget is not self.tab:
            return
        self.destroy_win()

    def destroy_win(self):
        for view in self._telnet_views:
            view.stop()
        self._telnet_views = []
        self._stop_mesh_view()
        self._stop_dw_view()

    def _stop_mesh_view(self):
        if self._mesh_view is not None:
            self._mesh_view.stop()
            self._mesh_view = None

    def focus_dw_field(self, name: str) -> bool:
        """ PRIO 99 c: the field name ('fx25tx', 'il2ptx') of the Dire Wolf view in sight with the focus (DEV-Direwolf's
            DirewolfView.focus_field); False without a Dire Wolf view or without the hook. Changes no value """
        focus = getattr(self._dw_view, 'focus_field', None)
        return bool(focus(name)) if callable(focus) else False

    def _stop_dw_view(self):
        if self._dw_view is not None:
            self._dw_view.stop()
            self._dw_view = None
        view, self._timing_view = getattr(self, '_timing_view', None), None
        if view is not None:
            view.stop()
