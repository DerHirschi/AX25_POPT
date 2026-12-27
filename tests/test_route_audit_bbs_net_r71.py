"""R71 (PRIO 101 c, KOORDINATION>BBS-402): the route audit rules B6-B10 on the BBS forward network
(core/route_audit/rules.py) and their data from the BBS (bbs/fwd_route_data.py: suggestions, bl_groups, edges_in,
fwdneg, partners balance_pn / measured / down). Every rule with a counter check just below its threshold or without
its data. Invented calls (MD<n>xxx) and regions only."""
import json
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg.constant import LANG_IND
from cfg.route_audit_cfg import DEFAULTS as CFG_DEFAULTS, LIMITS as CFG_LIMITS
from cfg.string_tab_stat import STR_TABLE_STAT
from core.route_audit import rules as rl

NOW = float(int(time.time()))
H = 3600.0
OWN = 'MD0BBS'


def run(rule, src, **cfg):
    return rule({'bbs': {'routes': [], 'facts': {'kind': 'bbs', 'source': dict({'own': OWN}, **src)}}}, NOW, cfg)


def one(rule, src, **cfg):
    out = run(rule, src, **cfg)
    assert len(out) == 1, out
    return out[0]


def text(key, params):
    return STR_TABLE_STAT[key][LANG_IND['DE']].format(**params)


class TestB6(unittest.TestCase):
    SUG = [{'kind': 'direct', 'subject': 'MD3BBC', 'via': 'MD2BBB', 'n': 40, 'hops': 4, 'how': 'netrom'},
           {'kind': 'second', 'subject': '#BAY.DEU.EU', 'via': 'MD2BBB', 'n': 30},
           {'kind': 'partner_bad', 'subject': 'MD5BBE', 'reasons': ['dup'], 'dup': 95, 'offers': 100},
           {'kind': 'partner_bad', 'subject': 'MD6BBF', 'reasons': ['conn'], 'conn_err': 9, 'connects': 10}]

    def test_each_kind(self):
        out = {s.id: s for s in run(rl.rule_b6, {'suggestions': self.SUG})}
        self.assertEqual(sorted(out), ['B6|bbs|direct|MD3BBC', 'B6|bbs|partner_bad|MD5BBE',
                                       'B6|bbs|partner_bad|MD6BBF', 'B6|bbs|second|#BAY.DEU.EU'])
        d = out['B6|bbs|direct|MD3BBC']
        self.assertEqual((d.params, d.risk, d.target, d.apply), ({'box': 'MD3BBC', 'partner': 'MD2BBB'}, 'low',
                                                                ('bbs_fwd', 'MD3BBC'), None))
        self.assertIn('4 Hops', text(d.reason_key, d.reason_params))
        self.assertEqual(out['B6|bbs|second|#BAY.DEU.EU'].params, {'box': '', 'partner': 'MD2BBB'})
        self.assertEqual(out['B6|bbs|partner_bad|MD5BBE'].reason_key, 'ra_s_b6_bad_reason_dup')
        self.assertEqual(out['B6|bbs|partner_bad|MD6BBF'].reason_key, 'ra_s_b6_bad_reason_conn')
        self.assertIn('9 von 10', text('ra_s_b6_bad_reason_conn', out['B6|bbs|partner_bad|MD6BBF'].reason_params))

    def test_nothing_without_suggestions_or_with_unknown_kind(self):
        self.assertEqual(run(rl.rule_b6, {}), [])
        self.assertEqual(run(rl.rule_b6, {'suggestions': [{'kind': 'other', 'subject': 'MD3BBC'},
                                                          {'kind': 'direct', 'subject': ''}, 'kaputt']}), [])


class TestB7(unittest.TestCase):
    def test_member_without_bulletin(self):
        s = one(rl.rule_b7, {'bl_groups': [{'group': 'NORD', 'member': 'MD4BBD'}]})
        self.assertEqual((s.id, s.params), ('B7|bbs|NORD|MD4BBD', {'box': 'MD4BBD', 'partner': 'MD4BBD'}))
        self.assertIn('NORD', text(s.reason_key, s.reason_params))

    def test_counter(self):
        self.assertEqual(run(rl.rule_b7, {'bl_groups': []}), [])
        self.assertEqual(run(rl.rule_b7, {'bl_groups': [{'group': '', 'member': 'MD4BBD'}]}), [])


class TestB8(unittest.TestCase):
    def partners(self, **over):
        p = {'MD2BBB': {'configured': True, 'balance_pn': True, 'down': True, 'measured': 3},
             'MD5BBE': {'configured': True, 'balance_pn': True, 'down': True, 'measured': 2},
             'MD6BBF': {'configured': True, 'balance_pn': False, 'down': False, 'measured': 0}}
        for call, values in over.items():
            p[call].update(values)
        return {'partners': p}

    def test_all_down(self):
        s = one(rl.rule_b8, self.partners())
        self.assertEqual((s.id, s.risk), ('B8|bbs|all_down', 'medium'))
        self.assertIn('MD2BBB, MD5BBE', text(s.reason_key, s.reason_params))

    def test_one_up_no_finding_unmeasured_found(self):
        self.assertEqual(run(rl.rule_b8, self.partners(MD5BBE={'down': False})), [])
        s = one(rl.rule_b8, self.partners(MD5BBE={'down': False, 'measured': 0}))
        self.assertEqual((s.id, s.params['partner']), ('B8|bbs|MD5BBE|unmeasured', 'MD5BBE'))
        self.assertEqual(run(rl.rule_b8, {'partners': {}}), [])         # no balance: no finding


class TestB9(unittest.TestCase):
    def test_slow_edge_and_threshold(self):
        edge = {'src': 'MD2BBB', 'n': 5, 'med_s': 6 * H}
        s = one(rl.rule_b9, {'edges_in': [edge]})
        self.assertEqual((s.id, s.reason_params['h']), ('B9|bbs|MD2BBB', 6))
        self.assertEqual(run(rl.rule_b9, {'edges_in': [dict(edge, med_s=6 * H - 1)]}), [])     # just below
        self.assertEqual(run(rl.rule_b9, {'edges_in': [dict(edge, n=4)]}), [])                 # too few mails
        self.assertEqual(run(rl.rule_b9, {'edges_in': [dict(edge, med_s=None)]}), [])
        self.assertEqual(len(run(rl.rule_b9, {'edges_in': [dict(edge, med_s=2 * H)]}, b9_slow_h=2)), 1)


class TestB10(unittest.TestCase):
    def test_waiting_draft(self):
        s = one(rl.rule_b10, {'fwdneg': [{'call': 'MD7BBG', 'time': NOW - 25 * H}]})
        self.assertEqual((s.id, s.reason_params['h'], s.since), ('B10|bbs|MD7BBG', 25, NOW - 25 * H))
        self.assertEqual(run(rl.rule_b10, {'fwdneg': [{'call': 'MD7BBG', 'time': NOW - 24 * H + 1}]}), [])
        self.assertEqual(run(rl.rule_b10, {'fwdneg': [{'call': 'MD7BBG', 'time': None}]}), [])


class TestTogether(unittest.TestCase):
    def test_evaluate_and_settings(self):
        src = {'own': OWN, 'suggestions': TestB6.SUG[:1], 'fwdneg': [{'call': 'MD7BBG', 'time': NOW - 30 * H}]}
        out = rl.evaluate({'bbs': {'routes': [], 'facts': {'kind': 'bbs', 'source': src}}}, NOW, {})
        self.assertEqual({s.rule for s in out}, {'B6', 'B10'})
        self.assertEqual(CFG_DEFAULTS, rl.DEFAULTS)
        self.assertEqual(CFG_LIMITS, rl.LIMITS)
        self.assertEqual(rl.settings({'b9_slow_h': 999})['b9_slow_h'], 168)

    def test_no_function_name_twice(self):
        """ a second def of the same name replaces the first for every rule (R71: _rows of A1/A2 was hit) """
        import ast
        import inspect
        names = [n.name for n in ast.parse(inspect.getsource(rl)).body if isinstance(n, ast.FunctionDef)]
        self.assertEqual(sorted(n for n in set(names) if names.count(n) > 1), [])

    def test_texts_in_all_languages_with_their_fields(self):
        params = {'box': 'MD3BBC', 'partner': 'MD2BBB', 'n': 1, 'hops': 2, 'how': 'mh', 'region': 'EU', 'dup': 1,
                  'offers': 2, 'err': 1, 'connects': 2, 'group': 'G', 'calls': 'MD2BBB', 'h': 7}
        keys = [k for k in STR_TABLE_STAT if k.startswith(('ra_s_b6', 'ra_s_b7', 'ra_s_b8', 'ra_s_b9', 'ra_s_b10',
                                                          'ra_th_b9', 'ra_th_b10'))]
        self.assertGreaterEqual(len(keys), 24)
        for key in keys:
            self.assertEqual(len(STR_TABLE_STAT[key]), len(LANG_IND), key)
            for txt in STR_TABLE_STAT[key]:
                self.assertTrue(txt.format(**params), key)


class FakeStatus:
    def __init__(self):
        self.blocked = set()

    def speed(self, call):
        return {'bps': None, 'measured': 0 if call == 'MD5BBE' else 4, 'runs': 1, 'aborts': 0}

    def is_blocked(self, call):
        return False

    def last_good(self, call):
        return None

    def fail_since(self, call):
        return None

    def is_down(self, call, hours, now):
        return call == 'MD5BBE'


class TestData(unittest.TestCase):
    """ bbs/fwd_route_data: the new sections, only BBS calls, H addresses and numbers; one failing section stays
        alone (empty, logged) """

    def bbs(self):
        b = mock.Mock()
        b.__dict__['fwd_hourly'] = None
        b.get_pms_cfg.return_value = {'user': OWN}
        b.get_db.return_value = None
        b.get_start_ts.return_value = None
        b._st.return_value = FakeStatus()
        b._balance_hours.return_value = 6.0
        b.get_status_snapshot.return_value = {'partners': []}
        b.get_fwd_partner_calls.return_value = ['MD2BBB', 'MD5BBE']
        b.get_fwdCfg.side_effect = lambda call: {'fwd_balance_pn': call == 'MD5BBE'}
        b.get_bbsQ_vars.return_value = {}
        b.get_partner_suggestions.return_value = [
            {'kind': 'direct', 'subject': 'MD3BBC', 'via': 'MD2BBB', 'n': 40, 'hops': 4, 'how': 'netrom',
             'bid': '4711_MD3BBC', 'text': 'Geheim'}]
        b.get_bl_group_warnings.return_value = [('NORD', 'MD4BBD-2')]
        b.get_fwd_edges_in.return_value = [{'src': 'MD2BBB', 'dst': OWN, 'n': 7, 'med_s': 8 * H, 'n_bl': 1}]
        b.get_fwdneg_drafts.return_value = [{'call': 'MD7BBG', 'time': NOW - H, 'pw': 'x', 'haddr': 'MD7BBG.#X.EU'}]
        return b

    def test_sections(self):
        from bbs import fwd_route_data as frd
        out = frd.build(self.bbs(), now=NOW)
        self.assertEqual(out['suggestions'][0]['subject'], 'MD3BBC')
        self.assertEqual(out['bl_groups'], [{'group': 'NORD', 'member': 'MD4BBD'}])
        self.assertEqual(out['edges_in'], [{'src': 'MD2BBB', 'n': 7, 'med_s': 8 * H}])
        self.assertEqual(out['fwdneg'], [{'call': 'MD7BBG', 'time': NOW - H}])
        p = out['partners']['MD5BBE']
        self.assertEqual((p['balance_pn'], p['measured'], p['down']), (True, 0, True))
        raw = json.dumps(out)
        for secret in ('4711', 'Geheim', '"pw"', '#X.EU'):
            self.assertNotIn(secret, raw)
        found = {s.rule for s in rl.evaluate({'bbs': {'routes': [], 'facts': {'kind': 'bbs', 'source': out}}},
                                             NOW, {})}
        self.assertEqual(found & {'B6', 'B7', 'B8', 'B9'}, {'B6', 'B7', 'B8', 'B9'})       # B10: 1 h, not yet

    def test_one_section_fails_alone(self):
        from bbs import fwd_route_data as frd
        b = self.bbs()
        b.get_bl_group_warnings.side_effect = RuntimeError('db gone')
        with self.assertLogs('PoPT', level='ERROR'):
            out = frd.build(b, now=NOW)
        self.assertEqual(out['bl_groups'], [])
        self.assertEqual(len(out['suggestions']), 1)

    def test_edges_in_of_the_box(self):
        """ BBS.get_fwd_edges_in: only partner -> own box, summed over the 30 days """
        import threading
        from bbs.bbs_main import BBS
        from bbs import bbs_net_data as nd
        b = object.__new__(BBS)
        b._pms_cfg = {'user': OWN}
        b._fwd_cfg = {'MD2BBB': {}}
        b._net = nd.NetDayStore(OWN)
        b._net_lock = threading.Lock()
        rows = [{'src_call': 'MD2BBB', 'dst_call': OWN, 'n': 3, 'n_bl': 0, 'med_s': 100, 'day': '2026-12-20'},
                {'src_call': 'MD2BBB', 'dst_call': OWN, 'n': 2, 'n_bl': 0, 'med_s': 100, 'day': '2026-12-21'},
                {'src_call': 'MD9BBI', 'dst_call': OWN, 'n': 9, 'n_bl': 0, 'med_s': 100, 'day': '2026-12-21'},
                {'src_call': 'MD3BBC', 'dst_call': 'MD2BBB', 'n': 9, 'n_bl': 0, 'med_s': 100, 'day': '2026-12-21'}]
        b._db = SimpleNamespace(bbs_net_edges_upsert=lambda r: None, bbs_net_origins_upsert=lambda r: None,
                                bbs_net_node_upsert=lambda *a, **k: None, bbs_net_edges_since=lambda day: rows)
        out = b.get_fwd_edges_in(NOW)
        self.assertEqual([(e['src'], e['n']) for e in out], [('MD2BBB', 5)])


if __name__ == '__main__':
    unittest.main()
