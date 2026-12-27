"""
PoPT GPIO backends (DEV-Automation S1).

One backend does the hardware access for all pins. Levels here are PHYSICAL levels
(True = high); the logical value / polarity is handled by poptGPIO_main.

    setup(pin, dir_in, level=None) -> bool   pin as input, or as output (optional start level)
    write(pin, level) -> bool                only for pins set up as output
    read_many(pins) -> {pin: bool or None}   one call for all pins where the backend can
    release(pin) -> bool                     give the pin back (sysfs: unexport)
    info() -> str                            for the log / GUI

select_backend() picks the first available one (A2: the method depends on the OS):
own ioctl on /dev/gpiochip (gpio_ioctl.py, S2), gpiod if installed (gpio_gpiod.py), pinctrl
(Raspberry Pi OS), then sysfs with the chip base (G4). Pin numbers are always BCM numbers.
"""
import os
import re
import shutil
import subprocess
import sys
import threading

from cfg.constant import GPIO_PATH
from cfg.logger_config import logger
from poptGPIO.pin_check import pin_function, pinctrl_alt, pinctrl_func

LOG_TAG = 'poptGPIO: '
CMD_TIMEOUT = 2.0           # s, one pinctrl call normally takes ~3 ms

# "17: op -- pd | hi // GPIO17 = output"  /  " 4: ip    pn | hi // GPIO4 = input"
_PINCTRL_LINE = re.compile(r'^\s*(\d+):\s*(\S+).*?\|\s*(hi|lo)\b')


class GpioBackend:
    name = 'none'

    def __init__(self):
        self._out = set()           # pins set up as output
        self._held = set()          # every pin set up and not released (in or out)
        self._lock = threading.Lock()

    @classmethod
    def available(cls):
        return False

    def setup(self, pin: int, dir_in: bool, level=None) -> bool:
        raise NotImplementedError

    def write(self, pin: int, level: bool) -> bool:
        raise NotImplementedError

    def read_many(self, pins) -> dict:
        raise NotImplementedError

    def read(self, pin: int):
        return self.read_many([pin]).get(pin)

    def release(self, pin: int) -> bool:
        with self._lock:
            self._out.discard(pin)
            self._held.discard(pin)
        return True

    def held_pins(self) -> set:
        """ every pin this backend has set up and not released yet """
        with self._lock:
            return set(self._held)

    def close_all(self) -> bool:
        """ End: release every held pin (line FDs, sysfs exports), review R19 S-A1 """
        ok = True
        for pin in sorted(self.held_pins()):
            try:
                ok = bool(self.release(pin)) and ok
            except Exception as ex:
                logger.error(f"poptGPIO: release pin {pin} failed: {ex}")
                ok = False
        return ok

    def is_output(self, pin: int) -> bool:
        with self._lock:
            return pin in self._out

    def _mark(self, pin: int, dir_in: bool):
        with self._lock:
            self._held.add(pin)
            if dir_in:
                self._out.discard(pin)
            else:
                self._out.add(pin)

    def info(self) -> str:
        return self.name

    def pin_state(self, pin: int) -> dict:
        """ read-only state for the pin check: {'alt': ALT function or None, 'used_by': holder or None}
            (pinctrl; without it raspi-gpio or the debugfs pinmux) """
        alt = pinctrl_alt(pin)
        if alt is None:                     # the other ways: an ALT any of them shows counts (as pin_live)
            alt = pin_function(pin, ways=('raspi-gpio', 'debugfs'))[1]
        return dict(alt=alt, used_by=None)

    def pin_readable(self, pin: int) -> bool:
        """ True if the function of the pin can be read now (pinctrl, raspi-gpio or debugfs) """
        return self.pin_live(pin)[0]

    def pin_live(self, pin: int):
        """ R72 remote GPIO: (readable, ALT function or None) from one read of all ways (pinctrl, raspi-gpio,
            debugfs; an ALT from any of them wins) - readability and function never from two separate queries
            (SECURITY>DIREWOLF-13 SOLL 1) """
        return pin_function(pin)


# ---------------------------------------------------------------------------- pinctrl
class PinctrlBackend(GpioBackend):
    """ Raspberry Pi OS 'pinctrl' (Bookworm and newer). One process per call, no shell. """
    name = 'pinctrl'

    def __init__(self, cmd='pinctrl'):
        GpioBackend.__init__(self)
        self._cmd = cmd

    @classmethod
    def available(cls, cmd='pinctrl'):
        if not shutil.which(cmd):
            return False
        ok, out = _run([cmd, 'get', '0'])
        return ok and bool(_PINCTRL_LINE.match(out or ''))

    def _call(self, *args):
        return _run([self._cmd] + [str(a) for a in args])

    def setup(self, pin: int, dir_in: bool, level=None) -> bool:
        if dir_in:
            ok, _out = self._call('set', pin, 'ip')
        elif level is None:
            ok, _out = self._call('set', pin, 'op')
        else:
            ok, _out = self._call('set', pin, 'op', 'dh' if level else 'dl')
        if ok:
            self._mark(pin, dir_in)
        return ok

    def write(self, pin: int, level: bool) -> bool:
        if not self.is_output(pin):
            return False
        ok, _out = self._call('set', pin, 'dh' if level else 'dl')
        return ok

    def read_many(self, pins) -> dict:
        pins = sorted(set(int(p) for p in pins))
        res = {p: None for p in pins}
        if not pins:
            return res
        ok, out = self._call('get', ','.join(str(p) for p in pins))
        if not ok:
            return res
        for line in out.splitlines():
            m = _PINCTRL_LINE.match(line)
            if m and int(m.group(1)) in res:
                res[int(m.group(1))] = m.group(3) == 'hi'
        return res


def _run(args):
    try:
        proc = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              universal_newlines=True, timeout=CMD_TIMEOUT)
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        logger.error(LOG_TAG + f"{args[0]}: {e}")
        return False, ''
    if proc.returncode:
        logger.error(LOG_TAG + f"{' '.join(args)}: rc {proc.returncode} {proc.stderr.strip()[:120]}")
        return False, proc.stdout
    return True, proc.stdout


# ---------------------------------------------------------------------------- sysfs
def get_sysfs_soc_chip(path=GPIO_PATH):
    """ (base, label) of the SoC GPIO chip in sysfs, None if there is none.
    Kernel < 6.6: base 0. Since 6.6 mostly 512 (Pi 4: pinctrl-bcm2711 512, expander 570;
    Pi 5: pinctrl-rp1 at 571 besides other chips at 512). A chip labelled 'pinctrl-*'
    wins, otherwise the lowest base. """
    chips = []
    try:
        names = os.listdir(path)
    except OSError:
        return None
    for name in names:
        if not name.startswith('gpiochip'):
            continue
        try:
            with open(os.path.join(path, name, 'base')) as file:
                base = int(file.read().strip())
        except (OSError, ValueError):
            continue
        try:
            with open(os.path.join(path, name, 'label')) as file:
                label = file.read().strip()
        except OSError:
            label = ''
        chips.append((not label.startswith('pinctrl-'), base, label))
    if not chips:
        return None
    _not_soc, base, label = min(chips)
    return base, label


class SysfsBackend(GpioBackend):
    """ /sys/class/gpio (old kernels; deprecated, still there on Raspberry Pi OS).
    sysfs number = chip base + BCM number (G4). """
    name = 'sysfs'
    EXPORT_WAIT = 20            # x 10 ms: udev sets the group rights after the export

    def __init__(self, path=GPIO_PATH, chip=None, sleep=None):
        GpioBackend.__init__(self)
        self._path = path
        chip = chip if chip is not None else get_sysfs_soc_chip(path)
        self.base, self.label = chip if chip else (0, '')
        self._exported = set()
        self._sleep = sleep
        if self._sleep is None:
            import time
            self._sleep = time.sleep

    @classmethod
    def available(cls, path=GPIO_PATH):
        return os.access(os.path.join(path, 'export'), os.W_OK) and get_sysfs_soc_chip(path) is not None

    def num(self, pin: int) -> int:
        return self.base + int(pin)

    def _line(self, pin: int) -> str:
        return os.path.join(self._path, f"gpio{self.num(pin)}")

    def _write(self, file, text) -> bool:
        try:
            with open(file, 'w') as f:
                f.write(text)
            return True
        except OSError as e:
            logger.error(LOG_TAG + f"sysfs {file}: {e}")
            return False

    def setup(self, pin: int, dir_in: bool, level=None) -> bool:
        line = self._line(pin)
        if not os.path.isdir(line):
            if not self._write(os.path.join(self._path, 'export'), str(self.num(pin))):
                return False
            with self._lock:
                self._exported.add(pin)
        direction = os.path.join(line, 'direction')
        for _ in range(self.EXPORT_WAIT):
            if os.access(direction, os.W_OK):
                break
            self._sleep(0.01)
        if dir_in:
            text = 'in'
        elif level is None:
            text = 'out'
        else:
            text = 'high' if level else 'low'     # output with start level, no glitch
        ok = self._write(direction, text)
        if ok:
            self._mark(pin, dir_in)
        return ok

    def write(self, pin: int, level: bool) -> bool:
        if not self.is_output(pin):
            return False
        return self._write(os.path.join(self._line(pin), 'value'), '1' if level else '0')

    def read_many(self, pins) -> dict:
        res = {}
        for pin in pins:
            try:
                with open(os.path.join(self._line(pin), 'value')) as file:
                    res[pin] = file.read().strip() == '1'
            except (OSError, ValueError):
                res[pin] = None
        return res

    def release(self, pin: int) -> bool:
        GpioBackend.release(self, pin)
        with self._lock:
            if pin not in self._exported:
                return True
            self._exported.discard(pin)
        return self._write(os.path.join(self._path, 'unexport'), str(self.num(pin)))

    def info(self) -> str:
        return f"sysfs base {self.base}" + (f" ({self.label})" if self.label else '')

    def pin_state(self, pin: int) -> dict:
        state = GpioBackend.pin_state(self, pin)
        if os.path.isdir(self._line(pin)) and pin not in self._exported:
            state['used_by'] = 'sysfs export'
        return state


# ---------------------------------------------------------------------------- fake (tests)
class FakeBackend(GpioBackend):
    """ in memory, for tests: level per pin, direction per pin, every call in self.calls """
    name = 'fake'

    def __init__(self, fail=()):
        GpioBackend.__init__(self)
        self.level = {}
        self.dir_in = {}
        self.calls = []
        self.fail = set(fail)       # pins whose access fails

    @classmethod
    def available(cls):
        return True

    def setup(self, pin, dir_in, level=None):
        self.calls.append(('setup', pin, dir_in, level))
        if pin in self.fail:
            return False
        self.dir_in[pin] = bool(dir_in)
        if not dir_in and level is not None:
            self.level[pin] = bool(level)
        self._mark(pin, dir_in)
        return True

    def write(self, pin, level):
        self.calls.append(('write', pin, level))
        if pin in self.fail or not self.is_output(pin):
            return False
        self.level[pin] = bool(level)
        return True

    def pin_readable(self, pin):
        return True             # the fake knows its pins (pin_state: alt None = plain GPIO)

    def pin_live(self, pin):
        """ the fake: from pin_state and pin_readable (tests set those) """
        state = self.pin_state(pin)
        alt = state.get('alt') if isinstance(state, dict) else None
        return (self.pin_readable(pin) is True or bool(alt)), alt

    def read_many(self, pins):
        pins = list(pins)
        self.calls.append(('read', tuple(pins)))
        return {p: (None if p in self.fail else self.level.get(p, False)) for p in pins}

    def release(self, pin):
        self.calls.append(('release', pin))
        return GpioBackend.release(self, pin)


# ---------------------------------------------------------------------------- selection
BACKENDS = (PinctrlBackend, SysfsBackend)       # the old ways (shell tools / sysfs)


def default_backends(platform=None):
    """ A2 + S2: own ioctl backend (uAPI v2) first, then gpiod (only if installed; the fallback
    for kernels < 5.10), then pinctrl, then sysfs with chip base.
    P2 (gap audit R42 part 3): the ioctl backend needs fcntl, which Windows has not. Only on Linux, and an
    import error leaves it out, so PoPT starts everywhere and GPIO is plainly 'not available'. """
    platform = sys.platform if platform is None else platform
    if not platform.startswith('linux'):
        return BACKENDS             # no /dev/gpiochip; pinctrl/sysfs find nothing and say so
    try:
        from poptGPIO.gpio_ioctl import IoctlBackend
        from poptGPIO.gpio_gpiod import GpiodBackend
    except ImportError as ex:
        logger.info(LOG_TAG + f"ioctl/gpiod backend not available: {ex!r}")
        return BACKENDS
    return (IoctlBackend, GpiodBackend) + BACKENDS


def select_backend(backends=None):
    """ (backend or None, text for the log). The text names the chosen one and why the
    ones before it were not taken. """
    if backends is None:
        backends = default_backends()
    skipped = []
    for cls in backends:
        try:
            backend = cls() if cls.available() else None
        except Exception as e:      # a broken probe must not stop the start of PoPT
            logger.error(LOG_TAG + f"probe {cls.name}: {e}")
            backend = None
        if backend is not None:
            why = f" ({', '.join(skipped)})" if skipped else ''
            return backend, f"backend={backend.info()}{why}"
        skipped.append(f"{cls.name}: not available")
    return None, f"no backend ({', '.join(skipped)})"
