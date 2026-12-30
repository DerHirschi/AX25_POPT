"""
Remote GUI (R71, KOORDINATION GUI-437): the menu item "Connect to a remote PoPT …" of a running local PoPT starts a
second process `PoPT --remote` - the local core and its window run on unchanged, nothing of them is stopped.

The same program as the running one: the exe (sys.frozen) starts itself with --remote; from the sources the Python
running PoPT starts PoPT.py of this tree. Working folder: the one of this PoPT (the data paths are relative; the exe
changes into its own folder by itself). POSIX: a session of its own, so the remote window lives on when the local
PoPT ends. Windows (KOORDINATION R72): a process group of its own and no console (CREATE_NEW_PROCESS_GROUP |
DETACHED_PROCESS), stdin/stdout/stderr to DEVNULL - started from the sources in a console, Ctrl+C or closing that
console no longer ends the remote window (the windowed exe has no console anyway). Checked on the Windows VM at the
exe build (doc/exe/exe_bau.md).
"""
import os
import subprocess
import sys

from cfg.logger_config import logger

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCRIPT = os.path.join(ROOT, 'PoPT.py')
ARG = '--remote'
# subprocess has them only on Windows: the values of the Win32 API
CREATE_NEW_PROCESS_GROUP = getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0x00000200)
DETACHED_PROCESS = getattr(subprocess, 'DETACHED_PROCESS', 0x00000008)


def remote_argv(frozen=None, executable=None, script=SCRIPT) -> list:
    frozen = getattr(sys, 'frozen', False) if frozen is None else frozen
    executable = executable or sys.executable
    if frozen:
        return [executable, ARG]
    return [executable, script, ARG]


def launch(popen=None, os_name=None, frozen=None, executable=None, cwd=None) -> bool:
    """ starts the remote GUI process; False (logged) when it could not start """
    popen = subprocess.Popen if popen is None else popen
    os_name = os.name if os_name is None else os_name
    argv = remote_argv(frozen, executable)
    kw = {'close_fds': True, 'cwd': cwd or os.getcwd()}
    if os_name == 'nt':
        kw['creationflags'] = CREATE_NEW_PROCESS_GROUP | DETACHED_PROCESS
        kw.update(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        kw['start_new_session'] = True
    try:
        popen(argv, **kw)
    except (OSError, ValueError) as ex:
        logger.warning(f'Remote GUI: the remote window did not start ({type(ex).__name__}: {ex})')
        return False
    logger.info('Remote GUI: remote window started as its own process (the local PoPT runs on)')
    return True
