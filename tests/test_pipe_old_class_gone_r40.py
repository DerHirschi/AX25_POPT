"""
SECURITY Härte R40 MUSS-3: the old AX25Pipe (no S9 limits: RX file without rx_max, TX file read whole, _tx_data
without a bound, connect() without timeout in the GUI thread) was live through the pipe tool window
(port.add_pipe). The window uses the PipeManager now (DEV-GUI); the class and the port's way in are gone and stay
gone (that the window no longer calls it: DEV-GUI's test_gui_pipe_tool_manager). What is left of the module:
the loopback check and the warning core/pipe's tcp server uses.
"""
import inspect
import unittest

import cli  # noqa: F401  (import order)
from ax25.ax25_ports.ax25Port import AX25Port
from ax25.ax25_util import ax25UI_Pipe


class TestOldPipeGone(unittest.TestCase):
    def test_class_gone_helpers_left(self):
        self.assertFalse(hasattr(ax25UI_Pipe, 'AX25Pipe'))
        self.assertTrue(callable(ax25UI_Pipe.is_loopback))
        self.assertTrue(callable(ax25UI_Pipe.warn_pipe_server_not_loopback))

    def test_port_has_no_way_in(self):
        for name in ('add_pipe', '_close_same_pipes', '_rx_pipe_handler', '_tx_pipe_buf'):
            self.assertFalse(hasattr(AX25Port, name), name)
        src = inspect.getsource(AX25Port)
        self.assertNotIn('AX25Pipe(', src)


if __name__ == '__main__':
    unittest.main()
