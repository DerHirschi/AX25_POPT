"""
P99 B step 2 (DEV-Direwolf): channel busy from a GPIO input per port, poptGPIO/edge_service.py, and the pins
Dire Wolf drives (core_setup.dw_gpio_pins, direwolf_gen.parse_conf 'DCD GPIO'). Fake inputs, no hardware.
"""
import os
import tempfile
import unittest

import cli  # noqa: F401  (import order: avoids circular imports)
from core.ext_process import core_setup
from core.ext_process.direwolf_gen import parse_conf
from poptGPIO import edge_service as es

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class FakeInputs:
    def __init__(self, refuse=()):
        self.added, self.started, self.stopped = [], False, False
        self.refuse = set(refuse)
        self.busy = {}

    def add(self, pin, active_low, debounce_ms, hold_ms):
        self.added.append((pin, active_low, debounce_ms, hold_ms))
        return None if pin in self.refuse else 'gpio'

    def start(self):
        self.started = True

    def stop(self, timeout=2.0):
        self.stopped = True
        return True

    def busy_s(self, pin):
        return self.busy.get(pin)


def gpio_port(pin, **kw):
    cfg = dict(parm_dcd_source='gpio', parm_dcd_gpio_pin=pin)
    cfg.update(kw)
    return cfg


class Cfg(unittest.TestCase):
    def test_source_and_defaults(self):
        self.assertEqual(es.dcd_source({}), 'dw_lines')                 # old configs: as today
        self.assertEqual(es.dcd_source({'parm_dcd_source': 'x'}), 'dw_lines')
        self.assertEqual(es.dcd_gpio_cfg(gpio_port(26)), dict(pin=26, active_low=True, debounce_ms=20, hold_ms=100))
        for cfg in ({}, {'parm_dcd_source': 'dw_lines', 'parm_dcd_gpio_pin': 26}, gpio_port(-1), gpio_port(True),
                    gpio_port('26'), gpio_port(512)):
            self.assertIsNone(es.dcd_gpio_cfg(cfg), cfg)

    def test_conflicts(self):
        wanted = {1: 26, 2: 26, 3: 21}
        self.assertEqual(es.pin_conflicts(2, 1, wanted), ['bus'])
        self.assertEqual(es.pin_conflicts(26, 1, wanted, dw_pins={26}, popt_pins=[26]),
                         ['dire_wolf', 'popt_gpio', 'port 2'])
        self.assertEqual(es.pin_conflicts(21, 3, wanted), [])

    def test_popt_gpio_pins(self):
        self.assertEqual(es.popt_gpio_pins({'pin_1': {'pin': 20}, 'pin_2': {'pin': None}, 'other': {'pin': 5},
                                            'pin_3': 'x'}), [20])


class Service(unittest.TestCase):
    def tearDown(self):
        es.stop_edge_inputs()

    def test_no_gpio_port_opens_nothing(self):
        made = []
        self.assertIsNone(es.start_edge_inputs({1: {}, 2: {'parm_dcd_source': 'dw_lines'}},
                                               make_inputs=lambda: made.append(1)))
        self.assertEqual(made, [])
        self.assertIsNone(es.edge_busy_s(1))

    def test_start_refuse_and_answer(self):
        fake = FakeInputs(refuse={20})
        cfgs = {1: gpio_port(26, parm_dcd_gpio_active_low=False, parm_dcd_gpio_hold_ms=0), 2: gpio_port(17),
                3: gpio_port(2), 4: gpio_port(20), 5: {}}
        with self.assertLogs('PoPT', 'ERROR') as cm:
            svc = es.start_edge_inputs(cfgs, dw_pins={17}, make_inputs=lambda: fake)
        text = '\n'.join(cm.output)
        self.assertIn('port 2: GPIO 17 refused (dire_wolf)', text)
        self.assertIn('port 3: GPIO 2 refused (bus)', text)
        self.assertEqual([a[0] for a in fake.added], [26, 20])           # never asked for 17 or 2
        self.assertEqual(fake.added[0], (26, False, 20, 0))
        self.assertEqual(svc.ports(), {1: 26})
        self.assertTrue(fake.started)
        fake.busy[26] = 3.5
        self.assertEqual(es.edge_busy_s(1), 3.5)
        self.assertIsNone(es.edge_busy_s(4))
        fake.busy[26] = es.BUSY_MAX_S + 1                                  # stuck line: not trusted
        self.assertIsNone(es.edge_busy_s(1))
        es.stop_edge_inputs()
        self.assertTrue(fake.stopped)
        self.assertIsNone(es.get_edge_inputs())

    def test_two_ports_one_pin_both_refused(self):
        with self.assertLogs('PoPT', 'ERROR'):
            self.assertIsNone(es.start_edge_inputs({1: gpio_port(26), 2: gpio_port(26)},
                                                   make_inputs=FakeInputs))

    def test_never_raises(self):
        def boom():
            raise OSError(19, 'no device')
        with self.assertLogs('PoPT', 'ERROR'):
            self.assertIsNone(es.start_edge_inputs({1: gpio_port(26)}, make_inputs=boom))
        with self.assertLogs('PoPT', 'ERROR'):
            self.assertIsNone(es.start_edge_inputs(object()))


class DireWolfPins(unittest.TestCase):
    def test_parse_dcd_gpio(self):
        info = parse_conf('PTT GPIO 17\nDCD GPIO -27\nCHANNEL 1\nDCD GPIOD gpiochip0 22\n')
        self.assertEqual(info.gpio_pins, [(0, 17, 1)])
        self.assertEqual(info.dcd_gpio_pins, [(0, 27, 2), (1, 22, 4)])

    def test_pins_of_the_instances(self):
        with tempfile.TemporaryDirectory() as tmp:
            conf = os.path.join(tmp, 'direwolf.conf')
            with open(conf, 'w', encoding='utf-8') as f:
                f.write('PTT GPIO 12\nDCD GPIO 13\n')
            cfgs = [dict(name='dw1', profile='direwolf', conf=conf),
                    dict(name='dw2', conf='', gen=dict(ptt_type='gpio', ptt_gpio=16, dcd_gpio=19)),
                    dict(name='dw3', conf=os.path.join(tmp, 'missing.conf'), gen=dict(ptt_type='none', ptt_gpio=5,
                                                                                    dcd_gpio=-1)),
                    dict(name='x', profile='other', conf=conf), 'junk']
            self.assertEqual(core_setup.dw_gpio_pins(cfgs), {12, 13, 16, 19})


class CoreHook(unittest.TestCase):
    def test_start_after_gpio_and_stop_before_it(self):
        with open(os.path.join(ROOT, 'core', 'popt_core.py'), encoding='utf-8') as f:
            src = f.read()
        start = ['self._gpio = poptGPIO_main(self)', 'start_edge_inputs(POPT_CFG.get_port_CFGs()']
        stop = ["step('GPIO edge inputs', stop_edge_inputs)", "step('GPIO', self._gpio.close_gpio_pins)",
                "step('ports', self.port_manager.close_all_ports)"]
        for marks in (start, stop):
            pos = [src.find(m) for m in marks]
            self.assertNotIn(-1, pos, dict(zip(marks, pos)))
            self.assertEqual(pos, sorted(pos))


if __name__ == '__main__':
    unittest.main()
