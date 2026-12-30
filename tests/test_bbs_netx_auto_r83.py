"""
R83 A6 (bbs_netx.md 3.5/3.6): NETX automatic mode, stages 0 and 1 - route_auto, the rules B11 "shorter reported way"
and B12 "dead way" from reported NETX runs (core/netrep), the section 'reported' of fwd_route_data, the weekly sysop
PN, the switch in the dialog 'Exchange / reroute ...'. Every point with its counter test. Invented calls only.
"""
import cli  # noqa: F401  (import order)
import shutil
import tempfile
import unittest
from unittest import mock

from bbs import bbs_netx as nx
from bbs import bbs_netx_auto as na
from core.netrep.store import NetRepStore
from core.route_audit import rules

NOW = 1798761600.0              # 2027-01-01T00:00Z
DAY = 86400.0
OWN = 'MD1BBS'
P, Q, T = 'MD2BBS', 'MD3BBS', 'MD9BBS'


def _route(target, via, hops, age=1, tkind='B'):
    return [target, tkind, via, hops, age, 5]


def _link(call, state='1'):
    return [call, 'F', 'R', state, 90, 0]


def _run(rows, days_ago=1, signed=True):
    return {'gen': NOW - days_ago * DAY, 'signed': signed, 'rows': rows}


def _source(paths=None, partners=None, reported=None):
    """ the BBS source as fwd_route_data gives it: own way to T via Q with 4 hops """
    paths = [{'path': [Q, 'MD4BBS', 'MD5BBS', T], 'dest': T, 'hops': 4, 'seen': NOW - DAY}] if paths is None else paths
    good = {'configured': True, 'last_good': NOW - 3600}
    partners = {P: dict(good), Q: dict(good)} if partners is None else partners
    return {'own_call': OWN, 'paths': paths, 'partners': partners, 'queue': {}, 'reported': reported or []}


def _rep(routes=None, links=None, call=P):
    return [{'call': call, 'routes': routes if routes is not None else [_run([_route(T, 'MD6BBS', 1)], 1),
                                                                         _run([_route(T, 'MD6BBS', 2)], 8)],
             'links': links or []}]


def _evaluate(src, rule):
    data = {'bbs': {'routes': [], 'facts': {'kind': 'bbs', 'source': src}}}
    return rule(data, NOW, None)


class Stage(unittest.TestCase):
    def test_only_0_1_and_2(self):
        self.assertEqual([na.stage(v) for v in (0, 1, 2)], [0, 1, 2])       # 2: stage 2 since R83 (3.6.2)
        for bad in (3, -1, True, False, '1', None, 1.0):
            with self.subTest(bad=bad):
                self.assertEqual(na.stage(bad), 0)

    def test_key_off_kept_and_new(self):
        from bbs.bbs_cfg_compat import NEW_KEYS, new_key
        self.assertEqual((NEW_KEYS['route_auto']['old'], NEW_KEYS['route_auto']['factory']), (0, 0))
        self.assertEqual(new_key({}, 'route_auto'), 0)
        self.assertEqual(new_key({'route_auto': 1}, 'route_auto'), 1)
        self.assertEqual(new_key({'route_auto': True}, 'route_auto'), 0)        # 1 is no True, True is no 1


class RuleB11(unittest.TestCase):
    def b11(self, src):
        return _evaluate(src, rules.rule_b11)

    def test_shorter_way_two_runs(self):
        s, = self.b11(_source(reported=_rep()))
        self.assertEqual((s.rule, s.params['dest'], s.params['via'], s.risk), ('B11', T, P, 'medium'))
        self.assertEqual(s.reason_key, 'ra_s_b11_reason')
        self.assertEqual((s.reason_params['hops'], s.reason_params['own_via'], s.reason_params['own_hops']),
                         (2, Q, 4))                                      # the larger hops of the two runs
        self.assertEqual(s.apply['action'], 'route_rule')
        self.assertEqual(s.apply['args']['partner'], P)
        self.assertEqual(s.reason_params['day'], '2026-12-31')

    def test_unsigned_named(self):
        rep = _rep(routes=[_run([_route(T, 'MD6BBS', 1)], 1, signed=False), _run([_route(T, 'MD6BBS', 1)], 8)])
        s, = self.b11(_source(reported=rep))
        self.assertEqual(s.reason_key, 'ra_s_b11_reason_u')

    def test_counter_not_shorter_enough(self):
        rep = _rep(routes=[_run([_route(T, 'MD6BBS', 3)]), _run([_route(T, 'MD6BBS', 3)], 8)])
        self.assertEqual(self.b11(_source(reported=rep)), [])           # 4 > 3 + 1 is not true

    def test_counter_one_run_only(self):
        self.assertEqual(self.b11(_source(reported=_rep(routes=[_run([_route(T, 'MD6BBS', 1)])]))), [])

    def test_counter_target_in_one_of_the_runs(self):
        rep = _rep(routes=[_run([_route(T, 'MD6BBS', 1)]), _run([_route('MD7BBS', 'MD6BBS', 1)], 8)])
        self.assertEqual(self.b11(_source(reported=rep)), [])

    def test_counter_partner_sends_over_us(self):
        rep = _rep(routes=[_run([_route(T, OWN, 1)]), _run([_route(T, OWN, 1)], 8)])
        self.assertEqual(self.b11(_source(reported=rep)), [])

    def test_counter_own_way_already_via_p(self):
        paths = [{'path': [P, 'MD4BBS', 'MD5BBS', T], 'dest': T, 'hops': 4, 'seen': NOW - DAY}]
        self.assertEqual(self.b11(_source(paths=paths, reported=_rep())), [])

    def test_counter_partner_not_working(self):
        for info in ({'configured': True, 'fail_since': NOW - 3 * DAY}, {'configured': True, 'blocked': True,
                                                                          'last_good': NOW},
                     {'configured': False, 'last_good': NOW}):
            with self.subTest(info=info):
                partners = {P: info, Q: {'configured': True, 'last_good': NOW}}
                self.assertEqual(self.b11(_source(partners=partners, reported=_rep())), [])

    def test_counter_region_rows_and_no_own_way(self):
        rep = _rep(routes=[_run([_route(T, 'MD6BBS', 1, tkind='R')]), _run([_route(T, 'MD6BBS', 1, tkind='R')], 8)])
        self.assertEqual(self.b11(_source(reported=rep)), [])
        self.assertEqual(self.b11(_source(paths=[], reported=_rep())), [])

    def test_fewest_hops_wins(self):
        rep = _rep() + _rep(routes=[_run([_route(T, 'MD6BBS', 1)]), _run([_route(T, 'MD6BBS', 1)], 8)], call='MD8BBS')
        partners = {c: {'configured': True, 'last_good': NOW} for c in (P, Q, 'MD8BBS')}
        s, = self.b11(_source(partners=partners, reported=rep))
        self.assertEqual(s.params['via'], 'MD8BBS')

    def test_stage_0_nothing(self):
        self.assertEqual(self.b11(_source(reported=[])), [])
        self.assertEqual(_evaluate(_source(reported=[]), rules.rule_b12), [])

    def test_registered(self):
        self.assertEqual([r for r, _k, _f in rules.RULES][-2:], ['B11', 'B12'])


class RuleB12(unittest.TestCase):
    def b12(self, routes, links, paths=None):
        return _evaluate(_source(paths=paths, reported=[{'call': Q, 'routes': routes, 'links': links}]),
                         rules.rule_b12)

    def test_link_down_no_fresh_path(self):
        for routes in ([], [_run([_route('MD7BBS', 'MD6BBS', 1)])], [_run([_route(T, 'MD6BBS', 1, age=40)])]):
            with self.subTest(routes=routes):
                s, = self.b12(routes, [_run([_link(T, '0')])])
                self.assertEqual((s.rule, s.params['dest'], s.params['via'], s.risk), ('B12', T, Q, 'low'))
                self.assertEqual(s.target, ('bbs_fwd', Q))
                self.assertIsNone(s.apply)

    def test_counter_link_up_or_unknown(self):
        for state in ('1', ''):
            self.assertEqual(self.b12([], [_run([_link(T, state)])]), [])

    def test_counter_fresh_path(self):
        self.assertEqual(self.b12([_run([_route(T, 'MD6BBS', 1, age=3)])], [_run([_link(T, '0')])]), [])

    def test_counter_we_send_via_another(self):
        paths = [{'path': [P, T], 'dest': T, 'hops': 2, 'seen': NOW - DAY}]
        self.assertEqual(self.b12([], [_run([_link(T, '0')])], paths=paths), [])


class Reported(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.store = NetRepStore(self.dir, clock=lambda: NOW)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def put(self, seq, days_ago, rows, call=P, kind='netx_routes', complete=True, delta=''):
        data = {'seq': seq, 'n': 1, 'parts': [1], 'rows': rows, 'gone': [], 'trunc': False, 'delta': delta,
                'complete': complete, 'base': ''}
        self.assertIn(self.store.put(call, kind, f'{seq:0>4}', nx.gen_text(NOW - days_ago * DAY), data, via=call,
                                     signed=True), ('stored', 'replaced'))

    def test_periods_newest_first(self):
        for seq in ('a', 'c', 'b'):
            self.put(seq, 1, [])
        self.assertEqual(self.store.periods(P, 'netx_routes'), ['000c', '000b', '000a'])
        self.assertEqual(self.store.periods(P, 'status_x'), [])
        self.assertEqual(self.store.periods('', 'netx_routes'), [])

    def test_two_newest_whole_runs(self):
        for seq, ago in (('a', 20), ('b', 10), ('c', 2)):
            self.put(seq, ago, [_route(T, 'MD6BBS', 1)])
        self.put('d', 1, [_link(T, '0')], kind='netx_links')
        entry, = na.reported(self.store, [P, 'MD5BBS'], NOW)
        self.assertEqual([r['gen'] for r in entry['routes']], [nx.gen_epoch(nx.gen_text(NOW - d * DAY)) for d in (2, 10)])
        self.assertEqual(len(entry['links']), 1)
        self.assertTrue(entry['routes'][0]['signed'])

    def test_counter_old_and_incomplete_runs_stop(self):
        self.put('a', 40, [_route(T, 'MD6BBS', 1)])
        self.assertEqual(na.reported(self.store, [P], NOW), [])                     # older than 30 days
        self.put('b', 1, [_route(T, 'MD6BBS', 1)], complete=False)
        self.assertEqual(na.reported(self.store, [P], NOW), [])                     # a run in parts
        self.put('c', 1, [_route(T, 'MD6BBS', 1)], delta='b')
        self.assertEqual(na.reported(self.store, [P], NOW), [])                     # a delta waiting for its base


class BbsSide(unittest.TestCase):
    def bbs(self, stage=None):
        from bbs.bbs_main import BBS
        b = BBS.__new__(BBS)
        b._pms_cfg = {} if stage is None else {'route_auto': stage}
        b._fwd_cfg = {P: {}, Q: {}}
        # the task reads the stage of the saved config (review of A6 stage 2, F1): the same dict here
        saved = mock.patch('cfg.popt_config.POPT_CFG.get_BBS_cfg', return_value=b._pms_cfg)
        saved.start()
        self.addCleanup(saved.stop)
        b._service_persist = False
        b.send_sysop_msg = mock.Mock()
        return b

    def test_stage_0_reports_nothing_and_reads_no_store(self):
        with mock.patch('core.netrep.store.get_store') as store:
            self.assertEqual(self.bbs().get_netx_reported(NOW), [])
            self.assertEqual(self.bbs(0).get_netx_reported(NOW), [])
            store.assert_not_called()

    def test_stage_1_reads_the_partners(self):
        with mock.patch('core.netrep.store.get_store') as store, \
                mock.patch.object(na, 'reported', return_value=['x']) as rep:
            self.assertEqual(self.bbs(1).get_netx_reported(NOW), ['x'])
        self.assertEqual(sorted(rep.call_args[0][1]), [P, Q])
        store.assert_called_once()

    def test_weekly_pn(self):
        b = self.bbs(1)
        b.get_fwd_route_data = lambda now: _source(reported=_rep())
        self.assertEqual(b._netx_auto_task(NOW), 1)
        topic, text = b.send_sysop_msg.call_args[0]
        self.assertEqual(topic, 'NETX suggestions')
        self.assertIn(f'B11 {T} via {P}', text)
        self.assertIn('Nothing was changed', text)
        self.assertEqual(b._netx_auto_task(NOW + 3600), 0)                         # once a week
        self.assertEqual(b._netx_auto_task(NOW + 6 * DAY), 0)
        self.assertEqual(b._netx_auto_task(NOW + 7 * DAY + 3600), 1)
        self.assertEqual(b.send_sysop_msg.call_count, 2)

    def test_counter_no_pn_at_stage_0_or_without_suggestion(self):
        b = self.bbs(0)
        b.get_fwd_route_data = lambda now: _source(reported=_rep())
        self.assertEqual(b._netx_auto_task(NOW), 0)
        b = self.bbs(1)
        b.get_fwd_route_data = lambda now: _source(reported=[])
        self.assertEqual(b._netx_auto_task(NOW), 0)
        b.send_sysop_msg.assert_not_called()
        self.assertEqual(b.get_netx_auto_state().get('pn_ts'), NOW)                 # checked: a week of quiet

    def test_task_in_the_cron(self):
        from bbs.bbs_main import BBS
        self.assertIn('netx_auto', [n for n, _f in BBS._main_cron_steps(mock.MagicMock())])

    def test_route_data_section(self):
        from bbs.fwd_route_data import build
        b = mock.MagicMock()
        b.get_pms_cfg.return_value = {'user': OWN}
        b.get_db.return_value = None
        b.get_netx_reported.return_value = ['r']
        self.assertEqual(build(b, NOW)['reported'], ['r'])
        b.get_netx_reported.side_effect = OSError('db')
        with self.assertLogs('PoPT', 'ERROR'):
            self.assertEqual(build(b, NOW)['reported'], [])                         # a section fails on its own


class State(unittest.TestCase):
    def test_saved_0600_and_cleaned(self):
        import json
        import os
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        st = na.AutoState(tmp)
        st.set('pn_ts', NOW)
        self.assertTrue(st.save())
        path = os.path.join(tmp, na.FILE_NAME)
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        self.assertEqual(na.AutoState(tmp).get('pn_ts'), NOW)
        with open(path, 'w') as f:
            json.dump({'pn_ts': 'x', 'other': 1}, f)
        self.assertIsNone(na.AutoState(tmp).get('pn_ts'))

    def test_pn_text_bounded(self):
        s11 = [{'dest': f'MD{i}XXX', 'via': P, 'rep_hops': 1, 'own_via': Q, 'own_hops': 4, 'gen': NOW,
                'signed': True} for i in range(60)]
        lines = na.pn_text(s11, [], lambda ts: 'D').split('\n')
        self.assertLessEqual(len(lines), na.PN_LINES_MAX + 3)
        self.assertTrue(any(line.startswith('... ') for line in lines))
        self.assertEqual(na.pn_text([], [], str), '')


class Dialog(unittest.TestCase):
    def test_model(self):
        from gui.bbs_gui.bbs_settings import box_keys_model as bm
        self.assertIn('route_auto', bm.KEYS)
        self.assertNotIn('route_auto', bm.NUMBERS)
        self.assertEqual([bm.choice_index('route_auto', v) for v in (0, 1, 3, True, None)], [0, 1, 0, 0, 0])
        cfg = {}
        self.assertEqual(bm.apply_form(cfg, bm.form_from_widgets({'route_auto': 1})), ['route_auto'])
        self.assertEqual(cfg, {'route_auto': 1})
        self.assertEqual(bm.check_form({'route_auto': 3}), [('route_auto', 'bbs_err_k1_range', '3')])


if __name__ == '__main__':
    unittest.main()
