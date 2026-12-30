"""
Folder rule of the target folders PoPT writes into by itself (R83, KOORDINATION, Testwache blackbox area 9):

    ft_cfg.rx_dir            received AutoBIN/YAPP/7PLUS files    ('' = ft_downloads/ in the PoPT folder)
    db_maint_cfg.backup_dir  the nightly DB backup with rotation  ('' = data/backup/db/)

- Inside the PoPT folder (the working directory of the program) or inside data/: refused - also over a symlink or
  '..' (realpath) - except inside the field's own default folder (ft_downloads/, data/backup/db/). A received file
  or a backup must never land between the program files, the config, the user DB or security/.
- Any other folder: allowed with a warning (the dialog; the log and the security audit name the folder, shortened).
- '' (the default): always allowed.
The same rule on every way that stores the field: the settings dialog (gui/settings/ft_model, db_model), cfg.set /
cfg.patch / cfg.set_many (cfg_mirror, also for the remote GUI), --set-cfg and the import (Main_CFG.set_CFG_by_key;
the import keeps both fields local anyway, cfg/schema LOCAL_FIELDS) and PRP SET_CONFIG (cfg_apply.check_section).
Standard library only, Tk-free, Python >= 3.8.
"""
import os

from cfg.constant import CFG_data_path, CFG_ft_downloads

INSIDE, OUTSIDE = 'inside', 'outside'
# area -> (field, default folder)
DIR_FIELDS = {
    'ft_cfg': ('rx_dir', CFG_ft_downloads),
    'db_maint_cfg': ('backup_dir', os.path.join(CFG_data_path, 'backup', 'db')),
}
SHOWN_MAX = 60          # characters of a folder in a log or audit line (the end: where it is)


def _real(path) -> str:
    return os.path.realpath(os.path.abspath(str(path)))


def _below(root, path) -> bool:
    try:
        return os.path.commonpath([root, path]) == root
    except ValueError:      # another drive (Windows)
        return False


def problem(path, default, program_dir: str = None, data_dir: str = None) -> str:
    """ '' | INSIDE (refused) | OUTSIDE (allowed, with a warning) for a folder of a DIR_FIELDS field; NUL or an
        unreadable path counts as INSIDE (fail closed) """
    text = str(path or '').strip()
    if not text:
        return ''
    if '\x00' in text:
        return INSIDE
    try:
        real = _real(text)
        program = _real(program_dir if program_dir is not None else os.getcwd())
        data = _real(data_dir if data_dir is not None else CFG_data_path)
        own = _real(os.path.join(program, default) if not os.path.isabs(default) else default)
    except (OSError, ValueError):
        return INSIDE
    if _below(own, real):
        return ''
    if _below(program, real) or _below(data, real):
        return INSIDE
    return OUTSIDE


def shown(path) -> str:
    """ the folder for a log or audit line: at most SHOWN_MAX characters, the end kept """
    text = str(path or '').replace('\x00', '?')
    return text if len(text) <= SHOWN_MAX else '...' + text[-(SHOWN_MAX - 3):]


def _field(area, value):
    spec = DIR_FIELDS.get(area)
    if spec is None or not isinstance(value, dict):
        return None, None, None
    return spec[0], spec[1], value.get(spec[0])


def area_refusal(area, value, old=None) -> str:
    """ '' or why area cannot be stored (without the folder): a NEW target folder inside the PoPT folder or data/;
        the one old (the stored area) has stays (a setting from before this rule) """
    field, default, path = _field(area, value)
    if field is None or not isinstance(path, str):
        return ''
    if isinstance(old, dict) and old.get(field) == path:
        return ''
    if problem(path, default) == INSIDE:
        return f'{field}: a folder inside the PoPT folder or data/ is refused (also over a symlink or ..)'
    return ''


def area_warning(area, old, new) -> str:
    """ '' or the warning for a new target folder outside the PoPT folder (only when the field changed) """
    field, default, path = _field(area, new)
    if field is None or not isinstance(path, str):
        return ''
    before = old.get(field) if isinstance(old, dict) else None
    if path == before or problem(path, default) != OUTSIDE:
        return ''
    return f'{field}: the folder is outside the PoPT folder - files land there ({shown(path)})'


def note_set(area, old, new, by: str = '') -> str:
    """ after a stored change: a new folder outside the PoPT folder into the log (WARNING) and the security audit
        ('cfg', 'dir_outside', field, the folder shortened, by); the warning text or '' """
    warning = area_warning(area, old, new)
    if not warning:
        return ''
    field, _default, path = _field(area, new)
    from cfg.logger_config import logger
    logger.warning(f'Config: {area}.{warning}')
    try:
        from core.security import get_security
        get_security().audit('cfg', 'dir_outside', field=f'{area}.{field}', folder=shown(path), by=str(by or ''))
    except Exception as ex:     # noqa: BLE001  no security core (tools, tests): the log line stays
        logger.debug(f'Config: dir_outside not audited ({type(ex).__name__})')
    return warning
