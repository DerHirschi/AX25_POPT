import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import logging
import os
import unittest

from cfg.log_helpers import Throttle, log_throttled, fmt_hex, mask_host, safe_text, log_ctx
from log_capture import LogCapture


class _Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class TestThrottle(unittest.TestCase):
    def setUp(self):
        self.clock = _Clock()
        self.th = Throttle(60, clock=self.clock)

    def test_first_passes_then_quiet_then_summary(self):
        self.assertEqual(self.th.allow('k'), (True, 0))
        for _ in range(5):
            self.assertEqual(self.th.allow('k'), (False, 0))
        self.clock.t += 61
        self.assertEqual(self.th.allow('k'), (True, 5))
        self.assertEqual(self.th.allow('k'), (False, 0))

    def test_keys_independent(self):
        self.assertTrue(self.th.allow('a')[0])
        self.assertTrue(self.th.allow('b')[0])
        self.assertFalse(self.th.allow('a')[0])

    def test_key_table_bounded(self):
        th = Throttle(60, clock=self.clock, max_keys=10)
        for i in range(100):
            self.clock.t += 0.001
            th.allow(i)
        self.assertLessEqual(len(th._last), 10)
        self.assertTrue(th.allow(0)[0])        # oldest key forgotten


class TestLogThrottled(unittest.TestCase):
    def test_one_line_and_summary(self):
        clock = _Clock()
        th = Throttle(60, clock=clock)
        lg = logging.getLogger('PoPT')
        with LogCapture('PoPT') as cap:
            for _ in range(10):
                log_throttled(lg, logging.WARNING, ('tnc', 2), 'Port 2: device error', throttle=th)
            clock.t += 60
            log_throttled(lg, logging.WARNING, ('tnc', 2), 'Port 2: device error', throttle=th)
        self.assertEqual(cap.messages(), ['Port 2: device error',
                                          'Port 2: device error (+9 suppressed in 60 s)'])

    def test_caller_module_in_record(self):
        th = Throttle(60, clock=_Clock())
        with LogCapture('PoPT') as cap:
            log_throttled(logging.getLogger('PoPT'), logging.INFO, 'x', 'hello', throttle=th)
        self.assertEqual(cap.records[0].module, 'test_logging_helpers')


class TestFormatHelpers(unittest.TestCase):
    def test_fmt_hex(self):
        self.assertEqual(fmt_hex(b'\xc0\x00\x9a'), 'c0 00 9a')
        self.assertEqual(fmt_hex(bytearray(b'\x01\x02\x03'), limit=2), '01 02 …(+1)')
        self.assertEqual(fmt_hex(None), '')
        self.assertEqual(fmt_hex(b''), '')

    def test_mask_host_same_as_debug_bundle(self):
        from core.routing.debug_bundle import HostMask
        host = '192.0.2.10'
        self.assertEqual(mask_host(host), HostMask([host]).names[host])
        self.assertEqual(mask_host(''), '')

    def test_mask_host_keyed_per_installation(self):
        import hashlib
        import stat
        import tempfile
        from cfg import log_helpers
        host = '192.0.2.10'
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'host_mask.key')
            try:
                log_helpers.set_host_key(path=path)               # created on first use
                first = mask_host(host)
                if os.name == 'posix':
                    self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
                log_helpers.set_host_key(path=path)               # loaded again: same mask (restart)
                self.assertEqual(mask_host(host), first)
                self.assertRegex(first, r'^host-[0-9a-f]{6}$')
                self.assertNotIn(hashlib.sha1(host.encode()).hexdigest()[:6], first)   # not the old unkeyed one
                log_helpers.set_host_key(b'k' * 32)               # other installation, other mask
                self.assertNotEqual(mask_host(host), first)
                open(path, 'wb').close()                          # empty file: new key, kept for the next start
                with self.assertLogs('PoPT', 'WARNING'):
                    log_helpers.set_host_key(path=path)
                renewed = mask_host(host)
                self.assertEqual(os.path.getsize(path), 32)
                log_helpers.set_host_key(path=path)
                self.assertEqual(mask_host(host), renewed)
                log_helpers.set_host_key(path=os.path.join(tmp, 'missing', 'x.key'))   # unusable: key for this run
                self.assertRegex(mask_host(host), r'^host-[0-9a-f]{6}$')
            finally:
                log_helpers.set_host_key()                        # back to the lazy default

    def test_safe_text(self):
        self.assertEqual(safe_text('ab\x1b[31mc\r\n'), 'ab?[31mc??')
        self.assertEqual(len(safe_text('x' * 200, 10)), 10)
        self.assertEqual(safe_text(None), '')

    def test_log_ctx(self):
        self.assertEqual(log_ctx(1, 'DW', 3, 'MD1ABC', 'DB0XYZ'), 'Port 1 (DW) CH 3 MD1ABC>DB0XYZ:')
        self.assertEqual(log_ctx(port_id=0), 'Port 0:')
        self.assertEqual(log_ctx(service='APRS-IS'), 'APRS-IS:')
        self.assertEqual(log_ctx(own='MD1ABC'), 'MD1ABC:')
        self.assertEqual(log_ctx(), '')


if __name__ == '__main__':
    unittest.main()
