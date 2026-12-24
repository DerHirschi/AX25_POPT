import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
R56 (KOORDINATION>CONFIG-76): settings pages without direct core access - what they read and send goes over the
facade (gui/settings/core_link.py). The core's own handlers run on fake parts (gui_fake_client.CoreRowsClient);
each case has its counter-check without a client. No Tk. Inventions only (MD<n>xxx).
"""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import schedule.beacon_ui_port  # noqa: F401  (registers beacon.reinit)
from gui.settings import core_link
from gui_fake_client import CoreRowsClient


def ports_manager(*port_ids, virtual=()):
    return SimpleNamespace(ax25_ports={pid: SimpleNamespace(port_id=pid, is_virtual_port=pid in virtual)
                                       for pid in port_ids})


class CoreLinkTest(unittest.TestCase):
    def test_owner_is_the_window_with_a_client_else_its_main_window(self):
        client = CoreRowsClient(dict)
        main = SimpleNamespace(ui_client=client)
        settings_win = SimpleNamespace(get_root_gui=lambda: main)
        self.assertIs(core_link.owner_of(settings_win), main)
        self.assertIs(core_link.owner_of(main), main)
        self.assertTrue(core_link.connected(settings_win))
        self.assertFalse(core_link.connected(SimpleNamespace()))           # counter-check
        self.assertFalse(core_link.connected(None))

    def test_without_client_nothing_is_sent(self):
        win = SimpleNamespace()
        self.assertEqual(core_link.call(win, 'beacon.reinit'), 0)
        self.assertEqual(core_link.call_then(win, 'beacon.reinit', lambda ok, error: None), 0)
        self.assertIsNone(core_link.query(win, 'ports'))
        self.assertIsNone(core_link.snapshot(None, 'ports'))


class BeaconTest(unittest.TestCase):
    def _page(self, client):
        from gui.settings.guiBeaconSettings import BeaconSettings
        page = SimpleNamespace(is_remote=False, _main_win=SimpleNamespace(ui_client=client) if client else None,
                               _src=None, _tasks=[])
        return BeaconSettings, page

    def test_port_choice_from_the_ports_snapshot(self):
        client = CoreRowsClient(dict, port_manager=ports_manager(0, 1, 3, virtual=(1,)))
        cls, page = self._page(client)
        self.assertEqual(cls.port_options(page), [0, 3])                    # Telnet & Co. have no radio
        self.assertIn(('ports', {}), client.queries)

    def test_port_choice_without_core_from_the_config(self):
        cls, page = self._page(None)
        cfgs = {0: {'parm_PortTyp': 'KISSSER'}, 1: {'parm_PortTyp': 'TELNET'}, 2: {'parm_PortTyp': 'AXIP'}}
        with patch('gui.settings.guiBeaconSettings.POPT_CFG') as cfg:
            cfg.get_port_CFGs.return_value = cfgs
            self.assertEqual(cls.port_options(page), [0, 2])

    def test_reinit_over_the_facade(self):
        seen = []
        client = CoreRowsClient(dict, run_commands=True, reinit_beacon_task=lambda: seen.append(1))
        cls, page = self._page(client)
        cls._re_init_beacons(page)
        self.assertEqual(client.calls, [('beacon.reinit', {})])
        self.assertEqual(seen, [1])
        cls, page = self._page(None)                                        # counter-check: no client
        cls._re_init_beacons(page)
        self.assertEqual(seen, [1])


class GeneralTest(unittest.TestCase):
    def test_autosave_over_the_facade(self):
        from gui.settings.guiGeneralSettings import GeneralSettings
        seen = []
        client = CoreRowsClient(dict, run_commands=True, api=SimpleNamespace(set_autosave_param=lambda: seen.append(1)))
        GeneralSettings._apply_autosave(SimpleNamespace(_root_win=SimpleNamespace(ui_client=client)))
        self.assertEqual(client.calls, [('core.autosave_reinit', {})])
        self.assertEqual(seen, [1])
        GeneralSettings._apply_autosave(SimpleNamespace(_root_win=SimpleNamespace()))       # counter-check
        self.assertEqual(seen, [1])


if __name__ == '__main__':
    unittest.main()
