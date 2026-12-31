"""PRIO 89 B: reports of the route audit to the sysops of other BBS - core/route_audit/sysop_report.py, the dialog
gui/route_audit/report_dlg.py, the facade core/route_audit/ui_port.py and the automatic run in the hub thread.
Invented calls (MD<n>xxx) only; the log goes to a temporary folder."""
import os
import shutil
import tempfile
import threading
import time
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from core.route_audit import rules as rl
from bbs.bbs_submit import is_call
from core.route_audit import sysop_report as sr
from core.route_audit import ui_port as _ra_port  # noqa: F401  registers routeaudit.*
from core.statistics.hub import StatisticsHub
from core.ui_port import LocalClient
from core.ui_port.queries import run_query
from test_route_audit_bbs import NOW, OWN, run, source, with_partner
from test_ui_port_s2_facade import Rec, cid, fake_core
from core_cfg_world import CoreCfgWorld
from ui_port_area_check import AreaContract


def loop_source():
    src = with_partner('MD5BBE', errors=3, fail_since=NOW - 48 * 3600)
    # mail from MD1AAA over MD2BBB, MD3CCC, MD5BBE, MD4DDD, MD5BBE to us (stored neighbour first, as the R: lines)
    src['paths'].append({'path': ['MD5BBE', 'MD4DDD', 'MD5BBE', 'MD3CCC', 'MD2BBB', 'MD1AAA'], 'dest': 'MD1AAA',
                         'seen': NOW - 3600})
    return src


def suggestions():
    src = loop_source()
    out = []
    for rule in (rl.rule_b1, rl.rule_b2, rl.rule_b3, rl.rule_b4, rl.rule_b5):
        out.extend(run(rule, src))
    return out


SYSOP_CALL = 'MD6SYS'
REGIO = '.#XX.DEU.EU'


def full(box):
    return box + REGIO


class FakeBBS:
    """ stand-in for DEV-BBS: pn_route(to, at) -> {ok, partner, reason, at_full} (read only), submit_user_msg """

    def __init__(self, ok=True):
        self.sent = []
        self.origins = []
        self.ok = ok
        self.pms = {'user': OWN, 'sysop': SYSOP_CALL}
        self.routes = {}            # box -> pn_route answer; default: routable over MD2BBB with a full address

    def get_pms_cfg(self):
        return dict(self.pms)

    def sysop_call(self):
        """ as BBS.sysop_call (c199dd0d0): pms 'sysop' if a valid call, else the box call """
        sysop = str(self.pms.get('sysop', '') or '').strip().upper()
        return sysop if is_call(sysop) else str(self.pms.get('user', '') or '').strip().upper()

    def pn_route(self, to, at):
        return self.routes.get(at, {'ok': True, 'partner': 'MD2BBB', 'reason': '', 'at_full': full(at)})

    def submit_user_msg(self, sender, typ, to, at, subject, body, sync=False, origin=''):
        self.sent.append((sender, typ, to, at, subject, body, sync))
        self.origins.append(origin)
        return {'ok': self.ok, 'mid': len(self.sent), 'text_key': '' if self.ok else 'bbs_err_no_route'}


class FakeUserDB:
    def get_entry(self, call, add_new=False):
        return SimpleNamespace(Language=0) if call == 'MD5BBE' else None


class TmpStore(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_rp_')
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.store = sr.ReportStore(os.path.join(self.dir, 'route_audit', 'sysop_reports.json'))


class TestBuild(unittest.TestCase):
    def test_boxes_per_rule_without_own(self):
        by_id = {s.id: s for s in suggestions()}
        b3 = next(s for s in by_id.values() if s.rule == 'B3' and 'MD1AAA' in s.id)
        self.assertEqual(sr.boxes_of(b3, OWN), ['MD1AAA', 'MD2BBB', 'MD3CCC', 'MD5BBE', 'MD4DDD'])
        b4 = by_id['B4|bbs|MD5BBE']
        self.assertEqual(sr.boxes_of(b4, OWN), ['MD5BBE'])
        self.assertEqual(sr.boxes_of(b4, 'MD5BBE'), [])                 # never to the own box
        own_loop = rl.Suggestion('B3|bbs|x', 'bbs', 'B3', 'ra_s_b3', {}, 'ra_s_b3_reason_own',
                                 {'path': f'MD1AAA > {OWN} > MD2BBB'}, 'b', 'high')
        self.assertEqual(sr.boxes_of(own_loop, OWN), ['MD1AAA', 'MD2BBB'])

    def test_text_language_path_and_lines(self):
        reports = {r['box']: r for r in sr.build(suggestions(), OWN, sr.userdb_lang(FakeUserDB()))}
        de, en = reports['MD5BBE'], reports['MD1AAA']
        self.assertEqual((de['lang'], en['lang'], de['to']), ('de', 'en', 'SYSOP@MD5BBE'))
        self.assertIn('Hallo Sysop von MD5BBE', de['text'])
        self.assertIn(f'73 de {OWN}', de['text'])
        self.assertIn('Hello sysop of MD1AAA', en['text'])
        self.assertIn('MD1AAA > MD2BBB > MD3CCC > MD5BBE > MD4DDD > MD5BBE', en['text'].replace('\n   ', ' '))
        self.assertEqual(en['subject'], f'Forward notes from {OWN}')
        for rep in reports.values():
            self.assertTrue(all(len(line) <= sr.WIDTH for line in rep['text'].splitlines()), rep['box'])
            self.assertNotIn('{', rep['text'])                           # every placeholder filled
        self.assertEqual(de['n'], len(de['ids']))

    def test_only_marked_and_only_bbs(self):
        sugs = suggestions()
        b4 = 'B4|bbs|MD5BBE'
        reports = sr.build(sugs, OWN, only_ids={b4})
        self.assertEqual([(r['box'], r['ids']) for r in reports], [('MD5BBE', [b4])])
        other = rl.Suggestion('A1|x', 'ax25', 'A1', 'ra_s_a1', {}, 'r', {}, 'b', 'low')
        self.assertEqual(sr.build([other], OWN), [])

    def test_signature_changes_with_findings(self):
        sugs = suggestions()
        self.assertEqual(sr.signature(sugs), sr.signature(list(reversed(sugs))))
        self.assertNotEqual(sr.signature(sugs), sr.signature(sugs[1:]))


class TestSendAndLog(TmpStore):
    def test_send_as_pn_to_sysop(self):
        bbs = FakeBBS()
        reports = sr.build(suggestions(), OWN)
        done = sr.send_all(bbs, reports[:2], self.store, 'manual', now=NOW)
        self.assertTrue(all(res['ok'] for _box, res in done))
        sender, typ, to, at, subject, body, sync = bbs.sent[0]
        self.assertEqual((sender, typ, to, at, sync), (SYSOP_CALL, 'P', 'SYSOP', full(reports[0]['box']), False))
        self.assertEqual(bbs.origins, ['route_audit', 'route_audit'])
        self.assertNotIn('\n', body)                                      # CR line ends like the prompt
        self.assertEqual(self.store.last(reports[0]['box']), (NOW, reports[0]['sig']))
        again = sr.ReportStore(self.store.path)                           # read back from the file
        self.assertEqual(again.last(reports[1]['box']), (NOW, reports[1]['sig']))
        self.assertEqual([e['how'] for e in again.log()], ['manual', 'manual'])

    def test_no_route_or_no_address_is_not_sent(self):
        """ DEV-BBS review: without a route the PN would stay in the outbox, without a full address the BBS
            refuses it - neither is sent, the log says why """
        bbs = FakeBBS()
        reports = sr.build(suggestions(), OWN)[:2]
        a, b = reports[0]['box'], reports[1]['box']
        bbs.routes[a] = {'ok': False, 'partner': '', 'reason': 'no partner', 'at_full': full(a)}
        bbs.routes[b] = {'ok': True, 'partner': 'MD2BBB', 'reason': '', 'at_full': ''}
        sr.add_routes(bbs, reports)
        tr = lambda key: sr.text(key, sr.LANG_DE)
        self.assertEqual(sr.route_note(reports[0], tr), 'keine Route (no partner) – wird nicht gesendet')
        self.assertEqual(sr.route_note(reports[1], tr), 'Adresse unbekannt – wird nicht gesendet')
        self.assertFalse(any(map(sr.sendable, reports)))
        done = dict(sr.send_all(bbs, reports, self.store, 'manual', now=NOW))
        self.assertEqual(bbs.sent, [])
        self.assertEqual(done[a]['error'], 'not sent: no route (no partner)')
        self.assertEqual(done[b]['error'], 'not sent: address unknown')
        self.assertEqual([e['ok'] for e in self.store.log()], [False, False])
        self.assertIsNone(self.store.last(a))
        bbs.routes.clear()
        self.assertEqual(sr.route_note(sr.add_routes(bbs, reports)[0], tr), 'über MD2BBB')

    def test_local_and_retry(self):
        """ DEV-BBS pn_route: 'local' (ok without partner) is not sent; 'retry' asks once more """
        bbs = FakeBBS()
        rep = sr.build(suggestions(), OWN)[0]
        box = rep['box']
        bbs.routes[box] = {'ok': True, 'partner': '', 'reason': 'local', 'at_full': full(box)}
        self.assertFalse(sr.send(bbs, SYSOP_CALL, rep)['ok'])
        self.assertEqual(bbs.sent, [])
        answers = [{'ok': False, 'partner': '', 'reason': 'retry', 'at_full': ''},
                   {'ok': True, 'partner': 'MD2BBB', 'reason': 'direct', 'at_full': full(box)}]
        bbs.pn_route = lambda to, at: answers.pop(0)
        self.assertTrue(sr.send(bbs, SYSOP_CALL, rep)['ok'])

    def test_bbs_without_pn_route_sends_nothing(self):
        bbs = FakeBBS()
        bbs.pn_route = None
        reports = sr.build(suggestions(), OWN)[:1]
        self.assertFalse(sr.send_all(bbs, reports, self.store, 'manual', now=NOW)[0][1]['ok'])
        self.assertEqual(bbs.sent, [])

    def test_long_report_cut_to_32k(self):
        body = ('Zeile mit Umlaut äöü ' * 4) + '\r'
        long_text = body * 2000
        for lang, mark in (('de', '[gekürzt]'), ('en', '[shortened]')):
            out = sr.fit(long_text, lang)
            self.assertLessEqual(len(out.encode('utf-8')), sr.TEXT_MAX)
            self.assertTrue(out.rstrip('\r').endswith(mark))
            out.encode('utf-8').decode('utf-8')                     # no broken character at the cut
        self.assertEqual(sr.fit('kurz\r', 'de'), 'kurz\r')
        bbs = FakeBBS()
        rep = dict(sr.build(suggestions(), OWN)[0], text=long_text)
        self.assertTrue(sr.send(bbs, SYSOP_CALL, rep)['ok'])
        self.assertLessEqual(len(bbs.sent[0][5].encode('utf-8')), sr.TEXT_MAX)

    def test_sender_is_the_sysop_call(self):
        bbs = FakeBBS()
        self.assertEqual(sr.sender_call(bbs), SYSOP_CALL)
        for bad in ('', 'NOT A CALL', 'MD6SYS-99', 'ÄÖ1X'):            # invalid sysop call: the box call
            bbs.pms['sysop'] = bad
            self.assertEqual(sr.sender_call(bbs), OWN, bad)
        bbs.pms['sysop'] = 'md7sys'
        self.assertEqual(sr.sender_call(bbs), 'MD7SYS')
        old = SimpleNamespace(get_pms_cfg=lambda: {'user': OWN, 'sysop': 'NOT A CALL'})   # BBS without sysop_call
        self.assertEqual(sr.sender_call(old), OWN)
        old = SimpleNamespace(get_pms_cfg=lambda: {'user': OWN, 'sysop': 'MD7SYS'})
        self.assertEqual(sr.sender_call(old), 'MD7SYS')

    def test_failed_send_is_logged_not_state(self):
        reports = sr.build(suggestions(), OWN)[:1]
        done = sr.send_all(FakeBBS(ok=False), reports, self.store, 'manual', now=NOW)
        self.assertEqual(done[0][1]['error'], 'bbs_err_no_route')
        self.assertIsNone(self.store.last(reports[0]['box']))
        self.assertFalse(self.store.log()[-1]['ok'])
        self.assertEqual(sr.send(None, OWN, reports[0])['error'], 'no BBS')

    def test_log_is_capped(self):
        rep = sr.build(suggestions(), OWN)[0]
        for i in range(sr.LOG_MAX + 5):
            self.store.record(rep, {'ok': True, 'mid': i}, 'auto', NOW + i)
        self.assertEqual(len(sr.ReportStore(self.store.path).log(10 ** 6)), sr.LOG_MAX)


class TestAuto(TmpStore):
    def make(self, cfg, sugs, bbs):
        clock = [NOW]
        hub = SimpleNamespace(route_audit=SimpleNamespace(suggestions=lambda: {'open': list(sugs)}))
        auto = sr.AutoReporter(self.store, clock=lambda: clock[0])

        def tick(advance):
            clock[0] += advance
            return auto.tick(hub, lambda: cfg, lambda: bbs, lambda: None)
        return tick

    def test_off_by_default_and_monthly(self):
        sugs = suggestions()
        bbs = FakeBBS()
        tick = self.make({}, sugs, bbs)
        self.assertEqual(tick(sr.FIRST_CHECK_S), [])                     # off by default
        cfg = {'report_auto': True, 'report_days': 30}
        tick = self.make(cfg, sugs, bbs)
        self.assertEqual(tick(sr.FIRST_CHECK_S - 1), [])                  # not before the first check
        first = tick(1)
        self.assertTrue(first and all(res['ok'] for _b, res in first))
        n = len(bbs.sent)
        self.assertEqual(tick(sr.AUTO_CHECK_S), [])                       # within the interval: nothing
        self.assertEqual(tick(31 * rl.DAY), [])                           # later, nothing changed: nothing
        sugs.pop()                                                        # a finding is gone: changed
        changed = tick(sr.AUTO_CHECK_S)
        self.assertTrue(changed)
        self.assertEqual(len(bbs.sent), n + len(changed))
        self.assertTrue(all(e['how'] == 'auto' for e in self.store.log()))

    def test_hidden_never_reported(self):
        src = loop_source()
        hub = StatisticsHub(None, factories=())
        from core.route_audit.engine import RouteAuditEngine
        engine = RouteAuditEngine(hub, rules=(('B4', 'bbs', lambda d, now, c: run(rl.rule_b4, src)),),
                                  clock=lambda: NOW)
        engine.collect = lambda now: {'bbs': {}}
        engine.hide(engine.suggestions()['open'][0])
        self.assertEqual(sr.build(engine.suggestions()['open'], OWN), [])

    def test_hub_asks_without_core_never(self):
        hub = StatisticsHub(None, factories=())
        hub._report_tick()                                               # no core: nothing, no error
        self.assertIsNone(hub._auto_report)


class TestRouteAuditUiPortContract(AreaContract, unittest.TestCase):
    MODULE = 'core.route_audit.ui_port'
    AREA = 'routeaudit'
    SAMPLE_ARGS = {'scope': 'all', 'boxes': ['MD5BBE']}

    def make_core(self):
        return facade_core(self)


def facade_core(test, sugs=None):
    core = fake_core()
    hub = StatisticsHub(None, factories=())
    test.addCleanup(hub.stop, 2.0)
    hub.route_audit = SimpleNamespace(suggestions=lambda force=False, with_hidden=False, with_resolved=False:
                                      {'open': list(suggestions() if sugs is None else sugs)})
    core.get_statistics = lambda: hub
    core.bbs = FakeBBS()
    core.get_bbs = lambda: core.bbs
    core.get_userDB = lambda: FakeUserDB()
    tmp = tempfile.mkdtemp(prefix='popt_rp_')
    test.addCleanup(shutil.rmtree, tmp, True)
    core.route_audit_report_store = sr.ReportStore(os.path.join(tmp, 'r.json'))
    return core


class TestFacade(unittest.TestCase):
    def setUp(self):
        self.core = facade_core(self)
        self.core.ui_tasker_thread = threading.current_thread()
        self.addCleanup(self.core.ui_jobs.stop, 2.0)

    def q(self, **args):
        return run_query(self.core, 'local', 'admin', 'routeaudit.report_preview', args,
                         client=cid(self.core, 'local', 'admin'))

    def preview(self, **args):
        end = time.monotonic() + 5.0
        while time.monotonic() < end:
            got = self.q(**args)
            if got['value'] is not None:
                return got['value']
            time.sleep(0.02)
        self.fail('no preview')

    def cmd(self, role='admin', **args):
        client = LocalClient(self.core, role=role)
        rec = Rec()
        client.subscribe(rec, kinds={'job_done'})
        client.call('routeaudit.report_send', **args)
        end = time.monotonic() + 5.0
        while time.monotonic() < end:
            self.core.ui_jobs.run_fast()
            self.core.ui_events.drain_owned()
            done = [f for k, f in rec.got if k == 'job_done']
            if done:
                return done[-1]
            time.sleep(0.01)
        self.fail('no job_done')

    def test_preview_then_send(self):
        reps = {r['box']: r for r in self.preview()}
        self.assertEqual(reps['MD5BBE']['lang'], 'de')
        self.assertEqual((reps['MD5BBE']['to'], reps['MD5BBE']['via'], reps['MD5BBE']['route_ok']),
                         ('SYSOP@' + full('MD5BBE'), 'MD2BBB', True))
        self.assertIsNone(reps['MD5BBE']['last'])
        self.assertEqual([r['box'] for r in self.preview(scope='B4|bbs|MD5BBE')], ['MD5BBE'])
        self.assertTrue(self.cmd(boxes=['MD5BBE'])['ok'])
        self.assertEqual([s[3] for s in self.core.bbs.sent], [full('MD5BBE')])
        self.assertIsNotNone({r['box']: r for r in self.preview()}['MD5BBE']['last'])

    def test_refused(self):
        # the statistics hub computes the suggestions in its own thread: wait until they are there, else every
        # command here is refused as 'not ready' (volllauf R65 27bc0d6ca under load, Testwache)
        self.preview()
        self.assertIn('no report', self.cmd(boxes=['MD9ZZZ'])['error'])  # no report for that box
        self.core.bbs.ok = False
        self.assertIn('not sent', self.cmd(boxes=['MD5BBE'])['error'])
        with self.assertRaises(Exception):
            self.cmd(role='operator', boxes=['MD5BBE'])
        with self.assertRaises(Exception):
            self.q(scope='')


class TestFacadeR58(unittest.TestCase):
    """ R58 (NETROM-128): only_ids for preview/send, routeaudit.hide / unhide - with counter-cases """

    def setUp(self):
        self.core = facade_core(self)
        self.sugs = list(suggestions())
        self.ids = [s.id for s in self.sugs]

    def preview(self, **args):
        end = time.monotonic() + 5.0
        while time.monotonic() < end:
            got = _ra_port._preview(self.core, args.pop('scope', 'all'), args.get('only_ids'))
            if got['value'] is not None:
                return got['value']
            time.sleep(0.02)
        self.fail('no preview')

    def test_only_ids(self):
        self.preview()                                          # suggestions computed
        everything = {r['box'] for r in self.preview()}
        one = [i for i in self.ids if i.endswith('MD5BBE')][:1]
        self.assertEqual({r['box'] for r in self.preview(only_ids=one)}, {'MD5BBE'})
        self.assertGreater(len(everything), 1)                  # without only_ids as before
        for bad in ([], ['x'] * 51, [5], ['no-such-id'], one + ['no-such-id']):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                _ra_port._preview(self.core, 'all', bad)
        with self.assertRaises(ValueError):                     # send refuses the whole call as well
            _ra_port._send(self.core, ['MD5BBE'], 'all', one + ['no-such-id'])
        self.assertEqual(self.core.bbs.sent, [])

    def test_hide_unhide(self):
        calls = []
        state = {'hidden': []}
        engine = SimpleNamespace(
            suggestions=lambda force=False, with_hidden=False, with_resolved=False: {
                'open': [s for s in self.sugs if s.id not in state['hidden']],
                'hidden': [s for s in self.sugs if s.id in state['hidden']]},
            hide=lambda sug, days: calls.append(('hide', sug.id, days)) or state['hidden'].append(sug.id) or True,
            unhide=lambda sid: calls.append(('unhide', sid)) or state['hidden'].remove(sid) or True)
        self.core.get_statistics().route_audit = engine
        sid = self.ids[0]
        with self.assertLogs('PoPT', 'INFO') as log:
            _ra_port._hide(self.core, sid, 7)
        self.assertIn(sid, log.output[0])
        for args in ((sid, 7), ('no-such-id', 7), (self.ids[1], 0), (self.ids[1], 366), (self.ids[1], True),
                     (self.ids[1], '7'), ('', 7)):
            with self.subTest(args=args), self.assertRaises(ValueError):
                _ra_port._hide(self.core, *args)                # already hidden, unknown, days out of range
        with self.assertRaises(ValueError):
            _ra_port._unhide(self.core, self.ids[1])            # not hidden
        _ra_port._unhide(self.core, sid)
        self.assertEqual(calls, [('hide', sid, 7), ('unhide', sid)])
        from core.ui_port.commands import COMMANDS
        self.assertEqual({COMMANDS[n].role for n in ('routeaudit.hide', 'routeaudit.unhide')}, {'admin'})
        self.assertTrue(all(COMMANDS[n].local_only for n in ('routeaudit.hide', 'routeaudit.unhide')))


class TestKann(unittest.TestCase):
    """ SECURITY>NETROM-21: K1 hold period per box for reports by hand, K2 one lock for route_audit_cfg """

    def setUp(self):
        self.core = facade_core(self)
        end = time.monotonic() + 5.0
        while _ra_port._preview(self.core, 'all', None)['value'] is None and time.monotonic() < end:
            time.sleep(0.02)
        self.ids = [s.id for s in suggestions() if s.id.endswith('MD5BBE')]

    def test_k1_box_hold_period(self):
        from core.ui_port.jobs import JobFailed
        _ra_port._send(self.core, ['MD5BBE'], 'all')
        self.assertEqual(len(self.core.bbs.sent), 1)
        for args in ((['MD5BBE'], 'all'), (['MD5BBE'], 'all', self.ids[:1])):     # again, or split by only_ids
            with self.subTest(args=args), self.assertRaisesRegex(JobFailed, 'recently sent'):
                _ra_port._send(self.core, *args)
        self.assertEqual(len(self.core.bbs.sent), 1)
        later = time.time() + _ra_port.MANUAL_GAP_S + 1
        with mock.patch('core.route_audit.ui_port.time.time', return_value=later):
            _ra_port._send(self.core, ['MD5BBE'], 'all')
        self.assertEqual(len(self.core.bbs.sent), 2)
        self.assertEqual(_ra_port.MANUAL_GAP_S, 3600.0)

    def test_k2_one_lock_for_both_ways(self):
        from core.route_audit import engine as ra_engine
        from core.routing import admin
        store = {'route_audit_cfg': {}}
        cfg = SimpleNamespace(get_CFG_by_key=lambda key: store[key],
                              set_CFG_by_key=lambda key, value: store.__setitem__(key, value),
                              save_MAIN_CFG_to_file=lambda: None)
        hub = SimpleNamespace(route_audit=None)
        with mock.patch('cfg.popt_config.POPT_CFG', cfg):
            engine = ra_engine.get_engine(hub)
            for name, work in (('audit_store', lambda: admin.audit_store({'window_days': 11})),
                               ('hidden save', lambda: engine._save({'s1': [9e9, 'sig']}))):
                with self.subTest(name):
                    done = threading.Event()
                    with ra_engine.CFG_LOCK:
                        th = threading.Thread(target=lambda: (work(), done.set()), daemon=True)
                        th.start()
                        self.assertFalse(done.wait(0.3), f'{name} wrote while the lock was held')
                    self.assertTrue(done.wait(5.0))
                    th.join(5.0)
        self.assertEqual(store['route_audit_cfg']['window_days'], 11)       # neither lost the other's change
        self.assertIn('s1', store['route_audit_cfg']['hidden'])


class TestDialog(TmpStore):
    def setUp(self):
        super().setUp()
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    CORE_RA = {'report_auto': False, 'report_days': 30, 'window_days': 12, 'hidden': {'s1': [9e9, 'sig']}}
    FILE_RA = {'report_auto': True, 'report_days': 7}

    def dialog(self, chosen='', bbs=None, owner=None):
        """ the dialog over the real facade handlers (routeaudit.report_preview / report_send, R58); the automatic
        report settings over cfg.get / cfg.set of a real LocalClient (R67, tests/core_cfg_world: the core's
        route_audit_cfg differs from the GUI computer's file) """
        from cfg.string_tab_stat import STR_TABLE_STAT
        from gui.route_audit.report_dlg import ReportDialog
        self.world = CoreCfgWorld(self, {'route_audit_cfg': dict(self.CORE_RA)},
                                  gui={'route_audit_cfg': dict(self.FILE_RA)})
        core = facade_core(self)
        core.route_audit_report_store = self.store
        core.bbs = bbs if bbs is not None else FakeBBS()
        self.asked = []

        def preview(only_ids):
            self.asked.append(only_ids)
            end = time.monotonic() + 5.0
            while True:
                got = _ra_port._preview(core, 'all', only_ids)
                if got['value'] is not None or time.monotonic() > end:
                    return got
                time.sleep(0.02)

        def send(boxes, only_ids, done):
            try:
                _ra_port._send(core, boxes, 'all', only_ids)
            except Exception as ex:     # noqa: BLE001  as the job_done of the facade
                done(False, str(ex))
                return 1
            done(True)
            return 1
        dlg = ReportDialog(self.root, lambda k: STR_TABLE_STAT[k][1], chosen, preview=preview, send=send,
                           owner=owner if owner is not None else SimpleNamespace(_root_win=self.world.main))
        dlg.update_idletasks()
        return dlg, self.world

    def test_preview_scope_and_fit(self):
        dlg, _cfg = self.dialog(chosen='B4|bbs|MD5BBE')
        self.assertEqual(dlg.scope_var.get(), 'row')
        self.assertEqual(self.asked[0], ['B4|bbs|MD5BBE'])      # the marked row as only_ids
        self.assertEqual(dlg.box_list.get(0, tk.END), ('MD5BBE',))
        self.assertIn('SYSOP@MD5BBE', dlg.info.cget('text'))
        self.assertIn('Hallo Sysop von MD5BBE', dlg.preview.get('1.0', tk.END))
        dlg.scope_var.set('all')
        dlg._fill()
        self.assertGreater(dlg.box_list.size(), 1)
        # no scrolling: the dialog fits the smallest screen (1280x720) with room for the title bar
        self.assertLessEqual(dlg.winfo_reqwidth(), 1280)
        self.assertLessEqual(dlg.winfo_reqheight(), 680)

    def test_send_after_confirm_only(self):
        bbs = FakeBBS()
        dlg, _cfg = self.dialog(bbs=bbs)
        self.assertFalse(dlg.send(all_=True, confirm=lambda text: False))
        self.assertEqual(bbs.sent, [])
        asked = []
        self.assertTrue(dlg.send(all_=False, confirm=lambda text: asked.append(text) or True))
        end = time.monotonic() + 5.0
        while dlg._busy and time.monotonic() < end:
            dlg.update()
            time.sleep(0.02)
        self.assertEqual(len(bbs.sent), 1)
        self.assertIn('SYSOP@', asked[0])
        self.assertIn('1', dlg.status.cget('text'))
        self.assertEqual(self.asked[0], None)                   # scope 'all': without only_ids

    def test_no_bbs_no_send(self):
        dlg, _cfg = self.dialog(bbs=SimpleNamespace(get_pms_cfg=lambda: {}))
        self.assertEqual(str(dlg.send_all_btn.cget('state')), 'disabled')

    def test_auto_settings_saved_in_the_core(self):
        dlg, world = self.dialog()
        self.assertTrue(world.drain(lambda: dlg.area.ready, tk_root=self.root))
        self.assertEqual((dlg.auto_var.get(), dlg.days_var.get()), (False, 30))      # the core's, not the file's
        dlg.auto_var.set(True)
        dlg.days_var.set(999)
        self.assertTrue(dlg.save_auto())
        self.assertTrue(world.drain(lambda: dlg.auto_result is not None, tk_root=self.root))
        self.assertEqual(dlg.auto_result, (True, ''))
        stored = world.core_cfg.get_CFG_by_key('route_audit_cfg')
        self.assertEqual((stored['report_auto'], stored['report_days']), (True, 365))
        self.assertEqual((stored['window_days'], stored['hidden']), (12, self.CORE_RA['hidden']))    # stay
        self.assertEqual(world.gui_cfg.get_CFG_by_key('route_audit_cfg'), self.FILE_RA)            # untouched
        self.assertFalse(dlg.auto_btn.instate(['disabled']))

    def test_auto_counter_checks(self):
        """ no client: Save off, nothing sent; the core changed the area meanwhile: refused, the core's values
        are read again - the hidden suggestion the core added is not lost """
        dlg, world = self.dialog(owner=SimpleNamespace())
        self.assertTrue(dlg.auto_btn.instate(['disabled']))
        self.assertEqual(dlg.save_auto(), 0)
        self.assertEqual(world.gui_cfg.get_CFG_by_key('route_audit_cfg'), self.FILE_RA)
        dlg.destroy()
        dlg, world = self.dialog()
        self.assertTrue(world.drain(lambda: dlg.area.ready, tk_root=self.root))
        world.core_cfg.set_CFG_by_key('route_audit_cfg', dict(self.CORE_RA, hidden={'s2': [9e9, 'x']}))
        dlg.auto_var.set(True)
        dlg.save_auto()
        self.assertTrue(world.drain(lambda: dlg.auto_result is not None, tk_root=self.root))
        self.assertFalse(dlg.auto_result[0])
        self.assertIn('StaleVersion', dlg.auto_result[1])
        self.assertTrue(world.drain(lambda: dlg.auto_btn.instate(['!disabled']), tk_root=self.root))
        self.assertFalse(dlg.auto_var.get())                                    # the core's value again
        self.assertIn('StaleVersion', dlg.status.cget('text'))      # said (this tr: the stat table only)
        dlg.auto_var.set(True)                                      # R67 (Testwache): the next Save is taken
        dlg.auto_result = None
        dlg.save_auto()
        self.assertTrue(world.drain(lambda: dlg.auto_result is not None, tk_root=self.root))
        self.assertEqual(dlg.auto_result, (True, ''))
        self.assertTrue(world.core_cfg.get_CFG_by_key('route_audit_cfg')['report_auto'])
        self.assertEqual(world.core_cfg.get_CFG_by_key('route_audit_cfg')['hidden'], {'s2': [9e9, 'x']})


if __name__ == '__main__':
    unittest.main()
