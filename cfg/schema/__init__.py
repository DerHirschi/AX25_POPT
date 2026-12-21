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
))


# Fields that name something on this computer (file, device, program) or a network endpoint data goes to
# (pipe finding M10, R17b). A config import never takes them from the file: the local value stays, else
# the default (a pipe without an address gets the code default, TCP server loopback only, SECURITY-57),
# and the import reports them for a local check. Shared with the remote admin (PRP, CONFIG>PRP-9).
# Key: top level config key; the names match a dict key at any depth below it ('*' at the end: every
# key starting with the rest). Whole local only sections: LOCAL_ONLY_SECTIONS above.
LOCAL_FIELDS = {
    'pipe_cfgs':    frozenset(('pipe_parm_pipe_tx', 'pipe_parm_pipe_rx', 'pipe_parm_backend', 'pipe_be_address',
                               'pipe_be_send_at_init')),
    # program, its config file and arguments, the generated config (devices, PTT) and whether PoPT writes
    # it, start on launch, local KISS port (DEV-Security, SECURITY>CONFIG-2)
    'ext_process':  frozenset(('exe', 'conf', 'extra_args', 'gen', 'conf_mode', 'autostart', 'kiss_port')),
    'beacon_tasks': frozenset(('text_filename',)),                # a 'File' beacon sends the file on air
    'aprs_ais':     frozenset(('ais_host',)),
    'mcast_cfg':    frozenset(('mcast_axip_list',)),
    'bbs_main':     frozenset(('axip_add',)),                     # BBS forward via AXIP
    '1wire_cfg':    frozenset(('device_path',)),                  # goes into a file path (SECURITY-58 L5)
}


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
                   'path', 'host', 'ip', 'time', 'list'))     # time: 'HH:MM'; ip: IPv4 or ''


def P(path: str, group: str, label: tuple, help: tuple, type: str, range: tuple = None,
      unit: str = '', max_len: int = 0, choices: tuple = (), item_type: str = '',
      secret: bool = False, remote: bool = False, restart: bool = False, protect: str = '',
      owner: str = '') -> dict:
    """ One schema entry. remote is False unless the area owner says the remote admin may write it. """
    if type not in TYPES:
        raise ValueError(f'{path}: unknown type {type}')
    if remote and (secret or section_of(path) in LOCAL_ONLY_SECTIONS):
        raise ValueError(f'{path}: a secret or a field of a local only section is never remote')
    return dict(path=path, group=group, label=tuple(label), help=tuple(help) if help else (), type=type,
                range=range, unit=unit, max_len=max_len, choices=tuple(choices), item_type=item_type, secret=secret,
                remote=remote, restart=restart, protect=protect, owner=owner)
