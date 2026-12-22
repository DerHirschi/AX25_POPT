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
import re
import stat
from typing import List, Optional, Tuple

from core.ext_process import direwolf_conf as dwc
from core.ext_process.tx_confirm import has_tx_lines
from core.ext_process.manager import (ExtProcessSpec, READY_TIMEOUT, RESTART_BACKOFF, RESTART_MAX,
                                      RESTART_WINDOW, STOP_TIMEOUT, check_ready_timeout,
                                      check_restart_params)

PROFILE = 'direwolf'

DW_DEFAULT_KISSPORT = 8001
DW_DEFAULT_AGWPORT  = 8000
# Dire Wolf 1.6 (measured on pi1): KISS port taken by another program -> 'Bind failed with error: 98', then this
# line with the port, and it runs on without a KISS port; PoPT would wait for ever. With the port in it a busy
# AGW port of an own conf does not count. Only checked while starting (whole line start).
DW_PORT_BUSY_LINE = 'Some other application is probably already using port {port}.'
DW_BASE_ARGS        = ['-t', '0']      # no ANSI colours in the log
# instance switch 'tx_confirm': transmitter on/off lines ('PTT 0 = 1/0') and the frames of each transmission in
# the log, the source of the TX confirmation (R41, core/ext_process/tx_confirm.py, doc/protokolle/TX_BESTAETIGUNG.md).
# R42: on for a NEW instance (new_instance_cfg); a stored instance keeps its value (missing key = off, see
# cfg/ext_process_cfg.py). '-d o' only adds log lines, Dire Wolf sends nothing more.
# '-q d': no decoded APRS text in the log. Without it a station on the air can put a line like 'PTT 0 = 0' or
# '[0L] ...' into the log (status, comment, object: shown as a line of its own, measured with 1.6) and fake the
# end of a transmission (security review SECURITY>DIREWOLF-1). The raw packet line '[0] SRC>DST:...' stays.
DW_QUIET_DECODE_ARGS = ['-q', 'd']
DW_TX_CONFIRM_ARGS  = ['-d', 'o'] + DW_QUIET_DECODE_ARGS
DW_TX_CONFIRM_NEW   = True

# Keywords that make Dire Wolf send on its own (double with PoPT, risk R7)
DW_TX_KEYWORDS = {
    'DIGIPEAT':  'Dire Wolf digipeats itself',
    'CDIGIPEAT': 'Dire Wolf digipeats itself (connected mode)',
    'PBEACON':   'Dire Wolf sends position beacons itself',
    'OBEACON':   'Dire Wolf sends object beacons itself',
    'TBEACON':   'Dire Wolf sends tracker beacons itself',
    'CBEACON':   'Dire Wolf sends custom beacons itself',
    'IBEACON':   'Dire Wolf sends IGate status beacons itself',
    'IGSERVER':  'Dire Wolf is an IGate itself',
}

# Program names never accepted as 'exe' (would run anything / escalate). Only an extra guard against
# mistakes: the security boundary is 'paths only from the local config', not this list.
FORBIDDEN_EXE = {
    'sudo', 'su', 'doas', 'pkexec', 'runas', 'sh', 'bash', 'dash', 'zsh', 'ksh', 'csh', 'tcsh', 'fish',
    'env', 'cmd', 'cmd.exe', 'powershell', 'powershell.exe', 'pwsh', 'pwsh.exe',
}

NAME_RE = re.compile(r'^[A-Za-z0-9_-]{1,32}$')


def new_instance_cfg(**kw) -> dict:
    cfg = dict(
        name='direwolf',
        profile=PROFILE,
        exe='',
        conf='',
        extra_args=[],
        kiss_port=0,
        autostart=False,
        restart=True,
        ready_timeout=READY_TIMEOUT,
        restart_backoff=list(RESTART_BACKOFF),
        restart_max=RESTART_MAX,
        restart_window=RESTART_WINDOW,
        stop_timeout=STOP_TIMEOUT,
        conf_mode=dwc.CONF_MODE_OWN,
        gen=dwc.new_gen(),
        tx_confirm=DW_TX_CONFIRM_NEW,
    )
    cfg.update(kw)
    return cfg


class DirewolfConfInfo:
    def __init__(self):
        self.kiss_ports = []        # [(port, channel or None)]; empty = default 8001
        self.kiss_disabled = False  # KISSPORT 0
        self.agw_port = DW_DEFAULT_AGWPORT
        self.mycalls = []
        self.tx_keywords = []       # [(keyword, line number)]
        self.gpio_pins = []         # [(channel, pin, line number)]
        self.channels = []

    @property
    def kiss_port(self) -> Optional[int]:
        """ First KISS TCP port (the one PoPT connects to), None if KISS TCP is off """
        if self.kiss_ports:
            return self.kiss_ports[0][0]
        if self.kiss_disabled:
            return None
        return DW_DEFAULT_KISSPORT

    def warnings(self) -> List[str]:
        ret = []
        for kw, lnr in self.tx_keywords:
            ret.append(f"direwolf.conf line {lnr}: {kw} - {DW_TX_KEYWORDS[kw]}; "
                       f"frames may be sent twice if PoPT does the same")
        if self.kiss_port is None:
            ret.append("direwolf.conf: KISSPORT 0 - no KISS TCP port, PoPT cannot connect")
        return ret


def _int(tok: str) -> Optional[int]:
    try:
        return int(tok, 10)
    except (TypeError, ValueError):
        return None


def parse_conf(text: str) -> DirewolfConfInfo:
    """ Read the parts of a direwolf.conf PoPT needs. Never raises on odd lines. """
    info = DirewolfConfInfo()
    channel = 0
    for lnr, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith('#') or line.startswith('*'):
            continue
        toks = line.split()
        kw = toks[0].upper()
        args = toks[1:]
        if kw == 'CHANNEL' and args:
            ch = _int(args[0])
            if ch is not None:
                channel = ch
                if ch not in info.channels:
                    info.channels.append(ch)
        elif kw == 'KISSPORT' and args:
            port = _int(args[0])
            if port is None:
                continue
            if port == 0:
                info.kiss_disabled = True
                continue
            ch = _int(args[1]) if len(args) > 1 else None
            info.kiss_ports.append((port, ch))
        elif kw == 'AGWPORT' and args:
            port = _int(args[0])
            if port is not None:
                info.agw_port = port
        elif kw == 'MYCALL' and args:
            info.mycalls.append(args[0].upper())
        elif kw in DW_TX_KEYWORDS:
            info.tx_keywords.append((kw, lnr))
        elif kw == 'PTT' and args:
            # PTT GPIO [-]n   |   PTT GPIOD chip [-]n
            mode = args[0].upper()
            pin = None
            if mode == 'GPIO' and len(args) > 1:
                pin = _int(args[1].lstrip('-'))
            elif mode == 'GPIOD' and len(args) > 2:
                pin = _int(args[2].lstrip('-'))
            if pin is not None:
                info.gpio_pins.append((channel, pin, lnr))
    return info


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


def check_instance_cfg(cfg: dict, check_files: bool = True) -> Tuple[List[str], List[str], Optional[DirewolfConfInfo]]:
    """ (errors, warnings, conf info). Errors block the start. """
    errors, warnings = [], []
    name = cfg.get('name', '')
    if not isinstance(name, str) or not NAME_RE.fullmatch(name):
        errors.append("name: only letters, digits, '_' and '-', 1-32 characters")
    if cfg.get('profile', PROFILE) != PROFILE:
        errors.append(f"profile: '{cfg.get('profile')}' is not '{PROFILE}'")
    exe = cfg.get('exe', '')
    conf = cfg.get('conf', '')
    if not isinstance(exe, str) or not exe:
        errors.append("exe: path of the direwolf program missing")
    elif not os.path.isabs(exe):
        errors.append("exe: absolute path required")
    elif os.path.basename(exe).lower() in FORBIDDEN_EXE or \
            os.path.basename(os.path.realpath(exe)).lower() in FORBIDDEN_EXE:
        errors.append(f"exe: '{os.path.basename(exe)}' not allowed")
    elif check_files:
        if not os.path.isfile(exe):
            errors.append(f"exe: file not found: {exe}")
        elif not os.access(exe, os.X_OK):
            errors.append(f"exe: not executable: {exe}")
        else:
            err, warn = exe_write_risk(exe)
            errors.extend(err)
            warnings.extend(warn)
    mode = cfg.get('conf_mode', dwc.CONF_MODE_OWN)
    generated = mode == dwc.CONF_MODE_POPT
    if mode not in dwc.CONF_MODES:
        errors.append(f"conf_mode: '{mode}' is not one of {', '.join(dwc.CONF_MODES)}")
    elif generated:
        errors.extend(dwc.check_gen(cfg.get('gen'), cfg.get('kiss_port', 0)))
    elif not isinstance(conf, str) or not conf:
        errors.append("conf: path of the direwolf.conf missing")
    elif not os.path.isabs(conf):
        errors.append("conf: absolute path required")
    extra = cfg.get('extra_args', [])
    if not isinstance(extra, (list, tuple)) or not all(isinstance(a, str) for a in extra):
        errors.append("extra_args: list of strings required")
    elif any('\x00' in a or '\n' in a for a in extra):
        errors.append("extra_args: control characters not allowed")
    elif any(a.startswith('-c') for a in extra):
        errors.append("extra_args: '-c' is set by PoPT (conf)")
    kiss_port = cfg.get('kiss_port', 0)
    if not isinstance(kiss_port, int) or isinstance(kiss_port, bool) or not 0 <= kiss_port <= 65535:
        errors.append("kiss_port: 0 (from conf) or 1-65535")
    try:
        check_ready_timeout(cfg.get('ready_timeout', READY_TIMEOUT))
    except ValueError as ex:
        errors.append(str(ex))
    try:
        check_restart_params(cfg.get('restart_backoff', RESTART_BACKOFF), cfg.get('restart_max', RESTART_MAX),
                             cfg.get('restart_window', RESTART_WINDOW), cfg.get('stop_timeout', STOP_TIMEOUT),
                             min_wait=1.0)
    except ValueError as ex:
        errors.append(str(ex))

    info = None
    if generated:
        if not errors:
            info = parse_conf(dwc.build_conf(cfg['gen'], cfg['kiss_port']))
    elif mode not in dwc.CONF_MODES:
        pass
    elif check_files and isinstance(conf, str) and conf and os.path.isabs(conf):
        info, err = read_conf(conf)
        if err:
            errors.append(err)
        elif info.kiss_port is not None and not dwc.DW_TCP_PORT_MIN <= info.kiss_port <= dwc.DW_TCP_PORT_MAX:
            errors.append(f"direwolf.conf: KISSPORT {info.kiss_port} - Dire Wolf takes only "
                          f"{dwc.DW_TCP_PORT_MIN}-{dwc.DW_TCP_PORT_MAX} and opens 8001 instead")
    if info is not None:
        warnings.extend(info.warnings())
        if isinstance(kiss_port, int) and kiss_port and info.kiss_port and kiss_port != info.kiss_port:
            warnings.append(f"kiss_port {kiss_port} differs from KISSPORT {info.kiss_port} in direwolf.conf")
    return errors, warnings, info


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


def build_argv(cfg: dict) -> List[str]:
    """ [exe, '-c', conf, '-t', '0', ('-d', 'o', '-q', 'd' with tx_confirm), *extra_args] - one list, no shell.
        A '-d o' in the extra arguments gets '-q d' too: PoPT reads the PTT lines of any instance that writes
        them (has_tx_lines), so no decoded text from the air may look like one """
    extra = [str(a) for a in cfg.get('extra_args', [])]
    if cfg.get('tx_confirm') is True:
        tx = list(DW_TX_CONFIRM_ARGS)
    else:
        tx = list(DW_QUIET_DECODE_ARGS) if has_tx_lines(extra) else []
    return [cfg['exe'], '-c', cfg['conf']] + list(DW_BASE_ARGS) + tx + extra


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
