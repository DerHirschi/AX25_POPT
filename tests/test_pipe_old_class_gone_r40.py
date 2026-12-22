"""
SECURITY Härte R40 MUSS-3: the old AX25Pipe (no S9 limits: RX file without rx_max, TX file read whole, _tx_data
without a bound, connect() without timeout in the GUI thread) was live through the pipe tool window
(port.add_pipe). The window uses the PipeManager now (DEV-GUI, test_gui_pipe_tool_manager), the core no longer
knows port.pipes (DEV-Core). Here: the module, the port's and the connection's ways in are gone and stay gone.
"""
import importlib.util
import inspect
import unittest

import cli  # noqa: F401  (import order)
from ax25.ax25_l3.ax25Connection import AX25Conn
from ax25.ax25_ports.ax25Port import AX25Port


class TestOldPipeGone(unittest.TestCase):
    def test_module_gone(self):
        self.assertIsNone(importlib.util.find_spec('ax25.ax25_util.ax25UI_Pipe'))

    def test_port_has_no_way_in(self):
        for name in ('add_pipe', 'del_pipe', '_close_same_pipes', '_rx_pipe_handler', '_tx_pipe_buf'):
            self.assertFalse(hasattr(AX25Port, name), name)
        src = inspect.getsource(AX25Port)
        self.assertNotIn('AX25Pipe(', src)
        self.assertNotIn('self.pipes', src)

    def test_connection_has_no_old_pipe(self):
        for name in ('_pipe_rx', '_del_pipe'):
            self.assertFalse(hasattr(AX25Conn, name), name)
        self.assertIsNone(AX25Conn.pipe.fset)                   # readers only; the endpoint is the app binding
        src = inspect.getsource(AX25Conn)
        self.assertNotIn('self._pipe', src)
        self.assertNotIn('handle_rx_rawdata', src)


if __name__ == '__main__':
    unittest.main()
