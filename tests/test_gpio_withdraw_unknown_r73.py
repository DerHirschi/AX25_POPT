"""
R73 GUI-Audit L3: withdraw_unknown, the counterpart of remote_gpio.confirm_unknown - the settings page takes
the sysop's "release anyway" back (remote_set off, or its own button). Pure functions, no pin is touched.
"""
import unittest

from poptGPIO import remote_gpio as rg


class WithdrawUnknown(unittest.TestCase):
    def test_round_trip(self):
        old = {'remote_set': True, 'name': 'Relais'}
        conf = rg.confirm_unknown(old)
        self.assertEqual(conf['taken_despite'], ['unknown'])
        back = rg.withdraw_unknown(conf)
        self.assertEqual(back, old)                      # no entry left: the key goes too
        self.assertEqual(conf['taken_despite'], ['unknown'])     # the old entry is not changed

    def test_other_entries_stay(self):
        conf = {'taken_despite': ['alt', 'unknown', 'onewire']}
        self.assertEqual(rg.withdraw_unknown(conf)['taken_despite'], ['alt', 'onewire'])

    def test_odd_entries(self):
        self.assertEqual(rg.withdraw_unknown(None), {})
        self.assertEqual(rg.withdraw_unknown({'taken_despite': 'unknown'}), {})
        self.assertEqual(rg.withdraw_unknown({'x': 1}), {'x': 1})

    def test_withdrawn_pin_needs_a_new_confirmation(self):
        """ after the withdrawal the pin is no longer released when its state cannot be read """
        conf = rg.withdraw_unknown(rg.confirm_unknown({}))
        self.assertNotIn('unknown', conf.get('taken_despite', []))
        self.assertIn('unknown', rg.confirm_unknown(conf)['taken_despite'])


if __name__ == '__main__':
    unittest.main()
