import cli  # noqa: F401  (import order: avoids circular imports)
"""R74 L3 (GUI audit R72, DIREWOLF>GUI-2 answer to GUI-2>DIREWOLF-9): "release anyway" (taken_despite 'unknown') is
taken back on the settings page GPIO - before the GUI could only set it, and switching remote_set off and on again
let the old confirmation stand silently.
(a) saving with remote_set off drops 'unknown' (poptGPIO.remote_gpio.withdraw_unknown), other entries stay;
(b) "Take confirmation back" only at the core's computer and only while 'unknown' is stored.
The real page on the facade way of tests/test_gui_gpio_remote_frame_r72."""
import unittest

from test_gui_gpio_remote_frame_r72 import _FacadePage, pin_conf


class TestWithdrawUnknown(_FacadePage):
    def stored(self, name='pin_2'):
        from cfg.popt_config import POPT_CFG
        return POPT_CFG._config['gpio_cfg'][name]

    def test_a_remote_set_off_drops_unknown_keeps_the_rest(self):
        self.gpio['pin_2'] = pin_conf(2, remote_read=True, remote_set=True, taken_despite=['alt', 'unknown'])
        page, frame = self.page()
        self.client.deliver(self.gui)
        self.assertTrue(frame._vars['remote_set'].get())
        frame._vars['remote_set'].set(False)
        self.assertTrue(page.save_config(), page.error_lines())
        self.assertEqual(self.stored()['taken_despite'], ['alt'])
        self.assertIs(self.stored()['remote_read'], True)
        self.assertFalse(self.stored().get('remote_set'))

    def test_a_only_unknown_drops_the_key(self):
        self.gpio['pin_2'] = pin_conf(2, remote_read=True, remote_set=True, taken_despite=['unknown'])
        page, frame = self.page()
        self.client.deliver(self.gui)
        frame._vars['remote_set'].set(False)
        self.assertTrue(page.save_config(), page.error_lines())
        self.assertNotIn('taken_despite', self.stored())

    def test_a_kept_while_remote_set_stays_on(self):
        self.gpio['pin_2'] = pin_conf(2, remote_read=True, remote_set=True, taken_despite=['unknown'])
        page, frame = self.page()
        self.client.deliver(self.gui)
        frame._vars['remote_max_s'].set('120')
        self.assertTrue(page.save_config(), page.error_lines())
        self.assertEqual(self.stored()['taken_despite'], ['unknown'])

    def test_b_button_takes_it_back(self):
        self.gpio['pin_2'] = pin_conf(2, remote_read=True, remote_set=True, taken_despite=['unknown'])
        page, frame = self.page()
        self.client.deliver(self.gui)
        self.assertEqual(frame._withdraw_btn.winfo_manager(), 'grid')
        frame._withdraw_btn.invoke()
        self.assertFalse(frame._vars['remote_set'].get())
        self.assertIn(frame._get('rg_s_withdrawn'), frame._status.cget('text'))
        self.assertEqual(frame._withdraw_btn.winfo_manager(), '')
        self.assertTrue(frame.has_changes())
        self.assertTrue(page.save_config(), page.error_lines())
        self.assertNotIn('taken_despite', self.stored())
        self.assertEqual(frame._withdraw_btn.winfo_manager(), '')     # nothing stored to take back any more

    def test_b_only_while_unknown_is_stored(self):
        self.gpio['pin_2'] = pin_conf(2, taken_despite=['alt'])
        _page, frame = self.page()
        self.client.deliver(self.gui)
        self.assertEqual(frame._withdraw_btn.winfo_manager(), '')
        frame._withdraw_unknown()                                    # called anyway: nothing happens
        self.assertEqual(frame._withdrawn, set())

    def test_b_never_from_the_remote_gui(self):
        self.gpio['pin_2'] = pin_conf(2, remote_read=True, remote_set=True, taken_despite=['unknown'])
        _page, frame = self.page(remote=True)
        self.client.deliver(self.gui)
        self.assertEqual(frame._withdraw_btn.winfo_manager(), '')
        frame._withdraw_unknown()
        self.assertEqual(frame._withdrawn, set())
        self.assertTrue(frame._vars['remote_set'].get())

    def test_confirm_again_after_taking_back(self):
        from unittest.mock import patch
        self.gpio['pin_2'] = pin_conf(2, remote_read=True, remote_set=True, taken_despite=['unknown'])
        page, frame = self.page()
        self.client.deliver(self.gui)
        frame._withdraw_btn.invoke()
        with patch('gui.settings.gpio_remote_frame.messagebox.askyesno', return_value=True):
            frame._confirm_btn.invoke()
        self.assertEqual(frame._withdrawn, set())
        frame._vars['remote_set'].set(True)
        page.save_config()                                           # nothing new to write, or the same
        self.assertEqual(self.stored()['taken_despite'], ['unknown'])


if __name__ == '__main__':
    unittest.main()
