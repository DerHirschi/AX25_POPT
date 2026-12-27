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


def audit(service, action, n=0, call='MD1ABC', ip='192.0.2.7'):
    return {'t': time.time(), 'service': service, 'action': action, 'call': call, 'ip': ip, 'detail': {'n': n}}


class TestAuditQuota(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        # small numbers: day limit 40, quota per source 10 (share 0.25); per account the same 10 here (share 0.25),
        # the account tests set their own
        for name, value in (('MAX_AUDIT_LINES_DAY', 40), ('AUDIT_SOURCE_SHARE', 0.25), ('AUDIT_WHO_SHARE', 0.25),
                            ('FLUSH_SEC', 0.05)):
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

    def put(self, service, action, count, call='MD1ABC', ip='192.0.2.7'):
        for i in range(count):
            self.store.put('audit', audit(service, action, i, call, ip))

    def test_one_source_is_capped_with_one_quota_line(self):
        self.put('gui', 'net_command', 25)
        rows = self.lines()
        mine = [r for r in rows if r['action'] == 'net_command']
        quota = [r for r in rows if r['action'] == 'audit_quota']
        self.assertEqual(len(mine), 10)
        self.assertEqual([r['detail'] for r in quota], [{'source': 'gui/net_command', 'scope': 'account', 'limit': 10}])
        self.assertEqual((quota[0]['service'], quota[0]['call'], quota[0]['ip']), ('security', 'MD1ABC', '192.0.2.7'))
        self.assertEqual(self.store.quota_dropped, 15)
        self.assertEqual(self.store.quota_full, {(('MD1ABC', '192.0.2.7'), ('gui', 'net_command'), 'account')})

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
        with mock.patch.object(store_mod, 'AUDIT_SOURCE_SHARE', 1.0), \
                mock.patch.object(store_mod, 'AUDIT_WHO_SHARE', 1.0):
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

    def test_loud_account_does_not_push_out_another(self):
        with mock.patch.object(store_mod, 'AUDIT_WHO_SHARE', 0.1):      # 4 per account, 10 per source
            self.put('gui', 'net_command', 50, call='MD1AAA', ip='192.0.2.10')
            self.put('gui', 'net_command', 4, call='MD1BBB', ip='192.0.2.11')
            rows = self.lines()
        a = [r for r in rows if r['action'] == 'net_command' and r['call'] == 'MD1AAA']
        b = [r for r in rows if r['action'] == 'net_command' and r['call'] == 'MD1BBB']
        self.assertEqual((len(a), len(b)), (4, 4))
        marks = [r for r in rows if r['action'] == 'audit_quota']
        self.assertEqual([(m['call'], m['detail']['scope']) for m in marks], [('MD1AAA', 'account')])

    def test_counterproof_one_quota_for_all_accounts(self):
        with mock.patch.object(store_mod, 'AUDIT_WHO_SHARE', 1.0):      # account quota = source quota
            self.put('gui', 'net_command', 50, call='MD1AAA')
            self.put('gui', 'net_command', 4, call='MD1BBB')
            rows = self.lines()
        self.assertEqual(sum(r['action'] == 'net_command' and r['call'] == 'MD1BBB' for r in rows), 0)

    def test_many_accounts_make_one_source_mark(self):
        with mock.patch.object(store_mod, 'AUDIT_WHO_SHARE', 0.1):      # 4 per account, 10 per source
            for k in range(30):     # fresh calls (a login_fail flood): the source fills, one mark for it
                self.put('telnet', 'login_fail', 2, call=f'MD{k}X', ip=f'198.51.100.{k}')
            rows = self.lines()
        self.assertEqual(sum(r['action'] == 'login_fail' for r in rows), 10)
        marks = [r for r in rows if r['action'] == 'audit_quota']
        self.assertEqual([(m['call'], m['detail']['scope']) for m in marks], [('', 'source')])
        self.assertEqual(self.store.audit_full_day, '')

    def test_on_quota_called_once_per_mark(self):
        calls = []
        self.store.on_quota = lambda *a: calls.append(a)
        self.put('gui', 'net_command', 25)
        self.lines()
        self.assertEqual(calls, [(('gui', 'net_command'), ('MD1ABC', '192.0.2.7'), 'account', 10)])

    def test_on_quota_error_keeps_the_writer(self):
        def boom(*_a):
            raise RuntimeError('x')
        self.store.on_quota = boom
        self.put('gui', 'net_command', 12)
        self.put('gui', 'step_up', 1)
        rows = self.lines()
        self.assertEqual(sum(r['action'] == 'step_up' for r in rows), 1)

    def test_source_limit_floor(self):
        with mock.patch.object(store_mod, 'AUDIT_SOURCE_SHARE', 0.0):
            self.assertEqual(store_mod._source_limit(), 1)
            self.assertEqual(store_mod._who_limit(), 1)
        with mock.patch.object(store_mod, 'AUDIT_WHO_SHARE', 5.0):
            self.assertEqual(store_mod._who_limit(), store_mod._source_limit())


class TestQuotaNotice(unittest.TestCase):
    def setUp(self):
        from tests.test_security_core import Clock, make_engine
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.clock = Clock()
        self.eng = make_engine(self.clock, self._dir.name)

    def test_notice_throttled_and_without_address(self):
        added = []
        with mock.patch.object(self.eng, 'notice', side_effect=lambda *a, **k: added.append((a, k)) or 1):
            self.eng.store.on_quota(('gui', 'net_command'), ('MD1ABC', '192.0.2.7'), 'account', 1000)
            self.eng.store.on_quota(('gui', 'net_command'), ('MD1XYZ', '192.0.2.8'), 'account', 1000)
            self.clock.add(self.eng.AUDIT_QUOTA_NOTICE_S + 1)
            self.eng.store.on_quota(('gui', 'net_command'), ('', ''), 'source', 5000)
        self.assertEqual(len(added), 2)
        (args, kw), (args2, kw2) = added
        self.assertEqual(args[:2], ('security', 'audit_quota'))
        self.assertIn('MD1ABC', args[2])
        self.assertNotIn('192.0.2.7', repr(added))
        self.assertEqual(kw['args']['call'], 'MD1ABC')
        self.assertEqual(kw2['args']['call'], '')

    def test_notice_error_never_raises(self):
        with mock.patch.object(self.eng, 'notice', side_effect=RuntimeError('x')):
            self.eng.store.on_quota(('gui', 'net_command'), ('MD1ABC', ''), 'account', 1)


if __name__ == '__main__':
    unittest.main()
