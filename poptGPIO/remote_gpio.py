"""
R72 PRIO 106 remote GPIO, the GPIO side (doc/protokolle/PRP_GPIO.md sections 5 and 9): what the PRP service 1
(prp/prp_gpio/server.py) and the CLI command GPIO read and switch. Tk-free, nothing Linux-only at import.

    get_remote_gpio(core) -> RemoteGpio or None (no GPIO device)      prp/prp_gpio/backend.get_backend asks it
    RemoteGpio.layout()   -> proto.Layout   the sysop's releases (before the rights of a caller)
    RemoteGpio.state()    -> (level, valid, age_s, [(pin, left_s)])
    RemoteGpio.set_pins([(pin, value, dur_s)], call, way) -> [(pin, result, level)]
    RemoteGpio.pulse(pin, ms, call, way) -> (result, level)
    RemoteGpio.sensors()  -> (age_s, [(idx, value or None, stale)])

The caller has checked the rights, SET_MASK and MAX_ON_S / MAX_PULSE_MS and writes the audit; this side checks
again what it owns (fail closed, B-0318): the release, the collisions (edge_service.remote_conflicts, live on
every command), the limits. It logs only technically, never the call.

Settings (all in gpio_cfg, a local only section: PRP admin and the remote GUI never write them), per pin entry:

    remote_read      False   pin in READ_MASK
    remote_set       False   pin in SET_MASK: only an output with remote_read, a start value and no collision
    remote_max_s     3600    0 = no time limit (the settings ask first)
    remote_pulse_ms  5000    0 = no PULSE
    remote_name      ''      at most 8 bytes UTF-8, printable (LIST names)
    value                    the start value is REST: the level after the time, at the end and after a restart

and gpio_cfg['remote_sensors'] = {sensor name of automation/sensors.STORE: True or {'remote_read': True,
'pin': BCM}} (missing / not exactly True = not released). Only exactly True releases, an unreadable number is
the default.

Times (PRP_GPIO.md section 9, DIREWOLF>PRP-6): one mechanism for durations and pulses, GpioWorker.write_until.
The hardware thread ends them itself, also with a hanging core tasker; this module only mirrors them for state().
The end time is entered before the write (T3). A SET replaces the time of the pin, VALUE = REST ends it; a PULSE
leaves a running time and ends on the level before the pulse. A GPIO reinit (cfg_generation) drops every time
(the reinit writes the rest values); a change of the collision inputs alone (DCD pins of the ports, pins of the
rules, Dire Wolf pins) drops them too and writes REST here.
"""
import logging
import math
import threading
import time
import zlib
from collections.abc import Mapping
from typing import Optional

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from poptGPIO.edge_service import LIVE_GPIO, SOC, automation_owners, input_pins, line_key, remote_conflicts
from prp.prp_gpio import proto as P

LOG_TAG = 'poptGPIO remote: '

REMOTE_PIN_DEFAULTS = dict(remote_read=False, remote_set=False, remote_max_s=3600, remote_pulse_ms=5000,
                           remote_name='')
SENSORS_KEY = 'remote_sensors'
WAY_PRP = 'prp'                 # the way of SET/PULSE over PRP (release_all)
LIVE_TTL_S = 10.0               # SECURITY>KOORDINATION-540 K4: the live state and 1-Wire at most this old
MIN_PULSE_MS = 100          # the hardware thread ends a pulse itself (write_until): no 1000 ms tick any more
STALE_DEFAULT_S = 300       # a sensor without a known read interval (DIREWOLF>PRP-5 (4))
U16 = P.U16_MAX
INT16 = 0x7FFF
ONEWIRE_UNKNOWN = None              # onewire_pins: 1-Wire in use, its pin not known (every pin locked, 'unknown')
_READ_ONEWIRE = object()            # release_problems: read onewire_pins() itself

# the usual bus functions of the 40 pin header (for the warning when the sysop confirms 'unknown': KOORDINATION
# 27.12.; the lock itself does not use the list any more - unknown locks every pin)
USUAL_BUS_PINS = {2: 'I2C', 3: 'I2C', 7: 'SPI', 8: 'SPI', 9: 'SPI', 10: 'SPI', 11: 'SPI', 14: 'UART', 15: 'UART',
                  18: 'PCM/Audio', 19: 'PCM/Audio', 20: 'PCM/Audio', 21: 'PCM/Audio'}

# sensor kinds of PRP_GPIO.md 3.1 by the store name of automation/sensors.py
_IIO_KINDS = {'temp': 2, 'hum': 3, 'press': 4}


# ------------------------------------------------------------------------------------------- settings model
def _int(value, low, high, default) -> int:
    """ an unreadable number is the default (B-0318) """
    return value if type(value) is int and low <= value <= high else default


def clean_name(text) -> str:
    """ a LIST name: printable characters only, at most NAME_MAX bytes UTF-8 (never a cut character) """
    out = ''
    for ch in str(text or '') if isinstance(text, str) else '':
        if not ch.isprintable():
            continue
        if len((out + ch).encode('utf-8')) > P.NAME_MAX:
            break
        out += ch
    return out.strip()


def remote_pin_cfg(pin_conf) -> dict:
    """ the remote keys of one gpio_cfg pin entry, read fail closed: only exactly True releases """
    conf = pin_conf if isinstance(pin_conf, Mapping) else {}
    return dict(remote_read=conf.get('remote_read') is True,
                remote_set=conf.get('remote_set') is True and conf.get('remote_read') is True,
                remote_max_s=_int(conf.get('remote_max_s'), 0, U16, REMOTE_PIN_DEFAULTS['remote_max_s']),
                remote_pulse_ms=_int(conf.get('remote_pulse_ms'), 0, U16, REMOTE_PIN_DEFAULTS['remote_pulse_ms']),
                remote_name=clean_name(conf.get('remote_name')))


def _bcm(pin_conf) -> Optional[int]:
    key = line_key(pin_conf.get('pin')) if isinstance(pin_conf, Mapping) else None
    return key[1] if key is not None and key[0] == SOC and key[1] < P.PIN_COUNT else None


def release_problems(pin_conf, gpio_cfg=None, rules_cfg=None, port_cfgs=None, dw_pins=(), live=None,
                     onewire=_READ_ONEWIRE) -> list:
    """ settings page (DEV-GUI-2, frame "Remote GPIO"): why remote_set may not be ticked for this pin entry.
        [] = fine. 'pin' (no BCM 0-27), 'no_read' (remote_read off), 'no_rest' (start value None), else the
        reasons of edge_service.remote_conflicts ('id_eeprom', 'alt', 'bus', 'busy', 'onewire', 'input', 'task',
        'popt_gpio: ...', 'dire_wolf', 'port <n>'). live: query gpio.pin_live ('gpio', the ALT function, None =
        not known: 'unknown', every pin; confirm_unknown() is the sysop's way out at the core's computer).
        onewire: pins of the 1-Wire bus (default: onewire_pins(); None: in use, pin unknown). The GPIO side checks
        again on every command """
    conf = pin_conf if isinstance(pin_conf, Mapping) else {}
    pin = _bcm(conf)
    if pin is None:
        return ['pin']
    why = []
    if conf.get('remote_read') is not True:
        why.append('no_read')
    if conf.get('value', False) is None:
        why.append('no_rest')
    return why + remote_conflicts(pin, gpio_cfg, rules_cfg, port_cfgs, dw_pins, live=live,
                                  onewire=onewire_pins() if onewire is _READ_ONEWIRE else onewire)


def confirm_unknown(pin_conf) -> dict:
    """ the settings page at the core's computer (never from remote, cfg gpio_cfg local only): the sysop releases
        a pin for remote GPIO although its state cannot be read - pin_conf['taken_despite'] gets 'unknown'.
        -> a new pin entry (the old one is not changed) """
    conf = dict(pin_conf) if isinstance(pin_conf, Mapping) else {}
    taken = conf.get('taken_despite')
    taken = [str(k) for k in taken] if isinstance(taken, (list, tuple)) else []
    conf['taken_despite'] = sorted(set(taken) | {'unknown'})
    return conf


def withdraw_unknown(pin_conf) -> dict:
    """ the counterpart of confirm_unknown (same place, local only): 'unknown' leaves pin_conf['taken_despite'],
        every other entry stays; no entry left drops the key. -> a new pin entry (the old one is not changed) """
    conf = dict(pin_conf) if isinstance(pin_conf, Mapping) else {}
    taken = conf.get('taken_despite')
    taken = [str(k) for k in taken] if isinstance(taken, (list, tuple)) else []
    rest = sorted(set(taken) - {'unknown'})
    if rest:
        conf['taken_despite'] = rest
    else:
        conf.pop('taken_despite', None)
    return conf


BOOT_CONFIGS = ('/boot/firmware/config.txt', '/boot/config.txt')     # Raspberry Pi firmware config
W1_MASTERS = '/sys/bus/w1/devices'
W1_DEFAULT_PIN = 4                  # dtoverlay w1-gpio without gpiopin=


DEVICE_TREES = ('/proc/device-tree', '/sys/firmware/devicetree/base')


def _regular_text(path, limit=256 * 1024):
    """ the text of a regular file (never a FIFO or device: SECURITY>DIREWOLF-12 KANN), None if not readable """
    import os
    import stat
    try:
        if not stat.S_ISREG(os.stat(path).st_mode):
            return None
        with open(path, encoding='utf-8', errors='replace') as f:
            return f.read(limit)
    except (OSError, ValueError):
        return None


def _dt_onewire(trees=DEVICE_TREES):
    """ BCM pins of the w1-gpio nodes of the live device tree (wherever the overlay came from: config.txt, an
        include, at run time); None: no device tree readable, or an onewire node not readable (SECURITY>
        DIREWOLF-13 KANN 1). Top-level nodes of any name with compatible w1-gpio count (KANN 2: the overlay's is
        onewire@0). gpios = cells (phandle, pin, flags) """
    import glob
    import os
    import struct
    for base in trees:
        if not os.path.isdir(base):
            continue
        pins = []
        nodes = [n for n in sorted(glob.glob(os.path.join(base, '*')))[:1024] if os.path.isdir(n)]
        named = [n for n in nodes if os.path.basename(n).startswith('onewire')]
        others = []
        for node in [n for n in nodes if n not in named]:
            try:
                with open(os.path.join(node, 'compatible'), 'rb') as f:
                    if b'w1-gpio' in f.read(256):
                        others.append(node)
            except OSError:     # most nodes have no compatible
                pass
        for node in (named + others)[:8]:
            try:
                with open(os.path.join(node, 'compatible'), 'rb') as f:
                    compat = f.read(256)
                status = b'okay'
                if os.path.exists(os.path.join(node, 'status')):
                    with open(os.path.join(node, 'status'), 'rb') as f:
                        status = f.read(32).rstrip(b'\0')
                raw = b''
                if b'w1-gpio' in compat:
                    with open(os.path.join(node, 'gpios'), 'rb') as f:
                        raw = f.read(96)
            except OSError:
                return None     # a 1-Wire node we cannot read: not ruled out (boot config, else unknown)
            if b'w1-gpio' not in compat or status not in (b'okay', b'ok'):
                continue
            cells = struct.unpack('>%dI' % (len(raw) // 4), raw[:len(raw) // 4 * 4])
            pins += [c for c in cells[1::3] if 0 <= c < P.PIN_COUNT]
        return pins
    return None


def _boot_onewire(boot_configs=BOOT_CONFIGS):
    """ BCM pins of 'dtoverlay=w1-gpio[,gpiopin=N]' in the firmware config and its includes (depth 1, the same
        folder); None: no config readable """
    import os
    import re
    for path in boot_configs:
        text = _regular_text(path)
        if text is None:
            continue
        texts = [text]
        for inc in re.findall(r'^\s*include\s+(\S+)\s*$', text, re.MULTILINE)[:8]:
            sub = _regular_text(os.path.join(os.path.dirname(path), os.path.basename(inc)))
            if sub is not None:
                texts.append(sub)
        pins = []
        for line in '\n'.join(texts).splitlines():
            m = re.match(r'^\s*dtoverlay\s*=\s*w1-gpio[\w-]*\s*(,.*)?\Z', line)
            if m:
                pin = re.search(r'gpiopin\s*=\s*(\d+)', m.group(1) or '')
                pins.append(int(pin.group(1)) if pin else W1_DEFAULT_PIN)
        return pins                 # the first config found is the one the firmware reads
    return None


def onewire_pins(cfg=None, boot_configs=BOOT_CONFIGS, w1_masters=W1_MASTERS, trees=DEVICE_TREES):
    """ BCM pins of the 1-Wire bus (KOORDINATION 27.12., SECURITY>DIREWOLF-12 SOLL 2), read only:
        1. the live device tree (w1-gpio nodes, gpios), wherever the overlay came from - it decides;
        2. without a readable device tree: dtoverlay=w1-gpio[,gpiopin=N] of the firmware config and its includes;
        3. nothing found, but 1-Wire in use (DS18B20 in the 1-Wire settings of PoPT, or a w1_bus_master in
           sysfs) and no device tree to rule it out: ONEWIRE_UNKNOWN (None) - every pin is locked as 'unknown'.
        [] = no 1-Wire bus on a GPIO pin (a readable device tree without a w1-gpio node: e.g. a DS2482 on I2C) """
    import os
    dt = _dt_onewire(trees)
    if dt is not None:
        return sorted(set(dt))
    pins = [p for p in (_boot_onewire(boot_configs) or ()) if 0 <= p < P.PIN_COUNT]
    if pins:
        return sorted(set(pins))
    in_use = False
    try:
        get = getattr(cfg, 'get_1wire_sensor_cfg', None) if cfg is not None else None
        if cfg is None:
            from cfg.popt_config import POPT_CFG
            get = POPT_CFG.get_1wire_sensor_cfg
        sensors = get() if callable(get) else None
        in_use = isinstance(sensors, Mapping) and bool(sensors)
    except Exception as ex:         # the 1-Wire settings not readable: the kernel's view below
        logger.debug(LOG_TAG + f"1-Wire settings not read ({type(ex).__name__})")
    try:
        in_use = in_use or any(n.startswith('w1_bus_master') for n in os.listdir(w1_masters))
    except OSError:     # no sysfs 1-Wire (not Linux, no driver): only the settings count
        pass
    return ONEWIRE_UNKNOWN if in_use else []


def sensor_kind(name) -> Optional[int]:
    """ PRP kind of a sensor of the store: cpuTemp 5, 1wire-<n> 1, sens.<device>.temp/hum/press 2/3/4; None:
        not offered (system values, GPIO inputs, rule variables) """
    name = str(name or '')
    if name == 'cpuTemp':
        return 5
    if name.startswith('1wire-'):
        return 1
    parts = name.split('.')
    if len(parts) == 3 and parts[0] == 'sens':
        return _IIO_KINDS.get(parts[2])
    return None


def released_sensors(gpio_cfg) -> list:
    """ [(idx, name, pin, kind)] of the released sensors, name order, at most NSENS_MAX """
    raw = gpio_cfg.get(SENSORS_KEY) if isinstance(gpio_cfg, Mapping) else None
    out = []
    for name in sorted(raw) if isinstance(raw, Mapping) else ():
        entry, kind = raw[name], sensor_kind(name)
        if kind is None:
            continue
        if entry is True:
            pin = P.PIN_NONE
        elif isinstance(entry, Mapping) and entry.get('remote_read') is True:
            pin = _int(entry.get('pin'), 0, P.PIN_COUNT - 1, P.PIN_NONE)
        else:
            continue
        out.append((len(out), str(name), pin, kind))
        if len(out) >= P.NSENS_MAX:
            break
    return out


# ------------------------------------------------------------------------------------------- the GPIO side
class RemoteGpio:
    def __init__(self, gpio, cfg=None, store=None, dw_pins=None, wall=time.time, mono=time.monotonic):
        """ gpio: the running poptGPIO_main (timed_write, times_left, clear_times, get_snapshot, get_pin_conf,
            get_gpio_conf, cfg_generation). cfg: POPT_CFG (rules, ports, Dire Wolf instances). dw_pins():
            the pins of the managed Dire Wolf instances (core_setup.dw_gpio_pins) """
        if cfg is None:
            from cfg.popt_config import POPT_CFG
            cfg = POPT_CFG
        if store is None:
            from automation.sensors import STORE
            store = STORE
        self.gpio = gpio
        self._cfg = cfg
        self._store = store
        self._dw_pins = dw_pins or self._dw_pins_of_cfg
        self._wall = wall
        self._mono = mono
        self._lock = threading.RLock()      # hub and CLI thread (DIREWOLF>PRP-5 (6))
        self._key = None                    # (cfg_generation, inputs crc) the layout was built for
        self._built = None                  # (layout key, Layout, {pin: pin_conf}, {pin: [why]})
        self._live = (None, None, {})       # (cfg_generation, read at, {pin: live state}): LIVE_TTL_S at most
        self._onewire = (None, None, [])    # (cfg_generation, read at, 1-Wire pins)
        self._live_epoch = 0                # +1 when a fresh read before a switch differs: the layout is new
        self._way_times = {}                # {pin: (way, call)} whose way_write started the running time of the pin
        self._prp_calls = {}                # {pin: call} of the last SET/PULSE over PRP (release_all)
        self._way_on = {}                   # {(way, pin): monotonic time of its last switch away from REST}

    def _dw_pins_of_cfg(self):
        from core.ext_process.core_setup import dw_gpio_pins
        return dw_gpio_pins(self._cfg.get_ext_process_cfg() or [])

    # ------------------------------------------------------------------ layout
    def _current(self):
        """ -> (Layout, {pin: pin_conf} of the read pins, {pin: [why]} of the outputs with remote_set). Reads the
            live inputs on every call (collisions before every command); the layout is new when they changed """
        gpio_cfg = self.gpio.get_gpio_conf() or {}
        rules = self._cfg.get_automation_rules_cfg() or {}
        ports = self._cfg.get_port_CFGs() or {}
        dw = sorted(map(str, self._dw_pins() or ()))
        gen = getattr(self.gpio, 'cfg_generation', 0)
        if self._onewire[0] != gen or self._stale(self._onewire[1]):     # per generation, at most LIVE_TTL_S
            self._onewire = (gen, self._mono(), onewire_pins(self._cfg))  # (SECURITY KANN 2, SEC-540 K4)
        onewire = self._onewire[2]
        inputs = repr((sorted(map(str, input_pins(ports).values())), sorted(automation_owners({}, rules)), dw,
                       onewire if onewire is None else sorted(onewire)))
        key = (getattr(self.gpio, 'cfg_generation', 0), zlib.crc32(inputs.encode('utf-8')))
        snap = self.gpio.get_snapshot() or {}
        outputs = {int(p) for p, v in snap.items() if isinstance(v, Mapping) and v.get('dir_in') is False}
        if self._key is not None and key != self._key:
            self._drop_times(gen_changed=key[0] != self._key[0])
        self._key = key
        releases = repr([repr(gpio_cfg.get(SENSORS_KEY))] + sorted(
            (str(n), sorted(remote_pin_cfg(c).items()), c.get('pin_dir_in'), c.get('value'), c.get('polarity_high'),
             c.get('task_name'), repr(c.get('taken_despite'))) for n, c in gpio_cfg.items() if isinstance(c, Mapping)))
        self._live_state(None)                                      # TTL over: the cache is new
        layout_key = (key, tuple(sorted(outputs)), releases, self._live[:2], self._live_epoch)
        if self._built is not None and self._built[0] == layout_key:
            _k, lay, pins, why = self._built
        else:
            lay, pins, why = self._build(gpio_cfg, rules, ports, dw, outputs, onewire)
            self._built = (layout_key, lay, pins, why)
        return lay, pins, why

    def _build(self, gpio_cfg, rules, ports, dw, outputs, onewire):
        pins, why, limits, names = {}, {}, [], []
        read = out = settable = 0
        for _name, pin_conf in sorted(gpio_cfg.items()) if isinstance(gpio_cfg, Mapping) else ():
            if not str(_name).startswith('pin_') or not isinstance(pin_conf, Mapping):
                continue
            pin, rem = _bcm(pin_conf), remote_pin_cfg(pin_conf)
            if pin is None or not rem['remote_read'] or pin in pins:
                continue
            pins[pin] = pin_conf
            read |= 1 << pin
            if not pin_conf.get('pin_dir_in'):
                out |= 1 << pin
            if rem['remote_name']:
                names.append((pin, rem['remote_name']))
            if not rem['remote_set'] or pin_conf.get('pin_dir_in'):
                continue
            why[pin] = self._why(pin, pin_conf, gpio_cfg, rules, ports, dw, outputs, onewire)
            if why[pin] or len(limits) >= P.NSET_MAX:
                continue
            settable |= 1 << pin
            limits.append(P.PinLimit(pin, rem['remote_max_s'], rem['remote_pulse_ms'],
                                     int(bool(pin_conf.get('value', False)))))
        sensors = tuple(P.Sensor(idx, pin, kind) for idx, _n, pin, kind in released_sensors(gpio_cfg))
        lay = P.Layout(read_mask=read, out_mask=out, set_mask=settable & out & read,
                       limits=tuple(sorted(limits)), sensors=sensors, names=tuple(sorted(names)))
        return lay, pins, why

    def _stale(self, read_at) -> bool:
        return read_at is None or not 0 <= self._mono() - read_at < LIVE_TTL_S

    def _read_live(self, pin):
        ask = getattr(self.gpio, 'pin_live', None)
        try:
            state = ask(pin) if callable(ask) else None
        except Exception as ex:
            logger.warning(LOG_TAG + f"pin {pin}: live state not read ({type(ex).__name__})")
            state = None
        return state if isinstance(state, str) and state else None

    def _live_state(self, pin):
        """ what the kernel shows for a pin to release ('gpio', its ALT function, None = not known), cached per
            cfg_generation for at most LIVE_TTL_S (pinctrl is a process); a switch reads its pin fresh
            (_fresh). Not known locks fail closed (remote_conflicts). pin None: only renews a stale cache """
        gen = getattr(self.gpio, 'cfg_generation', 0)
        if self._live[0] != gen or self._stale(self._live[1]):
            self._live = (gen, self._mono(), {})
        if pin is None:
            return None
        if pin not in self._live[2]:
            self._live[2][pin] = self._read_live(pin)
        return self._live[2][pin]

    def _fresh(self, pins, released_only: bool = True):
        """ SECURITY>KOORDINATION-540 K4: before a switch its pins are read again (a dtoverlay or pinctrl at
            run time); a different state builds the layout anew. released_only: only pins with remote_set (PRP);
            another way (way_check) has its own release and asks for its pin """
        self._live_state(None)
        lay, _pins, why = self._current()
        for pin in pins:
            if not 0 <= pin < P.PIN_COUNT or (released_only and not (lay.set_mask >> pin & 1 or pin in why)):
                continue            # not released for remote_set: no process (the answer is NOT_RELEASED)
            state = self._read_live(pin)
            if pin not in self._live[2] or self._live[2][pin] != state:
                self._live[2][pin] = state
                self._live_epoch += 1

    def _why(self, pin, pin_conf, gpio_cfg, rules, ports, dw, outputs, onewire) -> list:
        why = remote_conflicts(pin, gpio_cfg, rules, ports, dw, live=self._live_state(pin), onewire=onewire)
        if pin_conf.get('value', False) is None:
            why.append('no_rest')
        if pin not in outputs:
            why.append('busy')          # the hardware thread does not hold it as output (EBUSY, setup failed)
        return why

    def _drop_times(self, gen_changed: bool):
        """ the collision inputs or the pin config changed: every remote time ends. A reinit wrote the rest
            values already (and the worker dropped the times); otherwise REST is written here """
        gone = self.gpio.clear_times()
        self._way_times.clear()
        self._prp_calls.clear()
        if gen_changed or not gone:
            return
        pin_cfg = self.gpio.get_pin_conf() or {}
        for pin in gone:
            conf = pin_cfg.get(f'pin_{pin}') or {}
            rest = conf.get('value', False)
            if rest is None:
                continue
            try:
                self.gpio.timed_write(pin, bool(rest), None)
            except Exception as ex:     # the hardware thread logs the write itself
                logger.error(LOG_TAG + f"pin {pin}: rest value after a change not set ({type(ex).__name__})")

    def layout(self) -> P.Layout:
        with self._lock:
            return self._current()[0]

    # ------------------------------------------------------------------ state
    def state(self):
        with self._lock:
            lay, pins, _why = self._current()
        snap = self.gpio.get_snapshot() or {}
        level = valid = 0
        times = []
        for pin, pin_conf in pins.items():
            entry = snap.get(pin)
            raw = entry.get('level') if isinstance(entry, Mapping) else None
            if raw is None:
                continue
            logical = bool(raw) if pin_conf.get('polarity_high', 1) else not bool(raw)
            valid |= 1 << pin
            level |= int(logical) << pin
            times.append(float(entry.get('time') or 0))
        age = U16 if not times else max(0, min(U16, int(self._wall() - min(times))))
        held = []
        for pin, left in sorted((self.gpio.times_left() or {}).items()):
            if lay.read_mask >> int(pin) & 1:
                held.append((int(pin), min(U16, int(math.ceil(left)))))
        return level & lay.read_mask, valid & lay.read_mask, age, held[:P.NHELD_MAX]

    # ------------------------------------------------------------------ switching
    def _check(self, lay, why, pin):
        """ None = may switch, else the result code (release and collisions, live) """
        if not 0 <= pin < P.PIN_COUNT or not lay.set_mask >> pin & 1:
            if why.get(pin):
                self._log_conflict(pin, why[pin])
                return P.R_CONFLICT
            return P.R_NOT_RELEASED
        return None

    @staticmethod
    def _log_conflict(pin, why):
        log_throttled(logger, logging.WARNING, ('remote_gpio_conflict', pin),
                      LOG_TAG + f"pin {pin}: refused, held by {', '.join(why)}")

    def _write(self, pin, value, dur_s, pulse=False):
        """ -> (result, level 0/1 or None) """
        try:
            ok, back = self.gpio.timed_write(pin, bool(value), dur_s, pulse)
        except TimeoutError:
            raise                       # the caller answers BUSY; the end time stays (write_until)
        except (IOError, ValueError) as ex:
            log_throttled(logger, logging.ERROR, ('remote_gpio_hw', pin),
                          LOG_TAG + f"pin {pin}: not switched ({type(ex).__name__}: {ex})")
            return P.R_HW_ERROR, None
        level = None if back is None else int(bool(back))
        if not ok or level != int(bool(value)):
            log_throttled(logger, logging.ERROR, ('remote_gpio_hw', pin),
                          LOG_TAG + f"pin {pin}: write {int(bool(value))} gave {level} ({'ok' if ok else 'failed'})")
            return P.R_HW_ERROR, level
        return P.R_DONE, level

    # ------------------------------------------------------------------ other ways (PRIO 107: MQTT)
    def way_lock(self):
        """ the lock of this side (reentrant): another way holds it around way_check and way_write, so the
            check and the write see the same state (SECURITY>DIREWOLF-18 KANN 1) """
        return self._lock

    def way_check(self, pin: int, fresh: bool = True):
        """ for another way with its own release flag (poptGPIO.mqtt_gate): -> (pin_conf or None, [why]) with
            the same checks as remote_set - remote_conflicts with live state, 1-Wire, taken_despite, plus
            'no_rest' and 'busy' (not held as output). Updates the inputs first (a change ends running times) """
        with self._lock:
            if fresh:                       # a switch reads its pin anew (K4); a display (pins) takes the cache
                self._fresh([int(pin)], released_only=False)
            self._current()
            gpio_cfg = self.gpio.get_gpio_conf() or {}
            conf = None
            for name, entry in sorted(gpio_cfg.items()) if isinstance(gpio_cfg, Mapping) else ():
                if str(name).startswith('pin_') and isinstance(entry, Mapping) and _bcm(entry) == int(pin):
                    conf = entry
                    break
            if conf is None:
                return None, ['not_set_up']
            snap = self.gpio.get_snapshot() or {}
            outputs = {int(p) for p, v in snap.items() if isinstance(v, Mapping) and v.get('dir_in') is False}
            rules = self._cfg.get_automation_rules_cfg() or {}
            ports = self._cfg.get_port_CFGs() or {}
            dw = sorted(map(str, self._dw_pins() or ()))
            return conf, self._why(int(pin), conf, gpio_cfg, rules, ports, dw, outputs, self._onewire[2])

    def way_write(self, pin: int, value: int, dur_s, way: str, call=None):
        """ switch for another way after way_check (same lock, same write_until with the emergency brake):
            -> (result, level); a dur_s marks the running time as the way's (way_running, release_all).
            TimeoutError: the hardware thread did not answer (the caller says busy) """
        with self._lock:
            pin = int(pin)
            self._way_times.pop(pin, None)
            res = self._write(pin, int(value), dur_s)
            if dur_s and res[0] == P.R_DONE:
                self._way_times[pin] = (str(way), call)
                self._way_on[(str(way), pin)] = self._mono()
            return res

    def way_since_on(self, pin: int, way: str):
        """ seconds since this way last switched the pin away from REST (way_write with a time), None: never """
        with self._lock:
            t = self._way_on.get((str(way), int(pin)))
            return None if t is None else max(0.0, self._mono() - t)

    def way_running(self, pin: int, way: str) -> bool:
        """ True while the running time of the pin is the one this way started (no SET or PULSE of PRP and no
            change of the inputs since) """
        with self._lock:
            pin = int(pin)
            if (self._way_times.get(pin) or (None,))[0] != str(way):
                return False
            if pin not in (self.gpio.times_left() or {}):
                self._way_times.pop(pin, None)
                return False
            return True

    def release_all(self, way=None, call=None) -> list:
        """ SECURITY>KOORDINATION-540 SOLL 4, "switching off always works": every running time of the way ends
            NOW with the pin's REST (way None: all ways; WAY_PRP: the times of SET/PULSE over PRP; call: only the
            times this caller started). For: MQTT bridge stopped, ui_gpio_enabled off, a right withdrawn.
            -> [(pin, way, call, outcome)] for the caller's audit; outcome 'ok', 'hw_error' or 'busy' (no answer
            in 2 s: the end time then stays due, the hardware thread writes REST when it is free) """
        out = []
        with self._lock:
            left = self.gpio.times_left() or {}
            pin_cfg = self.gpio.get_pin_conf() or {}
            for pin in sorted(int(p) for p in left):
                owner, by = self._way_times.get(pin) or (WAY_PRP, self._prp_calls.get(pin))
                if (way is not None and owner != str(way)) or (call is not None and by != call):
                    continue
                rest = (pin_cfg.get(f'pin_{pin}') or {}).get('value', False)
                if rest is None:
                    continue                # no rest value: never written (the worker had no time either)
                try:
                    outcome = 'ok' if self._write(pin, int(bool(rest)), None)[0] == P.R_DONE else 'hw_error'
                except TimeoutError:
                    outcome = 'busy'
                if outcome == 'ok':
                    self._way_times.pop(pin, None)
                    self._prp_calls.pop(pin, None)
                logger.info(LOG_TAG + f"pin {pin}: time of {owner} ended ({outcome})")
                out.append((pin, owner, by, outcome))
        return out

    def set_pins(self, entries, call=None, way=None) -> list:
        """ [(pin, value, dur_s)] -> [(pin, result, level)] in their order. call / way: for the caller's audit """
        out = []
        with self._lock:
            self._fresh([int(e[0]) for e in entries])
            lay, _pins, why = self._current()
            limits = {lim.pin: lim for lim in lay.limits}
            for pin, value, dur in entries:
                pin, value, dur = int(pin), int(value), int(dur)
                result = self._check(lay, why, pin)
                lim = limits.get(pin)
                if result is None and (lim is None or value not in (0, 1)):
                    result = P.R_NOT_RELEASED
                if result is None and value != lim.rest and lim.max_on_s and not 0 < dur <= lim.max_on_s:
                    result = P.R_TOO_LONG
                if result is not None:
                    out.append((pin, result, None))
                    continue
                timed = dur if value != lim.rest and dur > 0 else None      # REST or dur 0: no end time
                self._way_times.pop(pin, None)                              # the time is PRP's now
                self._prp_calls[pin] = call
                out.append((pin,) + self._write(pin, value, timed))
        return out

    def pulse(self, pin, ms, call=None, way=None):
        """ -> (result, level): the pin goes to the opposite of REST for ms (at least MIN_PULSE_MS, never more
            than MAX_PULSE_MS of the pin), then back to the level before the pulse """
        with self._lock:
            pin = int(pin)
            self._fresh([pin])
            lay, _pins, why = self._current()
            result = self._check(lay, why, pin)
            if result is not None:
                return result, None
            lim = {x.pin: x for x in lay.limits}.get(pin)
            if lim is None:
                return P.R_NOT_RELEASED, None
            ms = max(int(ms), MIN_PULSE_MS)
            if not lim.max_pulse_ms or ms > lim.max_pulse_ms:
                return P.R_TOO_LONG, None
            self._way_times.pop(pin, None)
            self._prp_calls[pin] = call
            return self._write(pin, 1 - int(lim.rest), ms / 1000.0, pulse=True)

    # ------------------------------------------------------------------ sensors
    def sensors(self):
        """ (age_s, [(idx, value or None, stale)]): last values of the store, no read on demand. value in 0.1 of
            the metric unit (int16); stale: the last read failed or is older than three read intervals """
        with self._lock:
            gpio_cfg = self.gpio.get_gpio_conf() or {}
        now = self._wall()
        out, ages = [], []
        for idx, name, _pin, _kind in released_sensors(gpio_cfg):
            rd = self._store.get(name)
            value = getattr(rd, 'value', None)
            if not isinstance(value, (int, float)) or isinstance(value, bool):
                out.append((idx, None, False))
                continue
            age = max(0.0, now - float(rd.time))
            ages.append(age)
            max_age = rd.max_age if isinstance(rd.max_age, (int, float)) else STALE_DEFAULT_S
            stale = rd.status != 'ok' or age > max_age
            out.append((idx, max(-INT16, min(INT16, int(round(value * P.KIND_SCALE)))), bool(stale)))
        age_s = 0 if not out else (U16 if not ages else min(U16, int(max(ages))))
        return age_s, out


_instance = None
_instance_lock = threading.Lock()


def get_remote_gpio(core=None) -> Optional[RemoteGpio]:
    """ the GPIO side of the running GPIO part, None without one (PRP answers NO_DEVICE) """
    global _instance
    get = getattr(core, 'get_GPIO', None)
    gpio = get() if callable(get) else None
    if gpio is None or not callable(getattr(gpio, 'timed_write', None)):
        return None
    with _instance_lock:
        if _instance is None or _instance.gpio is not gpio:
            _instance = RemoteGpio(gpio)
        return _instance


__all__ = ['RemoteGpio', 'get_remote_gpio', 'remote_pin_cfg', 'release_problems', 'released_sensors',
           'sensor_kind', 'clean_name', 'onewire_pins', 'confirm_unknown', 'withdraw_unknown',
           'REMOTE_PIN_DEFAULTS', 'SENSORS_KEY',
           'MIN_PULSE_MS', 'LIVE_GPIO', 'ONEWIRE_UNKNOWN', 'USUAL_BUS_PINS']
