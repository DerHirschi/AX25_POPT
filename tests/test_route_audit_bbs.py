"""PRIO 87: BBS forward routes in the route audit - provider 'bbs_routes' (core/statistics/bbs_routes_provider.py),
rules B1-B5 (core/route_audit/rules.py) and the BBS tables in the route audit window. Every rule with a counter
check just below its threshold. Invented calls (MD<n>xxx) and regions only."""
import time
import tkinter as tk
import unittest
from types import SimpleNamespace

from cfg.constant import LANG_IND
from cfg.route_audit_cfg import DEFAULTS as CFG_DEFAULTS, LIMITS as CFG_LIMITS, normalize_route_audit_cfg
from cfg.string_tab_stat import STR_TABLE_STAT
from core.route_audit import rules as rl
from core.statistics import bbs_routes_provider as br
from core.statistics.provider import ROUTE_COLUMNS
from tests.log_assert import assert_no_logs
from tests.stats_facade_fake import stats_facade

NOW = float(int(time.time()))     # the window test asks the hub for the real last 7 days
H = 3600.0
D = 86400.0
OWN = 'MD0BBS'
TEN = ['MD2BBB'] + [f'MD{n}BBX' for n in range(1, 9)] + ['MD9BBZ']     # a path of 10 boxes (R: lines)


def source(**over):
    """ a small network: MD1BBA over MD2BBB (2 hops, fresh), MD3BBC over MD2BBB (7 hops) and over MD5BBE (3 hops) """
    src = {
        'own': OWN,
        'paths': [
            {'path': ['MD2BBB', 'MD1BBA'], 'dest': 'MD1BBA', 'region': '#NRW.DEU', 'seen': NOW - 2 * H},
            {'path': ['MD2BBB', 'MD6BBF', 'MD7BBG', 'MD8BBH', 'MD9BBI', 'MD4BBJ', 'MD3BBC'], 'dest': 'MD3BBC',
             'region': '#BAY.DEU', 'seen': NOW - 1 * H},
            {'path': ['MD5BBE', 'MD6BBF', 'MD3BBC'], 'dest': 'MD3BBC', 'region': '#BAY.DEU', 'seen': NOW - 3 * D},
        ],
        'nodes': [{'node': 'MD1BBA', 'address': 'MD1BBA.#NRW.DEU.EU', 'seen': NOW - H}],
        'partners': {
            'MD2BBB': {'configured': True, 'port_id': 1, 'state': 'idle', 'last_ts': NOW - H, 'last_ok': True,
                       'errors': 0, 'runs': 20, 'aborts': 1, 'mails_48h': {'rx': 10, 'tx': 4}},
            'MD5BBE': {'configured': True, 'port_id': 0, 'state': 'idle', 'last_ts': NOW - 2 * H, 'last_ok': True,
                       'errors': 0, 'runs': 10, 'aborts': 0, 'mails_48h': {'rx': 3, 'tx': 0}},
        },
        'queue': {'MD2BBB': {'open': 2, 'oldest': NOW - 2 * H, 'max_try': 1}},
    }
    src.update(over)
    return src


def analyse(src, **cfg):
    return br.analyse(src, NOW, rl.settings(cfg))


def pair(res, dest, via):
    return next(p for p in res['pairs'] if p['dest'] == dest and p['via'] == via)


def run(rule, src, **cfg):
    return rule({'bbs': {'routes': [], 'facts': {'kind': 'bbs', 'source': src}}}, NOW, cfg)


def with_partner(call, **info):
    src = source()
    src['partners'][call] = dict(src['partners'][call], **info)
    return src


class TestAnalyse(unittest.TestCase):
    def test_states_of_the_sample(self):
        res = analyse(source())
        self.assertEqual(pair(res, 'MD1BBA', 'MD2BBB')['state'], 'good')
        costly = pair(res, 'MD3BBC', 'MD2BBB')
        self.assertEqual(costly['state'], 'costly')
        self.assertEqual(costly['why'], ['long', 'detour'])
        self.assertEqual(pair(res, 'MD3BBC', 'MD5BBE')['state'], 'good')
        self.assertEqual(pair(res, 'MD1BBA', 'MD2BBB')['region'], '#NRW.DEU')
        self.assertEqual(pair(res, 'MD1BBA', 'MD2BBB')['ok_pct'], 95)

    def test_costly_counter_checks(self):
        res = analyse(source(), b2_max_hops=7, b2_gain=5)       # 7 hops is not more than 7, 4 more is below 5
        self.assertEqual(pair(res, 'MD3BBC', 'MD2BBB')['state'], 'good')
        res = analyse(source(), b2_max_hops=7, b2_gain=4)
        self.assertEqual(pair(res, 'MD3BBC', 'MD2BBB')['why'], ['detour'])

    def test_dead_path_and_counter_check(self):
        src = source()
        src['paths'][0]['seen'] = NOW - 30 * D
        self.assertEqual(pair(analyse(src), 'MD1BBA', 'MD2BBB')['why'], ['old'])
        src['paths'][0]['seen'] = NOW - 30 * D + 60
        self.assertEqual(pair(analyse(src), 'MD1BBA', 'MD2BBB')['state'], 'good')

    def test_dead_partner_needs_waiting_mails(self):
        src = with_partner('MD2BBB', last_ok=False, last_ts=NOW - 8 * D, last_good=NOW - 7 * D)
        self.assertIn('partner_dead', pair(analyse(src), 'MD1BBA', 'MD2BBB')['why'])
        src['queue'] = {}
        self.assertEqual(pair(analyse(src), 'MD1BBA', 'MD2BBB')['state'], 'good')
        src = with_partner('MD2BBB', last_ok=False, last_good=NOW - 7 * D + 60)
        self.assertEqual(pair(analyse(src), 'MD1BBA', 'MD2BBB')['state'], 'good')

    def test_unknown_partner_history_is_not_dead(self):
        src = with_partner('MD2BBB', last_ok=None, last_ts=None)
        self.assertEqual(pair(analyse(src), 'MD1BBA', 'MD2BBB')['state'], 'good')

    def test_unconfigured_partner(self):
        src = with_partner('MD5BBE', configured=False)
        res = analyse(src)
        self.assertEqual(pair(res, 'MD3BBC', 'MD5BBE')['why'], ['unconfigured'])
        # the only other path is no longer a detour: the shorter one runs over a partner that is gone
        self.assertEqual(pair(res, 'MD3BBC', 'MD2BBB')['why'], ['long'])

    def test_loops(self):
        src = source()
        src['paths'].append({'path': ['MD5BBE', 'MD6BBF', 'MD5BBE', 'MD1BBA'], 'dest': 'MD1BBA', 'seen': NOW})
        src['paths'].append({'path': ['MD2BBB', OWN, 'MD9BBI'], 'dest': 'MD9BBI', 'seen': NOW})
        res = analyse(src)
        self.assertEqual(pair(res, 'MD1BBA', 'MD5BBE')['state'], 'loop')
        # BBS-215: a path with the own box is hidden (learned before R79), only counted for the detail
        self.assertFalse(any(p['dest'] == 'MD9BBI' for p in res['pairs']))
        self.assertEqual(res['own_old'], {'MD9BBI': 1})
        self.assertFalse(br.is_loop(['MD5BBE', 'MD6BBF', 'MD1BBA'], OWN))

    def test_own_call_under_the_name_of_the_bbs(self):
        src = source()
        src['own_call'] = src.pop('own')
        src['paths'].append({'path': ['MD2BBB', OWN, 'MD9BBI'], 'dest': 'MD9BBI', 'seen': NOW})
        self.assertEqual(analyse(src)['own_old'], {'MD9BBI': 1})

    def test_loop_flag_of_the_bbs(self):
        src = source()
        src['paths'][0]['loop'] = True                  # the BBS saw the own call (not passed on as a hop)
        self.assertEqual(analyse(src)['own_old'], {'MD1BBA': 1})        # BBS-215: hidden, no B3
        self.assertEqual(run(rl.rule_b3, src), [])

    def test_counts_since_start(self):
        p = pair(analyse(source()), 'MD1BBA', 'MD2BBB')
        self.assertEqual((p['tries'], p['ok'], p['ok_pct'], p['mails']), (20, 19, 95, 14))
        src = source(partners={'MD2BBB': {'configured': True, 'mails_48h': {'rx': None, 'tx': None}}})
        p = pair(analyse(src), 'MD1BBA', 'MD2BBB')
        self.assertEqual((p['tries'], p['ok'], p['ok_pct'], p['mails']), (None, None, None, None))

    def test_two_h_addresses_are_marked(self):
        src = source(nodes=[{'node': 'MD3BBC', 'address': 'MD3BBC.#BAY.DEU.EU'},
                            {'node': 'MD3BBC', 'address': 'MD3BBC.#HH.DEU.EU'}])
        for p in src['paths']:
            p['region'] = ''
        p = pair(analyse(src), 'MD3BBC', 'MD5BBE')
        self.assertTrue(p['region_mixed'])
        self.assertEqual(p['region'], '#BAY.DEU.EU / #HH.DEU.EU')

    def test_broken_entries_are_skipped(self):
        src = source(paths=[None, {'path': []}, {'path': ['', None]}, {'path': ['md2bbb', 'md1bba'], 'seen': 'x'}],
                     partners={'MD2BBB': 'broken'}, queue=None)
        res = analyse(src)
        self.assertEqual([(p['dest'], p['via'], p['seen']) for p in res['pairs']], [('MD1BBA', 'MD2BBB', None)])
        self.assertEqual(analyse(None)['pairs'], [])


class TestProvider(unittest.TestCase):
    def setUp(self):
        self.src = source()
        self.calls = 0

        def get():
            self.calls += 1
            return self.src
        self.now = NOW
        self.prov = br.BbsRoutesProvider(get, clock=lambda: self.now)

    def test_available_and_off(self):
        self.assertEqual(self.prov.available(), (True, ''))
        off = br.BbsRoutesProvider(lambda: None, clock=lambda: NOW)
        self.assertEqual(off.available(), (False, 'stat_no_bbs'))
        self.assertIsNone(off.routes(0, NOW))
        self.assertEqual(off.kpis(0, NOW), [])
        self.assertEqual(off.facts(), {'kind': 'bbs'})

    def test_broken_source_is_logged_and_off(self):
        prov = br.BbsRoutesProvider(lambda: 1 / 0, clock=lambda: NOW)
        with self.assertLogs(level='WARNING'):
            self.assertEqual(prov.available(), (False, 'stat_no_bbs'))

    def test_one_read_per_refresh(self):
        self.prov.kpis(0, NOW)
        self.prov.routes(0, NOW)
        self.prov.table(br.TARGETS_TABLE, 0, NOW)
        self.assertEqual(self.calls, 1)
        self.now += br.CACHE_S
        self.prov.kpis(0, NOW)
        self.assertEqual(self.calls, 2)

    def test_routes_follow_route_columns(self):
        rows = self.prov.routes(NOW - 7 * D, NOW).rows
        self.assertEqual(len(rows), 3)
        row = dict(zip(ROUTE_COLUMNS, rows[0]))
        self.assertEqual(row['target'], 'MD3BBC')
        self.assertEqual(row['path'], ['MD2BBB', 'MD6BBF', 'MD7BBG', 'MD8BBH', 'MD9BBI', 'MD4BBJ'])
        self.assertEqual((row['port'], row['connects'], row['ok'], row['quality']), ('1', 20, 19, 95))
        # user find R71: the hops of the path as in the detail ('ra_d_bbs_seen', 7 boxes); a plain count - the
        # window judges it with route_findings.COUNTED_KINDS, not as INP3 / NET/ROM hops
        self.assertEqual((row['hops'], row['hops_assumed']), (7, False))
        self.assertEqual(self.prov.describe()['route_kind'], 'bbs')
        self.assertEqual(len(self.prov.routes(NOW - 24 * H, NOW).rows), 2)       # the 3-day path is outside
        self.assertEqual(len(self.prov.routes(0, NOW, {'port': '0'}).rows), 1)
        self.assertEqual(len(self.prov.routes(0, NOW, {'search': 'md6'}).rows), 2)

    def test_detail(self):
        rid = br.path_id(['MD5BBE', 'MD6BBF', 'MD3BBC'])
        det = self.prov.route_detail(rid, 0, NOW)
        self.assertEqual(det['chain'], ['*', 'MD5BBE', 'MD6BBF', 'MD3BBC'])
        keys = [r[1] for r in det['rows']]
        self.assertEqual(sorted(keys), ['ra_d_bbs_other', 'ra_d_bbs_seen', 'ra_d_bbs_session'])
        self.assertEqual(det['facts']['state'], 'good')
        self.assertIsNone(self.prov.route_detail('MD9XXX>MD1BBA', 0, NOW))

    def test_tables(self):
        rows = self.prov.table(br.TARGETS_TABLE, 0, NOW).rows
        self.assertEqual(rows[0][0], 'MD3BBC')          # costly first
        self.assertEqual(rows[0][-1], 'ra_bs_costly')
        cols = [c.id for c in next(t for t in self.prov.tables() if t.id == br.TARGETS_TABLE).columns]
        self.assertEqual(len(rows[0]), len(cols))
        prows = self.prov.table(br.PARTNERS_TABLE, 0, NOW).rows
        self.assertEqual([r[0] for r in prows], ['MD2BBB', 'MD5BBE'])
        self.assertEqual(prows[0][2], 'ra_bs_yes')
        self.assertEqual(prows[0][-1], 2)               # destinations over MD2BBB
        self.assertIsNone(self.prov.table('nope', 0, NOW))

    def test_kpis(self):
        kpis = {k.id: k.value for k in self.prov.kpis(0, NOW)}
        self.assertEqual(kpis, {'targets': 2, 'partners': 2, 'dead': 0, 'costly': 1, 'loop': 0, 'queue': 2,
                                'queue_age': 2})
        self.assertTrue(all(not k.public for k in self.prov.kpis(0, NOW)))

    def test_no_secret_fields_pass_through(self):
        self.src['partners']['MD2BBB']['reason'] = 'secret reason'
        text = repr([self.prov.table(t.id, 0, NOW) for t in self.prov.tables()]) + repr(self.prov.kpis(0, NOW))
        self.assertNotIn('secret reason', text)

    def test_make_without_core_and_without_getter(self):
        self.assertIsNone(br.make(None))
        prov = br.make(SimpleNamespace(get_bbs=lambda: SimpleNamespace()))
        self.assertEqual(prov.available(), (False, 'stat_no_bbs'))


class TestRules(unittest.TestCase):
    def ids(self, sugs):
        return [s.id for s in sugs]

    def test_sample_gives_only_b2(self):
        found = rl.evaluate({'bbs': {'routes': [], 'facts': {'source': source()}}}, NOW)
        self.assertEqual(self.ids(found), ['B2|bbs|MD3BBC|MD2BBB'])
        sug = found[0]
        self.assertEqual(sug.reason_params['alt'], 'MD5BBE')
        self.assertEqual(sug.apply['action'], 'route_rule')
        self.assertEqual(sug.apply['args'], {'dest': 'MD3BBC', 'region': '#BAY.DEU', 'partner': 'MD5BBE'})

    def test_b2_counter_check(self):
        self.assertEqual(run(rl.rule_b2, source(), b2_max_hops=7, b2_gain=5), [])
        long_only = run(rl.rule_b2, source(), b2_gain=5)
        self.assertEqual(long_only[0].reason_key, 'ra_s_b2_reason_long')
        self.assertIsNone(long_only[0].apply)              # no better partner: hint only

    def test_b2_judges_the_newest_path_only(self):
        src = source()
        src['paths'][1]['seen'] = NOW - 4 * D              # the long path is older than the short one
        self.assertEqual(run(rl.rule_b2, src), [])

    def test_b1a_destination_not_seen(self):
        src = source()
        src['paths'][0]['seen'] = NOW - 31 * D
        self.assertEqual(self.ids(run(rl.rule_b1, src)), ['B1|bbs|MD1BBA|old'])
        src['paths'][0]['seen'] = NOW - 29 * D
        self.assertEqual(run(rl.rule_b1, src), [])

    def test_b1b_partner_dead(self):
        src = with_partner('MD2BBB', last_ok=False, last_good=NOW - 8 * D)
        sug = run(rl.rule_b1, src)
        self.assertEqual(self.ids(sug), ['B1|bbs|MD2BBB|partner'])
        self.assertEqual(sug[0].reason_params, {'partner': 'MD2BBB', 'days': 8, 'n': 2})
        self.assertEqual(sug[0].apply['action'], 'pause_partner')
        self.assertEqual(run(rl.rule_b1, with_partner('MD2BBB', last_ok=False, last_good=NOW - 6 * D)), [])

    def test_b1c_no_configured_partner(self):
        src = with_partner('MD2BBB', configured=False)
        found = {s.id: s for s in run(rl.rule_b1, src)}
        self.assertIn('B1|bbs|MD1BBA|gone', found)
        self.assertNotIn('B1|bbs|MD3BBC|gone', found)     # MD5BBE still knows MD3BBC
        self.assertEqual(found['B1|bbs|MD1BBA|gone'].apply['args']['partner'], '')

    def test_b3_loop(self):
        src = source()
        src['paths'].append({'path': ['MD5BBE', 'MD6BBF', 'MD5BBE', 'MD1BBA'], 'dest': 'MD1BBA', 'seen': NOW})
        src['paths'].append({'path': ['MD2BBB', OWN, 'MD9BBI'], 'dest': 'MD9BBI', 'seen': NOW})
        sugs = run(rl.rule_b3, src)
        self.assertEqual([s.reason_key for s in sugs], ['ra_s_b3_reason'])      # BBS-215: not the own box
        self.assertTrue(all(s.risk == 'low' and s.apply is None for s in sugs))
        self.assertEqual(run(rl.rule_b3, source()), [])

    def test_b3_path_in_mail_flow(self):
        """ PRIO 89 A: a mail from MD1AAA over MD2BBB, MD3CCC, MD5EEE, MD4DDD, MD5EEE to us; R: lines as received
            (newest first), stored as the BBS does (bbs_fnc.parse_fwd_paths, '>'-join of sql_db._fwd_paths_insert,
            read back by bbs/fwd_route_data._paths): the reason names the path from the origin """
        from bbs.bbs_fnc import parse_fwd_paths
        from bbs import fwd_route_data as frd
        header = ['R:261224/1200Z @:MD5EEE.#NRW.DEU.EU #:4711 [Ort E] $:1_MD1AAA',
                  'R:261224/1158Z @:MD4DDD.#NRW.DEU.EU #:815 [Ort D]',
                  'R:261224/1157Z @:MD5EEE.#NRW.DEU.EU #:4710 [Ort E]',
                  'R:261224/1150Z 12@MD3CCC.#BAY.DEU.EU BPQK6.0.23',
                  'R:261224/1140Z @:MD2BBB.#SAX.DEU.EU #:99 [Ort B]',
                  'R:261224/1130Z @:MD1AAA.#SAX.DEU.EU #:1 [Ort A]']
        fwd_path = parse_fwd_paths(header)
        path_k = '>'.join([a[0].split('.')[0] for a in fwd_path])       # as sql_db _fwd_paths_insert
        row = (path_k, 'MD1AAA', 'MD5EEE', len(fwd_path), '#SAX', 'DEU', 'EU', '', '', '', NOW)
        db = SimpleNamespace(bbs_get_fwdPaths=lambda: [row])
        src = source(paths=frd._paths(db, OWN))
        sugs = run(rl.rule_b3, src)
        self.assertEqual(len(sugs), 1)
        self.assertEqual(sugs[0].reason_params['path'], 'MD1AAA > MD2BBB > MD3CCC > MD5EEE > MD4DDD > MD5EEE')
        self.assertEqual(sugs[0].id, 'B3|bbs|MD1AAA')       # BBS-215: one per destination
        self.assertEqual(sugs[0].reason_params['box'], 'MD5EEE')

    def test_b4_errors(self):
        src = with_partner('MD5BBE', errors=3, fail_since=NOW - 24 * H)
        sug = run(rl.rule_b4, src)
        self.assertEqual([(s.id, s.reason_key) for s in sug], [('B4|bbs|MD5BBE', 'ra_s_b4_reason_err')])
        self.assertEqual(sug[0].benefit_key, 'ra_s_b4_benefit_alt')
        self.assertEqual(sug[0].reason_params['alt'], 'MD2BBB')
        self.assertEqual(run(rl.rule_b4, with_partner('MD5BBE', errors=3, fail_since=NOW - 23 * H)), [])

    def test_b4_last_session_failed(self):
        sug = run(rl.rule_b4, with_partner('MD2BBB', last_ok=False, last_ts=NOW - 25 * H))
        self.assertEqual(sug[0].reason_key, 'ra_s_b4_reason_last')
        self.assertEqual(run(rl.rule_b4, with_partner('MD2BBB', last_ok=False, last_ts=NOW - 23 * H)), [])

    def test_b4_success_rate(self):
        sug = run(rl.rule_b4, with_partner('MD2BBB', runs=5, aborts=3))
        self.assertEqual(sug[0].reason_params['pct'], 40)
        self.assertEqual(run(rl.rule_b4, with_partner('MD2BBB', runs=4, aborts=3)), [])      # too few
        self.assertEqual(run(rl.rule_b4, with_partner('MD2BBB', runs=4, aborts=2)), [])      # 50 % is not < 50

    def test_b5_queue(self):
        for queue, key in (({'open': 1, 'oldest': NOW - 24 * H}, 'ra_s_b5_reason_age'),
                           ({'open': 1, 'max_try': 5}, 'ra_s_b5_reason_try'),
                           ({'open': 21}, 'ra_s_b5_reason_n')):
            sug = run(rl.rule_b5, source(queue={'MD2BBB': queue}))
            self.assertEqual([s.reason_key for s in sug], [key])
        for queue in ({'open': 1, 'oldest': NOW - 23 * H}, {'open': 1, 'max_try': 4}, {'open': 20},
                      {'open': 0, 'max_try': 9}):
            self.assertEqual(run(rl.rule_b5, source(queue={'MD2BBB': queue})), [], queue)

    def test_without_bbs_data_no_rule_runs(self):
        self.assertEqual(rl.evaluate({'bbs': {'routes': [], 'facts': {'kind': 'bbs'}}}, NOW), [])
        self.assertEqual(rl.evaluate({}, NOW), [])

    def test_ids_stay_and_basis_changes(self):
        a = run(rl.rule_b4, with_partner('MD2BBB', runs=5, aborts=3))[0]
        b = run(rl.rule_b4, with_partner('MD2BBB', runs=5, aborts=3))[0]
        self.assertEqual((a.id, a.basis_sig), (b.id, b.basis_sig))

    def test_every_text_key_has_eleven_languages(self):
        src = source(queue={'MD2BBB': {'open': 1, 'oldest': NOW - 30 * H}, 'MD5BBE': {'open': 1, 'max_try': 9},
                            'MD9BBI': {'open': 30}})
        src['paths'].append({'path': ['MD5BBE', 'MD6BBF', 'MD5BBE', 'MD1BBA'], 'dest': 'MD1BBA', 'seen': NOW})
        src['paths'].append({'path': ['MD2BBB', OWN, 'MD9BBI'], 'dest': 'MD9BBI', 'seen': NOW - 40 * D})
        src['partners']['MD2BBB'].update(errors=1, fail_since=NOW - 30 * H)
        src['partners']['MD5BBE'].update(last_ok=False, last_ts=NOW - 30 * H)
        src['partners']['MD7BBG'] = {'configured': True, 'runs': 9, 'aborts': 8, 'last_good': NOW - 9 * D}
        src['queue']['MD7BBG'] = {'open': 1}
        src['partners']['MD4BBJ'] = {'configured': False}
        src['paths'].append({'path': ['MD4BBJ', 'MD8BBH'], 'dest': 'MD8BBH', 'seen': NOW})
        found = rl.evaluate({'bbs': {'routes': [], 'facts': {'source': src}}}, NOW)
        self.assertEqual({s.rule for s in found}, {'B1', 'B2', 'B3', 'B4', 'B5'})
        keys = set()
        for sug in found:
            keys |= {sug.title_key, sug.reason_key, sug.benefit_key}
            if sug.apply:
                keys.add(sug.apply['undo_hint_key'])
            for key, params in ((sug.title_key, sug.params), (sug.reason_key, sug.reason_params)):
                for text in STR_TABLE_STAT[key]:
                    text.format(**params)            # every placeholder is given
        prov = br.BbsRoutesProvider(lambda: src, clock=lambda: NOW)
        for tdef in prov.tables():
            keys |= {tdef.title_key} | {c.title_key for c in tdef.columns}
        keys |= {k.title_key for k in prov.kpis(0, NOW)} | {f'ra_bs_{s}' for s in br.STATES}
        keys |= {'ra_bs_yes', 'ra_bs_no', 'ra_kind_bbs', 'ra_th_g_bbs', 'ra_d_bbs_seen', 'ra_d_bbs_session',
                 'ra_d_bbs_other'} | {f'ra_th_{k}' for k in CFG_LIMITS if k.startswith('b')}
        for key in sorted(keys):
            self.assertEqual(len(STR_TABLE_STAT[key]), len(LANG_IND), key)
            self.assertTrue(all(STR_TABLE_STAT[key]), key)


class TestThresholds(unittest.TestCase):
    def test_cfg_and_rules_agree(self):
        self.assertEqual(CFG_DEFAULTS, rl.DEFAULTS)
        self.assertEqual(CFG_LIMITS, rl.LIMITS)

    def test_bbs_values_clamped_and_kept(self):
        cfg = normalize_route_audit_cfg({'b2_max_hops': 99, 'b5_tries': 3, 'b4_bad_pct': 'x'})
        self.assertEqual((cfg['b2_max_hops'], cfg['b5_tries'], cfg['b4_bad_pct']), (30, 3, 50))

    def test_schema_has_every_bbs_threshold(self):
        from cfg.schema.route_audit import ENTRIES
        paths = {e['path'] for e in ENTRIES}
        self.assertEqual({k for k in CFG_LIMITS if f'route_audit_cfg.{k}' not in paths}, set())


class TestCountedHops(unittest.TestCase):
    """ route_findings: a BBS count (COUNTED_KINDS) is a plain number; NET/ROM hops keep their meaning """
    def test_plain_count_and_netrom_unchanged(self):
        from core.statistics import route_findings as rf
        from gui.route_audit.model import export_rows, hops_states
        self.assertEqual([rf.hops_text(n, counted=True) for n in (2, 10, 11, 31)], ['2', '10', '11', '31'])
        self.assertEqual([rf.hops_text(n) for n in (2, 10, 31)], ['2', '10?', '∞'])        # counter check
        row = ['id', 'MD9BBZ', TEN[:-1], '1', NOW, NOW, 3, 3, 100, 10, False]
        self.assertEqual(hops_states([row], counted=True), [''])
        self.assertEqual(hops_states([row]), ['unknown'])
        self.assertEqual(export_rows([row], True, counted=True)[0][-1], '10')


class TestWindowTables(unittest.TestCase):
    """ the BBS area in the real route audit window: sub tabs, translated states with colour tags """
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        from core.statistics.hub import StatisticsHub
        self.hub = StatisticsHub(None, factories=())
        self.src = source()
        if self._testMethodName == 'test_hops_column_counts_as_the_detail':
            self.src['paths'].append({'path': TEN, 'dest': 'MD9BBZ', 'seen': NOW - 60})
        self.hub.register(br.BbsRoutesProvider(lambda: self.src, clock=time.time))
        core = SimpleNamespace(get_statistics=lambda: self.hub)
        self.root_win = SimpleNamespace(main_win=self.root, toplevel_manager=SimpleNamespace(),
                                        get_ui_client=lambda: stats_facade(core))     # R64 S2: stats.*
        from gui.route_audit.window import RouteAuditWindow
        self.win = RouteAuditWindow(self.root_win)

    def tearDown(self):
        if hasattr(self, 'win'):
            self.win.destroy_win()
            self.hub.stop(timeout=2.0)
            self.root.destroy()

    def pump(self, until, timeout=8.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.root.update()
            if until():
                return True
            time.sleep(0.02)
        return False

    def test_targets_tab_translated_and_tagged(self):
        self.assertIn('bbs_routes', self.win._nav.get_children(''))
        self.win._nav.selection_set('bbs_routes')
        self.root.update()
        self.assertTrue(self.pump(lambda: self.win._pending == 0 and self.win._rows))
        self.assertEqual([t for t, _k in self.win.model.tabs()], ['routes', br.TARGETS_TABLE, br.PARTNERS_TABLE])
        with assert_no_logs(self, 'root', level='WARNING'):
            self.win.model.select_tab(br.TARGETS_TABLE)
            self.assertTrue(self.pump(lambda: self.win._pending == 0 and self.win._other is not None
                                      and self.win._other.tree.get_children()))
        tree = self.win._other.tree
        first = tree.get_children()[0]
        values = [str(v) for v in tree.item(first, 'values')]
        self.assertEqual(values[0], 'MD3BBC')
        self.assertEqual(values[-1], self.win._getTabStr('ra_bs_costly'))
        self.assertEqual(tuple(tree.item(first, 'tags')), ('wait',))
        self.assertEqual(self.win._tiles.tiles[('bbs_routes', 'costly')], '1')


    def test_hops_column_counts_as_the_detail(self):
        """ user find R71 (tab 'paths' of BBS routes: '–' in every row): the column shows the plain count of the
            path, the same as the detail line 'path last seen (n hops, from R: lines)'; counter check: 10 boxes are
            '10', not NET/ROM '10?', and no tile 'hops unknown' """
        self.win._nav.selection_set('bbs_routes')
        self.root.update()
        self.assertTrue(self.pump(lambda: self.win._pending == 0 and len(self.win._rows) == 4))
        self.assertTrue(self.win.model.counted_hops())
        tree = self.win._table.tree
        shown = sorted((tree.set(i, 'target'), tree.set(i, 'hops')) for i in tree.get_children())
        self.assertEqual(shown, [('MD1BBA', '2'), ('MD3BBC', '3'), ('MD3BBC', '7'), ('MD9BBZ', '10')])
        det = br.BbsRoutesProvider(lambda: self.src, clock=time.time).route_detail(br.path_id(TEN), 0, NOW + 1)
        self.assertIn([NOW - 60, 'ra_d_bbs_seen', {'hops': 10}], det['rows'])
        self.assertNotIn(('bbs_routes', 'lb_hops_unknown'), self.win._tiles.tiles)


if __name__ == '__main__':
    unittest.main()
