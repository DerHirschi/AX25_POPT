import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import logging
import unittest

from prp.prp_log_stream import mask_ips
from prp.prp_state_manager import PRPStateManager
from tests.log_capture import LogCapture


class TestMaskIps(unittest.TestCase):
    def test_ipv4_masked(self):
        text = mask_ips('Client 192.0.2.7 banned')
        self.assertNotIn('192.0.2.7', text)
        self.assertRegex(text, r'^Client host-[0-9a-f]{6} banned$')

    def test_ipv4_with_port(self):
        self.assertRegex(mask_ips('from 192.0.2.7:10093'), r'^from host-[0-9a-f]{6}:10093$')

    def test_ipv6_masked(self):
        self.assertNotIn('2001:db8', mask_ips('peer 2001:db8::7 refused'))

    def test_times_versions_kept(self):
        for text in ('at 12:34:56', 'PoPT 2.127.20', 'CH 3 - MD1ABC: x'):
            self.assertEqual(mask_ips(text), text)


class TestPrivateStateQuiet(unittest.TestCase):
    def test_own_private_state_not_warning(self):
        sm = PRPStateManager(None)
        with LogCapture('PoPT') as cap:
            sm.set_own('stat_identy', None)
        self.assertEqual(cap.messages(logging.WARNING), [])


if __name__ == '__main__':
    unittest.main()
