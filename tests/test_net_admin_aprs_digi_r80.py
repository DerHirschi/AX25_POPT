"""
APRS>CORE-16 (DEV-APRS, R80 setter inventory): aprs_digi from a network admin - over aprs.settings_save and
cfg.set - with which the digipeater may send more (switched on, a port more, a shorter dupe time or the dupe
check off, more hops, trace on, any fill-in change, an unknown key) asks the step-up 'switch' and gets the notice
with the keys. Narrower is free. Not locked (a remote admin may do all). Local: unchanged. Nothing is written.
"""
import cli  # noqa: F401  (import order)
import copy
import unittest
from types import SimpleNamespace
from unittest import mock

import core.ui_port  # noqa: F401  (registers everything)
from cfg.default_config import getNew_APRS_DIGI_cfg
from core.ui_port import net_admin as na
from core.ui_port.commands import COMMANDS

REC = SimpleNamespace(account='MD5ADM')


def setUpModule():
    from core.ui_port import areas
    areas.load()


def stored_digi():
    return dict(getNew_APRS_DIGI_cfg(), digi_active=False, digi_trace_active=False, digi_trace_all=False,
                digi_ports=[1], digi_dup_time=30, digi_max_hops=2)


class Widened(unittest.TestCase):
    def test_wider(self):
        cases = (
            ('switched on', dict(digi_active=True), 'digi_active'),
            ('a port more', dict(digi_ports=[1, 2]), 'digi_ports'),
            ('a port swapped', dict(digi_ports=[2]), 'digi_ports'),
            ('shorter dupe time', dict(digi_dup_time=10), 'digi_dup_time'),
            ('dupe check off', dict(digi_dup_time=0), 'digi_dup_time'),
            ('more hops', dict(digi_max_hops=4), 'digi_max_hops'),
            ('trace on', dict(digi_trace_active=True), 'digi_trace_active'),
            ('trace all on', dict(digi_trace_all=True), 'digi_trace_all'),
            ('fill-in off', dict(digi_fillin=False), 'digi_fillin'),
            ('unknown key', dict(digi_new_thing=1), 'digi_new_thing'),
        )
        for what, change, key in cases:
            with self.subTest(what):
                self.assertEqual(na.aprs_digi_widened(stored_digi(), dict(stored_digi(), **change)), [key])

    def test_narrower_is_free(self):
        old = dict(stored_digi(), digi_active=True, digi_trace_active=True, digi_trace_all=True,
                   digi_ports=[1, 2], digi_max_hops=4)
        cases = (
            ('off', dict(digi_active=False)), ('a port less', dict(digi_ports=[1])), ('no port', dict(digi_ports=[])),
            ('longer dupe time', dict(digi_dup_time=60)), ('fewer hops', dict(digi_max_hops=1)),
            ('trace off', dict(digi_trace_active=False, digi_trace_all=False)), ('same', {}),
        )
        for what, change in cases:
            with self.subTest(what):
                self.assertEqual(na.aprs_digi_widened(old, dict(old, **change)), [])

    def test_clamped_values_compared(self):
        old = stored_digi()
        self.assertEqual(na.aprs_digi_widened(dict(old, digi_max_hops=7), dict(old, digi_max_hops=99)), [])
        self.assertEqual(na.aprs_digi_widened(dict(old, digi_dup_time=600), dict(old, digi_dup_time=9999)), [])
        self.assertEqual(na.aprs_digi_widened(dict(old, digi_dup_time=0), dict(old, digi_dup_time=5)), [])
        self.assertEqual(na.aprs_digi_widened(dict(old, digi_max_hops=2), dict(old, digi_max_hops='x')), [])

    def test_left_out_keys_are_defaults(self):
        """ the digi reads a missing key with its default (aprs.settings_save replaces the area as a whole) """
        full = dict(getNew_APRS_DIGI_cfg(), digi_max_hops=2)
        self.assertEqual(na.aprs_digi_widened(full, {'digi_active': True}), [])
        self.assertEqual(na.aprs_digi_widened({}, full), [])
        off = dict(full, digi_active=False, digi_fillin=False)
        self.assertEqual(na.aprs_digi_widened(off, {}), ['digi_active', 'digi_fillin'])   # missing = default on

    def test_truthy_values_as_the_digi_takes_them(self):
        old = stored_digi()
        self.assertEqual(na.aprs_digi_widened(old, dict(old, digi_active='yes')), ['digi_active'])
        self.assertEqual(na.aprs_digi_widened(old, dict(old, digi_active=1)), ['digi_active'])
        self.assertEqual(na.aprs_digi_widened(dict(old, digi_active=1), dict(old, digi_active=True)), [])

    def test_cfg_hits(self):
        self.assertEqual(na.cfg_hits('aprs_digi', stored_digi(), dict(stored_digi(), digi_active=True)),
                         ([], ['digi_active']))


class Commands(unittest.TestCase):
    def setUp(self):
        stored = {'aprs_digi': stored_digi(), 'aprs_ais': {}, 'aprs_igate': {}, 'aprs_srv': {}}
        p = mock.patch.object(na, '_stored', lambda area: copy.deepcopy(stored.get(area, {})))
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(na, 'remote_system_on', return_value=False)
        p.start()
        self.addCleanup(p.stop)

    def verdict(self, name, args, origin='net'):
        entry = COMMANDS[name]
        return (na.refusal(entry, origin, 'admin', args, REC), na.step_up_need(entry, args, REC),
                na.plan_notice(entry, args, REC))

    def both(self, digi):
        return (('aprs.settings_save', {'ais': {}, 'areas': {'aprs_digi': digi}}),
                ('cfg.set', {'area': 'aprs_digi', 'value': digi, 'base_version': 1}))

    def test_wider_asks_step_up_and_notice(self):
        for name, args in self.both(dict(stored_digi(), digi_active=True, digi_max_hops=5)):
            if name not in COMMANDS:
                continue
            with self.subTest(name):
                why, need, plan = self.verdict(name, args)
                self.assertEqual(why, '')                       # not locked: step-up instead
                self.assertEqual(need, 'switch')
                self.assertIsNotNone(plan)
                self.assertIn('aprs_digi.digi_active', plan[1])
                self.assertIn('aprs_digi.digi_max_hops', plan[1])

    def test_narrower_needs_nothing(self):
        for name, args in self.both(dict(stored_digi(), digi_ports=[], digi_dup_time=60)):
            with self.subTest(name):
                why, need, _plan = self.verdict(name, args)
                self.assertEqual((why, need), ('', ''))

    def test_local_unchanged(self):
        for name, args in self.both(dict(stored_digi(), digi_active=True)):
            with self.subTest(name):
                self.assertEqual(self.verdict(name, args, origin='local')[0], '')


if __name__ == '__main__':
    unittest.main()
