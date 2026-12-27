"""
CLI command GPIO (PRIO 106, doc/protokolle/PRP_GPIO.md section 10): the remote GPIO of this station over a
connection, for users without PoPT at the other end. The same checks as the PRP-UI service 1 (GpioService of
prp/prp_gpio/server.py): pin releases, limits, audit fail closed, every SET and PULSE entry audited
(way 'cli'), notices on missing rights.

    GPIO                        released pins: BCM, header pin, name, in/out, level
    GPIO <pin>                  one pin with its limits
    GPIO SET <pin> 0|1 [s]      result and the level read back
    GPIO PULSE <pin> <ms>       result
    GPIO SENS                   released sensors (metric)

Access: a sysop command (CLI_SYSOP_ONLY_CMDS, SYS login); every subcommand needs the SYS login AND the explicit
right of the call (gpio_read, for SET/PULSE also gpio_set: sysop_right(right, login_too=True)). While
prp_cfg.ui_gpio_enabled is off the command answers like an unknown command. The path limit of the UI transport
(2 digis) does not apply here (O3, KOORDINATION>PRP-74). Core module: no GUI.
"""
import logging

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from cli.cli_help.registry import ACCESS_SYSOP, DENY_ALL, CliCmd
from cli.cli_modulBase import CliModulBase
from prp.prp_gpio import header
from prp.prp_gpio import proto as P

WAY = 'cli'
UNITS = {'temp': 'C', 'hum': '%', 'press': 'hPa'}
SYS_TEXT = ' # Sysop login (SYS) required'


class CliCmdGpio(CliModulBase):
    CLI_CMDS = (
        CliCmd('GPIO', 3, 'cmd_gpio', short='Remote GPIO of this station (Sysop) [<pin>|SET|PULSE|SENS]',
               area='sysop', access=ACCESS_SYSOP, deny=(DENY_ALL,), subs=('SET', 'PULSE', 'SENS')),
    )

    # ------------------------------------------------------------------ helpers
    def _words(self) -> list:
        enc = self._get_encoding()[0]
        words = []
        for el in self._parameter:
            if isinstance(el, bytes):
                el = el.decode(enc, 'ignore')
            words += str(el).split()
        return words

    def _call(self) -> str:
        return str(self._to_call_str or '').strip().upper()

    @staticmethod
    def _switch_on() -> bool:
        from prp.prp_gpio.wiring import switch_on
        return switch_on()

    def _sys_login(self) -> bool:
        try:
            return getattr(self._cliMain._BaycomAuth_srv, 'is_auth', False) is True
        except Exception:       # fail closed: no login
            return False

    def _service(self):
        """ a GpioService whose rights are the CLI's: SYS login and the explicit right of the call """
        from prp.prp_gpio.server import GpioService
        from prp.prp_gpio.backend import get_backend
        from prp.prp_gpio.wiring import make_audit, notice
        cli = self._cliMain
        core = self._popt_handler

        def has_right(call, name) -> bool:
            return cli.sysop_right(name, login_too=True) is True

        return GpioService(lambda: get_backend(core), has_right, make_audit(WAY), notice=notice)

    @staticmethod
    def _pin(word):
        if not (word.isdigit() and word.isascii() and len(word) <= 2):
            return None
        pin = int(word)
        return pin if pin < P.PIN_COUNT else None

    @staticmethod
    def _num(word, top):
        if not (word.isdigit() and word.isascii() and len(word) <= 5):
            return None
        value = int(word)
        return value if value <= top else None

    @staticmethod
    def _usage() -> str:
        return '\r # GPIO [<pin>] | GPIO SET <pin> 0|1 [s] | GPIO PULSE <pin> <ms> | GPIO SENS\r'

    @staticmethod
    def _status(ex) -> str:
        return '\r # GPIO: {}\r'.format(P.STATUS_NAMES.get(getattr(ex, 'status', P.ST_BUSY), 'BUSY'))

    # ------------------------------------------------------------------ command
    def cmd_gpio(self):
        try:
            on = self._switch_on()
        except Exception as ex:      # fail closed: an unreadable switch is off
            log_throttled(logger, logging.WARNING, ('cli_gpio_switch', type(ex).__name__),
                          f'{self._logTag}GPIO switch not readable ({type(ex).__name__}), off')
            on = False
        if not on:
            return self._cliMain._unknown_cmd_text()
        if not self._sys_login():
            return '\r' + SYS_TEXT + '\r'
        words = self._words()
        sub = words[0].upper() if words else ''
        try:
            svc = self._service()
            if not words:
                return self._list(svc)
            if sub == 'SENS' and len(words) == 1:
                return self._sens(svc)
            if sub == 'SET' and len(words) in (3, 4):
                return self._set(svc, words[1:])
            if sub == 'PULSE' and len(words) == 3:
                return self._pulse(svc, words[1:])
            if len(words) == 1 and self._pin(words[0]) is not None:
                return self._one(svc, self._pin(words[0]))
        except Exception as ex:
            from prp.prp_gpio.server import Refused
            if isinstance(ex, Refused):
                return self._status(ex)
            log_throttled(logger, logging.WARNING, ('cli_gpio', type(ex).__name__),
                          f'{self._logTag}GPIO {sub or "list"} by {self._call() or "?"}: {type(ex).__name__}')
            return '\r # GPIO: BUSY\r'
        return self._usage()

    # ------------------------------------------------------------------ reading
    def _rows(self, svc, only=None):
        call = self._call()
        crc, level, valid, _age, held = svc.read(call)
        lay, _body, _crc = svc.layout_for(call)
        names = dict(lay.names)
        limits = {int(x.pin): x for x in lay.limits}
        left = dict(held)
        rows = []
        for pin in P.pins_of(lay.read_mask):
            if only is not None and pin != only:
                continue
            out = bool(lay.out_mask >> pin & 1)
            lvl = (level >> pin & 1) if valid >> pin & 1 else None
            rows.append((pin, names.get(pin, ''), out, lvl, limits.get(pin) if lay.set_mask >> pin & 1 else None,
                         left.get(pin)))
        return rows

    @staticmethod
    def _line(pin, name, out, lvl, lim, left) -> str:
        level = '?' if lvl is None else str(lvl)
        text = ' {:>4} {:>4} {:<8} {:<3} {:>5}'.format(pin, header.phys_of(pin) or '-', name or '-',
                                                     'out' if out else 'in', level)
        if lim is not None:
            text += '  switch'
        if left:
            text += f'  {left} s left'
        return text

    def _list(self, svc) -> str:
        rows = self._rows(svc)
        if not rows:
            return '\r # GPIO: no GPIO released\r'
        lines = [' #  BCM  Pin Name     Dir Level']
        lines += [self._line(*row) for row in rows]
        return '\r' + '\r'.join(lines) + '\r'

    def _one(self, svc, pin) -> str:
        rows = self._rows(svc, only=pin)
        if not rows:
            return f'\r # GPIO {pin}: not released\r'
        pin, name, out, lvl, lim, left = rows[0]
        lines = [' #  BCM  Pin Name     Dir Level', self._line(pin, name, out, lvl, lim, left)]
        if lim is not None:
            on = f'max {lim.max_on_s} s' if lim.max_on_s else 'no time limit'
            pulse = f'pulse max {lim.max_pulse_ms} ms' if lim.max_pulse_ms else 'no pulse'
            lines.append(f'      switch: rest {lim.rest} (start value), on {on}, {pulse}')  # SECURITY>PRP-75 KANN 1
        return '\r' + '\r'.join(lines) + '\r'

    def _sens(self, svc) -> str:
        call = self._call()
        _crc, age, values = svc.sensors(call)
        lay, _body, _crc2 = svc.layout_for(call)
        sensors = {int(s.idx): s for s in lay.sensors}
        lines = []
        for idx, value, stale in values:
            sensor = sensors.get(int(idx))
            if sensor is None:
                continue
            source, what = P.KINDS.get(int(sensor.kind), ('?', '?'))
            where = 'BCM {}'.format(sensor.pin) if sensor.pin != P.PIN_NONE else '-'
            shown = '-' if value is None else '{:.1f} {}'.format(value / P.KIND_SCALE, UNITS.get(what, ''))
            lines.append(' {:>3} {:<7} {:<6} {:<7} {}{}'.format(idx, source, what, where, shown,
                                                               ' (old)' if stale else ''))
        if not lines:
            return '\r # GPIO: no sensor released\r'
        return '\r # GPIO sensors, age {} s\r'.format(age) + '\r'.join(lines) + '\r'

    # ------------------------------------------------------------------ switching
    def _set(self, svc, words) -> str:
        pin = self._pin(words[0])
        value = words[1] if words[1] in ('0', '1') else None
        dur = self._num(words[2], P.U16_MAX) if len(words) == 3 else 0
        if pin is None or value is None or dur is None:
            return self._usage()
        out, level = svc.set_pins(self._call(), [(pin, int(value), dur)], WAY)
        _pin, result, _lvl = out[0]
        return '\r # GPIO SET {} {}: {}, level {}\r'.format(pin, value, P.RESULT_NAMES.get(result, result),
                                                            level >> pin & 1)

    def _pulse(self, svc, words) -> str:
        pin = self._pin(words[0])
        ms = self._num(words[1], P.U16_MAX)
        if pin is None or not ms:
            return self._usage()
        result, _level = svc.pulse(self._call(), pin, ms, WAY)
        return '\r # GPIO PULSE {} {} ms: {}\r'.format(pin, ms, P.RESULT_NAMES.get(result, result))
