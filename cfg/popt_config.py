import copy
import functools
import glob
import hashlib
import logging
import os
import pickle
import re
import shutil
import threading
import time

from cfg import cfg_notices
from cfg.default_config import getNew_BBS_cfg, getNew_maniGUI_parm, \
    getNew_APRS_ais_cfg, getNew_MH_cfg, getNew_digi_cfg, getNew_station_cfg, getNew_port_cfg, getNew_mcast_cfg, \
    getNew_mcast_channel_cfg, getNew_1wire_cfg, getNew_gpio_cfg, getNew_fwdStatistic_cfg, getNew_globalRights, \
    getNew_RightLevelTab, getNew_APRS_IGate_cfg, getNew_APRS_DIGI_cfg, getNew_PRP_cfg, getNew_shutdown_cfg, \
    getNew_APRS_srv_cfg, getNew_BBS_FWD_cfg
from core.routing.config import getNew_routing_cfg, normalize_routing_cfg
from core.security.config import getNew_security_cfg, normalize_security_cfg, SECURITY_CLI_CMDS

from cfg.constant import VER, CFG_data_path, CFG_MAIN_data_file, MAX_PORTS, DEF_TEXTSIZE, CLI_TYP_SYSOP, CLI_TYP_NO_CLI
from cfg.cfg_fnc import load_fm_pickle_file, get_all_stat_CFGs, del_user_data, write_file_atomic, \
    CFG_SECRET_MODE, keep_bad_copy, secure_cfg_files, save_station_CFG_to_file, is_safe_call_dirname, \
    load_all_port_cfg_fm_file, save_all_port_cfg_to_file
from cfg.dir_rule import DIR_FIELDS, area_refusal as dir_refusal, note_set as dir_note_set
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger, getNew_logging_cfg, apply_logging_cfg
from cfg.units import getNew_unit_cfg, normalize_unit_cfg
from cfg.converse_cfg import getNew_converse_cfg, normalize_converse_cfg
from cfg.guestbook_cfg import getNew_guestbook_cfg, normalize_guestbook_cfg
from cfg.printer_cfg import getNew_printer_cfg, normalize_printer_cfg
from cfg.net_inventory_cfg import getNew_net_inventory_cfg, normalize_net_inventory_cfg
from cfg.dx_mode_cfg import getNew_dx_mode_cfg, normalize_dx_mode_cfg
from cfg.stat_audit_export_cfg import getNew_stat_audit_export_cfg
from cfg.stat_compaction_cfg import getNew_stat_compaction_cfg
from cfg.pms_compose_cfg import getNew_pms_quote_cfg, getNew_pms_signatures_cfg
from cfg.pms_footer_cfg import default_config as getNew_pms_footer_cfg
from cfg.route_audit_cfg import getNew_route_audit_cfg
from cfg.sd_mode_const import getNew_sd_mode_cfg
from automation.rules_store import getNew_automation_rules_cfg, normalize_automation_rules_cfg
from cfg.planner_cfg import getNew_planner_cfg, normalize_planner_cfg
from cfg.aprs_srv_cfg import normalize_aprs_srv_cfg
from cfg.station_info_cfg import getNew_station_info_cfg, normalize_station_info_cfg
from cfg.mail_srv_cfg import getNew_mail_srv_cfg, normalize_mail_srv_cfg
from cfg.station_text_cfg import STAT_KEY as STATION_TEXT_KEY, normalize_station_text_cfg
from cfg.ext_process_cfg import normalize_ext_process_cfg, refused_adevice
from cfg.txlock_cfg import getNew_txlock_cfg, normalize_txlock_cfg
from cfg.ft_cfg import getNew_ft_cfg, normalize_ft_cfg
from cfg.db_cfg import getNew_db_cfg, getNew_db_maint_cfg, normalize_db_cfg, normalize_db_maint_cfg
from cfg.web_cfg import AREAS as WEB_AREAS, RANGES as WEB_RANGES, getNew_web_cfg, normalize_web_cfg
from cfg.notify_cfg import getNew_notify_cfg, normalize_notify_cfg
from cfg.mqtt_cfg import getNew_mqtt_cfg, normalize_mqtt_cfg
from cfg.plot_export_cfg import getNew_plot_export_cfg, normalize_plot_export_cfg
from cfg.rx_echo_cfg import getNew_rx_echo_cfg, normalize_rx_echo_cfg, links_from_cfg, cfg_from_links
from cfg.cfg_writer import BackgroundFileWriter
from cfg.cfg_versions import AreaVersions, writer_areas
from cfg.cfg_migrate import CFG_SCHEMA, SCHEMA_KEY, STEPS_KEY, OBSOLETE_KEYS, all_steps, migrate_main_cfg, \
    merge_defaults
from cfg.cfg_backup import make_backup
from cfg.runtime_store import RUNTIME_FILES, RuntimeFile, move_keys

# Station config keys that are not in getNew_station_cfg() (absent = feature not used) but must survive the
# update to the current defaults at load: the text variants of PRIO 52 (cfg/station_text_cfg.py) and the prompt
# template of a station (DEV-CLI U1, CLI>CONFIG-9), the WinSTOP ticks of a station (DEV-CLI, CLI>CONFIG-10)
# and the texts with the switch 'ANSI' (R83-2 D4, cfg/station_text_cfg.ANSI_TEXTS_KEY)
STAT_OPTIONAL_KEYS = (STATION_TEXT_KEY, 'stat_parm_prompt', 'stat_parm_winstop', 'stat_parm_ansi_texts')

# Entries of conn_history kept in popt_cfg.popt; 0 = all. Autosave V2 S3 (history in the SQL DB)
# keeps the newest 500 here for older PoPT versions.
CONN_HIST_KEEP = 0


def _typed_value(default, value):
    """ (ok, value) of a stored station/port value against the type of its factory value: a value of a clearly
    wrong type (broken file, foreign tool) is converted where the meaning is plain, else not ok. A factory value
    None, or a type not listed, accepts anything. Bytes stay: older versions stored e.g. the KISS commands as
    bytes, the code using them converts that format (ax25Kiss). """
    if default is None or isinstance(value, (bytes, bytearray)):
        return True, value
    if isinstance(default, bool):
        return (True, value) if isinstance(value, bool) or value in (0, 1) else (False, None)
    if isinstance(default, (int, float)):
        if isinstance(value, (int, float)):
            return True, value
        if isinstance(value, str):
            try:
                return True, type(default)(value.strip())
            except ValueError:
                return False, None
        return False, None
    if isinstance(default, (list, tuple)):
        if isinstance(value, (list, tuple)):
            return True, value
        if isinstance(value, str):
            return True, [value] if value.strip() else []
        return False, None
    if isinstance(default, dict):
        return (True, value) if isinstance(value, dict) else (False, None)
    if isinstance(default, str):
        return (True, value) if isinstance(value, str) else (False, None)
    return True, value


def _typed_record(defaults: dict, stored: dict, what: str) -> dict:
    """ defaults filled with the stored values; values of a wrong type converted or left at the factory value,
    with one WARNING naming the keys (old configs hunt, KOORDINATION>CONFIG-37) """
    replaced = []
    for key, default in defaults.items():
        if key not in stored:
            continue
        ok, value = _typed_value(default, stored[key])
        if ok:
            defaults[key] = value
            if value is not stored[key] and value != stored[key]:
                replaced.append('{}={!r}->{!r}'.format(key, stored[key], value))
        else:
            replaced.append('{}={!r}->factory'.format(key, stored[key]))
    if replaced:
        logger.warning('{}: values of a wrong type: {}'.format(what, ', '.join(replaced)[:500]))
    return defaults


def _valid_port_id(port_id) -> bool:
    return isinstance(port_id, int) and not isinstance(port_id, bool) and 0 <= port_id < MAX_PORTS


def _cfg_sizes(cfg: dict) -> str:
    """ 'key=len, ...' of the config sections for one DEBUG line """
    parts = []
    for conf_k, conf in cfg.items():
        try:
            parts.append(f'{conf_k}={len(conf)}')
        except TypeError:
            parts.append(f'{conf_k}=-')
    return ', '.join(parts)


VERSION_KEY = 'popt_ver'           # PoPT version that wrote popt_cfg.popt last (R43)
VERSION_COPY_TAG = '.bak-'          # popt_cfg.popt.bak-<version>: copy before another version saves
VERSION_COPIES = 3


def _locked(method):
    """ Run a Main_CFG method under self._cfg_lock (RLock: locked methods may call each other).
    For every public method that writes into self._config (tests/test_popt_config_lock.py).
    A writer also counts its areas up (cfg/cfg_versions.py, Fern-GUI S2); the outermost call announces them
    after the lock is released. """
    areas_of = functools.partial(writer_areas, method.__name__)

    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        versions = getattr(self, 'versions', None)
        if versions is None:
            with self._cfg_lock:
                return method(self, *args, **kwargs)
        versions.enter()
        try:
            with self._cfg_lock:
                try:
                    return method(self, *args, **kwargs)
                finally:
                    areas = areas_of(args if args else tuple(kwargs.values()))
                    if areas:
                        versions.bump(*areas)
        finally:
            versions.leave()
    return wrapper


def _key_list(cfg: dict) -> str:
    """ ': A, B' for a log line, '' if empty """
    return f": {', '.join(str(k) for k in cfg)}" if cfg else ''


def _audit_station_info(old: dict, new: dict):
    """ P159 (SECURITY>KOORDINATION-716 MUSS 2): each change of public or addr of the station map into the security
    audit - the access key and 'public on/off' or 'addr set/cleared', never the address. Never raises. """
    try:
        from cfg.station_info_cfg import audit_lines
        lines = audit_lines(old, new)
        if not lines:
            return
        from core.security import get_security
        sec = get_security()
        for key, what in lines:
            sec.audit('cfg', 'station_info', access=key, change=what)
    except Exception as ex:     # noqa: BLE001 - the setting is stored; a missing audit line is logged
        logger.warning(f"Main CFG: station_info audit: {type(ex).__name__}")


def _normalize_alias_cfg(raw) -> dict:
    """ cli/cli_alias.normalize_alias_cfg (DEV-CLI); without it a deep copy of a dict of dicts,
    so stored aliases are kept until the CLI part is there. """
    try:
        from cli.cli_alias import normalize_alias_cfg
    except ImportError:
        if not isinstance(raw, dict):
            return {}
        return {str(typ): dict(aliases) for typ, aliases in raw.items() if isinstance(aliases, dict)}
    return normalize_alias_cfg(raw)



def _dir_kept(area: str, old, new: dict) -> tuple:
    """ R83 (cfg/dir_rule): (new with its target folder, '') - or, for a folder the rule refuses (inside the PoPT
        folder or data/: the import with --local, a caller without the check before), (new with the stored folder,
        the reason). Pure: the setter logs it (log_throttled, a no-op on the GUI's transaction copy) """
    reason = dir_refusal(area, new, old)
    if not reason:
        return new, ''
    field = DIR_FIELDS[area][0]
    return dict(new, **{field: old.get(field, '') if isinstance(old, dict) else ''}), reason


class Main_CFG:
    def __init__(self):
        logger.info('Main CFG: Init')
        self._config = {}
        self._save_lock = threading.Lock()      # one writer of the main config file at a time
        # Writers of self._config hold this lock (@_locked); dump_main_bytes() takes a consistent
        # snapshot under it. __init__, loading and migration run before any other thread.
        self._cfg_lock = threading.RLock()
        self.versions = AreaVersions()          # version per area (cfg/cfg_versions.py, Fern-GUI S2)
        self._port_files_ver = 0                # version of port_cfgs last in the port files (request_save)
        self._dump_gen = 0                      # number of the last snapshot taken
        self._saved_gen = 0                     # number of the snapshot in the file
        self._saved_digest = None               # sha256 of the bytes this run last wrote (PRIO 164 S4, M5)
        self._saves_unchanged = 0               # saves left out: the same bytes in the file (KOORDINATION>CORE-249)
        self._unchanged_lock = threading.Lock()  # its own lock: counted under _save_lock and under _bg_lock
        # Background saving (K2): request_save() hands snapshots to self._writer
        self._bg_lock = threading.Lock()        # snapshot number + submit in the same order
        self._bg_gen = 0                        # number of the newest snapshot given to the writer
        self._bg_digest = None                  # sha256 of that snapshot (PRIO 164 S4, M5)
        self._writer = None                     # BackgroundFileWriter, created by the first request_save()
        self._writer_closed = False             # after close_saves() every save is synchronous
        self._saves_discarded = False           # after discard_saves() nothing is written any more
        self._runtime = {}                      # name -> RuntimeFile (Autosave V2, cfg/runtime_store.py)
        self._move_backup = ''                  # backup dir of this start before data moved (backup_before_move)
        self._default_cfg_tab = {
            ##########################
            SCHEMA_KEY: CFG_SCHEMA,             # file layout version (cfg/cfg_migrate.py)
            STEPS_KEY: all_steps,               # migration steps that ran on the file (U-5)
            VERSION_KEY: '',                    # PoPT version that wrote the file last (set at every start, R43)
            'first_setup': False,
            ##########################
            # Logging
            'log_cfg': getNew_logging_cfg,      # retention/size of the log files (cfg/logger_config.py)
            ##########################
            # Units of the display (cfg/units.py); stored values stay metric
            'unit_cfg': getNew_unit_cfg,
            'shutdown_cfg': getNew_shutdown_cfg,   # disconnect time limit at shutdown (core/shutdown_disconnect.py)
            'converse': getNew_converse_cfg,   # Converse settings (cfg/converse_cfg.py, DEV-Converse)
            'guestbook': getNew_guestbook_cfg,     # node CLI guestbook, default off (cfg/guestbook_cfg.py, DEV-CLI)
            'net_inventory': getNew_net_inventory_cfg,   # network inventory, default off (cfg/net_inventory_cfg.py, DEV-UserDB)
            'dx_mode_cfg': getNew_dx_mode_cfg,   # DX mode, by hand only (cfg/dx_mode_cfg.py, DEV-Core PRIO 53)
            'automation_rules_cfg': getNew_automation_rules_cfg,  # own rules (automation/rules_store.py)
            'planner_cfg': getNew_planner_cfg,   # planner settings (cfg/planner_cfg.py, DEV-Scheduler PRIO 69)
            'printer_cfg': getNew_printer_cfg,  # dot matrix/line printer, default off (cfg/printer_cfg.py, DEV-TNC)
            # audit export into a file, default off (cfg/stat_audit_export_cfg.py, DEV-Statistik U8)
            'stat_audit_export': getNew_stat_audit_export_cfg,
            # statistics retention, local (cfg/stat_compaction_cfg.py, DEV-Statistik S2b)
            'stat_compaction': getNew_stat_compaction_cfg,
            # SD card protection mode and its intervals, local (cfg/sd_mode.py, DEV-Core PRIO 164 S2)
            'sd_mode_cfg': getNew_sd_mode_cfg,
            # writing mails in the message center: signatures, quote (cfg/pms_compose_cfg.py, PRIO 86)
            'pms_signatures': getNew_pms_signatures_cfg,
            'pms_quote': getNew_pms_quote_cfg,
            # mail footer: on, full version (cfg/pms_footer_cfg.py, PRIO 90, doc/protokolle/bbs_mail_fusszeile.md)
            'pms_footer': getNew_pms_footer_cfg,
            # route audit thresholds + hidden suggestions (cfg/route_audit_cfg.py, DEV-Statistik PRIO 73 R6)
            'route_audit_cfg': getNew_route_audit_cfg,
            'ext_process': list,               # managed programs, e.g. Direwolf (cfg/ext_process_cfg.py, DEV-Direwolf)
            'txlock_cfg': getNew_txlock_cfg,   # TX lock between Dire Wolf ports, none = off (cfg/txlock_cfg.py, R83)
            'ft_cfg': getNew_ft_cfg,            # file transfer reception (cfg/ft_cfg.py, DEV-FileTransfer)
            'db_cfg': getNew_db_cfg,           # database backend + login (cfg/db_cfg.py), restart needed
            'db_maint_cfg': getNew_db_maint_cfg,   # nightly DB backup/check (core/db_nightjob.py)
            'cli_alias': {},    # CLI command aliases {CLI type: {ALIAS: command line}} (DEV-CLI CLI-22)
            ##########################
            # RX-Echo rules, applied when a port starts (cfg/rx_echo_cfg.py)
            'rx_echo_cfg': getNew_rx_echo_cfg,
            ##########################
            # -- BBS
            'bbs_main': getNew_BBS_cfg,
            'bbs_fwd_statistics': {},
            'bbs_mail_servers': getNew_mail_srv_cfg,     # POP3 (later NNTP, SMTP) of the BBS (BBS-126, local only)
            # 'pms_home_bbs': getNew_BBS_FWD_cfg,
            ##########################
            # -- MH
            'mh_cfg': getNew_MH_cfg,
            ##########################
            # -- APRS (node/IGate tables, tracer, message pool: data/aprs_runtime.popt, Autosave V2 S2)
            'aprs_ais':   getNew_APRS_ais_cfg,
            'aprs_igate': getNew_APRS_IGate_cfg,
            'aprs_digi':  getNew_APRS_DIGI_cfg,
            'aprs_srv':   getNew_APRS_srv_cfg,      # built-in APRS server (PRIO 74, local only)
            ##########################
            # -- station map MAP (P159): which access the CLI shows to other users; none by default
            'station_info': getNew_station_info_cfg,
            ##########################
            # -- GUI
            # GUI Main
            'gui_main_parm': getNew_maniGUI_parm,
            'gui_channel_vars': {},
            'gui_pacman':       {},     # Netplan per Channel
            'netplan':          {},     # Netplan all Data
            'net_live_edges':   {},     # live edges of the core (core/netgraph/live.py), runtime, never exported
            'conn_history':     [],
            ##########################
            # -- Beacon
            'beacon_tasks': [],
            ##########################
            # -- Dual Port (old key, kept for older versions) / port group (DEV-AX25, N35)
            'dualPort_cfg': {},
            'portGroup_cfg': {},
            ##########################
            # -- DIGI
            'digi_cfg': {},
            ##########################
            # -- PIPE CFGs
            # 'pipe_cfg': self._load_PIPE_CFG_fm_file,
            'pipe_cfgs': {},
            ##########################
            # -- Routing
            'routing': getNew_routing_cfg,
            ##########################
            # -- Security (IP bans, core/security)
            'security': getNew_security_cfg,
            ##########################
            # -- Web interface (cfg/web_cfg.py, DEV-Web); local only, never written remotely
            'web': getNew_web_cfg,
            ##########################
            # -- Notifications (cfg/notify_cfg.py, Headless S2); off by default
            'notify': getNew_notify_cfg,
            ##########################
            # -- MQTT / Home Assistant (cfg/mqtt_cfg.py, PRIO 107); off by default, local only
            'mqtt_cfg': getNew_mqtt_cfg,
            ##########################
            # -- timed plot export (cfg/plot_export_cfg.py, PRIO 184 rest e); empty by default
            'plot_export_cfg': getNew_plot_export_cfg,
            ##########################
            # -- STATION CFGs
            'stat_cfgs': {},
            ##########################
            # -- PORT CFGs
            'port_cfgs': {},
            'block_list': {},
            ##########################
            # -- MCast CFG
            'mcast_cfg': getNew_mcast_cfg,
            ##########################
            # -- 1Wire CFG
            '1wire_cfg': getNew_1wire_cfg,
            ##########################
            # -- GPIO CFG
            'gpio_cfg': getNew_gpio_cfg,
            ##########################
            # -- PRP/CLI Rechte Global
            'glb_rights': getNew_globalRights,
            'right_level_tab': getNew_RightLevelTab,    # Rechte Level
            'cli_rights': 0,    # last applied version of cli.cli_const.CLI_RIGHTS_MIGRATION (state)
            ##########################
            # -- PRP Optionen
            'prp_cfg': getNew_PRP_cfg,
        }
        """ Main CFGs """
        secure_cfg_files(extra=[spec[0] for spec in RUNTIME_FILES.values()])     # B-0481: older files 664 -> 600
        self._load_CFG_fm_file()        # Other Configs
        self._copy_on_version_change()  # popt_cfg.popt.bak-<old version> before anything is saved (R43)
        migrate_main_cfg(self._config)  # schema check, backup, one-time migrations
        runtime_moved = self._init_runtime_files()  # runtime data in own files (Autosave V2)
        self._set_all_default_CFGs()
        self._clean_old_CFGs()
        self._update_old_CFGs()
        """"""
        # self._load_PIPE_CFG_fm_file()
        """ Station CFGs """
        self._load_STAT_CFG_fm_file()   # Station Configs
        self._update_old_STAT_CFGs()
        self._clean_orphan_digi_CFGs()  # digi entries of deleted stations (field bug, CONFIG-15)
        """ Port CFGs """
        self._load_PORT_CFG_fm_file()   # Port Configs
        self._update_old_PORT_CFGs()
        """ MCast CFGs"""
        self._update_old_MCast_ch_cfgs()
        self._update_old_PIPE_CFGs()    # new pipe fields get their defaults (PIPE S8)
        self._note_pipe_paths_at_start()    # CORE-264: only these paths count as old settings
        """
        print('---------- PIPE CFG -------------')
        for call, cfg in self._config['pipe_cfgs'].items():
            print(f'>> {call}')
            print(f'{cfg}')
            print('------------------------')
        """

        if runtime_moved:
            # the moved keys leave the file now, not only at the first autosave (else every
            # start until then would move and back up again)
            self.save_MAIN_CFG_to_file()
        logger.debug(f"Main CFG: sections {_cfg_sizes(self._config)}")
        logger.info(f"Main CFG: Init complete, {len(self._config)} sections, "
                    f"{len(self._config.get('stat_cfgs', {}))} stations, {len(self._config.get('port_cfgs', {}))} ports")

        ### DEV ################################################
        # self._config['1wire_cfg'] = getNew_1wire_cfg()
        # print(getNew_BBS_cfg())


    ####################
    # Init Stuff
    def _set_all_default_CFGs(self):
        for cfg_key in self._default_cfg_tab.keys():
            if cfg_key not in list(self._config.keys()):
                self._config[cfg_key] = self.get_default_CFG_by_key(cfg_key)

    def _clean_old_CFGs(self):
        # only keys of old versions; unknown keys (e.g. of a newer PoPT) are kept
        for cfg_key in OBSOLETE_KEYS:
            self._config.pop(cfg_key, None)

    def _replace_wrong_type_CFGs(self):
        """ A section whose factory value is a dict or a list but whose stored value is of another type (broken
        file, foreign tool) gets the factory value, with a WARNING: merge_defaults keeps a value of the wrong type
        when the factory value is empty ({} / []), and code using the section would fail later. """
        for cfg_key in list(self._default_cfg_tab):
            if cfg_key not in self._config:
                continue
            default = self.get_default_CFG_by_key(cfg_key)
            if isinstance(default, dict):
                ok = isinstance(self._config[cfg_key], dict)
            elif isinstance(default, list):
                ok = isinstance(self._config[cfg_key], (list, tuple))
            else:
                continue
            if not ok:
                logger.warning('Main CFG: section {} has the wrong type ({}), factory value used'.format(
                    cfg_key, type(self._config[cfg_key]).__name__))
                self._config[cfg_key] = default

    def _update_BBS_partner_CFGs(self):
        """ Forward partners (bbs_main.fwd_bbs_cfg {call: record}) get the keys of newer PoPT versions with
        their factory values (merge_defaults fills only the top level of bbs_main); values of a wrong type as
        for stations and ports; an entry that is no record is left out with a WARNING. Keys that are not in
        the factory record (runtime flags of the BBS) stay. """
        partners = self._config.get('bbs_main', {}).get('fwd_bbs_cfg')
        if not isinstance(partners, dict):
            if partners is not None:
                logger.warning('BBS CFG: forward partners have the wrong type ({}), none kept'.format(
                    type(partners).__name__))
            self._config['bbs_main']['fwd_bbs_cfg'] = {}
            return
        for call, entry in list(partners.items()):
            if not isinstance(entry, dict):
                logger.warning('BBS CFG: forward partner {} is no record ({!r}), left out'.format(call, entry))
                cfg_notices.add('cfg_note_left_out', 'BBS {}'.format(call))                         # L3
                del partners[call]
                continue
            merged = dict(entry)
            merged.update(_typed_record(getNew_BBS_FWD_cfg(), entry, 'BBS CFG partner {}'.format(call)))
            partners[call] = merged

    def _update_BBS_automail_CFGs(self):
        """ Auto-mail tasks (bbs_main.auto_mail_tasks) as plain data: older versions stored msg_conf.header = b'',
        which the facade refuses - every save of the BBS settings failed (KOORDINATION, live log 2.127.88). Bytes
        become text (errors='replace'), the header is not kept (built when the mail is sent). """
        from bbs.bbs_constant import automail_tasks
        bbs_cfg = self._config.get('bbs_main')
        if not isinstance(bbs_cfg, dict):
            return
        tasks, changed = automail_tasks(bbs_cfg.get('auto_mail_tasks'))
        if changed:
            bbs_cfg['auto_mail_tasks'] = tasks
            logger.info('BBS CFG: auto-mail tasks stored as plain data (bytes / header of an older version)')

    def _update_old_CFGs(self):
        # TODO Clean Configs aprs-cfg etc.
        self._replace_wrong_type_CFGs()
        for cfg_key, cfg in self._config.items():
            if cfg_key not in ['gui_channel_vars', 'routing', 'security']:
                self._config[cfg_key] = merge_defaults(self.get_default_CFG_by_key(cfg_key), cfg)
        self._update_BBS_partner_CFGs()
        self._update_BBS_automail_CFGs()
        self._normalize_routing_cfg()
        self._config['security'] = normalize_security_cfg(self._config.get('security', {}))
        self._config['log_cfg'] = apply_logging_cfg(self._config.get('log_cfg', {}))
        if self._config['security'].get('cli_rights', 0) < 1:
            # once: SEC (security system) for the 'basic' level after the SYS login
            # ('extended' and 'admin' have 'all' there); it shows IPs of other users
            self.merge_into_right_level_tab('basic', 'with_login', SECURITY_CLI_CMDS)
            self._config['security']['cli_rights'] = 1
        self._migrate_cli_rights()

    def _migrate_cli_rights(self):
        """ New CLI commands for the stored levels 'basic' and 'extended' (DEV-CLI CLI-29).
        cli.cli_const.CLI_RIGHTS_MIGRATION = ((version, 'no_login'|'with_login', [CMD, ...][, (level, ...)]), ...),
        append-only. The optional 4th element names the levels (default basic and extended; T1, CLI>CONFIG-13:
        ('guest',)); a level missing in the stored table is not created. Each version is applied once (key 'cli_rights'): only missing commands are
        added, so a command the sysop removed later stays removed. The routing and security
        migrations above stay as they are.
        R83-2 D2: a list with 'all' gets nothing (it has everything already: 'all' after the login, the 'basic'
        list without). The versions in CLI_RIGHTS_NOTICE tell the sysop what was added (log + cfg notice). """
        from cli import cli_const
        table = getattr(cli_const, 'CLI_RIGHTS_MIGRATION', ())
        try:
            done = int(self._config.get('cli_rights', 0) or 0)
        except (TypeError, ValueError):
            done = 0
        for entry in sorted(table, key=lambda e: e[0]):
            version, key, cmds = entry[:3]
            if version <= done:
                continue
            levels = entry[3] if len(entry) > 3 else ('basic', 'extended')
            if (key not in ('no_login', 'with_login') or isinstance(cmds, str) or isinstance(levels, str)
                    or not levels or not all(isinstance(level, str) for level in levels)):
                logger.warning(f"Main CFG: CLI rights v{version}: invalid entry {entry!r} - skipped")
                done = version
                continue
            cmds = [str(cmd) for cmd in cmds]
            levels = [level for level in levels if level in ('basic', 'extended') or level in self.right_level_tab]
            levels = [level for level in levels if not self._level_has_all(level, key)]
            for level in levels:
                added = self._missing_in_level(level, key, cmds)
                self.merge_into_right_level_tab(level, key, cmds)
                if added and version in getattr(cli_const, 'CLI_RIGHTS_NOTICE', ()):
                    logger.warning(f"Main CFG: rights v{version}: level '{level}' had a list of its own without "
                                   f"{', '.join(added)} (made later) - added ({key})")
                    cfg_notices.add('cfg_note_rights_added', level, ', '.join(added))
            logger.info(f"Main CFG: CLI rights v{version}: {', '.join(cmds)} added to the levels "
                        f"{', '.join(levels) or '(none stored)'} ({key})")
            done = version
        self._config['cli_rights'] = done

    def _level_has_all(self, level: str, key: str) -> bool:
        """ R83-2 D2: the stored list of the level holds 'all' (then nothing is added to it) """
        rights = self.right_level_tab.get(level)
        items = rights.get(key) if isinstance(rights, dict) else None
        return isinstance(items, list) and 'all' in items

    def _missing_in_level(self, level: str, key: str, items) -> list:
        """ the items the stored list of the level does not hold yet (a missing list: all of them) """
        rights = self.right_level_tab.get(level)
        have = rights.get(key) if isinstance(rights, dict) else None
        have = have if isinstance(have, list) else []
        return [item for item in items if item not in have]

    def _normalize_routing_cfg(self):
        """ Routing config schema v2 (incl. migration of the old WIP 'netrom' block) """
        self._config['routing'] = normalize_routing_cfg(self._config.get('routing', {}))
        if self._config['routing'].get('cli_rights', 0) < 1:
            # once: new routing commands of the NODE CLI for the levels that have all CLI commands
            from cli.cli_const import CLI_ROUTING_CMDS
            for level in ('basic', 'extended'):
                self.merge_into_right_level_tab(level, 'no_login', CLI_ROUTING_CMDS)
            self._config['routing']['cli_rights'] = 1
        if self._config['routing'].get('cli_rights', 0) < 2:
            # once: IP commands (IPROUTE, ARP, IPADDR, PING, KERNELIF, IPSTAT)
            from cli.cli_const import CLI_IP_CMDS
            for level in ('basic', 'extended'):
                self.merge_into_right_level_tab(level, 'no_login', CLI_IP_CMDS)
            self._config['routing']['cli_rights'] = 2

    def get_routing_cfg(self) -> dict:
        return copy.deepcopy(self._config.get('routing', {}))

    @_locked
    def set_routing_cfg(self, routing: dict):
        old_rights = int(self._config.get('routing', {}).get('cli_rights', 0) or 0)
        self._config['routing'] = normalize_routing_cfg(copy.deepcopy(routing))
        self._config['routing']['cli_rights'] = max(old_rights, self._config['routing'].get('cli_rights', 0))

    def get_security_cfg(self) -> dict:
        return copy.deepcopy(self._config.get('security', {}))

    @_locked
    def set_security_cfg(self, security: dict):
        old_rights = int(self._config.get('security', {}).get('cli_rights', 0) or 0)
        self._config['security'] = normalize_security_cfg(copy.deepcopy(security))
        self._config['security']['cli_rights'] = max(old_rights, self._config['security']['cli_rights'])

    def get_logging_cfg(self) -> dict:
        return copy.deepcopy(self._config.get('log_cfg', {}))

    @_locked
    def set_logging_cfg(self, log_cfg: dict):
        self._config['log_cfg'] = apply_logging_cfg(copy.deepcopy(log_cfg))

    def get_unit_cfg(self) -> dict:
        return normalize_unit_cfg(self._config.get('unit_cfg', {}))

    @_locked
    def set_unit_cfg(self, unit_cfg: dict):
        self._config['unit_cfg'] = normalize_unit_cfg(unit_cfg)

    # Converse (DEV-Converse; cfg/converse_cfg.py)
    def get_converse_cfg(self) -> dict:
        """ {'rate_lines': int, 'rate_window': int, ...}, a normalized copy """
        return normalize_converse_cfg(self._config.get('converse', {}))

    @_locked
    def set_converse_cfg(self, converse_cfg: dict):
        """ Normalized and stored; call request_save() afterwards to have it on disk soon. """
        self._config['converse'] = normalize_converse_cfg(converse_cfg)

    # DX mode settings (PRIO 53, DEV-Core core/dx_mode.py; cfg/dx_mode_cfg.py). Local only.
    def get_dx_mode_cfg(self) -> dict:
        """ Normalized copy: known keys only, wrong types give the default, numbers clamped """
        return normalize_dx_mode_cfg(self._config.get('dx_mode_cfg', {}))

    @_locked
    def set_dx_mode_cfg(self, dx_cfg: dict):
        self._config['dx_mode_cfg'] = normalize_dx_mode_cfg(dx_cfg)

    # Own automation rules (DEV-Plan-Automation, automation/rules_store.py). Local only.
    def get_automation_rules_cfg(self) -> dict:
        """ Copy with the loadable rules only (version and schema checked) """
        return normalize_automation_rules_cfg(self._config.get('automation_rules_cfg', {}))

    @_locked
    def set_automation_rules_cfg(self, rules_cfg: dict):
        """ Rules that do not pass the checks are not stored; then AutomationManager.reload_rules() """
        self._config['automation_rules_cfg'] = normalize_automation_rules_cfg(rules_cfg)

    # Planner settings (PRIO 69, DEV-Scheduler schedule/planner.py; cfg/planner_cfg.py)
    def get_planner_cfg(self) -> dict:
        """ Normalized copy: known keys only, wrong types give the default, numbers clamped """
        return normalize_planner_cfg(self._config.get('planner_cfg', {}))

    @_locked
    def set_planner_cfg(self, planner_cfg: dict):
        self._config['planner_cfg'] = normalize_planner_cfg(planner_cfg)

    # Network inventory switches (PRIO 63 B2, DEV-UserDB; cfg/net_inventory_cfg.py)
    def get_net_inventory_cfg(self) -> dict:
        """ Normalized copy: known keys only, wrong types give the default, numbers clamped """
        return normalize_net_inventory_cfg(self._config.get('net_inventory', {}))

    @_locked
    def set_net_inventory_cfg(self, inventory_cfg: dict):
        self._config['net_inventory'] = normalize_net_inventory_cfg(inventory_cfg)

    # Guestbook of the node CLI (DEV-CLI; cfg/guestbook_cfg.py)
    def get_guestbook_cfg(self) -> dict:
        """ {'on': bool, 'flood_interval_min': int, 'flood_per_day': int, 'keep': int}, a normalized copy """
        return normalize_guestbook_cfg(self._config.get('guestbook', {}))

    @_locked
    def set_guestbook_cfg(self, guestbook_cfg: dict):
        """ Normalized and stored; call request_save() afterwards to have it on disk soon. """
        self._config['guestbook'] = normalize_guestbook_cfg(guestbook_cfg)

    # Printer output (DEV-TNC; cfg/printer_cfg.py). Local only (LOCAL_ONLY_SECTIONS), never set remotely.
    def get_printer_cfg(self) -> dict:
        """ target, form and echo printing settings, a normalized copy """
        return normalize_printer_cfg(self._config.get('printer_cfg', {}))

    @_locked
    def set_printer_cfg(self, printer_cfg: dict):
        """ Normalized and stored; call request_save() afterwards to have it on disk soon. """
        self._config['printer_cfg'] = normalize_printer_cfg(printer_cfg)

    # Managed external programs (DEV-Direwolf; cfg/ext_process_cfg.py). Local only, never set remotely.
    def get_ext_process_cfg(self) -> list:
        """ [{'name', 'profile', 'exe', 'conf', ...}], a normalized copy """
        return normalize_ext_process_cfg(self._config.get('ext_process', []))

    @_locked
    def set_ext_process_cfg(self, ext_process_cfg: list):
        """ Normalized and stored; call request_save() afterwards to have it on disk soon. False (nothing stored):
        an old audio value the R77 check refuses that is not the stored one (refused_adevice, SECURITY>DIREWOLF-31:
        never replaced silently) - cfg.set reports it as invalid """
        new = normalize_ext_process_cfg(ext_process_cfg)
        refused = refused_adevice(new, normalize_ext_process_cfg(self._config.get('ext_process', [])))
        if refused:
            log_throttled(logger, logging.WARNING, 'ext_process_adevice_refused',
                          f"Config: ext_process not stored - audio device of {len(refused)} instance(s) does not "
                          f"pass the check (letters, digits, : , . _ - = per device); the stored values stay")
            return False
        self._config['ext_process'] = new

    # TX lock between Dire Wolf ports (DEV-Direwolf, R83 N2; cfg/txlock_cfg.py). Set by ext.txlock_set (admin)
    def get_txlock_cfg(self) -> dict:
        """ {'rules': [...]}, a normalized copy; factory: no rule (the lock is off) """
        return normalize_txlock_cfg(self._config.get('txlock_cfg', {}))

    @_locked
    def set_txlock_cfg(self, txlock_cfg: dict):
        """ Normalized and stored; call request_save() afterwards to have it on disk soon. """
        self._config['txlock_cfg'] = normalize_txlock_cfg(txlock_cfg)

    # File transfer (DEV-FileTransfer; cfg/ft_cfg.py)
    def get_ft_cfg(self) -> dict:
        """ {'rx_policy': 'ask', 'rx_max_size_kb': 1024, ...}, a normalized copy """
        return normalize_ft_cfg(self._config.get('ft_cfg', {}))

    @_locked
    def set_ft_cfg(self, ft_cfg: dict):
        """ Normalized and stored; call request_save() afterwards to have it on disk soon. A target folder the
            folder rule refuses (cfg/dir_rule: inside the PoPT folder or data/) keeps the stored one """
        self._config['ft_cfg'], refused = _dir_kept('ft_cfg', self._config.get('ft_cfg'), normalize_ft_cfg(ft_cfg))
        if refused:
            log_throttled(logger, logging.WARNING, 'dir_kept_ft',
                          f'Config: ft_cfg.{refused} - the stored folder stays')

    # Database (PLAN_DATEN S1, cfg/db_cfg.py)
    def get_db_cfg(self) -> dict:
        """ {'backend', 'host', 'port', 'name', 'user', 'password'}, a normalized copy.
        Contains the password: log only db_cfg_for_log(). Read once at start (DEV-DB B14). """
        return normalize_db_cfg(self._config.get('db_cfg', {}))

    @_locked
    def set_db_cfg(self, db_cfg: dict):
        """ Normalized and stored; takes effect after a restart of PoPT. """
        self._config['db_cfg'] = normalize_db_cfg(db_cfg)

    def get_db_maint_cfg(self) -> dict:
        """ Nightly DB job (core/db_nightjob.py), a normalized copy """
        return normalize_db_maint_cfg(self._config.get('db_maint_cfg', {}))

    @_locked
    def set_db_maint_cfg(self, maint_cfg: dict):
        """ Normalized and stored; a backup folder the folder rule refuses (cfg/dir_rule) keeps the stored one """
        self._config['db_maint_cfg'], refused = _dir_kept('db_maint_cfg', self._config.get('db_maint_cfg'),
                                                          normalize_db_maint_cfg(maint_cfg))
        if refused:
            log_throttled(logger, logging.WARNING, 'dir_kept_db',
                          f'Config: db_maint_cfg.{refused} - the stored folder stays')

    # Web interface (cfg/web_cfg.py, PLAN_WEB §3.9)
    def get_web_cfg(self) -> dict:
        """ {'bbs': {...}, 'sys': {...}}, a normalized copy """
        return normalize_web_cfg(self._config.get('web', {}))

    @_locked
    def set_web_cfg(self, web_cfg: dict):
        """ Normalized and stored. Local settings only: the remote admin never calls this. """
        self._config['web'] = normalize_web_cfg(web_cfg)

    @_locked
    def set_web_listener(self, area: str, enabled=None, port=None) -> bool:
        """ H1 (console --web sys|bbs on|off [--web-port N], CORE>CONFIG-22): switch a web area and/or set its
        port; None leaves a value. False (nothing changed) for an unknown area, enabled not bool or a port outside
        web_cfg.RANGES. Local only, like set_web_cfg; host, TLS and allow_plain are not touched. """
        if area not in WEB_AREAS:
            return False
        if enabled is not None and not isinstance(enabled, bool):
            return False
        low, high = WEB_RANGES['port']
        if port is not None and (isinstance(port, bool) or not isinstance(port, int) or not low <= port <= high):
            return False
        web = self.get_web_cfg()
        if enabled is not None:
            web[area]['enabled'] = enabled
        if port is not None:
            web[area]['port'] = port
        self.set_web_cfg(web)
        return True

    # Notifications (cfg/notify_cfg.py, Headless S2, H11)
    def get_notify_cfg(self) -> dict:
        """ A normalized copy """
        return normalize_notify_cfg(self._config.get('notify', {}))

    @_locked
    def set_notify_cfg(self, notify_cfg: dict):
        self._config['notify'] = normalize_notify_cfg(notify_cfg)

    # MQTT / Home Assistant (cfg/mqtt_cfg.py, PRIO 107)
    def get_mqtt_cfg(self) -> dict:
        """ a normalized copy; the password is in it - never log the result (mqtt_cfg.public_view) """
        return normalize_mqtt_cfg(self._config.get('mqtt_cfg', {}))

    @_locked
    def set_mqtt_cfg(self, mqtt_cfg: dict):
        self._config['mqtt_cfg'] = normalize_mqtt_cfg(mqtt_cfg)

    # timed plot export (cfg/plot_export_cfg.py, PRIO 184 rest e): scheduler tasks of the type PLOT
    def get_plot_export_cfg(self) -> dict:
        return normalize_plot_export_cfg(self._config.get('plot_export_cfg', {}))

    @_locked
    def set_plot_export_cfg(self, plot_export_cfg: dict):
        self._config['plot_export_cfg'] = normalize_plot_export_cfg(plot_export_cfg)

    # CLI command aliases (DEV-CLI CLI-22; normalized by cli/cli_alias.py)
    def get_cli_alias_cfg(self) -> dict:
        """ {CLI type: {ALIAS: command line}}, a normalized copy """
        return _normalize_alias_cfg(self._config.get('cli_alias', {}))

    @_locked
    def set_cli_alias_cfg(self, alias_cfg: dict):
        """ Normalized and stored; call request_save() afterwards to have it on disk soon. """
        self._config['cli_alias'] = _normalize_alias_cfg(alias_cfg)

    def get_rx_echo_links(self) -> list:
        """ [(src port, dst port, calls tuple)], normalized (cfg/rx_echo_cfg.py) """
        return links_from_cfg(self._config.get('rx_echo_cfg', {}))

    @_locked
    def set_rx_echo_links(self, links: list):
        self._config['rx_echo_cfg'] = cfg_from_links(links)

    @_locked
    def set_rx_echo_cfg(self, rx_echo_cfg: dict):
        self._config['rx_echo_cfg'] = normalize_rx_echo_cfg(rx_echo_cfg)

    ####################
    # File Fnc
    def _load_CFG_fm_file(self):
        logger.info(f'Main CFG: Load from {CFG_MAIN_data_file}')
        # print(f'Main CFG: Load from {self._config_filename}')
        config: dict = load_fm_pickle_file(CFG_MAIN_data_file)
        if config and not isinstance(config, dict):
            # a pickle of another kind (foreign tool, wrong file): keep a copy, go on with the factory values
            bad_copy = keep_bad_copy(CFG_data_path + CFG_MAIN_data_file)
            logger.error('Main CFG: {} holds no config ({}), PoPT goes on with the factory values; copy: {}'.format(
                CFG_data_path + CFG_MAIN_data_file, type(config).__name__, bad_copy))
            cfg_notices.add('cfg_note_unreadable', CFG_data_path + CFG_MAIN_data_file, bad_copy)     # L3
            config = None
        if config:
            self._config = dict(config)
        else:
            if os.path.exists(CFG_data_path + CFG_MAIN_data_file):
                # empty or unreadable (reported by load_fm_pickle_file) or of another kind
                logger.warning('Main CFG: {} holds no config, factory values used'.format(
                    CFG_data_path + CFG_MAIN_data_file))
            else:
                # the expected first start (LOGS>CONFIG-11)
                logger.info('Main CFG: no main config yet, defaults created (first start)')
            self._set_all_default_CFGs()
            if not os.path.exists(CFG_data_path + CFG_MAIN_data_file):
                self._factory_new_install()
        """
        logger.debug('-----------------------------')
        for cfg_name, cfg in self._config.get('bbs_main', {}).items():
            logger.debug(f"bbs_main:{cfg_name}> {cfg}")
        # self._config.read(self._config_filename)
        logger.debug('-----------------------------')
        """

    def _factory_new_install(self):
        """ K1 (bbs_forward.md 3.23): only a new installation gets the factory value of the new BBS keys written
            (PRIO 163: the bulletin themes); a kept or unreadable config keeps their old value """
        try:
            from bbs.bbs_cfg_compat import factory_new_install
            bbs_cfg = self._config.get('bbs_main')
            if isinstance(bbs_cfg, dict):
                factory_new_install(bbs_cfg)
        except Exception as ex:     # a new install starts without them then (as a kept box): never stop the start
            logger.error(f'Main CFG: factory BBS keys not written: {ex!r}')

    def _copy_on_version_change(self):
        """ Another PoPT version wrote the main config (VERSION_KEY; missing = before R43, or an older PoPT that
        dropped it): copy the file to popt_cfg.popt.bak-<that version> before the first save of this version,
        keep the newest VERSION_COPIES copies. Only a copy: going back to an older PoPT means putting it back by
        hand (an older PoPT drops the settings it does not know when it saves). """
        old = self._config.get(VERSION_KEY) if self._config else None
        path = CFG_data_path + CFG_MAIN_data_file
        if self._config and old != VER and os.path.isfile(path):
            name = re.sub(r'[^A-Za-z0-9._-]', '_', str(old))[:40] if old else 'old'
            copy_path = f'{path}{VERSION_COPY_TAG}{name}'
            try:
                shutil.copy2(path, copy_path)       # keeps mode 600 (secrets in the file)
                logger.info(f'Main CFG: written by PoPT {old or "(older)"}, now {VER}: copy {copy_path}')
                copies = sorted((p for p in glob.glob(glob.escape(path + VERSION_COPY_TAG) + '*') if os.path.isfile(p)),
                                key=os.path.getmtime, reverse=True)
                for extra in copies[VERSION_COPIES:]:
                    os.remove(extra)
            except OSError as ex:
                logger.warning(f'Main CFG: copy of {path} before the version change not made: {ex!r}')
        self._config[VERSION_KEY] = VER

    def dump_main_bytes(self) -> bytes:
        """ Main config as the bytes of its file (pickle protocol 2), taken under the lock, so it
        is consistent while other threads change the config. Fast; the slow writing can be done
        by any thread (cfg/cfg_writer.py). Stat/Port CFG are not part of it (own files). """
        return self._dump_snapshot()[1]

    def _dump_snapshot(self):
        """ (number, bytes) of a new snapshot; a higher number is a newer state """
        with self._cfg_lock:
            # The copy keeps self._config unchanged, so other threads never see empty
            # station/port configs.
            data = dict(self._config)
            data['stat_cfgs'] = {}
            data['port_cfgs'] = {}
            logger.debug(f"Main CFG: save sections {_cfg_sizes(data)}")
            raw = pickle.dumps(data, 2)
            self._dump_gen += 1
            return self._dump_gen, raw

    def _write_snapshot(self, gen: int, raw: bytes) -> bool:
        """ Write a snapshot of _dump_snapshot() atomically. An older snapshot never replaces a
        newer one in the file (two threads saving at once). Returns True if written. """
        with self._save_lock:
            if self._saves_discarded:
                return False
            if gen < self._saved_gen:
                logger.debug(f"Main CFG: older state #{gen} not saved, #{self._saved_gen} is in the file")
                return False
            path = CFG_data_path + CFG_MAIN_data_file
            digest = hashlib.sha256(raw).digest()
            if digest == self._saved_digest and os.path.isfile(path):
                # PRIO 164 S4 (M5): the same bytes are in the file already - no rewrite, no fsync
                self._saved_gen = gen
                self._count_unchanged()
                return True
            write_file_atomic(path, lambda file: file.write(raw), mode=CFG_SECRET_MODE)
            self._saved_gen = gen
            self._saved_digest = digest
            return True

    def saves_unchanged(self) -> int:
        """ KOORDINATION>CORE-249: how many saves of the main config were left out because the file holds these
        bytes already (S4). A console tool's FileWatch counts such a save as done, not as 'not written' """
        with self._unchanged_lock:
            return self._saves_unchanged

    def _count_unchanged(self):
        with self._unchanged_lock:      # innermost lock, never held while taking another
            self._saves_unchanged += 1

    def save_MAIN_CFG_to_file(self):
        # Routing changes are saved from a helper thread (core/routing/config_saver.py).
        t_start = time.monotonic()
        try:
            snapshot = self._dump_snapshot()
        except (EOFError, TypeError) as e:
            # same handling and line as the former save_to_pickle_file(): old file kept
            logger.error(f"save_to_file Error: {CFG_MAIN_data_file}: {e!r} - old file kept")
            return
        if not self._write_snapshot(*snapshot):
            return
        logger.info(f'Main CFG: Config saved to {CFG_MAIN_data_file} ({round((time.monotonic() - t_start) * 1000)} ms)')

    # ------------------------------------------------------------------
    # Runtime data files (Autosave V2 S1, cfg/runtime_store.py)
    def _init_runtime_files(self, specs=None):
        """ Load the runtime files of RUNTIME_FILES; move their keys out of an old main config.
        If a runtime file cannot be written, its keys stay in the main config (next start again). """
        moved = 0
        for name, spec in (RUNTIME_FILES if specs is None else specs).items():
            store = RuntimeFile(name, spec.filename, spec.factory)
            store.load()
            self._runtime[name] = store
            try:
                moved += move_keys(self._config, store, spec.keys, backup=self.backup_before_move)
            except Exception as ex:
                logger.error(f'Main CFG: runtime data {name} not moved to {spec.filename}: {ex!r} '
                             f'- stays in {CFG_MAIN_data_file}', exc_info=True)
        return moved

    def backup_before_move(self) -> str:
        """ Copy of the config files before runtime data leaves popt_cfg.popt (Autosave V2): the
        runtime files of RUNTIME_FILES here, the connection history before its import into the SQL
        database (ax25Statistics, S3). One backup per start, taken by the first caller; later calls
        return its directory. Raises OSError if the copy fails: the caller keeps the data where it is. """
        with self._cfg_lock:
            if not self._move_backup:
                self._move_backup = make_backup(tag='runtime')
                logger.info(f'Main CFG: runtime data leaves {CFG_MAIN_data_file}, '
                            f'backup of the config files: {self._move_backup}')
            return self._move_backup

    def runtime_file(self, name: str) -> RuntimeFile:
        """ Runtime data file of RUNTIME_FILES (KeyError if unknown). Access: see cfg/runtime_store.py """
        return self._runtime[name]

    def _request_runtime_saves(self, writer):
        for store in list(self._runtime.values()):
            try:
                store.request_save(writer)
            except Exception as ex:
                logger.error(f'Runtime data {store.name}: save not requested: {ex!r}', exc_info=True)

    def _save_runtime_now(self) -> bool:
        if self._saves_discarded:
            return False
        ok = True
        for store in list(self._runtime.values()):
            try:
                store.save_now()
            except Exception as ex:
                ok = False
                logger.error(f'Runtime data {store.name}: {store.filename} not written: {ex!r} '
                             f'- old file kept', exc_info=True)
        return ok

    # ------------------------------------------------------------------
    # Background saving (K2, DEV-Config; writer: cfg/cfg_writer.py, Cleanup AP-12a)
    def request_save(self) -> bool:
        """ Save the main config soon, without blocking: the snapshot is taken here (under the
        config lock, fast), the file is written by the writer thread. Any thread may call it.
        After close_saves() it saves synchronously. Returns False if no snapshot was possible. """
        if self._writer_closed:
            self.save_MAIN_CFG_to_file()
            self._save_runtime_now()
            if self._port_files_due() is not None:
                self.save_PORT_CFG_to_file()
            return True
        try:
            gen, raw = self._dump_snapshot()
        except (EOFError, TypeError, pickle.PicklingError) as e:
            logger.error(f"save_to_file Error: {CFG_MAIN_data_file}: {e!r} - old file kept")
            return False
        digest = hashlib.sha256(raw).digest()
        with self._bg_lock:
            if self._writer_closed:
                writer = None
            elif gen < self._bg_gen:
                return True                 # a newer snapshot is already with the writer
            elif (digest == self._saved_digest == self._bg_digest
                  and os.path.isfile(CFG_data_path + CFG_MAIN_data_file)):
                # PRIO 164 S4 (M5): these bytes are in the file and nothing else waits - no rewrite, no fsync
                writer = self._writer
                self._count_unchanged()
            else:
                self._bg_gen = gen
                self._bg_digest = digest
                if self._writer is None:
                    self._writer = BackgroundFileWriter('CFG-Writer', write_fn=self._write_from_writer)
                self._writer.submit(CFG_data_path + CFG_MAIN_data_file, raw, priority=True)
                writer = self._writer
        if writer is not None:
            self._request_runtime_saves(writer)     # only changed files, after the main config
            self._request_port_saves(writer)
            return True
        # closed between the checks: write it here
        self._write_snapshot(gen, raw)
        self._save_runtime_now()
        return True

    def _write_from_writer(self, path: str, write):
        """ write_fn of the writer thread. The writer keeps only the newest bytes, so they belong
        to the newest submitted snapshot (or an older one that is replaced right after). An older
        state never replaces a newer, synchronously saved one (_saved_gen). """
        if self._saves_discarded:
            return
        if path != CFG_data_path + CFG_MAIN_data_file:
            # runtime data file (Autosave V2): bytes made by the producer in this thread just before
            # (S0); an older state never replaces a newer synchronous save (G1, review R17)
            for store in list(self._runtime.values()):
                if store.path == path:
                    store.write_file(lambda: write_file_atomic(path, write, mode=CFG_SECRET_MODE), store.take_thread_gen())
                    return
            write_file_atomic(path, write, mode=CFG_SECRET_MODE)
            return
        t_start = time.monotonic()
        with self._save_lock:
            with self._bg_lock:
                gen, digest = self._bg_gen, self._bg_digest
            if gen < self._saved_gen:
                logger.debug(f"Main CFG: older state #{gen} not saved, #{self._saved_gen} is in the file")
                return
            write_file_atomic(path, write, mode=CFG_SECRET_MODE)
            self._saved_gen = gen
            self._saved_digest = digest
        logger.info(f'Main CFG: Config saved to {CFG_MAIN_data_file} in the background '
                    f'({round((time.monotonic() - t_start) * 1000)} ms)')

    def discard_saves(self, timeout: float = 5.0) -> list:
        """ At a shutdown without a usable data folder (gone or replaced since the start, CORE>CONFIG-25): drop the
        pending saves, end the writer thread and write nothing any more, so no half new data folder appears.
        A write running right now ends first (at most timeout). Returns the dropped paths. """
        with self._bg_lock:
            self._writer_closed = True
            self._saves_discarded = True        # no _save_lock: a write hanging on a lost disk must not block here
            writer = self._writer
        dropped = writer.discard(timeout) if writer is not None else []
        logger.warning(f'Main CFG: saves discarded, nothing written ({len(dropped)} pending)')
        return dropped

    def flush_saves(self, timeout: float = 5.0) -> bool:
        """ Wait until requested saves are written. True if nothing is left. """
        writer = self._writer
        return True if writer is None else writer.flush(timeout)

    def close_saves(self, timeout: float = 10.0) -> bool:
        """ At shutdown: write what is pending, end the writer thread. If the writer did not
        finish in time or a write failed, the main config is saved once synchronously. Later
        request_save() calls save synchronously. True if the file is up to date. """
        with self._bg_lock:
            self._writer_closed = True
            writer = self._writer
        if writer is None:
            return self._save_runtime_now()
        done = writer.stop(timeout)
        still = writer.write_failed_now() if done else ['timeout']
        runtime_ok = self._save_runtime_now()       # changed after the last request, or no S0 writer
        if not still:
            return runtime_ok
        logger.warning(f'Main CFG: background save not finished ({", ".join(still)}) - saving now')
        self.save_MAIN_CFG_to_file()
        return False

    """
    # PIPE
    @staticmethod
    def _load_PIPE_CFG_fm_file():
        # self._config['pipe_cfgs'] = get_all_pipe_cfg()
        # print('-------------------------------')
        # print(get_all_pipe_cfg())
        # print(self._config['pipe_cfgs'])
        return get_all_pipe_cfg()   # Get CFGs fm Station CFG
    """

    # STATIONs
    def _load_STAT_CFG_fm_file(self):
        self._config['stat_cfgs'] = get_all_stat_CFGs()
        # print('---------- Stat CFG--------------')
        # print(self._config['stat_cfgs'])
        stat_cfgs = self._config.get('stat_cfgs', {})
        logger.info(f"Station CFG: loaded {len(stat_cfgs)}{_key_list(stat_cfgs)}")
        # return get_all_pipe_cfg()   # Get CFGs fm Station CFG

    def _update_old_STAT_CFGs(self):
        new_stat_cfgs = {}
        for call, conf in self._config.get('stat_cfgs', {}).items():
            if not isinstance(conf, dict):
                logger.error('Station CFG {}: the file holds no station config ({}), station left out'.format(
                    call, type(conf).__name__))
                cfg_notices.add('cfg_note_left_out', 'Station {}'.format(call))                     # L3
                continue
            new_conf = _typed_record(getNew_station_cfg(), conf, 'Station CFG {}'.format(call))
            if not isinstance(conf.get('stat_parm_Call'), str) or not conf.get('stat_parm_Call'):
                new_conf['stat_parm_Call'] = call       # the folder name is the call
            for k in STAT_OPTIONAL_KEYS:        # keys without a default: kept when set (PLAN-WIZARD>CONFIG-6)
                if k in conf:
                    new_conf[k] = conf[k]
            new_stat_cfgs[call] = new_conf
        self._config['stat_cfgs'] = new_stat_cfgs

        # print('---------- Stat CFG Cleanup --------------')
        # print(self._config['stat_cfgs'])
        logger.debug(f"Station CFG: updated to current defaults{_key_list(new_stat_cfgs)}")


    def _clean_orphan_digi_CFGs(self):
        """ digi_cfg entries whose station no longer exists. They are only created for stations
        (station settings, digi tab), but stayed when the main config was not saved after a station
        was deleted (crash, kill, shutdown) or the station folder was removed by hand - and the port
        digipeated for such a call (ax25Port._rx_managed_digi). Pipe configs are not cleaned: their
        own call may be any call (pipe tool entry, connection pipes), not only a station. """
        stations = set(self._config.get('stat_cfgs', {}).keys())
        digi_cfg = self._config.get('digi_cfg', {})
        if not isinstance(digi_cfg, dict):
            return
        for call in [call for call in digi_cfg if call not in stations]:
            del digi_cfg[call]
            logger.info(f'Main CFG: removed digi config of deleted station {call}')

    ###########################################
    # PORTs
    def _load_PORT_CFG_fm_file(self):
        self._config['port_cfgs'] = load_all_port_cfg_fm_file()
        port_cfgs = self._config.get('port_cfgs', {})
        logger.info(f"Port CFG: loaded {len(port_cfgs)}{_key_list(port_cfgs)}")

    def _update_old_PORT_CFGs(self):
        new_port_cfgs = {}
        for port_id, conf in self._config.get('port_cfgs', {}).items():
            if not isinstance(conf, dict):
                logger.error('Port CFG {}: the file holds no port config ({}), port left out'.format(
                    port_id, type(conf).__name__))
                cfg_notices.add('cfg_note_left_out', 'Port {}'.format(port_id))                     # L3
                continue
            new_port_cfgs[port_id] = _typed_record(getNew_port_cfg(), conf, 'Port CFG {}'.format(port_id))
        self._config['port_cfgs'] = new_port_cfgs

        logger.debug(f"Port CFG: updated to current defaults{_key_list(new_port_cfgs)}")

    def _port_files_due(self):
        """ {port_id: pickle bytes} of the port files if port_cfgs changed since they were last written (cfg.set of
        the Fern-GUI S2 writes port_cfgs without save_PORT_CFG_to_file), else None. Taken under the config lock. """
        with self._cfg_lock:
            version = self.versions.get('port_cfgs')
            if version == self._port_files_ver:
                return None
            raw = {}
            for port_id, conf in self._config.get('port_cfgs', {}).items():
                if (isinstance(port_id, int) and 0 <= port_id < MAX_PORTS and isinstance(conf, dict)
                        and conf.get('parm_PortNr', -1) == port_id):
                    raw[port_id] = pickle.dumps(conf, 2)       # same format as save_to_pickle_file
            self._port_files_ver = version
            return raw

    def _request_port_saves(self, writer):
        """ the port files through the writer thread, only when port_cfgs changed """
        try:
            due = self._port_files_due()
        except (TypeError, pickle.PicklingError) as e:
            logger.error(f"Port CFG: not saved: {e!r} - old files kept")
            return
        for port_id, raw in (due or {}).items():
            writer.submit(CFG_data_path + f'port{port_id}.popt', raw)

    def save_PORT_CFG_to_file(self):
        with self._cfg_lock:
            self._port_files_ver = self.versions.get('port_cfgs')
        save_all_port_cfg_to_file(self._config.get('port_cfgs', {}))
        port_cfgs = self._config.get('port_cfgs', {})
        logger.info(f"Port CFG: saved {len(port_cfgs)}{_key_list(port_cfgs)}")


    ####################
    # Areas for the GUI facade (Fern-GUI S2, cfg/cfg_mirror.py; DEV-Core cfg.get/cfg.set/cfg_changed)
    def cfg_areas(self) -> tuple:
        from cfg.cfg_mirror import known_areas
        return tuple(sorted(known_areas(self)))

    def get_area(self, area: str) -> tuple:
        """ (version, copy in wire form: plain data, bytes and tuples tagged, cfg_mirror.to_wire) of one area;
        ValueError for an unknown area """
        from cfg.cfg_mirror import read_area, to_wire
        if area not in self.cfg_areas():
            raise ValueError(f"unknown config area {area!r}")
        got = read_area(area, cfg=self)
        return got['version'], to_wire(got['value'])

    def set_area(self, area: str, value, base_version: int) -> int:
        """ New version; StaleVersion (ValueError) if base_version is old, ValueError if refused. Not saved. """
        from cfg.cfg_mirror import set_area
        return set_area(self, area, value, base_version)

    def set_areas(self, items) -> dict:
        """ cfg.set_many: [{'area', 'value', 'base_version'}, ...] all or nothing -> {area: new version};
        StaleVersion (ValueError) naming every stale area, ValueError if refused. Not saved. """
        from cfg.cfg_mirror import set_areas
        return set_areas(self, items)

    def add_change_listener(self, fnc):
        """ fnc(area, version) after every change of an area (writer's thread, outside the lock, must not block) """
        self.versions.add_listener(fnc)

    def remove_change_listener(self, fnc):
        self.versions.remove_listener(fnc)

    ####################
    # Global CFG by Key
    def get_default_CFG_by_key(self, cfg_key: str):
        def_cfg = self._default_cfg_tab.get(cfg_key, None)
        if callable(def_cfg):
            return def_cfg()
        # plain defaults ({}, [], False) are shared objects: hand out a copy
        return copy.deepcopy(def_cfg)

    @_locked
    def get_CFG_by_key(self, cfg_key: str):
        if cfg_key not in self._config.keys():
            default = self.get_default_CFG_by_key(cfg_key)
            if default is None:
                return None
            self._config[cfg_key] = default
        return self._config[cfg_key]

    @_locked
    def set_CFG_by_key(self, cfg_key: str, data):
        if cfg_key == 'pipe_cfgs':      # CORE-266: --set-cfg, PRP SET_CONFIG, an import - the pipe path rule
            from core.pipe.paths import area_refusal
            reason = area_refusal(data)
            if reason:
                raise ValueError(f'pipe_cfgs not stored: {reason}')
        if cfg_key in DIR_FIELDS:       # R83: rx_dir / backup_dir never inside the PoPT folder or data/
            reason = dir_refusal(cfg_key, data, self._config.get(cfg_key))
            if reason:
                raise ValueError(f'{cfg_key} not stored: {reason}')
            dir_note_set(cfg_key, self._config.get(cfg_key), data)     # a no-op on the GUI's copy (cfg_mirror)
        self._config[cfg_key] = data

    ####################
    # 1'st Setup Wizard
    def get_first_setup(self):
        return self._config.get('first_setup', False)

    @_locked
    def set_first_setup(self, is_done: bool):
        self._config['first_setup'] = bool(is_done)

    ####################
    # MH
    def get_CFG_MH(self):
        return self._config['mh_cfg']

    @_locked
    def set_CFG_MH(self, data: dict):
        self._config['mh_cfg'] = data

    ####################
    # APRS
    def get_CFG_aprs_ais(self):
        return copy.deepcopy(self._config['aprs_ais'])

    @_locked
    def set_CFG_aprs_ais(self, data: dict):
        self._config['aprs_ais'] = copy.deepcopy(data)

    def get_CFG_mail_srv(self):
        """ normalized copy of the BBS mail servers (cfg/mail_srv_cfg.py, BBS-126) """
        return normalize_mail_srv_cfg(self._config.get('bbs_mail_servers', {}))

    @_locked
    def set_CFG_mail_srv(self, data: dict):
        self._config['bbs_mail_servers'] = normalize_mail_srv_cfg(data)

    def get_CFG_aprs_srv(self):
        """ normalized copy (cfg/aprs_srv_cfg.py, CONFIG>APRS-7) """
        return normalize_aprs_srv_cfg(self._config.get('aprs_srv', {}))

    @_locked
    def set_CFG_aprs_srv(self, data: dict):
        self._config['aprs_srv'] = normalize_aprs_srv_cfg(data)

    ####################
    # station map MAP (P159, cfg/station_info_cfg.py)
    def get_station_info_cfg(self):
        """ normalized copy: {'access': {key: {'public', 'addr'}}}; old configs: no entry, nothing public """
        return normalize_station_info_cfg(self._config.get('station_info', {}))

    @_locked
    def set_station_info_cfg(self, data: dict):
        """ normalized; every change of public/addr into the security audit, never the address (SECURITY-716) """
        old = normalize_station_info_cfg(self._config.get('station_info', {}))
        new = normalize_station_info_cfg(data)
        self._config['station_info'] = new
        _audit_station_info(old, new)

    def get_APRS_beacon_cfg(self):
        return copy.deepcopy(self._config.get('aprs_ais', getNew_APRS_ais_cfg()).get('aprs_beacons', {}))

    ####################
    # APRS - I-Gate
    def get_CFG_aprs_igate(self):
        return copy.deepcopy(self._config['aprs_igate'])

    @_locked
    def set_CFG_aprs_igate(self, data: dict):
        self._config['aprs_igate'] = copy.deepcopy(data)

    ####################
    # APRS - DIGI
    def get_CFG_aprs_digi(self):
        return copy.deepcopy(self._config['aprs_digi'])

    @_locked
    def set_CFG_aprs_digi(self, data: dict):
        self._config['aprs_digi'] = copy.deepcopy(data)
    ########################################################
    # GUI
    @_locked
    def set_guiCFG_style_name(self, style_name: str):
        self._config['gui_main_parm']['gui_parm_style_name'] = str(style_name)

    def get_guiCFG_style_name(self):
        return self._config['gui_main_parm'].get('gui_parm_style_name', 'default')

    @_locked
    def set_guiCFG_language(self, lang_index: int):
        self._config['gui_main_parm']['gui_lang'] = int(lang_index)

    def get_guiCFG_language(self):
        return int(self._config['gui_main_parm'].get('gui_lang', 1))

    def get_guiCFG_text_size(self):
        return int(self._config['gui_main_parm'].get('gui_parm_text_size', DEF_TEXTSIZE))

    def get_guiCFG_textWin_pos(self):
        return tuple(self._config['gui_main_parm'].get('gui_cfg_txtWin_pos', (0, 1, 2)))

    @_locked
    def set_guiCFG_locator(self, locator: str):
        if not locator:
            return False
        locator = locator.replace(' ', '').replace('\n', '')
        if len(locator) < 6:
            return False
        locator = locator[:6].upper() + locator[6:]
        self._config['gui_main_parm']['gui_cfg_locator'] = str(locator)
        return True

    def get_guiCFG_locator(self):
        return str(self._config['gui_main_parm'].get('gui_cfg_locator', ''))

    @_locked
    def set_guiCFG_qth(self, qth: str):
        self._config['gui_main_parm']['gui_cfg_qth'] = str(qth)

    def get_guiCFG_qth(self):
        return str(self._config['gui_main_parm'].get('gui_cfg_qth', ''))

    # GUI PARM
    def load_guiPARM_main(self):
        return dict(self._config['gui_main_parm'])

    @_locked
    def save_guiPARM_main(self, data: dict):
        self._config['gui_main_parm'] = dict(data)

    @_locked
    def set_guiPARM_main(self, data: dict):
        if not data:
            return False
        conf_data = dict(self._config.get('gui_main_parm', getNew_maniGUI_parm()))
        for conf_k in list(data.keys()):
            if conf_k in list(conf_data.keys()):
                # if type(data[conf_k]) is type(conf_k[conf_k]):
                conf_data[conf_k] = data[conf_k]
        self._config['gui_main_parm'] = conf_data
        return True

    def get_guiPARM_main_param_by_key(self, conf_key: str):
        return self._config.get('gui_main_parm', {}).get(conf_key, None)

    # Channel Vars
    def load_guiCH_VARS(self):
        return dict(self._config.get('gui_channel_vars', {}))

    @_locked
    def save_guiCH_VARS(self, data: dict):
        self._config['gui_channel_vars'] = dict(data)

    # F-Text
    def get_f_text_fm_id(self, f_id: int):
        return tuple(
            self._config.get('gui_main_parm', {})
            .get('gui_f_text_tab' , {})
            .get(f_id, (b'', 'UTF-8'))
        )

    @_locked
    def set_f_text_f_id(self, f_id: int, text_and_enc: tuple):
        if not isinstance(f_id, int) or not 1 <= f_id <= 12:
            return False
        if len(text_and_enc) != 2:
            return False
        ftext_dict = dict(self._config.get('gui_main_parm', {}).get('gui_f_text_tab' , {}))
        ftext_dict[f_id] = text_and_enc
        self._config['gui_main_parm']['gui_f_text_tab'] = ftext_dict
        return True

    # Pacman / Channel
    def get_pacman_data(self):
        return dict(self._config.get('gui_pacman', {}))

    @_locked
    def set_pacman_data(self, data: dict):
        if not data:
            return
        self._config['gui_pacman'] = copy.deepcopy(data)

    # Pacman / NetPlan
    def get_netplan_data(self):
        return dict(self._config.get('netplan', {}))

    @_locked
    def set_netplan_data(self, data: dict):
        if not data:
            return
        self._config['netplan'] = copy.deepcopy(data)

    # Live edges of the core (NETZ_LAGEBILD 4.4): runtime data, cfg/schema RUNTIME_SECTIONS
    def get_net_live_edges(self):
        return copy.deepcopy(self._config.get('net_live_edges', {}))

    @_locked
    def set_net_live_edges(self, data: dict):
        if not isinstance(data, dict) or not data:
            return
        self._config['net_live_edges'] = copy.deepcopy(data)

    """
    def get_pacman_fix(self):
        return bool(self._config['gui_main_parm'].get('gui_cfg_pacman_fix', False))
    
    def set_pacman_fix(self, value: bool):
        self._config['gui_main_parm']['gui_cfg_pacman_fix'] = bool(value)
    """

    #################################################
    # Log CFG
    """
    def get_log_CFG(self):
        return dict(self._config.get('log_cfg', getNew_Log_cfg()))

    def set_log_CFG(self, cfg: dict):
        self._config['log_cfg'] = dict(cfg)
    """
    #################################################
    # Beacon
    def get_Beacon_tasks(self):
        return list(self._config.get('beacon_tasks', []))

    @_locked
    def set_Beacon_tasks(self, data: list):
        self._config['beacon_tasks'] = list(data)

    #################################################
    # Dual Port
    def get_dualPort_CFG(self):
        return dict(self._config.get('dualPort_cfg', {}))

    @_locked
    def set_dualPort_CFG(self, cfg: dict):
        self._config['dualPort_cfg'] = dict(cfg)

    #################################################
    # Port group (before: Dual-Port)
    def get_portGroup_CFG(self):
        return copy.deepcopy(dict(self._config.get('portGroup_cfg', {})))

    @_locked
    def set_portGroup_CFG(self, cfg: dict):
        """ Also writes the old 'dualPort_cfg' from it, so an older PoPT version runs the same groups """
        from ax25.ax25_ports.port_group import dualport_cfg_from_portgroup, normalize_group_cfg
        groups = {}
        for prim, conf in dict(cfg).items():
            try:
                groups[int(prim)] = normalize_group_cfg(conf)
            except (TypeError, ValueError) as ex:
                logger.warning(f"Main CFG: port group {prim!r} skipped: {ex!r}")
        self._config['portGroup_cfg'] = groups
        self._config['dualPort_cfg'] = dualport_cfg_from_portgroup(groups)

    #################################################
    # DIGI
    def get_digi_CFG(self):
        return dict(self._config.get('digi_cfg', {}))

    def get_digi_CFG_for_Call(self, call: str):
        return dict(self._config.get('digi_cfg', {}).get(call, self.get_digi_default_CFG()))

    def get_digi_is_enabled(self, call: str):
        if not call:
            return False
        return bool(self._config.get('digi_cfg', {}).get(call, self.get_digi_default_CFG()).get('digi_enabled', False))

    @staticmethod
    def get_digi_default_CFG():
        return getNew_digi_cfg()

    @_locked
    def set_digi_CFG(self, cfg: dict):
        self._config['digi_cfg'] = dict(cfg)
        return True

    @_locked
    def set_digi_CFG_f_call(self, call: str, cfg: dict):
        if not call:
            return False
        if call == 'NOCALL':
            return False
        self._config['digi_cfg'][call] = dict(cfg)
        return True

    @_locked
    def del_digi_CFG_fm_call(self, call: str):
        if not call:
            return False
        if call not in self._config.get('digi_cfg', {}):
            return False
        del self._config['digi_cfg'][call]
        return True

    ###########################################
    # PIPE
    def get_pipe_CFG(self):
        return dict(self._config.get('pipe_cfgs', {}))

    def get_pipe_CFG_fm_UID(self, call, port_id=-1):
        cfg_keys = list(self._config.get('pipe_cfgs', {}).keys())
        lookup_k = f'{port_id}-{call}'
        if lookup_k in cfg_keys:
            return dict(self._config.get('pipe_cfgs', {}).get(lookup_k, {}))
        return {}

    def get_conn_pipe_CFG(self, call, port_id):
        """ E13.90: the connected pipe of a link to call on port port_id - the pipe of exactly this port first,
        then the one of every port (-1; what the station settings write). Before only '-1-<call>' was asked: a
        pipe stored for one port (cfg.set, import) never came, the link stayed silent. {} = none """
        try:
            port_id = int(port_id)
        except (TypeError, ValueError):
            port_id = -1
        if port_id != -1:
            cfg = self.get_pipe_CFG_fm_UID(call, port_id)
            if cfg:
                return cfg
        return self.get_pipe_CFG_fm_UID(call, -1)

    @_locked
    def del_pipe_CFG_fm_CallPort(self, call, port_id=-1):
        cfg_keys = list(self._config.get('pipe_cfgs', {}).keys())
        lookup_k = f'{port_id}-{call}'
        if lookup_k in cfg_keys:
            del self._config['pipe_cfgs'][lookup_k]
            return True
        return False

    def _note_pipe_paths_at_start(self):
        """ CORE-264 (E13.88): the TX/RX paths stored in the file at the start - the only 'old settings' outside
        data/pipe/<id>/ (core/pipe/paths.note_start, once per process). Errors: logged, no path counts as old """
        try:
            from core.pipe.paths import note_start
            note_start(self._config.get('pipe_cfgs', {}))
        except Exception as ex:     # noqa: BLE001  fail closed: a new and an old outside path are refused alike
            logger.warning(f'Main CFG: pipe paths at the start not noted ({type(ex).__name__})')

    @_locked
    def set_pipe_CFG(self, pipe_cfg):
        """ stores one pipe config; False (nothing stored) when a TX/RX path breaks the path rule (CORE-264: a new
        path outside data/pipe/<id>/, '..', a PoPT data file, a symlink out - the callers check before) """
        call = pipe_cfg.get('pipe_parm_own_call', '')
        port = pipe_cfg.get('pipe_parm_port', -1)
        if not call:
            return False
        uid = f'{port}-{call}'
        try:
            from core.pipe.paths import check_cfg
            from cfg.pipe_cfg import limit_problems
            bad = check_cfg(pipe_cfg, uid) or limit_problems(pipe_cfg)     # E13.102: the limits too
        except Exception as ex:     # noqa: BLE001  fail closed
            bad = [('', f'not checked ({type(ex).__name__})')]
        if bad:
            logger.warning(f"Main CFG: pipe {uid[:64]} not stored: {bad[0][0]} {bad[0][1]}")
            return False
        self._config['pipe_cfgs'][uid] = pipe_cfg
        return True

    @_locked
    def del_pipe_CFG(self, uid):
        # UID = f'{port}-{call}'
        if uid in self._config.get('pipe_cfgs', {}):
            del self._config['pipe_cfgs'][uid]

    @_locked
    def del_pipe_CFG_fm_call(self, call: str):
        if not call:
            return
        for k in list(self.get_pipe_CFG().keys()):
            i = len(k) - len(call)
            if call == k[i:]:
                del self._config['pipe_cfgs'][k]

    ###########################################
    # Station
    def get_stat_CFGs_by_typ(self, typ=CLI_TYP_SYSOP):
        stat_cfg = dict(self._config.get('stat_cfgs', {}))
        ret = {}
        for call, stat_cfg in stat_cfg.items():
            if stat_cfg.get('stat_parm_cli', CLI_TYP_NO_CLI) == typ:
                ret[str(call)] = dict(stat_cfg)
        return ret

    def get_stat_CFGs(self):
        return dict(self._config.get('stat_cfgs', {}))

    def get_stat_CFG_fm_call(self, call):
        if not call:
            return {}
        return dict(self._config.get('stat_cfgs', {}).get(call, {}))

    # Station text variants (PRIO 52, DEV-CLI; cfg/station_text_cfg.py), part of the station config
    def get_station_text_cfg(self, call) -> dict:
        """ Normalized copy; {} = no variants (texts exactly as before) """
        stat_cfg = self._config.get('stat_cfgs', {}).get(call, {}) if call else {}
        return normalize_station_text_cfg(stat_cfg.get(STATION_TEXT_KEY))

    def set_station_text_cfg(self, call, text_cfg: dict) -> bool:
        """ Normalized into the station config and saved with it; False if there is no such station """
        conf = self.get_stat_CFG_fm_call(call)
        if not conf:
            return False
        value = normalize_station_text_cfg(text_cfg)
        if value:
            conf[STATION_TEXT_KEY] = value
        else:
            conf.pop(STATION_TEXT_KEY, None)
        return bool(self.set_stat_CFG_fm_conf(conf))

    def get_stat_CFG_keys(self):
        return list(self._config.get('stat_cfgs', {}))

    @_locked
    def set_stat_CFG_fm_conf(self, conf: dict):
        if not conf:
            return False
        stat_call = conf.get('stat_parm_Call', '')
        if not is_safe_call_dirname(stat_call):
            return False        # the call becomes a directory name: nothing outside data/userdata/
        self._config['stat_cfgs'][stat_call] = dict(conf)
        save_station_CFG_to_file(dict(conf))
        return True

    @_locked
    def del_stat_CFG_fm_call(self, call):
        if not call:
            return False
        if call not in self._config.get('stat_cfgs', {}):
            return False
        del self._config['stat_cfgs'][call]
        self.del_pipe_CFG_fm_call(call=call)
        self.del_digi_CFG_fm_call(call=call)
        del_user_data(call=call)
        # the station folder is gone now: save at once, so the main config (digi/pipe entries)
        # cannot stay behind it (CONFIG-15)
        self.save_MAIN_CFG_to_file()
        return True

    ###########################################
    # Port
    def get_port_CFGs(self):
        return dict(self._config.get('port_cfgs', {}))

    def get_port_CFG_fm_id(self, port_id: int):
        if not _valid_port_id(port_id):
            return {}
        return dict(self._config.get('port_cfgs', {}).get(port_id, {}))

    def get_stationCalls_fm_port(self, port_id: int):
        port_cfg = self.get_port_CFG_fm_id(port_id)
        if not port_cfg:
            return []
        return list(port_cfg.get('parm_StationCalls', []))

    def get_all_stationCalls(self):
        port_cfgs = self.get_port_CFGs()
        if not port_cfgs:
            return []
        ret = []
        for port_id, port_cfg in port_cfgs.items():
            ret += list(port_cfg.get('parm_StationCalls', []))
        return ret

    @_locked
    def set_port_CFG_fm_id(self, port_id: int, port_cfg: dict):
        if not _valid_port_id(port_id):
            return False
        if not port_cfg:
            return False
        if not port_cfg.get('parm_PortTyp', ''):
            return False
        self._config['port_cfgs'][port_id] = dict(port_cfg)
        return True

    @_locked
    def add_station_call_to_port(self, port_id: int, call: str) -> bool:
        """ H5 (console --add-station ... --port, CORE>CONFIG-22): call joins parm_StationCalls of an existing
        port. False (nothing changed) if the port or the station (stat_cfgs) is missing; True if it is there now
        (also when it was already). Written with save_PORT_CFG_to_file. """
        if not _valid_port_id(port_id) or not isinstance(call, str):
            return False
        port_cfg = self._config.get('port_cfgs', {}).get(port_id)
        if not isinstance(port_cfg, dict) or call not in self._config.get('stat_cfgs', {}):
            return False
        calls = list(port_cfg.get('parm_StationCalls', []) or [])
        if call not in calls:
            calls.append(call)
            port_cfg = dict(port_cfg)
            port_cfg['parm_StationCalls'] = calls
            self._config['port_cfgs'][port_id] = port_cfg
        return True

    @_locked
    def del_port_CFG_fm_id(self, port_id: int):
        if not _valid_port_id(port_id):
            return False
        if port_id not in self._config.get('port_cfgs', {}):
            return False
        del self._config['port_cfgs'][port_id]
        if self._config.get('portGroup_cfg'):
            # the port leaves its port group (review R16 M2)
            from ax25.ax25_ports.port_group import remove_port_from_groups
            self.set_portGroup_CFG(remove_port_from_groups(self._config['portGroup_cfg'], port_id))
        return True

    ###########################################
    # MCAST
    def _update_old_PIPE_CFGs(self):
        """ Pipe entries of older versions get the fields they miss (PIPE S8, cfg/pipe_cfg.py); nothing else
        changes. pipe_be_address has no default on purpose and is not added. """
        from cfg.default_config import getNew_pipe_cfg
        from cfg.pipe_cfg import fill_pipe_cfg
        pipes = self._config.get('pipe_cfgs')
        if not isinstance(pipes, dict):
            return
        for cfg in pipes.values():
            if isinstance(cfg, dict):
                fill_pipe_cfg(cfg, getNew_pipe_cfg())

    def _update_old_MCast_ch_cfgs(self):
        logger.debug('Main CFG: update MCast channel configs')
        new_ch_cfgs = {}
        old_ch_cfgs = self._config.get('mcast_cfg', {}).get('mcast_ch_conf', {})
        for ch_id, old_cfg in old_ch_cfgs.items():
            new_cfg = getNew_mcast_channel_cfg(channel_id=ch_id)
            for cfg_name, cfg_val in new_cfg.items():
                new_cfg[cfg_name] = old_cfg.get(cfg_name, cfg_val)
            new_ch_cfgs[ch_id] = new_cfg
        if not self._config.get('mcast_cfg', {}):
            logger.warning("Main CFG: MCast config missing, using defaults")
            self._config['mcast_cfg'] = getNew_mcast_cfg()
        self._config['mcast_cfg']['mcast_ch_conf'] = new_ch_cfgs

    def get_MCast_CFG(self):
        return dict(self._config.get('mcast_cfg', getNew_mcast_cfg()))
        # return getNew_mcast_cfg()

    def get_MCast_CH_CFGs(self):
        return dict(self._config.get('mcast_cfg', {}).get('mcast_ch_conf', {}))

    def get_MCast_server_call(self):
        stat_cfgs = self.get_stat_CFGs()
        for call, stat_cfg in stat_cfgs.items():
            if stat_cfg.get('stat_parm_cli', '') == 'MCAST':
                return str(call)
        return ''

    @_locked
    def set_MCast_CFG(self, mcast_cfg: dict):
        if not mcast_cfg:
            logger.error('Main CFG: set_MCast_CFG called without config, not changed')
            return False
        self._config['mcast_cfg'] = dict(mcast_cfg)
        return True

    ###########################################
    # 1Wire
    def get_1wire_sensor_cfg(self):
        return dict(self._config.get('1wire_cfg', {}).get('sensor_cfg', {}))

    def get_1wire_loop_timer(self):
        return int(self._config.get('1wire_cfg', {}).get('loop_timer', 60))

    @_locked
    def set_1wire_sensor_cfg(self, sensor_cfg: dict):
        cfg = dict(self._config.get('1wire_cfg', getNew_1wire_cfg()))
        cfg['sensor_cfg'] = dict(sensor_cfg)
        self._config['1wire_cfg'] = dict(cfg)

    @_locked
    def set_1wire_loop_timer(self, loop_timer: int):
        loop_timer = max(30, loop_timer)
        cfg = dict(self._config.get('1wire_cfg', getNew_1wire_cfg()))
        cfg['loop_timer'] = int(loop_timer)
        self._config['1wire_cfg'] = dict(cfg)

    ###########################################
    # GPIO
    def get_gpio_cfg(self):
        """
        gpio_conf = {}
        for pin in range(10, 15):
            pin_name, pin_cfg = getNew_gpio_pin_cfg(pin)
            test_fnc_cfg: dict = getNew_gpio_fnc_cfg_dxAlarm()
            pin_cfg['function_cfg'] = test_fnc_cfg
            gpio_conf[pin_name] = pin_cfg
        for pin in range(15, 20):
            pin_name, pin_cfg = getNew_gpio_pin_cfg(pin)
            test_fnc_cfg: dict = getNew_gpio_fnc_cfg_ConnAlarm()
            pin_cfg['function_cfg'] = test_fnc_cfg
            gpio_conf[pin_name] = pin_cfg
        return dict(gpio_conf)
        """
        return copy.deepcopy(self._config.get('gpio_cfg', getNew_gpio_cfg()))

    @_locked
    def set_gpio_cfg(self, gpio_cfg: dict):
        self._config['gpio_cfg'] = copy.deepcopy(gpio_cfg)

    ###########################################
    # BBS
    def get_BBS_cfg(self):
        return copy.deepcopy(self._config.get('bbs_main', getNew_BBS_cfg()))

    def get_BBS_FWD_cfg(self, bbs_call: str):
        return copy.deepcopy(self._config
                             .get('bbs_main', getNew_BBS_cfg())
                             .get('fwd_bbs_cfg', {})
                             .get(bbs_call, {})
        )

    @_locked
    def set_BBS_cfg(self, bbs_cfg: dict):
        self._config['bbs_main'] = dict(bbs_cfg)

    def get_BBS_AutoMail_cfg(self):
        return copy.deepcopy(self._config.get('bbs_main', getNew_BBS_cfg()).get('auto_mail_tasks', []))

    def get_fwd_statistics(self, bbs_call: str):
        """ A copy with every counter of getNew_fwdStatistic_cfg: a counter added later (KOORDINATION>CONFIG-39)
        starts at 0 for a stored statistic of an older version; stored keys of other versions stay. """
        stat = getNew_fwdStatistic_cfg()
        stored = self._config.get('bbs_fwd_statistics', {}).get(bbs_call)
        if isinstance(stored, dict):
            stat.update(copy.deepcopy(stored))
        return stat

    @_locked
    def set_fwd_statistics(self, bbs_call: str, stat_dict: dict):
        try:
            self._config['bbs_fwd_statistics'][bbs_call] = copy.deepcopy(stat_dict)
        except Exception as ex:
            logger.error(f"Main CFG: FWD statistics for {bbs_call} not stored: {ex!r}")
    ############################################
    # Conn History
    @_locked
    def set_conn_hist(self, conn_hist: list):
        conn_hist = list(conn_hist)
        if CONN_HIST_KEEP and len(conn_hist) > CONN_HIST_KEEP:
            conn_hist = conn_hist[-CONN_HIST_KEEP:]     # newest at the end (ax25Statistics appends)
        self._config['conn_history'] = conn_hist

    def get_conn_hist(self):
        return list(self._config.get('conn_history', []))

    ###########################################
    # Block List
    def get_block_list(self):
        return self._config.get('block_list', {})

    def get_block_list_by_id(self, port_id: int):
        return self._config.get('block_list', {}).get(port_id, {})

    @_locked
    def set_block_list(self, block_tab: dict):
        self._config['block_list'] = block_tab

    ###########################################
    # ==== Rechte System
    # == Globale Einstellungen
    @property
    def global_rights(self):
        """ Globale PRP & CLI Rechte """
        return self._config.get('glb_rights', getNew_globalRights())

    @_locked
    def set_global_rights(self, new_cfg: dict):
        self._config['glb_rights'] = copy.deepcopy(new_cfg)     # L22: no list shared with the caller

    # == PRP Optionen
    @property
    def prp_cfg(self):
        return self._config.get('prp_cfg', getNew_PRP_cfg())

    @_locked
    def set_prp_cfg(self, new_cfg: dict):
        self._config['prp_cfg'] = dict(new_cfg)

    # == Rechte Level Tabelle
    @property
    @_locked
    def right_level_tab(self):
        """ Globale PRP & CLI Rechte """
        ret = self._config.get('right_level_tab', {})
        if not ret:
            ret = getNew_RightLevelTab()
            self._config['right_level_tab'] = ret
        return ret

    @_locked
    def set_right_level_tab(self, new_tab: dict):
        self._config['right_level_tab'] = copy.deepcopy(new_tab)

    @_locked
    def merge_into_right_level_tab(self, level: str, key: str, items: list):
        """Fügt fehlende Items in ein bestehendes Level ein (ohne Default zu überschreiben)"""
        tab = self.right_level_tab
        if level not in tab:
            tab[level] = {}
        if key not in tab[level]:
            tab[level][key] = []
        if isinstance(tab[level][key], list):
            for item in items:
                if item not in tab[level][key]:
                    tab[level][key].append(item)


POPT_CFG = Main_CFG()
