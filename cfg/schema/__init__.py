"""
Central config schema (PRIO 17 P1, draft DEV-Config/berichte/ENTWURF_KONFIG_SCHEMA.md).
Every parameter is described once, Tk-free: label/help (DE, EN), type, range, unit and flags.
Defaults are not part of the schema; they stay in the getNew_* factories.

One file per area (cfg/schema/<area>.py) with ENTRIES = [P(...), ...]. The collecting module
(cfg/cfg_schema.py, validate/remote_writable/describe) follows with SC1; 'web' comes first (B-0155).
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
))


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
                   'path', 'host', 'list'))


def P(path: str, group: str, label: tuple, help: tuple, type: str, range: tuple = None,
      unit: str = '', max_len: int = 0, choices: tuple = (), item_type: str = '',
      secret: bool = False, remote: bool = False, restart: bool = False, protect: str = '',
      owner: str = '') -> dict:
    """ One schema entry. remote is False unless the area owner says the remote admin may write it. """
    if type not in TYPES:
        raise ValueError(f'{path}: unknown type {type}')
    if remote and (secret or section_of(path) in LOCAL_ONLY_SECTIONS):
        raise ValueError(f'{path}: a secret or a field of a local only section is never remote')
    return dict(path=path, group=group, label=tuple(label), help=tuple(help), type=type, range=range,
                unit=unit, max_len=max_len, choices=tuple(choices), item_type=item_type, secret=secret,
                remote=remote, restart=restart, protect=protect, owner=owner)
