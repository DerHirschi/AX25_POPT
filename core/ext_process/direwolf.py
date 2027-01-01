"""
Dire Wolf profile for the external process manager (DEV-Direwolf, stage 1).

Stage 1 (user decision P-14): the user brings an own direwolf.conf. PoPT only
starts, stops and shows it, it never changes the file (conf_mode 'own', factory value).
Stage 2 (user N64): conf_mode 'popt' - PoPT writes the conf from cfg['gen']
(core/ext_process/direwolf_conf.py); a file not made by PoPT is never overwritten. PoPT reads the conf to
  * find the KISS TCP port (KISSPORT, Dire Wolf default 8001) for the
    readiness probe and the KISSTCP port of PoPT,
  * warn about double functions (Dire Wolf digipeats/beacons/igates while
    PoPT does too -> frames sent twice, risk R7),
  * list GPIO pins used for PTT (clash with the PoPT GPIO tool).

Instance config (plain dict, later stored by DEV-Config under 'ext_process'):
    name         unique id, [A-Za-z0-9_-], max 32
    profile      'direwolf'
    exe          absolute path of the direwolf program
    conf         absolute path of the user's direwolf.conf (stage 1: anywhere, e.g. ~/direwolf.conf)
    extra_args   list of str, appended verbatim (no shell)
    kiss_port    0 = from the conf, else the TCP port to probe
    autostart    start with PoPT
    restart      restart after a crash
    ready_timeout  s, wait for the KISS port (1-120)
    restart_backoff  waits before restart 1, 2, ... (s, 1-8 values, the last repeats)
    restart_max    give up after this many restarts ...
    restart_window ... within this time (s)
    stop_timeout   s, terminate -> kill (1-30)
    conf_mode    'own' (conf above, only read) or 'popt' (generated, see direwolf_conf.py)
    gen          values of the generated conf (conf_mode 'popt'), direwolf_conf.GEN_DEFAULTS

Security (PLAN §3.5.4): paths and arguments only from local config/GUI, never
from remote (PRP/CLI may only start/stop/show status). No shell, no sudo.

No Tk dependency, stdlib only (Python >= 3.8).
"""
import os
import stat
from typing import List, Optional, Tuple

from core.ext_process import direwolf_conf as dwc
from core.ext_process import direwolf_gen as dwg
from core.ext_process.direwolf_gen import (  # noqa: F401  (moved there, CONFIG-94; the names stay here)
    PROFILE, DW_DEFAULT_KISSPORT, DW_DEFAULT_AGWPORT, DW_PORT_BUSY_LINE, DW_BASE_ARGS, DW_QUIET_DECODE_ARGS,
    DW_TX_CONFIRM_ARGS, DW_TX_CONFIRM_NEW, DW_TX_KEYWORDS, FORBIDDEN_EXE, NAME_RE, new_instance_cfg,
    DirewolfConfInfo, _int, parse_conf, build_argv)
from core.ext_process.tx_confirm import has_tx_lines  # noqa: F401
from core.ext_process.manager import (ExtProcessSpec, READY_TIMEOUT, RESTART_BACKOFF, RESTART_MAX,  # noqa: F401
                                      RESTART_WINDOW, STOP_TIMEOUT, check_ready_timeout,
                                      check_restart_params)


def read_conf(path: str, max_bytes: int = 1024 * 1024) -> Tuple[Optional[DirewolfConfInfo], str]:
    """ (info, error). The conf is only read, never written (stage 1). """
    try:
        with open(path, 'rb') as f:
            data = f.read(max_bytes + 1)
    except OSError as ex:
        return None, f"direwolf.conf not readable: {ex}"
    if len(data) > max_bytes:
        return None, "direwolf.conf too large"
    return parse_conf(data.decode('utf-8', errors='replace')), ''


def exe_write_risk(exe: str, name: str = os.name) -> Tuple[List[str], List[str]]:
    """ (errors, warnings) POSIX: a program anyone may change is never started (with autostart PoPT would run
        whatever a local user put there, DEV-Security SECURITY>DIREWOLF-3); a folder anyone may write to without
        the sticky bit (the program could be swapped) is a warning. The link and its target are both checked.
        Windows: mode bits say nothing about this, no check. """
    errors, warnings = [], []
    if name == 'nt':
        return errors, warnings
    try:
        if os.stat(exe).st_mode & stat.S_IWOTH:
            errors.append(f"exe: anyone may change the program (world writable): {exe}")
        folders = []
        for path in (exe, os.path.realpath(exe)):
            folder = os.path.dirname(os.path.abspath(path))
            if folder not in folders:
                folders.append(folder)
        for folder in folders:
            mode = os.stat(folder).st_mode
            if mode & stat.S_IWOTH and not mode & stat.S_ISVTX:
                warnings.append(f"exe: anyone may write to the folder of the program (it could be swapped): "
                                f"{folder}")
    except OSError as ex:
        errors.append(f"exe: {ex}")
    return errors, warnings


# Windows starts a program by its ending (CreateProcess: .exe/.com, a batch file through cmd); os.access(X_OK) is
# True there for every file that exists, so the ending is the check (Win VM R84, CORE-320)
WIN_EXE_ENDINGS = ('.exe', '.com', '.bat', '.cmd')


def _exe_files(exe: str, name: str = os.name) -> Tuple[List[str], List[str]]:
    """ (errors, warnings) of the program file: there, executable, nobody else may change it """
    if not os.path.isfile(exe):
        return [f"exe: file not found: {exe}"], []
    if name == 'nt':
        if os.path.splitext(exe)[1].lower() not in WIN_EXE_ENDINGS:
            return [f"exe: not executable: {exe}"], []
    elif not os.access(exe, os.X_OK):
        return [f"exe: not executable: {exe}"], []
    return exe_write_risk(exe, name)


class _CoreFiles:
    """ the file checks of check_instance_cfg on this computer (names looked up at call time: tests patch them) """
    @staticmethod
    def real_name(exe: str) -> str:
        return os.path.basename(os.path.realpath(exe))

    @staticmethod
    def exe(exe: str):
        return _exe_files(exe)

    @staticmethod
    def conf(path: str):
        return read_conf(path)


def check_instance_cfg(cfg: dict, check_files: bool = True) -> Tuple[List[str], List[str], Optional[DirewolfConfInfo]]:
    """ (errors, warnings, conf info). Errors block the start. check_files=False: only the values
        (direwolf_gen.check_instance_cfg) """
    from core.ext_process import dw_version
    return dwg.check_instance_cfg(cfg, files=_CoreFiles if check_files else None,
                                  version=dw_version.of(cfg.get('name', '')) if isinstance(cfg, dict) else None)


def prepare_instance(cfg: dict, data_path: Optional[str] = None, port_cfg=None) -> Tuple[dict, List[str]]:
    """ Before build_spec (core takes over a checked config): in conf_mode 'popt' write the
        generated conf and return a copy with 'conf' set to it and '_conf_key' (content digest).
        port_cfg (port init): TXDELAY/PERSIST/SLOTTIME/TXTAIL/FULLDUP from its KISS parameters
        (PRIO 39 D1), so a change in the KISS window reaches the conf too.
        ('own': cfg unchanged.) Errors = not loaded. """
    if cfg.get('conf_mode', dwc.CONF_MODE_OWN) != dwc.CONF_MODE_POPT:
        return cfg, []
    gen = dwc.with_port_kiss(cfg['gen'], port_cfg) if port_cfg is not None else cfg['gen']
    text = dwc.build_conf(gen, cfg['kiss_port'])
    path = dwc.gen_conf_path(cfg['name'], data_path)
    err = dwc.write_conf(path, text)
    if err:
        return cfg, [err]
    out = dict(cfg)
    out['gen'] = gen
    out['conf'] = path
    out['_conf_key'] = dwc.conf_digest(text)
    return out, []


def resolve_kiss_port(cfg: dict, info: Optional[DirewolfConfInfo]) -> Optional[int]:
    kp = cfg.get('kiss_port', 0)
    if kp:
        return int(kp)
    if info is not None:
        return info.kiss_port
    return DW_DEFAULT_KISSPORT


def build_spec(cfg: dict, info: Optional[DirewolfConfInfo] = None) -> ExtProcessSpec:
    """ ExtProcessSpec for the manager. Call check_instance_cfg() first. """
    conf = cfg['conf']
    port = resolve_kiss_port(cfg, info)
    return ExtProcessSpec(
        name=cfg['name'],
        argv=build_argv(cfg),
        profile=PROFILE,
        cwd=os.path.dirname(conf) or None,
        ready_host='127.0.0.1',
        ready_port=port,
        ready_timeout=float(cfg.get('ready_timeout', READY_TIMEOUT)),
        autostart=bool(cfg.get('autostart', False)),
        restart=bool(cfg.get('restart', True)),
        restart_backoff=cfg.get('restart_backoff', RESTART_BACKOFF),
        restart_max=cfg.get('restart_max', RESTART_MAX),
        restart_window=cfg.get('restart_window', RESTART_WINDOW),
        stop_timeout=cfg.get('stop_timeout', STOP_TIMEOUT),
        conf_key=cfg.get('_conf_key', ''),
        need_files=(conf,),         # without it Dire Wolf starts with its defaults (default sound card)
        start_fail_lines=(DW_PORT_BUSY_LINE.format(port=port),) if port else (),
    )
