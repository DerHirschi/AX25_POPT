"""
Central config schema (PRIO 17 P1, draft DEV-Config/berichte/ENTWURF_KONFIG_SCHEMA.md).
Every parameter is described once, Tk-free: label/help (DE, EN), type, range, unit and flags.
Defaults are not part of the schema; they stay in the getNew_* factories.

One file per area (cfg/schema/<area>.py) with GROUPS and ENTRIES = [P(...), ...], listed in
cfg/cfg_schema.AREAS. The collecting module cfg/cfg_schema.py answers find/validate/
remote_writable/describe. choices: ((value, (DE, EN)), ...).
"""

# Config sections a remote admin (PRP SET_CONFIG, later the web interface) never writes, neither the
# whole section nor a path inside it: they start programs, hold credentials, decide who may do what or
# open listeners (KOORDINATION>CONFIG-31). Local GUI and console only. The schema can never make a
# field of these sections remote. 'global_rights' is the old name of 'glb_rights'.
LOCAL_ONLY_SECTIONS = frozenset((
    'web',              # listeners, TLS, allow_plain (N51, WEB>PRP-1)
    'security',         # protection layer: bans, trusted networks/proxies, rules (SECURITY>PRP-2/-3)
    'right_level_tab', 'glb_rights', 'global_rights',   # rights tables (P-M1)
    'ext_process',      # external programs: exe, args, autostart (CONFIG>PRP-2)
    'db_cfg', 'db_maint_cfg',   # database access and nightly job (CONFIG>PRP-2)
    'routing',          # node, links, L3/L4 rights (L17)
    'stat_cfgs',        # own calls, CLI type, texts, passwords (L17)
    'ft_cfg',           # file transfer: reception rule, rx_dir, shared file area (KOORDINATION>CONFIG-32)
    'notify',           # notification targets and bot tokens: no remote redirect of alerts (B-0224)
    'gpio_cfg',         # pin direction and start values switch hardware (PTT, relays) (SECURITY-58 L3)
    'aprs_srv',         # built-in APRS server: listener, bind, allowed networks, password hash (PRIO 74)
    'bbs_mail_servers',     # BBS POP3 server: listener, bind, TLS, allow_plain (BBS-126, N51)
    'stat_audit_export',    # audit export: writes a file on this computer (DEV-Statistik U8)
    'stat_compaction',      # statistics retention: the disk of this computer (DEV-Statistik S2b)
    'sd_mode_cfg',          # SD card protection: the disk of this computer (PRIO 164 S2)
    'dx_mode_cfg',      # DX mode: stops beacons, forward and transfers on radio ports (PRIO 53, B-0403)
    'printer_cfg',      # devices, files and lpr: no remote redirect of printed QSOs (CONFIG>TNC-5)
    'automation_rules_cfg',     # own rules: radio and GPIO actions, PRP/web never write them (R40)
    'mqtt_cfg',         # broker login, an endpoint data goes to, commands from outside (PRIO 107, SECURITY>WEB-53)
))


# Fields that name something on this computer (file, device, program) or a network endpoint data goes to
# (pipe finding M10, R17b). A config import never takes them from the file: the local value stays, else
# the default (a pipe without an address gets the code default, TCP server loopback only, SECURITY-57),
# and the import reports them for a local check. Shared with the remote admin (PRP, CONFIG>PRP-9).
# Key: top level config key; the names match a dict key at any depth below it ('*' at the end: every
# key starting with the rest). Whole local only sections: LOCAL_ONLY_SECTIONS above.
LOCAL_FIELDS = {
    # own_call: a UI pipe must not send under a foreign call set remotely or by an import (PIPE S9 SOLL-2);
    # rx_max_kib: the disk limit of the receive file stays with the local sysop (S9);
    # Proto/permanent: a file must not turn a pipe into a connected station that takes connects to the own call
    # into a local backend, nor keep it over a restart (SECURITY>CONFIG-11 SOLL-4, hardening review R40)
    'pipe_cfgs':    frozenset(('pipe_parm_pipe_tx', 'pipe_parm_pipe_rx', 'pipe_parm_backend', 'pipe_be_address',
                               'pipe_parm_own_call', 'pipe_parm_rx_max_kib',
                               'pipe_be_send_at_init', 'pipe_parm_Proto', 'pipe_parm_permanent')),
    # program, its config file and arguments, the generated config (devices, PTT) and whether PoPT writes
    # it, start on launch, local KISS port (DEV-Security, SECURITY>CONFIG-2)
    # tx_confirm ('-d o', R42) and restart: switched on only locally (SECURITY>CONFIG-15)
    'ext_process':  frozenset(('exe', 'conf', 'extra_args', 'gen', 'conf_mode', 'autostart', 'kiss_port',
                               'tx_confirm', 'restart')),
    'beacon_tasks': frozenset(('text_filename',)),                # a 'File' beacon sends the file on air
    'aprs_ais':     frozenset(('ais_host',)),
    # built-in APRS server: an import never switches it on or opens it to other addresses (PRIO 74)
    # port too (SECURITY>KOORDINATION-373, R66): it moves the listener like bind
    'aprs_srv':     frozenset(('on', 'bind', 'port', 'allow', 'public', 'secret')),
    # BBS mail servers: an import never switches one on, opens it or allows plain logins (BBS-126, N51)
    # SMTP since R70: its day limits and recipients too (SECURITY>BBS-65 SOLL 6: only at the device), and NNTP
    # allow_post (an import never opens posting)
    'bbs_mail_servers': frozenset(('on', 'bind', 'port', 'tls_cert', 'tls_key', 'allow_plain', 'day_pn', 'day_bl',
                                   'max_rcpt', 'allow_post')),
    # addresses and which of them are fixed (sysop/SETAXIP): only together, else a fixed local address
    # loses its protection against redirection (MULTICAST>CONFIG-8 a)
    'mcast_cfg':    frozenset(('mcast_axip_list', 'mcast_fixed_add')),
    'bbs_main':     frozenset(('axip_add',)),                     # BBS forward via AXIP
    '1wire_cfg':    frozenset(('device_path',)),                  # goes into a file path (SECURITY-58 L5)
    'ft_cfg':       frozenset(('rx_dir',)),     # machine-local path: an import must not redirect received files
    # the nightly DB backup with rotation (R83, KOORDINATION): a folder of this disk, like rx_dir (cfg/dir_rule)
    'db_maint_cfg': frozenset(('backup_dir',)),
    # planner (SCHEDULER>CONFIG-1): history file on this disk, connect+command entries - local sysop only
    'planner_cfg':  frozenset(('history_file', 'history_file_max_kb', 'cmd_enabled')),
    # printer: device, port, file, queue and the kind of target stay local (CONFIG>TNC-5)
    'printer_cfg':  frozenset(('device', 'serial_port', 'file', 'lpr_queue', 'target', 'custom_init', 'custom_exit')),
    # MQTT (PRIO 107): an import never switches it or its commands on, never moves the broker, the login, the CA
    # file or the prefix of this instance (sketch §1; SECURITY>WEB-53 Q2: commands only at the core's computer)
    'mqtt_cfg':     frozenset(('enabled', 'host', 'port', 'tls', 'tls_ca', 'user', 'mqtt_pass', 'client_id',
                               'prefix', 'commands')),
}

# Config keys that hold runtime data or state, never configuration: not exported, not imported, not written
# remotely (config import, PRP, web use this one table; agreed CONFIG>PRP-12).
RUNTIME_SECTIONS = frozenset((
    'first_setup', 'bbs_fwd_statistics', 'aprs_node_tab', 'aprs_IGate_tab',
    'gui_channel_vars', 'gui_pacman', 'netplan', 'conn_history',
    'net_live_edges',   # the live edges of the core: a picture of this station's net (NETZ_LAGEBILD 4.4, Security)
    'cfg_schema',       # file layout version of popt_cfg.popt (cfg/cfg_migrate.py), not a setting
    'cfg_steps_done',   # migration steps that ran on popt_cfg.popt (cfg/cfg_migrate.py, U-5), state
    'cli_rights',       # applied version of the CLI rights migration (cfg/popt_config.py), state
    'popt_ver',         # PoPT version that wrote popt_cfg.popt last (cfg/popt_config.py VERSION_KEY), state
    # TX lock between Dire Wolf ports (R83 N2, KOORDINATION): the rules name this station's port numbers - local
    # like web.sys.net: not exported, an import keeps the local rules, no remote config write (PRP SET_CONFIG,
    # web, console --set-cfg); set in the dialog or remotely only by ext.txlock_set (admin, audited). Taking it
    # over on import is a follow-up after the release
    'txlock_cfg',
))
# Runtime sub keys inside config keys: always the local values (export leaves them out, import and remote
# writes keep the local ones).
RUNTIME_SUBKEYS = {
    'aprs_ais':      ('be_tracer_traced_packets', 'be_tracer_alarm_hist', 'aprs_msg_pool', 'aprs_msg_ack_c',
                      'aprs_msgwin_layout'),     # window state of this machine (CONFIG>APRS-9)
    # ax25_details_open: window state, saved on close (GUI>CONFIG-20)
    # connect_favs: the connect dialog's favourites like its history (PRIO 142) - the station's own, not exported;
    # a remote GUI reads and writes them over newconn.* (R83, cfg/new_conn_lists.py), never in its own config
    'gui_main_parm': ('gui_parm_connect_history', 'gui_parm_connect_favs', 'gui_parm_ax25_details_open',
                      'gui_parm_settings_page'),
    # last_alive: downtime (A16); alarm_v2: marker of the one-time takeover of the station alarm (R41 S3)
    'mh_cfg':        ('dx_alarm_hist', 'dx_alarm_perma_hist', 'last_alive', 'alarm_v2'),
    # suggestions the sysop hid (PRIO 73 R6, STATISTIK>CONFIG-12)
    'route_audit_cfg': ('hidden', 'resolved'),       # resolved: KOORDINATION>BBS-296
    # PN route pairs the sysop was told about once (bbs_forward.md 3.16, R68, KOORDINATION; DEV-BBS for DEV-Config)
    'bbs_main':      ('pn_route_change_noted', 'pn_route_change_day'),
}

# Config keys a remote admin writes through cfg_schema.check_remote_set (allowlist, draft
# DEV-PRP/berichte/SKIZZE_FREIGABELISTE_REMOTE.md): every changed leaf needs a schema entry with remote=True.
# Kept by hand, one area per round, each accepted by DEV-Security (decision DEV-Koordination). Areas not
# listed: the remote admin keeps its own block lists.
REMOTE_ALLOWLIST_AREAS = frozenset((
    'mh_cfg',       # pilot (R28): test matrix DEV-PRP 33/33 against 2e3fc320 (PRP>CONFIG-16)
))


def is_local_field(name, fields) -> bool:
    """ True if the dict key name is one of fields (LOCAL_FIELDS value, 'abc*' = prefix) """
    if not isinstance(name, str):
        return False
    return any(name == field or (field.endswith('*') and name.startswith(field[:-1])) for field in fields)


def section_of(path) -> str:
    """ top level config key of a dotted path ('web.sys.allow_plain' -> 'web') """
    return str(path).split('.', 1)[0].strip()


def remote_write_refused(path) -> str:
    """ '' if a remote admin may write path as far as the section goes, else the reason (English). """
    section = section_of(path)
    if section in LOCAL_ONLY_SECTIONS:
        return f"'{section}' is local only, not writable remotely"
    return ''


TYPES = frozenset(('bool', 'int', 'float', 'str', 'text', 'choice', 'call', 'locator', 'port_id',
                   'path', 'host', 'ip', 'time', 'list', 'call_pattern'))     # time: 'HH:MM'; ip: IPv4 or ''
# call_pattern: '*'/'?' wildcards (core/call_pattern.normalize_pattern of DEV-UserDB, the final check)


def P(path: str, group: str, label: tuple, help: tuple, type: str, range: tuple = None,
      unit: str = '', max_len: int = 0, choices: tuple = (), item_type: str = '',
      secret: bool = False, remote: bool = False, restart: bool = False, protect: str = '',
      owner: str = '', remote_deletable: bool = False) -> dict:
    """ One schema entry. remote is False unless the area owner says the remote admin may write it.
    remote_deletable: a remote admin may delete entries below a '*' path (decision DEV-Koordination: set
    nowhere yet; check_remote_set never deletes). """
    if type not in TYPES:
        raise ValueError(f'{path}: unknown type {type}')
    if (remote or remote_deletable) and (secret or section_of(path) in LOCAL_ONLY_SECTIONS):
        raise ValueError(f'{path}: a secret or a field of a local only section is never remote')
    return dict(path=path, group=group, label=tuple(label), help=tuple(help) if help else (), type=type,
                range=range, unit=unit, max_len=max_len, choices=tuple(choices), item_type=item_type, secret=secret,
                remote=remote, restart=restart, protect=protect, owner=owner, remote_deletable=remote_deletable)
