"""
A further station without GUI (Luecken-Audit H5, KOORDINATION>CLI-70, CORE>CLI-10).

    python3 PoPT.py --add-station MD1ABC-7 --cli NODE --port 0          # NODE station on port 0
    python3 PoPT.py --add-station MD1ABC-8 --cli BOX --port 0,1 --name Box
    python3 PoPT.py --add-station MD1ABC-9 --cli NODE --dry-run         # only shows what would happen

--cli is required (NODE, BOX or SYSOP). With --port the call joins the station calls of these
existing ports; without --port the station exists but no port answers for it yet. An existing
station is never changed. Runs instead of the start and exits; stop PoPT first (instance lock).
The --setup counterpart (--setup --cli NODE) is in core/console_setup.py.

Imported by PoPT.py only (local console, never over the air, Telnet or Web). No Tk dependency,
stdlib only (Python >= 3.8).
"""
from cfg.cfg_fnc import is_safe_call_dirname
from cfg.constant import CFG_data_path, CFG_MAIN_data_file, CFG_usertxt_path, CLI_TYP_BOX, CLI_TYP_NODE, \
    CLI_TYP_SYSOP
from cfg.default_config import getNew_station_cfg
from cfg.logger_config import logger
from core.console_files import check_writable, FileWatch
from fnc.ax25_fnc import validate_ax25Call

EXIT_OK    = 0
EXIT_ERROR = 2

# --cli word -> stat_parm_cli (whitelist; argparse has the same choices)
CLI_CHOICES = {'NODE': CLI_TYP_NODE, 'BOX': CLI_TYP_BOX, 'SYSOP': CLI_TYP_SYSOP}
SAVE_TIMEOUT_S = 10


def cli_typ(word):
    """ 'node' -> CLI_TYP_NODE; None for an unknown word """
    return CLI_CHOICES.get(str(word or '').strip().upper())


def clean_call(call) -> str:
    return str(call or '').strip().upper()


def parse_ports(text, port_cfgs: dict) -> list:
    """ '0,1' -> [0, 1] (existing ports only, no doubles). Raises ValueError with a short text """
    ports = []
    for part in str(text or '').split(','):
        part = part.strip()
        if not part:
            continue
        if not part.isdigit():
            raise ValueError(f"port '{part}' is not a number")
        port_id = int(part)
        if port_id not in port_cfgs:
            known = ', '.join(str(p) for p in sorted(port_cfgs)) or 'none'
            raise ValueError(f"port {port_id} does not exist (ports: {known})")
        if port_id not in ports:
            ports.append(port_id)
    return ports


def _audit_fnc():
    """ DEV-Security's core.security.audit_file.audit_offline (looked up at run time) """
    try:
        from core.security.audit_file import audit_offline
    except ImportError:
        return None
    return audit_offline


def _audit(call: str, cli: str, ports) -> bool:
    """ CORE>CLI-10 point 6: audit_offline('console', 'add_station', ...). Never raises, no secrets. """
    fnc = _audit_fnc()
    if fnc is None:
        logger.error(f"Console-Station: no audit archive (core.security.audit_file missing): add_station {call}")
        return False
    try:
        return bool(fnc('console', 'add_station', call=call, by='console', cli=cli,
                        ports=','.join(str(p) for p in ports)))
    except Exception as ex:     # noqa: BLE001 - the audit never stops the change (like console_access)
        logger.warning(f"Console-Station: audit line not written ({type(ex).__name__})")
        return False


def _station_file(call: str) -> str:
    return f'{CFG_data_path}{CFG_usertxt_path}{call}/stat{call}.popt'


def run_add_station(cfg, call, cli=None, name='', ports='', dry_run=False, out=print, regio='') -> int:
    """ --add-station CALL --cli NODE|BOX|SYSOP [--name N] [--port ID[,ID]] [--regio H-ADR] [--dry-run] -> 0 / 2
        GCV-106: BOX sets the BBS call (= CALL, if none is set) and the region (--regio) too """
    call = clean_call(call)
    if not validate_ax25Call(call) or not is_safe_call_dirname(call):
        out(f"Station not added: invalid call '{call}'")
        return EXIT_ERROR
    typ = cli_typ(cli)
    if typ is None:
        out(f"Station not added: --cli is needed, one of {', '.join(CLI_CHOICES)}")
        return EXIT_ERROR
    from bbs import bbs_console_box as box
    regio, error = box.check(regio)
    if regio and typ != CLI_TYP_BOX:
        error = '--regio only goes with --cli BOX'
    if error:
        out(f"Station not added: {error}")
        return EXIT_ERROR
    if cfg.get_stat_CFG_fm_call(call):
        out(f"Station not added: {call} is already set up (nothing changed)")
        return EXIT_ERROR
    try:
        port_ids = parse_ports(ports, cfg.get_port_CFGs())
    except ValueError as ex:
        out(f"Station not added: {ex}")
        return EXIT_ERROR
    name = str(name or '').replace('\n', '').replace('\r', '').strip()[:30]
    cli_word = next(k for k, v in CLI_CHOICES.items() if v == typ)
    where = f"ports {', '.join(str(p) for p in port_ids)}" if port_ids else 'no port yet'
    if dry_run:
        out(f"Dry run: would add station {call} ({cli_word}), {where}. Nothing changed.")
        return EXIT_OK
    error = check_writable()
    if error:
        out(f"Station not added: {error}")
        return EXIT_ERROR

    stat_cfg = getNew_station_cfg()
    stat_cfg['stat_parm_Call'] = call
    stat_cfg['stat_parm_Name'] = name
    stat_cfg['stat_parm_cli']  = typ
    port_files = [f'{CFG_data_path}port{p}.popt' for p in port_ids]
    is_box = typ == CLI_TYP_BOX
    main_files = [CFG_data_path + CFG_MAIN_data_file] if is_box else []      # GCV-106: bbs_main
    watch = FileWatch([_station_file(call)] + port_files + main_files)
    if not cfg.set_stat_CFG_fm_conf(stat_cfg):
        out("Station not added: configuration refused")
        return EXIT_ERROR
    for port_id in port_ids:
        if not cfg.add_station_call_to_port(port_id, call):
            # partial roll back on purpose (CORE>CLI-11): ports added before keep the call in memory only;
            # save_PORT_CFG_to_file does not run and the process ends. Saving ports here would need a full undo.
            cfg.del_stat_CFG_fm_call(call)
            out(f"Station not added: port {port_id} refused the call")
            return EXIT_ERROR
    if port_ids:
        cfg.save_PORT_CFG_to_file()
    notes = box.set_box(cfg, call, regio) if is_box else []
    if is_box:
        cfg.save_MAIN_CFG_to_file()
    flushed = cfg.flush_saves(SAVE_TIMEOUT_S)
    missing = watch.not_written()
    if missing or not flushed:
        out(f"Station {call}: not all files written ({', '.join(missing) or 'save queue'}), see log")
        logger.error(f"Console-Station: {call} not completely written: {', '.join(missing) or 'save queue'}")
        return EXIT_ERROR
    audited = _audit(call, cli_word, port_ids)
    out(f"Station {call} added ({cli_word}), {where}." +
        ('' if port_ids else ' No port answers for it yet: add it to a port in the GUI (port settings).') +
        ('' if audited else ' Note: audit line not written (see log).'))
    for note in notes:
        out(f"Note: {note}")
    logger.info(f"Console-Station: station {call} ({cli_word}) added, {where}")
    return EXIT_OK
