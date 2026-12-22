import cli  # noqa: F401  (import order: avoids circular imports)
"""
PRIO 52 (DEV-CLI/SKIZZE_STATIONSTEXTE_P52.md §3.3), DEV-Scheduler:
P52-3 rule action text_variant (local, no send brake): 'on' sets the state variant of an own station,
'off' ends it while it is still the rule's variant. P52-5: a 'File' beacon reads bake.<variant>.txt while a
state variant is active for its own call; without that file the normal one. Example calls MD<n>XXX.
"""
import os
import unittest
from datetime import datetime
from types import SimpleNamespace

from automation import rules as R
from automation.manager import AutomationManager
from automation.sensors import SensorStore
from cfg_tmpdir import TmpDataDirMixin
from cli import station_texts
from schedule.tasks import BeaconTask as bt


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class FakeGpio:
    cfg_generation = 1

    def __init__(self):
        self.val = {4: False}

    def get_gpio_conf(self):
        return {}

    def get_pin_val(self, pin):
        return self.val[pin]

    def set_pin_val(self, pin, value):
        self.val[pin] = bool(value)
        return True

    def get_pms_alarm(self):
        return False


def rule(actions, rid='dx'):
    return R.new_rule(rid, {'type': 'gpio_level', 'pin': 4}, actions)


class TextVariantActionTest(unittest.TestCase):
    def setUp(self):
        for call in ('MD1XXX', 'MD2XXX'):
            station_texts.set_active_variant(call, '')
        self.addCleanup(lambda: [station_texts.set_active_variant(c, '') for c in ('MD1XXX', 'MD2XXX')])

    def make(self, rules):
        self.clock = Clock()
        self.gpio = FakeGpio()
        self.mgr = AutomationManager(get_gpio=lambda: self.gpio, get_port_handler=lambda: SimpleNamespace(),
                                     store=SensorStore(clock=self.clock), clock=self.clock,
                                     now=lambda: datetime(2027, 3, 1, 12, 0))
        self.mgr.set_user_rules(rules)
        self.step()

    def step(self, n=1):
        for _ in range(n):
            self.clock.t += 0.5
            self.mgr.tick()

    def test_validation(self):
        ok = rule([{'type': 'text_variant', 'call': 'MD1XXX', 'variant': 'dx'}])
        self.assertEqual(R.validate_rule(ok)[0], [])
        self.assertFalse(R.is_radio_rule(ok))                     # local: no send brake
        for act in ({'type': 'text_variant', 'variant': 'dx'},
                    {'type': 'text_variant', 'call': 'MD1XXX', 'variant': '../x'},
                    {'type': 'text_variant', 'call': 'MD1XXX', 'variant': 'DX!'},
                    {'type': 'text_variant', 'call': 'MD1XXX', 'variant': 'x' * 17},
                    {'type': 'text_variant', 'call': 'MD1XXX', 'variant': ''}):
            self.assertTrue(R.validate_rule(rule([act]))[0], act)

    def test_on_and_off(self):
        self.make([rule([{'type': 'text_variant', 'call': 'md1xxx', 'variant': 'dx'}])])
        self.assertEqual(station_texts.get_active_variant('MD1XXX'), '')
        self.gpio.val[4] = True
        self.step()
        self.assertEqual(station_texts.get_active_variant('MD1XXX'), 'dx')
        self.assertEqual(station_texts.get_active_variant('MD2XXX'), '')
        self.gpio.val[4] = False
        self.step()
        self.assertEqual(station_texts.get_active_variant('MD1XXX'), '')

    def test_off_leaves_a_later_choice(self):
        """ TEXT VAR (or another rule) set another variant meanwhile: the rule's 'off' does not end it """
        self.make([rule([{'type': 'text_variant', 'call': 'MD1XXX', 'variant': 'dx'}])])
        self.gpio.val[4] = True
        self.step()
        station_texts.set_active_variant('MD1XXX', 'nacht')
        self.gpio.val[4] = False
        self.step()
        self.assertEqual(station_texts.get_active_variant('MD1XXX'), 'nacht')


class BeaconVariantTest(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        bt._warned.clear()
        os.makedirs(os.path.join('data', 'beacon'), exist_ok=True)
        for name, text in (('bake.txt', 'normal'), ('bake.dx.txt', 'kurz'), ('info', 'info normal')):
            with open(os.path.join('data', 'beacon', name), 'w') as fh:
                fh.write(text)
        station_texts.set_active_variant('MD1XXX', '')
        self.addCleanup(station_texts.set_active_variant, 'MD1XXX', '')

    def text(self, name, call='MD1XXX', typ='File'):
        task = bt.BeaconTask(SimpleNamespace(), {'typ': typ, 'text_filename': name, 'own_call': call, 'text': 'T'})
        (task._set_text_fm_file if typ == 'File' else task._set_text)()
        return task._text

    def test_variant_filename(self):
        self.assertEqual(bt.variant_filename('bake.txt', 'dx'), 'bake.dx.txt')
        self.assertEqual(bt.variant_filename('info', 'dx'), 'info.dx')
        self.assertEqual(bt.variant_filename(os.path.join('sub', 'b.txt'), 'dx'), os.path.join('sub', 'b.dx.txt'))
        self.assertEqual(bt.variant_filename('', 'dx'), '')

    def test_follows_state_variant(self):
        self.assertEqual(self.text('bake.txt'), 'normal')
        station_texts.set_active_variant('MD1XXX', 'dx')
        self.assertEqual(self.text('bake.txt'), 'kurz')
        self.assertEqual(self.text('bake.txt', call='MD2XXX'), 'normal')     # other station
        self.assertEqual(self.text('info'), 'info normal')                    # info.dx missing: normal one
        self.assertEqual(self.text('', typ='Text'), 'T')                      # only File beacons
        station_texts.set_active_variant('MD1XXX', '')
        self.assertEqual(self.text('bake.txt'), 'normal')

    def test_variant_file_cannot_lead_out(self):
        with open(os.path.join('data', 'geheim.dx.txt'), 'w') as fh:
            fh.write('nein')
        with open(os.path.join('data', 'geheim.txt'), 'w') as fh:
            fh.write('alt')
        station_texts.set_active_variant('MD1XXX', 'dx')
        self.assertNotEqual(self.text('../geheim.txt'), 'nein')
        self.assertEqual(self.text('../geheim.txt'), '')


if __name__ == '__main__':
    unittest.main()
