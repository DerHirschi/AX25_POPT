"""
R83 A6 stage 2 (bbs_netx.md 3.6.2): the NETX automatic mode applies B11 with limits. Every condition with its
counter test: the basis (signed runs of P delivered by P, received 7 days apart, forged R: lines, the smallest own
way), the seen days with gaps and clock jumps, the rolling limits, the save under the lock on the config as it is
(no lost update), the route check on the new config, refused saves, by hand, the self-check both ways, the undo
and its audit, switching off (newest first), restart with a missing and a broken state file, the import rule, the
facade and the window. Invented calls only.
"""
import cli  # noqa: F401  (import order)
import copy
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from bbs import bbs_netx_auto as na
from bbs import bbs_netx_auto_run as run
from bbs.bbs_fwd_reach import FwdReach

NOW = 1798761600.0              # 2027-01-01T00:00Z
DAY = 86400.0
H = 3600.0
OWN = 'MD1BBS'
P, Q, T, T2 = 'MD2BBS', 'MD3BBS', 'MD9BBS', 'MD8BBS'


def _route(target, via, hops):
    return [target, 'B', via, hops, 1, 5]


def _run(rows, received, signed=True, via=P):
    return {'gen': received, 'signed': signed, 'rows': rows, 'received': received, 'via': via}


def _rep(call=P, runs=None, targets=(T,)):
    runs = runs if runs is not None else [_run([_route(t, 'MD6BBS', 1) for t in targets], NOW - DAY, via=call),
                                          _run([_route(t, 'MD6BBS', 1) for t in targets], NOW - 9 * DAY, via=call)]
    return [{'call': call, 'routes': runs, 'links': []}]


def _paths(hops=4, seen=NOW - DAY, dest=T, via=Q):
    return [{'dest': dest, 'via': via, 'hops': hops, 'seen': seen, 'loop': False}]


def _sug(dest=T, via=P, hops=1):
    return {'dest': dest, 'via': via, 'rep_hops': hops, 'own_via': Q, 'own_hops': 4, 'gen': NOW - DAY,
            'signed': True, 'runs': 2, 'region': ''}


def _fwd(**extra):
    out = {P: {'pn_fwd_bbs_out': [], 'pn_fwd': True}, Q: {'pn_fwd_bbs_out': [], 'pn_fwd': True}}
    for call, cfg in extra.items():
        out[call].update(cfg)
    return out


class Basis(unittest.TestCase):
    def basis(self, sug=None, rep=None, paths=None, fwd=None, now=NOW):
        return na.basis(sug or _sug(), _rep() if rep is None else rep, _paths() if paths is None else paths,
                        _fwd() if fwd is None else fwd, OWN, now)

    def test_basis_holds(self):
        got = self.basis()
        self.assertEqual((got['dest'], got['via'], got['own_min']), (T, P, 4))

    def test_counter_an_unsigned_run(self):
        runs = [_run([_route(T, 'X', 1)], NOW - DAY), _run([_route(T, 'X', 1)], NOW - 9 * DAY, signed=False)]
        self.assertIsNone(self.basis(rep=_rep(runs=runs)))

    def test_counter_a_run_of_p_brought_by_another_box(self):
        runs = [_run([_route(T, 'X', 1)], NOW - DAY), _run([_route(T, 'X', 1)], NOW - 9 * DAY, via=Q)]
        self.assertIsNone(self.basis(rep=_rep(runs=runs)))

    def test_counter_runs_received_less_than_7_days_apart(self):
        runs = [_run([_route(T, 'X', 1)], NOW - DAY), _run([_route(T, 'X', 1)], NOW - 7 * DAY + 60)]
        self.assertIsNone(self.basis(rep=_rep(runs=runs)))
        runs[1]['received'] = NOW - 8 * DAY
        self.assertIsNotNone(self.basis(rep=_rep(runs=runs)))

    def test_counter_gen_does_not_count_received_does(self):
        """ P's own date (gen) may say 30 days apart: only our clock counts """
        runs = [_run([_route(T, 'X', 1)], NOW - DAY), _run([_route(T, 'X', 1)], NOW - 2 * DAY)]
        runs[1]['gen'] = NOW - 40 * DAY
        self.assertIsNone(self.basis(rep=_rep(runs=runs)))

    def test_counter_received_in_the_future_counts_as_now(self):
        runs = [_run([_route(T, 'X', 1)], NOW + 30 * DAY), _run([_route(T, 'X', 1)], NOW - 3 * DAY)]
        self.assertIsNone(self.basis(rep=_rep(runs=runs)))          # now - 3 d: not 7 days apart

    def test_counter_newer_run_older_than_30_days(self):
        runs = [_run([_route(T, 'X', 1)], NOW - 31 * DAY), _run([_route(T, 'X', 1)], NOW - 40 * DAY)]
        self.assertIsNone(self.basis(rep=_rep(runs=runs)))

    def test_counter_one_forged_long_path_does_not_raise_the_own_way(self):
        paths = _paths(hops=2) + _paths(hops=9, seen=NOW - 3600)        # the newest path is long (forged R:)
        self.assertIsNone(self.basis(paths=paths))                       # the smallest (2) counts: 2 <= 1 + 1

    def test_counter_old_and_unconfigured_ways(self):
        self.assertIsNone(self.basis(paths=_paths(seen=NOW - 31 * DAY)))
        self.assertIsNone(self.basis(paths=_paths(via='MD7BBS')))       # no partner: no own way
        self.assertIsNone(self.basis(paths=_paths(via=P)))              # over P itself: no other way
        self.assertIsNone(self.basis(paths=_paths(hops=2)))             # not 2 hops longer

    def test_counter_target_in_a_hand_rule(self):
        self.assertIsNone(self.basis(fwd=_fwd(MD3BBS={'pn_fwd_bbs_out': [T]})))
        self.assertIsNone(self.basis(fwd=_fwd(MD2BBS={'pn_fwd_bbs_out': [T]})))

    def test_counter_no_box_call(self):
        for dest in ('#HH', 'ALL', 'DL', 'MD9BBS-1', '*', OWN, Q, 'md9bbs', 'MD9BBS.#HH'):
            with self.subTest(dest=dest):
                self.assertIsNone(self.basis(sug=_sug(dest=dest), paths=_paths(dest=dest)))

    def test_counter_partner_no_connect_or_unknown(self):
        self.assertIsNone(self.basis(fwd=_fwd(MD2BBS={'noConnect': True})))
        self.assertIsNone(self.basis(sug=_sug(via='MD7BBS'), rep=_rep(call='MD7BBS')))


class SeenAndLimits(unittest.TestCase):
    KEY = na.seen_key(T, P)

    def test_seen_kept_while_found(self):
        seen = na.seen_update({}, [self.KEY], NOW, None, False)
        self.assertEqual(seen, {self.KEY: NOW})
        self.assertEqual(na.seen_update(seen, [self.KEY], NOW + H, NOW, True), {self.KEY: NOW})

    def test_counter_dropped_gap_clock_back_and_off(self):
        seen = {self.KEY: NOW - 5 * DAY}
        self.assertEqual(na.seen_update(seen, [], NOW, NOW - H, True), {})                      # not found
        self.assertEqual(na.seen_update(seen, [self.KEY], NOW, NOW - 3 * H, True), {self.KEY: NOW})   # gap
        self.assertEqual(na.seen_update(seen, [self.KEY], NOW, NOW + H, True), {self.KEY: NOW})  # clock back
        self.assertEqual(na.seen_update(seen, [self.KEY], NOW, NOW - H, False), {self.KEY: NOW})  # stage 0/1 before
        self.assertEqual(na.seen_update({self.KEY: NOW + DAY}, [self.KEY], NOW, NOW - H, True), {self.KEY: NOW})

    def ch(self, ts, state='active', partner=P, target=T, cid=1):
        return {'id': cid, 'ts': ts, 'target': target, 'partner': partner, 'state': state}

    def test_rolling_day_and_week(self):
        self.assertEqual(na.limits_ok([self.ch(NOW - 23 * H)], Q, NOW), 'day')
        self.assertEqual(na.limits_ok([self.ch(NOW - 25 * H)], Q, NOW), '')
        week = [self.ch(NOW - d * DAY, state='undone') for d in (2, 3, 6.9)]
        self.assertEqual(na.limits_ok(week, Q, NOW), 'week')                 # undone ones count too
        self.assertEqual(na.limits_ok(week[:2] + [self.ch(NOW - 7.1 * DAY)], Q, NOW), '')

    def test_counter_a_time_in_the_future_counts_as_now(self):
        self.assertEqual(na.limits_ok([self.ch(NOW + 5 * DAY)], Q, NOW), 'day')

    def test_active_with_kept_and_per_partner(self):
        old = NOW - 30 * DAY
        ten = [self.ch(old, state=('active', 'kept')[i % 2], partner=f'MD{i}AAA', target=f'MD{i}TTT', cid=i)
               for i in range(10)]
        self.assertEqual(na.limits_ok(ten, Q, NOW), 'active')
        self.assertEqual(na.limits_ok(ten[:9], Q, NOW), '')
        three = [self.ch(old, partner=P, target=f'MD{i}TTT', cid=i) for i in range(3)]
        self.assertEqual(na.limits_ok(three, P, NOW), 'partner')
        self.assertEqual(na.limits_ok(three, Q, NOW), '')
        three[0]['state'] = 'undone'
        self.assertEqual(na.limits_ok(three, P, NOW), '')

    def test_pick_order_seen_pause_open(self):
        a, b = dict(_sug(dest=T, hops=2), own_min=5), dict(_sug(dest=T2, hops=1), own_min=5)
        seen = {na.seen_key(T, P): NOW - 8 * DAY, na.seen_key(T2, P): NOW - 8 * DAY}
        self.assertEqual(na.pick([a, b], seen, [], {}, NOW)['dest'], T2)              # fewest hops first
        self.assertEqual(na.pick([a, b], seen, [], {T2: NOW + DAY}, NOW)['dest'], T)  # paused
        self.assertEqual(na.pick([a, b], seen, [self.ch(NOW - 30 * DAY, target=T2, state='kept')], {}, NOW)['dest'], T)
        seen[na.seen_key(T, P)] = NOW - 6 * DAY
        self.assertIsNone(na.pick([a], seen, [], {}, NOW))                            # 7 days not yet


class SelfCheck(unittest.TestCase):
    def ch(self, base=0.1):
        return {'id': 1, 'ts': NOW - 8 * DAY, 'target': T, 'partner': P, 'state': 'active', 'base': base}

    def test_worse_undoes_else_kept(self):
        self.assertEqual(na.self_check(self.ch(), NOW, (10, 3)), ('undo', 'worse'))    # 0.3 > 0.1*1.5+0.05
        self.assertEqual(na.self_check(self.ch(), NOW, (10, 2)), ('keep', ''))         # 0.2 = 0.2
        self.assertEqual(na.self_check(self.ch(None), NOW, (10, 1)), ('undo', 'worse'))  # no base: 0

    def test_counter_waits_before_7_days_and_for_6_tried_hours(self):
        c = self.ch()
        c['ts'] = NOW - 6 * DAY
        self.assertEqual(na.self_check(c, NOW, (50, 50)), ('', ''))
        self.assertEqual(na.self_check(self.ch(), NOW, (5, 5)), ('', ''))
        c['ts'] = NOW - 14 * DAY
        self.assertEqual(na.self_check(c, NOW, (5, 5)), ('keep', ''))

    def test_reach_tried(self):
        reach = FwdReach(persist=False, clock=lambda: NOW)
        for i in range(8):
            reach.note(P, i % 2 == 0, 'r', ts=NOW - (i + 1) * H)
        reach.note(P, False, 'r', ts=NOW - 10 * DAY)
        self.assertEqual(reach.tried(P, NOW - DAY, NOW, now=NOW), (8, 4))
        self.assertEqual(reach.tried(P, NOW - 11 * DAY, NOW - 9 * DAY, now=NOW), (1, 1))


class StateFile(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = os.path.join(self.dir, na.FILE_NAME)

    def test_round_trip_and_clean(self):
        s = na.AutoState(self.dir)
        self.assertEqual(s.load_status, 'missing')
        s.update({'s2_on': True, 'check_ts': NOW, 'seen': {f'{T}>{P}': NOW, 'bad': NOW, 'X>Y': 'x'},
                  'pauses': {T: NOW + DAY, 'no call': 1.0}, 'refused': {T2: [1, NOW, NOW], 'MD7BBS': 'x'},
                  'changes': [{'id': 1, 'ts': NOW, 'target': T, 'partner': P, 'state': 'active', 'base': 0.2},
                              {'id': 2, 'ts': NOW, 'target': 'x y', 'partner': P, 'state': 'active'},
                              {'id': True, 'ts': NOW, 'target': T, 'partner': P, 'state': 'active'},
                              {'id': 3, 'ts': NOW, 'target': T, 'partner': P, 'state': 'gone'}],
                  'next_id': 2, 'evil': 'x'})
        self.assertTrue(s.save())
        self.assertEqual(oct(os.stat(self.path).st_mode & 0o777), '0o600')
        again = na.AutoState(self.dir)
        data = again.data()
        self.assertEqual(again.load_status, 'ok')
        self.assertEqual(data['seen'], {f'{T}>{P}': NOW})
        self.assertEqual(list(data['pauses']), [T])
        self.assertEqual(list(data['refused']), [T2])
        self.assertEqual([c['id'] for c in data['changes']], [1])
        self.assertNotIn('evil', data)

    def test_broken_file_set_aside(self):
        with open(self.path, 'w') as f:
            f.write('{broken')
        with self.assertLogs(na.BBS_LOG, 'WARNING'):
            s = na.AutoState(self.dir)
        self.assertEqual((s.load_status, s.data()), ('broken', {}))
        self.assertTrue(os.path.exists(self.path + '.bad'))
        with open(self.path, 'w') as f:
            json.dump([1, 2], f)
        with self.assertLogs(na.BBS_LOG, 'WARNING'):
            self.assertEqual(na.AutoState(self.dir).load_status, 'broken')

    def test_trim_keeps_open_ones(self):
        changes = [{'id': i, 'ts': NOW + i, 'state': 'undone' if i < 45 else 'active'} for i in range(60)]
        out = na.trim(changes)
        self.assertEqual(len(out), na.STORED_MAX)
        self.assertEqual(sum(1 for c in out if c['state'] == 'active'), 15)
        self.assertNotIn(0, [c['id'] for c in out])


class FakeCfg:
    """ POPT_CFG for the save path: the BBS config only """
    def __init__(self, cfg):
        self.cfg = cfg
        self.saves = 0

    def get_BBS_cfg(self):
        return self.cfg

    def set_BBS_cfg(self, cfg):
        self.cfg = cfg

    def request_save(self):
        self.saves += 1


def _fake_route_why(self, target):
    """ route_why_box of the box it is called on: the BBS rule wins, else Q """
    for call, cfg in self._fwd_cfg.items():
        if target in (cfg or {}).get('pn_fwd_bbs_out') or ():
            return {'partner': call}
    return {'partner': Q}


class Box(unittest.TestCase):
    """ the stage 2 check on a BBS without __init__: config, reach, queue and the route data faked """
    def setUp(self):
        from bbs.bbs_main import BBS
        self.cfg = FakeCfg({'user': OWN, 'route_auto': 2, 'fwd_bbs_cfg': _fwd()})
        self.audit = mock.Mock()
        for target, new in (('bbs.bbs_main.POPT_CFG', self.cfg), ('cfg.popt_config.POPT_CFG', self.cfg)):
            p = mock.patch(target, new)
            p.start()
            self.addCleanup(p.stop)
        patches = [mock.patch('bbs.bbs_cfg_check.prepare', side_effect=lambda c, _p: (True, [], [], c)),
                   mock.patch('core.security.get_security', return_value=mock.Mock(audit=self.audit)),
                   mock.patch.object(BBS, 'route_why_box', _fake_route_why),
                   mock.patch('bbs.bbs_share_audit.audit'), mock.patch('bbs.bbs_main.bbs_swap.audit')]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        b = self.b = BBS.__new__(BBS)
        b._pms_cfg = self.cfg.cfg
        b._fwd_cfg = self.cfg.cfg['fwd_bbs_cfg']
        b._service_persist = False
        b._fwd_connections = {}
        b._logTag = ''
        b.set_pms_cfg = mock.Mock()
        b.send_sysop_msg = mock.Mock()
        b._fwd_BBS_q = {}
        b.get_bbsQ_vars = lambda: b._fwd_BBS_q
        self.reach = FwdReach(persist=False, clock=lambda: NOW)
        b._fwd_reach = self.reach
        self.rep, self.paths = _rep(), _paths()
        b.netx_auto_inputs = self.inputs

    def inputs(self, now):
        partners = {P: {'configured': True}, Q: {'configured': True}}
        res = {'own': OWN, 'pairs': [{'dest': T, 'via': Q, 'hops': 4, 'seen': NOW - DAY, 'configured': True,
                                      'state': 'ok', 'region': ''}],
               'partners': partners, 'paths': self.paths}
        return {'reported': self.rep}, res

    def state(self):
        return self.b.get_netx_auto_state()

    def seen_for(self, days=8, key=None, now=NOW):
        data = self.state().data()
        data.update(s2_on=True, check_ts=now - H, seen={key or na.seen_key(T, P): now - days * DAY})
        self.state().update(data)

    def check(self, now=NOW, stage=2):
        with mock.patch.object(na, 'working', return_value=lambda call: True):
            return run.check(self.b, stage, now)

    def rules(self, call=P):
        return self.cfg.cfg['fwd_bbs_cfg'][call]['pn_fwd_bbs_out']

    def audits(self):
        return [(c[0][1], c[1]) for c in self.audit.call_args_list]

    def made(self):
        self.seen_for()
        self.assertEqual(self.check(), 1)
        return self.state().data()['changes'][-1]

    # ---------------------------------------------------------------- apply
    def test_change_made_with_audit_pn_and_base(self):
        for i in range(10):
            self.reach.note(P, i % 5 != 0, 'r', ts=NOW - (i + 1) * H)
        c = self.made()
        self.assertEqual(self.rules(), [T])
        self.assertEqual((c['target'], c['partner'], c['state'], c['base']), (T, P, 'active', 0.2))
        self.assertEqual(self.audits(), [('bbs_route_auto_set', {'id': '1', 'target': T, 'partner': P})])
        topic, text = self.b.send_sysop_msg.call_args[0]
        self.assertEqual(topic, 'NETX: route changed')
        self.assertIn('Automatic changes ...', text)
        self.assertEqual(self.b.route_auto_changes()[0]['target'], T)
        self.assertEqual(self.b.netx_state.__name__, 'netx_state')

    def test_counter_first_check_only_starts_the_days(self):
        self.assertEqual(self.check(), 0)
        self.assertEqual(self.state().data()['seen'], {na.seen_key(T, P): NOW})
        self.assertEqual(self.check(NOW + H), 0)
        self.assertEqual(self.check(NOW + 4 * H), 0)                       # a gap of 3 h: anew
        self.assertEqual(self.state().data()['seen'], {na.seen_key(T, P): NOW + 4 * H})
        self.assertEqual(self.rules(), [])
        self.audit.assert_not_called()

    def test_counter_route_check_picks_another_refused_three_times_pauses(self):
        with mock.patch.object(run, 'dry_partner', return_value=Q):
            for i in range(3):
                self.seen_for(now=NOW + i * H)
                with self.assertLogs(na.BBS_LOG, 'INFO') if i == 0 else mock.patch.object(run.BBS_LOG, 'info'):
                    self.assertEqual(self.check(NOW + i * H), 0)
        data = self.state().data()
        self.assertEqual(self.rules(), [])
        self.assertIn(T, data['pauses'])
        self.assertNotIn(T, data.get('refused', {}))
        self.assertEqual(data.get('changes', []), [])

    def test_counter_alter_path_pn_off_no_connect(self):
        for extra in ({'pn_fwd_alter_path': True}, {'pn_fwd': False}):
            with self.subTest(extra=extra):
                self.cfg.cfg['fwd_bbs_cfg'][P].update(extra)
                self.seen_for()
                with mock.patch.object(run.BBS_LOG, 'info'):
                    self.assertEqual(self.check(), 0)
                self.assertEqual(self.rules(), [])
                self.cfg.cfg['fwd_bbs_cfg'][P] = {'pn_fwd_bbs_out': [], 'pn_fwd': True}

    def test_dry_run_reads_the_new_config_the_box_untouched(self):
        new = copy.deepcopy(self.cfg.cfg)
        new['fwd_bbs_cfg'][P]['pn_fwd_bbs_out'] = [T]
        self.assertEqual(run.dry_partner(self.b, new, T), P)
        self.assertEqual(run.dry_partner(self.b, self.cfg.cfg, T), Q)
        self.assertIs(self.b._fwd_cfg, self.cfg.cfg['fwd_bbs_cfg'])

    def test_counter_sysop_save_in_between_no_lost_update(self):
        """ the sysop sets T at Q after the route data was read: the change is not written over it """
        self.seen_for()

        def inputs(now):
            got = self.inputs(now)
            fwd = copy.deepcopy(self.cfg.cfg)
            fwd['fwd_bbs_cfg'][Q]['pn_fwd_bbs_out'] = [T]
            fwd['fwd_bbs_cfg'][Q]['note'] = 'sysop'
            self.cfg.cfg = fwd
            return got
        self.b.netx_auto_inputs = inputs
        with mock.patch.object(run.BBS_LOG, 'info'):
            self.assertEqual(self.check(), 0)
        self.assertEqual((self.rules(P), self.rules(Q)), ([], [T]))
        self.assertEqual(self.cfg.cfg['fwd_bbs_cfg'][Q]['note'], 'sysop')

    def test_counter_refused_save(self):
        self.seen_for()
        with mock.patch('bbs.bbs_cfg_check.prepare', return_value=(False, ['bbs_err_x'], [], None)), \
                self.assertLogs(na.BBS_LOG, 'INFO'):
            self.assertEqual(self.check(), 0)
        self.assertEqual(self.state().data()['refused'][T][0], 1)
        self.assertEqual(self.cfg.saves, 0)

    def test_limits_hold_the_second_change_a_day(self):
        self.rep = _rep(targets=(T, T2))
        self.paths = _paths() + _paths(dest=T2)
        data = self.state().data()
        data.update(s2_on=True, check_ts=NOW - H,
                    seen={na.seen_key(T, P): NOW - 8 * DAY, na.seen_key(T2, P): NOW - 8 * DAY})
        self.state().update(data)
        with mock.patch.object(run, '_candidates', return_value=(
                [dict(_sug(dest=T), own_min=4), dict(_sug(dest=T2), own_min=4)], self.rep)):
            self.assertEqual(self.check(), 1)
            self.assertEqual(self.check(NOW + H), 0)                         # 1 a day
            self.assertEqual(self.check(NOW + 2 * H), 0)
            data = self.state().data()
            data.update(check_ts=NOW + 25 * H - H)
            self.state().update(data)
            self.assertEqual(self.check(NOW + 25 * H), 1)
        self.assertEqual(sorted(self.rules()), sorted([T, T2]))

    def test_pending_forward_session(self):
        self.b._fwd_connections = {'x': 1}
        self.seen_for()
        with self.assertLogs(na.BBS_LOG, 'INFO') as logs:
            self.assertEqual(self.check(), 1)
        self.assertIn('the reinit waits', ''.join(logs.output))
        self.assertEqual(self.rules(), [T])

    # ---------------------------------------------------------------- after the change
    def test_changed_by_hand(self):
        self.made()
        self.cfg.cfg['fwd_bbs_cfg'][P]['pn_fwd_bbs_out'] = []
        with mock.patch.object(run, '_candidates', return_value=([], [])):
            self.check(NOW + H)
        self.assertEqual(self.state().data()['changes'][0]['state'], 'by_hand')
        self.audit.reset_mock()
        self.check(NOW + 2 * H, stage=0)                                     # switch-off leaves it alone
        self.audit.assert_not_called()

    def test_self_check_stuck_mail_undoes(self):
        self.made()
        self.b._fwd_BBS_q = {P: {'bbs_fwd_q': {'1': {'flag': 'F', 'to_bbs': f'{T}.#HH.DEU.EU'}}}}
        with mock.patch.object(run, '_candidates', return_value=([], [])):
            for h in range(1, 24):
                self.check(NOW + h * H)
            self.assertEqual(self.state().data()['changes'][0]['state'], 'active')
            self.check(NOW + 24 * H)
        c = self.state().data()['changes'][0]
        self.assertEqual((c['state'], c['reason'], c['by']), ('undone', 'stuck', 'self_check'))
        self.assertEqual(self.rules(), [])
        self.assertIn(T, self.state().data()['pauses'])
        self.assertIn(('bbs_route_auto_undo', {'id': '1', 'target': T, 'partner': P, 'by': 'self_check'}),
                      self.audits())
        self.assertEqual(self.b.send_sysop_msg.call_args[0][0], 'NETX: route taken back')

    def test_counter_stuck_counts_only_with_the_window_open(self):
        self.made()
        self.b._fwd_BBS_q = {P: {'bbs_fwd_q': {'1': {'flag': 'F', 'to_bbs': T}}}}
        with mock.patch.object(run, '_candidates', return_value=([], [])), \
                mock.patch.object(run.fwd_window, 'conn_open', return_value=False):
            for h in range(1, 30):
                self.check(NOW + h * H)
        self.assertEqual(self.state().data()['changes'][0]['state'], 'active')

    def test_self_check_after_7_days_both_ways(self):
        for worse in (True, False):
            with self.subTest(worse=worse):
                self.setUp()
                self.made()
                for i in range(10):
                    self.reach.note(P, not worse, 'r', ts=NOW + DAY + i * H)
                with mock.patch.object(run, '_candidates', return_value=([], [])):
                    data = self.state().data()
                    data['check_ts'] = NOW + 8 * DAY - H
                    self.state().update(data)
                    self.check(NOW + 8 * DAY)
                c = self.state().data()['changes'][0]
                self.assertEqual(c['state'], 'undone' if worse else 'kept')
                self.assertEqual(self.rules(), [] if worse else [T])

    # ---------------------------------------------------------------- undo, switch-off, restart
    def test_undo_by_the_sysop(self):
        self.made()
        self.assertEqual(self.b.route_auto_undo(1), {'ok': True, 'state': 'undone', 'error': ''})
        self.assertEqual(self.rules(), [])
        self.assertIn(('bbs_route_auto_undo', {'id': '1', 'target': T, 'partner': P, 'by': 'sysop'}), self.audits())
        self.assertEqual(self.b.route_auto_undo(1)['error'], 'not_open')
        self.assertEqual(self.b.route_auto_undo(99)['error'], 'unknown')

    def test_counter_undo_when_the_rule_changed(self):
        self.made()
        self.cfg.cfg['fwd_bbs_cfg'][Q]['pn_fwd_bbs_out'] = [T]
        with mock.patch.object(run.BBS_LOG, 'info'):
            self.assertEqual(self.b.route_auto_undo(1), {'ok': False, 'state': 'by_hand', 'error': 'by_hand'})
        self.assertEqual((self.rules(P), self.rules(Q)), ([T], [T]))

    def test_switch_off_takes_back_newest_first(self):
        self.made()
        data = self.state().data()
        data['changes'][0]['ts'] = NOW - 2 * DAY
        self.state().update(data)
        self.cfg.cfg['fwd_bbs_cfg'][Q]['pn_fwd_bbs_out'] = []
        with mock.patch.object(run, '_candidates', return_value=([dict(_sug(dest=T2, via=Q), own_min=4)], [])):
            data = self.state().data()
            data['seen'][na.seen_key(T2, Q)] = NOW - 8 * DAY
            self.state().update(data)
            self.assertEqual(self.check(NOW + H), 1)
        self.assertEqual(self.rules(Q), [T2])
        self.audit.reset_mock()
        self.assertEqual(self.check(NOW + 2 * H, stage=1), 2)
        self.assertEqual([d['target'] for _a, d in self.audits()], [T2, T])
        self.assertEqual((self.rules(P), self.rules(Q)), ([], []))
        self.assertEqual(self.b.send_sysop_msg.call_args[0][0], 'NETX: routes taken back')
        self.assertFalse(self.state().data().get('s2_on'))
        self.assertEqual(self.check(NOW + 3 * H, stage=1), 0)

    def test_stage_change_checks_at_once(self):
        self.b._netx_auto_next = NOW + H
        new = copy.deepcopy(self.cfg.cfg)
        new['route_auto'] = 1
        self.assertEqual(self.b.apply_cfg(new)[0], True)
        self.assertEqual(self.b._netx_auto_next, 0)
        self.b._netx_auto_next = NOW + H
        self.b.apply_cfg(copy.deepcopy(new))
        self.assertEqual(self.b._netx_auto_next, NOW + H)

    def test_restart_and_lost_files(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        self.b._netx_auto_state = na.AutoState(folder)
        self.made()
        self.b._netx_auto_state = again = na.AutoState(folder)
        self.assertEqual([c['target'] for c in again.data()['changes']], [T])
        self.b.send_sysop_msg.reset_mock()
        with mock.patch.object(run, '_candidates', return_value=([], [])):
            self.check(NOW + H)
        self.b.send_sysop_msg.assert_not_called()                       # a good file: no PN
        for broken in (False, True):
            with self.subTest(broken=broken):
                path = os.path.join(folder, na.FILE_NAME)
                if broken:
                    with open(path, 'w') as f:
                        f.write('{x')
                else:
                    os.remove(path)
                with mock.patch.object(run.BBS_LOG, 'warning'), mock.patch.object(na.BBS_LOG, 'warning'):
                    self.b._netx_auto_state = na.AutoState(folder)
                self.b.__dict__.pop('_netx_auto_lost_told', None)
                self.b.send_sysop_msg.reset_mock()
                with mock.patch.object(run, '_candidates', return_value=([], [])):
                    self.check(NOW + 2 * H)
                topic, text = self.b.send_sysop_msg.call_args[0]
                self.assertEqual(topic, 'NETX: automatic changes lost')
                self.assertIn('broken' if broken else 'missing', text)

    def test_counter_lost_file_at_stage_1_no_pn(self):
        self.state().load_status = 'missing'
        self.check(stage=1)
        self.b.send_sysop_msg.assert_not_called()


class ReviewFixes(Box):
    """ the review of A6 stage 2 (F1 to F8): every finding with its counter test """
    def test_f1_saved_stage_wins_over_the_box_copy(self):
        self.seen_for()
        self.cfg.cfg = dict(self.cfg.cfg, route_auto=0)                  # saved 0, the box copy still says 2
        self.assertEqual(run.saved_stage(), 0)
        self.assertEqual(self.b.netx_auto_stage(), 2)
        self.assertEqual(self.check(), 0)                                 # a stale stage 2 sets nothing
        self.assertEqual(self.rules(), [])
        self.assertEqual(self.state().data().get('refused', {}), {})      # not a refusal of the target

    def test_f1_task_reads_the_saved_stage(self):
        self.made()
        self.cfg.cfg = dict(self.cfg.cfg, route_auto=0)
        self.b._netx_auto_next = 0
        with mock.patch.object(na, 'working', return_value=lambda call: True):
            self.assertEqual(self.b._netx_auto_task(NOW + H), 1)          # switched off: taken back at once
        self.assertEqual(self.rules(), [])

    def test_f2_by_hand_pauses_the_target(self):
        self.made()
        self.cfg.cfg['fwd_bbs_cfg'][P]['pn_fwd_bbs_out'] = []
        with mock.patch.object(run, '_candidates', return_value=([], [])):
            self.check(NOW + H)
        self.assertGreater(self.state().data()['pauses'][T], NOW + 29 * DAY)
        cands = [dict(_sug(), own_min=4)]
        data = self.state().data()
        data['seen'] = {na.seen_key(T, P): NOW - 9 * DAY}
        self.state().update(data)
        with mock.patch.object(run, '_candidates', return_value=(cands, [])):
            self.assertEqual(self.check(NOW + 8 * DAY), 0)                # not set again a week later
        self.assertEqual(self.rules(), [])

    def test_f3_no_change_when_the_state_cannot_be_saved(self):
        self.seen_for()
        with mock.patch.object(type(self.state()), 'save', return_value=False):
            self.assertEqual(self.check(), 0)
            self.check(NOW + H)
        self.assertEqual(self.rules(), [])
        topics = [c[0][0] for c in self.b.send_sysop_msg.call_args_list]
        self.assertEqual(topics, ['NETX: state not saved'])               # once a day

    def test_f3_a_failure_after_the_write_keeps_the_change(self):
        self.seen_for()
        with mock.patch.object(self.reach, 'tried', side_effect=RuntimeError('db locked')):
            self.assertEqual(self.check(), 1)
        c = self.state().data()['changes'][-1]
        self.assertEqual((c['target'], c['state'], c['base']), (T, 'active', None))
        self.assertEqual(self.rules(), [T])
        with mock.patch.object(run, '_self_checks', return_value=[]), \
                mock.patch.object(run, '_candidates', side_effect=RuntimeError('db locked')):
            self.state().update(dict(self.state().data(), pauses={T2: NOW + DAY}))
            with self.assertRaises(RuntimeError):
                self.check(NOW + H)
        self.assertEqual(self.state().data()['changes'][-1]['id'], c['id'])   # still in the list after a raise

    def test_f4_parallel_saves_leave_one_good_file(self):
        import json
        import os
        import tempfile
        import threading
        folder = tempfile.mkdtemp()
        self.addCleanup(__import__('shutil').rmtree, folder, True)
        st = na.AutoState(folder)
        threads = [threading.Thread(target=lambda i=i: [st.set('pn_ts', NOW + i) or st.save() for _ in range(20)])
                   for i in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sorted(os.listdir(folder)), [na.FILE_NAME])
        with open(os.path.join(folder, na.FILE_NAME), encoding='utf-8') as f:
            self.assertIn('pn_ts', json.load(f))
        self.assertEqual(oct(os.stat(os.path.join(folder, na.FILE_NAME)).st_mode & 0o777), '0o600')

    def test_f5_failed_undo_told_once_a_day(self):
        self.made()
        self.b.send_sysop_msg.reset_mock()
        with mock.patch('bbs.bbs_cfg_check.prepare', return_value=(False, ['port'], [], None)):
            self.check(NOW + H, stage=0)
            self.check(NOW + 2 * H, stage=0)
            self.check(NOW + H + DAY + 1, stage=0)
        topics = [c[0][0] for c in self.b.send_sysop_msg.call_args_list]
        self.assertEqual(topics, ['NETX: routes not taken back'] * 2)
        self.assertIn(f'{T} over {P}', self.b.send_sysop_msg.call_args[0][1])
        self.assertEqual(self.rules(), [T])
        self.check(NOW + 2 * DAY, stage=0)                                # the save path works again
        self.assertEqual(self.rules(), [])

    def test_f6_wp_note_under_the_save_lock(self):
        from bbs import bbs_wp_link
        lock = mock.Mock()
        lock.acquire.return_value = True
        bbs_wp_link._save_note(lock)
        lock.acquire.assert_called_once()
        lock.release.assert_called_once()
        self.assertIs(self.cfg.cfg[bbs_wp_link.NOTE_KEY], True)
        busy = mock.Mock()
        busy.acquire.return_value = False
        with self.assertLogs(na.BBS_LOG, 'WARNING'):
            bbs_wp_link._save_note(busy)
        busy.release.assert_not_called()

    def test_f8_zero_hops_never_count(self):
        self.assertIsNone(na.basis(_sug(hops=0), _rep(), _paths(), _fwd(), OWN, NOW))
        self.assertIsNotNone(na.basis(_sug(), _rep(), _paths(), _fwd(), OWN, NOW))


class ImportRule(unittest.TestCase):
    def test_int_rule(self):
        from cfg.cfg_transfer import _route_auto_never_applied
        for local, file, want in ((0, 2, 1), (1, 2, 1), (2, 2, 2), (None, 2, 1), (2, 0, 0), (0, 1, 1), (2, 1, 1),
                                  (True, 2, 1)):
            with self.subTest(local=local, file=file):
                kept, new = [], {'route_auto': file}
                _route_auto_never_applied({} if local is None else {'route_auto': local}, new, kept)
                self.assertEqual(new['route_auto'], want)
                self.assertEqual(kept, ['bbs_main.route_auto'] if file != want else [])

    def test_stage_and_compat(self):
        from bbs.bbs_cfg_compat import NEW_KEYS, new_key
        self.assertEqual(NEW_KEYS['route_auto']['values'], (0, 1, 2))
        self.assertEqual(new_key({'route_auto': 2}, 'route_auto'), 2)
        self.assertEqual([na.stage(v) for v in (0, 1, 2, 3, True)], [0, 1, 2, 0, 0])


class Facade(unittest.TestCase):
    def test_role_and_args(self):
        import bbs.bbs_ui_port_settings  # noqa: F401
        from core.ui_port.commands import COMMANDS
        cmd = COMMANDS['bbs.route_auto_undo']
        self.assertEqual((cmd.role, cmd.local_only), ('admin', False))

    def test_bad_ids_refused(self):
        from bbs.bbs_ui_port_settings import _route_auto_undo
        from core.ui_port.jobs import JobFailed
        core = mock.Mock()
        for bad in (0, -1, True, '1', None):
            with self.subTest(bad=bad), self.assertRaises(JobFailed):
                _route_auto_undo(core, bad)


class Model(unittest.TestCase):
    def tr(self, key):
        return key

    def test_rows_and_texts(self):
        from gui.bbs_gui.bbs_settings import auto_changes_model as am
        rows = am.changes_of({'auto_changes': [
            {'id': 2, 'ts': NOW, 'target': T, 'partner': P, 'state': 'undone', 'reason': 'stuck'},
            {'id': True, 'state': 'active'}, {'id': 3, 'state': 'nope'}, 'x']})
        self.assertEqual([r['id'] for r in rows], [2])
        self.assertEqual(am.row_values(rows[0], self.tr)[3], 'bbs_ac_st_undone (bbs_ac_why_stuck)')
        self.assertEqual(am.changes_of(None), [])
        self.assertEqual(am.undo_text(('ok', {'ok': True}), self.tr), 'bbs_ac_undone')
        self.assertEqual(am.undo_text(('ok', {'ok': False, 'error': 'by_hand'}), self.tr), 'bbs_ac_err_by_hand')
        self.assertEqual(am.undo_text(('ok', {'ok': False, 'error': 'evil'}), self.tr), 'bbs_ac_err_failed')
        self.assertEqual(am.undo_text(('err', 'x'), self.tr), 'bbs_ac_err_failed')

    def test_box_keys_third_value_asks(self):
        from gui.bbs_gui.bbs_settings import box_keys_model as bm
        self.assertEqual([bm.choice_index('route_auto', v) for v in (0, 1, 2, 3, True)], [0, 1, 2, 0, 0])
        self.assertEqual(bm.check_form({'route_auto': 2}), [])
        self.assertIn(('route_auto', 2), bm.ASK_FIRST)

    def test_texts_in_11_languages(self):
        from cfg.string_tab_netx_auto import STR_TABLE_NETX_AUTO
        for key, texts in STR_TABLE_NETX_AUTO.items():
            with self.subTest(key=key):
                self.assertEqual(len(texts), 11)
                self.assertTrue(all(t.strip() for t in texts))
        for i in range(11):
            self.assertIn('{target}', STR_TABLE_NETX_AUTO['bbs_ac_undo_ask'][i])


class Window(unittest.TestCase):
    """ the dialog 'Exchange / reroute ...' (third value asks) and 'Automatic changes ...' (Tk) """
    def setUp(self):
        import tkinter as tk
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            raise unittest.SkipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        from gui.bbs_gui.bbs_settings.bbs_link import Request
        self.link = mock.Mock()
        answer = Request()
        answer.finish(True, '', {'auto_changes': [
            {'id': 2, 'ts': NOW, 'target': T2, 'partner': P, 'state': 'active', 'reason': 'b11'},
            {'id': 1, 'ts': NOW - DAY, 'target': T, 'partner': P, 'state': 'undone', 'reason': 'stuck'}]})
        self.link.query_then.return_value = answer
        done = Request()
        done.finish(True, '', {'ok': True, 'state': 'undone', 'error': ''})
        self.link.request.return_value = done

    def box(self, value=1):
        from gui.bbs_gui.bbs_settings.guiBBS_BoxKeys import BBSBoxKeysDialog
        tab = __import__('tkinter').ttk.Frame(self.root)
        cfg = {'route_auto': value}
        dlg = BBSBoxKeysDialog(tab, cfg, lambda k: k, link=self.link)
        self.addCleanup(lambda: dlg.winfo_exists() and dlg.close())
        return dlg, cfg

    def pick(self, dlg, index):
        dlg._vars['route_auto'].set(dlg._choices['route_auto'][index])
        return dlg._chosen('route_auto', dlg._cfg.get('route_auto'))

    def test_third_value_asks_no_goes_back(self):
        dlg, cfg = self.box()
        with mock.patch('gui.bbs_gui.bbs_settings.guiBBS_BoxKeys.messagebox.askyesno', return_value=False) as ask:
            self.assertFalse(self.pick(dlg, 2))
        self.assertIn('bbs_bk_route_auto_warn', ask.call_args[0])
        self.assertEqual(dlg.form_now()['route_auto'], 1)
        with mock.patch('gui.bbs_gui.bbs_settings.guiBBS_BoxKeys.messagebox.askyesno', return_value=True):
            self.assertTrue(self.pick(dlg, 2))
        self.assertTrue(dlg.ok())
        self.assertEqual(cfg['route_auto'], 2)

    def test_counter_no_question_when_stored_2_or_lower(self):
        dlg, _cfg = self.box(2)
        with mock.patch('gui.bbs_gui.bbs_settings.guiBBS_BoxKeys.messagebox.askyesno') as ask:
            self.assertTrue(self.pick(dlg, 1))
            self.assertTrue(self.pick(dlg, 2))
            self.assertTrue(self.pick(dlg, 0))
        ask.assert_not_called()

    def test_auto_changes_list_and_undo(self):
        dlg, _cfg = self.box(2)
        win = dlg.open_auto_changes()
        self.assertIs(dlg.open_auto_changes(), win)
        self.assertEqual(win._tree.get_children(), ('2', '1'))
        self.assertIn('disabled', win._btn_undo.state())
        win._tree.selection_set('1')
        win.update()
        self.assertIn('disabled', win._btn_undo.state())                 # undone: nothing to undo
        win._tree.selection_set('2')
        win.update()
        self.assertNotIn('disabled', win._btn_undo.state())
        with mock.patch('gui.bbs_gui.bbs_settings.guiBBS_AutoChanges.messagebox.askyesno', return_value=False):
            self.assertFalse(win.undo())
        self.link.request.assert_not_called()
        with mock.patch('gui.bbs_gui.bbs_settings.guiBBS_AutoChanges.messagebox.askyesno', return_value=True):
            self.assertTrue(win.undo())
        self.link.request.assert_called_once_with('bbs.route_auto_undo', id=2)
        self.assertEqual(self.link.query_then.call_count, 2)               # loaded again
        dlg.close()
        self.assertIsNone(dlg._auto_win)

    def test_auto_changes_asked_again_without_answer(self):
        """ NETMAP-LEER (R73): no answer is 'No answer' for now and asked again, never empty for good """
        from gui.bbs_gui.bbs_settings import guiBBS_AutoChanges as ac
        from gui.bbs_gui.bbs_settings.bbs_link import Request
        good = self.link.query_then.return_value
        bad = Request()
        bad.finish(False, 'no answer from the core within 0.5 s', None)
        self.link.query_then.return_value = bad
        later = []
        with mock.patch.object(ac, 'after_again', lambda w, again, fnc: later.append((again, fnc)) or True):
            dlg, _cfg = self.box()
            win = dlg.open_auto_changes()
            self.assertEqual(win._tree.get_children(), ())
            self.assertEqual(win._note.get(), 'bbs_ac_no_answer')
            self.assertEqual(len(later), 1)
            self.link.query_then.return_value = good
            later[0][1]()                                                  # the wait is over: asked again
        self.assertEqual(win._tree.get_children(), ('2', '1'))
        self.assertEqual((len(later), later[0][0].failures), (1, 0))      # answered: no further ask
        dlg.close()


if __name__ == '__main__':
    unittest.main()
