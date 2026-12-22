"""Pipe S0 (PRIO 60, rest of P1): close_all_pipes also closes pipes of ports whose device is down (S8). The file
backend tests of the old pipe class went with it (SECURITY Härte R40 MUSS-3); the new file backend is tested in
test_pipe_s2_file_backend / test_pipe_s9_security."""
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from core.pipe_manager import PipeManager


class TestCloseAllPipes(unittest.TestCase):
    def test_close_all_includes_ports_down(self):
        closed = []

        class _P:
            def __init__(self, name):
                self.name = name

            def close_pipe(self, **kw):
                closed.append(self.name)
                if self.name == 'bad':
                    raise OSError('x')

        ports = {0: SimpleNamespace(device_is_running=True, pipes={'a': _P('up')}),
                 1: SimpleNamespace(device_is_running=False, pipes={'b': _P('bad'), 'c': _P('down')})}
        handler = SimpleNamespace(get_all_ports=lambda: ports)
        mgr = PipeManager(handler)
        self.assertEqual(len(mgr.get_all_pipes()), 1)          # the tasker still only drives running ports
        with mock.patch('core.pipe_manager.logger'):
            mgr.close_all_pipes()
        self.assertEqual(sorted(closed), ['bad', 'down', 'up'])


if __name__ == '__main__':
    unittest.main()
