"""KOORDINATION>BBS-296 (user): a route audit suggestion can be marked resolved. It stays away without a time limit
and comes back only with an incident NEWER than the mark (B3: a new path with the loop seen after it) or a new
basis; an old find read in again does not count. Resolved ones are not counted and never reported; the mark can be
taken back. Engine, B3, facade, storage, and the window (button, row menu, 'Show resolved'). Invented calls only."""
import time
import unittest
import unittest.mock
from types import SimpleNamespace

from core.route_audit import engine as en
from core.route_audit import rules as rl
from core.route_audit import ui_port as ra
from tests.test_route_audit_rules import _Hub, _Prov

NOW = float(int(time.time()))
H, DAY = 3600.0, 86400.0
OWN = 'MD0BBS'


def loop_path(seen, middle='MD3CCC'):
    """ origin MD5ITA, a real loop over MD4DDD (stored neighbour first) """
    flow = ['MD5ITA', 'MD4DDD', middle, 'MD4DDD', 'MD2BBB']
    return {'path': list(reversed(flow)), 'dest': 'MD5ITA', 'seen': seen}


class Base(unittest.TestCase):
    def setUp(self):
        self.now = [NOW]
        self.paths = [loop_path(NOW - 5 * DAY)]
        src = {'own': OWN, 'paths': self.paths,
               'partners': {'MD2BBB': {'configured': True, 'port_id': 1, 'last_ts': NOW - H, 'last_ok': True}}}
        self.hub = _Hub([_Prov('bbs_routes', 'bbs', [], {'kind': 'bbs', 'source': src})])
        self.hidden, self.resolved = {}, {}
        self.eng = self.engine()

    def engine(self):
        # window_days 365: the path stays within the audit window while the test moves the clock by months
        return en.RouteAuditEngine(self.hub, {'window_days': 365}, load=lambda: dict(self.hidden),
                                   save=self._put(self.hidden),
                                   load_resolved=lambda: dict(self.resolved), save_resolved=self._put(self.resolved),
                                   clock=lambda: self.now[0], rules=(('B3', 'bbs', rl.rule_b3),))

    @staticmethod
    def _put(store):
        def save(value):
            store.clear()
            store.update(value)
        return save

    def sugs(self, **kw):
        return self.eng.suggestions(force=True, **kw)

    def only(self):
        (sug,) = self.sugs()['open']
        return sug


class TestEngine(Base):
    def test_b3_incident_is_the_newest_path(self):
        self.paths.append(loop_path(NOW - DAY, middle='MD6EEE'))
        sug = self.only()
        self.assertEqual((sug.since, sug.last, sug.incident), (NOW - 5 * DAY, NOW - DAY, NOW - DAY))

    def test_resolved_stays_away_without_time_limit(self):
        sug = self.only()
        self.assertTrue(self.eng.resolve(sug))
        self.assertEqual(self.resolved[sug.id][1:], [NOW - 5 * DAY, sug.basis_sig])
        for days in (1, en.HIDE_DAYS + 1, 300):
            self.now[0] = NOW + days * DAY
            res = self.sugs(with_hidden=True, with_resolved=True)
            self.assertEqual((res['open'], res['hidden'], [s.id for s in res['resolved']], res['counts']),
                             ([], [], [sug.id], {}), days)

    def test_old_path_read_in_again_does_not_count(self):
        sug = self.only()
        self.eng.resolve(sug)
        self.paths[:] = [loop_path(NOW - 5 * DAY)]          # the same find again (lastUpdate never moves back)
        self.assertEqual(self.sugs()['open'], [])

    def test_new_incident_after_the_mark_brings_it_back(self):
        sug = self.only()
        self.eng.resolve(sug)
        self.now[0] = NOW + 2 * DAY
        self.paths.append(loop_path(NOW + DAY, middle='MD6EEE'))     # same boxes twice: same basis, newer path
        res = self.sugs(with_resolved=True)
        self.assertEqual(([s.id for s in res['open']], res['resolved']), ([sug.id], []))

    def test_the_new_path_keeps_the_basis(self):
        """ by the basis alone (as hidden) the new path would stay unseen: the incident time brings it back """
        sug = self.only()
        self.eng.resolve(sug)
        self.paths.append(loop_path(NOW + DAY, middle='MD6EEE'))
        self.assertEqual(self.only().basis_sig, sug.basis_sig)

    def test_new_basis_brings_it_back(self):
        sug = self.only()
        self.eng.resolve(sug)
        self.paths[:] = [{'path': list(reversed(['MD5ITA', 'MD7FFF', 'MD3CCC', 'MD7FFF', 'MD2BBB'])),
                          'dest': 'MD5ITA', 'seen': NOW - 5 * DAY}]
        self.assertEqual(len(self.sugs()['open']), 1)

    def test_no_incident_time_only_the_basis(self):
        sug = rl.Suggestion('X|1', 'bbs', 'B9', 't', {}, 'r', {}, 'b', 'low', basis=('X', 1))
        self.assertIsNone(sug.incident)
        self.eng.resolve(sug)
        self.assertTrue(self.eng.is_resolved(sug))
        self.assertFalse(self.eng.is_resolved(rl.Suggestion('X|1', 'bbs', 'B9', 't', {}, 'r', {}, 'b', 'low',
                                                            basis=('X', 2))))

    def test_incident_order_last_evidence_since(self):
        mk = (lambda **kw: rl.Suggestion('i', 'ax25', 'A1', 't', {}, 'r', {}, 'b', 'low', **kw))
        self.assertEqual(mk(since=1.0, evidence=[(5.0, 'k', {}), ('x', 'k', {})]).incident, 5.0)
        self.assertEqual(mk(since=1.0, last=9.0, evidence=[(5.0, 'k', {})]).incident, 9.0)
        self.assertEqual(mk(since=1.0).incident, 1.0)

    def test_unresolve_and_hidden_then_resolved(self):
        sug = self.only()
        self.eng.hide(sug)
        self.eng.resolve(sug)
        res = self.sugs(with_hidden=True, with_resolved=True)
        self.assertEqual((res['hidden'], len(res['resolved'])), ([], 1))       # resolved wins
        self.assertTrue(self.eng.unresolve(sug.id))
        self.assertFalse(self.eng.unresolve(sug.id))
        self.assertEqual(len(self.sugs(with_hidden=True)['hidden']), 1)          # hidden as before

    def test_stored_and_read_again_old_entries_ignored(self):
        sug = self.only()
        self.eng.resolve(sug)
        self.resolved['broken'] = [1, 2]                     # an entry of another form: skipped, nothing raised
        other = self.engine()
        self.assertEqual(other.suggestions(force=True)['open'], [])
        self.assertTrue(other.is_resolved(sug))

    def test_limit(self):
        with unittest.mock.patch.object(en, 'HIDDEN_MAX', 3):
            for i in range(5):
                self.now[0] = NOW + i
                self.eng.resolve(rl.Suggestion(f'X|{i}', 'bbs', 'B9', 't', {}, 'r', {}, 'b', 'low'))
        self.assertEqual(sorted(self.resolved), ['X|2', 'X|3', 'X|4'])


class TestCfg(unittest.TestCase):
    def test_resolved_kept_by_normalize_and_new(self):
        from cfg.route_audit_cfg import getNew_route_audit_cfg, normalize_route_audit_cfg
        self.assertEqual(getNew_route_audit_cfg()['resolved'], {})
        self.assertEqual(normalize_route_audit_cfg({'resolved': {'a': [1.0, None, 's']}})['resolved'],
                         {'a': [1.0, None, 's']})
        self.assertEqual(normalize_route_audit_cfg({'hidden': {}})['resolved'], {})     # old config: no key
        from cfg.schema import RUNTIME_SUBKEYS
        self.assertIn('resolved', RUNTIME_SUBKEYS['route_audit_cfg'])

    def test_round_trip_over_the_stored_config(self):
        """ an old config without 'resolved' loads; saving and loading keeps 'resolved' (get_engine's callables) """
        from cfg.popt_config import POPT_CFG
        from cfg.route_audit_cfg import CFG_KEY, normalize_route_audit_cfg
        old = POPT_CFG.get_CFG_by_key(CFG_KEY)
        self.addCleanup(POPT_CFG.set_CFG_by_key, CFG_KEY, old)
        POPT_CFG.set_CFG_by_key(CFG_KEY, normalize_route_audit_cfg({'hidden': {'h': [9.0, 's']}}))
        hub = SimpleNamespace()
        eng = en.get_engine(hub)
        sug = rl.Suggestion('B3|bbs|MD5ITA', 'bbs', 'B3', 't', {}, 'r', {}, 'b', 'low', since=1.0)
        self.assertFalse(eng.is_resolved(sug))
        self.assertTrue(eng.resolve(sug))
        stored = POPT_CFG.get_CFG_by_key(CFG_KEY)
        self.assertEqual((sorted(stored['resolved']), stored['hidden']), (['B3|bbs|MD5ITA'], {'h': [9.0, 's']}))
        again = normalize_route_audit_cfg(stored)                    # what a load / audit_set merge keeps
        self.assertEqual(again['resolved'], stored['resolved'])
        self.assertTrue(en.get_engine(SimpleNamespace()).is_resolved(sug))      # a new engine reads it back


class TestFacadeAndReport(Base):
    def setUp(self):
        super().setUp()
        self.hub.route_audit = self.eng
        self.core = SimpleNamespace(get_statistics=lambda: self.hub)

    def test_resolve_unresolve_logged(self):
        sug = self.only()
        with self.assertLogs('PoPT', level='INFO') as log:
            ra._resolve(self.core, sug.id)
        self.assertIn('marked resolved', log.output[0])
        self.assertEqual(self.sugs()['open'], [])
        with self.assertRaises(ValueError):
            ra._resolve(self.core, sug.id)                   # not open any more
        with self.assertLogs('PoPT', level='INFO'):
            ra._unresolve(self.core, sug.id)
        self.assertEqual(len(self.sugs()['open']), 1)
        with self.assertRaises(ValueError):
            ra._unresolve(self.core, sug.id)

    def test_registered_admin_local(self):
        from core.ui_port.commands import COMMANDS
        for name in ('routeaudit.resolve', 'routeaudit.unresolve'):
            self.assertEqual((COMMANDS[name].role, COMMANDS[name].local_only), ('admin', True), name)

    def test_remote_admin_yes_operator_no(self):
        """ KOORDINATION>BBS-296-FREIGABE (N172): like routeaudit.hide - a remote admin may, a remote operator not """
        from core.ui_port import net_admin
        from core.ui_port.commands import COMMANDS
        for name in ('routeaudit.resolve', 'routeaudit.unresolve'):
            entry, args = COMMANDS[name], {'id': 'B3|bbs|MD5ITA'}
            self.assertEqual(net_admin.refusal(entry, 'net', 'admin', args), '', name)
            self.assertNotEqual(net_admin.refusal(entry, 'net', 'operator', args), '', name)
            self.assertNotEqual(net_admin.refusal(entry, 'net', 'viewer', args), '', name)
            self.assertEqual(net_admin.refusal(entry, 'local', 'admin', args), '', name)
            lists = [k for k in ('NOT_A_SETTER', 'SELF_CHECKED') if 'routeaudit.hide' in getattr(net_admin, k)]
            self.assertIn(name, getattr(net_admin, lists[0]))             # in the list of routeaudit.hide

    def test_report_without_resolved(self):
        from core.route_audit import sysop_report as sr
        sug = self.only()
        self.assertTrue(sr.build([sug], OWN, lambda _c: 'en'))                 # open: reported
        self.eng.resolve(sug)
        self.assertEqual(sr.build(self.sugs()['open'], OWN, lambda _c: 'en'), [])

    def test_hub_and_stats_args(self):
        from core.statistics.stats_ui_port import ARGS
        self.assertIn('with_resolved', ARGS['suggestions'])


if __name__ == '__main__':
    unittest.main()
