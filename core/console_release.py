"""
Release the ports of a PoPT started with --start-blocked, without GUI (R44, SKIZZE_R44_FREIGABE_START_BLOCKED,
KOORDINATION>PLAN-HEADLESS-26).

    python3 PoPT.py --release-ports            # PoPT runs (--nogui --start-blocked): asks when the station opens
    python3 PoPT.py --release-ports --yes      # without the question (service scripts)

Unlike the other console tools this one runs while PoPT runs: it needs the running PoPT (data/popt.lock held by
another process) and writes nothing of the configuration. It only puts a request file into data/
(REQUEST_FILE, 0600, O_EXCL, no symlink followed). The core takes it in its tasker while the start block holds
(DEV-Core: checks owner, mode and age, deletes it, then port_manager.unblock_all_ports() and the audit line).
After the release the saved incoming mode of the security center applies - not "open". Nothing goes over radio,
PRP or web (the security section is LOCAL_ONLY); only who can write to data/ can release.

The core removes a request only when it takes it; a refused one (e.g. written by another user than PoPT's, sudo)
stays (DEV-Core e33d34b92). So "file gone" means released, and a refusal never looks like a success (B-0318,
SECURITY>PLAN-HEADLESS-19): if the request is still there after WAIT_S (refused, not started with --start-blocked,
ports already released, an older PoPT), the tool deletes it and exits with 2 - no request is left for a later start.
Windows: no owner and mode check of the request (DEV-Core), so whoever may write to data/ can release.

Exit codes: 0 released, 2 not released (PoPT not running, not confirmed, not taken, data/ not writable).
No Tk dependency, stdlib only (Python >= 3.8). Imported by PoPT.py only.
"""
import json
import os
import signal
import stat
import sys
import time

from cfg.constant import CFG_data_path
from cfg.logger_config import logger

EXIT_OK = 0
EXIT_ERROR = 2

REQUEST_NAME = 'release_ports.req'      # agreed with DEV-Core (tasker side)
WAIT_S = 6.0                            # the tasker looks every 2 s: three chances
POLL_S = 0.2

NOT_RUNNING = ("Ports not released: PoPT is not running on this data directory. Start it with --nogui "
               "(without --start-blocked the ports are released at the start)")
WRONG_USER = ("Ports not released: PoPT runs as another user (owner of data/popt.lock) - run --release-ports "
              "as that user (PoPT refuses a request of another owner)")
NOTE_OPENS = ("note: the saved incoming mode is 'allow': after the release every port takes new connections")
NO_TERMINAL = "Ports not released: no terminal to confirm, give --yes"
NOT_CONFIRMED = "Ports not released: not confirmed"
PENDING = "Ports not released: a release request is already waiting (data/{}); try again in a few seconds"
STALE = ("Ports not released: data/{} has been lying there for {:.0f} s - most likely refused by PoPT (see its log) "
         "or left by an aborted call. Delete it, then try again")
NOT_TAKEN = ("Ports not released: PoPT did not take the request within {:.0f} s - refused (e.g. written by "
             "another user than PoPT's, see the PoPT log), not started with --start-blocked, ports already released "
             "or an older PoPT. Request removed.")


def request_path() -> str:
    return CFG_data_path + REQUEST_NAME


def _saved_mode() -> str:
    """ the incoming mode saved in the configuration (what applies after the release); unreadable -> 'ignore' """
    try:
        from cfg.popt_config import POPT_CFG
        from core.security.incoming import norm_mode
        return norm_mode(POPT_CFG.get_security_cfg().get('incoming_mode'))
    except Exception as ex:
        logger.warning(f"Console-Release: saved incoming mode not readable: {ex!r}")
        return 'ignore'


def _running(lock_cls=None) -> bool:
    """ True if another process holds data/popt.lock (the running PoPT) """
    if lock_cls is None:
        from core.instance_lock import InstanceLock as lock_cls
    lock = lock_cls()
    if lock.acquire(wait=0.0):
        lock.release()
        return False
    return True


def _other_user() -> bool:
    """ POSIX: True if this process is not the owner of data/popt.lock, the user PoPT runs as (DEV-Core CORE-32:
        the core would refuse the request after 6 s). Unknown (no lock file, Windows): False, the core decides. """
    if os.name != 'posix':
        return False
    from core.instance_lock import LOCK_FILE
    try:
        return os.lstat(CFG_data_path + LOCK_FILE).st_uid != os.geteuid()
    except OSError:
        return False


def _confirmed(mode, yes, out, stdin, ask) -> bool:
    """ opening the station (saved mode 'allow') needs 'y' at the terminal or --yes """
    if yes or mode != 'allow':
        return True
    out(NOTE_OPENS)
    stream = stdin if stdin is not None else sys.stdin
    if not (hasattr(stream, 'isatty') and stream.isatty()):
        out(NO_TERMINAL)
        return False
    try:
        answer = ask("Release the ports and take new connections? [y/N] ")
    except (EOFError, KeyboardInterrupt):
        answer = ''
    if str(answer).strip().lower() in ('y', 'yes', 'j', 'ja'):
        return True
    out(NOT_CONFIRMED)
    return False


def write_request(path: str, by: str = 'console') -> None:
    """ create the request: new file only (O_EXCL), never through a symlink, owner only. Raises OSError. """
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0)
    fd = os.open(path, flags, 0o600)
    try:
        os.write(fd, (json.dumps({'by': by, 'time': int(time.time()), 'pid': os.getpid()}) + '\n').encode())
    finally:
        os.close(fd)


def _remove_request(path: str) -> bool:
    """ delete our request if it is still there (a regular file, no symlink). False: it was gone already, the core
        took it at the last moment """
    try:
        if stat.S_ISREG(os.lstat(path).st_mode):
            os.remove(path)
        return True
    except FileNotFoundError:
        return False
    except OSError as ex:
        logger.error(f"Console-Release: request {path} not removed: {ex!r}")
        return True


def _age(path: str, wall) -> float:
    try:
        return max(0.0, wall() - os.lstat(path).st_mtime)
    except OSError:
        return 0.0


def _wait(path, wait_s, sleep, clock) -> bool:
    """ True when the core took the request (file gone), False when it is still there after wait_s (removed) """
    deadline = clock() + max(0.0, wait_s)
    while os.path.lexists(path):
        if clock() >= deadline:
            return not _remove_request(path)      # gone at the last moment: taken
        sleep(POLL_S)
    return True


def _term_raises():
    """ SIGTERM during the wait raises SystemExit, so the request is removed; None if not possible here """
    def handler(_sig, _frame):
        raise SystemExit(EXIT_ERROR)
    try:
        return signal.signal(signal.SIGTERM, handler)
    except (ValueError, OSError, AttributeError):    # not the main thread, or no SIGTERM: Ctrl-C still works
        return None


def _term_restore(old) -> None:
    if old is None:
        return
    try:
        signal.signal(signal.SIGTERM, old)
    except (ValueError, OSError):
        logger.warning("Console-Release: SIGTERM handler not restored")


def run_release_ports(yes=False, out=print, stdin=None, ask=input, lock_cls=None, wait_s=WAIT_S,
                      sleep=time.sleep, clock=time.monotonic, wall=time.time) -> int:
    if not _running(lock_cls):
        out(NOT_RUNNING)
        return EXIT_ERROR
    if _other_user():
        out(WRONG_USER)
        return EXIT_ERROR
    mode = _saved_mode()
    if not _confirmed(mode, yes, out, stdin, ask):
        return EXIT_ERROR
    path = request_path()
    try:
        write_request(path)
    except FileExistsError:
        age = _age(path, wall)
        # another request: never removed here, it is not ours (SECURITY>PLAN-HEADLESS-20)
        out(STALE.format(REQUEST_NAME, age) if age > wait_s else PENDING.format(REQUEST_NAME))
        return EXIT_ERROR
    except OSError as ex:
        out(f"Ports not released: data/{REQUEST_NAME} not written ({ex.strerror or ex})")
        return EXIT_ERROR
    old_term = _term_raises()
    try:
        taken = _wait(path, wait_s, sleep, clock)
    except BaseException:
        # Ctrl-C or SIGTERM while waiting: our own request must not stay (a refused one would block the next call)
        _remove_request(path)
        raise
    finally:
        _term_restore(old_term)
    if not taken:
        out(NOT_TAKEN.format(wait_s))
        if os.path.lexists(path):
            out(f"note: data/{REQUEST_NAME} could not be removed, delete it by hand (see log)")
        logger.warning("Console-Release: request not taken by PoPT")
        return EXIT_ERROR
    out(f"Ports released (PoPT took the request): the saved incoming mode '{mode}' applies"
        + ('' if mode == 'allow' else ' - the ports still take no new connections (security center)'))
    out("PoPT log: 'ports released by --release-ports' (a PoPT restart during the wait also removes the request)")
    logger.info(f"Console-Release: ports released by request, saved incoming mode {mode}")
    return EXIT_OK
