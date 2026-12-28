"""
KOORDINATION>DIREWOLF-37 (CAN note of DEV-Core in CORE>DIREWOLF-11): a deleted port kept its GPIO DCD / PTT inputs
until the next PoPT start. port.delete now calls edge_service.release_port_inputs after close_port: the lines are
free again (another port or the automation may take them), the port's fallbacks are forgotten.
Fake inputs, no hardware.
"""
import unittest
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from poptGPIO import edge_service as es
from tests.test_ptt_gpio_r79 import FakeInputs, ptt_port, PIN, DCD_PIN


def dcd_port(pin=DCD_PIN, **kw):
    cfg = dict(parm_dcd_source='gpio', parm_dcd_gpio_pin=pin)
    cfg.update(kw)
    return cfg


class Release(unittest.TestCase):
    def tearDown(self):
        es.stop_edge_inputs(0.1)

    def test_inputs_of_the_deleted_port_are_free(self):
        fake = FakeInputs()
        ports = {1: dict(dcd_port(), **ptt_port()), 2: ptt_port(23)}
        svc = es.start_edge_inputs(ports, make_inputs=lambda: fake)
        es.release_port_inputs(1)
        self.assertEqual(sorted(fake.removed), sorted([DCD_PIN, PIN]))
        self.assertEqual((svc.ports(), svc.ptt_ports()), ({}, {2: 23}))     # the other port keeps its input
        del ports[1]
        self.assertEqual(es.reload_port_inputs(3, {**ports, 3: ptt_port()}, (), ()),
                         {'dcd': None, 'ptt': PIN})                         # the pin is free for another port

    def test_fallback_forgotten_and_unknown_port(self):
        fake = FakeInputs(refuse={PIN})
        with self.assertLogs(level='WARNING'):
            es.start_edge_inputs({1: ptt_port(), 2: dcd_port()}, make_inputs=lambda: fake)
        self.assertIn(1, es.ptt_fallbacks())
        es.release_port_inputs(1)
        self.assertNotIn(1, es.ptt_fallbacks())
        es.release_port_inputs(9)                                           # not a GPIO port: nothing
        self.assertEqual(fake.removed, [])

    def test_no_service_never_raises(self):
        es.release_port_inputs(1)
        with mock.patch.object(es, '_service', mock.Mock(drop_port=mock.Mock(side_effect=OSError('x')))), \
                self.assertLogs(level='ERROR'):
            es.release_port_inputs(1)


class PortDelete(unittest.TestCase):
    """ port.delete (core/ui_port/port_cfg_port.py): release after close_port, before the config goes """
    def setUp(self):
        from tests.test_ui_port_s2_order3 import TestPortSettingsCommands
        self.h = TestPortSettingsCommands('test_delete')
        self.h.setUp()
        self.addCleanup(self.h.doCleanups)

    def delete(self, release_side_effect=None):
        h, order = self.h, []
        h.pm.close_port.side_effect = lambda pid: order.append(('close', pid))
        h.cfg.del_port_CFG_fm_id.side_effect = lambda pid: order.append(('cfg', pid)) or True

        def release(pid):
            order.append(('release', pid))
            if release_side_effect:
                raise release_side_effect
        with mock.patch('cfg.cfg_fnc.del_port_data'), \
                mock.patch('core.ext_process.direwolf_setup.release_port_instance'), \
                mock.patch.object(es, 'release_port_inputs', side_effect=release):
            h.admin.call('port.delete', port_id=1)
            done = h.wait_done()
        return done, order

    def test_release_between_close_and_config(self):
        done, order = self.delete()
        self.assertTrue(done['ok'], done)
        self.assertEqual(order, [('close', 1), ('release', 1), ('cfg', 1)])

    def test_an_error_does_not_stop_the_delete(self):
        with self.assertLogs(level='ERROR'):
            done, order = self.delete(RuntimeError('boom'))
        self.assertTrue(done['ok'], done)
        self.assertEqual(order[-1], ('cfg', 1))


if __name__ == '__main__':
    unittest.main()
