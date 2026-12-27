import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""KOORDINATION>CORE-147 (SECURITY>CORE-92/-93, R71): gpio_cfg and 1wire_cfg from the net only with gui.remote_system.

net_admin knew neither area: a network admin could turn pins around, set start values (PTT, relays) and open
the remote GPIO (remote_read / remote_set, remote_max_s 0) with cfg.set. Now net_admin.gpio_device_hits and
onewire_device_hits find every change that opens something; closing ones stay free (a pin or sensor removed,
a remote switch off, remote_max_s lowered, taken_despite grown). Values invented; nothing is written to data/.
"""
import copy
import unittest

from core.ui_port import net_admin
from core.ui_port.commands import CommandRefused
from test_ui_port_net_admin_r69 import Base

PIN = {'pin': 17, 'pin_dir_in': False, 'polarity_high': 1, 'value': False, 'task_name': '', 'task_timer': 1,
       'blink': 1, 'hold_timer': 0, 'remote_read': True, 'remote_set': True, 'remote_max_s': 30,
       'taken_despite': ['bus']}
STORED = {'gpio_cfg': {'pin_17': PIN, 'pin_27': dict(PIN, pin=27, remote_set=False, taken_despite=[])},
          '1wire_cfg': {'loop_timer': 60, 'sensor_cfg': {'$1wire-1': {'device_path': '28-000001', 'StringVar': ''}}}}


class TestGpioRule(unittest.TestCase):
    """ the rule itself: which change opens something """
    def hits(self, change, area='gpio_cfg'):
        new = copy.deepcopy(STORED[area])
        change(new)
        rule = net_admin.DEVICE_RULES[area]
        return rule(copy.deepcopy(STORED[area]), new)

    def test_opening(self):
        for change, want in (
                (lambda v: v['pin_17'].update(pin_dir_in=True), ['pin_17.pin_dir_in']),
                (lambda v: v['pin_17'].update(value=True), ['pin_17.value']),
                (lambda v: v['pin_27'].update(remote_set=True), ['pin_27.remote_set']),
                (lambda v: v['pin_27'].update(remote_set='yes'), ['pin_27.remote_set']),
                (lambda v: v['pin_17'].update(remote_max_s=0), ['pin_17.remote_max_s']),     # 0 = no limit
                (lambda v: v['pin_17'].update(remote_max_s=60), ['pin_17.remote_max_s']),
                (lambda v: v['pin_17'].update(remote_max_s=True), ['pin_17.remote_max_s']),
                (lambda v: v['pin_17'].update(taken_despite=[]), ['pin_17.taken_despite']),
                (lambda v: v['pin_17'].update(taken_despite='bus'), ['pin_17.taken_despite']),
                (lambda v: v['pin_17'].pop('taken_despite'), ['pin_17.taken_despite']),
                (lambda v: v['pin_27'].update(taken_despite=['unknown']), ['pin_27.taken_despite']),     # CORE-95
                (lambda v: v['pin_17'].update(taken_despite=['bus', 'other']), ['pin_17.taken_despite']),
                (lambda v: v['pin_17'].update(taken_despite=['alt']), ['pin_17.taken_despite']),
                (lambda v: v.update(pin_22=dict(PIN, pin=22, taken_despite=['unknown'])), None),
                (lambda v: v['pin_17'].pop('hold_timer'), ['pin_17.hold_timer']),
                (lambda v: v.update(pin_22=dict(PIN, pin=22)), None),
                (lambda v: v.update(pin_22='x'), ['pin_22'])):
            with self.subTest(want):
                got = self.hits(change)
                self.assertTrue(got)
                if want is not None:
                    self.assertEqual(got, want)
        self.assertEqual(net_admin.gpio_device_hits({}, ['pin_17']), ['gpio_cfg'])     # unknown shape: opens
        opens = net_admin._gpio_field_opens
        self.assertTrue(opens('taken_despite', None, ['unknown']))     # a first list: 'unknown' opens
        self.assertTrue(opens('taken_despite', 'bus', ['bus']))        # no list before
        self.assertTrue(opens('taken_despite', 5, ['bus']))
        self.assertFalse(opens('taken_despite', None, ['bus']))
        self.assertFalse(opens('taken_despite', ['unknown'], []))

    def test_closing_is_free(self):
        for change in (lambda v: v.pop('pin_17'),
                       lambda v: v['pin_17'].update(remote_set=False, remote_read=False),
                       lambda v: v['pin_17'].pop('remote_set'),
                       lambda v: v['pin_17'].update(remote_max_s=10),
                       lambda v: v['pin_17'].update(taken_despite=['bus', 'alt']),
                       lambda v: v['pin_27'].update(taken_despite=['busy']),
                       lambda v: v['pin_17'].update(taken_despite=['bus', 'bus']),
                       lambda v: None):
            with self.subTest(change):
                self.assertEqual(self.hits(change), [])

    def test_onewire(self):
        self.assertEqual(self.hits(lambda v: v.update(loop_timer=5), '1wire_cfg'), ['loop_timer'])
        self.assertEqual(self.hits(lambda v: v['sensor_cfg'].update({'$1wire-2': {'device_path': '28-2'}}),
                                   '1wire_cfg'), ['sensor_cfg.$1wire-2.device_path'])
        self.assertEqual(self.hits(lambda v: v['sensor_cfg'].clear(), '1wire_cfg'), [])
        self.assertEqual(self.hits(lambda v: None, '1wire_cfg'), [])
        self.assertEqual(net_admin.onewire_device_hits({}, None), ['1wire_cfg'])


# R72 (KOORDINATION>CORE-147 B): what opens the remote GPIO is only for the core's computer - a stricter answer
OPENS = "remote system|only at the core's computer"


class TestGpioFromTheNet(Base):
    """ the real way: NetSession -> commands.dispatch -> net_admin refusal """
    def setUp(self):
        super().setUp()
        self.stored = copy.deepcopy(STORED)
        from unittest import mock
        p = mock.patch.object(net_admin, '_stored', lambda area: copy.deepcopy(self.stored.get(area, {})))
        p.start()
        self.addCleanup(p.stop)
        self.set = self.cmd('cfg.set', args={'area': str, 'value': dict})
        self.many = self.cmd('cfg.set_many', args={'items': list})

    def value(self, area, change):
        new = copy.deepcopy(self.stored[area])
        change(new)
        return new

    def test_opening_needs_the_switch(self):
        on = self.value('gpio_cfg', lambda v: v['pin_27'].update(remote_set=True))
        # an unreleased pin (a released one's line is core_only, SECURITY>KOORDINATION-540 SOLL 3)
        direction = self.value('gpio_cfg', lambda v: v.update(pin_22={'pin': 22, 'pin_dir_in': True}))
        sensor = self.value('1wire_cfg', lambda v: v.update(loop_timer=1))
        for area, value in (('gpio_cfg', on), ('gpio_cfg', direction), ('1wire_cfg', sensor)):
            with self.subTest(area), self.assertRaisesRegex(CommandRefused, OPENS):
                self.adm.call(self.set, area=area, value=value)
        with self.assertRaisesRegex(CommandRefused, OPENS):
            self.adm.call(self.many, items=[{'area': 'gpio_cfg', 'value': on}])
        self.run_jobs()
        self.assertEqual(self.ran, [])
        self.loc.call(self.set, area='gpio_cfg', value=on)                  # at the core itself
        self.run_jobs()
        self.system(True)
        self.adm.call(self.set, area='gpio_cfg', value=direction)
        self.run_jobs()
        self.assertEqual(len(self.ran), 2)

    def test_unknown_mark(self):
        """ SECURITY>CORE-95: 'unknown' opens a pin for the remote GPIO; removing it closes """
        with self.assertRaisesRegex(CommandRefused, OPENS):
            self.adm.call(self.set, area='gpio_cfg',
                          value=self.value('gpio_cfg', lambda v: v['pin_27'].update(taken_despite=['unknown'])))
        self.stored['gpio_cfg']['pin_27']['taken_despite'] = ['unknown']
        with self.assertRaisesRegex(CommandRefused, "only at the core's computer"):     # R72: no change at all
            self.adm.call(self.set, area='gpio_cfg',
                          value=self.value('gpio_cfg', lambda v: v['pin_27'].update(taken_despite=['alt'])))
        self.assertFalse(net_admin.gpio_device_hits(           # the R71 rule alone: closing
            self.stored['gpio_cfg'], self.value('gpio_cfg', lambda v: v['pin_27'].update(taken_despite=['alt']))))

    def test_closing_goes_without_the_switch(self):
        off = self.value('gpio_cfg', lambda v: v['pin_17'].update(remote_set=False, remote_max_s=5))
        for area, value in (('gpio_cfg', off), ('gpio_cfg', self.value('gpio_cfg', lambda v: v.pop('pin_27'))),
                            ('1wire_cfg', self.value('1wire_cfg', lambda v: v['sensor_cfg'].clear()))):
            self.adm.call(self.set, area=area, value=value)
            self.run_jobs()
        self.assertEqual(len(self.ran), 3)


if __name__ == '__main__':
    unittest.main()
