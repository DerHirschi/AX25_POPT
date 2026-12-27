"""
Remote GUI (R71, KOORDINATION GUI-437): the menu item "Connect to a remote PoPT …" of a running local PoPT starts a
second process `PoPT --remote` - the local core and its window run on unchanged, nothing of them is stopped.

The same program as the running one: the exe (sys.frozen) starts itself with --remote; from the sources the Python
running PoPT starts PoPT.py of this tree. Working folder: the one of this PoPT (the data paths are relative; the exe
changes into its own folder by itself). POSIX: a session of its own, so the remote window lives on when the local
PoPT ends.
"""
import os
import subprocess
import sys

from cfg.logger_config import logger

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCRIPT = os.path.join(ROOT, 'PoPT.py')
ARG = '--remote'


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
    if os_name != 'nt':
        kw['start_new_session'] = True
    try:
        popen(argv, **kw)
    except (OSError, ValueError) as ex:
        logger.warning(f'Remote GUI: the remote window did not start ({type(ex).__name__}: {ex})')
        return False
    logger.info('Remote GUI: remote window started as its own process (the local PoPT runs on)')
    return True
