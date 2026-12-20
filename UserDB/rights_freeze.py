"""
DEV-Rechte R2a (user decision N54): one-time rights pass over the user DB entries.

The config migration step 4 (cfg/cfg_migrate.py) leaves a task in glb_rights['n54_userdb']; the UserDB runs it
once after loading (UserDBmain.UserDB._apply_rights_task) and removes it. Tk-free, no file access here.

task = dict(
    freeze_level        = 'basic' | 'minimal' | '',   # known stations without own rights keep what they had
    guest_to_minimal    = bool,     # entries the sysop set to 'guest' keep the old guest commands ('minimal')
    prp_users_keep_admin= bool,     # R2a-1 (user decision): stations with a PRP password keep PRP admin
    old_default_level   = str,      # default level before step 4 (effective level of stations without rights)
)
R-M1 (KOORDINATION>RECHTE-7): only stations whose effective level was 'basic' or 'extended' got PRP admin
through that level (old automatic grant) - only they become 'admin'. Levels the sysop set lower ('guest',
'minimal') and all other own levels and custom rights stay as they are; they are listed as 'prp_dropped'.
"""
from fnc.ax25_fnc import call_tuple_fm_call_str


def _base_call(call: str) -> str:
    return call_tuple_fm_call_str(str(call or ''))[0]


def _has_own_rights(entry) -> bool:
    rights = getattr(entry, 'rights', None)
    return isinstance(rights, (str, dict)) and bool(rights)


# levels that had PRP admin through the old automatic grant and may keep it as 'admin' (R-M1)
PRP_PROMOTE_LEVELS = ('basic', 'extended')


def _effective_level(db: dict, call: str, default_level: str):
    """ Level of the entry before the pass: own rights, else the base call's (R17 M2 a), else the default
    level. A dict (custom rights) is returned as it is. """
    entry = db.get(call)
    if _has_own_rights(entry):
        return entry.rights
    base = db.get(_base_call(call))
    if base is not None and _has_own_rights(base):
        return base.rights
    return default_level


def apply_n54_task(db: dict, task: dict) -> dict:
    """ Changes the entries of db ({call: entry}) in place. -> report {kind: [calls]} with the kinds
    frozen, to_minimal, prp_to_admin, prp_dropped. Idempotent for one task. """
    task = task if isinstance(task, dict) else {}
    freeze = str(task.get('freeze_level') or '')
    to_minimal = bool(task.get('guest_to_minimal'))
    keep_prp = bool(task.get('prp_users_keep_admin'))
    default_level = str(task.get('old_default_level') or freeze or '')
    # effective levels before anything is changed (an SSID entry may inherit from its base entry)
    before = {call: _effective_level(db, call, default_level) for call in db}
    report = dict(frozen=[], to_minimal=[], prp_to_admin=[], prp_dropped=[])
    for call in sorted(db):
        entry = db[call]
        if call == 'ALL' or entry is None:
            continue
        rights = getattr(entry, 'rights', None)
        if to_minimal and rights == 'guest':
            entry.rights = 'minimal'
            report['to_minimal'].append(call)
        elif freeze and not _has_own_rights(entry):
            base = _base_call(call)
            # an SSID entry inherits from its base entry, which is frozen itself
            if base == call or base not in db:
                entry.rights = freeze
                report['frozen'].append(call)
        if keep_prp and getattr(entry, 'auth_password', None) and not getattr(entry, 'blocked', False):
            level = before.get(call)
            if level == 'admin':
                continue
            if isinstance(level, str) and level in PRP_PROMOTE_LEVELS:
                entry.rights = 'admin'
                report['prp_to_admin'].append(call)
            elif not (isinstance(level, dict) and {'prp_admin', 'all'} & set(
                    _list(level.get('no_login')) + _list(level.get('with_login')))):
                report['prp_dropped'].append(call)      # set lower or own level/rights: stays, PRP admin ends
    return report


def _list(value) -> list:
    return value if isinstance(value, list) else []
