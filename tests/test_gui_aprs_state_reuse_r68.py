import cli  # noqa: F401  (test convention: import cli first)
"""R68 (DEV-GUI/berichte/WARTESTELLEN_R67.md #7): the tracer switches of the main window read aprs.state up to six
times in one go - _set_CFG at start runs before the collector and before the core's first build (version 0, nothing
cached), so each read was a round trip (24 in a smoke run at 200 ms). A read is reused for APRS_STATE_REUSE_S (the
core builds aprs.state every 2 s anyway); after that it is read again."""
import unittest
from types import MappingProxyType
from unittest import mock

from gui.guiMain import guiMain_AlarmMixin as am


class Host(am.GuiAlarmMixin):
    pass


class TestReuse(unittest.TestCase):

    def setUp(self):
        self.t = [500.0]
        self.reads = []
        self.state = MappingProxyType({'available': True, 'tracer': True})
        p1 = mock.patch.object(am.time, 'monotonic', lambda: self.t[0])
        p2 = mock.patch.object(am, 'snapshot', self._snap)
        p1.start()
        p2.start()
        self.addCleanup(p1.stop)
        self.addCleanup(p2.stop)

    def _snap(self, owner, name):
        self.reads.append(name)
        return self.state

    def test_reads_in_one_go_ask_once(self):
        host = Host()
        for _ in range(6):
            self.assertTrue(host._aprs_state().get('tracer'))
        self.assertEqual(self.reads, ['aprs.state'])

    def test_read_again_after_reuse_time(self):
        host = Host()
        host._aprs_state()
        self.t[0] += am.APRS_STATE_REUSE_S
        self.state = MappingProxyType({'available': True, 'tracer': False})
        self.assertFalse(host._aprs_state().get('tracer'))
        self.assertEqual(len(self.reads), 2)

    def test_without_aprs_empty_and_reused(self):
        self.state = None
        host = Host()
        self.assertEqual(host._aprs_state(), {})
        self.assertEqual(host._aprs_state(), {})
        self.assertEqual(len(self.reads), 1)

    def test_clock_back_reads_again(self):
        host = Host()
        host._aprs_state()
        self.t[0] -= 10.0
        host._aprs_state()
        self.assertEqual(len(self.reads), 2)

    def test_windows_apart(self):
        a, b = Host(), Host()
        a._aprs_state()
        b._aprs_state()
        self.assertEqual(len(self.reads), 2)

    def test_reuse_shorter_than_build_interval(self):
        self.assertLessEqual(am.APRS_STATE_REUSE_S, 2.0)


if __name__ == '__main__':
    unittest.main()
