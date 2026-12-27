"""
Testwache P99 (KOORDINATION, user rule): the GPIO DCD input of a port (poptGPIO/edge_service, DEV-Direwolf) and the
PoPT GPIO / automation pins (poptGPIO_main, gpio_cfg pin_*) must never bite each other. False GPIO kernel of
tests.test_gpio_edges_p99, no hardware:
- a DCD pin on an automation pin is refused, and the other way round (the pin check of the automation knows it)
- the same pin in another spelling is still found
- EBUSY at run time: no crash, the port has no GPIO answer (channel_busy_s falls back to dw_lines), the automation
  keeps the line (nothing taken over, no second request)
- no line is ever requested as output
"""
import cli  # noqa: F401
import unittest
from unittest import mock
from unittest.mock import MagicMock

from cfg.default_config import getNew_gpio_pin_cfg
from poptGPIO import edge_service as es
from poptGPIO import gpio_ioctl as gi
from tests.test_gpio_edges_p99 import FLAG_OUTPUT, Clock, FakeKernel, inputs

PIN = 26


def port(pin=PIN, src='gpio'):
    return {'parm_dcd_source': src, 'parm_dcd_gpio_pin': pin}


class Base(unittest.TestCase):
    def setUp(self):
        self.kern, self.clock = FakeKernel(level=0), Clock()
        self.made = []
        old = es._service
        self.addCleanup(lambda: setattr(es, '_service', old))
        es._service = None

    def make(self):
        inp = inputs(self.kern, self.clock)
        self.made.append(inp)
        self.addCleanup(inp.stop, 0.1)
        return inp

    def start(self, ports, popt_pins=(), dw_pins=()):
        with self.assertLogs('', level='DEBUG') as cm:
            import logging
            logging.getLogger().debug('tw')
            svc = es.start_edge_inputs(ports, dw_pins, popt_pins, make_inputs=self.make)
        return svc, '\n'.join(cm.output)

    def requested(self):
        return [o for o, _f, _a in self.kern.requests]


class DcdOnAutomationPin(Base):
    def test_refused_no_request(self):
        svc, log = self.start({1: port()}, popt_pins=es.popt_gpio_pins(dict([getNew_gpio_pin_cfg(PIN)])))
        self.assertIsNone(svc)
        self.assertNotIn(PIN, self.requested(), 'the automation pin is never requested for DCD')
        self.assertIn('popt_gpio', log)
        self.assertIsNone(es.edge_busy_s(1))

    def test_other_port_still_gets_its_pin(self):
        svc, _log = self.start({1: port(), 2: port(22)}, popt_pins=[PIN])
        self.assertIsNotNone(svc)
        self.assertEqual(self.requested(), [22])

    def test_spelling_of_the_automation_pin(self):
        """ the same BCM line written as text or float in gpio_cfg (hand-edited, JSON import) """
        for spelt in ('26', ' 26', 26.0):     # gpio_backend takes int(p): all are line 26
            with self.subTest(pin=spelt):
                cfg = dict([getNew_gpio_pin_cfg(PIN)])
                cfg[f'pin_{PIN}']['pin'] = spelt
                self.kern.requests.clear()
                es._service = None
                self.start({1: port()}, popt_pins=es.popt_gpio_pins(cfg))
                self.assertNotIn(PIN, self.requested(), f'{spelt!r} is line {PIN}')

    def test_spelling_of_the_dcd_pin_never_grabs_blind(self):
        for spelt in ('26', 26.0, True):
            with self.subTest(pin=spelt):
                self.kern.requests.clear()
                es._service = None
                self.start({1: port(spelt)}, popt_pins=[PIN])
                self.assertNotIn(PIN, self.requested())


class AutomationOnDcdPin(Base):
    """ the other way round: the pin check of the automation (poptGPIO_main.check_pin, asked before init_pin)
        names a pin that a port uses as DCD input """

    def check(self, pin):
        from poptGPIO import gpio_backend as gb
        from poptGPIO import poptGPIO_main as main_mod
        be = gb.FakeBackend()
        be.pin_state = lambda p: dict(alt=None, used_by=None)
        cfg = MagicMock()
        cfg.get_gpio_cfg.return_value = dict([getNew_gpio_pin_cfg(17)])
        cfg.get_port_CFGs.return_value = {1: port()}
        with mock.patch.object(main_mod, 'POPT_CFG', cfg), \
                mock.patch.object(main_mod, 'select_backend', return_value=(be, 'backend=fake')), \
                mock.patch('cfg.popt_config.POPT_CFG', cfg, create=True):
            gpio = main_mod.poptGPIO_main(MagicMock())
            self.addCleanup(gpio.close_gpio_pins)
            return gpio.check_pin(pin)

    def test_pin_check_names_the_dcd_input(self):
        self.assertNotEqual(self.check(PIN), [], f'GPIO {PIN} is the DCD input of port 1')
        self.assertEqual(self.check(22), [])

    def test_pin_check_names_a_running_dcd_input(self):
        svc, _log = self.start({1: port()})
        self.assertIsNotNone(svc)
        self.assertNotEqual(self.check(PIN), [], 'the running DCD input holds the line')


class RuntimeBusy(Base):
    def test_ebusy_no_crash_falls_back(self):
        self.kern.busy = {PIN}                  # the automation (or another program) holds the line
        svc, log = self.start({1: port()})
        self.assertIsNone(svc)
        self.assertIsNone(es.edge_busy_s(1), 'no GPIO answer: the port uses dw_lines')
        self.assertEqual(self.requested().count(PIN), 1, 'asked once, nothing taken over')
        self.assertEqual(self.kern.forbidden, [])
        self.assertIn(str(PIN), log)

    def test_ebusy_on_one_port_keeps_the_others(self):
        self.kern.busy = {PIN}
        svc, _log = self.start({1: port(), 2: port(22)})
        self.assertIsNotNone(svc)
        self.assertIsNone(svc.busy_s(1))
        self.assertIsNone(es.edge_busy_s(1))

    def test_dw_lines_port_never_requests(self):
        svc, _log = self.start({1: port(src='dw_lines'), 2: {}})
        self.assertIsNone(svc)
        self.assertEqual(self.kern.requests, [])


class NeverOutput(Base):
    def test_no_output_flag_ever(self):
        self.kern.edges_ok = False              # also the polling fallback
        self.start({1: port(), 2: port(22), 3: port(23)})
        self.kern.edges_ok = True
        es._service = None
        self.start({4: port(24)})
        self.assertTrue(self.kern.requests)
        for offset, flags, attrs in self.kern.requests:
            with self.subTest(offset=offset):
                self.assertFalse(flags & FLAG_OUTPUT)
                self.assertTrue(flags & gi.FLAG_INPUT)
                self.assertEqual(attrs, 0)
        self.assertEqual(self.kern.forbidden, [])


if __name__ == '__main__':
    unittest.main()
