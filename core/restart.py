"""
Restart of PoPT (bug hunt 'Windows paths', KOORDINATION 22.12.; before: PRP admin called os.execl() itself).

PoPTCore.request_restart(by) asks for a normal end (close_popt: data saved, ports and links closed); PoPT.py
ends with RESTART_RC and then
- runs as a service (systemd sets INVOCATION_ID): ends with RESTART_RC, the service manager starts PoPT again
  (popt.service: RestartForceExitStatus=RESTART_RC);
- else starts itself again: POSIX os.execv (same PID), Windows a new process via subprocess.Popen (it quotes
  paths with spaces; os.exec* on Windows does not) and the old one ends.
The new command line fits the start: frozen exe '<exe> <args>', script '<python> <abs script> <args>' (before,
the exe got its own path as an extra argument and argparse ended the restart with rc 2).
No Tk dependency, stdlib only (Python >= 3.8).
"""
import os
import subprocess
import sys

RESTART_RC = 4      # exit code: 'restart requested' (EXIT_CODES_HELP, popt.service)


def under_service(env=None) -> bool:
    """ started by systemd (a unit sets INVOCATION_ID for its processes) """
    env = os.environ if env is None else env
    return bool(env.get('INVOCATION_ID'))


# options of a running PoPT that the new start keeps (name -> number of values). Everything else is left out
# (bug hunt 22.12.): --setup --call ... ran the console setup again on every restart - it overwrote the station
# data changed since (also by remote admin) or waited at the terminal for input, and PoPT never came back.
# Console tools never reach a running PoPT, so nothing of theirs is lost.
RESTART_KEEP = {'--nogui': 0, '--start-blocked': 0, '--heartbeat': 1, '--no-prompt': 0}

# N200 (user, KOORDINATION): a restart never asks for the start choice (local or remote session, gui/remote_connect/
# start_choice.py) - the new start gets START_LOCAL; the menu "end the station and start a remote session" asks
# for REMOTE_START instead (core.restart remote=True). Only the intention, never a profile or a password.
START_LOCAL = '--start-local'
REMOTE_START = '--remote-start'
_NEXT = [START_LOCAL]


def next_start(remote: bool = False):
    """ what the next restart of this process starts with: the start choice on the remote login, else local """
    _NEXT[:] = [REMOTE_START if remote else START_LOCAL]


def next_args(argv=()) -> list:
    """ the argument for the new start after restart_argv() (argv: its result; PoPT.restart_if_requested): one of
        START_LOCAL / REMOTE_START, never both; nothing for a start without GUI (--nogui) or with --start-blocked
        (both start this station without a choice anyway - DEV-Core OK N200 b, d). A service restart never gets here
        (PoPT.restart_if_requested returns RESTART_RC first, N200 a). """
    if '--nogui' in argv or '--start-blocked' in argv:
        return []
    return [_NEXT[0]]


def run_options(args) -> list:
    """ the options of RESTART_KEEP from a command line (argparse abbreviations written out), in their order """
    args, kept, i = list(args), [], 0
    while i < len(args):
        token = str(args[i])
        name, eq, value = token.partition('=')
        names = [opt for opt in RESTART_KEEP if len(name) > 2 and opt.startswith(name)] \
            if name.startswith('--') else []
        i += 1
        if len(names) != 1:
            continue
        opt = names[0]
        if not RESTART_KEEP[opt]:
            if not eq:
                kept.append(opt)
        elif eq:
            kept.append(f'{opt}={value}')
        elif i < len(args):
            kept += [opt, str(args[i])]
            i += 1
    return kept


def restart_argv(frozen=None, executable=None, argv=None) -> list:
    """ command line for the new start: the same program, its run options (RESTART_KEEP) only """
    frozen = getattr(sys, 'frozen', False) if frozen is None else frozen
    executable = executable or sys.executable
    argv = list(sys.argv if argv is None else argv)
    argv = argv[:1] + run_options(argv[1:])
    if frozen:
        return [executable] + argv[1:]
    script = os.path.abspath(argv[0]) if argv and argv[0] else ''
    return [executable, script] + argv[1:] if script else [executable] + argv[1:]


def relaunch(argv, os_name=None, execv=None, popen=None) -> bool:
    """ Starts argv as the new PoPT. POSIX: does not return when it works. Windows: True when the new process
        runs (the caller ends then). Raises OSError when the start fails. """
    os_name = os.name if os_name is None else os_name
    if os_name == 'nt':
        popen = subprocess.Popen if popen is None else popen
        popen(list(argv), close_fds=True)
        return True
    execv = os.execv if execv is None else execv
    execv(argv[0], list(argv))
    return True
