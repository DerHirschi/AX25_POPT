"""
PoPT GPIO backend 'gpiod': the Python bindings of libgpiod, ONLY if they are installed already
(no new dependency, DEV-Automation S2). In the selection it comes after the own ioctl backend;
it is the fallback for kernels without uAPI v2 (Linux < 5.10, libgpiod 1.x).

Both APIs are in use: libgpiod 1.x (Debian Bookworm, python3-libgpiod 1.6) and 2.x (Trixie).
Line offset on the SoC chip = BCM number.
"""
from cfg.logger_config import logger
from poptGPIO.gpio_backend import GpioBackend, LOG_TAG
from poptGPIO.gpio_ioctl import find_soc_chip

CONSUMER = 'popt'


def _import_gpiod():
    try:
        import gpiod
    except Exception:           # not installed (or broken): the backend is just not there
        return None
    return gpiod


def gpiod_api(mod):
    """ 2 for libgpiod 2.x, 1 for 1.x, 0 unknown """
    if mod is None:
        return 0
    if hasattr(mod, 'request_lines') and hasattr(mod, 'LineSettings'):
        return 2
    if hasattr(mod, 'Chip') and hasattr(mod, 'LINE_REQ_DIR_OUT'):
        return 1
    return 0


def _find_chip_v1(mod):
    """ libgpiod 1.x: name of the chip labelled 'pinctrl-*' (works without uAPI v2) """
    for chip in mod.ChipIter():
        try:
            if chip.label().startswith('pinctrl-'):
                return chip.name()
        finally:
            chip.close()
    return None


class GpiodBackend(GpioBackend):
    name = 'gpiod'

    def __init__(self, mod=None, chip=None):
        GpioBackend.__init__(self)
        self._gpiod = mod if mod is not None else _import_gpiod()
        self.api = gpiod_api(self._gpiod)
        if not self.api:
            raise OSError('gpiod not usable')
        if chip is None:
            if self.api == 2:
                found = find_soc_chip()
                chip = found[0] if found else None
            else:
                chip = _find_chip_v1(self._gpiod)
        if chip is None:
            raise OSError('gpiod: no pinctrl-* chip')
        self.chip = chip
        self._req = {}          # pin: line request (v2) or line (v1)
        self._chip_v1 = None

    @classmethod
    def available(cls):
        mod = _import_gpiod()
        if not gpiod_api(mod):
            return False
        try:
            cls(mod)
        except Exception:
            return False
        return True

    # ------------------------------------------------------------------ v2
    def _settings_v2(self, dir_in, level):
        g = self._gpiod
        if dir_in:
            return g.LineSettings(direction=g.line.Direction.INPUT)
        if level is None:
            return g.LineSettings(direction=g.line.Direction.OUTPUT)
        value = g.line.Value.ACTIVE if level else g.line.Value.INACTIVE
        return g.LineSettings(direction=g.line.Direction.OUTPUT, output_value=value)

    # ------------------------------------------------------------------ v1
    def _line_v1(self, pin):
        if self._chip_v1 is None:
            self._chip_v1 = self._gpiod.Chip(self.chip)
        return self._chip_v1.get_line(pin)

    def setup(self, pin: int, dir_in: bool, level=None) -> bool:
        try:
            if self.api == 2:
                settings = {pin: self._settings_v2(dir_in, level)}
                req = self._req.get(pin)
                if req is None:
                    self._req[pin] = self._gpiod.request_lines(self.chip, consumer=CONSUMER, config=settings)
                else:
                    req.reconfigure_lines(settings)
            else:
                line = self._req.pop(pin, None)
                if line is not None:
                    line.release()          # 1.x: new direction = new request
                line = self._line_v1(pin)
                if dir_in:
                    line.request(consumer=CONSUMER, type=self._gpiod.LINE_REQ_DIR_IN)
                else:
                    line.request(consumer=CONSUMER, type=self._gpiod.LINE_REQ_DIR_OUT,
                                 default_vals=[1 if level else 0])
                self._req[pin] = line
        except (OSError, ValueError, TypeError) as e:
            logger.error(LOG_TAG + f"gpiod: setup pin {pin}: {e}")
            return False
        self._mark(pin, dir_in)
        return True

    def write(self, pin: int, level: bool) -> bool:
        req = self._req.get(pin)
        if req is None or not self.is_output(pin):
            return False
        try:
            if self.api == 2:
                g = self._gpiod
                req.set_value(pin, g.line.Value.ACTIVE if level else g.line.Value.INACTIVE)
            else:
                req.set_value(1 if level else 0)
        except (OSError, ValueError, TypeError) as e:
            logger.error(LOG_TAG + f"gpiod: write pin {pin}: {e}")
            return False
        return True

    def read_many(self, pins) -> dict:
        res = {}
        for pin in pins:
            req = self._req.get(pin)
            if req is None:
                res[pin] = None
                continue
            try:
                if self.api == 2:
                    res[pin] = req.get_value(pin) == self._gpiod.line.Value.ACTIVE
                else:
                    res[pin] = bool(req.get_value())
            except (OSError, ValueError, TypeError):
                res[pin] = None
        return res

    def release(self, pin: int) -> bool:
        GpioBackend.release(self, pin)
        req = self._req.pop(pin, None)
        if req is None:
            return True
        try:
            req.release()
        except (OSError, ValueError):
            return False
        return True

    def info(self) -> str:
        return f"gpiod {self.api}.x {self.chip}"
