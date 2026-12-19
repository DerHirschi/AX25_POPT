"""
Settings tab "Export/Import" – Tk-free model (K6).

Everything the tab decides lives here, so it can be tested without a display; the work is done
by the core cfg/cfg_transfer.py. Errors are lists of (field, string-table key, format args),
like gui/settings/port_settings/model.py.

Export form:  {'sections': {name: bool}, 'with_secrets': bool, 'strip_addresses': bool}
Import form:  {'selected': {name: bool}, 'modes': {name: 'merge'|'replace'}}
"""
import datetime

from cfg import cfg_transfer as T
from cfg.constant import VER

MAX_DETAIL_LINES = 40
CHANGE_SYMBOL = {'added': '+', 'removed': '-', 'changed': '~'}


def section_label_key(name: str) -> str:
    return 'cfg_sec_' + name


# ---------------------------------------------------------------- export

def export_form() -> dict:
    return dict(
        sections={name: True for name in T.SECTIONS},
        with_secrets=False,
        strip_addresses=False,
    )


def chosen_sections(form: dict) -> list:
    return [name for name in T.SECTIONS if form.get('sections', {}).get(name)]


def export_errors(form: dict) -> list:
    if not chosen_sections(form):
        return [('sections', 'cfg_err_no_section', ())]
    return []


def default_filename(now=None) -> str:
    now = now or datetime.datetime.now()
    return 'popt_config_{}.json'.format(now.strftime('%Y%m%d-%H%M'))


def run_export(cfg, form: dict, filename: str) -> list:
    """ Writes the export file; returns errors (empty = done). """
    errors = export_errors(form)
    if errors:
        return errors
    if not filename:
        return [('file', 'cfg_err_no_file', ())]
    try:
        doc = T.build_export(cfg, sections=chosen_sections(form),
                             with_secrets=bool(form.get('with_secrets')),
                             strip_addresses=bool(form.get('strip_addresses')),
                             popt_version=VER)
        T.save_export(filename, doc)
    except T.TransferError as e:
        return [('file', 'cfg_err_invalid', (str(e),))]
    except OSError as e:
        return [('file', 'cfg_err_write', (e.strerror or str(e),))]
    return []


# ---------------------------------------------------------------- import

def load_file(filename: str):
    """ -> (doc or None, errors) """
    if not filename:
        return None, [('file', 'cfg_err_no_file', ())]
    try:
        return T.load_export(filename), []
    except T.TransferError as e:
        return None, [('file', 'cfg_err_invalid', (str(e),))]
    except OSError as e:
        return None, [('file', 'cfg_err_read', (e.strerror or str(e),))]


def file_info(doc: dict) -> dict:
    return dict(
        created=str(doc.get('created', '')).replace('T', ' '),
        popt_ver=str(doc.get('popt_ver', '') or '?'),
        with_secrets=bool(doc.get('with_secrets')),
        strip_addresses=bool(doc.get('strip_addresses')),
        ignored=list(doc.get('ignored', [])),
        sections=list(doc.get('sections', {}).keys()),
    )


def import_form(doc: dict) -> dict:
    names = list(doc.get('sections', {}).keys())
    return dict(
        selected={name: True for name in names},
        modes={name: T.MODE_MERGE for name in names},
    )


def selected_sections(form: dict) -> list:
    return [name for name, on in form.get('selected', {}).items() if on]


def import_errors(doc, form: dict) -> list:
    if doc is None:
        return [('file', 'cfg_err_no_file', ())]
    if not selected_sections(form):
        return [('sections', 'cfg_err_no_section', ())]
    return []


def path_text(path) -> str:
    return ' › '.join(str(part) for part in path) if path else '–'


def change_lines(changes, limit=MAX_DETAIL_LINES) -> list:
    """ [(kind, path)] -> ['~ aprs_ais › ais_call', ...]; cut after limit (the tab adds 'and n more') """
    return ['{} {}'.format(CHANGE_SYMBOL.get(kind, '?'), path_text(path)) for kind, path in changes[:limit]]


def import_rows(cfg, doc: dict, form: dict) -> list:
    """ One row per section of the file: name, label key, mode, number of changes, restart, details. """
    preview = T.preview_import(cfg, doc, form.get('modes', {}))
    rows = []
    for name, info in preview.items():
        changes = info['changes']
        rows.append(dict(
            name=name,
            label_key=section_label_key(name),
            mode=info['mode'],
            changes=len(changes),
            restart=info['restart'],
            details=change_lines(changes),
            more=max(0, len(changes) - MAX_DETAIL_LINES),
        ))
    return rows


def run_import(cfg, doc, form: dict):
    """ -> (result or None, errors); result from cfg_transfer.apply_import (backup, sections, restart) """
    errors = import_errors(doc, form)
    if errors:
        return None, errors
    names = selected_sections(form)
    modes = {name: form.get('modes', {}).get(name, T.MODE_MERGE) for name in names}
    try:
        return T.apply_import(cfg, doc, modes=modes, sections=names), []
    except T.TransferError as e:
        return None, [('file', 'cfg_err_invalid', (str(e),))]
    except OSError as e:
        return None, [('file', 'cfg_err_write', (e.strerror or str(e),))]
