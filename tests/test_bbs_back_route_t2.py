"""PRIO 154 T2 (bbs_forward.md 3.26, SECURITY>BBS-103): PN back route - the partner of the forward session that
delivered PN from a box is the way back to it. Store (bbs/bbs_back_route.py), learning (BBS.note_back_route),
lookup pass 1b (after direct / call / BBS rules, before H rules), K1 switch pn_back_route, routing tab.
Harness of tests/test_bbs_pn_route (a BBS without core). Invented calls (MD<n>xxx) only."""
import cli  # noqa: F401  (import order)
import json
import logging
import os
import shutil
import stat
import tempfile
import unittest
from unittest import mock

from bbs import bbs_back_route as br
from bbs import bbs_route_why as rw
from tests.test_bbs_pn_route import box, part

NOW = 1798761600.0
D = 86400.0
_CFG_PATCH = None
ADDR = 'MD7FAR.#TST.DEU.EU'


def setUpModule():
    global _CFG_PATCH
    from bbs import bbs_main
    _CFG_PATCH = mock.patch.object(bbs_main, 'POPT_CFG', mock.MagicMock(get_BBS_cfg=mock.Mock(return_value={})))
    _CFG_PATCH.start()


def tearDownModule():
    _CFG_PATCH.stop()


def pn_in(origin='MD7FAR', partner='MD2BBB', typ='P', flag='', lowest=None, top=None):
    """ a PN as the forward session stores it: R: lines newest first (the partner's stamp on top) """
    path = [f'R:261231/1200Z @:{top or partner}.#TST.DEU.EU #:9 $:1_{origin}',
            'R:261231/1150Z @:MD6MID.#TST.DEU.EU #:5',
            f'R:261231/1100Z @:{lowest or origin}.#TST.DEU.EU #:1 $:1_{origin}']
    return {'message_type': typ, 'flag': flag, 'sender_bbs': f'{origin}.#TST.DEU.EU', 'path': path}


def msg(recipient_bbs=ADDR, receiver='MD7USR'):
    return {'mid': 7, 'receiver': receiver, 'recipient_bbs': recipient_bbs,
            'recipient_bbs_call': recipient_bbs.split('.')[0], 'bid_mid': 'A1_MD1BBS', 'bid': 'A1_MD1BBS'}


def lookup(b, m=None, path=(), trace=None):
    with mock.patch.object(b, '_path_and_heard', return_value=list(path)):
        return b._pn_lookup(m or msg(), (), trace)


ON = dict(pn_back_route=True)
NET = {'MD2BBB': part(**ON), 'MD3CCC': part(**ON)}


class TestStore(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_back_')
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.clock = [NOW]
        self.store = br.BackRoute(self.dir, clock=lambda: self.clock[0])

    def test_newest_wins_within_30_days(self):
        self.store.note('MD7FAR', 'MD2BBB', NOW - 3 * D)
        self.store.note('MD7FAR', 'MD3CCC', NOW - 1 * D)
        self.assertEqual([p for p, _l, _n in self.store.partners('MD7FAR', NOW)], ['MD3CCC', 'MD2BBB'])
        self.assertEqual([p for p, _l, _n in self.store.partners('MD7FAR', NOW + 26 * D)], ['MD3CCC', 'MD2BBB'])
        self.assertEqual([p for p, _l, _n in self.store.partners('MD7FAR', NOW + 28 * D)], ['MD3CCC'])
        self.assertEqual(self.store.partners('MD7FAR', NOW + 31 * D), [])
        self.store.note('MD7FAR', 'MD2BBB', NOW)
        self.assertEqual(self.store.partners('MD7FAR', NOW)[0][:1] + (self.store.partners('MD7FAR', NOW)[0][2],),
                         ('MD2BBB', 2))

    def test_bad_calls(self):
        for origin, partner in (('', 'MD2BBB'), ('MD7FAR', ''), ('MD7FAR', 'MD7FAR'), ('ABCDEF', 'MD2BBB'),
                                ('MD7FAR', '123456'), ('MD7/FAR', 'MD2BBB'), ('MD7FARXX', 'MD2BBB')):
            self.assertFalse(self.store.note(origin, partner, NOW), (origin, partner))
        self.assertTrue(self.store.note('md7far-5', 'MD2BBB-1', NOW))
        self.assertEqual(self.store.partners('MD7FAR', NOW)[0][0], 'MD2BBB')

    def test_three_partners_per_origin(self):
        for n, p in enumerate(('MD2AAA', 'MD2BBB', 'MD2CCC', 'MD2DDD')):
            self.store.note('MD7FAR', p, NOW + n)
        self.assertEqual(sorted(p for p, _l, _n in self.store.partners('MD7FAR', NOW + 9)),
                         ['MD2BBB', 'MD2CCC', 'MD2DDD'])

    def test_origins_max_oldest_goes(self):
        with mock.patch.object(br, 'ORIGINS_MAX', 3):
            for n, o in enumerate(('MD7AAA', 'MD7BBB', 'MD7CCC', 'MD7DDD')):
                self.store.note(o, 'MD2BBB' if n % 2 else 'MD3CCC', NOW + n)
        self.assertEqual(self.store.count(), 3)
        self.assertEqual(self.store.partners('MD7AAA', NOW + 9), [])

    def test_one_partner_cannot_push_out_others(self):
        """ SOLL 2: partner A floods origins; when A is full its own oldest goes, never an entry of B """
        with mock.patch.object(br, 'PARTNER_ORIGINS', 5), mock.patch.object(br, 'ORIGINS_MAX', 8):
            for n in range(3):
                self.store.note(f'MD8B{chr(65 + n)}X', 'MD3CCC', NOW + n)
            for n in range(20):
                self.store.note(f'MD9{chr(65 + n // 26)}{chr(65 + n % 26)}X', 'MD2BBB', NOW + 10 + n)
        for n in range(3):
            self.assertEqual(self.store.partners(f'MD8B{chr(65 + n)}X', NOW + 40)[0][0], 'MD3CCC')
        mine = [o for o in self.store._data if 'MD2BBB' in self.store._data[o]]
        self.assertEqual(len(mine), 5)
        self.assertIn('MD9ATX', mine)                       # the newest of A stay

    def test_change_of_the_winner_is_logged(self):
        """ SOLL 1: one INFO line when the winning partner of an origin changes, not at the first learning """
        with self.assertLogs('BBS', logging.INFO) as cm:
            self.store.note('MD7FAR', 'MD2BBB', NOW)
            self.store.note('MD7FAR', 'MD2BBB', NOW + 1)
            self.store.note('MD7FAR', 'MD3CCC', NOW + 2)
            logging.getLogger('BBS').info('end')
        lines = [r.getMessage() for r in cm.records if 'back route' in r.getMessage()]
        self.assertEqual(lines, ['BBS back route: PN to MD7FAR now over MD3CCC (before MD2BBB)'])

    def test_change_lines_per_origin_throttled(self):
        """ BBS-104: a flapping origin gives one line a minute; another origin is not hidden by it """
        with self.assertLogs('BBS', logging.INFO) as cm:
            for n in range(6):
                self.store.note('MD7FAR', ('MD2BBB', 'MD3CCC')[n % 2], NOW + n)
            self.store.note('MD7OTH', 'MD2BBB', NOW)
            self.store.note('MD7OTH', 'MD3CCC', NOW + 1)
        lines = [r.getMessage() for r in cm.records if 'back route' in r.getMessage()]
        self.assertEqual(len([x for x in lines if 'MD7FAR' in x]), 1)
        self.assertEqual(len([x for x in lines if 'MD7OTH' in x]), 1)

    def test_file_atomic_0600_once_a_minute(self):
        self.store.note('MD7FAR', 'MD2BBB', NOW)
        self.assertTrue(self.store.save())
        path = os.path.join(self.dir, br.FILE_NAME)
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode) & 0o077, 0)
        self.store.note('MD7FAR', 'MD3CCC', NOW + 1)
        self.assertFalse(self.store.save())                 # within a minute
        self.clock[0] = NOW + 61
        self.assertTrue(self.store.save())
        self.assertFalse(self.store.save(force=True))       # nothing new
        again = br.BackRoute(self.dir, clock=lambda: NOW + 62)
        self.assertEqual([p for p, _l, _n in again.partners('MD7FAR')], ['MD3CCC', 'MD2BBB'])
        self.assertEqual([f for f in os.listdir(self.dir) if f.startswith('.back_route')], [])

    def test_old_entries_dropped_at_load(self):
        self.store.note('MD7FAR', 'MD2BBB', NOW)
        self.store.save(force=True)
        later = br.BackRoute(self.dir, clock=lambda: NOW + 31 * D)
        self.assertEqual(later.count(), 0)

    def test_broken_file_bad(self):
        path = os.path.join(self.dir, br.FILE_NAME)
        for raw in ('{', json.dumps({'MD7FAR': {'MD2BBB': ['x', 1]}}), json.dumps({'1.2.3': {}}), '[]'):
            with open(path, 'w') as f:
                f.write(raw)
            with self.assertLogs('BBS', logging.WARNING):
                got = br.BackRoute(self.dir, clock=lambda: NOW)
            self.assertEqual(got.count(), 0)
            self.assertTrue(os.path.exists(path + '.bad'))

    def test_keep_only_configured(self):
        self.store.note('MD7FAR', 'MD2BBB', NOW)
        self.store.note('MD7FAR', 'MD3CCC', NOW)
        self.assertEqual(self.store.keep_only(['MD3CCC']), 1)
        self.assertEqual([p for p, _l, _n in self.store.partners('MD7FAR', NOW)], ['MD3CCC'])


class TestLearning(unittest.TestCase):
    def setUp(self):
        self.b = box(NET)

    def learned(self, msg, partner='MD2BBB'):
        return self.b.note_back_route(msg, partner)

    def test_a_pn_of_the_session_partner(self):
        self.assertTrue(self.learned(pn_in()))
        self.assertEqual(self.b.get_back_route().partners('MD7FAR')[0][0], 'MD2BBB')

    def test_not_learned(self):
        """ counter-checks: what never teaches a back route (the mail is stored as always) """
        for m, partner, why in ((pn_in(typ='B'), 'MD2BBB', 'bulletin'),
                                (pn_in(flag='H'), 'MD2BBB', 'held'),
                                (pn_in(partner='MD9XXX'), 'MD9XXX', 'not configured'),
                                (pn_in(lowest='MD6MID'), 'MD2BBB', 'lowest R: is not the origin (F2)'),
                                (pn_in(top='MD6MID'), 'MD2BBB', 'top R: is not the partner (KANN)'),
                                (dict(pn_in(), path=[]), 'MD2BBB', 'no R: lines'),
                                (pn_in(origin='MD1BBS'), 'MD2BBB', 'own box'),
                                (pn_in(origin='MD2BBB'), 'MD2BBB', 'the partner itself')):
            self.assertFalse(self.learned(m, partner), why)
        self.assertEqual(self.b.get_back_route().count(), 0)

    def test_k1_switch(self):
        """ a kept partner without the key learns and routes nothing (old behaviour); off is off """
        b = box({'MD2BBB': part(), 'MD3CCC': part(pn_back_route=False)})
        self.assertFalse(b.note_back_route(pn_in(), 'MD2BBB'))
        self.assertFalse(b.note_back_route(pn_in(partner='MD3CCC'), 'MD3CCC'))
        self.assertFalse(b.note_back_route(pn_in(), 'MD2BBB'))
        b.get_back_route().note('MD7FAR', 'MD2BBB')          # learned before the switch went off
        self.assertEqual(lookup(b), '')

    def test_reach_step_keeps_and_saves(self):
        """ no cron step of its own: the reach step (10 min) drops removed partners and saves """
        b = box(NET)
        store = b.get_back_route()
        store.note('MD7FAR', 'MD2BBB')
        store.note('MD7FAR', 'MD3CCC')
        del b._fwd_cfg['MD3CCC']
        with mock.patch.object(store, 'save') as save:
            b._fwd_reach_task(now=0)
        save.assert_called_once_with()
        self.assertEqual([p for p, _l, _n in store.partners('MD7FAR')], ['MD2BBB'])

    def test_forward_session_hands_it_over(self):
        from types import SimpleNamespace
        from bbs.bbs_fwd_connection import BBSConnection
        got = []
        conn = SimpleNamespace(_bbs=SimpleNamespace(note_back_route=lambda m, p: got.append(p)),
                               _rx_msg_header={'B1': pn_in()}, _dest_bbs_call='MD2BBB', _logTag='')
        BBSConnection._note_back_route(conn, 'B1')
        self.assertEqual(got, ['MD2BBB'])


class TestLookup(unittest.TestCase):
    def learn(self, b, partner='MD2BBB', origin='MD7FAR', age_d=1):
        b.get_back_route().note(origin, partner, b.get_back_route()._clock() - age_d * D)

    def test_back_route_picks_the_partner(self):
        b = box(NET, pms={'pn_auto_path': 0})
        self.assertEqual(lookup(b), '')
        self.learn(b, 'MD3CCC')
        trace = []
        self.assertEqual(lookup(b, trace=trace), 'MD3CCC')
        pick = [t for t in trace if t.get('ok')]
        self.assertEqual((pick[0]['partner'], pick[0]['reason']), ('MD3CCC', rw.BACK_ROUTE))
        self.assertEqual(rw.why_of(pick[0]), rw.WHY_AUTO)

    def test_after_31_days_not(self):
        b = box(NET, pms={'pn_auto_path': 0})
        self.learn(b, 'MD3CCC', age_d=31)
        self.assertEqual(lookup(b), '')

    def test_named_rules_win(self):
        """ direct, call rule and BBS rule of the sysop come before the back route """
        for cfg, want in (({'MD7FAR': part(), 'MD3CCC': part(**ON)}, 'MD7FAR'),
                          ({'MD2BBB': part(pn_fwd_call_out=['MD7USR']), 'MD3CCC': part(**ON)}, 'MD2BBB'),
                          ({'MD2BBB': part(pn_fwd_bbs_out=['MD7FAR']), 'MD3CCC': part(**ON)}, 'MD2BBB')):
            b = box(cfg, pms={'pn_auto_path': 0})
            self.learn(b, 'MD3CCC')
            self.assertEqual(lookup(b), want, cfg)

    def test_before_the_h_rule_with_the_316_note(self):
        b = box({'MD2HUB': part(pn_fwd_h_out=['DEU']), 'MD3CCC': part(**ON)}, pms={'pn_auto_path': 0})
        self.assertEqual(lookup(b), 'MD2HUB')               # without a back route: the H rule
        self.learn(b, 'MD3CCC')
        with self.assertLogs('BBS', logging.WARNING) as cm:
            self.assertEqual(lookup(b), 'MD3CCC')
        self.assertTrue(any('MD2HUB' in r.getMessage() and 'up to R67' in r.getMessage() for r in cm.records))
        trace = []
        lookup(b, trace=trace)
        self.assertEqual({t['partner']: t['reason'] for t in trace}['MD2HUB'], rw.H_AFTER_NAMED)

    def test_auto_path_after_it(self):
        b = box(NET, pms={'pn_auto_path': 1})
        b._db.bbs_get_fwdPaths_mostCurrent.return_value = [('MD2BBB', 3, 'MD2BBB>MD7FAR')]
        b._fwd_cfg['MD2BBB']['pn_fwd_auto_path'] = True
        self.learn(b, 'MD3CCC')
        self.assertEqual(lookup(b), 'MD3CCC')

    def test_per_partner_checks(self):
        """ the newest back route partner fails a check: the next one, else nothing """
        cases = (('pn_fwd off', {'MD3CCC': part(pn_fwd=False, **ON)}, ()),
                 ('on the path', {'MD3CCC': part(**ON)}, ('MD3CCC',)),
                 ('call block', {'MD3CCC': part(pn_fwd_not_call_out=['MD7USR'], **ON)}, ()),
                 ('BBS block', {'MD3CCC': part(pn_fwd_not_bbs_out=['MD7FAR'], **ON)}, ()),
                 ('H block', {'MD3CCC': part(pn_fwd_not_h_out=['TST'], **ON)}, ()),
                 ('alt route', {'MD3CCC': part(pn_fwd_alter_path=True, **ON)}, ()),
                 ('switch off', {'MD3CCC': part(pn_back_route=False)}, ()))
        for why, over, path in cases:
            cfg = {'MD2BBB': part(**ON)}
            cfg.update(over)
            b = box(cfg, pms={'pn_auto_path': 0})
            self.learn(b, 'MD2BBB', age_d=5)
            self.learn(b, 'MD3CCC', age_d=1)
            self.assertEqual(lookup(b, path=path), 'MD2BBB', why)
            b._fwd_cfg['MD2BBB']['pn_fwd'] = False
            self.assertEqual(lookup(b, path=path), '', why)

    def test_k1_old_config_same_choices(self):
        """ an old config (no pn_back_route anywhere): the same route choice as before, also with learned data """
        old = {'MD2HUB': part(pn_fwd_h_out=['DEU']), 'MD3CCC': part(), 'MD7FAR': part()}
        cases = (msg(), msg('MD5ZZZ.#TST.DEU.EU'), msg('MD6YYY.#X.FRA.EU'))
        before = [lookup(box(old, pms={'pn_auto_path': 0}), m) for m in cases]
        b = box(old, pms={'pn_auto_path': 0})
        for o in ('MD5ZZZ', 'MD6YYY'):
            b.get_back_route().note(o, 'MD3CCC')
        self.assertEqual([lookup(b, m) for m in cases], before)
        self.assertEqual(before, ['MD7FAR', 'MD2HUB', ''])


class TestSwitch(unittest.TestCase):
    def test_k1_factory_and_old(self):
        from bbs import bbs_cfg_compat as compat
        self.assertFalse(compat.new_key({}, 'pn_back_route'))
        self.assertTrue(compat.factory_new_partner({})['pn_back_route'])
        self.assertFalse(compat.new_key({'pn_back_route': 1}, 'pn_back_route'))       # 1 is not True

    def test_routing_tab_form(self):
        from gui.bbs_gui.bbs_settings import routing_model as rm
        from gui.bbs_gui.bbs_settings import bbs_settings_save as ss
        pms = {'fwd_bbs_cfg': {'MD2BBB': part(), 'MD3CCC': part(pn_back_route=True)}}
        self.assertFalse(rm.form_from_cfg(pms, 'MD2BBB')['pn_back_route'])          # kept partner: off
        self.assertTrue(rm.form_from_cfg(pms, 'MD3CCC')['pn_back_route'])
        new, err = rm.collect(pms, 'MD2BBB', dict(rm.form_from_cfg(pms, 'MD2BBB'), pn_back_route=True))
        self.assertEqual((err, new['fwd_bbs_cfg']['MD2BBB']['pn_back_route']), ([], True))
        self.assertIn('pn_back_route', ss.ROUTE_LAYOUT[0][3])
        self.assertFalse(rm.field_states({'pn_fwd': False})['pn_back_route'])
        same, _err = rm.collect(pms, 'MD2BBB', rm.form_from_cfg(pms, 'MD2BBB'))
        self.assertNotIn('pn_back_route', same['fwd_bbs_cfg']['MD2BBB'])             # saved as it is: unchanged
        from bbs import bbs_cfg_compat as compat
        self.assertTrue(set(rm.K1_FIELDS) <= set(compat.NEW_KEYS))

    def test_texts(self):
        from cfg.string_tab_bbs import STR_TABLE_BBS as T
        for key in ('bbs_lbl_pn_back_route', 'bbs_tip_pn_back_route', 'bbs_rw_back_route'):
            self.assertEqual(len(T[key]), 11, key)
            self.assertTrue(all(T[key]), key)
        self.assertLessEqual(max(len(t) for t in T['bbs_lbl_pn_back_route']), 40)


class TestRoutingTabPair(unittest.TestCase):
    """ the switch shares one row with pn_prio (PRIO 154 T2 fit); the others stay in the PN group frame """
    setUp = __import__('test_bbs_settings_58d').TestRoutingSwitch.setUp

    def test_pair_in_one_row_of_the_pn_group(self):
        w = self.tab._widgets
        self.assertIs(w['pn_back_route'].master, w['pn_prio'].master)
        self.assertIsNot(w['pn_back_route'].master, w['pn_fwd'].master)
        self.assertIs(w['pn_back_route'].master.master, w['pn_fwd'].master)            # inside the PN group
        self.assertEqual(int(w['pn_prio'].grid_info()['row']), int(w['pn_back_route'].grid_info()['row']))
        for key in ('pn_fwd_auto_path', 'fwd_balance_pn'):
            self.assertIs(w[key].master, w['pn_fwd'].master, key)
        self.assertFalse(self.tab._vars['pn_back_route'].get() is None)


if __name__ == '__main__':
    unittest.main()
