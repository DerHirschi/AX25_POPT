"""DEV-TNC T5: monitor listener hook in PoPTCore.update_monitor (shared file, review diff)."""
import unittest
from unittest import mock

import cli  # noqa: F401  import order
from core.popt_core import PoPTCore


class TestMonitorListener(unittest.TestCase):
    def core(self):
        core = PoPTCore.__new__(PoPTCore)
        core._gui_app = False
        core._gui = None
        core._remote_monitor_buffer_tx = mock.Mock()
        core._cliMon_manager = mock.Mock()
        return core

    def test_listeners_get_frames_and_errors_stay(self):
        core = self.core()
        seen = []
        broken = mock.Mock(side_effect=RuntimeError('boom'))
        core.add_monitor_listener(broken)
        core.add_monitor_listener(seen.append)
        core.add_monitor_listener(seen.append)          # only once
        with mock.patch('core.popt_core.MON_DECODER'):
            core.update_monitor({'port': 1})
        self.assertEqual(seen, [{'port': 1}])
        core.remove_monitor_listener(seen.append)
        with mock.patch('core.popt_core.MON_DECODER'):
            core.update_monitor({'port': 2})
        self.assertEqual(len(seen), 1)
        self.assertEqual(PoPTCore._mon_listeners, ())    # class default untouched


if __name__ == '__main__':
    unittest.main()
