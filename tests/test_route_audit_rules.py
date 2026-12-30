"""Route audit R6: rules and engine (core/route_audit; planung/ROUTEN_AUDIT/PLAN.md §5, spec section 6).

Each rule: positive case, negative case, threshold. Engine: throttle, hiding until the basis changes,
storage callables, failing rule, no writes (fake hub without write methods). Invented calls MD<n>xxx.
"""
import unittest

from core.route_audit import engine as en
from core.route_audit import rules as rl
from core.statistics.types import Table

NOW = 1_800_000_000.0
DAY = rl.DAY


def row(target, path=(), port='P1', last=None, heard=None, connects=None, ok=None, rid=None):
    return [rid or f'{port}|{target}|{",".join(path)}', target, list(path), port, last, heard, connects, ok,
            None]


def ax(*rows, last_heard=None):
    return {'ax25': {'routes': list(rows), 'facts': {'last_heard': last_heard or {}}}}


def ids(found):
    return [s.id for s in found]


class TestA1(unittest.TestCase):

    def test_direct_heard_but_connected_via_digi(self):
        found = rl.rule_a1(ax(row('MD1AAA', heard=NOW - DAY),
                              row('MD1AAA', ('MD2DIG',), connects=4, ok=3, last=NOW - 2 * DAY)), NOW, None)
        self.assertEqual(ids(found), ['A1|ax25|MD1AAA|P1'])
        sug = found[0]
        self.assertEqual((sug.risk, sug.reason_params['n'], sug.reason_params['path']), ('medium', 4, 'MD2DIG'))
        # R83 B13: a draft for the connect dialog (data only; P port names have no id)
        self.assertEqual(sug.apply, {'owner': 'connect', 'action': 'connect_draft',
                                     'args': {'target': 'MD1AAA', 'port': None, 'via': []},
                                     'undo_hint_key': 'ra_s_ax_undo'})

    def test_not_heard_direct_recently(self):
        self.assertEqual(rl.rule_a1(ax(row('MD1AAA', heard=NOW - 8 * DAY),
                                       row('MD1AAA', ('MD2DIG',), connects=4)), NOW, None), [])
        self.assertEqual(len(rl.rule_a1(ax(row('MD1AAA', heard=NOW - 8 * DAY),
                                           row('MD1AAA', ('MD2DIG',), connects=4)), NOW,
                                        {'a1_direct_days': 9})), 1)

    def test_already_connected_direct_mostly(self):
        self.assertEqual(rl.rule_a1(ax(row('MD1AAA', heard=NOW, connects=5),
                                       row('MD1AAA', ('MD2DIG',), connects=2)), NOW, None), [])

    def test_other_port_does_not_count(self):
        self.assertEqual(rl.rule_a1(ax(row('MD1AAA', heard=NOW, port='P2'),
                                       row('MD1AAA', ('MD2DIG',), connects=3)), NOW, None), [])


class TestA2(unittest.TestCase):

    def test_bad_path_and_good_alternative(self):
        found = rl.rule_a2(ax(row('MD1AAA', ('MD2DIG',), connects=10, ok=2),
                              row('MD1AAA', ('MD3DIG',), connects=4, ok=4)), NOW, None)
        self.assertEqual(ids(found), ['A2|ax25|MD1AAA|P1|MD2DIG'])
        self.assertEqual(found[0].reason_params, {'target': 'MD1AAA', 'path': 'MD2DIG', 'ok': 2, 'n': 10,
                                                  'alt': 'MD3DIG', 'alt_pct': 100})
        self.assertEqual(found[0].risk, 'low')

    def test_thresholds(self):
        few = ax(row('MD1AAA', ('MD2DIG',), connects=4, ok=0), row('MD1AAA', connects=4, ok=4))
        self.assertEqual(rl.rule_a2(few, NOW, None), [])                        # < 5 tries
        self.assertEqual(len(rl.rule_a2(few, NOW, {'a2_min_tries': 4})), 1)
        edge = ax(row('MD1AAA', ('MD2DIG',), connects=10, ok=3), row('MD1AAA', connects=10, ok=7))
        self.assertEqual(rl.rule_a2(edge, NOW, None), [])                       # 30 % is not < 30 %
        edge2 = ax(row('MD1AAA', ('MD2DIG',), connects=10, ok=2), row('MD1AAA', connects=10, ok=6))
        self.assertEqual(rl.rule_a2(edge2, NOW, None), [])                      # 60 % is not good

    def test_no_alternative(self):
        self.assertEqual(rl.rule_a2(ax(row('MD1AAA', ('MD2DIG',), connects=10, ok=0)), NOW, None), [])


class TestA3(unittest.TestCase):

    def test_dead_digi(self):
        data = ax(row('MD1AAA', ('MD2DIG',), connects=3, heard=NOW - 40 * DAY),
                  last_heard={'MD2DIG': NOW - 45 * DAY})
        found = rl.rule_a3(data, NOW, None)
        self.assertEqual(ids(found), ['A3|ax25|MD2DIG'])
        self.assertEqual(found[0].reason_params['days'], 40)                    # heard path counts too

    def test_alive_unknown_unused(self):
        alive = ax(row('MD1AAA', ('MD2DIG',), connects=3), row('MD5BBB', ('MD2DIG',), heard=NOW - DAY),
                   last_heard={'MD2DIG': NOW - 90 * DAY})
        self.assertEqual(rl.rule_a3(alive, NOW, None), [])
        unknown = ax(row('MD1AAA', ('MD9XXX',), connects=3))
        self.assertEqual(rl.rule_a3(unknown, NOW, None), [])
        unused = ax(row('MD1AAA', ('MD2DIG',), heard=NOW - 90 * DAY))
        self.assertEqual(rl.rule_a3(unused, NOW, None), [])


class TestNetRom(unittest.TestCase):

    def test_n1(self):
        data = {'netrom': {'routes': [], 'facts': {'best_changes_24h': {'MD1NOD': 7, 'MD2NOD': 5}}}}
        self.assertEqual(ids(rl.rule_n1(data, NOW, None)), ['N1|netrom|MD1NOD'])
        self.assertEqual(len(rl.rule_n1(data, NOW, {'n1_changes': 5})), 2)

    def test_n3(self):
        check = {'MD1NOD|MD5NBR': {'state': 'dead', 'since': NOW - 30 * 3600, 'blocked': False},
                 'MD2NOD|MD5NBR': {'state': 'dead', 'since': NOW - 30 * 3600, 'blocked': True},
                 'MD3NOD|MD5NBR': {'state': 'dead', 'since': NOW - 2 * 3600},
                 'MD4NOD|MD5NBR': 'dead',                                      # no since: too early to tell
                 'MD6NOD|MD5NBR': {'state': 'suspect', 'since': NOW - 99 * 3600}}
        found = rl.rule_n3({'netrom': {'facts': {'check': check}}}, NOW, None)
        self.assertEqual(ids(found), ['N3|netrom|MD1NOD|MD5NBR'])
        self.assertEqual(found[0].reason_params['h'], 30)

    def test_n4(self):
        sus = {'MD1NBR': {'changes': 20, 'dests': 5}, 'MD2NBR': {'changes': 20, 'dests': 1},
               'MD3NBR': {'changes': 4, 'dests': 9}, 'MD4NBR': 'bad'}
        found = rl.rule_n4({'netrom': {'facts': {'suspects': sus}}}, NOW, None)
        self.assertEqual(ids(found), ['N4|netrom|MD1NBR'])
        self.assertEqual((found[0].risk, found[0].reason_params['n'], found[0].reason_params['m']), ('high', 20, 5))
        self.assertEqual(len(rl.rule_n4({'netrom': {'facts': {'suspects': sus}}}, NOW, {'n4_dests': 1})), 2)

    def test_n5(self):
        pp = [{'dest': 'MD1NOD', 'a': 'MD5NBR', 'qa': 200, 'b': 'MD4NBR', 'qb': 180, 'changes': 9},
              {'dest': 'MD2NOD', 'a': 'MD5NBR', 'qa': 200, 'b': 'MD4NBR', 'qb': 100, 'changes': 9},   # 50 %
              {'dest': 'MD3NOD', 'a': 'MD5NBR', 'qa': 200, 'b': 'MD4NBR', 'qb': 199, 'changes': 2},   # few
              {'dest': 'MD6NOD', 'a': 'MD5NBR', 'qa': 0, 'b': 'MD4NBR', 'qb': 0, 'changes': 9},       # no quality
              'bad']
        found = rl.rule_n5({'netrom': {'facts': {'pingpong': pp}}}, NOW, None)
        self.assertEqual(ids(found), ['N5|netrom|MD1NOD'])
        self.assertEqual((found[0].params['a'], found[0].params['b']), ('MD4NBR', 'MD5NBR'))
        self.assertEqual(found[0].reason_params['diff'], 10)
        swapped = dict(pp[0], a='MD4NBR', qa=180, b='MD5NBR', qb=200)
        self.assertEqual(rl.rule_n5({'netrom': {'facts': {'pingpong': [swapped]}}}, NOW, None)[0].basis_sig,
                         found[0].basis_sig)


class TestAprs(unittest.TestCase):

    def test_p1(self):
        paths = [{'call': 'MD1ABC-9', 'port': 1, 'path': 'WIDE1-1,WIDE2-2', 'hops': 3, 'echo_hops': None, 'fixed': False},
                 {'call': 'MD1ABC-1', 'port': 2, 'path': 'WIDE2-2', 'hops': 2, 'echo_hops': None, 'fixed': True},
                 {'call': 'MD1ABC-2', 'port': 3, 'path': 'WIDE3-3', 'hops': 3, 'echo_hops': 3, 'fixed': True},
                 {'call': 'MD1ABC-3', 'port': 4, 'path': 'WIDE1-1,WIDE3-3', 'hops': 4, 'echo_hops': 1, 'fixed': True},
                 'bad']
        found = rl.rule_p1({'aprs': {'facts': {'own_beacon_paths': paths}}}, NOW, None)
        self.assertEqual(ids(found), ['P1|aprs|MD1ABC-9|1', 'P1|aprs|MD1ABC-3|4'])
        self.assertEqual((found[0].reason_key, found[0].reason_params['need']), ('ra_s_p1_reason_rule', 2))
        self.assertEqual((found[1].reason_key, found[1].reason_params['need']), ('ra_s_p1_reason_echo', 1))
        self.assertEqual(found[0].risk, 'medium')
        self.assertIsNone(found[0].apply)

    def test_p2(self):
        facts = {'digi_share': {'MD2DIG': 0.62, 'MD3DIG': 0.62, 'MD4DIG': 0.4, 'MD5DIG': 0.9},
                 'digi_last': {'MD2DIG': NOW - 45 * 60, 'MD3DIG': NOW - 5 * 60, 'MD4DIG': NOW - 99 * 60}}
        found = rl.rule_p2({'aprs': {'facts': facts}}, NOW, None)
        self.assertEqual(ids(found), ['P2|aprs|MD2DIG'])                 # MD5DIG: last heard unknown
        self.assertEqual((found[0].reason_params['pct'], found[0].reason_params['min']), (62, 45))
        self.assertEqual(found[0].risk, 'low')


class TestEvaluate(unittest.TestCase):

    def test_only_kinds_with_data_and_failing_rule(self):
        errors = []

        def boom(data, now, cfg):
            raise RuntimeError('rule bug')
        rules = rl.RULES + (('X9', 'ax25', boom),)
        data = ax(row('MD1AAA', heard=NOW), row('MD1AAA', ('MD2DIG',), connects=3))
        found = rl.evaluate(data, NOW, None, rules, lambda name, exc: errors.append(name))
        self.assertEqual(ids(found), ['A1|ax25|MD1AAA|P1'])
        self.assertEqual(errors, ['X9'])

    def test_settings_clamped(self):
        c = rl.settings({'a2_bad_pct': 500, 'n1_changes': 'x', 'other': 1})
        self.assertEqual((c['a2_bad_pct'], c['n1_changes']), (100, 6))
        self.assertNotIn('other', c)


class _Prov:
    """ read-only fake provider: no write methods at all """
    area = 'routes'

    def __init__(self, pid, kind, rows, facts):
        self.id, self.route_kind, self._rows, self._facts = pid, kind, rows, facts

    def routes(self, start, end, filters=None):
        return Table('routes', [list(r) for r in self._rows])

    def facts(self):
        return dict(self._facts)


class _Hub:
    def __init__(self, provs):
        self._provs = {p.id: p for p in provs}
        self.calls = 0

    def providers(self):
        self.calls += 1
        return [{'id': p.id, 'area': p.area, 'available': True} for p in self._provs.values()] + \
            [{'id': 'ports', 'area': 'stats', 'available': True}]

    def get_provider(self, pid):
        return self._provs.get(pid)

    def routes(self, pid, start, end, filters=None):
        return self._provs[pid].routes(start, end, filters)

    @staticmethod
    def _call(prov, method, *args):
        return getattr(prov, method)(*args)


class TestEngine(unittest.TestCase):

    def setUp(self):
        self.now = [NOW]
        self.rows = [row('MD1AAA', heard=NOW), row('MD1AAA', ('MD2DIG',), connects=3)]
        self.hub = _Hub([_Prov('ax25_routes', 'ax25', self.rows, {'last_heard': {}}),
                         _Prov('netrom_routes', 'netrom', [], {'best_changes_24h': {'MD1NOD': 9}})])
        self.store = {}
        self.eng = en.RouteAuditEngine(self.hub, load=lambda: dict(self.store),
                                       save=self._save, clock=lambda: self.now[0])

    def _save(self, hidden):
        self.store.clear()
        self.store.update(hidden)

    def test_collect_and_throttle(self):
        res = self.eng.suggestions()
        self.assertEqual(sorted(ids(res['open'])), ['A1|ax25|MD1AAA|P1', 'N1|netrom|MD1NOD'])
        self.assertEqual(res['counts'], {'medium': 2})
        calls = self.hub.calls
        self.now[0] += 60
        self.eng.suggestions()
        self.assertEqual(self.hub.calls, calls)                         # throttled
        self.eng.suggestions(force=True)
        self.assertEqual(self.hub.calls, calls + 1)

    def test_hide_until_basis_changes(self):
        sug = [s for s in self.eng.suggestions()['open'] if s.rule == 'A1'][0]
        self.assertTrue(self.eng.hide(sug))
        self.assertIn(sug.id, self.store)
        res = self.eng.suggestions(force=True, with_hidden=True)
        self.assertEqual(ids(res['hidden']), [sug.id])
        self.assertNotIn(sug.id, ids(res['open']))
        self.rows.append(row('MD1AAA', ('MD3DIG',), connects=2))       # another digi path: new basis
        self.assertIn(sug.id, ids(self.eng.suggestions(force=True)['open']))

    def test_hide_expires_and_unhide(self):
        sug = self.eng.suggestions()['open'][0]
        self.eng.hide(sug, days=1)
        self.now[0] += 2 * DAY
        self.assertIn(sug.id, ids(self.eng.suggestions(force=True)['open']))
        self.assertNotIn(sug.id, self.store)                            # expired: pruned
        self.eng.hide(sug)
        self.assertTrue(self.eng.unhide(sug.id))
        self.assertFalse(self.eng.unhide(sug.id))

    def test_hidden_loaded_from_storage(self):
        sug = self.eng.suggestions()['open'][0]
        self.eng.hide(sug)
        other = en.RouteAuditEngine(self.hub, load=lambda: dict(self.store), clock=lambda: self.now[0])
        self.assertEqual(ids(other.suggestions(with_hidden=True)['hidden']), [sug.id])

    def test_bad_storage(self):
        eng = en.RouteAuditEngine(self.hub, load=lambda: 1 / 0, clock=lambda: self.now[0])
        with self.assertLogs('PoPT', level='WARNING'):
            self.assertEqual(len(eng.suggestions()['open']), 2)


if __name__ == '__main__':
    unittest.main()
