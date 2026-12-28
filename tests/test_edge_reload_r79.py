"""
KOORDINATION>DIREWOLF-36 (DEV-Core CORE-366): a changed DCD / PTT GPIO setting of a port took effect only after a
PoPT restart - edge_service read the ports once at the core start. reload_port_inputs(port_id) (called by the port
restart) releases the port's inputs and requests them again as set now, with the checks of the start (bus,
automation, Dire Wolf's pins, the other ports, EBUSY). Fake inputs, no hardware.
"""
import threading
import types
import unittest
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from poptGPIO import edge_service as es
from tests.test_ptt_gpio_r79 import FakeInputs, ptt_port, PIN, DCD_PIN


def dcd_port(pin=DCD_PIN, **kw):
    cfg = dict(parm_dcd_source='gpio', parm_dcd_gpio_pin=pin)
    cfg.update(kw)
    return cfg


class Reload(unittest.TestCase):
    def tearDown(self):
        es.stop_edge_inputs(0.1)

    def reload(self, port_id, ports, fake=None, **kw):
        return es.reload_port_inputs(port_id, ports, kw.pop('dw_pins', ()), kw.pop('popt_pins', ()),
                                     make_inputs=(lambda: fake) if fake else None)

    def test_changed_pin_polarity_and_debounce(self):
        fake = FakeInputs()
        ports = {1: dcd_port(), 2: ptt_port()}
        svc = es.start_edge_inputs(ports, make_inputs=lambda: fake)
        ports[1] = dcd_port(17, parm_dcd_gpio_active_low=False, parm_dcd_gpio_debounce_ms=9)
        self.assertEqual(self.reload(1, ports), {'dcd': 17, 'ptt': None})
        self.assertEqual(fake.removed, [DCD_PIN])
        self.assertEqual(fake.added[-1][:3], (17, False, 9))
        self.assertEqual(svc.ports(), {1: 17})
        self.assertEqual(svc.ptt_ports(), {2: PIN})                  # the other port keeps its input
        self.assertIs(es.get_edge_inputs(), svc)

    def test_switched_off_and_on_again(self):
        fake = FakeInputs()
        ports = {1: dict(dcd_port(), **ptt_port())}
        svc = es.start_edge_inputs(ports, make_inputs=lambda: fake)
        ports[1] = dict(parm_dcd_source='dw_lines', parm_tx_confirm='off')
        self.assertEqual(self.reload(1, ports), {'dcd': None, 'ptt': None})
        self.assertEqual(sorted(fake.removed), sorted([DCD_PIN, PIN]))
        self.assertEqual((svc.ports(), svc.ptt_ports()), ({}, {}))
        ports[1] = ptt_port(23)
        self.assertEqual(self.reload(1, ports), {'dcd': None, 'ptt': 23})
        self.assertEqual(svc.ptt_ports(), {1: 23})
        self.assertEqual(fake.added[-1], (23, True, 5, 0))         # PTT: no hold

    def test_first_input_after_the_start_opens_the_device(self):
        """ no port wanted one at the core start: the restart of the first one starts the service """
        self.assertIsNone(es.start_edge_inputs({1: {}}, make_inputs=FakeInputs))
        fake = FakeInputs()
        self.assertEqual(self.reload(1, {1: ptt_port()}, fake), {'dcd': None, 'ptt': PIN})
        self.assertEqual(es.get_edge_inputs().ptt_ports(), {1: PIN})
        self.assertEqual(es.ptt_source(dict(ptt_port(), parm_PortNr=1)), 'gpio')

    def test_refused_like_at_the_start(self):
        fake = FakeInputs(refuse={17})
        ports = {1: dcd_port(), 2: ptt_port()}
        es.start_edge_inputs(ports, make_inputs=lambda: fake)
        for change, why in ((ptt_port(), ['port 2 PTT']),               # the other port's pin
                            (dcd_port(2), ['bus']),
                            (dcd_port(25), ['dire_wolf']),
                            (dcd_port(17), ['busy'])):
            with self.subTest(why=why):
                ports[1] = change
                with self.assertLogs(level='WARNING'):
                    self.reload(1, ports, dw_pins=[25])
                fb = es.ptt_fallbacks() if 'parm_tx_confirm' in change else es.dcd_fallbacks()
                self.assertTrue(set(why) <= set(fb[1]['why']), fb)
        ports[1] = dcd_port()
        self.assertEqual(self.reload(1, ports), {'dcd': DCD_PIN, 'ptt': None})
        self.assertNotIn(1, es.dcd_fallbacks())                      # the old fallback is gone
        self.assertEqual(es.dcd_source(dict(dcd_port(), parm_PortNr=1)), 'gpio')

    def test_bad_value_is_no_input(self):
        fake = FakeInputs()
        ports = {1: ptt_port()}
        es.start_edge_inputs(ports, make_inputs=lambda: fake)
        ports[1] = ptt_port(999)
        with self.assertLogs(level='WARNING'):
            self.assertEqual(self.reload(1, ports), {'dcd': None, 'ptt': None})
        self.assertEqual(es.ptt_fallbacks()[1]['why'], ['pin'])
        self.assertEqual([a[0] for a in fake.added], [PIN])          # never another line

    def test_never_raises(self):
        def broken():
            raise OSError('no gpiochip')
        with self.assertLogs(level='WARNING'):
            self.assertEqual(es.reload_port_inputs(1, {1: ptt_port()}, (), (), make_inputs=broken),
                             {'dcd': None, 'ptt': None})
        self.assertEqual(es.ptt_fallbacks()[1]['why'], ['no_gpio'])
        with self.assertLogs(level='ERROR'):
            self.assertEqual(es.reload_port_inputs(1, 'not a mapping', (), ()), {'dcd': None, 'ptt': None})


class PortRestart(unittest.TestCase):
    """ core/port_manager._reinit_port reloads the inputs once, after close_port and before init_port """
    def run_reinit(self, reload_side_effect=None):
        from core.port_manager import PortManager
        order = []
        pm = types.SimpleNamespace(
            _popt_handler=types.SimpleNamespace(api=mock.Mock()), ax25_ports={}, is_lent=lambda pid: False,
            _reinit_lock=threading.RLock(),
            _run_shutdown_steps=lambda pid: order.append(('steps', pid)),
            close_port=lambda pid: order.append(('close', pid)),
            init_port=lambda port_id: order.append(('init', port_id)) and False)
        pm._reinit_port = lambda pid: PortManager._reinit_port(pm, pid)

        def reload(pid):
            order.append(('reload', pid))
            if reload_side_effect:
                raise reload_side_effect
        with mock.patch('core.port_manager.time.sleep'), \
                mock.patch('core.port_manager.POPT_CFG.get_port_CFGs', return_value={}), \
                mock.patch.object(es, 'reload_port_inputs', side_effect=reload):
            PortManager._reinit_port_th(pm, 2)
        return order

    def test_once_before_init(self):
        self.assertEqual(self.run_reinit(), [('steps', 2), ('close', 2), ('reload', 2), ('init', 2)])

    def test_an_error_does_not_stop_the_restart(self):
        with self.assertLogs(level='ERROR'):
            order = self.run_reinit(RuntimeError('boom'))
        self.assertEqual(order[-2:], [('reload', 2), ('init', 2)])


if __name__ == '__main__':
    unittest.main()
