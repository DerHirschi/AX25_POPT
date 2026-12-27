"""
R73 (KOORDINATION after SECURITY>RECHTE-49 SOLL 1 b): the audit quota per source in the security store. One source
- (service, action), e.g. ('gui', 'net_command') - writes at most AUDIT_SOURCE_SHARE of MAX_AUDIT_LINES_DAY a day;
over it one 'audit_quota' line, the rest dropped. The other sources still reach the disk, audit_healthy stays True.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import glob
import json
import os
import tempfile
import time
import unittest
from unittest import mock

from core.security import store as store_mod
from core.security.store import SecurityStore


def wait_for(pred, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(0.02)
    return pred()


def audit(service, action, n=0):
    return {'t': time.time(), 'service': service, 'action': action, 'call': 'MD1ABC', 'ip': '192.0.2.7',
            'detail': {'n': n}}


class TestAuditQuota(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        # small numbers: day limit 40, quota per source 10 (share 0.25)
        for name, value in (('MAX_AUDIT_LINES_DAY', 40), ('AUDIT_SOURCE_SHARE', 0.25), ('FLUSH_SEC', 0.05)):
            patcher = mock.patch.object(store_mod, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.store = SecurityStore(self._dir.name)
        self.store.start()
        self.addCleanup(self.store.stop)
        self.assertTrue(wait_for(lambda: self.store.beat > 0))

    def lines(self):
        self.store.stop()
        out = []
        for fname in sorted(glob.glob(os.path.join(self._dir.name, 'audit_*.jsonl'))):
            with open(fname, encoding='utf-8') as file:
                out.extend(json.loads(line) for line in file if line.strip())
        return out

    def put(self, service, action, count):
        for i in range(count):
            self.store.put('audit', audit(service, action, i))

    def test_one_source_is_capped_with_one_quota_line(self):
        self.put('gui', 'net_command', 25)
        rows = self.lines()
        mine = [r for r in rows if r['action'] == 'net_command']
        quota = [r for r in rows if r['action'] == 'audit_quota']
        self.assertEqual(len(mine), 10)
        self.assertEqual([r['detail'] for r in quota], [{'source': 'gui/net_command', 'limit': 10}])
        self.assertEqual(quota[0]['service'], 'security')
        self.assertEqual(self.store.quota_dropped, 15)
        self.assertEqual(self.store.quota_full, {('gui', 'net_command')})

    def test_other_sources_still_written_and_healthy(self):
        self.put('gui', 'net_command', 200)
        self.put('gui', 'step_up', 3)
        self.put('ft', 'pacsat_put', 2)
        self.assertTrue(wait_for(lambda: self.store.written >= 1 + 10 + 3 + 2, timeout=8.0))
        self.assertTrue(self.store.healthy())
        self.assertEqual(self.store.audit_full_day, '')
        rows = self.lines()
        self.assertEqual(sum(r['action'] == 'step_up' for r in rows), 3)
        self.assertEqual(sum(r['action'] == 'pacsat_put' for r in rows), 2)

    def test_counterproof_without_quota_one_source_fills_the_day(self):
        with mock.patch.object(store_mod, 'AUDIT_SOURCE_SHARE', 1.0):
            self.put('gui', 'net_command', 60)
            self.put('gui', 'step_up', 1)
            self.assertTrue(wait_for(lambda: self.store.audit_full_day != ''))
            self.assertFalse(self.store.healthy())
            rows = self.lines()
        self.assertEqual(sum(r['action'] == 'step_up' for r in rows), 0)

    def test_day_limit_still_holds(self):
        for k in range(6):          # 6 sources of 10: 60 > the day limit 40
            self.put('gui', f'act{k}', 10)
        rows = self.lines()
        self.assertEqual(len(rows), 40)
        self.assertEqual(self.store.audit_full_day, time.strftime('%Y-%m-%d'))

    def test_events_are_not_part_of_the_quota(self):
        for i in range(30):
            self.store.put('events', {'t': time.time(), 'service': 'gui', 'kind': 'x', 'n': i})
        self.assertTrue(wait_for(lambda: self.store.written >= 30, timeout=8.0))
        self.assertEqual(self.store.quota_dropped, 0)

    def test_record_without_service_is_a_source_of_its_own(self):
        self.store.put('audit', {'t': time.time()})
        self.put('gui', 'login_ok', 1)
        rows = self.lines()
        self.assertEqual(sum(r.get('action') == 'login_ok' for r in rows), 1)
        self.assertEqual(self.store.quota_dropped, 0)

    def test_source_limit_floor(self):
        with mock.patch.object(store_mod, 'AUDIT_SOURCE_SHARE', 0.0):
            self.assertEqual(store_mod._source_limit(), 1)


if __name__ == '__main__':
    unittest.main()
