"""
    cfg/logger_config.py installs the statistics log ring (PRIO 71 A2) at the root logger:
    only WARNING and above, cleaned before storing, never blocks or breaks the logging.
"""
import importlib.util
import logging
import time
import unittest
from unittest import mock

HAVE_RING = importlib.util.find_spec('core.statistics.log_ring') is not None


@unittest.skipUnless(HAVE_RING, 'core/statistics/log_ring.py not merged (feature/statistik)')
class TestLoggerConfigLogRing(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import cfg.logger_config
        cfg.logger_config.setup_logging('test')     # installs the ring (CONFIG-86; nothing when already done)
        from core.statistics import log_ring
        cls.log_ring = log_ring
        cls.ring = log_ring.get_ring()

    def setUp(self):
        self.root = logging.getLogger()
        self.logger = logging.getLogger('PoPT.test_log_ring')
        self._old_level = self.root.level
        self.root.setLevel(logging.DEBUG)
        self.t0 = time.time() - 1

    def tearDown(self):
        self.root.setLevel(self._old_level)

    def _texts(self):
        return [e[3] for e in self.ring.entries(start=self.t0)]

    def test_installed_once_at_root(self):
        self.assertIsNotNone(self.ring)
        self.assertEqual(self.ring.level, logging.WARNING)
        self.assertEqual(sum(h is self.ring for h in self.root.handlers), 1)
        self.log_ring.install()         # a second install adds nothing
        self.assertEqual(sum(h is self.ring for h in self.root.handlers), 1)

    def test_warning_is_cleaned_before_storing(self):
        self.logger.warning('MD1ABC login failed password=geheim42 from 192.0.2.7 mail md1abc@example.org')
        text = ' '.join(self._texts())
        self.assertIn('login failed', text)
        for raw in ('geheim42', '192.0.2.7', 'md1abc@example.org'):
            self.assertNotIn(raw, text)

    def test_below_warning_not_stored(self):
        # counter check: INFO and DEBUG never reach the ring
        before = len(self.ring.entries(start=self.t0))
        self.logger.info('ring info line xyz-info')
        self.logger.debug('ring debug line xyz-debug')
        texts = self._texts()
        self.assertEqual(len(texts), before)
        self.assertFalse(any('xyz-' in t for t in texts))

    def test_failing_ring_never_breaks_logging(self):
        seen = []

        class _Catch(logging.Handler):
            def emit(self, record):
                seen.append(record.getMessage())

        catch = _Catch(level=logging.WARNING)
        self.root.addHandler(catch)
        dropped = self.ring.dropped
        try:
            with mock.patch.object(self.log_ring, 'scrub', side_effect=RuntimeError('boom')):
                self.logger.error('ring must not break this line')      # must not raise
        finally:
            self.root.removeHandler(catch)
        self.assertEqual(self.ring.dropped, dropped + 1)
        self.assertIn('ring must not break this line', seen)
        self.assertNotIn('ring must not break this line', self._texts())


if __name__ == '__main__':
    unittest.main()
