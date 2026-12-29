"""
PRIO 122 S3a: rule I (infrastructure) and field G (last heard) - doc/protokolle/bbs_netx.md 2.5,
SECURITY>USERDB-56 (MUSS 1: an excluding source not readable = nothing is infrastructure; MUSS 2: APRS adds
nothing before S3b; SOLL: excluded by the base call, included by the full call).
"""
import os
import tempfile
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest import mock

from cfg_tmpdir import TmpDataDirMixin
import UserDB.UserDBmain, userdb_boot  # noqa: F401,E401  the USER_DB singleton loads here, not in a temp dir
from UserDB import userdb_meta as udb_meta
from UserDB.sync import infra, merge, uds1
from UserDB.sync.state import SyncState

OWN = ['MD1OWN']


class RuleI(unittest.TestCase):
    def kind(self, call, **kw):
        kw.setdefault('own_calls', OWN)
        return infra.infra_kind(call, infra.Sources(**kw))

    def test_exclusion_by_base_inclusion_by_full_call(self):
        self.assertIsNone(self.kind('MD3DIG-10', own_path_digis=['MD3DIG-10'], user_logins=['MD3DIG-7']))
        self.assertIsNone(self.kind('MD3DIG', own_path_digis=['MD3DIG-2']), 'included by the full call only')
        self.assertEqual(self.kind('MD3DIG-2', own_path_digis=['MD3DIG-2']), 'DIGI')
        self.assertIsNone(self.kind('MD1OWN-5', partners=['MD1OWN-5']), 'own call')
        self.assertIsNone(self.kind('MD7SYS-1', partners=['MD7SYS-1'], sysop_types={'MD7SYS': 'SYSOP'}))

    def test_excluding_source_lost_nothing_counts(self):
        src = infra.Sources(partners=['MD3BBS'], own_path_digis=['MD3DIG'], own_calls=OWN, excluded_ok=False)
        self.assertIsNone(infra.infra_kind('MD3BBS', src))
        self.assertEqual(infra.g_table(src, {'MD3BBS': '261228'}), {})

    def test_aprs_adds_nothing_before_s3b(self):
        seen = infra.AprsSeen()
        for i, day in enumerate(('261226', '261227', '261228')):
            seen.note('IGATE', 'MD8IGT', f'MD2AA{i}', day)
        self.assertTrue(seen.met('IGATE', 'MD8IGT'))
        self.assertIsNone(self.kind('MD8IGT', aprs=seen))

    def test_aprs_memory_bounded(self):
        seen = infra.AprsSeen()
        for i in range(infra.AprsSeen.MAX_CALLS + 50):
            seen.note('IGATE', f'MD{i % 10}X{i:04d}'[:9], 'MD2AAA', '261228')
        self.assertLessEqual(len(seen._seen), infra.AprsSeen.MAX_CALLS)

    def test_source_bounded(self):
        src = infra.Sources(partners=[f'MD{i:04d}' for i in range(infra.SOURCE_MAX + 10)])
        self.assertEqual(len(src.partners), infra.SOURCE_MAX)

    def test_g_table_only_infrastructure_heard(self):
        src = infra.Sources(partners=['MD3BBS'], netrom_neighbours=['MD3NOD'], user_logins=['MD9USR'],
                            own_calls=OWN)
        days = {'MD3BBS': '261228', 'MD9USR': '261228', 'MD1OWN': '261228', 'MD3NOD': 'bad'}
        self.assertEqual(infra.g_table(src, days), {'MD3BBS': '261228'})


def _core(conn_hist, peers=(), mh=None, ports=None, enabled=True):
    engine = SimpleNamespace(enabled=enabled, db=SimpleNamespace(peers=[SimpleNamespace(call=c) for c in peers]))
    mh_obj = SimpleNamespace(get_conn_hist=lambda: conn_hist, _MH_db=mh or {})
    return SimpleNamespace(get_routing_engine=lambda: engine, get_mh=lambda: mh_obj,
                           get_all_ports=lambda: ports or {})


class Collect(unittest.TestCase):
    def setUp(self):
        bbs = {'fwd_bbs_cfg': {'NOCALL': {}, 'MD3BBS': {'via_calls': ['MD3DIG-2']}, 'MD3BAD': 'x'}}
        p = mock.patch('cfg.popt_config.POPT_CFG.get_BBS_cfg', return_value=bbs)
        p.start()
        self.addCleanup(p.stop)
        q = mock.patch('UserDB.sync.hub._own_calls', return_value=OWN)
        q.start()
        self.addCleanup(q.stop)
        self.db = SimpleNamespace(db={'MD7SYS': SimpleNamespace(TYP='SYSOP', meta={}),
                                      'MD3BOX': SimpleNamespace(TYP='BBS', meta={'typ': [1, 'M', '', 0, 'abcdefgh']}),
                                      'MD3GUE': SimpleNamespace(TYP='NODE', meta={'typ': [1, 'C', '', 0, 'abcdefgh']}),
                                      'MD3SYN': SimpleNamespace(TYP='BBS', meta={'typ': [1, 'M', 'MD2BBS', 1, 'abcdefgh']})})

    def test_sources(self):
        hist = [{'from_call': 'MD9USR-3', 'conn_incoming': True}, {'from_call': 'MD3BBS', 'conn_incoming': True},
                {'from_call': 'MD3DIG-2', 'conn_incoming': True}]
        src = infra.collect_sources(_core(hist, peers=['MD3NOD']), self.db)
        self.assertTrue(src.excluded_ok)
        self.assertEqual(infra.infra_kind('MD3BBS', src), 'BBS', 'a partner logging in stays a partner')
        self.assertEqual(infra.infra_kind('MD3NOD', src), 'NODE')
        self.assertEqual(infra.infra_kind('MD3BOX', src), 'BBS', 'sysop type, source M')
        self.assertIsNone(infra.infra_kind('MD3GUE', src), 'a guessed type never counts')
        self.assertIsNone(infra.infra_kind('MD3SYN', src), 'an M type from a partner (origin set) never counts')
        self.assertIsNone(infra.infra_kind('MD3BAD', src))
        self.assertIsNone(infra.infra_kind('MD3DIG-2', src), 'a path digi that logged in is a user')
        self.assertIsNone(infra.infra_kind('MD9USR-3', src))

    def test_user_logins_lost_no_g_even_for_a_path_digi(self):
        """ MUSS 1 test of SECURITY>USERDB-56 """
        core = _core([])
        core.get_mh = mock.Mock(side_effect=OSError('db'))
        with self.assertLogs('', 'WARNING'):
            src = infra.collect_sources(core, self.db)
        self.assertFalse(src.excluded_ok)
        self.assertIsNone(infra.infra_kind('MD3DIG-2', src))
        self.assertIsNone(infra.infra_kind('MD3BBS', src))

    def test_sysop_types_lost_nothing(self):
        class Broken:
            @property
            def db(self):
                raise RuntimeError('x')
        broken = Broken()
        with self.assertLogs('', 'WARNING'):
            src = infra.collect_sources(_core([]), broken)
        self.assertIsNone(infra.infra_kind('MD3BBS', src))

    def test_own_calls_unknown_nothing(self):
        with mock.patch('UserDB.sync.hub._own_calls', return_value=[]), self.assertLogs('', 'WARNING'):
            src = infra.collect_sources(_core([]), self.db)
        self.assertIsNone(infra.infra_kind('MD3BBS', src))

    def test_including_source_lost_only_its_calls(self):
        core = _core([], peers=['MD3NOD'])
        core.get_routing_engine = mock.Mock(side_effect=RuntimeError('x'))
        with self.assertLogs('', 'WARNING'):
            src = infra.collect_sources(core, self.db)
        self.assertTrue(src.excluded_ok)
        self.assertIsNone(infra.infra_kind('MD3NOD', src))
        self.assertEqual(infra.infra_kind('MD3BBS', src), 'BBS')

    def test_mh_days_radio_only(self):
        seen = datetime(2026, 12, 28, 10, 0)
        mh = {0: {'MD3BBS': SimpleNamespace(last_seen=seen)}, 1: {'MD3NOD': SimpleNamespace(last_seen=seen)}}
        core = _core([], mh=mh, ports={0: SimpleNamespace(port_kind='KISS'), 1: SimpleNamespace(port_kind='AXIP')})
        self.assertEqual(infra.mh_days(core), {'MD3BBS': '261228'})


class Codec(unittest.TestCase):
    def test_code_and_value(self):
        self.assertEqual(uds1.CODES['G'], 'heard_reported')
        self.assertNotIn('G', uds1.RESERVED_CODES)
        self.assertIn('heard_reported', udb_meta.NOT_RELAYED)
        self.assertEqual(udb_meta.check_value('heard_reported', '261228'), '261228')
        for bad in ('261332', '26122', 'abcdef', '2612281'):
            self.assertIsNone(udb_meta.check_value('heard_reported', bad), bad)

    def test_receiver_takes_only_first_hop_own_observation(self):
        self.assertTrue(merge.g_takes('MD3BBS', 'MD2BBS', '', 0))
        self.assertTrue(merge.g_takes('MD3BBS', 'MD2BBS-1', 'MD2BBS', 0))
        self.assertFalse(merge.g_takes('MD3BBS', 'MD2BBS', 'MD5XXX', 0), 'relayed')
        self.assertFalse(merge.g_takes('MD3BBS', 'MD2BBS', '', 1), 'not the first hop')
        self.assertFalse(merge.g_takes('MD2BBS-3', 'MD2BBS', '', 0), 'the sender itself is no infrastructure')

    def test_add_g_merges_limits_never_own(self):
        recs = [uds1.Record('MD3BBS', (uds1.Field('name', 'Box', 1, 'M'),))]
        taken = merge.add_g(recs, [('MD3BBS', '261228'), ('MD1OWN-2', '261228'), ('MD3NOD', '261227'),
                                   ('MD3XXX', 'bad')], {'MD1OWN'}, limit=2)
        self.assertEqual(taken, [('MD3BBS', '261228'), ('MD3NOD', '261227')])
        self.assertEqual([f.key for f in recs[0].fields], ['name', 'heard_reported'])
        self.assertEqual(recs[1].fields[0][:5], ('heard_reported', '261227', recs[1].fields[0].ts, 'M', 0))
        more = merge.add_g(recs, [('MD3ZZZ', '261228')], {'MD1OWN'}, limit=2)
        self.assertEqual(more, [], 'past the limit: next time')
        self.assertEqual(merge.add_g([], [('MD3ZZZ', '261228')], set()), [], 'own calls unknown: no G')


class Hub(TmpDataDirMixin, unittest.TestCase):
    def test_g_only_changed_per_partner_and_never_relayed(self):
        from UserDB.sync.session import SyncHub
        state = SyncState(os.path.join(tempfile.mkdtemp(), 's.json'))
        db = SimpleNamespace(export_changes=lambda since, limit: ([], False, since))
        hub = SyncHub(db, SimpleNamespace(), state, own_calls=lambda: OWN)
        recs = []
        self.assertEqual(hub._add_g('MD2BBS', recs), [], 'not wired: no G')
        table = {'MD3BBS': '261228'}
        hub.g_source = lambda: table
        taken = hub._add_g('MD2BBS', recs)
        self.assertEqual(taken, [('MD3BBS', '261228')])
        hub._g_done('MD2BBS', taken)
        self.assertEqual(hub._add_g('MD2BBS', []), [], 'unchanged: not again')
        self.assertEqual(len(hub._add_g('MD2CCC', [])), 1, 'another partner gets it')
        table['MD3BBS'] = '261229'
        self.assertEqual(len(hub._add_g('MD2BBS', [])), 1, 'a new day goes')
        self.assertEqual(SyncState(state.path).g_sent('MD2BBS'), {'MD3BBS': '261228'}, 'kept over a restart')
        hub.g_source = mock.Mock(side_effect=RuntimeError('x'))
        with self.assertLogs('', 'WARNING'):
            self.assertEqual(hub._add_g('MD2BBS', []), [])

    def test_stored_g_is_not_exported_or_public(self):
        rows = [('MD3BBS', 5, {'heard_reported': ('261228', 1, 'U', 'MD2BBS', 1),
                               'name': ('Box', 1, 'U', 'MD2BBS', 1)})]
        db = SimpleNamespace(export_changes=lambda since, limit: (rows, False, 5))
        recs, _more, _rev = merge.export_delta(db, 0, own_calls=OWN)
        self.assertEqual([f.key for f in recs[0].fields], ['name'], 'a received G never goes on')
        rows[0][2]['heard_reported'] = ('261228', 1, 'M', '', 0)
        recs, _more, _rev = merge.export_delta(db, 0, own_calls=['MD3BBS'])
        self.assertEqual([f.key for f in recs[0].fields], ['name'], 'not even with origin here')

    def test_state_g_sent_bounded_and_checked(self):
        from UserDB.sync import state as st
        s = SyncState(os.path.join(tempfile.mkdtemp(), 's.json'))
        s.set_g_sent('MD2BBS', [(f'MD3B{i:03d}', '261228') for i in range(30)])
        with mock.patch.object(st, 'G_SENT_MAX', 10):
            s.set_g_sent('MD2BBS', [('MD3NEW', '261229')])
            self.assertEqual(len(s.g_sent('MD2BBS')), 10)
            self.assertIn('MD3NEW', s.g_sent('MD2BBS'))
        with open(s.path, 'w') as f:
            f.write('{"v":1,"partners":{"MD2BBS":{"cursor":1,"g_sent":{"MD3X":"bad","MD3Y":"261228","x y":"261228"}}}}')
        self.assertEqual(SyncState(s.path).g_sent('MD2BBS'), {'MD3Y': '261228'})



class Wire(unittest.TestCase):
    def setUp(self):
        from UserDB.sync import hub
        hub.reset()
        self.addCleanup(hub.reset)

    def test_wired_before_and_after_the_hub(self):
        from UserDB.sync import hub
        core = SimpleNamespace()
        hub.wire_g(core)
        h = hub.get_hub(SimpleNamespace(get_userDB=lambda: SimpleNamespace()))
        self.assertTrue(callable(h.g_source), 'hub made after the start: wired')
        h.g_source = None
        hub.wire_g(core)
        self.assertTrue(callable(h.g_source), 'hub made before: wired too')

    def test_not_wired_no_g(self):
        from UserDB.sync import hub
        self.assertIsNone(hub.get_hub(SimpleNamespace(get_userDB=lambda: SimpleNamespace())).g_source)

    def test_core_accessors_are_methods(self):
        """ the fake core of Collect must match PoPTCore: get_MH is a property there (R41), get_mh() the method """
        import ast
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'core', 'popt_core.py')
        with open(path, encoding='utf-8') as f:
            tree = ast.parse(f.read())
        cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'PoPTCore')
        plain = {n.name for n in cls.body if isinstance(n, ast.FunctionDef) and not n.decorator_list}
        self.assertLessEqual({'get_mh', 'get_routing_engine', 'get_all_ports'}, plain)

    def test_core_start_wires(self):
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'core', 'popt_core.py')
        with open(path, encoding='utf-8') as f:
            self.assertIn('wire_g(self)', f.read())


if __name__ == '__main__':
    unittest.main()
