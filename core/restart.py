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


def restart_argv(frozen=None, executable=None, argv=None) -> list:
    """ command line for the new start: the same program, the same options """
    frozen = getattr(sys, 'frozen', False) if frozen is None else frozen
    executable = executable or sys.executable
    argv = list(sys.argv if argv is None else argv)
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
