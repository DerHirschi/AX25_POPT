"""
S2 facade of the rights levels (core/ui_port/REGISTRIEREN.md; Fern-S2, KOORDINATION>RECHTE-35): what the rights
level editor (gui/guiRightLevelEditor.py) needs from the User-DB, without touching USER_DB itself. The levels and
the global rights are config areas (right_level_tab, glb_rights): the window writes them with cfg.set/cfg.set_many.

    query   rights.level_calls(level)           sorted calls whose entry has this level (asked before a rename or
                                                a delete: who is affected)
    query   rights.report(levels, glb_rights)   who gets rights through 'all' (core.rights.legacy.all_report) for
                                                the levels and global rights as the window shows them
    command rights.level_rename(old, new)       every entry with level old gets new; the User-DB is saved soon
    command rights.level_clear(level)           a deleted level: its entries get 'not set'; saved soon

All admin and local only (rights are security relevant; a network release is DEV-Security's, S3). Tk-free.
"""
from core.rights.legacy import all_report
from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import query

LEVEL_MAX = 64          # characters of a level name


def _level(value, name='level') -> str:
    """ a level name as the window sends it: a non-empty text without control characters """
    text = value.strip() if isinstance(value, str) else ''
    if not text or len(text) > LEVEL_MAX or not text.isprintable():
        raise ValueError(f'{name}: 1-{LEVEL_MAX} printable characters')
    return text


def _udb(core):
    udb = core.get_userDB()
    if udb is None:
        raise JobFailed('no User-DB')
    return udb


def _save_soon(udb):
    from UserDB.UserDBmain import save_soon
    save_soon(udb)


@query('rights.level_calls', role='admin', args={'level': str}, local_only=True)
def _level_calls(core, level):
    """ the calls (sorted) whose User-DB entry has this rights level """
    return [str(call) for call in _udb(core).get_calls_by_right_level(_level(level))]


@query('rights.report', role='admin', args={'levels': dict, 'glb_rights': dict}, local_only=True)
def _report(core, levels, glb_rights):
    """ who gets rights through 'all' with these levels and global rights: {'no_login': [[call, level]],
        'with_login': [[call, level]], 'default': [default level, entries without own rights]} """
    entries = getattr(_udb(core), 'db', None)
    report = all_report(levels, glb_rights, entries if isinstance(entries, dict) else {})
    return {'no_login': [[str(c), str(n)] for c, n in report['no_login']],
            'with_login': [[str(c), str(n)] for c, n in report['with_login']],
            'default': [str(report['default'][0]), int(report['default'][1])]}


@command('rights.level_rename', role='admin', slow=True, local_only=True, key='old',
         args={'old': str, 'new': str})
def _level_rename(core, old, new):
    """ every User-DB entry with level old gets level new; the User-DB is saved soon """
    old, new = _level(old, 'old'), _level(new, 'new')
    udb = _udb(core)
    udb.rename_right_level(old_level_name=old, new_level_name=new)
    _save_soon(udb)


@command('rights.level_clear', role='admin', slow=True, local_only=True, key='level', args={'level': str})
def _level_clear(core, level):
    """ a deleted level: the entries that had it get 'not set' (base call or default level); saved soon """
    udb = _udb(core)
    udb.clear_right_level(_level(level))
    _save_soon(udb)
