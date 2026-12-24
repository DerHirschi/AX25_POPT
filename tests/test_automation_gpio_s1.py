import cli  # noqa: F401  (import order: avoids circular imports)
"""
DEV-Automation S1: GPIO backends and hardware thread (G1, G4, A2), without hardware.

* pinctrl backend: one process per call, no shell, all pins read in ONE call
* sysfs backend: sysfs number = chip base + BCM number; the SoC chip is found by its label
* select_backend: pinctrl before sysfs, one log text that says why
* hardware thread: set_pin_val/get_pin_val never wait for the hardware (measured on a Pi 4
  before S1: 33 ms per write, 16 ms per read, inside the core loop)
"""
import os
import tempfile
import threading
import time
import unittest
from unittest.mock import MagicMock, patch

from cfg.default_config import getNew_gpio_pin_cfg
from cfg.logger_config import logger
from poptGPIO import gpio_backend as gb
from poptGPIO import poptGPIO_main as main_mod
from poptGPIO.gpio_backend import FakeBackend
from poptGPIO.gpio_worker import GpioWorker
from tests.log_assert import assert_no_logs


def pin(n, **kw):
    _name, cfg = getNew_gpio_pin_cfg(n)
    cfg.update(kw)
    return cfg


def gpio_conf(*pins):
    return {f"pin_{p['pin']}": p for p in pins}


class SlowBackend(FakeBackend):
    """ hardware access takes `delay` seconds, like pinctrl on a Pi """

    def __init__(self, delay=0.15, **kw):
        FakeBackend.__init__(self, **kw)
        self.delay = delay
        self.threads = set()

    def write(self, pin, level):
        self.threads.add(threading.current_thread().name)
        time.sleep(self.delay)
        return FakeBackend.write(self, pin, level)

    def read_many(self, pins):
        self.threads.add(threading.current_thread().name)
        time.sleep(self.delay)
        return FakeBackend.read_many(self, pins)

    def setup(self, pin, dir_in, level=None):
        self.threads.add(threading.current_thread().name)
        time.sleep(self.delay)
        return FakeBackend.setup(self, pin, dir_in, level)

    def release(self, pin):
        self.threads.add(threading.current_thread().name)
        return FakeBackend.release(self, pin)


class HangingBackend(FakeBackend):
    """ the first write to `pin` hangs until self.go is set (pinctrl that does not return) """

    def __init__(self, pin, **kw):
        FakeBackend.__init__(self, **kw)
        self.hang_pin = pin
        self.go = threading.Event()
        self.hanging = threading.Event()
        self._hung = False

    def write(self, pin, level):
        if pin == self.hang_pin and not self._hung and threading.current_thread().name == 'poptGPIO_hw':
            self._hung = True
            self.hanging.set()
            self.go.wait(10)
        return FakeBackend.write(self, pin, level)


class PortHandlerStub:
    def __init__(self, connections=None):
        self.api = MagicMock()
        self.api.get_dxAlarm.return_value = False
        self._conns = connections or {}

    def get_all_connections(self):
        return self._conns


# ------------------------------------------------------------------------------- pinctrl
class PinctrlBackendTest(unittest.TestCase):
    def setUp(self):
        self.cmds = []
        self.out = ''
        p = patch.object(gb, '_run', side_effect=self._run)
        p.start()
        self.addCleanup(p.stop)
        self.be = gb.PinctrlBackend()

    def _run(self, args):
        self.cmds.append(args)
        return True, self.out

    def test_setup_commands(self):
        self.assertTrue(self.be.setup(17, False, True))
        self.assertTrue(self.be.setup(22, False, False))
        self.assertTrue(self.be.setup(24, False))
        self.assertTrue(self.be.setup(23, True))
        self.assertEqual(self.cmds, [['pinctrl', 'set', '17', 'op', 'dh'], ['pinctrl', 'set', '22', 'op', 'dl'],
                                     ['pinctrl', 'set', '24', 'op'], ['pinctrl', 'set', '23', 'ip']])

    def test_write_only_outputs_one_call(self):
        self.be.setup(17, False, False)
        self.be.setup(23, True)
        self.cmds.clear()
        self.assertTrue(self.be.write(17, True))
        self.assertFalse(self.be.write(23, True))        # input: refused without a call
        self.assertFalse(self.be.write(5, True))         # never set up
        self.assertEqual(self.cmds, [['pinctrl', 'set', '17', 'dh']])

    def test_read_many_one_call(self):
        # real output of 'pinctrl get 4,17,23' (Pi 4, Raspberry Pi OS)
        self.out = (" 4: ip    pn | hi // GPIO4 = input\n"
                    "17: op -- pd | hi // GPIO17 = output\n"
                    "23: ip    pd | lo // GPIO23 = input\n")
        self.assertEqual(self.be.read_many([23, 4, 17, 30]), {4: True, 17: True, 23: False, 30: None})
        self.assertEqual(self.cmds, [['pinctrl', 'get', '4,17,23,30']])

    def test_read_failed(self):
        with patch.object(gb, '_run', return_value=(False, '')):
            self.assertEqual(self.be.read_many([17]), {17: None})

    def test_available(self):
        with patch.object(gb.shutil, 'which', return_value=None):
            self.assertFalse(gb.PinctrlBackend.available())
        self.out = " 0: ip    pu | hi // ID_SDA/GPIO0 = input\n"
        with patch.object(gb.shutil, 'which', return_value='/usr/bin/pinctrl'):
            self.assertTrue(gb.PinctrlBackend.available())
            self.out = 'usage: something else'
            self.assertFalse(gb.PinctrlBackend.available())



class RunTest(unittest.TestCase):
    def test_run_no_shell_and_errors(self):
        with patch.object(gb.subprocess, 'run', side_effect=OSError('no such file')):
            with self.assertLogs(logger, level='ERROR'):
                self.assertEqual(gb._run(['pinctrl', 'get', '0']), (False, ''))
        proc = MagicMock(returncode=0, stdout='x', stderr='')
        with patch.object(gb.subprocess, 'run', return_value=proc) as run:
            self.assertEqual(gb._run(['pinctrl', 'get', '0']), (True, 'x'))
        self.assertNotIn('shell', run.call_args[1])
        self.assertIsInstance(run.call_args[0][0], list)
        proc = MagicMock(returncode=1, stdout='', stderr='bad pin')
        with patch.object(gb.subprocess, 'run', return_value=proc):
            with self.assertLogs(logger, level='ERROR'):
                self.assertEqual(gb._run(['pinctrl', 'get', '99'])[0], False)


# ------------------------------------------------------------------------------- sysfs
class SysfsTest(unittest.TestCase):
    def _sysfs(self, chips, lines=()):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for name, (base, label) in chips.items():
            os.makedirs(os.path.join(tmp.name, name))
            with open(os.path.join(tmp.name, name, 'base'), 'w') as file:
                file.write(f"{base}\n")
            if label is not None:
                with open(os.path.join(tmp.name, name, 'label'), 'w') as file:
                    file.write(f"{label}\n")
        for n in lines:                          # already exported lines
            os.makedirs(os.path.join(tmp.name, f"gpio{n}"))
            for f, text in (('direction', 'in'), ('value', '0')):
                with open(os.path.join(tmp.name, f"gpio{n}", f), 'w') as file:
                    file.write(text)
        for f in ('export', 'unexport'):
            open(os.path.join(tmp.name, f), 'w').close()
        return tmp.name

    def _read(self, path, *parts):
        with open(os.path.join(path, *parts)) as file:
            return file.read()

    def test_soc_chip_pi4_new_kernel(self):        # as found on both test Pis (kernel 6.12)
        path = self._sysfs({'gpiochip512': (512, 'pinctrl-bcm2711'), 'gpiochip570': (570, 'raspberrypi-exp-gpio')})
        self.assertEqual(gb.get_sysfs_soc_chip(path), (512, 'pinctrl-bcm2711'))

    def test_soc_chip_pi5_label_wins(self):
        path = self._sysfs({'gpiochip512': (512, 'gpio-brcmstb@107d508500'), 'gpiochip571': (571, 'pinctrl-rp1')})
        self.assertEqual(gb.get_sysfs_soc_chip(path), (571, 'pinctrl-rp1'))

    def test_soc_chip_old_kernel_and_no_label(self):
        path = self._sysfs({'gpiochip0': (0, None), 'gpiochip504': (504, None)})
        self.assertEqual(gb.get_sysfs_soc_chip(path), (0, ''))

    def test_soc_chip_none(self):
        self.assertIsNone(gb.get_sysfs_soc_chip(self._sysfs({})))
        self.assertIsNone(gb.get_sysfs_soc_chip('/nonexistent/popt/gpio'))

    def test_bcm_number_plus_base(self):
        """ G4: BCM 17 is sysfs 529 on kernel >= 6.6 """
        path = self._sysfs({'gpiochip512': (512, 'pinctrl-bcm2711')}, lines=(529, 535))
        be = gb.SysfsBackend(path=path, sleep=lambda s: None)
        self.assertEqual(be.info(), 'sysfs base 512 (pinctrl-bcm2711)')
        self.assertTrue(be.setup(17, False, True))
        self.assertEqual(self._read(path, 'gpio529', 'direction'), 'high')
        self.assertTrue(be.write(17, False))
        self.assertEqual(self._read(path, 'gpio529', 'value'), '0')
        self.assertTrue(be.setup(23, True))
        self.assertEqual(self._read(path, 'gpio535', 'direction'), 'in')
        self.assertFalse(be.write(23, True))
        self.assertEqual(be.read_many([17, 23, 5]), {17: False, 23: False, 5: None})
        self.assertTrue(be.release(17))                  # not exported by us: no unexport
        self.assertEqual(self._read(path, 'unexport'), '')

    def test_export_with_base(self):
        path = self._sysfs({'gpiochip512': (512, 'pinctrl-bcm2711')})
        be = gb.SysfsBackend(path=path, sleep=lambda s: None)
        with self.assertLogs(logger, level='ERROR'):
            self.assertFalse(be.setup(17, True))         # the fake kernel creates no line
        self.assertEqual(self._read(path, 'export'), '529')
        self.assertTrue(be.release(17) is not None)
        self.assertEqual(self._read(path, 'unexport'), '529')

    def test_old_kernel_base_zero(self):
        path = self._sysfs({'gpiochip0': (0, 'pinctrl-bcm2835')}, lines=(17,))
        be = gb.SysfsBackend(path=path, sleep=lambda s: None)
        self.assertTrue(be.setup(17, False, False))
        self.assertEqual(self._read(path, 'gpio17', 'direction'), 'low')

    def test_available(self):
        path = self._sysfs({'gpiochip512': (512, 'pinctrl-bcm2711')})
        self.assertTrue(gb.SysfsBackend.available(path=path))
        self.assertFalse(gb.SysfsBackend.available(path=self._sysfs({})))


# ------------------------------------------------------------------------------- selection
class SelectTest(unittest.TestCase):
    def _cls(self, name, ok):
        return type(name, (FakeBackend,), dict(name=name, available=classmethod(lambda cls: ok)))

    def test_first_available(self):
        be, text = gb.select_backend((self._cls('pinctrl', False), self._cls('sysfs', True)))
        self.assertEqual(be.name, 'sysfs')
        self.assertEqual(text, 'backend=sysfs (pinctrl: not available)')

    def test_order_pinctrl_first(self):
        self.assertEqual(gb.BACKENDS, (gb.PinctrlBackend, gb.SysfsBackend))     # the old ways, last (S2)
        self.assertEqual(gb.default_backends()[-2:], gb.BACKENDS)
        be, _text = gb.select_backend((self._cls('pinctrl', True), self._cls('sysfs', True)))
        self.assertEqual(be.name, 'pinctrl')

    def test_none(self):
        be, text = gb.select_backend((self._cls('pinctrl', False),))
        self.assertIsNone(be)
        self.assertIn('no backend', text)

    def test_broken_probe(self):
        def boom(cls):
            raise RuntimeError('probe')
        bad = type('bad', (FakeBackend,), dict(name='bad', available=classmethod(boom)))
        with self.assertLogs(logger, level='ERROR'):
            be, _text = gb.select_backend((bad, self._cls('sysfs', True)))
        self.assertEqual(be.name, 'sysfs')


# ------------------------------------------------------------------------------- worker
class WorkerTest(unittest.TestCase):
    def make(self, backend, poll=60.0):
        w = GpioWorker(backend, poll_interval=poll)
        self.addCleanup(w.stop)
        return w

    def test_write_does_not_wait(self):
        be = SlowBackend(delay=0.2)
        w = self.make(be)
        self.assertTrue(w.setup_pin(17, False, False))
        w.start()
        be.threads.clear()                               # setup before the start runs in the caller
        t = time.monotonic()
        self.assertTrue(w.write(17, True))
        self.assertLess(time.monotonic() - t, 0.05)
        self.assertTrue(w.read(17))                      # snapshot shows it at once
        self.assertTrue(w.flush())
        self.assertTrue(be.level[17])
        self.assertEqual(be.threads, {'poptGPIO_hw'})

    def test_write_refused_for_input(self):
        w = self.make(FakeBackend())
        w.setup_pin(23, True)
        w.start()
        self.assertFalse(w.write(23, True))

    def test_failed_write_restores_snapshot(self):
        be = FakeBackend()
        w = self.make(be)
        w.setup_pin(17, False, False)
        w.start()
        be.fail.add(17)
        with self.assertLogs(logger, level='ERROR'):
            w.write(17, True)
            w.flush()
        self.assertIsNone(w.read(17))                    # real level unknown, not the wished one

    def test_poll_reads_all_pins_in_one_call(self):
        be = FakeBackend()
        w = self.make(be)
        w.setup_pin(17, False, False)
        w.setup_pin(23, True)
        be.calls.clear()
        be.level[23] = True                              # input changes from outside
        w.poll()
        self.assertEqual(be.calls, [('read', (17, 23))])
        self.assertTrue(w.read(23))
        self.assertEqual(set(w.snapshot()), {17, 23})
        self.assertEqual(w.snapshot()[23]['dir_in'], True)

    def test_poll_in_thread(self):
        be = FakeBackend()
        w = self.make(be, poll=0.02)
        w.setup_pin(23, True)
        w.start()
        be.level[23] = True
        deadline = time.monotonic() + 2
        while not w.read(23) and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertTrue(w.read(23))

    def test_stop_does_queued_writes(self):
        be = SlowBackend(delay=0.02)
        w = self.make(be)
        w.setup_pin(17, False, False)
        w.start()
        for i in range(5):
            w.write(17, bool(i % 2 == 0))
        self.assertTrue(w.stop())
        self.assertFalse(w.is_running())
        self.assertTrue(be.level[17])                    # last write (i=4) is done

    def test_thread_survives_errors(self):
        be = FakeBackend()
        polls = []
        ten_polls = threading.Event()

        def failing_read(pins):
            polls.append(1)
            if len(polls) >= 10:
                ten_polls.set()
            raise RuntimeError('bus')
        be.read_many = failing_read
        w = self.make(be, poll=0.01)
        w.setup_pin(17, False, False)
        with self.assertLogs(logger, level='ERROR') as logs:
            w.start()
            # wait for an event, not a fixed time (review R19: flaky under load in the full suite)
            self.assertTrue(ten_polls.wait(10.0), 'hardware thread did not poll 10 times')
        self.assertEqual(len(logs.output), 1)            # throttled: no log flood
        self.assertTrue(w.is_running())
        self.assertTrue(w.write(17, True))
        self.assertTrue(w.flush())

    def test_call_without_thread_runs_directly(self):
        w = self.make(FakeBackend())
        self.assertEqual(w.call(lambda a: a + 1, 1), 2)


# ------------------------------------------------------------------------------- poptGPIO_main
class MainTest(unittest.TestCase):
    def make_gpio(self, conf, backend, port_handler=None):
        self.hw = backend
        cfg = MagicMock()
        cfg.get_gpio_cfg.return_value = conf
        for p in (patch.object(main_mod, 'POPT_CFG', cfg),
                  patch.object(main_mod, 'select_backend', return_value=(backend, 'backend=fake (x)'))):
            p.start()
            self.addCleanup(p.stop)
        gpio = main_mod.poptGPIO_main(port_handler or PortHandlerStub())
        self.addCleanup(gpio.close_gpio_pins)
        return gpio

    def test_backend_logged_once(self):
        with self.assertLogs(logger, level='INFO') as logs:
            gpio = self.make_gpio({}, FakeBackend())
        self.assertEqual(sum('backend=fake (x)' in line for line in logs.output), 1)
        self.assertEqual(gpio.get_backend_info(), 'fake')
        self.assertFalse(gpio.is_pinctrl())

    def test_no_backend(self):
        cfg = MagicMock()
        cfg.get_gpio_cfg.return_value = {}
        with patch.object(main_mod, 'POPT_CFG', cfg), \
                patch.object(main_mod, 'select_backend', return_value=(None, 'no backend (...)')):
            with self.assertRaises(IOError):
                main_mod.poptGPIO_main(PortHandlerStub())

    def test_core_loop_does_not_wait_for_hardware(self):
        """ G1: blinking alarm on 4 pins, hardware access 0.1 s each: the core tasks stay fast """
        be = SlowBackend(delay=0.1)
        conf = gpio_conf(*[pin(n, task_name='conn_alarm', task_timer=0, blink=1) for n in (17, 22, 24, 27)])
        gpio = self.make_gpio(conf, be, PortHandlerStub(connections={1: object()}))
        from automation.manager import AutomationManager
        ph = PortHandlerStub(connections={1: object()})
        mgr = AutomationManager(get_gpio=lambda: gpio, get_port_handler=lambda: ph)
        gpio.gpio_tasker()
        mgr.tick()                  # S4c: rules are set up (init values queued), not timed
        be.threads.clear()          # set up + start level at init run once in the caller (before the thread)
        t = time.monotonic()
        for _ in range(3):
            gpio.gpio_tasker()
            mgr.tick()
        self.assertLess(time.monotonic() - t, 0.1)       # 12 pin writes; before S1 each went to the hardware
        self.assertEqual(be.threads - {'poptGPIO_hw'}, set())

    def test_get_pin_val_from_snapshot(self):
        be = FakeBackend()
        gpio = self.make_gpio(gpio_conf(pin(17, polarity_high=0), pin(23, pin_dir_in=True)), be)
        be.calls.clear()
        self.assertFalse(gpio.get_pin_val(17))           # logical off (inverted: hardware high)
        self.assertTrue(gpio.get_pin_level(17))
        self.assertEqual(be.calls, [])                   # no hardware access
        self.assertTrue(gpio.set_pin_val(17, True))
        self.assertTrue(gpio.get_pin_val(17))
        gpio._worker.flush()
        self.assertFalse(be.level[17])
        self.assertIsNone(gpio.get_pin_level(5))
        self.assertEqual(set(gpio.get_snapshot()), {17, 23})

    def test_init_pin_at_runtime(self):
        """ pin setup window: the new pin can be read right after init_pin """
        be = FakeBackend()
        gpio = self.make_gpio({}, be)
        self.assertTrue(gpio._worker.is_running())
        self.assertTrue(gpio.init_pin(pin(18, value=True)))
        self.assertTrue(gpio.get_pin_val(18))
        self.assertTrue(be.level[18])
        self.assertFalse(gpio.init_pin(pin(18)))         # already there
        be.fail.add(19)
        with self.assertLogs(logger, level='ERROR'):
            self.assertFalse(gpio.init_pin(pin(19)))
        self.assertNotIn('pin_19', gpio.get_pin_conf())

    def test_close_after_queued_writes(self):
        """ G5 with the thread: queued writes first, then the rest value """
        be = SlowBackend(delay=0.02)
        gpio = self.make_gpio(gpio_conf(pin(17, value=False)), be)
        for _ in range(3):
            gpio.set_pin_val(17, True)
        gpio.close_gpio_pins()
        self.assertFalse(be.level[17])
        self.assertFalse(gpio._worker.is_running())
        self.assertIn(('release', 17), be.calls)

    def test_reinit_one_worker(self):
        be = FakeBackend()
        gpio = self.make_gpio(gpio_conf(pin(17)), be)
        worker = gpio._worker
        gpio.reinit_gpio()
        gpio.gpio_tasker()
        self.assertIs(gpio._worker, worker)
        self.assertTrue(worker.is_running())
        self.assertTrue(gpio.set_pin_val(17, True))
        self.assertTrue(worker.flush())
        self.assertTrue(be.level[17])


class ShutdownTest(unittest.TestCase):
    """ review R18 S3: the rest values are set for sure, also if the hardware thread hangs """

    def setUp(self):
        p = patch('poptGPIO.gpio_worker.CMD_TIMEOUT', 0.05)
        p.start()
        self.addCleanup(p.stop)

    def test_rest_value_even_if_thread_hangs(self):
        be = HangingBackend(17)
        self.addCleanup(be.go.set)
        w = GpioWorker(be, poll_interval=60)
        w.setup_pin(17, False, False)
        w.setup_pin(18, False, False)
        w.start()
        w.write(17, True)                                # this write hangs in the thread
        self.assertTrue(be.hanging.wait(2))
        w.write(18, True)                                # queued behind it
        t = time.monotonic()
        with self.assertLogs(logger, level='ERROR') as logs:
            self.assertTrue(w.shutdown({17: False, 18: False}))
        self.assertLess(time.monotonic() - t, 2.5)
        self.assertTrue(any('did not end' in line for line in logs.output))
        self.assertFalse(be.level[17])                   # relay off although the thread hangs
        self.assertFalse(be.level[18])
        self.assertEqual(w._pending, {})                 # NIT: no pin blocked from polling

    def test_rest_value_wins_over_queued_writes(self):
        be = SlowBackend(delay=0.02)
        w = GpioWorker(be, poll_interval=60)
        w.setup_pin(17, False, False)
        w.start()
        for _ in range(20):
            w.write(17, True)
        self.assertTrue(w.shutdown({17: False}))
        self.assertFalse(be.level[17])
        self.assertLess(sum(1 for c in be.calls if c[0] == 'write'), 21)    # stale writes dropped
        self.assertFalse(w.is_running())

    def test_rest_without_thread(self):
        be = FakeBackend()
        w = GpioWorker(be)
        w.setup_pin(17, False, True)
        self.assertTrue(w.shutdown({17: False}))
        self.assertFalse(be.level[17])

    def test_rest_not_settable(self):
        be = FakeBackend()
        w = GpioWorker(be)
        w.setup_pin(17, False, True)
        be.fail.add(17)
        with self.assertLogs(logger, level='ERROR'):
            self.assertFalse(w.shutdown({17: False}))

    def test_stop_timeout_covers_queue(self):
        w = GpioWorker(FakeBackend())
        th = MagicMock()
        th.is_alive.return_value = True
        w._th = th
        for _ in range(5):
            w._q.put(('write', 17, True))
        with self.assertLogs(logger, level='ERROR'):
            self.assertFalse(w.stop())
        self.assertGreater(th.join.call_args[0][0], 0.05 * 6)    # > CMD_TIMEOUT x (queue + running)

    def test_close_gpio_pins_with_hanging_thread(self):
        be = HangingBackend(17)
        self.addCleanup(be.go.set)
        cfg = MagicMock()
        cfg.get_gpio_cfg.return_value = gpio_conf(pin(17, value=False), pin(22, value=False, polarity_high=0))
        with patch.object(main_mod, 'POPT_CFG', cfg), \
                patch.object(main_mod, 'select_backend', return_value=(be, 'backend=fake')):
            gpio = main_mod.poptGPIO_main(PortHandlerStub())
            gpio.set_pin_val(17, True)
            gpio.set_pin_val(22, True)
            self.assertTrue(be.hanging.wait(2))
            with self.assertLogs(logger, level='ERROR'):
                self.assertTrue(gpio.close_gpio_pins())
        self.assertFalse(be.level[17])                   # rest values (22 inverted: high)
        self.assertTrue(be.level[22])

    def test_call_timeout_not_run_later(self):
        """ NIT: a call that timed out is not run afterwards """
        be = HangingBackend(17)
        w = GpioWorker(be, poll_interval=60)
        w.setup_pin(17, False, False)
        w.start()
        self.addCleanup(w.stop)
        w.write(17, True)
        self.assertTrue(be.hanging.wait(2))
        ran = []
        with self.assertLogs(logger, level='ERROR'):
            self.assertIsNone(w.call(lambda: ran.append(1), timeout=0.05))
        be.go.set()
        self.assertTrue(w.flush())
        self.assertEqual(ran, [])


class ReinitTest(unittest.TestCase):
    """ review R18 S4: reinit_gpio (GUI thread) only asks; the core loop swaps without waiting,
    the hardware part runs in the hardware thread """

    def make(self, conf, backend):
        self.cfg = MagicMock()
        self.cfg.get_gpio_cfg.return_value = conf
        for p in (patch.object(main_mod, 'POPT_CFG', self.cfg),
                  patch.object(main_mod, 'select_backend', return_value=(backend, 'backend=fake'))):
            p.start()
            self.addCleanup(p.stop)
        gpio = main_mod.poptGPIO_main(PortHandlerStub())
        self.addCleanup(gpio.close_gpio_pins)
        return gpio

    def test_no_hardware_in_caller(self):
        be = SlowBackend(delay=0.1)
        gpio = self.make(gpio_conf(pin(17, value=False), pin(23, pin_dir_in=True)), be)
        gpio.set_pin_val(17, True)                       # alarm on, rest value is off
        self.assertTrue(gpio._worker.flush())
        be.threads.clear()
        be.calls.clear()
        self.cfg.get_gpio_cfg.return_value = gpio_conf(pin(22, value=False, task_name='sysop_alarm'))
        t = time.monotonic()
        gpio.reinit_gpio()                               # GUI thread
        gpio.gpio_tasker()                               # core loop
        self.assertLess(time.monotonic() - t, 0.05)
        self.assertTrue(gpio._worker.flush(timeout=5))
        self.assertEqual(be.threads, {'poptGPIO_hw'})
        self.assertIn(('write', 17, False), be.calls)    # rest value of the old output
        self.assertIn(('release', 17), be.calls)
        self.assertIn(('release', 23), be.calls)         # old input is freed too
        self.assertEqual(set(gpio.get_pin_conf()), {'pin_22'})
        self.assertEqual(set(gpio.get_snapshot()), {22})
        self.assertFalse(be.level[22])

    def test_new_pin_usable_at_once(self):
        be = SlowBackend(delay=0.05)
        gpio = self.make(gpio_conf(pin(17)), be)
        self.cfg.get_gpio_cfg.return_value = gpio_conf(pin(17), pin(22))
        gpio.reinit_gpio()
        gpio.gpio_tasker()
        self.assertTrue(gpio.set_pin_val(22, True))      # queued behind the setup
        self.assertTrue(gpio.get_pin_val(22))
        self.assertTrue(gpio._worker.flush(timeout=5))
        self.assertTrue(be.level[22])

    def test_failed_setup_logged(self):
        be = FakeBackend()
        gpio = self.make(gpio_conf(pin(17)), be)
        be.fail.add(22)
        self.cfg.get_gpio_cfg.return_value = gpio_conf(pin(22))
        gpio.reinit_gpio()
        with self.assertLogs(logger, level='ERROR'):
            gpio.gpio_tasker()
            gpio._worker.flush()
        self.assertIsNone(gpio.get_pin_val(22))
        self.assertEqual(gpio.get_snapshot(), {})

    def test_close_drops_pending_reinit(self):
        be = FakeBackend()
        gpio = self.make(gpio_conf(pin(17)), be)
        self.cfg.get_gpio_cfg.return_value = gpio_conf(pin(22))
        gpio.reinit_gpio()
        gpio.close_gpio_pins()
        gpio.gpio_tasker()
        self.assertNotIn(22, be.dir_in)


class GuiReadValueTest(unittest.TestCase):
    """ the GPIO settings tab shows the snapshot level, no own hardware access """

    def test_snapshot_used(self):
        """ R56: the level the core reported (gpio.state levels, from get_pin_level) """
        from gui.settings.guiGPIO_Settings import GPIOSettings
        tab = MagicMock(_state={'device': True, 'levels': {17: True}})
        tab.read_pin.side_effect = AssertionError('hardware read')
        self.assertTrue(GPIOSettings._read_value(tab, 17))

    def test_fallback_without_snapshot(self):
        from gui.settings.guiGPIO_Settings import GPIOSettings
        tab = MagicMock(_state={'device': True, 'levels': {}})
        tab.read_pin.return_value = False
        self.assertFalse(GPIOSettings._read_value(tab, 17))


if __name__ == '__main__':
    unittest.main()


class _nullctx:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class ShutdownAfterReinitTest(unittest.TestCase):
    """ review R19 S-A1: PoPT ends right after a reinit. The 'apply' still waits in the queue and is
    dropped; the OLD outputs must get their rest value anyway and every pin/FD is released. """

    def test_old_outputs_rest_when_apply_dropped(self):
        be = HangingBackend(99)
        self.addCleanup(be.go.set)
        w = GpioWorker(be, poll_interval=60)
        w.setup_pin(17, False, False)
        w.setup_pin(99, False, False)
        w.start()
        self.assertTrue(w.write(17, True))
        self.assertTrue(w.flush())
        self.assertTrue(be.level[17])                    # relay ON (old config)
        w.write(99, True)                                # the thread hangs here ...
        self.assertTrue(be.hanging.wait(2))
        w.apply({17: False, 99: False}, {22: (False, False)})    # ... so the reinit stays queued
        drop = w._drop_queued

        def drop_then_go():
            drop()                                       # the 'apply' is gone now
            be.go.set()
        w._drop_queued = drop_then_go
        self.assertTrue(w.shutdown({22: False}))         # rest of the NEW config only
        self.assertFalse(be.level[17])                   # old relay off for sure
        self.assertFalse(be.level[99])
        self.assertNotIn(('setup', 22), [c[:2] for c in be.calls])   # new pin never set up ...
        self.assertNotIn(('write', 22, False), be.calls)             # ... and not written
        self.assertEqual(be.held_pins(), set())          # every pin released
        self.assertFalse(w.is_running())

    def test_rest_pending_cleared_when_apply_ran(self):
        be = FakeBackend()
        w = GpioWorker(be, poll_interval=60)
        w.setup_pin(17, False, True)
        w.start()
        w.apply({17: False}, {17: (False, None)})        # same pin, new config keeps its state
        self.assertTrue(w.flush())
        self.assertEqual(w._rest_pending, {})
        be.calls.clear()
        self.assertTrue(w.shutdown({}))                  # new config: no rest value (reset_on_close off)
        self.assertNotIn(('write', 17, False), be.calls)
        self.assertEqual(be.held_pins(), set())

    def test_apply_ran_just_before_no_false_error(self):
        """ Pi 2 live finding: the reinit ran right before the end and released the old pin;
        its rest value is done, no 'not set' error, shutdown is ok """
        be = FakeBackend()
        w = GpioWorker(be, poll_interval=60)
        w.setup_pin(17, False, True)
        w.start()
        w.apply({17: False}, {22: (False, False)})
        self.assertTrue(w.flush())                       # apply done: 17 low and released
        w._rest_pending[17] = False                      # as if the apply was still pending
        with assert_no_logs(self, logger, level='ERROR'):
            self.assertTrue(w.shutdown({22: False}))
        self.assertFalse(be.level[17])
        self.assertEqual(be.held_pins(), set())

    def test_no_thread_releases_everything(self):
        be = FakeBackend()
        w = GpioWorker(be)
        w.setup_pin(17, False, True)
        w.setup_pin(23, True, None)
        self.assertTrue(w.shutdown({17: False}))
        self.assertFalse(be.level[17])
        self.assertEqual(be.held_pins(), set())
        self.assertIn(('release', 23), be.calls)

    def test_main_reinit_then_close(self):
        """ end to end: reinit + tasker step + close at once: old output off, all released """
        be = FakeBackend()
        conf = dict([getNew_gpio_pin_cfg(17)])
        cfg = MagicMock()
        cfg.get_gpio_cfg.return_value = conf
        with patch.object(main_mod, 'POPT_CFG', cfg), \
                patch.object(main_mod, 'select_backend', return_value=(be, 'backend=fake')):
            gpio = main_mod.poptGPIO_main(PortHandlerStub())
            gpio.set_pin_val(17, True)
            gpio._worker.flush()
            cfg.get_gpio_cfg.return_value = dict([getNew_gpio_pin_cfg(22)])
            gpio.reinit_gpio()
            gpio.gpio_tasker()                           # queues the apply
            self.assertTrue(gpio.close_gpio_pins())
        self.assertFalse(be.level[17])
        self.assertEqual(be.held_pins(), set())
