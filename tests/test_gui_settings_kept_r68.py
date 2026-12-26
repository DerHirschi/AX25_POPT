import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 98 (200 ms bar, R68, WARTESTELLEN_R67 #3): gpio.state and onewire.available decide at every open of the
settings window whether its GPIO and 1-Wire tabs are there, netinv.running and settings.rx_echo are read at every
open of their page - 12 waits each in the smoke. Now kept per main window (core_link.KEPT): the first read
waits, later opens get the kept answer (renewed over query_async after MAX_AGE_S). After an own change the page
reads fresh: the GPIO tab's update button, the net inventory's state after its reload, the RX echo rules after
their apply. Real LocalClient and collector (tests/round_world); Tk-free. Counter-check: on the base every open
waited."""
import unittest
from unittest import mock

from gui.settings import core_link
from gui.settings.guiSettingsMain import SettingsMain
from log_assert import assert_no_logs
from round_world import RoundWorld


class TestSettingsKept(unittest.TestCase):
    def setUp(self):
        self.gpio = {'device': 'gpiod', 'levels': {17: 0}}
        self.netinv = False
        self.links = []
        self.world = RoundWorld(self, {'gpio.state': lambda core: dict(self.gpio),
                                       'onewire.available': lambda core: True,
                                       'netinv.running': lambda core: self.netinv,
                                       'settings.rx_echo': lambda core: {'ports': [], 'links': list(self.links)}})
        self.main = self.world.main

    def test_settings_opens_wait_once(self):
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            for _ in range(5):                                  # five opens of the settings window
                self.assertEqual(SettingsMain.gpio_state(self.main)['device'], 'gpiod')
                self.assertTrue(SettingsMain.onewire_available(self.main))
        self.assertEqual(sorted(self.world.waited), ['gpio.state', 'onewire.available'])

    def test_gpio_update_button_reads_now(self):
        from gui.settings.guiGPIO_Settings import GPIOSettings
        tab = GPIOSettings.__new__(GPIOSettings)
        tab._root_win_ref = mock.Mock(gpio_state=lambda fresh=False: SettingsMain.gpio_state(self.main, fresh))
        tab._state = SettingsMain.gpio_state(self.main)
        self.gpio['levels'] = {17: 1}
        self.assertEqual(SettingsMain.gpio_state(self.main)['levels'], {17: 0})     # kept
        tab._refresh_state()
        self.assertEqual(tab._state['levels'], {17: 1})
        self.assertEqual(self.world.waited, ['gpio.state'] * 2)

    def test_net_inventory_state_after_reload_fresh(self):
        from gui.settings.guiNetInventorySettings import NetInventorySettings
        page = NetInventorySettings.__new__(NetInventorySettings)
        page._root_win = self.main
        seen = []
        page._update_state = lambda: seen.append(page._running())
        with mock.patch.object(core_link, 'owner_of', lambda win: self.main):
            seen.append(page._running())
            page._running()                                     # kept
            self.netinv = True
            page._show_state()                                  # after netinv.reload
        self.assertEqual(seen, [False, True])
        self.assertEqual(self.world.waited, ['netinv.running'] * 2)

    def test_rx_echo_apply_then_fresh(self):
        from gui.settings.guiRxEchoSettings import RxEchoSettings
        page = RxEchoSettings.__new__(RxEchoSettings)
        page._settings_win = self.main
        core_link.query(self.main, 'settings.rx_echo')
        self.links = [[1, 2]]
        with mock.patch.object(core_link, 'call', return_value=7) as call:
            page._apply()
        call.assert_called_once_with(self.main, 'settings.rx_echo_apply')
        self.assertEqual(core_link.query(self.main, 'settings.rx_echo')['links'], [[1, 2]])
        self.assertEqual(self.world.waited, ['settings.rx_echo'] * 2)

    def test_kept_names(self):
        for name in ('gpio.state', 'onewire.available', 'netinv.running', 'settings.rx_echo'):
            self.assertIn(name, core_link.KEPT)
        self.assertNotIn('converse.state', core_link.KEPT)      # its page asks every 2 s over query_async


if __name__ == '__main__':
    unittest.main()
