"""
R63 (Fern-GUI S2 step B, KOORDINATION>SECURITY): the security window reads over the facade
(core/security/security_ui_window.py) and the window's link (gui/security/core_link.py). Tk-free.

- every query is admin, local only and slow: operator and NetSession are refused;
- security.window: only known parts; without a running system active False and empty parts, a getter that raises
  is 'not running' (B-0318); known = [t, seq] unchanged -> same; a list too large is cut (newest rows stay), named
  in truncated, the answer fits the budget, status.last_ban stays the one of the whole list;
- security.cfg: exactly the documented fields, no secret;
- security.archive: pages without loss or doubles, also many rows of one second; unknown kind / skip refused;
- security.stats / security.port_allow: range checked; without a running system no port is 'open' (state None);
- SecurityLink over a real LocalClient: results as plain dicts (the core freezes them), no client / refused / lost
  answer -> ok False with a reason.
Addresses from RFC 5737, calls invented.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import shutil
import tempfile
import threading
import unittest
from types import MappingProxyType
from unittest import mock

import core.security.security_ui_window as W
from core.security.config import getNew_security_cfg
from core.ui_port import LocalClient
from core.ui_port.client import NetSession
from core.ui_port.commands import CommandRefused
from core.ui_port.plain import freeze
from core.ui_port.queries import QUERIES
from gui.security.core_link import NO_CORE, NO_ANSWER, SecurityLink
from tests import test_security_gui as base
from tests.test_ui_port_s2_facade import fake_core, tasker_round
from ui_port_area_check import AreaContract  # noqa: E402 (tests/ on the path, as discover -s tests)

NAMES = ('security.window', 'security.cfg', 'security.archive', 'security.stats', 'security.port_allow')
CFG_FIELDS = {'version', 'enabled', 'tx_block', 'ban_base_min', 'ban_factor', 'ban_max_min', 'ban_forget_days',
              'ban_permanent_after', 'retention_days', 'notice_keep_days', 'f2b_log', 'auto_protect',
              'protect_private', 'protect', 'whitelist', 'trusted_proxies', 'own_call_guard', 'rules', 'port_allow',
              'incoming_mode', 'cli_rights'}


class World:
    """ fake core with the test's security API, slow jobs run in this thread (pump) """

    def __init__(self, test, sec, role='admin'):
        self.sec = sec
        self.core = fake_core()
        test.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.core.ui_tasker_thread = threading.current_thread()
        self.core.get_security = lambda: self.sec
        self.core.ui_jobs._ensure_worker = lambda *_a: None
        self.client = LocalClient(self.core, role=role)
        test.addCleanup(self.client.close)
        tasker_round(self.core)
        self.got = {}
        self.sub = self.client.subscribe(lambda _k, f: self.got.__setitem__(f.get('id'), dict(f)),
                                         kinds={'job_done'})

    def run_slow(self):
        jobs = self.core.ui_jobs
        while True:
            with jobs._lock:
                if not jobs._slow:
                    return
                job = jobs._slow.popleft()
                jobs._names.discard(job[0])
            jobs._run(*job)

    def pump(self):
        for _ in range(2):
            tasker_round(self.core)
            self.run_slow()
            tasker_round(self.core)
        self.sub.drain()

    def ask(self, name, **args):
        """ (ok, error, result) of a slow query """
        job = self.client.query(name, **args)
        self.pump()
        rec = self.got.pop(job)
        return rec['ok'], rec.get('error'), rec.get('result')


class EngineCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_sec_r63_')
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.clock = base.Clock(base.window_now())
        self.eng, self.sec = base.make_engine(self.dir, self.clock)
        self.eng.report('axip', '203.0.113.9', 'crc_error', 1)
        self.eng.pump()
        self.eng.tick()
        self.eng.publish_snapshot()
        self.w = World(self, self.sec)


class TestSecurityWindowContract(AreaContract, unittest.TestCase):
    """ core/ui_port/REGISTRIEREN.md 3: names, docs, roles, local_only, plain data over the JSON wire """
    MODULE = 'core.security.security_ui_window'
    AREA = 'security'
    SAMPLE_ARGS = {'parts': list(W.WINDOW_PARTS), 'kind': 'events', 'since': 0.0, 'range_key': '24h'}

    def make_core(self):
        path = tempfile.mkdtemp(prefix='popt_sec_r63_c_')
        self.addCleanup(shutil.rmtree, path, True)
        eng, sec = base.make_engine(path, base.Clock(base.window_now()))
        eng.report('axip', '203.0.113.9', 'crc_error', 1)
        eng.pump()
        eng.tick()
        eng.publish_snapshot()
        core = fake_core()
        core.get_security = lambda: sec
        return core


class TestRegistered(unittest.TestCase):
    def test_admin_local_slow(self):
        for name in NAMES:
            q = QUERIES[name]
            self.assertEqual((q.role, q.local_only, q.slow), ('admin', True, True), name)

    def test_operator_and_net_refused(self):
        core = fake_core()
        self.addCleanup(core.ui_jobs.stop, 2.0)
        core.get_security = lambda: None
        tasker_round(core)
        op = LocalClient(core, role='operator')
        net = NetSession(core, role='operator')
        self.addCleanup(op.close)
        self.addCleanup(net.close)
        for name, args in (('security.window', {'parts': ['status']}), ('security.cfg', {}),
                           ('security.archive', {'kind': 'events', 'since': 0.0}),
                           ('security.stats', {'range_key': '24h'}), ('security.port_allow', {})):
            for client in (op, net):
                with self.assertRaises(CommandRefused, msg=(name, client.origin, client.role)):
                    client.query(name, **args)


class TestWindowQuery(EngineCase):
    def test_parts_checked(self):
        for parts in ([], ['status', 'secret'], ['nope']):
            ok, error, _r = self.w.ask('security.window', parts=parts)
            self.assertFalse(ok, parts)
            self.assertIn('parts', error)

    def test_parts_and_same(self):
        ok, _e, res = self.w.ask('security.window', parts=['status', 'events'])
        self.assertTrue(ok)
        self.assertTrue(res['active'])
        self.assertFalse(res['same'])
        self.assertEqual(res['truncated'], [])
        self.assertNotIn('bans', res)
        self.assertEqual([e['ip'] for e in res['events']][-1:], ['203.0.113.9'])
        ok, _e, again = self.w.ask('security.window', parts=['status', 'events'], known=[res['t'], res['seq']])
        self.assertTrue(again['same'])
        self.assertNotIn('events', again)

    def test_all_parts_wire_data_lines_unchanged(self):
        """ status.per_service.lines has (service, port) keys in the engine: over the facade rows, and the schema
            lines built from the answer are the same as from the engine's snapshot """
        from core.security.lines import line_rows
        ok, error, res = self.w.ask('security.window', parts=list(W.WINDOW_PARTS))
        self.assertTrue(ok, error)
        self.assertIsInstance(res['status']['per_service']['lines'], list)
        self.assertEqual(line_rows(res, {}, now=self.clock.ts), line_rows(self.sec.snapshot(), {}, now=self.clock.ts))

    def test_not_running_and_broken_getter(self):
        self.w.sec = None
        ok, _e, res = self.w.ask('security.window', parts=['status', 'bans'])
        self.assertTrue(ok)
        self.assertEqual((res['active'], res['bans']), (False, []))

        def boom():
            raise RuntimeError('broken')
        self.w.core.get_security = boom
        with self.assertLogs('PoPT', level='ERROR'):
            ok, _e, res = self.w.ask('security.window', parts=['status'])
        self.assertTrue(ok)
        self.assertFalse(res['active'])

    def test_snapshot_raises_is_not_active_data(self):
        broken = mock.Mock()
        broken.is_active.side_effect = RuntimeError('x')
        broken.snapshot.side_effect = RuntimeError('y')
        self.w.sec = broken
        with self.assertLogs('PoPT', level='ERROR'):
            ok, _e, res = self.w.ask('security.window', parts=['status', 'bans'])
        self.assertTrue(ok)
        self.assertEqual((res['active'], res['bans']), (False, []))

    def test_too_large_is_cut_newest_kept(self):
        snap = dict(self.sec.snapshot())
        bans = [{'key': f'192.0.2.{i % 250}', 'start': 1000.0 + i, 'until': 2e9, 'reason': 'x' * 300}
                for i in range(2000)]
        events = [{'t': 1000.0 + i, 'ip': '198.51.100.1', 'kind': 'crc_error', 'note': 'y' * 200}
                  for i in range(1500)]
        snap.update(bans=bans, events=events)
        fake = mock.Mock(is_active=lambda: True, snapshot=lambda: freeze(snap))
        self.w.sec = fake
        ok, error, res = self.w.ask('security.window', parts=['status', 'bans', 'events'])
        self.assertTrue(ok, error)
        self.assertIn('bans', res['truncated'])
        self.assertEqual(res['bans'][0]['key'], bans[0]['key'])            # head kept (sorted by the engine)
        self.assertEqual(res['events'][-1]['t'], events[-1]['t'])           # newest kept
        self.assertLess(len(res['bans']), 2000)
        self.assertEqual(res['status']['last_ban'], bans[-1]['start'])      # of the whole list
        self.assertLessEqual(W._size(res), W.BUDGET + 4096)


class TestCfgQuery(EngineCase):
    def test_fields_no_secret(self):
        ok, _e, res = self.w.ask('security.cfg')
        self.assertTrue(ok)
        self.assertEqual(set(res['cfg']), CFG_FIELDS)
        self.assertEqual(set(getNew_security_cfg()), CFG_FIELDS)            # a new field must be looked at here
        text = repr(res).lower()
        for word in ('password', 'passwd', 'secret', 'host_mask', 'token'):
            self.assertNotIn(word, text)

    def test_not_running(self):
        self.w.sec = None
        self.assertEqual(self.w.ask('security.cfg')[2], {'cfg': None})

    def test_only_the_listed_fields(self):
        """ RECHTE>KOORDINATION-84 (1): the core filters on CFG_FIELDS, a field added later is not sent """
        self.assertEqual(set(W.CFG_FIELDS), CFG_FIELDS)
        cfg = dict(getNew_security_cfg(), api_secret='made-up', host_mask_key='x')
        with mock.patch.object(self.sec.admin, 'get_cfg', return_value=MappingProxyType(cfg)):
            res = self.w.ask('security.cfg')[2]
        self.assertEqual(set(res['cfg']), CFG_FIELDS)

    def test_raising_get_cfg_is_none(self):
        """ B-0318: a config that cannot be read is None (not known), the job does not fail with the text """
        with mock.patch.object(self.sec.admin, 'get_cfg', side_effect=RuntimeError('broken')), \
                self.assertLogs(level='ERROR'):
            ok, _e, res = self.w.ask('security.cfg')
        self.assertTrue(ok)
        self.assertEqual(res, {'cfg': None})


class TestArchiveQuery(EngineCase):
    def _fill(self, rows):
        self.eng.store.start()
        try:
            for rec in rows:
                self.eng.store.put('events', rec)
        finally:
            self.eng.store.stop()

    def _all(self, since, page_rows=None):
        got, until, skip, pages = [], None, 0, 0
        with mock.patch.object(W, 'ARCHIVE_PAGE_ROWS', page_rows or W.ARCHIVE_PAGE_ROWS):
            while True:
                args = {'kind': 'events', 'since': since}
                if until is not None:
                    args.update(until=until, skip=skip)
                ok, error, res = self.w.ask('security.archive', **args)
                self.assertTrue(ok, error)
                got[:0] = res['rows']
                pages += 1
                if not res['more']:
                    return got, pages
                until, skip = res['until'], res['skip']
                self.assertLess(pages, 200)

    def test_pages_complete_also_same_second(self):
        now = self.clock.ts
        rows = [{'t': now - 500 + (i // 7), 'ip': '198.51.100.2', 'kind': 'crc_error', 'n': 1, 'i': i}
                for i in range(130)]                    # 7 rows in each second
        self._fill(rows)
        got, pages = self._all(now - 3600, page_rows=10)
        self.assertGreater(pages, 5)
        self.assertEqual(sorted(r['i'] for r in got), list(range(130)))     # nothing lost, nothing twice
        self.assertEqual([r['t'] for r in got], sorted(r['t'] for r in got))   # oldest first

    def test_one_second_larger_than_a_page(self):
        now = self.clock.ts
        self._fill([{'t': now - 100, 'kind': 'crc_error', 'i': i} for i in range(25)])
        got, _pages = self._all(now - 3600, page_rows=10)
        self.assertEqual(sorted(r['i'] for r in got), list(range(25)))

    def test_refused(self):
        for args in ({'kind': 'hours', 'since': 0.0}, {'kind': '../x', 'since': 0.0},
                     {'kind': 'events', 'since': 0.0, 'skip': -1},
                     {'kind': 'events', 'since': 0.0, 'skip': W.SKIP_MAX + 1}):
            self.assertFalse(self.w.ask('security.archive', **args)[0], args)

    def test_not_running(self):
        self.w.sec = None
        self.assertEqual(self.w.ask('security.archive', kind='events', since=0.0)[2]['rows'], [])


class TestStatsAndAllow(EngineCase):
    def test_stats(self):
        ok, _e, res = self.w.ask('security.stats', range_key='24h')
        self.assertTrue(ok)
        self.assertEqual((res['range'], res['size']), ('24h', 3600))
        self.assertFalse(self.w.ask('security.stats', range_key='1y')[0])

    def test_stats_raising_snapshot(self):
        """ RECHTE>KOORDINATION-84 (2): a snapshot that raises is caught as in _window (B-0318) """
        with mock.patch.object(self.sec, 'snapshot', side_effect=RuntimeError('broken')), \
                self.assertLogs(level='ERROR'):
            ok, _e, res = self.w.ask('security.stats', range_key='24h')
        self.assertTrue(ok)
        self.assertEqual(res['range'], '24h')

    def test_port_allow(self):
        with mock.patch.object(W, '_ports', return_value=[(1, 'Funk', 'KISSSER'), (2, 'AXIP', 'AXIP')]):
            ok, _e, res = self.w.ask('security.port_allow')
            self.assertTrue(ok)
            self.assertTrue(res['active'])
            self.assertEqual([r['port_id'] for r in res['ports']], [1, 2])
            self.assertEqual(res['ports'][0]['state']['global'], 'allow')
            self.eng._cfg['enabled'] = False            # not active: no state, never 'open'
            res = self.w.ask('security.port_allow')[2]
            self.assertFalse(res['active'])
            self.assertEqual([r['state'] for r in res['ports']], [None, None])


class TestLink(EngineCase):
    def _link_ask(self, link, name, **args):
        out = []
        link.query_then(name, lambda ok, error, result: out.append((ok, error, result)), **args)
        self.w.pump()
        link.poll()
        return out

    def test_plain_dicts_from_a_real_client(self):
        link = SecurityLink(self.w.client)
        self.addCleanup(link.close)
        out = self._link_ask(link, 'security.window', parts=['status', 'events'])
        self.assertEqual(len(out), 1)
        ok, _e, res = out[0]
        self.assertTrue(ok)
        self.assertIs(type(res), dict)
        self.assertIs(type(res['status']), dict)
        self.assertNotIsInstance(res['status'], MappingProxyType)
        res['status']['x'] = 1                          # the window may change its copy

    def test_once_asks_not_twice_while_one_waits(self):
        """ SECURITY-150: query_then(once=True) sends no second query while the first waits; no callback then """
        link = SecurityLink(self.w.client)
        self.addCleanup(link.close)
        out = []
        self.assertTrue(link.query_then('security.cfg', lambda *a: out.append(a), once=True))
        self.assertFalse(link.query_then('security.cfg', lambda *a: out.append(('again',) + a), once=True))
        self.assertTrue(link.pending('security.cfg'))
        self.w.pump()
        link.poll()
        self.assertEqual(len(out), 1)
        self.assertTrue(out[0][0])
        self.assertTrue(link.query_then('security.cfg', lambda *a: out.append(a), once=True))     # answered: again

    def test_no_client_refused_and_lost(self):
        out = []
        link = SecurityLink(None)
        self.assertFalse(link.query_then('security.cfg', lambda *a: out.append(a)))
        self.assertEqual(out, [])                       # never inside ask
        link.poll()
        self.assertEqual(out, [(False, NO_CORE, None)])
        clock = [0.0]
        link = SecurityLink(self.w.client, clock=lambda: clock[0])
        self.addCleanup(link.close)
        out = self._link_ask(link, 'security.window', parts=['nope'])
        self.assertFalse(out[0][0])
        out.clear()
        link.query_then('security.cfg', lambda *a: out.append(a))      # its job_done never drained: lost
        clock[0] = 1000.0
        link.poll()
        self.assertEqual(len(out), 1)
        self.assertFalse(out[0][0])
        self.assertIn(NO_ANSWER, out[0][1])


if __name__ == '__main__':
    unittest.main()
