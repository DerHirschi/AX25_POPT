"""
PoPT GPIO backend 'gpiochip': the GPIO character device of the kernel (uAPI v2, Linux >= 5.10)
via fcntl.ioctl, standard library only (DEV-Automation S2).

One line request (own file descriptor) per pin: a pin that the kernel or another program
holds (e.g. BCM 4 with the 1-Wire overlay) is refused with EBUSY instead of being taken over.
Line offset on the SoC chip = BCM number (pinctrl-bcm2711 on a Pi 4, pinctrl-rp1 on a Pi 5).

The structures are packed with struct at fixed offsets (linux/gpio.h, checked against the
kernel header: sizes 68/16/24/272/592/16/256), so the layout is the same on 32 and 64 bit.
"""
import errno
import fcntl
import glob
import os
import struct

from cfg.logger_config import logger
from poptGPIO.gpio_backend import GpioBackend, LOG_TAG

# linux/gpio.h
GPIO_GET_CHIPINFO_IOCTL = 0x8044B401          # _IOR (0xB4, 0x01, struct gpiochip_info)
GPIO_V2_GET_LINEINFO_IOCTL = 0xC100B405       # _IOWR(0xB4, 0x05, struct gpio_v2_line_info)
GPIO_V2_GET_LINE_IOCTL = 0xC250B407           # _IOWR(0xB4, 0x07, struct gpio_v2_line_request)
GPIO_V2_LINE_SET_CONFIG_IOCTL = 0xC110B40D    # _IOWR(0xB4, 0x0D, struct gpio_v2_line_config)
GPIO_V2_LINE_GET_VALUES_IOCTL = 0xC010B40E    # _IOWR(0xB4, 0x0E, struct gpio_v2_line_values)
GPIO_V2_LINE_SET_VALUES_IOCTL = 0xC010B40F    # _IOWR(0xB4, 0x0F, struct gpio_v2_line_values)

FLAG_USED = 1 << 0
FLAG_ACTIVE_LOW = 1 << 1
FLAG_INPUT = 1 << 2
FLAG_OUTPUT = 1 << 3
ATTR_ID_OUTPUT_VALUES = 2

SIZE_CHIPINFO = 68
SIZE_LINE_CONFIG = 272
SIZE_LINE_REQUEST = 592
SIZE_LINE_VALUES = 16
SIZE_LINE_INFO = 256
OFS_REQ_CONSUMER = 256
OFS_REQ_CONFIG = 288
OFS_REQ_NUM_LINES = 560
OFS_REQ_FD = 588
OFS_CFG_NUM_ATTRS = 8
OFS_CFG_ATTRS = 32
OFS_INFO_OFFSET = 64
OFS_INFO_FLAGS = 72

CONSUMER = b'popt'
DEV_GLOB = '/dev/gpiochip*'


# ---------------------------------------------------------------------------- structures
def _cstr(raw: bytes) -> str:
    return raw.split(b'\0', 1)[0].decode('utf-8', 'replace')


def pack_line_config(dir_in: bool, level=None) -> bytearray:
    """ struct gpio_v2_line_config: input, or output with the start level as attribute
    (output without level: the kernel drives it inactive = low) """
    buf = bytearray(SIZE_LINE_CONFIG)
    struct.pack_into('=Q', buf, 0, FLAG_INPUT if dir_in else FLAG_OUTPUT)
    if not dir_in and level is not None:
        struct.pack_into('=I', buf, OFS_CFG_NUM_ATTRS, 1)
        # attrs[0] = {attr = {id, padding, values}, mask}
        struct.pack_into('=IIQQ', buf, OFS_CFG_ATTRS, ATTR_ID_OUTPUT_VALUES, 0, 1 if level else 0, 1)
    return buf


def pack_line_request(offset: int, dir_in: bool, level=None, consumer: bytes = CONSUMER) -> bytearray:
    """ struct gpio_v2_line_request for one line """
    buf = bytearray(SIZE_LINE_REQUEST)
    struct.pack_into('=I', buf, 0, int(offset))
    consumer = consumer[:31]
    buf[OFS_REQ_CONSUMER:OFS_REQ_CONSUMER + len(consumer)] = consumer
    buf[OFS_REQ_CONFIG:OFS_REQ_CONFIG + SIZE_LINE_CONFIG] = pack_line_config(dir_in, level)
    struct.pack_into('=I', buf, OFS_REQ_NUM_LINES, 1)
    return buf


def request_fd(buf) -> int:
    return struct.unpack_from('=i', buf, OFS_REQ_FD)[0]


def pack_values(bits: int, mask: int = 1) -> bytearray:
    return bytearray(struct.pack('=QQ', bits, mask))


def unpack_values(buf) -> int:
    return struct.unpack_from('=Q', buf, 0)[0]


def unpack_chipinfo(buf):
    """ (name, label, lines) """
    return _cstr(bytes(buf[0:32])), _cstr(bytes(buf[32:64])), struct.unpack_from('=I', buf, 64)[0]


def pack_line_info(offset: int) -> bytearray:
    buf = bytearray(SIZE_LINE_INFO)
    struct.pack_into('=I', buf, OFS_INFO_OFFSET, int(offset))
    return buf


def unpack_line_info(buf) -> dict:
    flags = struct.unpack_from('=Q', buf, OFS_INFO_FLAGS)[0]
    return dict(name=_cstr(bytes(buf[0:32])), consumer=_cstr(bytes(buf[32:64])),
                offset=struct.unpack_from('=I', buf, OFS_INFO_OFFSET)[0], flags=flags,
                used=bool(flags & FLAG_USED), output=bool(flags & FLAG_OUTPUT))


# ---------------------------------------------------------------------------- chip
def _open(path):
    return os.open(path, os.O_RDWR | getattr(os, 'O_CLOEXEC', 0))


def find_soc_chip(pattern=DEV_GLOB, opener=_open, ioctl=fcntl.ioctl, closer=os.close):
    """ (device path, label) of the SoC GPIO chip ('pinctrl-*' label), None if there is none we
    may open, or if the kernel has no uAPI v2 (Linux < 5.10). """
    seen = set()
    for path in sorted(glob.glob(pattern)):
        real = os.path.realpath(path)
        if real in seen:                    # Pi 4: gpiochip4 -> gpiochip0
            continue
        seen.add(real)
        try:
            fd = opener(path)
        except OSError:
            continue
        try:
            buf = bytearray(SIZE_CHIPINFO)
            ioctl(fd, GPIO_GET_CHIPINFO_IOCTL, buf, True)
            _name, label, _lines = unpack_chipinfo(buf)
            if not label.startswith('pinctrl-'):
                continue
            ioctl(fd, GPIO_V2_GET_LINEINFO_IOCTL, pack_line_info(0), True)     # ENOTTY: no v2
            return path, label
        except OSError:
            continue
        finally:
            closer(fd)
    return None


# ---------------------------------------------------------------------------- backend
class IoctlBackend(GpioBackend):
    name = 'gpiochip'

    def __init__(self, chip=None, opener=_open, ioctl=fcntl.ioctl, closer=os.close):
        GpioBackend.__init__(self)
        self._opener, self._ioctl, self._closer = opener, ioctl, closer
        chip = chip if chip is not None else find_soc_chip(opener=opener, ioctl=ioctl, closer=closer)
        if chip is None:
            raise OSError(errno.ENODEV, 'no GPIO chip with uAPI v2')
        self.path, self.label = chip
        self._chip_fd = None
        self._fds = {}              # pin: fd of its line request

    @classmethod
    def available(cls):
        return find_soc_chip() is not None

    def _chip(self):
        if self._chip_fd is None:
            self._chip_fd = self._opener(self.path)
        return self._chip_fd

    def line_info(self, pin: int):
        """ dict(name, consumer, offset, flags, used, output) without requesting the line """
        try:
            buf = pack_line_info(pin)
            self._ioctl(self._chip(), GPIO_V2_GET_LINEINFO_IOCTL, buf, True)
            return unpack_line_info(buf)
        except OSError:
            return None

    def setup(self, pin: int, dir_in: bool, level=None) -> bool:
        fd = self._fds.get(pin)
        try:
            if fd is not None:
                self._ioctl(fd, GPIO_V2_LINE_SET_CONFIG_IOCTL, pack_line_config(dir_in, level), True)
            else:
                buf = pack_line_request(pin, dir_in, level)
                self._ioctl(self._chip(), GPIO_V2_GET_LINE_IOCTL, buf, True)
                self._fds[pin] = request_fd(buf)
        except OSError as e:
            why = errno.errorcode.get(e.errno, str(e.errno))
            if e.errno == errno.EBUSY:
                info = self.line_info(pin) or {}
                why += f", used by '{info.get('consumer', '?')}'"
            logger.error(LOG_TAG + f"gpiochip: setup pin {pin}: {why}")
            return False
        self._mark(pin, dir_in)
        return True

    def write(self, pin: int, level: bool) -> bool:
        fd = self._fds.get(pin)
        if fd is None or not self.is_output(pin):
            return False
        try:
            self._ioctl(fd, GPIO_V2_LINE_SET_VALUES_IOCTL, pack_values(1 if level else 0), True)
        except OSError as e:
            logger.error(LOG_TAG + f"gpiochip: write pin {pin}: {e}")
            return False
        return True

    def read_many(self, pins) -> dict:
        res = {}
        for pin in pins:
            fd = self._fds.get(pin)
            if fd is None:
                res[pin] = None
                continue
            buf = pack_values(0)
            try:
                self._ioctl(fd, GPIO_V2_LINE_GET_VALUES_IOCTL, buf, True)
                res[pin] = bool(unpack_values(buf) & 1)
            except OSError:
                res[pin] = None
        return res

    def release(self, pin: int) -> bool:
        GpioBackend.release(self, pin)
        fd = self._fds.pop(pin, None)
        if fd is None:
            return True
        try:
            self._closer(fd)
        except OSError:
            return False
        return True

    def held_pins(self) -> set:
        return GpioBackend.held_pins(self) | set(self._fds)

    def close_all(self) -> bool:
        """ all line FDs and the chip FD (review R19 S-A1 + NIT) """
        ok = GpioBackend.close_all(self)
        fd, self._chip_fd = self._chip_fd, None
        if fd is not None:
            try:
                self._closer(fd)
            except OSError:
                ok = False
        return ok

    def info(self) -> str:
        return f"gpiochip {os.path.basename(self.path)} ({self.label})"

    def pin_state(self, pin: int) -> dict:
        state = GpioBackend.pin_state(self, pin)
        if pin in self._fds:
            return state                        # held by PoPT itself
        info = self.line_info(pin) or {}
        if info.get('used'):
            state['used_by'] = info.get('consumer') or 'kernel'
        return state
