"""
PRIO 104 K1 (was PRIO 77): what the host allows the PoPT user - for warnings when the shell is switched on
(SECURITY>PRP-23 KANN-A, SECURITY>PRP-29 KANN-2). A shell runs as the PoPT user; if that user is root, may use
sudo without a password or is in a group that gives root by a detour, the shell is root. Tk-free; never raises.
"""
import logging
import os
import subprocess
import sys

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

ROOT_LIKE_GROUPS = ('sudo', 'wheel', 'adm', 'docker', 'disk')
SUDO_TIMEOUT_S = 3


def is_linux() -> bool:
    return sys.platform.startswith('linux')


def is_macos() -> bool:
    return sys.platform == 'darwin'


def platform_ok() -> bool:
    """ PRIO 104 K-1: Linux, and macOS (same POSIX code, untested there); never Windows """
    return is_linux() or is_macos()


def is_root() -> bool:
    try:
        return os.geteuid() == 0
    except AttributeError:          # no geteuid (Windows): no Unix root; the shell refuses anyway (platform)
        return False


def root_like_groups() -> list:
    """ names of the groups of this process that give root by a detour """
    try:
        import grp
        names = {grp.getgrgid(gid).gr_name for gid in os.getgroups()}
    except Exception as ex:
        log_throttled(logger, logging.INFO, ('prp_shell_groups', type(ex).__name__),
                      f"PRP shell: groups not readable ({type(ex).__name__})")
        return []
    return sorted(names & set(ROOT_LIKE_GROUPS))


def sudo_without_password() -> bool:
    """ True when 'sudo -n true' works (no password asked); any error or timeout: False """
    try:
        res = subprocess.run(['sudo', '-n', 'true'], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, timeout=SUDO_TIMEOUT_S, close_fds=True)
        return res.returncode == 0
    except (OSError, subprocess.SubprocessError):   # no sudo or it hangs: nothing to warn about
        return False


def privilege_warnings(check_sudo=True) -> list:
    """ [(string key, argument)] for the settings: empty = nothing to warn. check_sudo=False skips 'sudo -n true'
    (each call of it may write auth.log / mail root when the user is not in sudoers, SECURITY>PRP-31 NIT-2) """
    if not platform_ok():
        return [('prp_sh_warn_linux', '')]
    out = [('prp_sh_warn_macos', '')] if is_macos() else []      # K-1: allowed, but untested there
    if is_root():
        out.append(('prp_sh_warn_root', ''))
    if check_sudo and sudo_without_password():
        out.append(('prp_sh_warn_sudo', ''))
    groups = root_like_groups()
    if groups:
        out.append(('prp_sh_warn_groups', ', '.join(groups)))
    return out
