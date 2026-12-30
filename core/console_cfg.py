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
import re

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


def _pipes_path_refused(doc, use) -> set:
    """ CORE-266 (E13.88): keys of the pipes of the file whose TX/RX path breaks the path rule (cfg_transfer, the
    same rule as every other way that stores a pipe) """
    from cfg.cfg_transfer import _pipes_against_path_rule
    pipes = ((doc.get('sections') or {}).get('pipes') or {}).get('pipe_cfgs') if 'pipes' in use else None
    return _pipes_against_path_rule(pipes) if isinstance(pipes, dict) else set()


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


def _audit_export(user: str, sections: list) -> bool:
    """ one audit line for a console export with secrets (SECURITY-264 S1, as the facade's cfg.export): the sections
    and the flag, never the path or a value. Never raises, never stops the export (the file is written). """
    fnc = _audit_fnc()
    try:
        ok = bool(fnc('console', 'cfg_export', call=user, by='console', sections=','.join(sections)[:120],
                      with_secrets=True, strip_addresses=False)) if fnc else False
    except Exception as ex:     # noqa: the audit never undoes the export
        ok = False
        logger.warning(f"Console-Cfg: audit line not written ({type(ex).__name__})")
    if not ok:
        logger.error("Console-Cfg: export with secrets not in the audit archive")
    return ok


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
    if with_secrets:
        _audit_export(_console_user(), list(doc['sections'].keys()))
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
            pipes_refused = _pipes_path_refused(doc, use)       # CORE-266: never taken, not asked
            for key in sorted(pipes_refused):
                out(f"Pipe {str(key)[:64]}: TX/RX file outside data/pipe/<id>/ - refused, the local values stay.")
            pipes_asked = [q for info in preview.values() for q in info.get('pipe_questions') or ()
                           if q[0] not in pipes_refused]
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


# ---------------------------------------------------------------------------
# --set-cfg PATH VALUE / --get-cfg PATH (R43, gap list LUECKEN_CONFIG_KANDIDAT, KOORDINATION>CONFIG-53)
#
#     python3 PoPT.py --get-cfg port_cfgs.0.parm_axip_watch            # value (or subtree) as JSON
#     python3 PoPT.py --set-cfg net_inventory.keep_link_d 365 --dry-run   # shows old -> new, writes nothing
#     python3 PoPT.py --set-cfg planner_cfg.catchup once
#
# Only one field with a schema entry (cfg/schema), outside the local only sections, not runtime, not a secret
# (--set-password) and not a local field (listener, program, path: LOCAL_FIELDS). The value is read by the type of
# the schema entry and checked like in the settings; a list as JSON ([...]) or comma separated.
SAVE_WAIT_S = 10
VALUE_MAX = 4096        # characters of a --set-cfg value (SECURITY>CONFIG-26 SOLL 6)
_PATH_PART = re.compile(r'^[A-Za-z0-9_-]+\Z')     # one part of a path: key, port id or call (SOLL 5)
# R78 audit A7 (KOORDINATION>CORE-167): fields of a local only section the sysop at this console may set (he is the
# local sysop, as with --import-cfg --local): the FTP passive data ports - taken by another program, the passive
# mode is repaired without editing a file. Each one by its exact path; checked and audited like every --set-cfg
CONSOLE_LOCAL_SETTABLE = frozenset(('ft_cfg.ftp_pasv_ports',))


def _show(value) -> str:
    import json
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
    except (TypeError, ValueError):
        return repr(value)


def _masked(value, path=()):
    """ copy of value with every secret (schema SECRET_KEY on a dict key, or a secret schema entry) as MASK """
    from cfg import cfg_schema
    if isinstance(value, dict):
        out = {}
        for key, sub in value.items():
            sub_path = path + (str(key),)
            secret = (isinstance(key, str) and bool(cfg_schema.SECRET_KEY.search(key))) or \
                cfg_schema.is_secret('.'.join(sub_path))
            out[key] = cfg_schema.MASK if secret and sub not in ('', None) else _masked(sub, sub_path)
        return out
    if isinstance(value, (list, tuple)):
        return [_masked(sub, path) for sub in value]
    return value


def _error_text(error) -> str:
    """ (string key, params) of cfg_schema.validate in English """
    from fnc.str_fnc import get_strTab
    key, params = error
    text = get_strTab(key, 1, warning=False)
    try:
        return text.format(*params)
    except (IndexError, KeyError, ValueError):
        return f"{key} {params}"


def set_refused(path) -> str:
    """ '' if --set-cfg may write path, else the reason (English) """
    from cfg import cfg_schema
    from cfg.schema import LOCAL_FIELDS, LOCAL_ONLY_SECTIONS, is_local_field, section_of
    parts = str(path).split('.')
    if len(parts) < 2 or not all(_PATH_PART.match(part) for part in parts):
        return 'a path is key.key... (letters, digits, _ and -), like port_cfgs.0.parm_T1_hold_total'
    section = section_of(path)
    if str(path) in CONSOLE_LOCAL_SETTABLE and cfg_schema.find(path) is not None:
        return ''
    if section in LOCAL_ONLY_SECTIONS:
        return f"'{section}' is set in the GUI or with its own console tool (local only section)"
    if any(is_local_field(part, LOCAL_FIELDS.get(section, ())) for part in str(path).split('.')[1:]):
        return 'a local field (listener, program, file or device): set it in the GUI or with --import-cfg --local'
    if cfg_schema.is_runtime_path(path):
        return 'runtime data, PoPT sets it itself'
    if cfg_schema.is_secret(path) or cfg_schema.SECRET_KEY.search(str(path).split('.')[-1]):
        return 'a secret: use --set-password or the GUI (never on the command line)'
    entry = cfg_schema.find(path)
    if entry is None:
        return 'no settings field (schema) with this path; --get-cfg shows the values'
    if entry['secret']:
        return 'a secret: use --set-password or the GUI (never on the command line)'
    return ''


def parse_value(entry: dict, text):
    """ text of the command line -> value for cfg_schema.validate: by the type of the schema entry (a text field
    stays text, also 'true' or '123'); a list as JSON list or comma separated ('' = empty list) """
    import json
    text = str(text)
    if entry['type'] != 'list':
        return text
    stripped = text.strip()
    if stripped.startswith('['):
        try:
            value = json.loads(stripped)
        except ValueError as ex:
            raise ValueError(f'not a JSON list: {ex}')
        if not isinstance(value, list):
            raise ValueError('not a JSON list')
        return value
    return [part.strip() for part in stripped.split(',') if part.strip()] if stripped else []


def _section_value(cfg, top):
    import copy
    return copy.deepcopy(cfg.get_port_CFGs() if top == 'port_cfgs' else cfg.get_CFG_by_key(top))


def _write_section(cfg, top: str, value, path_parts) -> list:
    """ stores the changed section through its own setter (like the remote admin); returns the files to watch """
    from cfg.constant import CFG_MAIN_data_file
    if top == 'port_cfgs':
        port_id = int(path_parts[1])
        if not cfg.set_port_CFG_fm_id(port_id, value[port_id]):
            raise ValueError('port configuration refused')
        cfg.save_PORT_CFG_to_file()
        return [f'{CFG_data_path}port{port_id}.popt']
    setters = {'log_cfg': 'set_logging_cfg', 'rx_echo_cfg': 'set_rx_echo_cfg', 'converse': 'set_converse_cfg',
               'cli_alias': 'set_cli_alias_cfg', 'ft_cfg': 'set_ft_cfg'}     # ft_cfg: normalized (A7)
    if top in setters:
        getattr(cfg, setters[top])(value)
    else:
        cfg.set_CFG_by_key(top, value)
    cfg.save_MAIN_CFG_to_file()
    return [CFG_data_path + CFG_MAIN_data_file]


def opening_warnings(top: str, old_section, new_section, path: str, old, new) -> list:
    """ SECURITY>CONFIG-26 MUSS 2: plain warnings when the change opens something (the import warnings of V1:
    switches and trust lists of IMPORT_LOCAL_PATHS/IMPORT_NEVER_SWITCHED_ON, node opened ...), plus an allow_* or
    guest switch that goes on and a block list that gets shorter """
    from cfg.cfg_transfer import local_warning_kinds
    leaf = str(path).split('.')[-1]
    blocking = 'block' in leaf.lower()
    warnings = [text for _kind, text in local_warning_kinds({top: old_section}, {top: new_section})
                if not (blocking and text.startswith('List widened'))]
    if new is True and old is not True and (leaf.startswith('allow') or 'guest' in leaf.lower()):
        warnings.append(f'Switched on: {path}')
    if blocking and isinstance(new, (list, tuple)) and isinstance(old, (list, tuple)):
        removed = [item for item in old if item not in new]
        if removed:
            warnings.append(f'Protection list shortened: {path} (-{len(removed)})')
    return list(dict.fromkeys(warnings))


def _audit_set(user: str, path: str, old, new, opening=False) -> bool:
    fnc = _audit_fnc()
    try:
        ok = bool(fnc('console', 'cfg_set', call=user, by='console', path=str(path)[:AUDIT_VALUE_MAX],
                      old=_show(old)[:AUDIT_VALUE_MAX], new=_show(new)[:AUDIT_VALUE_MAX],
                      opening=1 if opening else 0)) if fnc else False
    except Exception as ex:     # noqa: the audit never undoes the change
        ok = False
        logger.warning(f"Console-Cfg: audit line not written ({type(ex).__name__})")
    if not ok:
        logger.error(f"Console-Cfg: --set-cfg {path} not in the audit archive")
    return ok


def get_cfg(cfg, path, out=print) -> int:
    """ --get-cfg PATH: value or subtree as JSON, secrets masked; rc 2 for an unknown path """
    from cfg import cfg_schema
    path = str(path or '').strip()
    parts = path.split('.')
    if not path or not all(_PATH_PART.match(part) for part in parts):
        out("--get-cfg: give a path like port_cfgs.0.parm_T1_hold_total")
        return EXIT_ERROR
    top = parts[0]
    value = _section_value(cfg, top)
    if value is None:
        out(f"--get-cfg: unknown section '{top}'")
        return EXIT_ERROR
    found, value = cfg_schema.get_path({top: value}, path)
    if not found:
        out(f"--get-cfg: {path} not found")
        return EXIT_ERROR
    secret = cfg_schema.is_secret(path) or bool(cfg_schema.SECRET_KEY.search(parts[-1]))
    shown = cfg_schema.MASK if secret and value not in ('', None) else _masked(value, tuple(parts))
    entry = cfg_schema.find(path)
    out(f"{path} = {_show(shown)}")
    if entry is not None:
        note = set_refused(path)
        out(f"  {cfg_schema.label(path)} ({entry['type']}" +
            (f", {entry['range'][0]}..{entry['range'][1]}" if entry.get('range') else '') + ')' +
            (f" - not settable here: {note}" if note else ''))
    return EXIT_OK


def set_cfg(cfg, path, text, dry_run=False, out=print) -> int:
    """ --set-cfg PATH VALUE [--dry-run]: one field, checked by the schema; shows 'path: old -> new' """
    from cfg import cfg_schema
    path = str(path or '').strip()

    def refuse(reason):
        out(f"--set-cfg {path}: not changed: {reason}")
        logger.warning(f"Console-Cfg: --set-cfg {path[:120]} refused: {reason}")
        return EXIT_ERROR

    refused = set_refused(path) if path else 'give a path like port_cfgs.0.parm_T1_hold_total'
    if refused:
        return refuse(refused)
    text = str(text)
    if len(text) > VALUE_MAX:
        return refuse(f'value longer than {VALUE_MAX} characters')
    if any(ord(char) < 32 or ord(char) == 127 for char in text):
        return refuse('control characters in the value')
    parts = path.split('.')
    top = parts[0]
    section = _section_value(cfg, top)
    parent_found, parent = cfg_schema.get_path({top: section}, '.'.join(parts[:-1]))
    if not parent_found or not isinstance(parent, dict):
        return refuse(f"{'.'.join(parts[:-1])} does not exist")
    leaf = cfg_schema._child_key(parent, parts[-1])
    if leaf not in parent:
        return refuse(f"{path} does not exist here (only existing settings are changed)")
    entry = cfg_schema.find(path)
    try:
        value = parse_value(entry, text)
    except ValueError as ex:
        return refuse(str(ex))
    ok, new, error = cfg_schema.validate(path, value)
    if not ok:
        return refuse(_error_text(error))
    old = parent.get(leaf)
    if isinstance(old, tuple) and isinstance(new, list):
        new = tuple(new)
    if old == new:
        out(f"{path}: {_show(old)} (unchanged, nothing written)")
        return EXIT_OK
    import copy
    old_section = copy.deepcopy(section)
    parent[leaf] = new
    warnings = opening_warnings(top, old_section, section, path, old, new)
    for line in warnings:
        out(f"WARNING: {line}")
    if dry_run:
        out(f"Dry run: {path}: {_show(old)} -> {_show(new)}. Nothing changed.")
        return EXIT_OK
    error = check_writable()
    if error:
        return refuse(error)
    if top == 'port_cfgs':
        parts[1] = cfg_schema._child_key(section, parts[1])
    from cfg.constant import CFG_MAIN_data_file
    files = ([f'{CFG_data_path}port{parts[1]}.popt'] if top == 'port_cfgs'
             else [CFG_data_path + CFG_MAIN_data_file])
    watch = FileWatch(files)
    try:
        _write_section(cfg, top, section, parts)
    except (ValueError, OSError, KeyError, TypeError) as ex:
        out(f"--set-cfg {path}: not stored: {ex}")
        logger.error(f"Console-Cfg: --set-cfg {path} not stored: {ex!r}")
        return EXIT_ERROR
    flushed = cfg.flush_saves(SAVE_WAIT_S)
    missing = watch.not_written()
    if missing or not flushed:
        out(f"--set-cfg {path}: not written ({', '.join(missing) or 'save queue'}), see log")
        logger.error(f"Console-Cfg: --set-cfg {path} not written: {', '.join(missing) or 'save queue'}")
        return EXIT_ERROR
    audited = _audit_set(_console_user(), path, old, new, opening=bool(warnings))
    restart = ' - takes effect with the next PoPT start'
    out(f"{path}: {_show(old)} -> {_show(new)}{restart}" + ('' if audited else ' (audit line not written, see log)'))
    logger.info(f"Console-Cfg: --set-cfg {path} changed")
    return EXIT_OK
