"""
Testwache P99 B GPIO, schema (KOORDINATION; feature/ax25-p99-gpio-schema 86255737a, DEV-AX25): factory values and
limits of parm_dcd_*, and the remote case - a GPIO input is hardware of the core's computer: a network admin must
not set parm_dcd_source 'gpio' or a parm_dcd_gpio_pin without gui.remote_system (as cfg.set refuses a device of
LOCAL_FIELDS, e.g. 1wire device_path, printer device). The factory values change nothing.
"""
import cli  # noqa: F401
import copy
import unittest
from types import SimpleNamespace
from unittest import mock

import core.ui_port  # noqa: F401
from cfg.default_config import getNew_port_cfg
from core.ui_port import net_admin as na
from core.ui_port.commands import COMMANDS
from poptGPIO import edge_service as es

REC = SimpleNamespace(account='MD5ADM')


def setUpModule():
    from core.ui_port import areas
    areas.load()


class Factory(unittest.TestCase):
    def test_values(self):
        cfg = getNew_port_cfg()
        self.assertEqual({k: cfg.get(k) for k in ('parm_dcd_source', 'parm_dcd_gpio_pin', 'parm_dcd_gpio_active_low',
                                                  'parm_dcd_gpio_debounce_ms', 'parm_dcd_gpio_hold_ms')},
                         dict(parm_dcd_source='dw_lines', parm_dcd_gpio_pin=-1, parm_dcd_gpio_active_low=True,
                              parm_dcd_gpio_debounce_ms=20, parm_dcd_gpio_hold_ms=100))
        self.assertIs(cfg.get('parm_T1_hold_dcd'), False)

    def test_factory_opens_no_input(self):
        self.assertIsNone(es.dcd_gpio_cfg(getNew_port_cfg()))
        self.assertIsNone(es.start_edge_inputs({1: getNew_port_cfg()}, make_inputs=lambda: 1 / 0))

    def test_limits_match_the_reader(self):
        from ax25.ax25_ports.port_limits import PORT_LIMITS
        from poptGPIO import gpio_edges as ge
        lim = {k: v for k, v in PORT_LIMITS.items() if k.startswith('parm_dcd')}
        self.assertTrue(lim, 'limits of parm_dcd_* in PORT_LIMITS')
        deb = lim.get('parm_dcd_gpio_debounce_ms')
        hold = lim.get('parm_dcd_gpio_hold_ms')
        self.assertEqual(tuple(deb)[:2], (0, ge.DEBOUNCE_MAX_MS))
        self.assertEqual(tuple(hold)[:2], (0, ge.HOLD_MAX_MS))
        pin = lim.get('parm_dcd_gpio_pin')
        if pin is not None:
            self.assertEqual(tuple(pin)[:2], (-1, es.PIN_MAX))

    def test_schema_entries_not_remote(self):
        from cfg.schema import ax25 as sch
        src = open(sch.__file__, encoding='utf-8').read()
        for key in ('parm_dcd_source', 'parm_dcd_gpio_pin', 'parm_dcd_gpio_active_low', 'parm_dcd_gpio_debounce_ms',
                    'parm_dcd_gpio_hold_ms'):
            self.assertIn(f"'{key}'", src.replace(f"_PORT + '{key}'", f"'{key}'"), key)


class Remote(unittest.TestCase):
    def verdict(self, change, switch=False):
        old = na._stored('port_cfgs') or {}
        new = copy.deepcopy(old) if old else {1: getNew_port_cfg()}
        if not old:
            with mock.patch.object(na, '_stored', return_value={1: getNew_port_cfg()}):
                return self._run(change, new, switch, {1: getNew_port_cfg()})
        return self._run(change, new, switch, None)

    def _run(self, change, new, switch, stored):
        pid = sorted(new)[0]
        new[pid].update(change)
        args = {'area': 'port_cfgs', 'value': new}
        with mock.patch.object(na, 'remote_system_on', return_value=switch):
            if stored is not None:
                with mock.patch.object(na, '_stored', return_value=stored):
                    return na.refusal(COMMANDS['cfg.set'], 'net', 'admin', args, REC)
            return na.refusal(COMMANDS['cfg.set'], 'net', 'admin', args, REC)

    def test_gpio_source_and_pin_need_remote_system(self):
        """ the device is the input pin of a port with source 'gpio' (net_admin.port_devices): source and pin
            together need the switch; one of them alone takes no line yet """
        change = {'parm_dcd_source': 'gpio', 'parm_dcd_gpio_pin': 26}
        self.assertEqual(self.verdict(change), na.REMOTE_SYSTEM_TEXT)
        self.assertEqual(self.verdict(change, switch=True), '')
        for alone in ({'parm_dcd_source': 'gpio'}, {'parm_dcd_gpio_pin': 26}):
            with self.subTest(alone=alone):
                self.assertEqual(self.verdict(alone), '')

    def stepped(self, stored_change, change):
        stored = {1: getNew_port_cfg()}
        stored[1].update(stored_change)
        new = copy.deepcopy(stored)
        new[1].update(change)
        return self._run({}, new, False, stored)

    def test_the_step_that_completes_the_input_needs_the_switch(self):
        """ set in two steps from the net: the second step is refused, and so is moving a running input """
        for stored, change in (({'parm_dcd_gpio_pin': 26}, {'parm_dcd_source': 'gpio'}),
                               ({'parm_dcd_source': 'gpio'}, {'parm_dcd_gpio_pin': 26}),
                               ({'parm_dcd_source': 'gpio', 'parm_dcd_gpio_pin': 26}, {'parm_dcd_gpio_pin': 27})):
            with self.subTest(stored=stored, change=change):
                self.assertEqual(self.stepped(stored, change), na.REMOTE_SYSTEM_TEXT)

    def test_other_dcd_values_are_not_hardware(self):
        """ counter-check: the timing values touch no pin """
        for change in ({'parm_dcd_gpio_hold_ms': 200}, {'parm_dcd_gpio_debounce_ms': 40}):
            with self.subTest(change=change):
                self.assertEqual(self.verdict(change), '')


if __name__ == '__main__':
    unittest.main()
