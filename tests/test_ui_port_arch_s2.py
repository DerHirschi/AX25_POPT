"""
S2 architecture guard (Fern-GUI, SKIZZE_FERN_GUI §3.4/§7, DEV-Testwache with DEV-Core): direct core access in gui/,
counted per file and category, may only fall (ratchet). A new file with access, or a count above the baseline,
turns the test red; a count below the baseline also turns it red until the baseline is lowered with

    python3 -m tests.test_ui_port_arch_s2 --write-baseline      (only to LOWER it, never to accept a rise)

The scan parses every gui/**.py with ast (comments, docstrings and strings never count) and imports nothing from
PoPT. Categories (names looked up in gui/ on r53, 53ef6f5a5):

- 'get_PH_mainGUI': every use of the name get_PH_mainGUI (calls and references handed on as callback;
  `def get_PH_mainGUI` does not count). The main window's door to the live core handler.
- 'popt_handler': attribute access on the live core handler (PoPT/port handler): `<h>.<x>` and getattr(<h>, 'x')
  where <h> is one of the names used in gui/ for it - popt_handler, _popt_handler, port_handler, _port_handler,
  PORT_HANDLER - or a direct call get_PH_mainGUI() / get_popt_handler() / get_port_handler() / get_PH(), or a
  name the same file binds straight from such a call or name (ph = ...get_PH_mainGUI(); self._core = ...).
- 'get_conn': calls of get_conn(...) (live connection object, art E).
- 'USER_DB': uses of the global USER_DB (also under an import alias); the import line itself does not count.
- 'POPT_CFG_write': writing to the live config (art C), on POPT_CFG or an import alias: calls of methods named
  set_* / save_* / del_* / add_* / merge_* / reset_* / clear_* and request_save (the prefixes CfgMirror refuses,
  plus merge_into_right_level_tab from cfg_versions.WRITER_AREAS); assignment, augmented assignment or del on
  POPT_CFG[...] / POPT_CFG.<x> / POPT_CFG.<x>[...]; in-place mutators (update, append, pop, ...) on
  POPT_CFG.<x>[...] chains without a call in them. Reading (get_*, load_*, properties) does not count.
- 'buffers': the live core buffers the GUI drains or reads itself (art F, §2.1/§3.5 of the sketch):
  rx_tx_buf_guiData (QSO buffer of a connection), get_monitor_data (monitor buffer of the port handler),
  dualPort_monitor_buf (dual-port monitor of a port), ais_rx_buff / del_ais_rx_buff (APRS RX buffer of the AIS
  object, read and cleared by the APRS monitor). GUI-local lists (mon_buf, _port_mon_buf, tx_buff vars) and
  get_tx_buff_len (a number) do not count.

- 'live_derived' (R56, KOORDINATION>TESTWACHE-58/59, pattern of DEV-NetRom NETROM>KOORDINATION-228): attribute
  access on a live core object the GUI got hold of in a way the categories above count only once, or not at all:
  a value derived from the handler (self._engine = popt_handler.get_routing_engine(); self._engine.admin.x), the
  result of a live getter (LIVE_GETTERS: get_routing_engine(), get_all_ports(), get_mh(), get_aprs_ais(), ...),
  an attribute that holds one (LIVE_ATTRS: port_manager, bbs_obj, ...), or a GUI accessor: a method / property in
  gui/ that returns such a value (found over all of gui/ to a fixed point, e.g. routing_window.engine, .popt,
  .admin(), get_root_bbs_obj(), _get_mh()). Names bound from those (for, with, assignment, also self.<x>) are live
  too; so is an attribute of a live object (engine.admin); a method's result is data. Also every call of a
  runner wrapper (WRAPPERS: engine_call, submit) through another object (self._win.submit(admin.link_set, ...)):
  it runs a core function in the window's runner.
  Facade objects are not live (KOORDINATION>TESTWACHE-65, GUI>KOORDINATION-334): a class named Facade* in gui/
  whose source proves it holds no live core object (facade_violations: no handler, live getter, live attribute,
  singleton, POPT_CFG / USER_DB, no runtime import in its module) is a facade; so is what it is built into
  (self._mh = FacadeMH(...)), a method returning that (MH window get_mh), and what reaches it over a constructor
  argument whose every call site in gui/ hands the window itself or that bound method (StationAlarmFields(...,
  self.get_mh, ...) -> self._get_mh()). The names a facade asks are checked against the real registry in TestFacadeClasses.
- 'live_handed': such a live object handed on as a call argument (port_choices(self._win.popt),
  FileTransport(get_conn()), submit(admin.link_set, ...), getattr(get_mh(), 'x')).
- 'live_singletons': uses of the live module singletons of the core (SINGLETONS: SOUND, READ_MARKS; also under an
  import alias); the import line does not count.

- 'POPT_CFG_read' (R56, KOORDINATION>TESTWACHE-59, list released by DEV-Koordination): calls of the live config
  (POPT_CFG or an import alias) that are not writes - except CFG_READ_ALLOWED, the getters that only read the GUI's
  own areas (cfg_mirror.GUI_AREAS: gui_main_parm, gui_channel_vars; cfg/popt_config.py get_guiCFG_*,
  load_guiPARM_main, get_guiPARM_main_param_by_key, load_guiCH_VARS): those stay with the GUI in the remote GUI too.
- 'runtime_import': imports (import x / from x import y, not relative ones) of modules of the core packages
  (CORE_PACKAGES) except IMPORT_ALLOWED: the facade, the config mirror, logging, constants, texts, schemas and
  defaults of the config areas, limit tables, pure helpers (fnc.str_fnc ...), and cfg.popt_config /
  UserDB.UserDBmain whose uses other categories count. One per imported module per statement.

The way out is the facade: core/ui_port queries (client.query) for state, commands (client.call) for actions,
CfgMirror (cfg/cfg_mirror.py) + cfg.set for config, ui_port events/streams for buffers.

Limits (what the scan does not see): aliases across files or handed in as arguments under other names
(def f(core): core.get_all_ports()), aliases from a chain (ports = get_PH_mainGUI().get_all_ports(); ports[0].x),
local `cfg = POPT_CFG`, live objects fetched by other getters (get_all_connections(), get_all_ports() results),
writes through a reference taken by a getter (POPT_CFG.get_x()[k] = v; tests/test_cfg_mirror tampered() covers the
mirror), getattr with a non-constant name, setattr. Alias tracking is per file, not per scope.
"""
import ast
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASELINE = os.path.join(ROOT, 'tests', 'ui_port_arch_s2_baseline.json')
# Reasoned exceptions until S4 (Fern-GUI over the network): the counts of these files stay in the baseline on
# purpose, at a fixed cap, with the reason here - not forgotten work. The boundary of the window's process (core_boot,
# guiMain) has its cap in tests/test_gui_core_boot.BOOT_CAP; the rest of gui/ is at 0 since R65.
REASONED_CAPS = {
    # the map widget's tile disk cache (core.map.tile_disk_cache, shared with the web map since PRIO 66): files on
    # the disk of the GUI's own machine, no core state; it is not pure in the IMPORT_PURE sense (a global lock and
    # the shared cache object). A remote GUI keeps its own tile cache anyway (S3/S4), so the import stays
    # (KOORDINATION R65 S2 rest C, decision (1))
    'gui/MapView/tkMapView_override.py': {'runtime_import': 1},
    # R82 (KOORDINATION, decision A on GUI-2-308): the sound belongs to the GUI's computer (S4) - the remote GUI
    # plays cues and speech with sound.popt_sound.SOUND (Player + LocalSpeech, no core state), lazily and only there;
    # tests/test_gui_remote_sound_local_r82 proves the import pulls no core module but sound.*
    'gui/guiMain/sound_access.py': {'live_singletons': 1, 'runtime_import': 1},
}
SKIP_DIRS = {'__pycache__'}

CATEGORIES = ('get_PH_mainGUI', 'popt_handler', 'get_conn', 'USER_DB', 'POPT_CFG_write', 'buffers',
              'live_derived', 'live_handed', 'live_singletons', 'POPT_CFG_read', 'runtime_import')
LIVE_GETTERS = frozenset(('get_PH_mainGUI', 'get_popt_handler', 'get_port_handler', 'get_PH', 'get_conn',
                          'get_all_connections', 'get_all_ports', 'get_port_by_id', 'get_aprs_ais', 'get_bbs',
                          'get_userDB', 'get_routing_engine', 'get_MH', 'get_mh', 'get_database', 'get_statistics',
                          'get_scheduler', 'get_dx_alarm', 'get_ais', 'get_conn_by_ch', 'get_prp', 'get_converse',
                          'get_converse_engine', 'get_mesh', 'get_netrom', 'get_beacons', 'get_ft', 'get_pipe',
                          'get_ph_end'))
LIVE_ATTRS = frozenset(('port_manager', 'bbs_obj', 'ais_obj', 'MH_db'))
WRAPPERS = frozenset(('engine_call', 'submit'))
# GUI accessors known as live whoever defines them (KOORDINATION>TESTWACHE-60, NETROM>KOORDINATION-233): found on
# R56 772ca65fe; without the list a rebuild of the defining window (routing_window) silently lowered the counts
# of files that only call them (gui/security tabs, converse_win/model). live_accessors adds the ones found in gui/
KNOWN_ACCESSORS = frozenset(('admin', 'engine', 'popt', 'popt_handler', 'get_root_bbs_obj', '_get_bbs', '_get_mh',
                             'get_mh', 'get_MH', 'get_AIS_mainGUI', 'get_PH', 'get_PH_mainGUI', 'get_conn',
                             'get_popt_handler', 'get_port_handler'))
LIVE_ELEMENTS = frozenset(('values', 'items', 'get', 'copy'))    # of a live dict: its live objects (not keys)
SINGLETONS = frozenset(('SOUND', 'READ_MARKS'))
CFG_READ_ALLOWED = frozenset((        # read only gui_main_parm / gui_channel_vars (cfg_mirror.GUI_AREAS)
    'get_guiCFG_language', 'get_guiCFG_style_name', 'get_guiCFG_text_size', 'get_guiCFG_textWin_pos',
    'get_guiCFG_locator', 'get_guiCFG_qth', 'load_guiPARM_main', 'get_guiPARM_main_param_by_key',
    'load_guiCH_VARS'))
CORE_PACKAGES = frozenset(('cfg', 'core', 'ax25', 'ax25aprs', 'bbs', 'UserDB', 'prp', 'schedule', 'automation',
                           'cli', 'fnc', 'converse', 'sound', 'mesh', 'netrom'))
IMPORT_ALLOWED_LEGACY = frozenset((      # reasoned exceptions of R56: may only shrink (test_import_allowed_pure)
    'cfg.cfg_mirror',                                   # the way for config
    'cfg.settings_page',
    'cfg.notify_category_tr',                           # constants, defaults, paths, units, texts
    'cfg.popt_config',                                  # uses counted by POPT_CFG_*
    'fnc.gui_fnc',                                                      # pure helpers
    'ax25.ax25_ports.telnet.config', 'ax25.ax25_ports.mesh.config',
    'ax25.ax25_ports.mcast.limits',                     # limit tables of the settings dialogs
))
# pure modules (APRS-56, R58): only with the proof of tests/test_import_allowed_pure.py - no side effect at import,
# no Tk, no core state, transitively over what they load
IMPORT_PURE = frozenset((
    'bbs.bbs_msg_charset',            # R82 B34 T1: the charset choice of the MSG center (Tk-free, no state)
    'cfg.logger_config', 'cfg.log_helpers', 'cfg.cfg_notices',      # no state at import since CONFIG-86
    'cfg.units', 'cfg.port_kind',       # from the legacy list, proven pure (R60 CONFIG-99 1.): unit and port kind tables
    'ax25.ax25_l3.eax_config',          # from the legacy list, proven pure (R60): EAX limits of the settings dialogs
    'sound.sound_const',                # R63: sound file names, speech engines (constants only)
    'core.security_modes',              # R62b KOORDINATION>SECURITY-146: incoming modes without core.security
    'core.security', 'core.security.rules', 'core.security.stats', 'core.security.cli_view',      # R63: the package
    'core.security.lines', 'core.security.port_allow', 'core.security.config', 'core.security.calls',  # is lazy,
    'core.security.own_calls', 'core.security.incoming',     # its value modules are pure (call_pattern: above)
    'core.security.traffic',            # R65: split_key of the traffic snapshot keys (monitor class: stdlib only)
    # R83-2 (KOORDINATION nach1, S2): station settings and the text preview (gui/text_preview) show a text as it
    # goes out - the same pure helpers as the CLI, in the remote GUI too: the ESC notations (re only), the '$name'
    # pass (re only; the sensor store stays in automation.sensors) and the send filter. fnc.ansi_strip was a
    # dependency only (R82, beacons): stdlib + fnc.station_id_fnc at import; its conn_* functions only read the
    # connection handed in (the GUI has none) and load core.ui_port (the facade) lazily
    'fnc.ansi_notation', 'fnc.text_vars', 'fnc.ansi_strip',
    'cli.station_text_rules', 'core.pipe_model',    # R61 CONFIG-100: station text rules, pipe checks (settings pages)
    'core.schema_model',                # P159 (WEB-49 F5): the system schema view model, stdlib only (gui.schema.model)
    'cfg.obj_attr',                     # R62b CONFIG-103: object <-> dict of its data (guiMain_ChVars)
    'ax25aprs.aprs_wire', 'ax25aprs.aprs_msg_route', 'ax25aprs.aprs_msg_view', 'ax25aprs.aprs_msg_store',
    'ax25aprs.aprs_telemetry', 'ax25aprs.aprs_decisions', 'ax25aprs.aprs_track', 'ax25aprs.aprs_mon_filter',
    'ax25aprs.aprs_tracer_model',
    'ax25aprs.aprs_checks', 'ax25aprs.aprs_srv_config',     # checks of the APRS dialogs (APRS-56 a)
    'ax25aprs.aprs_port_id',                                # one form of an APRS port id (R69 F1/F2)
    'ax25aprs.aprs_beacon_pos',                             # where the own beacon says it is (R69, Security 432)
    'ax25aprs.aprs_beacon_limits',                          # beacon limits of the settings window (R82 B3)
    'ax25aprs.aprs_msg_side',                               # side tab model, READ_MARKS in the core (APRS-56 c)
    'core.statistics.types', 'core.statistics.periods',     # result dataclasses, period maths (STATISTIK-75)
    'cfg.constant', 'cfg.bundled',                          # from the legacy list, proven pure (CONFIG-85, R58)
    'cfg.charset_codecs', 'cfg.log_files', 'fnc.path_fnc',  # what they load: codecs, log paths, path helpers
    'fnc.os_fnc',                                           # the GUI computer's OS (settings pages, CONFIG-85 B)
    'ax25.ax25_ft.share_area', 'core.pipe.paths',           # share roots, pipe id check (settings pages, CONFIG-85)
    'cli.cli_prompt', 'cli.cli_winstop',                    # prompt templates, WinSTOP switches (station page)
    'core.routing.config', 'core.routing.debug_cfg',        # routing config defaults/limits (from the legacy list)
    'core.routing.config_check', 'core.routing.param_doc',  # draft checks, parameter texts (NETROM-128, R58)
    'core.routing.param_doc_tr',                            # the parameter texts in 11 languages
    'core.routing.bridge', 'core.routing.locks', 'core.routing.lock_log', 'core.routing.frame_text',
    'core.routing.traffic', 'core.routing.history_stats',   # lock rules/texts, frame text, traffic kinds, history maths
    'core.routing.ip.ip_codec', 'core.routing.ip.ip_config', 'ax25.ax25_netrom.codec',   # address/call codecs
    'core.statistics.route_findings', 'core.statistics.csv_export',     # route audit findings and CSV writer
    'fnc.ax25_fnc',                                         # from the legacy list, proven pure (WIZARD, R58)
    'core.wizard.model', 'core.wizard.checks', 'core.wizard.probes', 'core.wizard.remote',   # wizard framework,
    'core.wizard.tnn_texts', 'core.wizard.setup_check',     # checks, remote apply; the wizard definitions (build,
    'core.wizard.first_start', 'core.wizard.port_wizard', 'core.wizard.node_wizard',         # steps, plan) the
    'core.wizard.netrom_wizard', 'core.wizard.bbs_wizard', 'core.wizard.fwd_wizard',         # windows show; their
    'core.wizard.beacon_wizard', 'core.wizard.aprs_wizard', 'core.wizard.converse_wizard',   # apply runs in the
    'core.wizard.tnn_wizard', 'core.wizard.access_wizard',  # core (wizard.apply, Fern-S2 order 8; WIZARD, R58)
    'schedule.planner_const', 'schedule.sched_defaults',   # planner modes/results, default schedule (WIZARD, R58)
    'schedule.plan_view', 'schedule.rule_view',             # Tk-free planner views (gui/planner, WIZARD, R58)
    'core.statistics.audit',                               # audit list maths (STATISTIK-77, R58)
    'core.statistics.retention_rules', 'core.statistics.audit_export_rules',   # pure parts of compaction/audit_export
    'ax25.ax25_util.mh_retention',                          # MH limits (pure part of ax25MHList, STATISTIK-77)
    'core.statistics.scrub',                                # cleaning of log/audit texts (route audit CSV)
    'ax25.ax25_ft.ft_fmt', 'ax25.ax25_ft.ft_zip',           # FT formats, ZIP name/check (FT windows, R58)
    # CONFIG-86 (R58): pure since cfg.logger_config sets nothing up at import (proof: test_import_allowed_pure)
    'ax25aprs.aprs_symbol', 'ax25.ax25_l2.ax25_path', 'bbs.bbs_charset', 'bbs.bbs_hold', 'cli.cli_help.help_store',
    'cli.cli_help.registry', 'cli.cli_main.login_pw', 'core.call_pattern', 'core.console_files',
    'core.ext_process.tx_confirm', 'core.schema_sources', 'core.statistics.provider', 'fnc.socket_fnc',
    'UserDB.overview_rows',
    'UserDB.userdb_fields', 'UserDB.rights_values',         # window field lists, rights tab values (USERDB-72)
    'UserDB.peer_params_model', 'UserDB.peer_params_view',  # peer parameter records and their text (USERDB-72)
    'core.ext_process.rx_quality_view',  # P99: receive quality texts of DEV-Direwolf (stdlib only) for MH/station
    'core.ext_process.timing_advice',   # P99 (2): timing proposal rows and checks of DEV-Direwolf (stdlib only,
                                        # nothing at import; loaded by tx_confirm) for the settings frame
    'UserDB.addressbook_fields',        # address book constants and text helpers (R62b USERDB-80)
    'core.rights_notes',                                    # notes of the rights editors, F-RM1 sets (USERDB-72)
    'core.rights', 'core.rights.roles', 'core.rights.identity', 'core.rights.caps',   # the rights model; shared
    'core.rights.policy', 'core.rights.registry', 'core.rights.legacy',               # registry in a holder (R59)
    # CONFIG-94 (R59), used by gui/ for constants and pure functions only:
    'fnc.str_fnc',                      # from the legacy list, proven pure (loaded by ax25dec_enc)
    'fnc.loc_fnc',                      # from the legacy list, proven pure: locator math (USERDB-77)
    'cfg.default_config',               # from the legacy list, proven pure: default dicts (CONFIG-96)
    'ax25.ax25_l2.ax25Kiss',            # SMACK_MODES of the KISS page (the Kiss class only codes bytes)
    'ax25.ax25_l2.ax25dec_enc',         # PIDByte, bytearray2hexstr of the pipe tool (frame coding, no I/O)
    'automation.dx_mode_view',          # texts of the DX mode line; the language is a parameter now
    'core.ext_process.direwolf_setup',  # default_name/port_mycall/port_tcp; instance_in_use and
                                        # release_port_instance work on the given config (cfg_tx), manager=None
    'core.ext_process.direwolf_gen',    # values, checks and conf text of Dire Wolf without files (CONFIG-94)
    'core.ext_process.fec_airtime',     # R82 (DIREWOLF-56/57): FEC air time of Dire Wolf, stdlib only, no I/O, no lock;
    'cfg.txlock_cfg',                 # R83 N2: limits and normalizer of the TX lock rules (stdlib only, no state)
                                        # read_conf is the caller's (loaded by direwolf_gen & co.)
    # R60 (DEV-TNC): the TNC2-EMU settings page; constants and checks in tnc_emu.emu_const (a _const module)
    'ax25.ax25_ports.tnc_emu.config',   # from the legacy list, proven pure: limits, normalize/validate of the config
    'ax25.ax25_ports.port_limits',      # from the legacy list, proven pure: port limit tables, KISS defaults
    'ax25.ax25_ports.tnc_emu.setup',    # checks and plans of a port; add/apply work on the given store (POPT_CFG or
                                        # a test store), nothing at import
    # R61 (DEV-TNC): the port group window
    'ax25.ax25_ports.port_group_model', # group config defaults, normalizing, core check; no lock (stays in port_group)
    # R62 (DEV-TNC): the host trace of the TNC terminal window; codes and IN/OUT in tnc_emu.host_const
    'ax25.ax25_ports.tnc_emu.hostmode', # host mode block codec, no I/O: decoder classes, no port/thread/POPT_CFG
    # R60 (NETROM-130): limit tables read by cfg.schema.ax25 (eax_config moved here from the legacy list)
    'ax25.ax25_l3.rnr_courtesy',
    # R62 (DEV-BBS, BBS-146): checks and pure helpers of the BBS settings and the message center
    'bbs.bbs_housekeeping',             # A7: lifetime defaults, ranges and rule checks (settings part Housekeeping)
    'bbs.bbs_cfg_check',                # value checks of the BBS settings; FWD_MODES/SF_PW_TYPES from bbs_constant
    'bbs.bbs_bl_group',                 # BL group names and overview of the given config
    'bbs.bbs_fwd_window',               # forward windows: norm, text, state of the given config (automation.rules)
    'bbs.bbs_fwd_reach',                # PRIO 158 (GUI-300): cell states, suggestion keys of the reach_model view;
                                        # its file I/O runs only in the core's BBS (FwdReach.load/save), never at import
    'bbs.bbs_path',                     # R: line parser (moved from bbs.bbs_fnc, the old names stay there)
    'bbs.bbs_swap',                     # PRIO 185: SWAP rules - check and apply on a given dict (the SWAP dialog);
                                        # its audit imports core.security only when a save calls it
    'cfg.pms_compose_cfg',              # defaults and normalizers of signatures and quote config (no POPT_CFG)
    'bbs.bbs_mail_footer',              # R64 PRIO 90: build, strip, parse the mail footer (text only; quote, preview)
    'bbs.bbs_subject',                  # PRIO 174 (BBS-218): reply subject Re^n for center, compose window and CLI
    'bbs.bbs_themes',                   # PRIO 163: factory themes, checks and offline preview for the themes dialog
    'bbs.bbs_cfg_compat',               # R79 K1 (bbs_forward.md 3.23): new keys, old / factory values; no imports
    # R62 (KOORDINATION>PRP-64): what the remote config editor shows for a path (schema texts, lock prediction)
    'prp.prp_admin.prpAdmin_fields',
    # R63 (KOORDINATION>PRP): the monitor text; distances, own locator and PACSAT line come from the caller
    'ax25.ax25_util.ax25monitor', 'ax25aprs.aprs_dec',
    'fnc.mon_decode',                   # from the legacy list, proven pure (R63): payload text of the monitor
    'fnc.date_fmt',                     # PRIO 184 rest d: the GUI's date format (stdlib only, style set by the GUI)
    'fnc.line_end',                     # GCV-66: the line end rule (zeilenende.md) for hold view / route model (re only)
    'fnc.charset_detect',               # PRIO 211: Auto charset of bytes for bbs.bbs_msg_charset (codecs + constants)
))
# modules a pure module may load (same proof), never a GUI import of their own (CONFIG-94, decision A): their functions
# read files, POPT_CFG or the core when called - an import from gui/ keeps counting as runtime_import
IMPORT_PURE_DEPS = frozenset((
    # GCV-12/13 (R83a): AreaVersions for cfg.cfg_remote_copy (CONFLICT_MARK above) - stdlib only, at import a logger,
    # the ARG0 mark and the WRITER_AREAS table; the counters and their locks are made per instance (Main_CFG, copy)
    'cfg.cfg_versions',
    'cfg.value_check',                  # R60 CONFIG-99 1.: number checks of guestbook_cfg / printer_cfg (schemas)
    'ax25aprs.aprs_route_provider',     # R82 B3: beacon_path/path_hops for aprs_beacon_limits (time, stat types)
    'ax25aprs.aprs_parse_safe',         # R82 BB-01/02: the one aprslib.parse() (aprslib, logger; no state)
    'bbs.bbs_mail_beacon',              # R60: RANGES of the MAIL beacon for cfg/schema/bbs.py (stdlib only)
    'fnc.station_id_fnc',               # R82 KOORDINATION>CORE-254: loaded by the beacons' ANSI filter (no state)
    'core.pipe.runtime',                # R61: loopback_client for core.pipe_model (pure at import, probe)
    'cfg.cfg_schema',                   # R62 CONFIG-102: the schema over all areas (probe: pure; no direct GUI import)
    'ax25.ax25_l2.ax25_xid', 'ax25aprs.aprs_is_override', 'fnc.crc_fnc', 'fnc.lzhuf',   # R63: loaded by
    'prp.prp_dec_fnc', 'prp.prp_mon_decoder', 'prp.prp_rx_budget',                      # ax25monitor (probe)
    'ax25.ax25Error', 'ax25.ax25_netrom.ax25NetRom', 'ax25.ax25_netrom.monitor',   # loaded by ax25dec_enc
    'core.ext_process.direwolf',        # read_conf reads a file
    'core.ext_process.direwolf_conf',   # write_conf, is_generated_file, list_audio_devices (files, arecord)
    'core.ext_process.manager',         # starts and stops programs
    'core.statistics.hourly',           # counters of the manager
    # CONFIG-96: for UserDB.UserDBmain (lazy, DEV-UserDB) and the rights modules (DEV-Rechte)
    'cfg.cfg_fnc',                      # makes folders, reads and writes config files
    'automation.rules', 'automation.gpio_actions', 'automation.rules_store',   # rule engine and its store
    'schedule.popt_sched',              # the scheduler (getNew_schedule_config: schedule.sched_defaults)
    # USERDB-77: the User-DB of the process is made at its first use (get_user_db), the import makes nothing;
    # its functions read and write data/UserDB.json. Uses of USER_DB stay counted by the USER_DB category
    'UserDB.UserDBmain', 'UserDB.userdb_meta',
    'UserDB.rights_manager',            # R59: nothing at import; its checks read POPT_CFG and the User-DB when called
    # R60 (DEV-TNC): runtime classes, nothing at import; loaded by tnc_emu.config/setup (TF value checks)
    'ax25.ax25_ports.tnc_emu.commands', 'ax25.ax25_ports.tnc_emu.channels',   # TF interpreter, channel table
    'ax25.ax25_ports.tnc_emu.tf_text', 'ax25.ax25_ports.tnc_emu.tfparse',     # its texts and parser
    'ax25.ax25_ports.dama_slave',       # DAMA slave detection (class with its own lock); constants: dama_const
    'ax25.reach_proof',                 # P181: loaded by dama_slave (PROOF_FLAGS, distance_*); class with its own
                                        # lock, UserDB / POPT_CFG only inside default_locate (when called)
    'ax25.ax25_ports.axip_dupe',        # AXIP I-frame dupe filter (class); AXIP_I_DUPE_DEFAULT_S for the link page
))
IMPORT_ALLOWED = IMPORT_ALLOWED_LEGACY | IMPORT_PURE
# packages that are pure at import but hand out more than constants (PEP 562), and modules of which the GUI may use
# only some names: only the names listed here are free, and only as 'from <module> import <name>'; any other name
# (a driver class, a submodule) and 'import <package>' count
IMPORT_PURE_NAMES = {
    # R83 folder rule (cfg/dir_rule): the two checks of a given value (os.path only; the GUI asks them on the core's
    # computer only, here=True - the core checks every way of storing itself). Not note_set (log and security audit)
    'cfg.dir_rule': frozenset(('area_refusal', 'area_warning')),
    # GCV-12/13 (R83): the core's Conflict text the settings window looks for; the remote copy itself stays counted
    'cfg.cfg_remote_copy': frozenset(('CONFLICT_MARK',)),
    'ax25.ax25_ports': frozenset((
        'PORT_TYPES',       # the port type names, no driver loads (R59 lazy package; AX25DeviceTAB loads all drivers)
    )),
    # GUI-194 (R62): DAMA texts, rows and labels of given snapshots (gui/dama/model.py); not port_snapshots, which
    # asks live port objects (the window reads dama.ports)
    'ax25.ax25_ports.dama_diag': frozenset((
        'MARK_OUR_MASTER', 'MARK_OUR_USER', 'SLAVE_REASONS', 'USER_STATES', '_text', 'diag_ports', 'event_rows',
        'master_head', 'master_rows', 'mh_dama_label', 'mh_masters_by_port', 'norm_call', 'own_dama', 'port_label',
        'port_summary', 'reason_text', 'secs', 'slave_head', 'slave_rows', 'state_text',
    )),
}
IMPORT_ALLOWED_PREFIXES = ('core.ui_port', 'cfg.string_tab', 'cfg.schema')    # facade, texts, schemas
IMPORT_ALLOWED_SUFFIXES = ('_const', '_constant', 'constants')                 # constant modules


def import_from_allowed(module: str, names) -> bool:
    """ 'from module import names' does not count as runtime_import """
    if module in IMPORT_PURE_NAMES:
        return all(name in IMPORT_PURE_NAMES[module] for name in names)
    return import_allowed(module)


def import_allowed(module: str) -> bool:
    """ an import of module does not count as runtime_import """
    if module.split('.')[0] not in CORE_PACKAGES or module in IMPORT_ALLOWED:
        return True
    if any(module == p or module.startswith(p + '.') or (p.endswith('string_tab') and module.startswith(p))
           for p in IMPORT_ALLOWED_PREFIXES):
        return True
    last = module.rsplit('.', 1)[-1]
    if module.startswith('cfg.') and module.count('.') == 1 and last.endswith('_cfg'):
        return True                                     # cfg.<area>_cfg: defaults / checks of a config area
    return last.endswith(IMPORT_ALLOWED_SUFFIXES)
HANDLER_NAMES = frozenset(('popt_handler', '_popt_handler', 'port_handler', '_port_handler', 'PORT_HANDLER'))
HANDLER_GETTERS = frozenset(('get_PH_mainGUI', 'get_popt_handler', 'get_port_handler', 'get_PH'))
BUFFER_NAMES = frozenset(('rx_tx_buf_guiData', 'get_monitor_data', 'dualPort_monitor_buf',
                          'ais_rx_buff', 'del_ais_rx_buff'))
CFG_WRITE_PREFIXES = ('set_', 'save_', 'del_', 'add_', 'merge_', 'reset_', 'clear_')
CFG_WRITE_NAMES = frozenset(('request_save',))
MUTATORS = frozenset(('update', 'append', 'extend', 'insert', 'pop', 'popitem', 'remove', 'clear',
                      'setdefault', 'sort', 'reverse', 'add', 'discard'))

WAY = {
    'get_PH_mainGUI': "core/ui_port: client.query(...) for state, client.call(...) for actions",
    'popt_handler': "core/ui_port: client.query(...) (copies) or client.call(...) (command, job_done)",
    'get_conn': "core/ui_port: query 'channel'/'channels' (dict), chan.* commands",
    'USER_DB': "core/ui_port: userdb queries/commands",
    'POPT_CFG_write': "cfg/cfg_mirror.CfgMirror.set(area, value, version) = command cfg.set",
    'buffers': "core/ui_port events/streams with sequence numbers (sketch §3.5)",
    'live_derived': "core/ui_port: the area's queries/commands instead of the live object (engine, ports, MH ...)",
    'live_handed': "core/ui_port: hand on plain data or the UiClient, not the live object",
    'live_singletons': "core/ui_port: commands/queries of the area (sound.*, aprs read marks)",
    'POPT_CFG_read': "cfg/cfg_mirror.CfgMirror (mirror_of(owner).get(area)) or the area's queries",
    'runtime_import': "core/ui_port (queries/commands); only constants, texts, schemas, limits stay importable",
}


def _getattr_name(node):
    """ getattr(obj, 'name'[, default]) -> (obj, 'name'), else None """
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == 'getattr'
            and len(node.args) >= 2 and isinstance(node.args[1], ast.Constant)
            and isinstance(node.args[1].value, str)):
        return node.args[0], node.args[1].value
    return None


def _attr(node):
    """ Attribute or getattr-call -> (receiver, name), else None """
    if isinstance(node, ast.Attribute):
        return node.value, node.attr
    return _getattr_name(node)


def _callee(node):
    """ name of the called function: f(), x.f(), getattr(x, 'f')() """
    if isinstance(node, ast.Name):
        return node.id
    a = _attr(node)
    return a[1] if a else None


class _Scanner(ast.NodeVisitor):

    def __init__(self, tree):
        self.counts = {}
        self._cfg = {'POPT_CFG'}
        self._udb = {'USER_DB'}
        self._names = set(HANDLER_NAMES)      # plain names bound to the handler
        self._self_attrs = set()              # self.<x> bound to the handler
        self._collect_aliases(tree)

    def _add(self, cat, n=1):
        self.counts[cat] = self.counts.get(cat, 0) + n

    def _collect_aliases(self, tree):
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                for a in node.names:
                    if a.name == 'POPT_CFG':
                        self._cfg.add(a.asname or a.name)
                    elif a.name == 'USER_DB':
                        self._udb.add(a.asname or a.name)
        changed = True
        while changed:                        # ph = get_PH_mainGUI(); h2 = ph
            changed = False
            for node in ast.walk(tree):
                if not isinstance(node, (ast.Assign, ast.AnnAssign)) or node.value is None:
                    continue
                if not self._is_handler(node.value):
                    continue
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for t in targets:
                    if isinstance(t, ast.Name) and t.id not in self._names:
                        self._names.add(t.id)
                        changed = True
                    elif (isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name) and t.value.id == 'self'
                          and t.attr not in self._self_attrs and t.attr not in HANDLER_NAMES):
                        self._self_attrs.add(t.attr)
                        changed = True

    def _is_handler(self, node):
        if isinstance(node, ast.Name):
            return node.id in self._names
        if isinstance(node, ast.Call):
            return _callee(node.func) in HANDLER_GETTERS
        a = _attr(node)
        if a is None:
            return False
        recv, name = a
        if name in HANDLER_NAMES:
            return True
        return name in self._self_attrs and isinstance(recv, ast.Name) and recv.id == 'self'

    def _is_cfg(self, node):
        if isinstance(node, ast.Name):
            return node.id in self._cfg
        return isinstance(node, ast.Attribute) and node.attr == 'POPT_CFG'

    def _cfg_chain(self, node):
        """ POPT_CFG, POPT_CFG.x, POPT_CFG.x[k], POPT_CFG[k].y ... (no call in between) """
        while isinstance(node, (ast.Attribute, ast.Subscript)):
            if self._is_cfg(node):
                return True
            node = node.value
        return self._is_cfg(node)

    # --- visitors
    def visit_FunctionDef(self, node):
        self.generic_visit(node)
    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Name(self, node):
        if node.id == 'get_PH_mainGUI':
            self._add('get_PH_mainGUI')
        elif node.id in self._udb and isinstance(node.ctx, ast.Load):
            self._add('USER_DB')

    def _attr_access(self, recv, name):
        if name == 'get_PH_mainGUI':
            self._add('get_PH_mainGUI')
        elif name == 'USER_DB':
            self._add('USER_DB')
        if name in BUFFER_NAMES:
            self._add('buffers')
        if self._is_handler(recv):
            self._add('popt_handler')

    def visit_Attribute(self, node):
        self._attr_access(node.value, node.attr)
        self.generic_visit(node)

    def visit_Call(self, node):
        ga = _getattr_name(node)
        if ga is not None:
            self._attr_access(*ga)
        name = _callee(node.func)
        if name == 'get_conn':
            self._add('get_conn')
        a = _attr(node.func)
        if a is not None:
            recv, meth = a
            if self._is_cfg(recv) and (meth.startswith(CFG_WRITE_PREFIXES) or meth in CFG_WRITE_NAMES):
                self._add('POPT_CFG_write')
            elif self._is_cfg(recv) and meth not in CFG_READ_ALLOWED:
                self._add('POPT_CFG_read')
            elif meth in MUTATORS and not self._is_cfg(recv) and self._cfg_chain(recv):
                self._add('POPT_CFG_write')
        self.generic_visit(node)

    def visit_Import(self, node):
        for a in node.names:
            if not import_allowed(a.name):
                self._add('runtime_import')

    def visit_ImportFrom(self, node):
        if node.module and not node.level and not import_from_allowed(node.module, [a.name for a in node.names]):
            self._add('runtime_import')

    def _targets(self, targets):
        for t in targets:
            if isinstance(t, (ast.Tuple, ast.List)):
                self._targets(t.elts)
            elif isinstance(t, (ast.Attribute, ast.Subscript)) and self._cfg_chain(t):
                self._add('POPT_CFG_write')

    def visit_Assign(self, node):
        self._targets(node.targets)
        self.generic_visit(node)

    def visit_AugAssign(self, node):
        self._targets([node.target])
        self.generic_visit(node)

    def visit_AnnAssign(self, node):
        if node.value is not None:
            self._targets([node.target])
        self.generic_visit(node)

    def visit_Delete(self, node):
        self._targets(node.targets)
        self.generic_visit(node)


FACADE_PREFIX = 'Facade'


def facade_violations(cls, module) -> list:
    """ why the class cls (ast.ClassDef in the module tree) is not a facade; [] = it holds no live core object:
    no handler name or getter, no live getter or live attribute read, no singleton, POPT_CFG or USER_DB, and its
    module imports nothing of the core runtime (import_allowed). Defining an attribute of a live name on itself
    (the MHList stand-in's MH_db) is no violation, reading one from another object is """
    forbidden = (set(HANDLER_NAMES) | set(HANDLER_GETTERS) | set(LIVE_GETTERS) | set(LIVE_ATTRS) | set(SINGLETONS)
                 | {'POPT_CFG', 'USER_DB'})
    out = []
    for node in ast.walk(cls):
        if isinstance(node, ast.Name) and node.id in forbidden:
            out.append(f'{cls.name}:{node.lineno} name {node.id}')
        elif isinstance(node, ast.Attribute) and node.attr in forbidden and not (
                isinstance(node.value, ast.Name) and node.value.id == 'self' and node.attr in LIVE_ATTRS):
            out.append(f'{cls.name}:{node.lineno} .{node.attr}')
        elif isinstance(node, ast.FunctionDef) and node.name in forbidden - set(LIVE_ATTRS):
            out.append(f'{cls.name}:{node.lineno} def {node.name}')
        elif (isinstance(node, ast.Call) and _getattr_name(node) is not None
              and _getattr_name(node)[1] in forbidden):
            out.append(f'{cls.name}:{node.lineno} getattr {_getattr_name(node)[1]}')
    for node in ast.walk(module):
        if (isinstance(node, ast.ImportFrom) and node.module and not node.level
                and not import_from_allowed(node.module, [a.name for a in node.names])):
            out.append(f'import {node.module}')
        elif isinstance(node, ast.Import):
            out += [f'import {a.name}' for a in node.names if not import_allowed(a.name)]
    return out


class _Facades:
    """ the facade knowledge over all trees of gui/: proven Facade* classes, per class the attributes built from
    one and the methods returning one, the type of constructor arguments from their call sites """

    def __init__(self, trees):
        trees = list(trees)
        self.classes = {}                       # name -> (ClassDef, module tree), the first of that name
        for tree in trees:
            for node in ast.walk(tree):
                if isinstance(node, ast.ClassDef):
                    self.classes.setdefault(node.name, (node, tree))
        self.proven = frozenset(n for n, (c, t) in self.classes.items()
                                if n.startswith(FACADE_PREFIX) and not facade_violations(c, t))
        self.params, self.attrs, self.returns = {}, {}, {}
        self._walk(trees)

    def is_build(self, node) -> bool:
        return isinstance(node, ast.Call) and _callee(node.func) in self.proven

    def _walk(self, trees):
        """ one pass over every tree with the enclosing class: self.<a> assignments (facade construction or not),
        constructor call sites of gui classes with the kind of argument, returns of the methods """
        good, bad, rets, seen = {}, {}, {}, {}

        def visit(node, cls, fn):
            if isinstance(node, ast.ClassDef):
                cls, fn = node.name, None
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and cls is not None and fn is None:
                fn = node.name
                rets.setdefault((cls, fn), [])
            elif isinstance(node, ast.Assign) and cls is not None:
                for t in node.targets:
                    k = _key(t)
                    if k and k[0] == 's':
                        (good if self.is_build(node.value) else bad).setdefault(cls, set()).add(k[1])
            elif isinstance(node, ast.Return) and fn is not None and node.value is not None:
                rets[(cls, fn)].append(node.value)
            if isinstance(node, ast.Call) and cls is not None:
                c = _callee(node.func)
                if c in self.classes:
                    params = self._init_params(self.classes[c][0])
                    pairs = list(zip(params, node.args)) + [(kw.arg, kw.value) for kw in node.keywords if kw.arg]
                    for name, arg in pairs:
                        if isinstance(arg, ast.Name) and arg.id == 'self':
                            typ = ('obj', cls)
                        elif (isinstance(arg, ast.Attribute) and isinstance(arg.value, ast.Name)
                              and arg.value.id == 'self'):
                            typ = ('bound', cls, arg.attr)
                        else:
                            typ = None
                        seen.setdefault((c, name), set()).add(typ)
            for child in ast.iter_child_nodes(node):
                visit(child, cls, fn)
        for tree in trees:
            visit(tree, None, None)
        for cls, attrs in good.items():
            attrs = attrs - bad.get(cls, set())
            if attrs:
                self.attrs[cls] = attrs
                self.returns[cls] = {fn for (c, fn), values in rets.items() if c == cls and values and all(
                    _key(v) is not None and _key(v)[0] == 's' and _key(v)[1] in attrs for v in values)}
        for (c, name), types in seen.items():
            if len(types) == 1 and None not in types:
                self.params.setdefault(c, {})[name] = next(iter(types))

    @staticmethod
    def _init_params(cls) -> list:
        for node in cls.body:
            if isinstance(node, ast.FunctionDef) and node.name == '__init__':
                return [a.arg for a in node.args.args[1:]]
        return []

    def returns_facade(self, cls_name, method) -> bool:
        return method in self.returns.get(cls_name, ())


def _key(node):
    """ a plain name ('n', x) or self.<x> ('s', x), else None """
    if isinstance(node, ast.Name):
        return ('n', node.id)
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == 'self':
        return ('s', node.attr)
    return None


class _LiveScan:
    """ live_derived / live_handed / live_singletons of one file. accessors: GUI method / property names that
    return a live value (over all of gui/, see live_accessors) """

    def __init__(self, tree, accessors=frozenset(), facades=None):
        self.tree, self.acc = tree, accessors
        self.fac = facades if facades is not None else _Facades([tree])
        self._facade_keys()                     # self.facade: keys holding a facade object, never live
        known = getattr(tree, '_s2_known', None)          # per tree once: handler aliases, singleton aliases
        if known is None:
            base = _base_scanner(tree)
            single = set(SINGLETONS)
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom):
                    single |= {a.asname for a in node.names if a.name in SINGLETONS and a.asname}
            known = tree._s2_known = (frozenset(base._names), frozenset(base._self_attrs) | HANDLER_NAMES,
                                      frozenset(single))
        self.h_names, self.h_self, self.single = known
        self.taint = {}
        self._propagate()

    def _classes(self):
        cached = getattr(self.tree, '_s2_classes', None)
        if cached is None:
            cached = self.tree._s2_classes = [n for n in ast.walk(self.tree) if isinstance(n, ast.ClassDef)]
        return cached

    @staticmethod
    def _stored(cls, param) -> set:
        """ self.<a> = <param> in the class """
        out = set()
        for node in ast.walk(cls):
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Name) and node.value.id == param:
                out |= {('s', t.attr) for t in node.targets if _key(t) and _key(t)[0] == 's'}
        return out

    def is_facade(self, node) -> bool:
        """ node evaluates to a facade object """
        k = _key(node)
        if k is not None:
            return k in self.facade
        if self.fac.is_build(node):
            return True
        if isinstance(node, ast.Call):
            f = node.func
            if _key(f) is not None and _key(f) in self.facade_fn:
                return True                     # self._get_mh() / get_mh(): a bound method returning a facade
            if isinstance(f, ast.Attribute):
                recv = f.value
                if isinstance(recv, ast.Name) and recv.id == 'self':
                    return f.attr in self._self_returns
                typ = self._types.get(_key(recv)) if _key(recv) is not None else None
                if typ is not None:
                    return self.fac.returns_facade(typ, f.attr)
        return False

    def _facade_keys(self):
        cached = getattr(self.tree, '_s2_facade', None)
        if cached is not None and cached[0] is self.fac:     # per tree and facade knowledge once
            self._types, self.facade_fn, self.facade, self._self_returns = cached[1]
            return
        self._find_facade_keys()
        self.tree._s2_facade = (self.fac, (self._types, self.facade_fn, self.facade, self._self_returns))

    def _find_facade_keys(self):
        self._types, self.facade_fn, self.facade = {}, set(), set()
        self._self_returns = set()          # self.m() of a class of this file that returns a facade
        for cls in self._classes():
            self._self_returns |= self.fac.returns.get(cls.name, set())
            for param, typ in self.fac.params.get(cls.name, {}).items():
                keys = {('n', param)} | self._stored(cls, param)
                if typ[0] == 'obj':
                    for k in keys:
                        self._types[k] = typ[1]
                elif self.fac.returns_facade(typ[1], typ[2]):
                    self.facade_fn |= keys
            self.facade |= {('s', a) for a in self.fac.attrs.get(cls.name, ())}
        assigns = [n for n in ast.walk(self.tree) if isinstance(n, ast.Assign)]
        changed = True
        while changed:
            changed = False
            for node in assigns:
                if self.is_facade(node.value):
                    for t in node.targets:
                        k = _key(t)
                        if k is not None and k not in self.facade:
                            self.facade.add(k)
                            changed = True

    def _facade_root(self, node) -> bool:
        """ node is a facade object or an attribute / item / method result of one """
        while True:
            if self.is_facade(node):
                return True
            if isinstance(node, (ast.Attribute, ast.Subscript)):
                node = node.value
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                node = node.func.value
            else:
                return False

    def _is_handler_key(self, k):
        return k is not None and ((k[0] == 'n' and k[1] in self.h_names) or (k[0] == 's' and k[1] in self.h_self))

    def origin(self, node):
        """ why node is a live value (str), None if it is not seen as one """
        if self._facade_root(node):
            return None                         # a facade object and what comes from it: plain data
        if isinstance(node, ast.IfExp):
            return self.origin(node.body) or self.origin(node.orelse)
        if isinstance(node, ast.BoolOp):
            for v in node.values:
                o = self.origin(v)
                if o:
                    return o
            return None
        k = _key(node)
        if k is not None:
            return 'handler' if self._is_handler_key(k) else self.taint.get(k)
        if isinstance(node, ast.Call):
            c = _callee(node.func)
            if c in LIVE_GETTERS:
                return f'{c}()'
            if c in self.acc and isinstance(node.func, ast.Attribute):
                return f'.{c}()'
            if c in LIVE_ELEMENTS and isinstance(node.func, ast.Attribute):
                return self.origin(node.func.value)     # get_all_ports().values(): the live objects in it
            return None                         # a method's result: data
        if isinstance(node, ast.Attribute):
            if node.attr in LIVE_ATTRS or node.attr in self.acc:
                return f'.{node.attr}'
            return self.origin(node.value)      # an attribute of a live object (engine.admin)
        if isinstance(node, ast.Subscript):
            return self.origin(node.value)
        return None

    def _bindings(self):
        """ (target, value) of every binding in the file, built once per tree """
        cached = getattr(self.tree, '_s2_bindings', None)
        if cached is not None:
            return cached
        pairs = []
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Assign):
                pairs += [(t, node.value) for t in node.targets]
            elif isinstance(node, ast.AnnAssign) and node.value is not None:
                pairs.append((node.target, node.value))
            elif isinstance(node, (ast.For, ast.comprehension)):
                pairs.append((node.target, node.iter))
            elif isinstance(node, ast.withitem) and node.optional_vars is not None:
                pairs.append((node.optional_vars, node.context_expr))
        self.tree._s2_bindings = pairs
        return pairs

    def _propagate(self):
        pairs = self._bindings()
        changed = True
        while changed:
            changed = False
            for target, value in pairs:
                o = self.origin(value)
                if not o:
                    continue
                for t in (target.elts if isinstance(target, (ast.Tuple, ast.List)) else [target]):
                    k = _key(t)
                    if (k is not None and k not in self.taint and not self._is_handler_key(k)
                            and k not in self.facade):
                        self.taint[k] = o
                        changed = True

    def returns_live(self) -> set:
        """ names of the methods of this file that return a live value """
        rets = getattr(self.tree, '_s2_returns', None)
        if rets is None:
            rets = []
            for node in ast.walk(self.tree):
                if (isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.args.args
                        and node.args.args[0].arg == 'self'):
                    rets.append((node.name, [r.value for r in ast.walk(node)
                                             if isinstance(r, ast.Return) and r.value is not None]))
            self.tree._s2_returns = rets
        return {name for name, values in rets if any(self.origin(v) for v in values)}

    def counts(self) -> dict:
        c = {}

        def add(cat):
            c[cat] = c.get(cat, 0) + 1
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Attribute):
                v = node.value
                k = _key(v)
                if self._is_handler_key(k):
                    pass                        # popt_handler counts it
                elif isinstance(v, ast.Call) and _callee(v.func) in HANDLER_GETTERS:
                    pass                        # get_PH_mainGUI / popt_handler count it
                elif self.origin(v):
                    add('live_derived')
            elif isinstance(node, ast.Call):
                if (isinstance(node.func, ast.Attribute) and node.func.attr in WRAPPERS
                        and not (isinstance(node.func.value, ast.Name) and node.func.value.id == 'self')
                        and not (_callee(node.func.value) or '').endswith('runner')):
                    add('live_derived')         # self._win.submit(...) / engine_call(...): runs core code
                ga = _getattr_name(node)
                for a in list(node.args) + [kw.value for kw in node.keywords]:
                    o = self.origin(a)
                    if o and not (o == 'handler' and ga is not None):    # getattr(handler, 'x'): popt_handler
                        add('live_handed')
            elif isinstance(node, ast.Name) and node.id in self.single and isinstance(node.ctx, ast.Load):
                add('live_singletons')
        return c


def live_accessors(trees, facades=None) -> frozenset:
    """ the GUI accessors: KNOWN_ACCESSORS and the method names over all trees that return a live value, to a
    fixed point """
    acc = KNOWN_ACCESSORS
    for _ in range(8):
        new = set(acc)
        for tree in trees:
            new |= _LiveScan(tree, acc, facades).returns_live()
        if new == acc:
            break
        acc = frozenset(new)
    return acc


def _base_scanner(tree):
    """ the _Scanner of a tree, built once (its alias search walks the tree to a fixed point) """
    s = getattr(tree, '_s2_scanner', None)
    if s is None:
        s = tree._s2_scanner = _Scanner(tree)
    return s


def _scan_tree(tree, accessors, facades=None) -> dict:
    s = _base_scanner(tree)
    s.counts = {}
    s.visit(tree)
    counts = dict(s.counts)
    for k, v in _LiveScan(tree, accessors, facades).counts().items():
        counts[k] = counts.get(k, 0) + v
    return {k: v for k, v in sorted(counts.items()) if v}


def scan_source(src: str, filename: str = '<src>', accessors=None) -> dict:
    """ {category: count} for one source text (categories with 0 left out); accessors: those of gui/ (scan),
    else the ones this source defines itself """
    tree = ast.parse(src, filename=filename)
    facades = _Facades([tree])
    return _scan_tree(tree, live_accessors([tree], facades) if accessors is None else accessors, facades)


def scan(root=ROOT) -> dict:
    """ {'gui/...py': {category: count}} over root/gui/**.py, files without access left out """
    trees = {}
    gui = os.path.join(root, 'gui')
    for dirpath, dirnames, filenames in os.walk(gui):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for fn in sorted(filenames):
            if not fn.endswith('.py'):
                continue
            path = os.path.join(dirpath, fn)
            rel = os.path.relpath(path, root).replace(os.sep, '/')
            with open(path, encoding='utf-8', errors='replace') as f:
                trees[rel] = ast.parse(f.read(), filename=rel)
    facades = _Facades(trees.values())
    accessors = live_accessors(trees.values(), facades)
    found = {}
    for rel, tree in trees.items():
        counts = _scan_tree(tree, accessors, facades)
        if counts:
            found[rel] = counts
    return dict(sorted(found.items()))


def totals(found: dict) -> dict:
    tot = {c: 0 for c in CATEGORIES}
    for counts in found.values():
        for c, n in counts.items():
            tot[c] = tot.get(c, 0) + n
    return tot


def load_baseline(path=BASELINE) -> dict:
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def write_baseline(path=BASELINE, root=ROOT) -> dict:
    found = scan(root)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(found, f, indent=1, sort_keys=True)
        f.write('\n')
    return found


def rises(found: dict, base: dict) -> list:
    out = []
    for f, counts in sorted(found.items()):
        for c, n in sorted(counts.items()):
            old = base.get(f, {}).get(c, 0)
            if n > old:
                out.append("%s [%s] %d -> %d (way: %s)" % (f, c, old, n, WAY.get(c, 'core/ui_port')))
    return out


def stale(found: dict, base: dict) -> list:
    out = []
    for f, counts in sorted(base.items()):
        if f not in found and not os.path.exists(os.path.join(ROOT, f)):
            out.append("%s: file gone" % f)
            continue
        for c, n in sorted(counts.items()):
            new = found.get(f, {}).get(c, 0)
            if new < n:
                out.append("%s [%s] %d -> %d" % (f, c, n, new))
    return out


def _totals_text(found):
    return ', '.join('%s=%d' % kv for kv in totals(found).items())


class TestUiPortArchS2(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls._found = scan()                 # one scan for the class (the live taint over gui/ takes seconds)

    def setUp(self):
        self.found = self._found
        self.base = load_baseline()

    def test_no_count_rises(self):
        bad = rises(self.found, self.base)
        self.assertEqual(bad, [], "gui/ reaches into the core more often than the baseline allows (S2 guard, "
                                  "SKIZZE_FERN_GUI §3.4) - use the facade instead:\n  " + '\n  '.join(bad)
                         + "\ntotals now: " + _totals_text(self.found))

    def test_baseline_not_above_reality(self):
        bad = stale(self.found, self.base)
        self.assertEqual(bad, [], "access was removed, the ratchet must follow - Baseline senken: "
                                  "python3 -m tests.test_ui_port_arch_s2 --write-baseline\n  " + '\n  '.join(bad))

    def test_reasoned_caps(self):
        """ a reasoned exception (REASONED_CAPS) stays exactly at its cap: more is a new reach into the core, less
            means the reason is gone and the entry with it """
        for path, cap in REASONED_CAPS.items():
            self.assertEqual(self.base.get(path), cap, path)
            self.assertEqual(self.found.get(path), cap, path)

    def test_baseline_sorted_and_known_categories(self):
        self.assertEqual(list(self.base), sorted(self.base))
        for f, counts in self.base.items():
            self.assertTrue(set(counts) <= set(CATEGORIES), f)
            self.assertTrue(all(isinstance(n, int) and n > 0 for n in counts.values()), f)

    def test_total_reported(self):
        tot = totals(self.found)
        self.assertEqual(tuple(tot), CATEGORIES)
        base_tot = totals(self.base)
        for c in CATEGORIES:
            self.assertLessEqual(tot[c], base_tot[c], "totals now: %s / baseline: %s"
                                 % (_totals_text(self.found), _totals_text(self.base)))


class TestScanPatterns(unittest.TestCase):

    def _scan_file(self, src):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, 'gui', 'sub'))
            with open(os.path.join(tmp, 'gui', 'sub', 'x.py'), 'w', encoding='utf-8') as f:
                f.write(src)
            return scan(tmp).get('gui/sub/x.py', {})

    def test_scan_finds_known_patterns(self):
        src = '\n'.join((
            "from cfg.popt_config import POPT_CFG",
            "from cfg.popt_config import POPT_CFG as PC",
            "from UserDB.UserDBmain import USER_DB",                    # runtime_import 1 (IMPORT_PURE_DEPS)
            "class W:",
            "    def __init__(self, root):",
            "        self._popt_handler = root.get_PH_mainGUI()",          # get_PH 1
            "        self._ph = root.get_popt_handler()",
            "    def run(self, conn):",
            "        self._popt_handler.get_all_ports()",                   # handler 1
            "        self._ph.port_manager.x = 1",                          # handler 2 (alias); live_derived 1
            "        ph = self._root.get_PH_mainGUI()",                     # get_PH 2
            "        ph.close_popt()",                                      # handler 3 (alias)
            "        getattr(self._popt_handler, 'connection_manager', None)",  # handler 4
            "        self._root.get_PH_mainGUI().api",                      # get_PH 3, handler 5
            "        c = self._root.get_conn()",                            # get_conn 1
            "        USER_DB.get_entry('MD1XYZ')",                          # USER_DB 1
            "        POPT_CFG.set_gpio_cfg({})",                            # write 1
            "        PC.save_MAIN_CFG_to_file()",                           # write 2 (alias)
            "        POPT_CFG.right_level_tab['a'] = {}",                   # write 3
            "        POPT_CFG.global_rights.update({})",                    # write 4
            "        del POPT_CFG.prp_cfg['x']",                            # write 5
            "        POPT_CFG.request_save()",                              # write 6
            "        conn.rx_tx_buf_guiData.buffer_read_all()",             # buffers 1
            "        self._port.dualPort_monitor_buf = []",                 # buffers 2
        ))
        self.assertEqual(self._scan_file(src), {
            'get_PH_mainGUI': 3, 'popt_handler': 5, 'get_conn': 1, 'USER_DB': 1, 'POPT_CFG_write': 6,
            'buffers': 2, 'live_derived': 1, 'runtime_import': 1})          # .x on the live port manager the handler handed out

    def test_scan_ignores_counter_cases(self):
        src = '\n'.join((
            '"""get_PH_mainGUI() USER_DB POPT_CFG.set_x() self._popt_handler.y get_conn()"""',
            "from cfg.popt_config import POPT_CFG",
            "# self._popt_handler.get_all_ports(); POPT_CFG.set_gpio_cfg({}); get_conn()",
            "def get_PH_mainGUI(self):",
            "    return None",
            "def get_conn(self):",
            "    '''USER_DB.get_entry()'''",
            "    s = 'POPT_CFG.set_x() get_PH_mainGUI() rx_tx_buf_guiData'",
            "    a = POPT_CFG.get_port_CFGs()",
            "    b = POPT_CFG.load_guiPARM_main()",
            "    c = POPT_CFG.global_rights['x']",
            "    d = POPT_CFG.get_stat_CFGs()[0]",
            "    self._popt_handler = None",
            "    mon_buf = []; self._tx_buff_var = 1; conn.get_tx_buff_len",
            "    replace_StringVARS(port_handler=self.x)",
        ))
        self.assertEqual(self._scan_file(src), {'POPT_CFG_read': 2})     # get_port_CFGs, get_stat_CFGs: reads

    def test_scan_finds_live_patterns(self):
        src = '\n'.join((
            "from sound.popt_sound import SOUND",
            "from ax25aprs.aprs_read_marks import READ_MARKS as RM",      # its home since APRS-56 c
            "class Win:",
            "    def __init__(self, popt_handler):",
            "        self._engine = popt_handler.get_routing_engine()",     # handler 1 (counted there)
            "    @property",
            "    def engine(self):",
            "        return self._engine",
            "    def admin(self):",
            "        return self._engine.admin if self._engine is not None else None",   # derived 1
            "    def run(self):",
            "        self._engine.post('gui', 1)",                          # derived 2
            "class Tab:",
            "    def go(self, win, root):",
            "        win.engine.route_trace('MD1XYZ')",                     # derived 3
            "        admin = win.admin()",
            "        admin.link_put({})",                                   # derived 4
            "        win.submit(admin.link_set, 1)",                        # derived 5 (wrapper), 6; handed 1
            "        win.engine_call('measure', 'MD1XYZ', 1)",              # derived 7 (wrapper)
            "        port_choices(win.engine)",                             # handed 2
            "        for p in root.get_all_ports().values():",              # derived 8 (.values on a live result)
            "            p.device_is_running",                              # derived 9 (p: a live port)
            "        SOUND.new_conn_sound()",                               # singleton 1
            "        RM.mark('x')",                                         # singleton 2
        ))
        self.assertEqual(self._scan_file(src), {
            'popt_handler': 1, 'live_derived': 9, 'live_handed': 2, 'live_singletons': 2,
            'runtime_import': 2})                       # the two singleton imports (sound, ax25aprs)

    def test_live_scan_ignores_data_and_own_runner(self):
        src = '\n'.join((
            "class Win:",
            "    def __init__(self, root):",
            "        self.runner = Runner()",
            "        rows = root.query_rows()",                              # no live getter
            "        rows.append(1)",
            "    def submit(self, fnc, *args):",
            "        self.runner.submit(fnc, *args)",                        # the window's own runner
            "    def again(self):",
            "        self.submit(print, 1)",                                 # own method, data argument
            "        n = self._root.get_all_ports().keys()",                 # .keys counts, n is data
            "        n.sort()",
            "        s = 'SOUND get_mh() engine.admin'",
        ))
        self.assertEqual(self._scan_file(src), {'live_derived': 1})

    def test_scan_cfg_read_and_runtime_import(self):
        src = '\n'.join((
            "from cfg.popt_config import POPT_CFG",                     # allowed (uses counted)
            "from cfg.popt_config import POPT_CFG as PC",
            "from cfg.logger_config import logger",                     # allowed
            "from cfg.string_tab_rights import STR_TABLE_RIGHTS",       # allowed (texts)
            "from cfg.schema.gui import X",                             # allowed (schema)
            "from cfg.web_cfg import getNew_web_cfg",                   # allowed (cfg.<area>_cfg)
            "from prp.prp_const import PRP_FLAG",                       # allowed (constants)
            "from core.ui_port.client import UiClient",                 # allowed (facade)
            "import fnc.str_fnc",                                       # allowed (pure helper)
            "from fnc.os_fnc import is_linux",                          # allowed (IMPORT_PURE, proven)
            "from fnc.one_wire_fnc import get_sensors",                 # import 1
            "from bbs import BBS",                                      # import 2
            "import core.security.engine, cfg.constant",                # import 3 (only the security module)
            "from . import sibling",                                    # relative: not counted
            "def f():",
            "    POPT_CFG.get_guiCFG_language()",                       # allowed (GUI area)
            "    PC.load_guiPARM_main()",                               # allowed (GUI area)
            "    POPT_CFG.get_port_CFGs()",                             # read 1
            "    PC.get_stat_CFG_keys()",                               # read 2 (alias)
            "    POPT_CFG.set_gpio_cfg({})",                            # write, not read
        ))
        self.assertEqual(self._scan_file(src), {'POPT_CFG_read': 2, 'POPT_CFG_write': 1, 'runtime_import': 3})

    def test_known_accessor_without_its_definition(self):
        # TESTWACHE-60: a tab that calls win.admin() counts even when no file defines admin() any more
        src = '\n'.join((
            "class Tab:",
            "    def go(self, win):",
            "        admin = win.admin()",
            "        admin.link_put({})",                                   # derived 1
            "        win.engine.route_trace('MD1XYZ')",                     # derived 2
            "        port_choices(win.popt)",                               # handed 1
        ))
        self.assertEqual(self._scan_file(src), {'live_derived': 2, 'live_handed': 1})

    def test_facade_objects_are_not_live(self):
        # TESTWACHE-65: a proven Facade* class, the attribute built from it, a method returning it, a constructor
        # argument typed by its call sites (the window itself, the bound method) - none of it counts as live
        src = '\n'.join((
            "from cfg.logger_config import logger",
            "class FacadeXY:",
            "    def __init__(self, ui):",
            "        self._ui = ui",
            "    @property",
            "    def MH_db(self):",                                          # defines a live name: allowed
            "        return {}",
            "    def get_sort_mh_entry(self):",
            "        return self._ui.query('mh.list')",
            "class Win:",
            "    def __init__(self, ui):",
            "        self._mh = FacadeXY(ui)",
            "        self._plot = Plot(self, self)",
            "        self._fields = Fields(self.get_mh)",
            "    def get_mh(self):",
            "        return self._mh",
            "    def run(self):",
            "        self._mh.get_sort_mh_entry()",
            "        mh = self.get_mh()",
            "        mh.MH_db.items()",
            "        show(self._mh, mh.MH_db)",
            "class Plot:",
            "    def __init__(self, frame, root_win):",
            "        self._mh = root_win.get_mh()",
            "        self._mh.MH_db.items()",
            "class Fields:",
            "    def __init__(self, get_mh):",
            "        self._get_mh = get_mh",
            "    def read(self):",
            "        getattr(self._get_mh(), 'parm_x', None)",
        ))
        self.assertEqual(self._scan_file(src), {})

    def test_facade_with_a_live_access_is_no_facade(self):
        # the proof fails (a live getter in the class): its objects count as live again
        src = '\n'.join((
            "class FacadeBad:",
            "    def __init__(self, root):",
            "        self._mh = root.get_mh()",                             # live getter: not a facade
            "class Win:",
            "    def __init__(self, root):",
            "        self._x = FacadeBad(root)",
            "    def get_mh(self):",
            "        return self._x",
            "    def run(self, root):",
            "        root.get_mh().MH_db.items()",                          # live (the core's get_mh)
        ))
        found = self._scan_file(src)
        self.assertGreaterEqual(found.get('live_derived', 0), 2, found)
        tree = ast.parse(src)
        cls = next(n for n in ast.walk(tree) if isinstance(n, ast.ClassDef) and n.name == 'FacadeBad')
        self.assertTrue(facade_violations(cls, tree))
        self.assertNotIn('FacadeBad', _Facades([tree]).proven)

    def test_facade_typing_needs_every_call_site(self):
        # one call site hands something else than the window: the argument stays untyped, get_mh() is live
        src = '\n'.join((
            "class FacadeXY:",
            "    def __init__(self, ui):",
            "        self._ui = ui",
            "class Win:",
            "    def __init__(self, ui, other):",
            "        self._mh = FacadeXY(ui)",
            "        Plot(self)",
            "        Plot(other)",
            "    def get_mh(self):",
            "        return self._mh",
            "class Plot:",
            "    def __init__(self, root_win):",
            "        root_win.get_mh().MH_db.items()",
        ))
        self.assertEqual(self._scan_file(src).get('live_derived'), 2)    # .MH_db, .items on the untyped result

    def test_new_file_is_red(self):
        found = {'gui/new.py': {'get_conn': 1}}
        bad = rises(found, {})
        self.assertEqual(len(bad), 1)
        self.assertIn('gui/new.py [get_conn] 0 -> 1', bad[0])
        self.assertIn('core/ui_port', bad[0])

    def test_lowered_count_needs_new_baseline(self):
        base = {'gui/guiMain/guiMain.py': {'popt_handler': 3}}
        self.assertEqual(stale({'gui/guiMain/guiMain.py': {'popt_handler': 2}}, base),
                         ['gui/guiMain/guiMain.py [popt_handler] 3 -> 2'])
        self.assertEqual(stale({}, {'gui/gone_for_good.py': {'USER_DB': 1}}), ['gui/gone_for_good.py: file gone'])


class TestFacadeClasses(unittest.TestCase):
    """ TESTWACHE-65: what the ratchet takes as a facade is one: every Facade* class of gui/ that passes the
    proof holds no live core object (facade_violations) and asks the core only under names the real registry of
    the facade knows (queries, snapshots, commands after areas.load()); FacadeMH (the MH window) is one """

    @classmethod
    def setUpClass(cls):
        trees = {}
        for dirpath, dirnames, filenames in os.walk(os.path.join(ROOT, 'gui')):
            dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
            for fn in sorted(filenames):
                if fn.endswith('.py'):
                    path = os.path.join(dirpath, fn)
                    with open(path, encoding='utf-8', errors='replace') as f:
                        trees[os.path.relpath(path, ROOT)] = ast.parse(f.read())
        cls.facades = _Facades(trees.values())

    def test_mh_window_facade_is_proven(self):
        self.assertIn('FacadeMH', self.facades.proven,
                      facade_violations(*self.facades.classes['FacadeMH']) if 'FacadeMH' in self.facades.classes
                      else 'FacadeMH gone')

    # R62b (DEV-Rechte, KOORDINATION way a): general transports that pass the names on as a parameter only. They
    # count as proven facades but ask no fixed name; a listed class that asks one is red (it must leave the list).
    GENERIC_FACADE_TRANSPORTS = {
        'FacadeWriter': 'gui/guiRightLevelEditor: general cfg.set writer over UiClient/CfgMirror, '
                        'the area name comes in as a parameter',
    }

    def test_proven_facades_ask_only_facade_names(self):
        import re
        import logging
        from unittest import mock
        from core.ui_port import commands, queries
        try:
            from core.ui_port import areas
        except ImportError:
            areas = None
        if areas is not None:
            with mock.patch.object(logging.getLogger('PoPT'), 'error'):     # a module that cannot load here
                areas.load()
        known = set(queries.QUERIES) | set(queries.SNAPSHOTS) | set(commands.COMMANDS)
        pattern = re.compile(r'^[a-z][a-z0-9_]*(\.[a-z0-9_]+)+$')
        for name in sorted(self.facades.proven):
            cls, _tree = self.facades.classes[name]
            asked = {n.args[0].value for n in ast.walk(cls)
                     if isinstance(n, ast.Call) and n.args and isinstance(n.args[0], ast.Constant)
                     and isinstance(n.args[0].value, str) and pattern.match(n.args[0].value)}
            with self.subTest(name):
                if name in self.GENERIC_FACADE_TRANSPORTS:
                    self.assertEqual(sorted(asked), [], f'{name}: listed as a generic transport, but asks fixed '
                                                        f'names - take it off GENERIC_FACADE_TRANSPORTS')
                    continue
                self.assertTrue(asked, f'{name}: asks no facade name at all')
                self.assertEqual(sorted(asked - known), [], f'{name}: asks names the facade does not know')


if __name__ == '__main__':
    if '--write-baseline' in sys.argv:
        res = write_baseline()
        print("%s: %d files, %s" % (os.path.relpath(BASELINE, ROOT), len(res), _totals_text(res)))
    else:
        unittest.main()
