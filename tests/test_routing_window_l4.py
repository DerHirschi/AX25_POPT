import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""RoutingWindow.l4_connect (gui/routing/routing_window.py): the channel switch after a successful L4 connect
must not fail silently (Fehlerjagd r42). Runs without Tk: a stand-in window, submit() calls at once."""
import unittest
from types import SimpleNamespace
from unittest import mock

from gui.routing import routing_window as rw


class FakeWin:
    def __init__(self, switch):
        self._engine = SimpleNamespace(l4_connect=lambda own, dest: (SimpleNamespace(ch_index=3), 'connected'))
        self._gui_root = SimpleNamespace(switch_channel=switch)
        self._window = None
        self.status = []

    def submit(self, fnc, *args, on_done=None, **kwargs):
        on_done(fnc(*args, **kwargs), None)

    def command(self, name, on_done=None, own_call='', dest=''):
        """ routing.l4_connect over the S2 facade (NETROM-121): [channel, text] """
        session, msg = self._engine.l4_connect(own_call, dest)
        on_done([session.ch_index, msg], None)

    def set_status(self, text, tag=''):
        self.status.append((text, tag))


class TestL4Connect(unittest.TestCase):
    def test_switch_failure_is_logged(self):
        win = FakeWin(mock.Mock(side_effect=RuntimeError('no such channel')))
        with mock.patch.object(rw.logger, 'warning') as warn:
            rw.RoutingWindow.l4_connect(win, 'MD1XYZ', 'MD2NOD')
        self.assertEqual(win.status, [('connected', 'up')])
        self.assertEqual(warn.call_count, 1)
        self.assertIn('MD2NOD', warn.call_args[0][0])
        self.assertIn('no such channel', warn.call_args[0][0])

    def test_switch_ok_logs_nothing(self):
        switch = mock.Mock()
        win = FakeWin(switch)
        with mock.patch.object(rw.logger, 'warning') as warn:
            rw.RoutingWindow.l4_connect(win, 'MD1XYZ', 'MD2NOD')
        switch.assert_called_once_with(3)
        warn.assert_not_called()


if __name__ == '__main__':
    unittest.main()
