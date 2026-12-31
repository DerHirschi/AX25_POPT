"""
Sensor store and sensor sources (DEV-Automation S3). Tk-free, standard library only.

All sensors write into ONE runtime store (value, kind, source, time, status); nothing goes
into the config. Values are stored metric (°C, hPa, %, s), display and $Var convert with
cfg/units.py. The sources are read in the thread 'popt_sensors', never in the GUI thread
(1-Wire takes ~800 ms per DS18B20).

Names (plan F6): fixed for system values, free for sensors, old 1-Wire names stay valid

    $cpuTemp $load $memFree $diskFree $uptimeSys      system (CpuTempSource, SystemSource)
    $sens.<device>.temp | .press | .hum                Kernel IIO, e.g. $sens.bme280.temp
    $gpio<pin>                                         GPIO input, logical 0/1
    $1wire-<n>                                         1-Wire DS18B20 (as before)

A $Var gives the bare number in the display unit (°F/inHg if imperial), no unit sign:
beacons stay plain ASCII, same as 1-Wire before. 'n/a' if there is no current value.

    STORE                         the store (module wide, thread safe)
    SensorManager(sources).start() / .stop()
    replace_sensor_vars(text)     used by cli/StringVARS before the system variables
"""
import glob
import logging
import os
import re
import shutil
import threading
import time

from cfg import units
from cfg.log_helpers import Throttle, log_throttled
from cfg.logger_config import logger

# kinds and how they are shown
TEMPERATURE = 'temperature'     # °C
PRESSURE = 'pressure'           # hPa
HUMIDITY = 'humidity'           # % rel.
PERCENT = 'percent'             # %
LOAD = 'load'                   # load average
DURATION = 'duration'           # s
LEVEL = 'level'                 # 0/1
TEXT = 'text'                   # text of a rule variable ($Var from automation/manager.py)

# kinds that go into the history (statistics provider 'sensors'); uptime is no curve
HISTORY_KINDS = (TEMPERATURE, PRESSURE, HUMIDITY, PERCENT, LOAD, LEVEL)

OK = 'ok'
ERROR = 'error'
MISSING = 'missing'             # R83: a configured sensor is gone from its bus (1-Wire)
STALE_FACTOR = 3                # a value older than 3 intervals is not shown any more

SYS_PATH = '/sys'
PROC_PATH = '/proc'


class Reading:
    __slots__ = ('name', 'value', 'kind', 'source', 'time', 'status', 'max_age', 'reason')

    def __init__(self, name, value, kind, source, ts, status=OK, max_age=None, reason=''):
        self.name = name
        self.value = value
        self.kind = kind
        self.source = source
        self.time = ts
        self.status = status
        self.max_age = max_age
        self.reason = reason              # R83: why status is not ok ('crc', 'eio', 'power_on', ...)

    def to_dict(self) -> dict:
        return {k: getattr(self, k) for k in self.__slots__}


class SensorStore:
    """ {name: Reading}, thread safe """

    def __init__(self, clock=time.time):
        self._lock = threading.Lock()
        self._data = {}
        self._clock = clock

    def set(self, name: str, value, kind: str, source: str, max_age=None, status=OK, reason=''):
        with self._lock:
            self._data[name] = Reading(name, value, kind, source, self._clock(), status, max_age, reason)

    def mark_error(self, source: str):
        """ the source failed: its values stay, status 'error' (they age out with max_age) """
        with self._lock:
            for rd in self._data.values():
                if rd.source == source:
                    rd.status = ERROR

    def drop_source(self, source: str, keep=()):
        """ remove the values of a source that are not in `keep` (sensor gone / renamed) """
        with self._lock:
            for name in [n for n, rd in self._data.items() if rd.source == source and n not in keep]:
                del self._data[name]

    def get(self, name: str):
        with self._lock:
            return self._data.get(name)

    def value(self, name: str):
        """ current value or None (missing or too old) """
        rd = self.get(name)
        if rd is None or rd.value is None:
            return None
        if rd.max_age is not None and self._clock() - rd.time > rd.max_age:
            return None
        return rd.value

    def names(self) -> list:
        with self._lock:
            return sorted(self._data)

    def snapshot(self) -> dict:
        with self._lock:
            return {n: rd.to_dict() for n, rd in self._data.items()}

    def clear(self):
        with self._lock:
            self._data.clear()


STORE = SensorStore()


# ---------------------------------------------------------------------------- display
def _duration(sec) -> str:
    sec = int(sec)
    days, rest = divmod(sec, 86400)
    hours, rest = divmod(rest, 3600)
    if days:
        return f"{days}d,{hours}h"
    return f"{hours}h,{rest // 60}m"


def display_value(value, kind: str, cfg=None) -> str:
    """ bare number in the display unit (no unit sign); 'n/a' for None """
    if value is None:
        return 'n/a'
    if kind == TEXT:
        return str(value)
    try:
        value = float(value)
    except (TypeError, ValueError):
        return 'n/a'
    if kind == TEMPERATURE:
        return f"{units.to_display_temperature(value, cfg):.1f}"
    if kind == PRESSURE:
        if units.is_imperial(cfg):
            return f"{units.to_display_pressure(value, cfg):.2f}"
        return f"{value:.1f}"
    if kind in (HUMIDITY, PERCENT):
        return f"{value:.0f}"
    if kind == LOAD:
        return f"{value:.2f}"
    if kind == DURATION:
        return _duration(value)
    if kind == LEVEL:
        return '1' if value else '0'
    return f"{value:g}"


def display_unit(kind: str, cfg=None) -> str:
    return {
        TEMPERATURE: units.temperature_unit(cfg),
        PRESSURE: units.pressure_unit(cfg),
        HUMIDITY: '%',
        PERCENT: '%',
    }.get(kind, '')


FIXED_NAMES = ('cpuTemp', 'load', 'memFree', 'diskFree', 'uptimeSys')
# a sensor variable without a sensor (not there, not read yet) -> 'n/a', not the bare name in a beacon
_MISSING_NAME = re.compile(r'^(?:sens\.[a-z0-9_-]+\.(?:temp|press|hum)|gpio\d+|' + '|'.join(FIXED_NAMES) + r')\Z')
# a variable is the WHOLE name after '$' (review R19 S-A2): '$gpio1' must not eat '$gpio17'
_VAR_TOKEN = re.compile(r'\$([A-Za-z0-9_][A-Za-z0-9_.\-]*)')


def _cuts(token: str):
    """ the whole token first, then shorter only at '.' or '-' ('$cpuTemp.' at the end of a sentence,
    '$ver-1'); never inside a word ('$loadavg' is not '$load' + 'avg') """
    yield len(token)
    for idx in range(len(token) - 1, 0, -1):
        if token[idx] in '.-':
            yield idx


def replace_vars(text: str, lookup) -> str:
    """ ONE regex pass over the text: '$name' -> lookup(name) (str, None = not a variable, stays).
    Replaced values are not scanned again (a value with '$' cannot pull in another variable). """
    if '$' not in text:
        return text

    def _sub(match):
        token = match.group(1)
        for cut in _cuts(token):
            val = lookup(token[:cut])
            if val is not None:
                return str(val) + token[cut:]
        return match.group(0)
    return _VAR_TOKEN.sub(_sub, text)


def sensor_lookup(store: SensorStore = None, cfg=None):
    """ lookup(name) for replace_vars: display value of a sensor, 'n/a' for a sensor variable without
    a value, None for anything else """
    store = store or STORE

    def _look(name):
        rd = store.get(name)
        if rd is not None:
            return display_value(store.value(name), rd.kind, cfg)
        if _MISSING_NAME.match(name):
            return 'n/a'
        return None
    return _look


def replace_sensor_vars(text: str, store: SensorStore = None, cfg=None) -> str:
    """ '$name' -> display value of the sensor (whole names only, see replace_vars) """
    return replace_vars(text, sensor_lookup(store, cfg))


# ---------------------------------------------------------------------------- file helpers
def _read(path: str) -> str:
    with open(path, 'r') as f:
        return f.read().strip()


def _read_float(path: str):
    """ IIO and thermal files are int OR decimal strings ('8010.000000000', BME280 on Pi 1) """
    try:
        return float(_read(path))
    except (OSError, ValueError):
        return None


# ---------------------------------------------------------------------------- sources
class SensorSource:
    """ read() -> [(name, value, kind)]; raise on a hard error (store marks the values) """
    id = ''
    interval = 10.0

    def available(self) -> bool:
        return True

    def read(self) -> list:
        return []


class CpuTempSource(SensorSource):
    id = 'cpu'
    interval = 10.0

    def __init__(self, sys_path=SYS_PATH):
        self._base = os.path.join(sys_path, 'class', 'thermal')
        self._path = None

    def _zone(self):
        if self._path is None:
            zones = sorted(glob.glob(os.path.join(self._base, 'thermal_zone*')))
            pick = None
            for zone in zones:
                try:
                    ztype = _read(os.path.join(zone, 'type')).lower()
                except OSError:
                    continue
                if 'cpu' in ztype or 'soc' in ztype:
                    pick = zone
                    break
            pick = pick or (zones[0] if zones else '')
            self._path = os.path.join(pick, 'temp') if pick else ''
        return self._path

    def available(self) -> bool:
        return bool(self._zone()) and os.path.isfile(self._zone())

    def read(self) -> list:
        val = _read_float(self._zone())
        if val is None:
            raise IOError(f"cannot read {self._zone()}")
        return [('cpuTemp', round(val / 1000.0, 1), TEMPERATURE)]


class SystemSource(SensorSource):
    id = 'system'
    interval = 10.0

    def __init__(self, proc_path=PROC_PATH, disk_path='.', loadavg=None, disk_usage=None):
        self._proc = proc_path
        self._disk = disk_path
        self._loadavg = loadavg or getattr(os, 'getloadavg', None)
        self._disk_usage = disk_usage or shutil.disk_usage

    def _meminfo(self):
        vals = {}
        for line in _read(os.path.join(self._proc, 'meminfo')).splitlines():
            key, _, rest = line.partition(':')
            parts = rest.split()
            if parts:
                vals[key.strip()] = float(parts[0])
        if vals.get('MemTotal') and 'MemAvailable' in vals:
            return round(vals['MemAvailable'] * 100.0 / vals['MemTotal'], 1)
        return None

    def read(self) -> list:
        out = []
        if self._loadavg:
            try:
                out.append(('load', round(self._loadavg()[0], 2), LOAD))
            except OSError:
                pass
        try:
            out.append(('uptimeSys', float(_read(os.path.join(self._proc, 'uptime')).split()[0]), DURATION))
        except (OSError, ValueError, IndexError):
            pass
        try:
            mem = self._meminfo()
            if mem is not None:
                out.append(('memFree', mem, PERCENT))
        except (OSError, ValueError):
            pass
        try:
            du = self._disk_usage(self._disk)
            if du.total:
                out.append(('diskFree', round(du.free * 100.0 / du.total, 1), PERCENT))
        except OSError:
            pass
        return out


# channel -> (short name, kind, factor from the IIO unit to the store unit)
IIO_CHANNELS = (
    ('temp', 'temp', TEMPERATURE, 0.001),                   # m°C -> °C
    ('pressure', 'press', PRESSURE, 10.0),                  # kPa -> hPa
    ('humidityrelative', 'hum', HUMIDITY, 0.001),           # m% -> %
)


class IioSource(SensorSource):
    """ Kernel IIO drivers (BME280/BMP280 via dtoverlay=i2c-sensor, ...): the kernel compensates.
    in_<chan>_input, else (in_<chan>_raw + _offset) * _scale (same unit, IIO ABI). """
    id = 'iio'
    interval = 30.0

    def __init__(self, sys_path=SYS_PATH):
        self._base = os.path.join(sys_path, 'bus', 'iio', 'devices')

    def devices(self) -> list:
        """ [(sensor name, path)]: 'bme280', a second one 'bme280_2' (order of iio:deviceN) """
        out, seen = [], {}
        paths = glob.glob(os.path.join(self._base, 'iio:device*'))
        for path in sorted(paths, key=lambda p: int(p.rsplit('device', 1)[-1] or 0)):
            try:
                name = _read(os.path.join(path, 'name')) or 'iio'
            except OSError:
                name = 'iio'
            name = ''.join(c for c in name.lower() if c.isalnum() or c in '_-') or 'iio'
            seen[name] = seen.get(name, 0) + 1
            out.append((name if seen[name] == 1 else f"{name}_{seen[name]}", path))
        return out

    def available(self) -> bool:
        return bool(glob.glob(os.path.join(self._base, 'iio:device*')))

    @staticmethod
    def _channel(path: str, chan: str):
        val = _read_float(os.path.join(path, f'in_{chan}_input'))
        if val is not None:
            return val
        raw = _read_float(os.path.join(path, f'in_{chan}_raw'))
        if raw is None:
            return None
        offset = _read_float(os.path.join(path, f'in_{chan}_offset')) or 0.0
        scale = _read_float(os.path.join(path, f'in_{chan}_scale'))
        return (raw + offset) * (scale if scale is not None else 1.0)

    def read(self) -> list:
        out = []
        for name, path in self.devices():
            for chan, short, kind, factor in IIO_CHANNELS:
                val = self._channel(path, chan)
                if val is not None:
                    out.append((f"sens.{name}.{short}", round(val * factor, 2), kind))
        return out


class OneWireSource(SensorSource):
    """ DS18B20 as configured in the 1-Wire settings ($1wire-<n>); also feeds the old runtime
    values of fnc/one_wire_fnc (W1), so the 1-Wire settings tab keeps working. """
    id = '1wire'

    def __init__(self, get_cfg=None, get_interval=None, read_temp=None, is_device=None, set_old=None,
                 read_w1=None):
        from cfg.popt_config import POPT_CFG
        from fnc import one_wire_fnc
        self._get_cfg = get_cfg or POPT_CFG.get_1wire_sensor_cfg
        self._get_interval = get_interval or POPT_CFG.get_1wire_loop_timer
        self._read_temp = read_temp or one_wire_fnc.get_1wire_temperature
        # R83: (°C or None, reason) per sensor; an injected read_temp keeps the old (°C, °F)/() reader
        self._read_w1 = read_w1 or (None if read_temp else one_wire_fnc.read_1wire)
        self._is_device = is_device or one_wire_fnc.is_1wire_device
        self._set_old = set_old or one_wire_fnc.set_1wire_value

    @property
    def interval(self):
        try:
            return max(5.0, float(self._get_interval()))
        except (TypeError, ValueError):
            return 60.0

    def available(self) -> bool:
        return bool(self._is_device()) and bool(self._get_cfg())

    def read(self) -> list:
        out = []
        for text_var, sens_cfg in self._get_cfg().items():
            dev = (sens_cfg or {}).get('device_path', '')
            if not dev:
                continue
            name = text_var.lstrip('$')
            if self._read_w1 is None:                    # an injected legacy reader: (°C, °F) or ()
                temp = self._read_temp(dev)
                val = temp[0] if temp else None
                self._set_old(text_var, val)
                out.append((name, val, TEMPERATURE))
                continue
            try:                                         # R83 GCV-24: per sensor, the others go on
                val, reason = self._read_w1(dev)
            except Exception as ex:                      # noqa: BLE001 - never one sensor for all
                val, reason = None, type(ex).__name__
            self._set_old(text_var, val)
            if val is not None:
                out.append((name, val, TEMPERATURE))
            else:
                out.append((name, None, TEMPERATURE, MISSING if reason == 'missing' else ERROR, str(reason)))
        return out


class GpioInputSource(SensorSource):
    """ logical level of the GPIO input pins (snapshot of the hardware thread, no hardware access) """
    id = 'gpio'
    interval = 1.0

    def __init__(self, get_gpio):
        self._get_gpio = get_gpio

    def available(self) -> bool:
        return hasattr(self._get_gpio(), 'get_snapshot')

    def read(self) -> list:
        gpio = self._get_gpio()
        if not hasattr(gpio, 'get_snapshot'):
            return []
        out = []
        for pin, state in sorted(gpio.get_snapshot().items()):
            if not state.get('dir_in'):
                continue
            try:
                val = gpio.get_pin_val(pin)
            except IOError:
                continue
            out.append((f"gpio{pin}", None if val is None else int(bool(val)), LEVEL))
        return out


def default_sources(get_gpio=None, disk_path='.') -> list:
    sources = [CpuTempSource(), SystemSource(disk_path=disk_path), IioSource(), OneWireSource()]
    if get_gpio is not None:
        sources.append(GpioInputSource(get_gpio))
    return sources


# ---------------------------------------------------------------------------- manager
def _autosave_seconds() -> float:
    """ autosave interval of the core (GUI parameter 'param_autosave', minutes), at least 60 s """
    try:
        from cfg.popt_config import POPT_CFG
        minutes = float(POPT_CFG.load_guiPARM_main().get('param_autosave', 60) or 60)
    except Exception:
        minutes = 60.0
    return max(60.0, minutes * 60.0)


class SensorManager:
    """ reads every source at its interval in the thread 'popt_sensors' """
    TICK = 0.5

    def __init__(self, sources, store: SensorStore = None, clock=time.monotonic, history=None,
                 history_path: str = None, save_every=None, data_ok=None):
        """ history: SensorHistory for the statistics provider 'sensors' (S3b), None = HISTORY;
        history_path: JSON file, loaded at start(), saved in the autosave interval of the core
        (save_every() -> seconds, default: GUI parameter 'param_autosave' in minutes) and at stop(),
        in this thread (not the GUI thread); None = memory only. data_ok() -> bool: the core's check that the
        data folder is still the one PoPT started with (PoPTCore.data_dir_ok); False: nothing is saved """
        self._sources = list(sources)
        self.store = store or STORE
        self._clock = clock
        if history is None:
            from automation.sensor_history import HISTORY
            history = HISTORY
        self.history = history
        self._history_path = history_path
        self._save_every = save_every or _autosave_seconds
        self._data_ok = data_ok
        self._next_save = None
        self._throttle = Throttle()     # own counter (hint DEV-Core): no effect on other modules' logs
        self._due = {}
        self._stop = threading.Event()
        self._thread = None

    def poll(self, force=False):
        """ one round: every due source (also callable without the thread, e.g. tests/CLI) """
        now = self._clock()
        for src in self._sources:
            if not force and now < self._due.get(src.id, 0.0):
                continue
            interval = float(src.interval)
            self._due[src.id] = now + interval
            self._read_source(src, interval)

    def _read_source(self, src, interval: float):
        try:
            if not src.available():
                self.store.drop_source(src.id)
                return
            values = src.read()
        except Exception as ex:
            self.store.mark_error(src.id)
            log_throttled(logger, logging.WARNING, ('sensors', src.id), f"Sensors: source {src.id}: {ex}",
                          throttle=self._throttle)
            return
        max_age = interval * STALE_FACTOR
        for name, value, kind, *state in values:        # state: (status, reason) - R83, 1-Wire per sensor
            self.store.set(name, value, kind, src.id, max_age, *state)
            if kind in HISTORY_KINDS and value is not None:
                self.history.add(name, kind, value)
        self.store.drop_source(src.id, keep={v[0] for v in values})

    def _save_due(self):
        """ saves the history when the autosave interval is over (DEV-Statistik: not only at the end) """
        if not self._history_path:
            return
        now = self._clock()
        if self._next_save is None:
            self._next_save = now + self._save_every()
            return
        if now >= self._next_save:
            self._next_save = now + self._save_every()
            self._save()

    def _save(self):
        """ not when the data folder is gone or was replaced while PoPT ran (bug hunt R42, CORE>PLAN-AUTOMATION-17):
        a new, half data folder would be left behind. A failing check counts as 'gone' (fail closed). """
        if self._data_ok is not None:
            try:
                ok = self._data_ok() is True
            except Exception as ex:
                log_throttled(logger, logging.ERROR, ('sensors', 'data_ok'), f"Sensors: data folder check: {ex!r}",
                              throttle=self._throttle)
                ok = False
            if not ok:
                log_throttled(logger, logging.WARNING, ('sensors', 'data_gone'),
                              "Sensors: data folder gone or replaced - history not saved", throttle=self._throttle)
                return False
        return self.history.save(self._history_path)

    def _run(self):
        while not self._stop.is_set():
            try:
                self.poll()
                self._save_due()
            except Exception:
                log_throttled(logger, logging.ERROR, ('sensors', 'loop'), "Sensors: loop error", exc_info=True,
                              throttle=self._throttle)
            self._stop.wait(self.TICK)

    def start(self):
        if self._thread is not None and self._thread.is_alive():
            return
        if self._history_path:
            self.history.load(self._history_path)
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name='popt_sensors', daemon=True)
        self._thread.start()

    def stop(self, timeout=2.0):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)
            self._thread = None
        if self._history_path:
            self._save()

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()
