import cli  # noqa: F401  (import order: avoids circular imports)
"""
DEV-Automation S2: GPIO backends 'gpiochip' (own ioctl, uAPI v2) and 'gpiod' (optional), no hardware.

* structure layout and ioctl numbers as in linux/gpio.h (values taken from the kernel header)
* IoctlBackend against a fake kernel: request per line, EBUSY with the holder's name, values
* GpiodBackend against fake gpiod modules of libgpiod 1.x and 2.x
* selection order: gpiochip, gpiod, pinctrl, sysfs
"""
import errno
import os
import struct
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from cfg.default_config import getNew_gpio_pin_cfg
from cfg.logger_config import logger
from poptGPIO import gpio_backend as gb
from poptGPIO import gpio_gpiod as gg
from poptGPIO import gpio_ioctl as gi
from poptGPIO import poptGPIO_main as main_mod


def _ioc(direction, nr, size):
    """ _IOC of asm-generic/ioctl.h, type 0xB4 """
    return (direction << 30) | (size << 16) | (0xB4 << 8) | nr


class LayoutTest(unittest.TestCase):
    """ numbers from linux/gpio.h (sizeof/offsetof printed by a C program against the header) """

    def test_ioctl_numbers(self):
        self.assertEqual(gi.GPIO_GET_CHIPINFO_IOCTL, _ioc(2, 0x01, 68))
        self.assertEqual(gi.GPIO_V2_GET_LINEINFO_IOCTL, _ioc(3, 0x05, 256))
        self.assertEqual(gi.GPIO_V2_GET_LINE_IOCTL, _ioc(3, 0x07, 592))
        self.assertEqual(gi.GPIO_V2_LINE_SET_CONFIG_IOCTL, _ioc(3, 0x0D, 272))
        self.assertEqual(gi.GPIO_V2_LINE_GET_VALUES_IOCTL, _ioc(3, 0x0E, 16))
        self.assertEqual(gi.GPIO_V2_LINE_SET_VALUES_IOCTL, _ioc(3, 0x0F, 16))
        self.assertEqual((gi.GPIO_GET_CHIPINFO_IOCTL, gi.GPIO_V2_GET_LINE_IOCTL), (0x8044B401, 0xC250B407))

    def test_line_request_bytes(self):
        buf = gi.pack_line_request(17, False, True)
        self.assertEqual(len(buf), 592)
        self.assertEqual(struct.unpack_from('=I', buf, 0)[0], 17)                 # offsets[0]
        self.assertEqual(bytes(buf[256:261]), b'popt\0')                           # consumer
        self.assertEqual(struct.unpack_from('=Q', buf, 288)[0], gi.FLAG_OUTPUT)    # config.flags
        self.assertEqual(struct.unpack_from('=I', buf, 296)[0], 1)                 # config.num_attrs
        self.assertEqual(struct.unpack_from('=IIQQ', buf, 288 + 32), (2, 0, 1, 1))  # OUTPUT_VALUES, bit0, mask
        self.assertEqual(struct.unpack_from('=I', buf, 560)[0], 1)                 # num_lines
        self.assertEqual(struct.unpack_from('=i', buf, 588)[0], 0)                 # fd (kernel fills it)

    def test_line_config_input_and_plain_output(self):
        cfg = gi.pack_line_config(True)
        self.assertEqual(len(cfg), 272)
        self.assertEqual(struct.unpack_from('=QI', cfg, 0), (gi.FLAG_INPUT, 0))
        cfg = gi.pack_line_config(False, None)
        self.assertEqual(struct.unpack_from('=QI', cfg, 0), (gi.FLAG_OUTPUT, 0))
        cfg = gi.pack_line_config(False, False)
        self.assertEqual(struct.unpack_from('=IIQQ', cfg, 32), (2, 0, 0, 1))

    def test_values_and_info(self):
        self.assertEqual(bytes(gi.pack_values(1)), struct.pack('=QQ', 1, 1))
        info = bytearray(256)
        info[0:6] = b'GPIO4\0'
        info[32:42] = b'onewire@0\0'
        struct.pack_into('=IIQ', info, 64, 4, 0, gi.FLAG_USED | gi.FLAG_OUTPUT)
        self.assertEqual(gi.unpack_line_info(info), dict(name='GPIO4', consumer='onewire@0', offset=4,
                                                         flags=9, used=True, output=True))
        chip = bytearray(68)
        chip[0:10] = b'gpiochip0\0'
        chip[32:48] = b'pinctrl-bcm2711\0'
        struct.pack_into('=I', chip, 64, 58)
        self.assertEqual(gi.unpack_chipinfo(chip), ('gpiochip0', 'pinctrl-bcm2711', 58))


class FakeKernel:
    """ /dev/gpiochip* and the GPIO uAPI v2 in memory """

    def __init__(self, chips, v2=True, busy=None):
        self.chips = chips              # path: label
        self.v2 = v2
        self.busy = dict(busy or {})    # offset: consumer
        self.lines = {}                 # fd: dict(offset, dir_in, level)
        self.levels = {}                # offset: level (the pin)
        self.open_fds = {}              # chip fd: path
        self.next_fd = 100
        self.closed = []

    def opener(self, path):
        real = os.path.realpath(path)
        for p in self.chips:
            if os.path.realpath(p) == real:
                self.next_fd += 1
                self.open_fds[self.next_fd] = p
                return self.next_fd
        raise PermissionError(errno.EACCES, 'denied')

    def closer(self, fd):
        self.closed.append(fd)
        self.lines.pop(fd, None)
        self.open_fds.pop(fd, None)

    def _cfg(self, line, buf, ofs):
        flags, num_attrs = struct.unpack_from('=QI', buf, ofs)
        line['dir_in'] = bool(flags & gi.FLAG_INPUT)
        if not line['dir_in']:
            level = False
            if num_attrs:
                _id, _pad, values, _mask = struct.unpack_from('=IIQQ', buf, ofs + 32)
                level = bool(values & 1)
            self.levels[line['offset']] = level

    def ioctl(self, fd, req, buf, mutate=True):
        if req == gi.GPIO_GET_CHIPINFO_IOCTL:
            label = self.chips[self.open_fds[fd]].encode()
            buf[32:32 + len(label)] = label
            return 0
        if req == gi.GPIO_V2_GET_LINEINFO_IOCTL:
            if not self.v2:
                raise OSError(errno.ENOTTY, 'no v2')
            offset = struct.unpack_from('=I', buf, 64)[0]
            consumer = self.busy.get(offset, '').encode()
            buf[32:32 + len(consumer)] = consumer
            struct.pack_into('=Q', buf, 72, gi.FLAG_USED if consumer else 0)
            return 0
        if req == gi.GPIO_V2_GET_LINE_IOCTL:
            offset = struct.unpack_from('=I', buf, 0)[0]
            if offset in self.busy or any(line['offset'] == offset for line in self.lines.values()):
                raise OSError(errno.EBUSY, 'busy')
            self.next_fd += 1
            line = dict(offset=offset)
            self._cfg(line, buf, 288)
            self.lines[self.next_fd] = line
            struct.pack_into('=i', buf, 588, self.next_fd)
            return 0
        line = self.lines[fd]
        if req == gi.GPIO_V2_LINE_SET_CONFIG_IOCTL:
            self._cfg(line, buf, 0)
            return 0
        if req == gi.GPIO_V2_LINE_SET_VALUES_IOCTL:
            if line['dir_in']:
                raise OSError(errno.EPERM, 'input')
            bits, _mask = struct.unpack_from('=QQ', buf, 0)
            self.levels[line['offset']] = bool(bits & 1)
            return 0
        if req == gi.GPIO_V2_LINE_GET_VALUES_IOCTL:
            struct.pack_into('=Q', buf, 0, int(self.levels.get(line['offset'], False)))
            return 0
        raise OSError(errno.ENOTTY, 'unknown ioctl')


class ChipFindTest(unittest.TestCase):
    def _devs(self, names, links=()):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for n in names:
            open(os.path.join(tmp.name, n), 'w').close()
        for link, target in links:
            os.symlink(os.path.join(tmp.name, target), os.path.join(tmp.name, link))
        return tmp.name

    def test_pi4(self):         # as on both test Pis: gpiochip0 SoC, gpiochip1 expander, gpiochip4 -> 0
        d = self._devs(['gpiochip0', 'gpiochip1'], links=[('gpiochip4', 'gpiochip0')])
        k = FakeKernel({os.path.join(d, 'gpiochip0'): 'pinctrl-bcm2711',
                        os.path.join(d, 'gpiochip1'): 'raspberrypi-exp-gpio'})
        found = gi.find_soc_chip(os.path.join(d, 'gpiochip*'), k.opener, k.ioctl, k.closer)
        self.assertEqual(found, (os.path.join(d, 'gpiochip0'), 'pinctrl-bcm2711'))
        self.assertEqual(k.open_fds, {})                         # every probe fd closed

    def test_pi5(self):
        d = self._devs(['gpiochip0', 'gpiochip4'])
        k = FakeKernel({os.path.join(d, 'gpiochip0'): 'gpio-brcmstb@107d508500',
                        os.path.join(d, 'gpiochip4'): 'pinctrl-rp1'})
        found = gi.find_soc_chip(os.path.join(d, 'gpiochip*'), k.opener, k.ioctl, k.closer)
        self.assertEqual(found[1], 'pinctrl-rp1')

    def test_no_v2_no_access_no_chip(self):
        d = self._devs(['gpiochip0'])
        path = os.path.join(d, 'gpiochip0')
        k = FakeKernel({path: 'pinctrl-bcm2835'}, v2=False)          # Linux < 5.10
        self.assertIsNone(gi.find_soc_chip(os.path.join(d, 'gpiochip*'), k.opener, k.ioctl, k.closer))
        k = FakeKernel({})                                           # no rights
        self.assertIsNone(gi.find_soc_chip(os.path.join(d, 'gpiochip*'), k.opener, k.ioctl, k.closer))
        self.assertIsNone(gi.find_soc_chip(os.path.join(d, 'nothing*')))


class IoctlBackendTest(unittest.TestCase):
    def setUp(self):
        self.k = FakeKernel({'/dev/gpiochip0': 'pinctrl-bcm2711'}, busy={4: 'onewire@0'})
        self.be = gi.IoctlBackend(chip=('/dev/gpiochip0', 'pinctrl-bcm2711'),
                                  opener=self.k.opener, ioctl=self.k.ioctl, closer=self.k.closer)

    def test_output_with_start_level(self):
        self.assertTrue(self.be.setup(17, False, True))
        self.assertTrue(self.k.levels[17])
        self.assertEqual(self.be.read_many([17]), {17: True})
        self.assertTrue(self.be.write(17, False))
        self.assertFalse(self.k.levels[17])
        self.assertEqual(self.be.read_many([17, 22]), {17: False, 22: None})
        self.assertEqual(self.be.info(), 'gpiochip gpiochip0 (pinctrl-bcm2711)')

    def test_close_all_closes_every_fd(self):
        """ review R19 S-A1 + NIT: all line FDs and the chip FD are closed at the end """
        self.assertTrue(self.be.setup(17, False, True))
        self.assertTrue(self.be.setup(23, True))
        self.be.line_info(4)                                     # opens the chip FD
        self.assertTrue(self.k.open_fds and self.k.lines)
        self.assertEqual(self.be.held_pins(), {17, 23})
        self.assertTrue(self.be.close_all())
        self.assertEqual(self.k.open_fds, {})                    # chip FD closed
        self.assertEqual(self.k.lines, {})                       # line FDs closed
        self.assertEqual(self.be.held_pins(), set())
        self.assertIsNone(self.be._chip_fd)

    def test_input_and_direction_change(self):
        self.assertTrue(self.be.setup(23, True))
        self.assertFalse(self.be.write(23, True))
        self.k.levels[23] = True
        self.assertEqual(self.be.read_many([23]), {23: True})
        n_lines = len(self.k.lines)
        self.assertTrue(self.be.setup(23, False, False))         # same request, new config
        self.assertEqual(len(self.k.lines), n_lines)
        self.assertTrue(self.be.write(23, True))

    def test_busy_line_refused_with_holder(self):
        with self.assertLogs(logger, level='ERROR') as logs:
            self.assertFalse(self.be.setup(4, False, True))
        self.assertIn("EBUSY, used by 'onewire@0'", logs.output[0])
        self.assertNotIn(4, self.k.levels)                       # the 1-Wire pin is not touched
        self.assertEqual(self.be.line_info(4)['consumer'], 'onewire@0')

    def test_release_closes_line(self):
        self.be.setup(17, False, False)
        fd = self.be._fds[17]
        self.assertTrue(self.be.release(17))
        self.assertIn(fd, self.k.closed)
        self.assertFalse(self.be.write(17, True))
        self.assertTrue(self.be.setup(17, True))                 # line free again

    def test_no_chip(self):
        k = FakeKernel({})
        with patch.object(gi, 'find_soc_chip', return_value=None):
            with self.assertRaises(OSError):
                gi.IoctlBackend(opener=k.opener, ioctl=k.ioctl, closer=k.closer)


# ------------------------------------------------------------------------------- gpiod
class FakeGpiodV2:
    """ the parts of libgpiod 2.x that the backend uses """

    def __init__(self):
        self.line = SimpleNamespace(Direction=SimpleNamespace(INPUT='in', OUTPUT='out'),
                                    Value=SimpleNamespace(ACTIVE='A', INACTIVE='I'))
        self.levels = {}
        self.requests = []

    class LineSettings:
        def __init__(self, direction=None, output_value=None):
            self.direction, self.output_value = direction, output_value

    def request_lines(self, path, consumer=None, config=None):
        mod = self

        class Req:
            released = False

            def __init__(self):
                self.reconfigure_lines(config)

            def reconfigure_lines(self, cfg):
                for off, st in cfg.items():
                    if st.direction == 'out':
                        mod.levels[off] = st.output_value == 'A'

            def set_value(self, off, value):
                mod.levels[off] = value == 'A'

            def get_value(self, off):
                return 'A' if mod.levels.get(off) else 'I'

            def release(self):
                self.released = True
        req = Req()
        self.requests.append((path, consumer, req))
        return req


class FakeGpiodV1:
    LINE_REQ_DIR_IN = 1
    LINE_REQ_DIR_OUT = 3

    def __init__(self):
        self.levels = {}
        self.requests = []
        mod = self

        class Line:
            def __init__(self, off):
                self.off = off

            def request(self, consumer=None, type=None, default_vals=None):
                mod.requests.append((self.off, consumer, type, default_vals))
                if type == mod.LINE_REQ_DIR_OUT:
                    mod.levels[self.off] = bool(default_vals[0])

            def set_value(self, v):
                mod.levels[self.off] = bool(v)

            def get_value(self):
                return int(mod.levels.get(self.off, False))

            def release(self):
                pass

        class Chip:
            def __init__(self, name, label='pinctrl-bcm2711'):
                self._name, self._label = name, label

            def name(self):
                return self._name

            def label(self):
                return self._label

            def get_line(self, off):
                return Line(off)

            def close(self):
                pass
        self.Chip = Chip
        self.ChipIter = lambda: iter([Chip('gpiochip1', 'raspberrypi-exp-gpio'), Chip('gpiochip0')])


class GpiodTest(unittest.TestCase):
    def test_api_detection(self):
        self.assertEqual(gg.gpiod_api(FakeGpiodV2()), 2)
        self.assertEqual(gg.gpiod_api(FakeGpiodV1()), 1)
        self.assertEqual(gg.gpiod_api(None), 0)
        self.assertEqual(gg.gpiod_api(object()), 0)

    def test_v2(self):
        mod = FakeGpiodV2()
        be = gg.GpiodBackend(mod, chip='/dev/gpiochip0')
        self.assertTrue(be.setup(17, False, True))
        self.assertTrue(mod.levels[17])
        self.assertTrue(be.write(17, False))
        self.assertEqual(be.read_many([17, 22]), {17: False, 22: None})
        self.assertTrue(be.setup(17, False, True))               # reconfigure, no second request
        self.assertEqual(len(mod.requests), 1)
        self.assertEqual(mod.requests[0][1], 'popt')
        self.assertTrue(be.setup(23, True))
        self.assertFalse(be.write(23, True))
        self.assertTrue(be.release(17))
        self.assertTrue(mod.requests[0][2].released)
        self.assertEqual(be.info(), 'gpiod 2.x /dev/gpiochip0')

    def test_v1(self):
        mod = FakeGpiodV1()
        be = gg.GpiodBackend(mod)
        self.assertEqual(be.chip, 'gpiochip0')                   # found by the pinctrl-* label
        self.assertTrue(be.setup(17, False, True))
        self.assertTrue(mod.levels[17])
        self.assertTrue(be.write(17, False))
        self.assertEqual(be.read_many([17]), {17: False})
        self.assertTrue(be.setup(17, True))                      # 1.x: new request for a new direction
        self.assertEqual([r[2] for r in mod.requests], [3, 1])
        self.assertFalse(be.write(17, True))
        self.assertEqual(be.info(), 'gpiod 1.x gpiochip0')

    def test_errors_logged(self):
        mod = FakeGpiodV2()
        mod.request_lines = MagicMock(side_effect=OSError(errno.EBUSY, 'busy'))
        be = gg.GpiodBackend(mod, chip='/dev/gpiochip0')
        with self.assertLogs(logger, level='ERROR'):
            self.assertFalse(be.setup(4, False, True))

    def test_not_installed(self):
        with patch.object(gg, '_import_gpiod', return_value=None):
            self.assertFalse(gg.GpiodBackend.available())
            with self.assertRaises(OSError):
                gg.GpiodBackend()


# ------------------------------------------------------------------------------- selection + main
class SelectionTest(unittest.TestCase):
    def test_default_order(self):
        names = [cls.name for cls in gb.default_backends()]
        self.assertEqual(names, ['gpiochip', 'gpiod', 'pinctrl', 'sysfs'])

    def test_fallback_text(self):
        def cls(name, ok):
            return type(name, (gb.FakeBackend,), dict(name=name, available=classmethod(lambda c: ok)))
        be, text = gb.select_backend((cls('gpiochip', False), cls('gpiod', False), cls('pinctrl', True)))
        self.assertEqual(text, 'backend=pinctrl (gpiochip: not available, gpiod: not available)')

    def test_main_with_ioctl_backend(self):
        k = FakeKernel({'/dev/gpiochip0': 'pinctrl-bcm2711'})
        be = gi.IoctlBackend(chip=('/dev/gpiochip0', 'pinctrl-bcm2711'),
                             opener=k.opener, ioctl=k.ioctl, closer=k.closer)
        _n, p17 = getNew_gpio_pin_cfg(17)
        _n, p22 = getNew_gpio_pin_cfg(22)
        p22['polarity_high'] = 0
        cfg = MagicMock()
        cfg.get_gpio_cfg.return_value = {'pin_17': p17, 'pin_22': p22}
        with patch.object(main_mod, 'POPT_CFG', cfg), \
                patch.object(main_mod, 'select_backend', return_value=(be, 'backend=' + be.info())):
            gpio = main_mod.poptGPIO_main(MagicMock())
            self.assertEqual((k.levels[17], k.levels[22]), (False, True))   # logical off
            gpio.set_pin_val(17, True)
            gpio._worker.flush()
            self.assertTrue(k.levels[17])
            self.assertTrue(gpio.close_gpio_pins())
        self.assertEqual((k.levels[17], k.levels[22]), (False, True))       # rest values
        self.assertEqual(k.lines, {})                                         # all lines given back


if __name__ == '__main__':
    unittest.main()
