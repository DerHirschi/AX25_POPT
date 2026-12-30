import cli  # noqa: F401  (import order: avoids circular imports)
"""Gap audit r53 (KOORDINATION>GUI-2-66 point 3): security.own_call_guard startup_grace_s / echo_window_s /
count_window_s / foreign_ssid / shared_ports in the Rules tab, sub tab System, beside the other own call fields.
Loaded, stored by Save (and read by the core's normalize_guard_cfg as stored), limits from GUARD_RANGES and the
port numbers, a bad value stores nothing, texts in 11 languages. Fit: test_gui_security_rules_fit."""
import os
import unittest
from unittest.mock import patch

from cfg.string_tab import STR_TABLE
from core.security.own_calls import GUARD_RANGES, normalize_guard_cfg
from gui.security.tab_rules import OC_TIMES, parse_ports
from test_gui_security_owncall_fields import TestOwnCallFields
from tests.display_ok import display_ok

KEYS = ('sec_cfg_oc_startup', 'sec_cfg_oc_startup_tip', 'sec_cfg_oc_echo', 'sec_cfg_oc_echo_tip', 'sec_cfg_oc_count',
        'sec_cfg_oc_count_tip', 'sec_cfg_oc_foreign_ssid', 'sec_cfg_oc_foreign_ssid_tip', 'sec_cfg_oc_shared',
        'sec_cfg_oc_shared_tip', 'sec_err_oc_range', 'sec_err_oc_ports')


class TkFreeTest(unittest.TestCase):
    def test_parse_ports(self):
        self.assertEqual(parse_ports('1, 3;3 0'), [1, 3, 0])
        self.assertEqual(parse_ports(''), [])
        for bad in ('10', '-1', 'x', '1.5'):
            self.assertIsNone(parse_ports(bad), bad)

    def test_texts_all_languages(self):
        for key in KEYS:
            texts = STR_TABLE[key]
            self.assertEqual(len(texts), 11, key)
            self.assertTrue(all(texts), key)
            self.assertEqual(len({t.count('{}') for t in texts}), 1, key)


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestGuardFields(TestOwnCallFields):
    def _collect(self, tab):
        with patch.object(tab, '_wl_store', return_value=True), patch.object(tab, '_px_store', return_value=True):
            return tab._collect()

    def test_new_fields_loaded(self):
        tab, _win = self.build({'startup_grace_s': 30, 'echo_window_s': 20, 'count_window_s': 3600,
                                'foreign_ssid': True, 'shared_ports': [2, 5]})
        self.assertEqual([tab._oc_times[k].get() for k, _l in OC_TIMES], ['30', '20', '3600'])
        self.assertTrue(tab._oc_foreign.get())
        self.assertEqual(tab._oc_shared.get(), '2, 5')

    def test_factory_values(self):
        tab, _win = self.build({})
        self.assertEqual([tab._oc_times[k].get() for k, _l in OC_TIMES], ['120', '60', '600'])
        self.assertEqual((tab._oc_foreign.get(), tab._oc_shared.get()), (False, ''))

    def test_round_trip_to_the_core(self):
        tab, _win = self.build({'measure': True})
        for (key, _label), value in zip(OC_TIMES, ('0', '600', '86400')):
            tab._oc_times[key].set(value)
        tab._oc_foreign.set(True)
        tab._oc_shared.set('3,1')
        self.assertTrue(self._collect(tab))
        guard = tab._edit['own_call_guard']
        read = normalize_guard_cfg(guard)                       # what the guard uses
        self.assertEqual((read['startup_grace_s'], read['echo_window_s'], read['count_window_s'],
                          read['foreign_ssid'], read['shared_ports']), (0, 600, 86400, True, [3, 1]))
        self.assertEqual(read, normalize_guard_cfg(read))       # stored as the core keeps it
        self.assertTrue(read['measure'])

    def test_limits_refused(self):
        for key, _label in OC_TIMES:
            low, high = GUARD_RANGES[key]
            for bad in (str(low - 1), str(high + 1), 'x', ''):
                tab, win = self.build({'measure': True})
                tab._oc_times[key].set(bad)
                self.assertFalse(self._collect(tab), (key, bad))
                self.assertEqual(tab._edit['own_call_guard'], {'measure': True})
                self.assertEqual(win.set_status.call_args[0][1], 'login')
        tab, win = self.build({'measure': True})
        tab._oc_shared.set('1, 12')
        self.assertFalse(self._collect(tab))
        self.assertIn('9', win.set_status.call_args[0][0])


del TestOwnCallFields

if __name__ == '__main__':
    unittest.main()
