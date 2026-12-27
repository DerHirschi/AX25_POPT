"""
SECURITY>PRP-67 SOLL 1: sec.audit_healthy() - may a fail-closed caller (PRP console, prp.md D.9) count on its audit
line reaching the disk? The archive writer runs in a thread; put() only queues.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import os
import tempfile
import time
import unittest
from unittest import mock

from core.security import store as store_mod
from core.security.api import NullSecurity, SecurityAPI
from core.security.admin import SecurityAdmin
from tests.test_security_core import Clock, make_engine


def wait_for(pred, timeout=3.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(0.02)
    return pred()


class TestAuditHealthy(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.eng = make_engine(Clock(), self._dir.name)
        self.store = self.eng.store
        self.addCleanup(self.store.stop)

    def start(self):
        self.store.start()
        self.assertTrue(wait_for(lambda: self.store.beat > 0))

    def test_not_started_is_not_healthy(self):
        self.assertFalse(self.eng.audit_healthy())

    def test_running_writer_is_healthy(self):
        self.start()
        self.assertTrue(self.eng.audit_healthy())
        api = SecurityAPI(self.eng, SecurityAdmin(self.eng))
        self.assertTrue(api.audit_healthy())

    def test_failed_write_until_next_good_one(self):
        self.start()
        with mock.patch.object(store_mod, '_open_private', side_effect=OSError(28, 'No space left on device')):
            self.store._flush({'audit_2026-12.jsonl': ['{}']})
        self.assertFalse(self.eng.audit_healthy())
        self.store._flush({'audit_2026-12.jsonl': ['{}']})
        self.assertTrue(self.eng.audit_healthy())

    def test_disk_full(self):
        self.start()
        with mock.patch.object(store_mod, '_free_bytes', return_value=store_mod.MIN_FREE_BYTES - 1):
            self.assertFalse(self.eng.audit_healthy())

    def test_day_limit_of_the_audit(self):
        self.start()
        self.store.audit_full_day = time.strftime('%Y-%m-%d')
        self.assertFalse(self.eng.audit_healthy())
        self.store.audit_full_day = '2000-01-01'          # an earlier day: healthy again
        self.assertTrue(self.eng.audit_healthy())

    def test_stuck_writer(self):
        self.start()
        self.assertFalse(self.store.healthy(now=self.store.beat + store_mod.BEAT_MAX_S + 1))

    def test_stopped_writer(self):
        self.start()
        self.store.stop()
        self.assertFalse(self.eng.audit_healthy())

    def test_error_is_not_healthy(self):
        """ B-0318: a throwing check never says healthy """
        self.start()
        before = self.eng.errors
        with mock.patch.object(self.store, 'healthy', side_effect=RuntimeError('boom')), \
                self.assertLogs('PoPT', 'ERROR'):
            self.assertFalse(self.eng.audit_healthy())
        self.assertEqual(self.eng.errors, before + 1)

    def test_null_security(self):
        self.assertFalse(NullSecurity().audit_healthy())

    def test_free_bytes(self):
        self.assertGreater(store_mod._free_bytes(os.path.join(self._dir.name, 'not', 'there')), 0)


if __name__ == '__main__':
    unittest.main()
