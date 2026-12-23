"""
Release the ports of a PoPT started with --start-blocked, without GUI (R44, SKIZZE_R44_FREIGABE_START_BLOCKED,
KOORDINATION>PLAN-HEADLESS-26).

    python3 PoPT.py --release-ports            # PoPT runs (--nogui --start-blocked): asks when the station opens
    python3 PoPT.py --release-ports --yes      # without the question (service scripts)

Unlike the other console tools this one runs while PoPT runs: it needs the running PoPT (data/popt.lock held by
another process, core/instance_lock.popt_running) and writes nothing of the configuration. It only puts a request
file into data/ through DEV-Core's core/release_request (0600, O_EXCL, no symlink followed). The core takes it in its
tasker while the start block holds (checks owner, mode and age, deletes it, then port_manager.unblock_all_ports()
and the audit line).
After the release the saved incoming mode of the security center applies - not "open". Nothing goes over radio,
PRP or web (the security section is LOCAL_ONLY); only who can write to data/ can release.

If the core does not take the request within WAIT_S (not started with --start-blocked, ports already released,
an older PoPT), the tool deletes it again: no request is left lying for a later start.

Exit codes: 0 released, 2 not released (PoPT not running, not confirmed, not taken, data/ not writable).
No Tk dependency, stdlib only (Python >= 3.8). Imported by PoPT.py only.
"""
import os
import sys
import time

from cfg.logger_config import logger
from core import release_request

EXIT_OK = 0
EXIT_ERROR = 2

REQUEST_NAME = release_request.REQUEST_NAME
WAIT_S = 6.0                            # the tasker looks every 2 s: three chances
POLL_S = 0.2

NOT_RUNNING = ("Ports not released: PoPT is not running on this data directory. Start it with --nogui "
               "(without --start-blocked the ports are released at the start)")
NOTE_OPENS = ("note: the saved incoming mode is 'allow': after the release every port takes new connections")
NO_TERMINAL = "Ports not released: no terminal to confirm, give --yes"
NOT_CONFIRMED = "Ports not released: not confirmed"
PENDING = "Ports not released: a release request is already waiting (data/{}); try again in a few seconds"
NOT_TAKEN = ("Ports not released: PoPT did not take the request within {:.0f} s (not started with "
             "--start-blocked, ports already released, or an older PoPT). Request removed.")


def _saved_mode() -> str:
    """ the incoming mode saved in the configuration (what applies after the release); unreadable -> 'ignore' """
    try:
        from cfg.popt_config import POPT_CFG
        from core.security.incoming import norm_mode
        return norm_mode(POPT_CFG.get_security_cfg().get('incoming_mode'))
    except Exception as ex:
        logger.warning(f"Console-Release: saved incoming mode not readable: {ex!r}")
        return 'ignore'


def _running(running=None) -> bool:
    """ True if another process holds data/popt.lock (the running PoPT); never takes or writes the lock """
    if running is None:
        from core.instance_lock import popt_running as running
    return bool(running())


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


def _remove_request(path: str) -> bool:
    """ delete our request if it is still there (never through a link). False: it was gone already, the core took
        it at the last moment """
    try:
        return release_request.remove_request(path)
    except OSError as ex:
        logger.error(f"Console-Release: request not removed: {ex!r}")
        return True


def run_release_ports(yes=False, out=print, stdin=None, ask=input, running=None, wait_s=WAIT_S,
                      sleep=time.sleep, clock=time.monotonic) -> int:
    if not _running(running):
        out(NOT_RUNNING)
        return EXIT_ERROR
    mode = _saved_mode()
    if not _confirmed(mode, yes, out, stdin, ask):
        return EXIT_ERROR
    path = release_request.request_path()
    try:
        release_request.write_request(by='console', path=path)
    except FileExistsError:
        out(PENDING.format(REQUEST_NAME))
        return EXIT_ERROR
    except OSError as ex:
        out(f"Ports not released: data/{REQUEST_NAME} not written ({ex.strerror or ex})")
        return EXIT_ERROR
    deadline = clock() + max(0.0, wait_s)
    while os.path.lexists(path):
        if clock() >= deadline:
            if not _remove_request(path):
                break
            out(NOT_TAKEN.format(wait_s))
            if os.path.lexists(path):
                out(f"note: data/{REQUEST_NAME} could not be removed, delete it by hand (see log)")
            logger.warning("Console-Release: request not taken by PoPT")
            return EXIT_ERROR
        sleep(POLL_S)
    # taken = removed by the core; it removes a request it refuses too (only with a broken data/, see its log)
    out(f"Ports released (PoPT took the request, see its log): the saved incoming mode '{mode}' applies"
        + ('' if mode == 'allow' else ' - the ports still take no new connections (security center)'))
    logger.info(f"Console-Release: ports released by request, saved incoming mode {mode}")
    return EXIT_OK
