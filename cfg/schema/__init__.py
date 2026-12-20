"""
Central config schema (PRIO 17 P1, draft DEV-Config/berichte/ENTWURF_KONFIG_SCHEMA.md).
Every parameter is described once, Tk-free: label/help (DE, EN), type, range, unit and flags.
Defaults are not part of the schema; they stay in the getNew_* factories.

One file per area (cfg/schema/<area>.py) with ENTRIES = [P(...), ...]. The collecting module
(cfg/cfg_schema.py, validate/remote_writable/describe) follows with SC1; 'web' comes first (B-0155).
"""

TYPES = frozenset(('bool', 'int', 'float', 'str', 'text', 'choice', 'call', 'locator', 'port_id',
                   'path', 'host', 'list'))


def P(path: str, group: str, label: tuple, help: tuple, type: str, range: tuple = None,
      unit: str = '', max_len: int = 0, choices: tuple = (), item_type: str = '',
      secret: bool = False, remote: bool = False, restart: bool = False, protect: str = '',
      owner: str = '') -> dict:
    """ One schema entry. remote is False unless the area owner says the remote admin may write it. """
    if type not in TYPES:
        raise ValueError(f'{path}: unknown type {type}')
    return dict(path=path, group=group, label=tuple(label), help=tuple(help), type=type, range=range,
                unit=unit, max_len=max_len, choices=tuple(choices), item_type=item_type, secret=secret,
                remote=remote, restart=restart, protect=protect, owner=owner)
