import cli  # noqa: F401  (import order: avoids circular imports)
"""
R72 PRIO 106 remote GPIO, the GPIO side (poptGPIO/remote_gpio.py, PRP_GPIO.md sections 5 and 9), on the fake
backend: no hardware, no output on a real pin.

* GpioWorker.write_until: the hardware thread ends a time itself (emergency brake, SECURITY>PRP-75 KANN 2), the
  end time is in before the write (T3), a pulse ends on the level before it and leaves a running time
* edge_service.remote_conflicts: every kind refuses, the released entry itself does not (T7)
* RemoteGpio: layout, state, set_pins, pulse, sensors; live collisions; the PRP service on top of it
"""
import threading
import time
import unittest
from unittest import mock

from cfg.default_config import getNew_gpio_pin_cfg
from poptGPIO import edge_service as es
from poptGPIO import poptGPIO_main as main_mod
from poptGPIO import remote_gpio as rg
from poptGPIO.gpio_backend import FakeBackend
from poptGPIO.gpio_worker import GpioWorker
from prp.prp_gpio import proto as P


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def wait_for(cond, timeout=2.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.005)
    return cond()


def pin(n, **kw):
    _name, cfg = getNew_gpio_pin_cfg(n)
    cfg.update(kw)
    return cfg


def released(n, **kw):
    return pin(n, **dict(dict(remote_read=True, remote_set=True), **kw))


class WorkerTimes(unittest.TestCase):
    def setUp(self):
        self.be, self.clock = FakeBackend(), Clock()
        self.w = GpioWorker(self.be, poll_interval=0.01, clock=self.clock)
        self.w.start()
        self.addCleanup(self.w.stop)
        for p in (17, 22):
            self.assertTrue(self.w.setup_pin(p, False, False))

    def test_hardware_thread_ends_the_time_itself(self):
        """ the core tasker never runs here: the thread writes rest on its own (emergency brake) """
        self.assertEqual(self.w.write_until(17, True, 5, False), (True, True))
        self.assertAlmostEqual(self.w.times_left()[17], 5.0)
        self.clock.t += 4.9
        time.sleep(0.05)
        self.assertTrue(self.be.level[17])
        self.clock.t += 0.2
        self.assertTrue(wait_for(lambda: self.be.level[17] is False))
        self.assertEqual(self.w.times_left(), {})

    def test_time_in_before_the_write_t3(self):
        """ T3: the read after the write raises (the job fails, the caller gets no answer); the pin still goes
            to rest at the end of its time """
        real = self.be.read_many

        def broken(pins):
            if 17 in pins and self.be.level.get(17):
                raise OSError('read failed')
            return real(pins)
        self.be.read_many = broken
        with self.assertLogs('PoPT', 'ERROR'):
            with self.assertRaises(TimeoutError):
                self.w.write_until(17, True, 3, False)
        self.be.read_many = real
        self.clock.t += 0.01                        # no answer: rest at once, not only after the 3 s (SOLL 5)
        self.assertTrue(wait_for(lambda: self.be.level[17] is False))

    def test_pulse_back_to_level_before_and_time_stays(self):
        self.w.write_until(17, True, 60, False)
        ok, level = self.w.write_until(17, False, 0.2, False, pulse=True)
        self.assertEqual((ok, level), (True, False))
        self.clock.t += 0.3
        self.assertTrue(wait_for(lambda: self.be.level[17] is True))         # back to the held level
        self.assertAlmostEqual(self.w.times_left()[17], 59.7)                 # the time runs on
        self.clock.t += 60
        self.assertTrue(wait_for(lambda: self.be.level[17] is False))

    def test_double_pulse_ends_on_rest(self):
        """ SECURITY>KOORDINATION-540 MUSS 1: a second PULSE while one runs must not take the pulse level as
            'before': the pin ends on the level before the first pulse """
        self.w.write_until(17, True, 2, False, pulse=True)
        self.clock.t += 1
        self.w.write_until(17, True, 2, False, pulse=True)
        self.assertTrue(self.be.level[17])
        self.clock.t += 2.1
        self.assertTrue(wait_for(lambda: self.be.level[17] is False))
        self.assertEqual(self.w.times_left(), {})

    def test_hanging_thread_rest_write_not_lost(self):
        """ SOLL 5: a write to rest that times out (hardware thread hangs) must not drop the end time - the
            pin goes to rest when the thread is free """
        import threading as th
        self.w.write_until(17, True, 60, False)
        gate = th.Event()
        real = self.be.write

        def hang(pin, level):
            gate.wait(2.0)
            return real(pin, level)
        self.be.write = hang
        self.w.write(22, True)                      # the thread hangs in this write
        with self.assertLogs('PoPT', 'ERROR'):
            with self.assertRaises(TimeoutError):
                self.w.write_until(17, False, None, False, timeout=0.1)
        self.be.write = real
        gate.set()
        self.assertTrue(wait_for(lambda: self.be.level[17] is False))
        self.assertTrue(wait_for(lambda: self.w.times_left() == {}))

    def test_time_ends_during_a_pulse_then_rest(self):
        self.w.write_until(22, True, 1, False)
        self.w.write_until(22, False, 5, False, pulse=True)
        self.clock.t += 1.5                         # the time is over while the pulse runs
        time.sleep(0.05)
        self.assertFalse(self.be.level[22])
        self.clock.t += 5
        self.assertTrue(wait_for(lambda: 22 not in self.w.times_left()))
        self.assertFalse(self.be.level[22])          # rest, not the held level from before the pulse

    def test_new_write_replaces_rest_ends_reinit_drops(self):
        self.w.write_until(17, True, 5, False)
        self.w.write_until(17, True, 50, False)
        self.assertAlmostEqual(self.w.times_left()[17], 50)
        self.w.write_until(17, False, None, False)         # back to rest: no time any more
        self.assertEqual(self.w.times_left(), {})
        self.w.write_until(22, True, 5, False)
        self.w.apply({22: False}, {17: (False, False), 22: (False, False)})
        self.assertEqual(self.w.times_left(), {})
        self.assertTrue(self.w.flush())

    def test_input_or_unknown_pin_refused(self):
        self.assertTrue(self.w.setup_pin(4, True))
        self.assertEqual(self.w.write_until(4, True, 5, False), (False, None))
        self.assertEqual(self.w.write_until(9, True, 5, False), (False, None))
        self.assertEqual(self.w.times_left(), {})

    def test_without_thread_core_tasker_ends_it(self):
        be, clock = FakeBackend(), Clock()
        w = GpioWorker(be, clock=clock)
        w.setup_pin(17, False, False)
        w.write_until(17, True, 2, False)
        clock.t += 2.5
        w.expire_due()
        self.assertFalse(be.level[17])

    def test_shutdown_drops_times(self):
        self.w.write_until(17, True, 50, False)
        self.assertTrue(self.w.shutdown({17: False}))
        self.assertFalse(self.be.level[17])
        self.assertEqual(self.w.times_left(), {})


class RemoteConflicts(unittest.TestCase):
    """ T7: each kind refuses, the released entry itself does not """
    GPIO = {'pin_17': released(17), 'pin_20': pin(20, task_name='dx_alarm'), 'pin_4': pin(4, pin_dir_in=True)}
    RULES = {'rules': [{'id': 'r1', 'name': 'Door', 'trigger': {'type': 'gpio_edge', 'pin': 23}}]}
    PORTS = {1: {'parm_PortNr': 1, 'parm_dcd_source': 'gpio', 'parm_dcd_gpio_pin': 26}}

    def why(self, p, gpio=None, live='gpio'):
        return es.remote_conflicts(p, gpio or self.GPIO, self.RULES, self.PORTS, dw_pins=[12, 'gpiochip0/13'],
                                   live=live)

    def test_kinds(self):
        self.assertEqual(self.why(17), [])
        self.assertEqual(self.why(20), ['task'])
        self.assertEqual(self.why(4), ['input'])
        self.assertEqual(self.why(23), ['not_set_up', "popt_gpio: rule 'Door'"])
        self.assertEqual(self.why(26), ['not_set_up', 'port 1'])
        self.assertEqual(self.why(12), ['not_set_up', 'dire_wolf'])
        self.assertEqual(self.why(2), ['not_set_up'])
        self.assertEqual(self.why(0), ['id_eeprom', 'not_set_up'])
        self.assertEqual(self.why('x'), ['pin'])
        both = dict(self.GPIO, pin_23=released(23), pin_26=released(26), pin_12=released(12))
        self.assertEqual(self.why(23, both), ["popt_gpio: rule 'Door'"])
        self.assertEqual(self.why(26, both), ['port 1'])
        self.assertEqual(self.why(12, both), ['dire_wolf'])
        self.assertEqual(self.why(17, {'pin_17': released(17), 'pin_x': released(17)}),
                         ['popt_gpio: GPIO tool pin 17 (twice)'])

    def test_taken_after_a_yes(self):
        """ SECURITY>DIREWOLF-8 MUSS 1: a pin the setup took from an ALT function or another holder """
        gpio = {'pin_24': released(24, taken_despite=['alt']), 'pin_17': released(17, taken_despite=['busy']),
                'pin_16': released(16, taken_despite='alt')}           # not a list: not read
        self.assertEqual(self.why(24, gpio), ['alt'])
        self.assertEqual(self.why(17, gpio), ['busy'])
        self.assertEqual(self.why(16, gpio), [])
        self.assertEqual(rg.release_problems(gpio['pin_24'], gpio, live='gpio', onewire=()), ['alt'])
        self.assertEqual(rg.release_problems(released(16), {'pin_16': released(16)}, live='a0 PWM0', onewire=()),
                         ['alt'])
        from poptGPIO.pin_check import taken_despite
        self.assertEqual(taken_despite([('alt', 'a0 PWM0'), ('bus', 'x'), ('dcd', 'port 1'), ('busy', 'y')]),
                         ['alt', 'bus', 'busy'])

    def test_frozen_and_release_problems(self):
        from core.ui_port.plain import freeze, plain
        gpio = freeze(plain(self.GPIO))
        self.assertEqual(es.remote_conflicts(20, gpio, live='gpio'), ['task'])
        self.assertEqual(rg.release_problems(released(17), self.GPIO, live='gpio', onewire=()), [])
        self.assertEqual(rg.release_problems(pin(17, remote_set=True), self.GPIO, live='gpio', onewire=()), ['no_read'])
        self.assertEqual(rg.release_problems(released(17, value=None), self.GPIO, live='gpio', onewire=()), ['no_rest'])
        self.assertEqual(rg.release_problems(released(30), self.GPIO, onewire=()), ['pin'])

    def test_decision_alt_by_live_state(self):
        """ KOORDINATION 27.12.: 0/1 always; live ALT always (PWM too); live unknown: the usual bus pins too;
            the 1-Wire pin; a usual bus pin live as plain GPIO is an ordinary output (BCM 18 relay) """
        gpio = {f'pin_{p}': released(p) for p in (0, 1, 2, 4, 12, 17, 18)}
        why = lambda p, **kw: es.remote_conflicts(p, gpio, **kw)     # noqa: E731
        for p in (0, 1):
            self.assertIn('id_eeprom', why(p, live='gpio'))
        self.assertEqual(why(12, live='a0 PWM0'), ['alt'])
        self.assertEqual(why(18, live='gpio'), [])                         # counter-check: relay on BCM 18
        self.assertEqual(why(2, live='gpio'), [])
        self.assertEqual(why(18), ['unknown'])                             # live not known: every pin
        self.assertEqual(why(17), ['unknown'])
        gpio['pin_17'] = rg.confirm_unknown(gpio['pin_17'])                 # the sysop's yes at the core
        self.assertEqual(gpio['pin_17']['taken_despite'], ['unknown'])
        self.assertEqual(why(17), [])                                      # counter-check
        self.assertEqual(why(17, live='a0 PWM0'), ['alt'])                 # readable again: the live state wins
        self.assertIn('id_eeprom', es.remote_conflicts(0, {'pin_0': rg.confirm_unknown(released(0))}))
        self.assertEqual(rg.release_problems(released(22), {'pin_22': released(22)}, onewire=()), ['unknown'])
        self.assertEqual(why(4, live='gpio', onewire=[4]), ['onewire'])
        self.assertEqual(why(4, live='gpio'), [])

    def test_usual_bus_pins(self):
        """ one place for the GUI warning (GUI-2>DIREWOLF-8); not a lock any more """
        self.assertEqual(sorted(rg.USUAL_BUS_PINS), [2, 3, 7, 8, 9, 10, 11, 14, 15, 18, 19, 20, 21])
        self.assertEqual(rg.USUAL_BUS_PINS[18], 'PCM/Audio')
        self.assertEqual(es.remote_conflicts(18, {'pin_18': released(18)}, live='gpio', onewire=()), [])

    def test_onewire_pin_source(self):
        """ SECURITY>DIREWOLF-12 SOLL 2: the device tree decides; config.txt with includes only without it; in use
            with no known pin: unknown (every pin locked) """
        import os
        import shutil
        import struct
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            boot, w1, dt = (os.path.join(tmp, n) for n in ('config.txt', 'w1', 'dt'))
            os.mkdir(w1)
            pins = lambda cfg=None, trees=(os.path.join(tmp, 'no-dt'),): rg.onewire_pins(       # noqa: E731
                cfg, boot_configs=(boot,), w1_masters=w1, trees=trees)
            self.assertEqual(pins(), [])                                   # nothing set up anywhere
            with open(boot, 'w', encoding='utf-8') as f:
                f.write('[all]\n#dtoverlay=w1-gpio,gpiopin=5\ndtoverlay=w1-gpio-pullup,gpiopin=6\n'
                        'dtoverlay = w1-gpio\ninclude extra.txt\n')
            with open(os.path.join(tmp, 'extra.txt'), 'w', encoding='utf-8') as f:
                f.write('dtoverlay=w1-gpio,gpiopin=22\n')
            self.assertEqual(pins(), [4, 6, 22])                           # commented line not counted
            os.remove(boot)
            self.assertIs(pins(mock.Mock(get_1wire_sensor_cfg=lambda: {'$1wire-1': {}})), rg.ONEWIRE_UNKNOWN)
            os.mkdir(os.path.join(w1, 'w1_bus_master1'))
            self.assertIs(pins(), rg.ONEWIRE_UNKNOWN)                      # a master, no pin known
            node = os.path.join(dt, 'onewire@0')
            os.makedirs(node)
            for name, data in (('compatible', b'w1-gpio\0'), ('status', b'okay\0'),
                               ('gpios', struct.pack('>3I', 7, 17, 0))):
                with open(os.path.join(node, name), 'wb') as f:
                    f.write(data)
            self.assertEqual(pins(trees=(dt,)), [17])                      # overlay only in the device tree
            other = os.path.join(dt, 'w1-bus')
            os.makedirs(other)
            for name, data in (('compatible', b'w1-gpio\0'), ('gpios', struct.pack('>3I', 7, 23, 0))):
                with open(os.path.join(other, name), 'wb') as f:
                    f.write(data)
            os.makedirs(os.path.join(dt, 'soc'))                           # no compatible: not counted
            self.assertEqual(pins(trees=(dt,)), [17, 23])                  # any node name (KANN 2)
            os.remove(os.path.join(node, 'gpios'))
            self.assertIs(pins(trees=(dt,)), rg.ONEWIRE_UNKNOWN)           # unreadable node: not ruled out
            with open(boot, 'w', encoding='utf-8') as f:
                f.write('dtoverlay=w1-gpio,gpiopin=26\n')
            self.assertEqual(pins(trees=(dt,)), [26])                      # then the boot config (KANN 1)
            os.remove(boot)
            with open(os.path.join(node, 'gpios'), 'wb') as f:
                f.write(struct.pack('>3I', 7, 17, 0))
            shutil.rmtree(other)
            with open(os.path.join(node, 'status'), 'wb') as f:
                f.write(b'disabled\0')
            self.assertEqual(pins(trees=(dt,)), [])                        # a device tree rules it out
            os.rmdir(os.path.join(w1, 'w1_bus_master1'))
            self.assertEqual(pins(), [])                                   # counter-check: 17 free
            gpio = {'pin_17': released(17)}
            self.assertEqual(es.remote_conflicts(17, gpio, live='gpio', onewire=None), ['unknown'])
            self.assertEqual(es.remote_conflicts(17, gpio, live='gpio', onewire=[17]), ['onewire'])
            self.assertEqual(es.remote_conflicts(17, gpio, live='gpio', onewire=[]), [])


class CfgStub:
    def __init__(self, gpio_cfg):
        self.gpio_cfg, self.rules, self.ports, self.ext = gpio_cfg, {}, {}, []

    def get_gpio_cfg(self):
        return self.gpio_cfg

    def get_automation_rules_cfg(self):
        return self.rules

    def get_port_CFGs(self):
        return self.ports

    def get_ext_process_cfg(self):
        return self.ext

    def get_port_CFGs_frozen(self):
        return self.ports


class Store:
    def __init__(self):
        self.data = {}

    def get(self, name):
        return self.data.get(name)


class Reading:
    def __init__(self, value, ts, status='ok', max_age=30.0):
        self.value, self.time, self.status, self.max_age = value, ts, status, max_age


class RemoteSide(unittest.TestCase):
    def setUp(self):
        self.conf = {
            'pin_17': released(17, remote_max_s=60, remote_pulse_ms=2000, remote_name='Relais'),
            'pin_22': released(22, value=True, remote_max_s=0, remote_pulse_ms=0, remote_name='Lüfter-lang!'),
            'pin_5': released(5, polarity_high=0),
            'pin_4': pin(4, pin_dir_in=True, remote_read=True, remote_set=True),
            'pin_20': released(20, task_name='dx_alarm'),
            'pin_6': pin(6),                                    # not released
            'pin_19': released(19, remote_set='yes', remote_max_s='x'),       # not exactly True: read only
            rg.SENSORS_KEY: {'cpuTemp': True, '1wire-1': {'remote_read': True, 'pin': 4}, 'load': True,
                             'sens.bme280.press': True, 'sens.bme280.hum': False},
        }
        self.cfg = CfgStub(self.conf)
        self.be, self.clock, self.wall = FakeBackend(), Clock(), Clock()
        for p in (mock.patch.object(main_mod, 'POPT_CFG', self.cfg),
                  mock.patch.object(main_mod, 'select_backend', return_value=(self.be, 'backend=fake'))):
            p.start()
            self.addCleanup(p.stop)
        self.gpio = main_mod.poptGPIO_main(None)
        self.addCleanup(self.gpio.close_gpio_pins)
        self.gpio._worker._clock = self.clock
        self.alt = {}                                                       # live ALT functions (no pinctrl here)
        self.be.pin_state = lambda p: {'alt': self.alt.get(p), 'used_by': None}
        self.dw = []
        self.store = Store()
        self.onewire = []
        p = mock.patch.object(rg, 'onewire_pins', lambda cfg=None: list(self.onewire))
        p.start()
        self.addCleanup(p.stop)
        self.rg = rg.RemoteGpio(self.gpio, cfg=self.cfg, store=self.store, dw_pins=lambda: self.dw, wall=self.wall,
                                mono=self.clock)

    def test_layout(self):
        lay = self.rg.layout()
        self.assertEqual(P.pins_of(lay.read_mask), [4, 5, 17, 19, 20, 22])
        self.assertEqual(P.pins_of(lay.out_mask), [5, 17, 19, 20, 22])
        self.assertEqual(P.pins_of(lay.set_mask), [5, 17, 22])              # 20: alarm task, 19: 'yes'
        self.assertEqual(lay.limits, (P.PinLimit(5, 3600, 5000, 0), P.PinLimit(17, 60, 2000, 0),
                                      P.PinLimit(22, 0, 0, 1)))
        self.assertEqual(lay.names, ((17, 'Relais'), (22, 'Lüfter-')))       # 8 bytes UTF-8
        self.assertEqual(lay.sensors, (P.Sensor(0, 4, 1), P.Sensor(1, P.PIN_NONE, 5),
                                       P.Sensor(2, P.PIN_NONE, 4)))
        P.layout_crc(P.layout_body(lay))                                    # encodes
        self.assertIs(self.rg.layout(), lay)                                 # cached

    def test_set_and_state(self):
        res = self.rg.set_pins([(17, 1, 30), (5, 1, 10), (6, 1, 5), (20, 1, 5), (17, 1, 0)], 'MD1ABC', 'ui')
        self.assertEqual(res[:4], [(17, P.R_DONE, 1), (5, P.R_DONE, 1), (6, P.R_NOT_RELEASED, None),
                                   (20, P.R_CONFLICT, None)])
        self.assertEqual(res[4], (17, P.R_TOO_LONG, None))                   # dur 0 with a time limit
        self.assertTrue(self.be.level[17])
        self.assertFalse(self.be.level[5])                                  # polarity: logical 1 = low
        level, valid, age, held = self.rg.state()
        self.assertEqual(P.pins_of(level & valid & P.mask_of([5, 17, 22])), [5, 17, 22])
        self.assertEqual(held, [(5, 10), (17, 30)])
        self.assertLess(age, P.U16_MAX)
        self.assertEqual(self.rg.set_pins([(17, 0, 0)])[0], (17, P.R_DONE, 0))    # REST ends the time
        self.assertEqual([p for p, _l in self.rg.state()[3]], [5])
        self.assertEqual(self.rg.set_pins([(22, 0, 0), (17, 1, 61)]), [(22, P.R_DONE, 0), (17, P.R_TOO_LONG, None)])

    def test_time_ends_without_core_tasker(self):
        self.rg.set_pins([(17, 1, 2)])
        self.clock.t += 2.1
        self.assertTrue(wait_for(lambda: self.be.level[17] is False))

    def test_pulse(self):
        self.assertEqual(self.rg.pulse(17, 1, 'MD1ABC', 'cli'), (P.R_DONE, 1))       # raised to MIN_PULSE_MS
        self.assertAlmostEqual(self.gpio.times_left()[17], rg.MIN_PULSE_MS / 1000.0)
        self.clock.t += 0.2
        self.assertTrue(wait_for(lambda: self.be.level[17] is False))
        self.assertEqual(self.rg.pulse(17, 2001), (P.R_TOO_LONG, None))
        self.assertEqual(self.rg.pulse(22, 100), (P.R_TOO_LONG, None))      # MAX_PULSE_MS 0: no pulse
        self.conf['pin_17']['remote_pulse_ms'] = 50                         # below the raised pulse
        self.gpio.reinit_gpio()
        self.gpio.gpio_tasker()
        self.assertEqual(self.rg.pulse(17, 10), (P.R_TOO_LONG, None))
        self.assertEqual(self.rg.pulse(6, 500), (P.R_NOT_RELEASED, None))

    def test_live_conflict_drops_times_and_writes_rest(self):
        self.rg.set_pins([(17, 1, 60), (22, 0, 60)])
        self.assertEqual(sorted(self.gpio.times_left()), [17, 22])
        self.cfg.rules = {'rules': [{'name': 'Door', 'actions': [{'type': 'gpio_set', 'pin': 17}]}]}
        with mock.patch.object(rg, 'log_throttled') as log:                # technical, without the call
            self.assertEqual(self.rg.set_pins([(17, 1, 5)], 'MD1ABC', 'ui'), [(17, P.R_CONFLICT, None)])
        self.assertNotIn('MD1ABC', str(log.call_args))
        self.assertIn("rule 'Door'", str(log.call_args))
        self.assertEqual(self.gpio.times_left(), {})
        self.assertFalse(self.be.level[17])                                 # REST written
        self.assertTrue(self.be.level[22])
        self.assertNotIn(17, P.pins_of(self.rg.layout().set_mask))
        self.cfg.rules = {}
        self.cfg.ports = {1: {'parm_PortNr': 1, 'parm_dcd_source': 'gpio', 'parm_dcd_gpio_pin': 22}}
        self.assertEqual(self.rg.pulse(22, 0)[0], P.R_CONFLICT)
        self.cfg.ports = {}
        self.dw = [5]
        self.assertEqual(self.rg.set_pins([(5, 1, 1)]), [(5, P.R_CONFLICT, None)])

    def test_reinit_drops_times(self):
        self.rg.set_pins([(17, 1, 60)])
        self.gpio.reinit_gpio()
        self.gpio.gpio_tasker()
        self.assertEqual(self.gpio.times_left(), {})
        self.assertTrue(self.gpio._worker.flush())
        self.assertFalse(self.be.level[17])                                 # the reinit wrote rest
        self.assertEqual(self.rg.state()[3], [])

    def test_alt_refused_record_and_live(self):
        """ MUSS 1: the record of the pin setup and the live ALT state (pinctrl once per generation) """
        self.conf['pin_17']['taken_despite'] = ['alt']                     # in place: the release key sees it
        self.assertNotIn(17, P.pins_of(self.rg.layout().set_mask))
        self.assertEqual(self.rg.set_pins([(17, 1, 5)]), [(17, P.R_CONFLICT, None)])
        del self.conf['pin_17']['taken_despite']
        self.assertIn(17, P.pins_of(self.rg.layout().set_mask))           # counter-check: a plain pin is free
        self.alt[5] = 'a0 PWM0'
        self.gpio.reinit_gpio()
        self.gpio.gpio_tasker()
        lay = self.rg.layout()
        self.assertNotIn(5, P.pins_of(lay.set_mask))
        self.assertEqual(self.rg.pulse(5, 200), (P.R_CONFLICT, None))
        calls = []
        self.be.pin_state = lambda p: calls.append(p) or {'alt': None}
        self.rg.layout()
        self.rg.state()
        self.assertEqual(calls, [])                                         # the display: from the cache
        self.rg.set_pins([(17, 1, 5)])
        self.assertEqual(calls, [17])                                       # a switch reads its pin fresh (K4)
        self.clock.t += rg.LIVE_TTL_S + 1
        self.rg.layout()
        self.assertIn(5, calls)                                             # the cache at most LIVE_TTL_S old

    def test_alt_at_run_time_seen_before_the_switch(self):
        """ SECURITY>KOORDINATION-540 K4: a pinctrl / dtoverlay at run time (no new cfg_generation) is seen by
            the next SET or PULSE of that pin, not only after a reinit """
        self.assertIn(17, P.pins_of(self.rg.layout().set_mask))
        self.alt[17] = 'a5 SPI1'                                            # no reinit, no new generation
        self.assertEqual(self.rg.set_pins([(17, 1, 5)]), [(17, P.R_CONFLICT, None)])
        self.assertEqual(self.rg.pulse(17, 200), (P.R_CONFLICT, None))
        self.assertNotIn(17, P.pins_of(self.rg.layout().set_mask))
        self.alt[17] = None
        self.assertEqual(self.rg.set_pins([(17, 1, 5)]), [(17, P.R_DONE, 1)])     # counter-check
        calls = []
        self.be.pin_state = lambda p: calls.append(p) or {'alt': None}
        self.assertEqual(self.rg.set_pins([(6, 1, 5)]), [(6, P.R_NOT_RELEASED, None)])
        self.assertEqual(calls, [])                                         # not released: no process

    def test_release_all(self):
        """ SECURITY>KOORDINATION-540 SOLL 4: switching off ends the running times of the way at once """
        rest = [self.be.level[p] for p in (5, 17, 22)]                      # physical, polarity as set up
        self.rg.set_pins([(17, 1, 50)], call='MD1AAA')
        self.rg.set_pins([(5, 1, 50)], call='MD2BBB')
        with self.rg.way_lock():
            self.assertEqual(self.rg.way_write(22, 0, 50.0, 'mqtt')[0], P.R_DONE)    # its rest is 1
        self.assertEqual(self.rg.release_all('mqtt'), [(22, 'mqtt', None, 'ok')])
        self.assertEqual(sorted(self.gpio.times_left()), [5, 17])
        self.assertEqual(self.rg.release_all(rg.WAY_PRP, call='MD2BBB'), [(5, 'prp', 'MD2BBB', 'ok')])
        self.assertEqual(sorted(self.gpio.times_left()), [17])
        self.assertEqual(self.rg.release_all(), [(17, 'prp', 'MD1AAA', 'ok')])
        self.assertEqual(self.gpio.times_left(), {})
        self.assertEqual([self.be.level[p] for p in (5, 17, 22)], rest)
        self.assertEqual(self.rg.release_all(), [])                          # nothing runs: nothing written

    def test_live_unknown_and_onewire(self):
        self.conf['pin_18'] = released(18)
        self.conf['pin_21'] = released(21)
        self.be.pin_state = lambda p: (_ for _ in ()).throw(OSError('pinctrl not readable'))
        self.gpio.reinit_gpio()
        self.gpio.gpio_tasker()
        with self.assertLogs('PoPT', 'WARNING'):                            # the read is logged, fail closed
            lay = self.rg.layout()
        self.assertEqual([p for p in (5, 17, 18, 21, 22) if lay.set_mask >> p & 1], [])     # every pin
        self.assertEqual(self.rg.set_pins([(17, 1, 5)]), [(17, P.R_CONFLICT, None)])
        self.conf['pin_17'] = rg.confirm_unknown(self.conf['pin_17'])
        self.gpio.reinit_gpio()
        self.gpio.gpio_tasker()
        self.assertEqual(self.rg.set_pins([(17, 1, 5), (18, 1, 5)]),
                         [(17, P.R_DONE, 1), (18, P.R_CONFLICT, None)])          # only the confirmed one
        self.be.pin_state = lambda p: {'alt': None, 'used_by': None}
        self.gpio.reinit_gpio()
        self.gpio.gpio_tasker()
        self.assertEqual(self.rg.set_pins([(18, 1, 5)]), [(18, P.R_DONE, 1)])     # relay on BCM 18
        self.onewire = [18]
        self.gpio.reinit_gpio()                                             # 1-Wire read once per generation
        self.gpio.gpio_tasker()
        self.assertEqual(self.rg.set_pins([(18, 1, 5)]), [(18, P.R_CONFLICT, None)])
        self.be.pin_readable = lambda p: False                             # no pinctrl
        self.assertIsNone(self.gpio.pin_live(18))

    def test_live_read_not_in_hardware_thread(self):
        """ the live read (pinctrl, up to 2 s per way) never blocks the hardware thread: a remote time ends on
            time while a slow read runs """
        import threading as th
        release, seen = th.Event(), []

        def slow(p):
            seen.append(th.current_thread() is self.gpio._worker._th)
            release.wait(2.0)
            return True, None
        self.rg.set_pins([(17, 1, 1)])
        self.be.pin_live = slow
        reader = th.Thread(target=self.gpio.pin_live, args=(18,))
        reader.start()
        self.clock.t += 1.1
        self.assertTrue(wait_for(lambda: self.be.level[17] is False))      # the brake works meanwhile
        release.set()
        reader.join(3.0)
        self.assertEqual(seen, [False])                                     # the caller's thread

    def test_read_ways(self):
        """ KOORDINATION 27.12. point 3: pinctrl, else raspi-gpio, else the debugfs pinmux; read only """
        import os
        import subprocess
        import tempfile
        from poptGPIO import pin_check as pc

        def run(out):
            return lambda args, **kw: subprocess.CompletedProcess(args, 0, stdout=out, stderr='')
        with mock.patch.object(pc.shutil, 'which', lambda cmd: cmd == 'raspi-gpio'):
            self.assertEqual(pc.raspi_gpio_func(18, run('GPIO 18: level=0 fsel=1 func=OUTPUT pull=DOWN\n')),
                             (True, None))
            self.assertEqual(pc.raspi_gpio_func(12, run('GPIO 12: level=0 alt=0 func=PWM0 pull=DOWN\n')),
                             (True, 'PWM0'))
            self.assertEqual(pc.raspi_gpio_func(12, run('')), (False, None))
            self.assertEqual(pc.pin_function(12, run('GPIO 12: level=0 alt=0 func=PWM0\n'), pinmux='/x/none'),
                             (True, 'PWM0'))                               # pinctrl missing: the other ways
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, 'fe200000.gpio-pinctrl-bcm2711'))
            path = os.path.join(tmp, 'fe200000.gpio-pinctrl-bcm2711', 'pinmux-pins')
            with open(path, 'w', encoding='utf-8') as f:
                f.write('Pinmux settings per pin\npin 12 (gpio12): fe20c000.pwm (GPIO UNCLAIMED) function pwm0 '
                        'group gpio12\npin 18 (gpio18): (MUX UNCLAIMED) (GPIO UNCLAIMED)\n')
            pat = os.path.join(tmp, '*bcm2*', 'pinmux-pins')
            self.assertEqual(pc.debugfs_func(12, pat), (True, 'pwm0'))
            self.assertEqual(pc.debugfs_func(18, pat), (False, None))     # unclaimed: a firmware ALT is possible
            self.assertEqual(pc.debugfs_func(5, pat), (False, None))
            with mock.patch.object(pc.shutil, 'which', lambda cmd: False):
                self.assertEqual(pc.pin_function(12, pinmux=pat), (True, 'pwm0'))
                self.assertEqual(pc.pin_function(12, pinmux='/x/none'), (False, None))

    def test_pin_live_one_way(self):
        """ SECURITY>DIREWOLF-13 SOLL 1: readability and ALT from one read of one way - pinctrl useless,
            raspi-gpio says PWM0: 'alt', never 'gpio' """
        import functools
        import subprocess
        from poptGPIO import gpio_backend as gb
        from poptGPIO import pin_check as pc

        def run(answer):
            def _run(args, **kw):
                out = 'nonsense\n' if args[0] == 'pinctrl' else answer
                return subprocess.CompletedProcess(args, 0, stdout=out, stderr='')
            return _run
        be = gb.GpioBackend()
        for answer, want in (('GPIO 12: level=0 alt=0 func=PWM0\n', (True, 'PWM0')),
                             ('GPIO 12: level=0 fsel=1 func=OUTPUT\n', (True, None))):
            fake = run(answer)
            with self.subTest(answer=answer), \
                    mock.patch.object(pc.shutil, 'which', lambda cmd: cmd in ('pinctrl', 'raspi-gpio')), \
                    mock.patch.object(gb, 'pin_function', functools.partial(pc.pin_function, run=fake,
                                                                            pinmux='/x/none')), \
                    mock.patch.object(gb, 'pinctrl_func', functools.partial(pc.pinctrl_func, run=fake)), \
                    mock.patch.object(gb, 'pinctrl_alt', functools.partial(pc.pinctrl_alt, run=fake)):
                self.assertEqual(be.pin_live(12), want)
                self.assertEqual(be.pin_state(12)['alt'], want[1])           # the pin check agrees

        def both(pinctrl, raspi):
            def _run(args, **kw):
                out = pinctrl if args[0] == 'pinctrl' else raspi
                return subprocess.CompletedProcess(args, 0, stdout=out, stderr='')
            return _run
        with mock.patch.object(pc.shutil, 'which', lambda cmd: cmd in ('pinctrl', 'raspi-gpio')):
            fn = lambda pin, run: pc.pin_function(pin, run, pinmux='/x/none')     # noqa: E731
            self.assertEqual(fn(12, both('12: op dl pd | lo // GPIO12 = output\n',
                                         'GPIO 12: level=0 alt=0 func=PWM0\n')), (True, 'PWM0'))    # ALT wins
            self.assertEqual(fn(12, both('12: op dl pd | lo // GPIO12 = output\n', 'garbage\n')),
                             (True, None))                                 # counter-check: one clear way
            self.assertEqual(fn(12, both('garbage\n', 'garbage\n')), (False, None))    # junk is not GPIO
            self.assertEqual(fn(12, both('12: zz // GPIO12 = ?\n', 'garbage\n')), (False, None))

    def test_pin_live_query(self):
        from poptGPIO import gpio_ui_port as gup
        self.alt[5] = 'a0 PWM1'
        core = mock.Mock(get_GPIO=lambda: self.gpio)
        self.assertEqual((gup._pin_live(core, 5), gup._pin_live(core, 17)), ('a0 PWM1', 'gpio'))
        self.assertIsNone(gup._pin_live(mock.Mock(get_GPIO=lambda: None), 5))

    def test_release_change_in_place_seen(self):
        """ SECURITY KANN 1: a release taken back in place (no reinit) is not kept by the cache """
        self.assertIn(17, P.pins_of(self.rg.layout().set_mask))
        self.conf['pin_17']['remote_set'] = False
        self.assertNotIn(17, P.pins_of(self.rg.layout().set_mask))

    def test_hw_error_and_busy(self):
        self.be.fail.add(17)
        with self.assertLogs('PoPT', 'ERROR'):
            self.assertEqual(self.rg.set_pins([(17, 1, 5)])[0][1], P.R_HW_ERROR)
        self.be.fail.discard(17)
        with mock.patch.object(self.gpio._worker, 'call', return_value=None):
            with self.assertRaises(TimeoutError):
                self.rg.set_pins([(17, 1, 5)])
        self.assertIn(17, self.gpio.times_left())                           # T3: the time is in
        self.gpio._worker.release_pin(17)                                   # EBUSY / lost: busy
        self.assertEqual(self.rg.set_pins([(17, 1, 5)]), [(17, P.R_CONFLICT, None)])

    def test_sensors(self):
        self.wall.t = 5000.0
        self.store.data = {'cpuTemp': Reading(48.04, 4990.0), '1wire-1': Reading(21.5, 4900.0),
                           'sens.bme280.press': Reading(1013.2, 4999.0, status='error')}
        age, values = self.rg.sensors()
        self.assertEqual(values, [(0, 215, True), (1, 480, False), (2, 10132, True)])
        self.assertEqual(age, 100)
        self.store.data = {}
        self.assertEqual(self.rg.sensors(), (P.U16_MAX, [(0, None, False), (1, None, False), (2, None, False)]))

    def test_threads_serialized(self):
        out = []

        def run():
            out.append(self.rg.set_pins([(17, 1, 30)]))
        ths = [threading.Thread(target=run) for _ in range(4)]
        for th in ths:
            th.start()
        for th in ths:
            th.join(5)
        self.assertEqual(out, [[(17, P.R_DONE, 1)]] * 4)

    def test_prp_service_on_top(self):
        from prp.prp_gpio.server import GpioService
        from tests.prp_gpio_fake import FakeAudit, FakeRights
        audit = FakeAudit()
        svc = GpioService(lambda: self.rg, FakeRights({'MD1ABC': {'gpio_read', 'gpio_set'}}), audit)
        out, level = svc.set_pins('MD1ABC', [(17, 1, 30), (6, 1, 5)], 'ui')
        self.assertEqual(out, [(17, P.R_DONE, 1), (6, P.R_NOT_RELEASED, None)])
        self.assertTrue(level >> 17 & 1)
        self.assertEqual(len(audit.entries), 2)
        crc, level, valid, _age, held = svc.read('MD1ABC')
        self.assertEqual(held, [(17, 30)])
        audit.ok = False                                                    # T2 with the real GPIO side
        with self.assertRaises(Exception):
            svc.set_pins('MD1ABC', [(17, 0, 0)], 'ui')
        self.assertTrue(self.be.level[17])

    def test_get_remote_gpio(self):
        from prp.prp_gpio.backend import get_backend, usable
        core = mock.Mock(get_GPIO=lambda: self.gpio)
        with mock.patch.object(rg, 'RemoteGpio', lambda g: self.rg if g is self.gpio else None):
            rg._instance = None
            self.assertIs(get_backend(core), self.rg)
            self.assertIs(rg.get_remote_gpio(core), self.rg)
        self.assertTrue(usable(self.rg))
        self.assertIsNone(rg.get_remote_gpio(mock.Mock(get_GPIO=lambda: None)))
        self.assertIsNone(rg.get_remote_gpio(None))
        rg._instance = None


class PinSetupRecord(unittest.TestCase):
    """ MUSS 1, the GUI half: the pin setup keeps the warnings said yes to; init_pin gets the pin config without it
        (pin_conf_checked knows only the keys of a new pin), the saved entry has it """
    def test_yes_to_alt_is_kept(self):
        from gui.settings import guiGPIO_PinSetup as mod
        win = object.__new__(mod.GPIO_pinSetup)
        win.winfo_exists = lambda: True
        win._root_win = None
        win._confirm_pin = lambda pin_id, warnings: True
        sent = []
        win._setup_pin = lambda cfg: sent.append({k: v for k, v in cfg.items() if k != 'taken_despite'})
        win._checked(18, True, '', [['alt', 'a0 PWM0'], ['bus', 'x']])
        self.assertEqual(win._pin_cfg[1]['taken_despite'], ['alt', 'bus'])
        win._checked(19, True, '', [])
        self.assertNotIn('taken_despite', win._pin_cfg[1])
        with mock.patch.object(mod.core_link, 'call_then', return_value=True) as call:
            mod.GPIO_pinSetup._setup_pin(win, dict(pin(18), taken_despite=['alt']))
        self.assertNotIn('taken_despite', call.call_args[1]['pin_conf'])
        from poptGPIO.gpio_ui_port import pin_conf_checked
        pin_conf_checked(call.call_args[1]['pin_conf'])                    # accepted as it is sent


if __name__ == '__main__':
    unittest.main()
