"""
DEV-Rechte R2a (user decision N54): one-time rights pass over the user DB entries.

The config migration step 4 (cfg/cfg_migrate.py) leaves a task in glb_rights['n54_userdb']; the UserDB runs it
once after loading (UserDBmain.UserDB._apply_rights_task) and removes it. Tk-free, no file access here.

task = dict(
    freeze_level        = 'basic' | 'minimal' | '',   # known stations without own rights keep what they had
    guest_to_minimal    = bool,     # entries the sysop set to 'guest' keep the old guest commands ('minimal')
    prp_users_keep_admin= bool,     # R2a-1 (user decision): stations with a PRP password keep PRP admin
)
"""
from fnc.ax25_fnc import call_tuple_fm_call_str


def _base_call(call: str) -> str:
    return call_tuple_fm_call_str(str(call or ''))[0]


def _has_own_rights(entry) -> bool:
    rights = getattr(entry, 'rights', None)
    return isinstance(rights, (str, dict)) and bool(rights)


def apply_n54_task(db: dict, task: dict) -> dict:
    """ Changes the entries of db ({call: entry}) in place. -> report {kind: [calls]} with the kinds
    frozen, to_minimal, prp_to_admin, prp_custom. Idempotent for one task. """
    task = task if isinstance(task, dict) else {}
    freeze = str(task.get('freeze_level') or '')
    to_minimal = bool(task.get('guest_to_minimal'))
    keep_prp = bool(task.get('prp_users_keep_admin'))
    report = dict(frozen=[], to_minimal=[], prp_to_admin=[], prp_custom=[])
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
            if base != call and base in db:
                continue        # an SSID entry inherits from its base entry, which is frozen itself
            entry.rights = freeze
            report['frozen'].append(call)
        if keep_prp and getattr(entry, 'auth_password', None) and not getattr(entry, 'blocked', False):
            rights = getattr(entry, 'rights', None)
            if isinstance(rights, dict) and rights:
                with_login = rights.get('with_login')
                if not isinstance(with_login, list):
                    with_login = rights['with_login'] = []
                no_login = rights.get('no_login') if isinstance(rights.get('no_login'), list) else []
                if not {'prp_admin', 'all'} & set(with_login + no_login):
                    with_login.append('prp_admin')
                    report['prp_custom'].append(call)
            elif rights != 'admin':
                entry.rights = 'admin'
                report['prp_to_admin'].append(call)
    return report
