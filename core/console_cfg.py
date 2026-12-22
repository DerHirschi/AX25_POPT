"""
Configuration export/import without GUI (Headless S0a).

Main use: set up the station and its ports on a PC with GUI, export there
(Settings or PoPT.py --export-cfg), copy the file to the server and import it there:

    python3 PoPT.py --import-cfg popt_export.json --dry-run     # show what would change
    python3 PoPT.py --import-cfg popt_export.json               # import (backup first)
    python3 PoPT.py --import-cfg popt_export.json --local       # also the local fields, asks first (V1)

--local (V1, headless gap report): the sysop at the console of this computer is the same as at the GUI, so the
import may also set the fields a foreign file never sets (programs, listeners, protection, paths). Only at a
terminal, every such field is shown (old -> new, secrets masked) with plain warnings, then one question; the
remote commands (PRP RUN_COMMAND) get a question of their own. No --yes. web allow_plain never. Audit line
through DEV-Security's audit_offline (PoPT is not running).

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
YES = ('yes', 'ja')     # the answer that takes the local fields; anything else stops
AUDIT_VALUE_MAX = 200   # characters of one audit detail value (core.security.audit_file.AUDIT_MAX_VALUE)


def _audit_list(items, limit=AUDIT_VALUE_MAX) -> str:
    """ 'a,b,c' cut to limit with '+n' for the rest """
    out = ''
    for index, item in enumerate(items):
        rest = len(items) - index - 1
        part = (',' if out else '') + str(item)
        if len(out) + len(part) + (len(f',+{rest}') if rest else 0) > limit:
            return out + (',' if out else '') + f'+{len(items) - index}'
        out += part
    return out


def _is_tty(stream) -> bool:
    return hasattr(stream, 'isatty') and bool(stream.isatty())


def _audit_fnc():
    """ DEV-Security's core.security.audit_file.audit_offline; None where it is missing """
    try:
        from core.security.audit_file import audit_offline
    except ImportError:
        return None
    return audit_offline


def _audit_local(user: str, sections: list, local: int, remote_cmds: bool, backup: bool, pipes='', fields=(),
                 warn=()) -> bool:
    """ one audit line for a console import with local fields; never raises, never a value (pipes: only
    'key:backend'; fields: the changed config paths without values; warn: the warning kinds,
    SECURITY>CONFIG-22 C) """
    fnc = _audit_fnc()
    try:
        ok = bool(fnc('console', 'cfg_import_local', call=user, by='console', sections=','.join(sections)[:120],
                      local=local, remote_cmds=bool(remote_cmds), backup=bool(backup), pipes=pipes,
                      fields=_audit_list(list(fields)), warn=','.join(sorted(set(warn))))) if fnc else False
    except Exception as ex:     # noqa: the audit never undoes the import
        ok = False
        logger.warning(f"Console-Cfg: audit line not written ({type(ex).__name__})")
    if not ok:
        logger.error("Console-Cfg: import with local fields not in the audit archive")
    return ok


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
        for line in info.get('weaker') or ():
            out(f"WARNING (taken, check it): {line}")      # weaker security rules, node opened to unknown stations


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


def _show_local(preview, key, out) -> int:
    count = 0
    for name, info in preview.items():
        for path, before, after in info.get(key) or ():
            out(f"    {path}: {before} -> {after}")
            count += 1
    return count


def _ask(ask, question) -> bool:
    try:
        return str(ask(question)).strip().lower() in YES
    except (EOFError, KeyboardInterrupt):
        return False


def import_cfg(cfg, filename, sections=None, replace=False, dry_run=False, out=print, local=False, ask=input,
               stdin=None) -> int:
    if local and not dry_run:
        import sys
        if not _is_tty(sys.stdin if stdin is None else stdin):
            out("Import failed: --local only at a terminal (it asks before every local field)")
            logger.error("Console-Cfg: --local import refused, no terminal")
            return EXIT_ERROR
    remote_cmds = False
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
        preview = preview_import(cfg, doc, modes=modes, sections=use, local=local)
        preview = type(preview)((n, preview[n]) for n in use if n in preview)
        _print_preview(preview, out)
        if doc.get('ignored'):
            out(f"Ignored (unknown sections): {', '.join(doc['ignored'])}")
        n_local = n_cmds = 0
        pipes_asked, pipes_refused = [], set()
        if local:
            out("Local fields from the file (a normal import keeps the local value):")
            n_local = _show_local(preview, 'local_changes', out)
            if not n_local:
                out("    none")
            for name, info in preview.items():
                for line in info.get('warnings') or ():
                    out(f"WARNING: {line}")
            if any(info.get('remote_cmd_changes') for info in preview.values()):
                out("Remote commands from the file (PRP RUN_COMMAND, asked separately):")
                n_cmds = _show_local(preview, 'remote_cmd_changes', out)
            pipes_asked = [q for info in preview.values() for q in info.get('pipe_questions') or ()]
            for _key, text in pipes_asked:
                out(f"ASKED SEPARATELY: {text}")
        if dry_run:
            out("Dry run: nothing written.")
            return EXIT_OK
        if n_local and not _ask(ask, f"Take these {n_local} local field(s)? Type 'yes': "):
            out("Stopped: nothing written.")
            return EXIT_ERROR
        if n_cmds:
            remote_cmds = _ask(ask, "Take the remote commands too? Type 'yes': ")
            if not remote_cmds:
                out("Remote commands: the local values stay.")
        for key, text in pipes_asked:
            if not _ask(ask, f"{text}. Take it? Type 'yes': "):
                pipes_refused.add(key)
                out(f"Pipe {key}: the local values stay.")
        error = check_writable()
        if error:
            raise TransferError(error)
        watch = FileWatch(_target_files(doc, use))
        result = apply_import(cfg, doc, modes=modes, sections=use, who='CONSOLE ' + _console_user(), local=local,
                              remote_cmds=remote_cmds, pipes_refused=pipes_refused)
        not_written = watch.not_written() if result.get('sections') else []
        if not_written:
            raise TransferError('not written (see log): {}'.format(', '.join(not_written)))
    except (TransferError, OSError, KeyError, TypeError, ValueError) as ex:
        out(f"Import failed: {ex}")
        logger.error(f"Console-Cfg: import failed: {ex}")
        return EXIT_ERROR
    if local and result.get('sections'):
        pipes = cfg.get_CFG_by_key('pipe_cfgs') if 'pipes' in result['sections'] else {}
        taken = ','.join('{}:{}'.format(key, (pipes.get(key) or {}).get('pipe_parm_backend'))
                         for key, _text in pipes_asked if key not in pipes_refused)
        fields, warn = [], []
        for info in preview.values():
            fields += [path for path, _b, _a in info.get('local_changes') or ()
                       if not any(path.startswith(f'pipe_cfgs.{key}.') for key in pipes_refused)]
            if remote_cmds:
                fields += [path for path, _b, _a in info.get('remote_cmd_changes') or ()]
            warn += [kind for kind in info.get('warn_kinds') or () if kind != 'remote_cmds' or remote_cmds]
        if not _audit_local(_console_user(), result['sections'], n_local, remote_cmds, result.get('backup'),
                            pipes=taken, fields=fields, warn=warn):
            out("Note: the import is not in the audit archive (see log).")
    if result.get('backup'):
        out(f"Backup of the old configuration: {result['backup']}")
    out(f"Imported: {', '.join(result.get('sections', []))}")
    for line in result.get('refused') or ():
        out(f"Not taken: {line}")       # automation rules (GPIO, unknown port, schema), R41
    logger.info(f"Console-Cfg: imported {', '.join(result.get('sections', []))} from {filename}"
                f" (backup {result.get('backup') or '-'})")
    return EXIT_OK
