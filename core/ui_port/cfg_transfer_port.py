"""
S2 (Fern-GUI): configuration export/import (cfg/cfg_transfer.py, DEV-Config) through the facade
(KOORDINATION>CORE-96 3, Config point 27). The settings tab "Export/Import" used cfg_transfer in its own process.

    client.call('cfg.export', path='/abs/popt_config.json', sections=None, with_secrets=False,
                strip_addresses=False)
        -> job id; job_done.result {'sections': [...], 'stripped': {section: number}, 'with_secrets', 'bytes'}
    client.call('cfg.import', path='/abs/popt_config.json', sections=None, modes=None, dry_run=True)
        -> job id; job_done.result {'dry_run': True, 'file': {...}, 'preview': [row per section], 'ui_sections'}
           or after the import {'dry_run': False, 'sections', 'restart', 'backup', 'review', 'kept_local',
           'weaker', 'refused', 'automation_taken', 'reloaded', 'ui_sections'}
    A refused or failed job: job_done ok=False, error 'cfg_export_*: ...' / 'cfg_import_*: ...'.

Security (as cfg.set): role admin (sysop), local only (the area cfg.* never comes from the network, S6).
The file is on the core's computer (local only: the same as the window's); path must be absolute.
An export is written with mode 0600 (core/console_files.write_private, as the console's); secrets only with
with_secrets. An import never takes the local fields or the remote commands (local=False, remote_cmds=False: only
the console asks for those at a terminal), never the GUI's own areas (cfg_mirror.GUI_AREAS live on the GUI's
computer: their sections are left out and named in ui_sections), makes its backup first and is audited by
cfg_transfer (who 'UI'). No path, no value of the file goes back: section names, numbers, key paths and the rule
lines of cfg_transfer only; the backup by its folder name.

Both are slow jobs (worker thread) with a result (commands.command(result=True)). Running parts that keep their own
copy (MCast server, automation rules) put it into the config before and reload it after the import, as the window
did (RUNNING_RELOAD, copied from gui/settings/cfg_transfer/model.py: the core imports nothing of the GUI).
Tk-free (Python >= 3.8).
"""
import os
from collections import OrderedDict

from cfg.logger_config import logger
from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed

PATH_LEN_MAX = 4096
MAX_DETAIL_LINES = 40           # changes per section in the preview (the window showed as many)

RUNNING_RELOAD = {
    'mcast': ('get_mcast_server', 'reinit_mcast_cfgs', 'mcast_save_cfgs'),
    'automation': ('get_automation', 'reload_rules', None),
}


def _cfg():
    from cfg.popt_config import POPT_CFG
    return POPT_CFG


def _ui_sections() -> set:
    """ sections that hold an area of the GUI (cfg_mirror.GUI_AREAS): never through the facade """
    from cfg.cfg_mirror import GUI_AREAS
    from cfg.cfg_transfer import SECTIONS
    return {name for name, keys in SECTIONS.items() if set(keys) & set(GUI_AREAS)}


def _path(prefix: str, path: str) -> str:
    if not path or len(path) > PATH_LEN_MAX or '\x00' in path or not os.path.isabs(path):
        raise JobFailed(f'{prefix}_path: an absolute file path')
    return path


def _names(prefix: str, sections, known) -> list:
    if sections is None:
        return None
    if not sections or not all(type(n) is str for n in sections) or len(set(sections)) != len(sections):
        raise JobFailed(f'{prefix}_sections: a list of section names')
    ui = sorted(set(sections) & _ui_sections())
    if ui:
        raise JobFailed(f"{prefix}_sections: {', '.join(ui)} belong to the user interface")
    unknown = [n for n in sections if n not in known]
    if unknown:
        raise JobFailed(f"{prefix}_sections: unknown {', '.join(unknown)}")
    return list(sections)


def _fetch_running(core, names):
    """ running parts put their state into the config (memory) before a preview/import; never raises """
    for name in names:
        getter, _reload, save = RUNNING_RELOAD.get(name, (None, None, None))
        get = getattr(core, getter, None) if getter else None
        if get is None or save is None:
            continue                    # no such part in this core (headless without MCast): nothing to fetch
        try:
            part = get()
            if part is not None:
                getattr(part, save)()
        except Exception as ex:
            logger.error(f'UI cfg.import: could not read the running state of {name}, the saved one is used: '
                         f'{ex!r}', exc_info=True)


def _reload_running(core, name: str, reloaded: list):
    """ after the import of section name the running part reloads it; never raises (written already) """
    getter, method, _save = RUNNING_RELOAD.get(name, (None, None, None))
    get = getattr(core, getter, None) if getter else None
    if get is None:
        return                          # no such part in this core: nothing keeps a copy
    try:
        part = get()
        if part is not None:
            getattr(part, method)()
            reloaded.append(name)
    except Exception as ex:
        logger.error(f'UI cfg.import: {name} written, but the running part did not reload it: {ex!r} '
                     f'- restart PoPT', exc_info=True)


@command('cfg.export', role='admin', slow=True, local_only=True, result=True, key='',
         args={'path': str, 'sections': (list, None), 'with_secrets': (bool, False),
               'strip_addresses': (bool, False)})
def _cfg_export(core, path, sections, with_secrets, strip_addresses):
    """ writes the export file (mode 0600) of the sections (None: all but the GUI's) """
    from cfg import cfg_transfer as T
    from cfg.constant import VER
    from core.console_files import write_private
    path = _path('cfg_export', path)
    names = _names('cfg_export', sections, T.SECTIONS)
    if names is None:
        names = [n for n in T.SECTIONS if n not in _ui_sections()]
    try:
        doc = T.build_export(_cfg(), sections=names, with_secrets=with_secrets, strip_addresses=strip_addresses,
                             popt_version=VER)
        text = T.dumps_export(doc)
        write_private(path, text)
    except T.TransferError as ex:
        raise JobFailed(f'cfg_export_invalid: {ex}') from None
    except OSError as ex:
        raise JobFailed(f'cfg_export_write: {ex.strerror or type(ex).__name__}') from None
    logger.info(f"UI cfg.export: {', '.join(doc['sections'])} written")
    return {'sections': list(doc['sections']), 'with_secrets': bool(with_secrets),
            'stripped': {name: len(paths) for name, paths in doc.get('stripped', {}).items()},
            'bytes': len(text.encode('utf-8'))}


def _file_info(doc) -> dict:
    return {'created': str(doc.get('created', '')), 'popt_ver': str(doc.get('popt_ver', '') or ''),
            'with_secrets': bool(doc.get('with_secrets')), 'strip_addresses': bool(doc.get('strip_addresses')),
            'ignored': [str(n) for n in doc.get('ignored', [])], 'sections': list(doc['sections'])}


def _rows(preview) -> list:
    rows = []
    for name, info in preview.items():
        changes = list(info.get('changes', ()))
        rows.append({'name': name, 'mode': info.get('mode'), 'changes': len(changes),
                     'restart': bool(info.get('restart')),
                     'details': [[str(kind), [str(p) for p in path]] for kind, path in changes[:MAX_DETAIL_LINES]],
                     'more': max(0, len(changes) - MAX_DETAIL_LINES),
                     'kept_local': [str(x) for x in info.get('kept_local', ())],
                     'weaker': [str(x) for x in info.get('weaker', ())],
                     'refused': [str(x) for x in info.get('refused', ())]})
    return rows


@command('cfg.import', role='admin', slow=True, local_only=True, result=True, key='',
         args={'path': str, 'sections': (list, None), 'modes': (dict, None), 'dry_run': (bool, True)})
def _cfg_import(core, path, sections, modes, dry_run):
    """ dry_run (default): what an import of the file would change, per section. Else imports the sections
    (None: every section of the file but the GUI's) with modes {section: 'merge'|'replace'} (default merge);
    backup first, never the local fields or remote commands """
    from cfg import cfg_transfer as T
    path = _path('cfg_import', path)
    try:
        doc = T.load_export(path)
    except T.TransferError as ex:
        raise JobFailed(f'cfg_import_invalid: {ex}') from None
    except OSError as ex:
        raise JobFailed(f'cfg_import_read: {ex.strerror or type(ex).__name__}') from None
    ui = sorted(n for n in doc['sections'] if n in _ui_sections())
    doc = dict(doc)
    doc['sections'] = OrderedDict((n, v) for n, v in doc['sections'].items() if n not in ui)
    names = _names('cfg_import', sections, doc['sections'])
    use = list(doc['sections']) if names is None else names
    modes = dict(modes or {})
    bad = [n for n, m in modes.items() if n not in use or m not in T.MODES]
    if bad:
        raise JobFailed(f"cfg_import_modes: {', '.join(map(str, bad))} (a chosen section: merge or replace)")
    modes = {n: modes.get(n, T.MODE_MERGE) for n in use}
    cfg = _cfg()
    _fetch_running(core, doc['sections'] if dry_run else use)
    try:
        if dry_run:
            preview = T.preview_import(cfg, doc, modes, sections=use)
            return {'dry_run': True, 'file': _file_info(doc), 'preview': _rows(preview), 'ui_sections': ui}
        reloaded = []
        result = T.apply_import(cfg, doc, modes=modes, sections=use, who='UI',
                                on_written=lambda name: _reload_running(core, name, reloaded))
    except T.TransferError as ex:
        raise JobFailed(f'cfg_import_invalid: {ex}') from None
    except OSError as ex:
        raise JobFailed(f'cfg_import_write: {ex.strerror or type(ex).__name__}') from None
    return {'dry_run': False, 'sections': list(result.get('sections', ())), 'restart': bool(result.get('restart')),
            'backup': os.path.basename(str(result.get('backup') or '')),
            'review': [str(x) for x in result.get('review', ())],
            'kept_local': [str(x) for x in result.get('kept_local', ())],
            'weaker': [str(x) for x in result.get('weaker', ())],
            'refused': [str(x) for x in result.get('refused', ())],
            'automation_taken': [str(x) for x in result.get('automation_taken', ())],
            'reloaded': reloaded, 'ui_sections': ui}
