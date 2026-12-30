"""
Logging setup of PoPT (log guide: AGENTS/wissen/LOG_LEITFADEN.md, doc/specs/logging.txt).

Files in data/logs/:
    popt<yymmdd-HHMM>.log       main log, one per start, rotated by size (popt….log.1 …)
    log_book<yymmdd>.log        log book (connections), not in the main log
    bbs<yymmdd>.log             BBS log; WARNING and above also in the main log
    admin<yymmdd>.log           PRP admin log; WARNING and above also in the main log
    netrom_traffic<yymmdd>.log  NET/ROM traffic (does not propagate)
    routing.log, security.log   own writers (core/routing/debug_log.py, core/security/f2b_log.py)

Main log line: '2026-12-19 21:08:29.839 INFO     [MainThread] PoPT popt_config:118: text'
(DEBUG: 'module.function:line'). The level names stay the full logging names: the PRP admin
log module filters on them. Logger names stay 'PoPT', 'BBS', 'PRP-Admin', 'Logbook',
'NetRomTraffic': the PRP log stream maps exactly these names.

Importing this module does nothing but define (CONFIG-86, R58): no folder, no file, no handler, no hook - the
loggers below exist without handlers. setup_logging() opens the log files, installs the handlers and the exception
hooks and writes the banner, in this order and with the same lines as the import did before. Every start path
calls it first, right after the working folder (PoPT.py, the setup wizard, the MQTT test client; tests/__init__.py
for the tests); the core start and the GUI call it again as a safety net (a second call does nothing).
"""

import os
import re
import tarfile
import time
import logging
import logging.handlers
from datetime import datetime

from cfg.constant import DEBUG_LOG, CFG_logging_path, CFG_data_path, CONSOLE_LOG, BBS_DEBUG_LOG
from cfg.log_files import (PrivateFileHandler, PrivateRotatingFileHandler, handler_at_start, open_private,
                           secure_log_dir)



# POPT_LOG_LEVEL=DEBUG|INFO|WARNING overrides DEBUG_LOG without editing the source
# (debugging on a foreign host). Thread names are always logged: PoPT runs many threads.
_env_level = os.environ.get('POPT_LOG_LEVEL', '').strip().upper()
_debug = DEBUG_LOG if _env_level not in ('DEBUG', 'INFO', 'WARNING') else _env_level == 'DEBUG'
LOG_DATEFMT = '%Y-%m-%d %H:%M:%S'
LOG_FORMAT = ('%(asctime)s.%(msecs)03d %(levelname)-8s [%(threadName)s] %(name)s '
              '%(module)s:%(lineno)d: %(message)s')
LOG_FORMAT_DEBUG = ('%(asctime)s.%(msecs)03d %(levelname)-8s [%(threadName)s] %(name)s '
                    '%(module)s.%(funcName)s:%(lineno)d: %(message)s')
if _debug:
    log_level = logging.DEBUG
    log_format = LOG_FORMAT_DEBUG
else:
    log_level = logging.WARNING if _env_level == 'WARNING' else logging.INFO
    log_format = LOG_FORMAT


f_mode = 'a'


class _LogState:
    """ what setup_logging() and the start prune set (made at the first use: importing this module holds nothing) """
    def __init__(self):
        self.setup_app = ''             # who called setup_logging() first ('' = not set up yet)
        self.lg_msg = []                # folders setup_logging() created
        self.log_modes_fixed = 0        # log files/folders setup_logging() set to owner-only
        self.f_name = ''                # the main log file of this start
        self.main_log_handler = None
        self.handlers = {}              # name of the side file handler -> handler (log book, BBS ...)
        self.main_limits = {}           # apply_logging_cfg() before setup_logging(): used for the main handler
        self.upgrade_archive = None     # prune_logs_at_start packed: (count, archive file name), guiMain note


_STATE = {}


def _st() -> _LogState:
    # dict.setdefault is atomic: every thread gets the same object
    return _STATE.get('s') or _STATE.setdefault('s', _LogState())


# the module names of before CONFIG-86 (read only): lc.main_log_handler, from cfg.logger_config import f_name ...
_COMPAT = dict(SETUP_APP='setup_app', lg_msg='lg_msg', LOG_MODES_FIXED='log_modes_fixed', f_name='f_name',
               main_log_handler='main_log_handler', UPGRADE_ARCHIVE='upgrade_archive')
SIDE_HANDLERS = ('fileHandler', 'fileHandler_bbs', 'fileHandler_prp_admin', 'fileHandler_cmd', 'fileHandler_ft',
                 'fileHandler_aprs_bln', 'fileHandler_netrom')


def __getattr__(name):
    if name in _COMPAT:
        return getattr(_st(), _COMPAT[name])
    if name in SIDE_HANDLERS:
        return _st().handlers.get(name)
    raise AttributeError(f"module 'cfg.logger_config' has no attribute {name!r}")

# Loggers: names as above, the handlers come with setup_logging()
logger = logging.getLogger('PoPT')
LOG_BOOK = logging.getLogger('Logbook')
BBS_LOG = logging.getLogger('BBS')
PRP_ADMIN_LOG = logging.getLogger('PRP-Admin')
CMD_LOG = logging.getLogger('CmdLog')
FT_LOG = logging.getLogger('FileTransfer')
APRS_BLN_LOG = logging.getLogger('APRSBulletins')
NETROM_TRAFFIC_LOG = logging.getLogger('NetRomTraffic')
NETROM_TRAFFIC_LOG.propagate = False      # an own file only, never the main log

# Size limits and retention (config key 'logging', see getNew_logging_cfg / apply_logging_cfg)
LOG_LIMITS = dict(retention_days=(30, 1, 3650), max_mb=(20, 1, 1000), files=(5, 1, 50))
# interval of the periodic station dump in minutes (core/diag/station_dump.py, PRIO 65 D2c); kept apart from
# LOG_LIMITS, which the general settings tab shows as the log file limits
DUMP_LIMITS = dict(dump_min=(60, 5, 1440))
# log files that prune_old_logs may delete (own writers like routing.log/security.log rotate themselves)
LOG_PRUNE_PREFIXES = ('popt', 'popt-remote', 'log_book', 'bbs', 'admin', 'netrom_traffic', 'cmd', 'ft')
# switches in 'log_cfg' (bool, default)
LOG_SWITCHES = dict(cmd_log=True,       # CLI command log cmd<yymmdd>.log (written by cli/)
                    ft_log=False,       # FT protocol log ft<yymmdd>.log (ax25/ax25_ft/ft_log.py, D14)
                    dump_on=False)      # periodic station dump popt_dump.jsonl (PRIO 65 D2c, live tests)


def getNew_logging_cfg() -> dict:
    cfg = {key: limits[0] for key, limits in LOG_LIMITS.items()}
    cfg.update({key: limits[0] for key, limits in DUMP_LIMITS.items()})
    cfg.update(LOG_SWITCHES)
    return cfg


def normalize_logging_cfg(cfg) -> dict:
    out = getNew_logging_cfg()
    for key, (default, low, high) in list(LOG_LIMITS.items()) + list(DUMP_LIMITS.items()):
        try:
            out[key] = min(high, max(low, int((cfg or {}).get(key, default))))
        except (TypeError, ValueError):
            out[key] = default
    for key, default in LOG_SWITCHES.items():
        val = (cfg or {}).get(key, default)
        out[key] = val if isinstance(val, bool) else default
    return out


class _MainLogFilter(logging.Filter):
    """ Main log: the log book, the CLI command log, the FT protocol log and the APRS bulletin log have own files;
    BBS and PRP admin only
    from WARNING on (their complete logs have own files). A filter on the file handler, not propagate=False: the PRP
    log stream hangs at the root logger and needs these records. """
    def filter(self, record):
        if record.name in ('Logbook', 'CmdLog', 'FileTransfer', 'APRSBulletins'):
            return False
        if record.name in ('BBS', 'PRP-Admin'):
            return record.levelno >= logging.WARNING
        return True


def _formatter(fmt=None):
    return logging.Formatter(fmt or log_format, datefmt=LOG_DATEFMT)



def write_log_banner(handler=None):
    """ The PoPT ASCII banner once at the top of the main log file (each start, not after a rotation).
        Written to the file stream directly, not as a log record: no timestamp prefix (stays readable),
        not on the console (PoPT.py prints it there) and not in the PRP log stream (would go out over RF). """
    from cfg.constant import POPT_BANNER_LINES, VER
    handler = handler or _st().main_log_handler
    if handler is None:                 # setup_logging() not called: no log file
        return
    text = '\n'.join(POPT_BANNER_LINES + (f'Version: {VER}', '')) + '\n'
    handler.acquire()
    try:
        if handler.stream is None:
            handler.stream = handler._open()
        handler.stream.write(text)
        handler.flush()
    except (OSError, ValueError) as ex:
        logger.debug(f'Log banner not written: {ex}')
    finally:
        handler.release()


def _log_system_info():
    import platform
    import sys
    from cfg.constant import VER
    logger.info(f'PoPT {VER}, Python {sys.version.split()[0]}, {platform.platform()}, '
                f'log level {logging.getLevelName(log_level)}'
                f'{" (POPT_LOG_LEVEL)" if _env_level else ""}, pid {os.getpid()}, cwd {os.getcwd()}')


def _install_exception_hooks():
    """Uncaught exceptions of the main thread and of every other thread go into the log
    (with traceback) instead of only to stderr, which nobody sees on a foreign host."""
    import sys
    import threading

    def main_hook(exc_type, exc, tb):
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc, tb)
            return
        logger.critical('Uncaught exception', exc_info=(exc_type, exc, tb))

    def thread_hook(args):
        if args.exc_type is SystemExit:
            return
        name = args.thread.name if args.thread is not None else '?'
        logger.critical(f'Uncaught exception in thread {name}',
                        exc_info=(args.exc_type, args.exc_value, args.exc_traceback))

    sys.excepthook = main_hook
    threading.excepthook = thread_hook


def apply_logging_cfg(cfg) -> dict:
    """ Size limits of the main log from the config (key 'logging'); returns the normalized cfg. """
    cfg = normalize_logging_cfg(cfg)
    st = _st()
    st.main_limits.update(maxBytes=cfg['max_mb'] * 1024 * 1024, backupCount=cfg['files'] - 1)
    if st.main_log_handler is not None:
        st.main_log_handler.maxBytes = st.main_limits['maxBytes']
        st.main_log_handler.backupCount = st.main_limits['backupCount']
    return cfg


def _open_log_files() -> set:
    """ Base names of all log files a handler writes to right now (never delete those). """
    names = set()
    loggers = [logging.getLogger()] + [lg for lg in logging.root.manager.loggerDict.values()
                                       if isinstance(lg, logging.Logger)]
    for lg in loggers:
        for handler in lg.handlers:
            path = getattr(handler, 'baseFilename', None)
            if path:
                names.add(os.path.basename(path))
    return names


def _is_popt_log_base(base: str) -> bool:
    """ PoPT log names are prefix + date digits (popt261221-1430, ft261221): a digit must follow the prefix,
    so 'ft' does not catch foreign files like 'ftp_client.log'. """
    return any(base.startswith(p) and base[len(p):len(p) + 1].isdigit() for p in LOG_PRUNE_PREFIXES)


def _old_log_files(path: str, days: int, now: float = None):
    """ (names, error): PoPT log files (LOG_PRUNE_PREFIXES, *.log and rotated *.log.N) in path whose last change is
    older than days; files a handler has open are left out """
    limit = (time.time() if now is None else now) - days * 86400
    keep = _open_log_files()
    try:
        names = sorted(os.listdir(path))
    except OSError as ex:
        return [], ex
    old = []
    for name in names:
        base, _sep, suffix = name.partition('.log')
        if not _sep or not _is_popt_log_base(base) or (suffix and not suffix[1:].isdigit()):
            continue
        if name in keep:
            continue
        full = os.path.join(path, name)
        try:
            if os.path.isfile(full) and os.path.getmtime(full) < limit:
                old.append(name)
        except OSError:     # gone meanwhile: nothing to prune
            continue
    return old, None


def _retention(retention_days) -> int:
    return normalize_logging_cfg({'retention_days': retention_days})['retention_days'] \
        if retention_days is not None else LOG_LIMITS['retention_days'][0]


def prune_old_logs(retention_days=None, path: str = '', now: float = None) -> list:
    """ Deletes PoPT log files (LOG_PRUNE_PREFIXES, *.log and rotated *.log.N) whose last change
    is older than retention_days. Open log files are kept. Returns the deleted names. """
    path = path or CFG_logging_path
    days = _retention(retention_days)
    names, error = _old_log_files(path, days, now)
    if error is not None:
        logger.warning(f'Logs: cannot list {path}: {error}')
        return []
    deleted = []
    for name in names:
        try:
            os.remove(os.path.join(path, name))
            deleted.append(name)
        except OSError as ex:
            logger.warning(f'Logs: cannot delete {name}: {ex}')
    if deleted:
        logger.info(f'Logs: {len(deleted)} log files older than {days} days removed')
    return deleted


# ------------------------------------------------------------------ first start after a version change (audit U-4)
VERSION_MARK = '.popt_version'      # in the log folder: the PoPT version that pruned last
# prune_logs_at_start keeps (count, archive file name) in _st().upgrade_archive for the monitor note (guiMain)


def upgrade_archive_note(lang: int = 0) -> str:
    """ monitor line after start ('' if this start packed nothing) """
    archive = _st().upgrade_archive
    if not archive:
        return ''
    from fnc.str_fnc import get_strTab
    return get_strTab('cfg_log_upgrade_archived', lang).format(*archive)


def _archive_name(path: str, version: str) -> str:
    safe = re.sub(r'[^0-9A-Za-z._-]', '_', str(version)) or 'unknown'
    name = f'archiv_{safe}.tar.gz'
    if os.path.exists(os.path.join(path, name)):
        name = f'archiv_{safe}_{datetime.now().strftime("%y%m%d-%H%M%S")}.tar.gz'
    return name


PART_SUFFIX = '.part'               # an archive is written under this suffix and renamed when complete


def _drop_stale_parts(path: str):
    """ a start that was killed while packing (SIGTERM, power) left archiv_*.tar.gz.part: never a valid archive """
    try:
        names = os.listdir(path)
    except OSError:         # folder unreadable: the packing below reports it
        return
    for name in names:
        if name.startswith('archiv_') and name.endswith('.tar.gz' + PART_SUFFIX):
            try:
                os.remove(os.path.join(path, name))
                logger.info(f'Logs: incomplete archive {name} of an interrupted start removed')
            except OSError as ex:
                logger.warning(f'Logs: incomplete archive {name} not removed: {ex}')


def _pack(path: str, names: list, archive: str):
    """ tar.gz of the named files, owner-only (open_private). Written as <archive>.part and renamed when complete
    (CORE>LOGS-14): a killed start never leaves a half archive under the real name """
    full = os.path.join(path, archive)
    part = full + PART_SUFFIX
    try:
        with open_private(part, 'wb') as out:
            with tarfile.open(fileobj=out, mode='w:gz') as tar:
                for name in names:
                    tar.add(os.path.join(path, name), arcname=name, recursive=False)
        os.replace(part, full)
    except BaseException:
        try:
            os.remove(part)
        except OSError:     # nothing written or already gone
            pass
        raise


def prune_logs_at_start(retention_days=None, version: str = '', path: str = '', now: float = None) -> list:
    """ Once per start (core). On the first start after a version change (VERSION_MARK missing or different) the
    files the retention would delete are packed into archiv_<version>.tar.gz first - an upgrade from an old PoPT
    never deletes the log book, BBS or admin log without a copy (audit R42 U-4, decision KOORDINATION>LOGS-27).
    If packing fails nothing is deleted and the next start tries again. Returns the deleted names. """
    path = path or CFG_logging_path
    if not version:
        from cfg.constant import VER
        version = VER
    mark = os.path.join(path, VERSION_MARK)
    try:
        with open(mark, encoding='utf-8') as file:
            last = file.read().strip()
    except OSError:         # no mark yet: a fresh data folder or a PoPT from before the mark (2.127.11 and older)
        last = ''
    if last != version:
        _drop_stale_parts(path)
        names, error = _old_log_files(path, _retention(retention_days), now)
        if error is None and names:
            archive = _archive_name(path, version)
            # can take some seconds on a Pi with a big log book: say so first, it is not a hang (CORE>LOGS-14)
            logger.info(f'Logs: first start of {version}: packing {len(names)} old log files into {archive} '
                        f'before pruning ...')
            try:
                _pack(path, names, archive)
            except Exception as ex:     # disk full, no rights: keep the files, try again at the next start
                logger.warning(f'Logs: old log files not packed before pruning ({ex!r}), none deleted')
                return []
            _st().upgrade_archive = (len(names), archive)
            logger.info(f'Logs: first start of {version} (before: {last or "unknown"}): {len(names)} old log files '
                        f'packed into {archive} before pruning')
        try:
            with open_private(mark, 'w', encoding='utf-8') as file:
                file.write(version + '\n')
        except OSError as ex:
            logger.warning(f'Logs: version mark not written: {ex}')
    return prune_old_logs(retention_days, path, now)


def tk_report_callback_exception(exc_type, exc, tb):
    """Tk: errors in callbacks (main_win.report_callback_exception)."""
    logger.error('Tk callback exception', exc_info=(exc_type, exc, tb))


def setup_logging(app: str = 'popt') -> bool:
    """ Opens the log files, installs the handlers and the exception hooks, writes the banner (what the import of
    this module did before CONFIG-86). The first call does it, every later one returns False and changes nothing
    (no second handler after a restart of the core in the same GUI). Called in the main thread before the first
    thread, so it needs no lock; app ('gui', 'core', 'wizard', 'test' ...) is kept in SETUP_APP. app 'remote' (PoPT.py
    --remote) writes its main log as popt-remote<date-time>-<pid>.log. """
    st = _st()
    if st.setup_app:
        return False
    st.setup_app = app or 'popt'
    # Data
    if not os.path.exists(CFG_data_path):
        # KOORDINATION>GUI-317: two PoPT started at once in a new folder (two remote GUIs) - the other one may
        # create it between the check and this line
        os.makedirs(CFG_data_path, exist_ok=True)
        st.lg_msg.append(CFG_data_path)
    # Logging: logs hold calls and hosts - the folder 0700, every log file 0600, also those of older versions and
    # after a rotation (B-0481). Runs before the first handler opens a file; links are not followed
    # (cfg/log_files.py).
    log_dir_new = not os.path.lexists(CFG_logging_path)
    st.log_modes_fixed = secure_log_dir(CFG_logging_path)
    if log_dir_new:
        st.lg_msg.append(CFG_logging_path)
    # R71 (KOORDINATION, owner exception for DEV-Logs): the remote GUI (PoPT.py --remote) runs next to a local PoPT
    # in the same folder - its own main log, so two processes never rotate one file
    # KOORDINATION>CORE-247 (DEV-GUI): two remote GUIs started in one minute shared one file - seconds and the
    # pid in the name. The local name stays (one core per data folder; tools/station_eval.py reads it)
    if st.setup_app == 'remote':
        st.f_name = f"{CFG_logging_path}popt-remote{datetime.now().strftime('%y%m%d-%H%M%S')}-{os.getpid()}.log"
    else:
        st.f_name = f"{CFG_logging_path}popt{datetime.now().strftime('%y%m%d-%H%M')}.log"

    for name in ('matplotlib', 'chardet', 'aprslib', 'playsound', 'playsound3', 'gtts', 'urllib3', 'PIL'):
        logging.getLogger(name).setLevel(logging.WARNING)

    # a log file that cannot be opened is named once on stderr and the start goes on (CORE>LOGS-16 E3)
    main_log_handler = st.main_log_handler = handler_at_start(
        PrivateRotatingFileHandler, st.f_name, mode=f_mode,
        maxBytes=st.main_limits.get('maxBytes', LOG_LIMITS['max_mb'][0] * 1024 * 1024),
        backupCount=st.main_limits.get('backupCount', LOG_LIMITS['files'][0] - 1), encoding='utf-8')
    main_log_handler.setFormatter(_formatter())
    main_log_handler.addFilter(_MainLogFilter())
    logging.basicConfig(handlers=[main_log_handler], level=log_level)

    # PRIO 71 A2 (DEV-Statistik): cleaned ring of the newest warnings/errors for the events area of the statistics
    # window (core/statistics/log_ring.py). Level WARNING, fixed size, the text is cleaned before it is stored.
    try:
        from core.statistics.log_ring import install as _install_log_ring
        _install_log_ring()
    except Exception as _ring_ex:     # the statistics must never stop the logging
        logging.getLogger('PoPT').warning(f'Log ring for the statistics not installed: {_ring_ex!r}')

    if CONSOLE_LOG:
        stream_handler = logging.StreamHandler()
        stream_handler.setFormatter(_formatter())
        logger.addHandler(stream_handler)

    for el in st.lg_msg:
        # expected on the first start (as cfg_fnc, LOGS>CONFIG-9)
        logger.info(f'Directory {el} created (was missing)')
    if st.log_modes_fixed and not log_dir_new:
        logger.info(f'Logs: {st.log_modes_fixed} file(s)/folder(s) in {CFG_logging_path} set to owner-only '
                    f'(B-0481)')

    write_log_banner()
    _log_system_info()
    _install_exception_hooks()
    if st.setup_app != 'remote':
        _setup_side_logs(datetime.now().strftime('%y%m%d'))
    # else R71 (Testwache 89243af8e): PoPT.py --remote writes into the local data/logs only its popt-remote main
    # log - the log book, BBS, PRP-Admin, CLI ... logs belong to the station (its own core), not this window
    return True


def _setup_side_logs(dt_str: str):
    """ The files beside the main log (part of setup_logging, same handlers as before CONFIG-86) """
    keep = _st().handlers
    ###########################################
    # Log Book
    formatter = logging.Formatter('%(asctime)s - %(name)s: %(message)s')
    fileHandler = handler_at_start(PrivateFileHandler, f'{CFG_logging_path}log_book{dt_str}.log', mode='a',
                                   encoding='utf-8')
    fileHandler.setFormatter(formatter)
    keep['fileHandler'] = fileHandler
    LOG_BOOK.setLevel(logging.INFO)
    LOG_BOOK.addHandler(fileHandler)
    if CONSOLE_LOG:
        stream_handler = logging.StreamHandler()
        stream_handler.setFormatter(formatter)
        LOG_BOOK.addHandler(stream_handler)

    ###########################################
    # BBS Log, PRP-Admin Log
    for log, name in ((BBS_LOG, 'bbs'), (PRP_ADMIN_LOG, 'admin')):
        handler = handler_at_start(PrivateFileHandler, f'{CFG_logging_path}{name}{dt_str}.log', mode='a',
                                   encoding='utf-8')
        handler.setFormatter(logging.Formatter("%(asctime)s - %(levelname)s: %(message)s"))
        log.setLevel(logging.DEBUG if BBS_DEBUG_LOG else logging.INFO)
        log.addHandler(handler)
        if CONSOLE_LOG:
            stream_handler = logging.StreamHandler()
            stream_handler.setFormatter(logging.Formatter("%(asctime)s - %(levelname)s - %(name)s: %(message)s"))
            log.addHandler(stream_handler)
        keep['fileHandler_bbs' if log is BBS_LOG else 'fileHandler_prp_admin'] = handler

    ###########################################
    # CLI Command Log # one line per CLI command, written by cli/ (switch log_cfg['cmd_log'])
    # Not in the main log (_MainLogFilter) and not in the PRP log stream (unknown source name there).
    if not CMD_LOG.handlers:
        fileHandler_cmd = handler_at_start(PrivateFileHandler, f'{CFG_logging_path}cmd{dt_str}.log', mode='a',
                                           encoding='utf-8')
        keep['fileHandler_cmd'] = fileHandler_cmd
        fileHandler_cmd.setFormatter(logging.Formatter('%(asctime)s.%(msecs)03d %(levelname)-8s %(message)s',
                                                       datefmt=LOG_DATEFMT))
        CMD_LOG.setLevel(logging.INFO)
        CMD_LOG.addHandler(fileHandler_cmd)

    ###########################################
    # FT protocol log # trace of every file transfer, written by ax25/ax25_ft/ft_log.py (switch log_cfg['ft_log'],
    # off by default; agreed with DEV-Logs, LOGS>FILETRANSFER-2). Not in the main log (_MainLogFilter), not in
    # the PRP log stream (unknown source name there). delay=True: no file until a line is written.
    if not FT_LOG.handlers:
        fileHandler_ft = PrivateRotatingFileHandler(
            f'{CFG_logging_path}ft{dt_str}.log', mode='a', maxBytes=5 * 1024 * 1024, backupCount=3,
            encoding='utf-8', delay=True)
        keep['fileHandler_ft'] = fileHandler_ft
        fileHandler_ft.setFormatter(logging.Formatter('%(asctime)s.%(msecs)03d %(levelname)-8s %(message)s',
                                                      datefmt=LOG_DATEFMT))
        FT_LOG.setLevel(logging.INFO)
        FT_LOG.addHandler(fileHandler_ft)

    ###########################################
    # APRS bulletin log (PRIO 32 E9, APRS 1.0.1 ch. 14 'Logging'): replaced and expired lines of the bulletin
    # board, written by ax25aprs/aprs_sms.py through log_helpers.safe_text (agreed with DEV-Logs, LOGS>APRS-1).
    # Not in the main log (_MainLogFilter); delay=True: no file until a line is written. No switch: a few lines a
    # day. Owner-only file, also after a rollover (PrivateRotatingFileHandler, B-0481).
    if not APRS_BLN_LOG.handlers:
        fileHandler_aprs_bln = PrivateRotatingFileHandler(
            f'{CFG_logging_path}aprs_bulletins{dt_str}.log', mode='a', maxBytes=1024 * 1024, backupCount=3,
            encoding='utf-8', delay=True)
        keep['fileHandler_aprs_bln'] = fileHandler_aprs_bln
        fileHandler_aprs_bln.setFormatter(logging.Formatter('%(asctime)s.%(msecs)03d %(levelname)-8s %(message)s',
                                                            datefmt=LOG_DATEFMT))
        APRS_BLN_LOG.setLevel(logging.INFO)
        APRS_BLN_LOG.addHandler(fileHandler_aprs_bln)

    ###########################################
    # NetRom Traffic Log #
    if not NETROM_TRAFFIC_LOG.handlers:
        # delay=True: the file is only created when a line is written (no empty file per day; since NET/ROM
        # phase 2 nothing writes here - DEV-NetRom may add a raw traffic log again)
        fileHandler_netrom = PrivateFileHandler(f'{CFG_logging_path}netrom_traffic{dt_str}.log', mode='a',
                                                delay=True, encoding='utf-8')
        keep['fileHandler_netrom'] = fileHandler_netrom
        fileHandler_netrom.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
        NETROM_TRAFFIC_LOG.setLevel(logging.DEBUG)
        NETROM_TRAFFIC_LOG.addHandler(fileHandler_netrom)
    NETROM_TRAFFIC_LOG.propagate = False
