import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
S1 U5 (CORE>CLI-7): the CLI never calls the GUI; a channel change is published on core/ui_port.
"""
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock

from cli_fake import make_cli
from core.ui_port.events import UiEvents


class TestCliUiPort(unittest.TestCase):
    def test_channel_change_is_an_event(self):
        c, _ = make_cli('NODE')
        events = MagicMock()
        gui = MagicMock()
        c._port_handler = SimpleNamespace(ui_events=events, get_gui=lambda: gui)
        c._gui_channel_status_change()
        events.publish.assert_called_once_with('channel_changed', what='channel')
        self.assertEqual(gui.mock_calls, [])

    def test_without_ui_events_nothing_happens(self):
        c, _ = make_cli('NODE')
        for handler in (SimpleNamespace(), SimpleNamespace(ui_events=None)):
            c._port_handler = handler
            c._gui_channel_status_change()          # no error, no GUI

    def test_real_bus_takes_it(self):
        c, _ = make_cli('NODE')
        bus = UiEvents()
        c._port_handler = SimpleNamespace(ui_events=bus)
        c._gui_channel_status_change()
        self.assertEqual(bus.published, 1)

    def test_no_gui_property_left(self):
        c, _ = make_cli('NODE')
        self.assertFalse(hasattr(type(c), '_gui'))


if __name__ == '__main__':
    unittest.main()
