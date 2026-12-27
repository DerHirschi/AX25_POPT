"""
Settings tab "Export/Import" – Tk-free model (K6).

Everything the tab decides lives here, so it can be tested without a display. The work is done by the core through
the facade (Fern-GUI S2, R55): the commands cfg.export / cfg.import (core/ui_port/cfg_transfer_port.py, slow, with a
result in job_done). This module builds their arguments and reads their answers; it never calls cfg/cfg_transfer
(the names SECTIONS / MODES are plain data). Errors are lists of (field, string-table key, format args), like
gui/settings/port_settings/model.py.

Export form:  {'sections': {name: bool}, 'with_secrets': bool, 'strip_addresses': bool}
Import form:  {'selected': {name: bool}, 'modes': {name: 'merge'|'replace'}}
"""
import datetime
import re

import cfg.cfg_transfer_const as T

MAX_DETAIL_LINES = 40
CHANGE_SYMBOL = {'added': '+', 'removed': '-', 'changed': '~'}
# sections of the GUI's own areas (cfg_mirror.GUI_AREAS): they live on the GUI's computer, the core's
# cfg.export / cfg.import never take them (core/ui_port/cfg_transfer_port._ui_sections)
UI_SECTIONS = ('gui',)


def section_label_key(name: str) -> str:
    return 'cfg_sec_' + name


def core_sections() -> list:
    """ the sections the core exports and imports """
    return [name for name in T.SECTIONS if name not in UI_SECTIONS]


# ---------------------------------------------------------------- export

def export_form() -> dict:
    return dict(
        sections={name: True for name in core_sections()},
        with_secrets=False,
        strip_addresses=False,
    )


def chosen_sections(form: dict) -> list:
    return [name for name in core_sections() if form.get('sections', {}).get(name)]


def export_errors(form: dict) -> list:
    if not chosen_sections(form):
        return [('sections', 'cfg_err_no_section', ())]
    return []


def default_filename(now=None) -> str:
    now = now or datetime.datetime.now()
    return 'popt_config_{}.json'.format(now.strftime('%Y%m%d-%H%M'))


def export_args(form: dict, path: str, overwrite: bool = False) -> dict:
    """ the arguments of the command cfg.export """
    return dict(path=path, sections=chosen_sections(form), with_secrets=bool(form.get('with_secrets')),
                strip_addresses=bool(form.get('strip_addresses')), overwrite=bool(overwrite))


# kind of the core's error code (job_done.error 'cfg_export_<kind>: ...') -> (string-table key, takes the detail)
_ERRORS = {
    'path': ('cfg_err_path', False),
    'data_dir': ('cfg_err_data_dir', False),
    'exists': ('cfg_err_exists_foreign', False),
    'invalid': ('cfg_err_invalid', True),
    'write': ('cfg_err_write', True),
    'read': ('cfg_err_read', True),
}
NO_CORE = 'no connection to the core'


_CODE = re.compile(r'cfg_(export|import)_([a-z_]+)\Z')


def error_kind(error: str) -> str:
    """ the kind of a core error code: 'exists' of 'cfg_export_exists: the file exists ...' ('' without a code) """
    match = _CODE.match(str(error or '').split(':', 1)[0].strip())
    return match.group(2) if match else ''


def asks_overwrite(error: str, overwrite: bool) -> bool:
    """ the export target exists: ask, then send again with overwrite=True (a second refusal: not a PoPT export) """
    return not overwrite and error_kind(error) == 'exists'


def job_errors(error: str) -> list:
    """ the error of a refused or failed cfg.export / cfg.import -> [('file', key, args)] """
    error = str(error or '')
    if error == NO_CORE or not error:
        return [('file', 'cfg_err_no_core', ())]
    kind = error_kind(error)
    detail = error.split(':', 1)[1].strip() if kind and ':' in error else error
    key, with_detail = _ERRORS.get(kind, ('cfg_err_refused', True))
    return [('file', key, (detail,) if with_detail else ())]


# ---------------------------------------------------------------- import

def preview_args(path: str, form=None) -> dict:
    """ the arguments of cfg.import with dry_run (what an import would change). Without a form (a new file): every
    section of the file, mode merge. The modes go only for the chosen sections (the core refuses others). """
    if form is None:
        return dict(path=path, dry_run=True)        # sections / modes left out: the core's default (all, merge)
    names = selected_sections(form)
    args = dict(path=path, sections=names, modes={n: form.get('modes', {}).get(n, T.MODE_MERGE) for n in names},
                dry_run=True)
    if form.get('block_list_remove'):
        args['block_list_remove'] = True     # R63: the file's block list may lift blocks (an explicit choice)
    return args


def import_args(path: str, form: dict) -> dict:
    """ the arguments of cfg.import that imports the chosen sections """
    return dict(preview_args(path, form), dry_run=False)


def file_info(info: dict) -> dict:
    """ the 'file' part of the core's preview answer, as the tab shows it """
    return dict(
        created=str(info.get('created', '')).replace('T', ' '),
        popt_ver=str(info.get('popt_ver', '') or '?'),
        with_secrets=bool(info.get('with_secrets')),
        strip_addresses=bool(info.get('strip_addresses')),
        ignored=list(info.get('ignored', [])),
        sections=list(info.get('sections', [])),
    )


def import_form(info: dict) -> dict:
    """ every section of the file (the core's preview answer 'file') chosen, mode merge """
    names = list(info.get('sections', []))
    return dict(
        selected={name: True for name in names},
        modes={name: T.MODE_MERGE for name in names},
        block_list_remove=False,        # R63 (SECURITY-312): the file's block list only adds blocks by default
    )


# sections whose choice changes the preview of other sections (cfg_transfer.preview_import sections=):
# toggling one of them computes the rows again
PREVIEW_DEPENDS_ON = ('ports',)


def selected_sections(form: dict) -> list:
    return [name for name, on in form.get('selected', {}).items() if on]


def import_errors(info, form: dict) -> list:
    if info is None:
        return [('file', 'cfg_err_no_file', ())]
    if not selected_sections(form):
        return [('sections', 'cfg_err_no_section', ())]
    return []


def path_text(path) -> str:
    return ' › '.join(str(part) for part in path) if path else '–'


def change_lines(changes, limit=MAX_DETAIL_LINES) -> list:
    """ [(kind, path)] -> ['~ aprs_ais › ais_call', ...]; cut after limit (the tab adds 'and n more') """
    return ['{} {}'.format(CHANGE_SYMBOL.get(kind, '?'), path_text(path)) for kind, path in changes[:limit]]


def import_rows(preview, form: dict) -> list:
    """ the core's preview rows (cfg.import dry_run) -> one row per section of the file: name, label key, mode of
    the form, number of changes, restart, detail lines (cut by the core after MAX_DETAIL_LINES, 'more' the rest) """
    rows = []
    for info in preview or ():
        name = info['name']
        rows.append(dict(
            name=name,
            label_key=section_label_key(name),
            mode=form.get('modes', {}).get(name, info.get('mode') or T.MODE_MERGE),
            changes=int(info.get('changes') or 0),
            restart=bool(info.get('restart')),
            details=change_lines([(kind, path) for kind, path in info.get('details', ())]),
            more=int(info.get('more') or 0),
            kept_local=list(info.get('kept_local', ())),
            weaker=list(info.get('weaker', ())),
            refused=list(info.get('refused', ())),
            block_list=block_list_counts(info.get('block_list')),
        ))
    return rows


def block_list_lifts(rows, form) -> int:
    """ the number of blocks the import would lift (only with block_list_remove): the dialog asks once more for
        it (SECURITY>CONFIG-48 KANN 2: a file with an empty list would otherwise lift every block with one tick) """
    if not (form or {}).get('block_list_remove'):
        return 0
    chosen = set(selected_sections(form))
    return sum((row.get('block_list') or (0, 0))[1] for row in rows or () if row.get('name') in chosen)


def block_list_counts(info):
    """ (added, removed) of the rights block list of the core's answer (numbers only), None without one """
    if not isinstance(info, dict):
        return None
    try:
        return max(0, int(info.get('added', 0))), max(0, int(info.get('removed', 0)))
    except (TypeError, ValueError):
        return None


def kept_local_text(kept, limit=MAX_DETAIL_LINES) -> str:
    """ paths of local fields the import does not take (pipe M10) -> 'a, b, … (+n)' """
    kept = list(kept or ())
    text = ', '.join(kept[:limit])
    if len(kept) > limit:
        text += f', … (+{len(kept) - limit})'
    return text
