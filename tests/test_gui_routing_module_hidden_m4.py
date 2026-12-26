import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""N131 M4 (smoke case 'Profil term', point 4): open_RoutingTab_win with 'node' hidden gives the module hint and
no routing window, like the windows of open_window; a window open already is only lifted."""
import unittest
from types import SimpleNamespace as NS
from unittest import mock


class TestRoutingHidden(unittest.TestCase):
    def setUp(self):
        from gui.guiMain import guiMain_ToplevelManager as tmm
        self.tmm = tmm
        self.asked = []

    def manager(self, hidden, win=None):
        def module_hidden(key, kind='window'):
            self.asked.append((key, kind))
            return hidden
        return NS(routingTab_win=win, module_hidden=module_hidden, _gui_root=NS())

    def test_hidden_no_window(self):
        with mock.patch.object(self.tmm, 'RoutingWindow') as made:
            self.tmm.ToplevelManager.open_RoutingTab_win(self.manager(True))
        made.assert_not_called()
        self.assertEqual(self.asked, [('routing', 'menu')])

    def test_shown_opens(self):
        with mock.patch.object(self.tmm, 'RoutingWindow') as made:
            self.tmm.ToplevelManager.open_RoutingTab_win(self.manager(False))
        made.assert_called_once()

    def test_open_already_is_lifted(self):
        lifted = []
        win = NS(lift=lambda: lifted.append(1))
        with mock.patch.object(self.tmm, 'RoutingWindow') as made:
            self.tmm.ToplevelManager.open_RoutingTab_win(self.manager(True, win))
        made.assert_not_called()
        self.assertEqual(lifted, [1])


if __name__ == '__main__':
    unittest.main()
