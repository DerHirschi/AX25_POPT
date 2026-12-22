"""
Sysop commands DXMODE (PRIO 53 X-G1) and PIPE (PRIO 60 D2, S11); sketch DEV-Core/berichte/SKIZZE_R42_DXMODUS_PIPE.md.

    DXMODE | DXMODE STATUS            state of the DX mode (core/dx_mode.DxMode.status())
    DXMODE ON [port ...] [<n>M]       switch on: ports (none = the configured ports or the port of the DX alarm),
                                      <n>M = at most n minutes (DX_MIN_MIN..DX_MIN_MAX, like dx_mode_cfg max_min)
    DXMODE OFF                        switch off
    DXMODE AUTO [ON | OFF | reasons]  B8 (CORE>CLI-8): automatic start with a station alarm (dx_mode_cfg
                                      auto_on_dx_alarm / auto_reasons, local only) via DxMode.set_cfg
    PIPE                              state of all pipes (core/pipe_manager.PipeManager.status()), read only

Both only after SYS (CLI_SYSOP_ONLY_CMDS, ACCESS_SYSOP, deny ALL); the handlers check the SYS login once more
(fail closed). DXMODE passes by='cli:<CALL>' to the core, which logs, notifies and emits. PIPE shows the masked
target of the core (never a clear address) and the error text cut to one line.
"""
import logging
import re
import time

from cfg.dx_mode_cfg import AUTO_REASONS
from cli.cli_help.registry import ACCESS_SYSOP, DENY_ALL, CliCmd
from cli.cli_modulBase import CliModulBase

logger = logging.getLogger(__name__)

DX_MIN_MIN = 5          # like cfg/dx_mode_cfg max_min (5, 480)
DX_MIN_MAX = 480
WIDTH = 79


def _cut(text, width: int) -> str:
    text = ' '.join(''.join(ch if ' ' <= ch != '\x7f' else ' ' for ch in str(text or '')).split())
    return text if len(text) <= width else text[:max(0, width - 1)] + '~'


_PATH = re.compile(r"(?:[A-Za-z]:)?(?:[\\/][^\\/\s'\"]+)+[\\/]([^\\/\s'\"]+)")


def _no_paths(text) -> str:
    """ SECURITY>CLI-19 NIT 6: a path in an error text (serial_dev repr: /dev/serial/by-id/...) only as its
        base name; the sysop sees the full one in the GUI and the log """
    return _PATH.sub(lambda m: m.group(1), str(text or ''))


def _hm(ts) -> str:
    try:
        return time.strftime('%H:%M', time.localtime(float(ts))) if ts else '-'
    except (TypeError, ValueError, OverflowError, OSError):
        return '-'


def _bytes(n) -> str:
    try:
        n = int(n)
    except (TypeError, ValueError):
        return '?'
    for unit in ('B', 'K', 'M', 'G'):
        if n < 1024 or unit == 'G':
            return f'{n}{unit}'
        n //= 1024
    return f'{n}G'


def dx_args(words):
    """ ['1', '2', '90M'] -> ([1, 2], 90); ports None when none given; None for invalid words """
    ports, minutes = [], None
    for w in words:
        w = w.upper()
        if w.endswith('M') and w[:-1].isdigit() and w[:-1].isascii() and len(w) <= 4 and minutes is None:
            minutes = int(w[:-1])
            if not DX_MIN_MIN <= minutes <= DX_MIN_MAX:
                return None
        elif w.isdigit() and w.isascii() and len(w) <= 2:
            ports.append(int(w))
        else:
            return None
    return (ports or None), minutes


class CliCmdDxPipe(CliModulBase):
    CLI_CMDS = (
        CliCmd('DXMODE', 3, 'cmd_dxmode', short='DX mode (Sysop) [ON [port..] [nM] | OFF | AUTO | STATUS]',
               area='sysop',
               access=ACCESS_SYSOP, deny=(DENY_ALL,)),            # 3: 'DX' stays DXLIST
        CliCmd('PIPE', 3, 'cmd_pipe', short='Pipes: state (Sysop, read only)', area='sysop',
               access=ACCESS_SYSOP, deny=(DENY_ALL,)),            # 3: 'PI' stays PING
    )

    # ------------------------------------------------------------ helpers
    def _t(self, key: str, *values) -> str:
        text = self._getTabStr_CLI(key)
        return text.format(*values) if values else text

    def _msg(self, key: str, *values) -> str:
        return '\r # ' + _cut(self._t(key, *values), WIDTH - 3) + '\r'

    def _words(self) -> list:
        enc = self._get_encoding()[0]
        words = []
        for el in self._parameter:
            if isinstance(el, bytes):
                el = el.decode(enc, 'ignore')
            words += str(el).split()
        return words[:12]

    def _is_sys(self) -> bool:
        """ SYS login through the one check for sysop things (SECURITY>CLI-23: remote lock, fail closed) """
        try:
            return self._cliMain.sysop_right() is True
        except Exception:
            return False

    def _call(self) -> str:
        return str(self._to_call_str or '').strip().upper()

    def _refused(self) -> str:
        return self._cliMain._unknown_cmd_text()

    # ------------------------------------------------------------ DXMODE
    def _dx(self):
        try:
            get = getattr(self._popt_handler, 'get_dx_mode', None)
            return get() if callable(get) else None
        except Exception as ex:
            logger.warning(f'{self._logTag}DXMODE: no DX mode ({type(ex).__name__})')
            return None

    def _auto_line(self, st: dict) -> str:
        """ B8: ' # Auto start ...: on (dx, new)\r', '' for a core without it """
        if 'auto' not in st:
            return ''
        reasons = ', '.join(str(r) for r in (st.get('auto_reasons') or ())) or '-'
        key = 'cli_dx_auto_on' if st.get('auto') is True else 'cli_dx_auto_off'
        return ' # ' + _cut(self._t(key, reasons), WIDTH - 3) + '\r'

    def _dx_auto(self, dx, words: list) -> str:
        """ DXMODE AUTO [ON | OFF | reasons] (B8): only the two auto keys, through the core setter """
        usage = self._msg('cli_dx_auto_usage', ','.join(AUTO_REASONS))
        if not words:
            return '\r' + self._auto_line(dx.status()) if 'auto' in dx.status() else self._msg('cli_dx_auto_none')
        set_cfg = getattr(dx, 'set_cfg', None)
        if not callable(set_cfg):
            return self._msg('cli_dx_auto_none')
        arg = words[0].upper()
        if len(words) == 1 and arg in ('ON', 'AN', 'OFF', 'AUS'):
            changes = {'auto_on_dx_alarm': arg in ('ON', 'AN')}
        else:
            reasons = [r for w in words for r in w.lower().split(',') if r]
            if not reasons or any(r not in AUTO_REASONS for r in reasons):
                return usage
            changes = {'auto_reasons': sorted(set(reasons))}
        try:
            result = set_cfg(changes, by='cli:' + self._call())
        except Exception as ex:
            logger.warning(f'{self._logTag}DXMODE AUTO: not set ({type(ex).__name__})')
            return self._msg('cli_dx_auto_none')
        if result is None:
            return self._msg('cli_dx_none')
        logger.info(f'{self._logTag}DXMODE AUTO {changes} by {self._call()}')
        self._audit('dxmode_auto', changes=changes)
        return '\r' + self._auto_line(dx.status())

    def _dx_status(self, dx) -> str:
        st = dx.status()
        ports = st.get('ports') or []
        if not ports:
            return self._msg('cli_dx_off_state') + self._auto_line(st)
        left = int(st.get('left_s') or 0)
        lines = [' # ' + _cut(self._t('cli_dx_on_state', ', '.join(map(str, ports))), WIDTH - 3),
                 ' ' + _cut(self._t('cli_dx_detail', _cut(st.get('by'), 20), _hm(st.get('since')),
                                    _hm(st.get('until')), (left + 59) // 60 if left else '-'), WIDTH - 1)]
        return '\r' + ''.join(line + '\r' for line in lines) + self._auto_line(st)

    def _audit(self, action: str, **fields):
        """ SECURITY R42 diff check SOLL: DXMODE ON/OFF/AUTO from the CLI into the security audit like RULE FIRE
            and SCHED (AUTO changes dx_mode_cfg for good); never raises """
        try:
            from core.security import get_security
            get_security().audit('cli', action, call=self._call(),
                                 **{k: str(v)[:80] for k, v in fields.items()})
        except Exception as ex:
            logger.warning(f'{self._logTag}DXMODE audit: {type(ex).__name__}')

    def cmd_dxmode(self):
        if not self._is_sys():
            return self._refused()
        dx = self._dx()
        if dx is None:
            return self._msg('cli_dx_none')
        words = self._words()
        sub = words[0].upper() if words else 'STATUS'
        if sub in ('STATUS', 'S') and len(words) <= 1:
            return self._dx_status(dx)
        by = 'cli:' + self._call()
        if sub in ('OFF', 'AUS') and len(words) == 1:
            stopped = dx.stop(by=by)
            logger.info(f'{self._logTag}DXMODE OFF by {self._call()}: {stopped}')
            self._audit('dxmode_off', done=bool(stopped))
            return self._msg('cli_dx_stopped') if stopped else self._msg('cli_dx_off_state')
        if sub == 'AUTO':
            return self._dx_auto(dx, words[1:])
        if sub in ('ON', 'AN'):
            args = dx_args(words[1:])
            if args is None:
                return self._msg('cli_dx_usage', DX_MIN_MIN, DX_MIN_MAX)
            ports, minutes = args
            started = dx.start(ports=ports, by=by, max_min=minutes)
            logger.info(f'{self._logTag}DXMODE ON {ports} {minutes} by {self._call()}: {started}')
            self._audit('dxmode_on', ports=ports, max_min=minutes, done=bool(started))
            if not started:
                return self._msg('cli_dx_no_port')
            return self._dx_status(dx)
        return self._msg('cli_dx_usage', DX_MIN_MIN, DX_MIN_MAX)

    # ------------------------------------------------------------ PIPE
    def cmd_pipe(self):
        if not self._is_sys():
            return self._refused()
        try:
            rows = self._popt_handler.pipe_manager.status()
        except Exception as ex:
            logger.warning(f'{self._logTag}PIPE: status not readable ({type(ex).__name__})')
            return self._msg('cli_pipe_none')
        if not rows:
            return self._msg('cli_pipe_empty')
        lines = ['  ' + _cut(self._t('cli_pipe_cols'), WIDTH - 2)]
        for r in rows:
            lines.append(f"  {_cut(r.get('key'), 14):<14} {_cut(r.get('port'), 2):>2} {_cut(r.get('kind'), 5):<5} "
                         f"{_cut(r.get('backend'), 10):<10} {_cut(r.get('state'), 8):<8} "
                         f"{_bytes(r.get('rx_bytes')):>6} {_bytes(r.get('tx_bytes')):>6} "
                         f"{_cut(r.get('dest') or '-', 9)}")
            target = _cut(r.get('target'), 60)
            if target:
                lines.append(f"    {_cut(self._t('cli_pipe_target'), 10)}: {target}")
            if r.get('last_error'):
                lines.append(f"    {_cut(self._t('cli_pipe_error'), 10)}: {_cut(_no_paths(r.get('last_error')), 60)}")
        return '\r' + ''.join((line if len(line) <= WIDTH else line[:WIDTH - 1] + '~') + '\r' for line in lines)
