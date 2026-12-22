"""
Configuration export/import without GUI (Headless S0a).

Main use: set up the station and its ports on a PC with GUI, export there
(Settings or PoPT.py --export-cfg), copy the file to the server and import it there:

    python3 PoPT.py --import-cfg popt_export.json --dry-run     # show what would change
    python3 PoPT.py --import-cfg popt_export.json               # import (backup first)

Uses the Tk-free core cfg/cfg_transfer.py (DEV-Config). Both commands run instead of
the start of PoPT and end the program: stop PoPT before an import, a running PoPT
would write its own configuration back.

No Tk dependency, stdlib only (Python >= 3.8).
"""
from cfg.cfg_transfer import (SECTIONS, MODE_MERGE, MODE_REPLACE, TransferError, build_export, dumps_export,
                              load_export, preview_import, apply_import)
from cfg.constant import VER, CFG_data_path, CFG_MAIN_data_file
from cfg.logger_config import logger
from core.console_files import check_writable, FileWatch, write_private

EXIT_OK    = 0
EXIT_ERROR = 2


def _console_user() -> str:
    """ the operating system user at the console, for the audit of a config import (C5); '' if unknown """
    try:
        import getpass
        return getpass.getuser()
    except Exception:       # no user database (container) or no environment: the audit keeps 'console'
        return ''


def parse_sections(text):
    """ 'ports,stations' -> ['ports', 'stations'], None/'' -> None (all). Raises TransferError """
    if not text:
        return None
    names = [n.strip() for n in str(text).split(',') if n.strip()]
    unknown = [n for n in names if n not in SECTIONS]
    if unknown:
        raise TransferError('Unbekannte Bereiche: {} (bekannt: {})'.format(
            ', '.join(unknown), ', '.join(SECTIONS.keys())))
    return names or None


def export_cfg(cfg, filename, sections=None, with_secrets=False, out=print) -> int:
    try:
        names = parse_sections(sections)
        doc = build_export(cfg, sections=names, with_secrets=with_secrets, popt_version=VER)
        # mode 0600 and a random temp file (R17 S1); cfg_transfer.save_export() uses the umask
        write_private(filename, dumps_export(doc))
    except (TransferError, OSError) as ex:
        out(f"Export failed: {ex}")
        logger.error(f"Console-Cfg: export failed: {ex}")
        return EXIT_ERROR
    out(f"Exported to {filename}: {', '.join(doc['sections'].keys())}")
    stripped = doc.get('stripped', {})
    if stripped:
        out(f"Left out (secrets): {', '.join(stripped.keys())}")
    logger.info(f"Console-Cfg: exported {', '.join(doc['sections'].keys())} to {filename}")
    return EXIT_OK


def _print_preview(preview, out):
    if not preview:
        out("Nothing to import.")
        return
    for name, info in preview.items():
        changes = info.get('changes', [])
        restart = ' (restart needed)' if info.get('restart') else ''
        out(f"[{name}] mode {info.get('mode')}: {len(changes)} change(s){restart}")
        for change in changes[:20]:
            out(f"    {change}")
        if len(changes) > 20:
            out(f"    ... {len(changes) - 20} more")


def _target_files(doc, names) -> list:
    """ Files an import must rewrite: main config, port files of imported ports """
    files = [CFG_data_path + CFG_MAIN_data_file]
    if 'ports' in names:
        port_cfgs = doc['sections'].get('ports', {}).get('port_cfgs', {}) or {}
        for port_id in port_cfgs:
            try:
                files.append(f'{CFG_data_path}port{int(port_id)}.popt')
            except (TypeError, ValueError):
                pass
    return files


def import_cfg(cfg, filename, sections=None, replace=False, dry_run=False, out=print) -> int:
    try:
        names = parse_sections(sections)
        doc = load_export(filename)
        if names is not None:
            missing = [n for n in names if n not in doc['sections']]
            if missing:
                raise TransferError('Bereiche nicht in der Datei: {}'.format(', '.join(missing)))
        use = names if names is not None else list(doc['sections'].keys())
        mode = MODE_REPLACE if replace else MODE_MERGE
        modes = {name: mode for name in use}
        preview = preview_import(cfg, doc, modes=modes)
        preview = type(preview)((n, preview[n]) for n in use if n in preview)
        _print_preview(preview, out)
        if doc.get('ignored'):
            out(f"Ignored (unknown sections): {', '.join(doc['ignored'])}")
        if dry_run:
            out("Dry run: nothing written.")
            return EXIT_OK
        error = check_writable()
        if error:
            raise TransferError(error)
        watch = FileWatch(_target_files(doc, use))
        result = apply_import(cfg, doc, modes=modes, sections=use, who='CONSOLE ' + _console_user())
        not_written = watch.not_written() if result.get('sections') else []
        if not_written:
            raise TransferError('not written (see log): {}'.format(', '.join(not_written)))
    except (TransferError, OSError, KeyError, TypeError, ValueError) as ex:
        out(f"Import failed: {ex}")
        logger.error(f"Console-Cfg: import failed: {ex}")
        return EXIT_ERROR
    if result.get('backup'):
        out(f"Backup of the old configuration: {result['backup']}")
    out(f"Imported: {', '.join(result.get('sections', []))}")
    for line in result.get('refused') or ():
        out(f"Not taken: {line}")       # automation rules (GPIO, unknown port, schema), R41
    logger.info(f"Console-Cfg: imported {', '.join(result.get('sections', []))} from {filename}"
                f" (backup {result.get('backup') or '-'})")
    return EXIT_OK
