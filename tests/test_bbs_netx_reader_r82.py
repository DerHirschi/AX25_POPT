""" NETX reader routes/links (bbs_netx.md 2.3, 3.2.1, 3.4; KOORDINATION>BBS-255, SECURITY>KOORDINATION-839 SOLL 1/2).
Every point with its counter test. """
import cli  # noqa: F401  (import order)
import shutil
import tempfile
import unittest
from unittest import mock

from bbs import bbs_netx as nx
from bbs import bbs_netx_reader as rd
from core.netrep.store import NetRepStore

NOW = 1798761600.0              # 2027-01-01T00:00Z
GEN = nx.gen_text(NOW - 3600)
OWN = 'MD9OWN'
KEY = b'k' * 32


def _head(call='MD2BBS', kind='routes', seq='a', **kw):
    head = {'call': call, 'bbs': f'{call}.#AB.DEU.EU', 'sw': 'PoPT/2.127.90', 'kind': kind, 'seq': seq,
            'gen': kw.pop('gen', GEN)}
    head.update(kw)
    return head


def _route(i, target, via='MD3BBS', hops=1, tkind='B'):
    return (f'r.{i}', f'{target},{tkind},{via},{hops},0,5')


def _link(i, call, state='1'):
    return (f'l.{i}', f'{call},F,R,{state},90,0')


def _record(text, call='MD2BBS', sender='NETX', r_call=None):
    r_call = call if r_call is None else r_call
    return {'bid': 'X', 'kind': 'NETX', 'partner': call, 'sender': sender, 'sender_bbs': f'{call}.#AB.DEU.EU',
            'path': [f'R:261231/2300Z @:{r_call}.#AB.DEU.EU #:1'], 'header': b'', 'msg': text.encode('latin-1')}


class _Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.store = NetRepStore(self.dir, clock=lambda: NOW)
        self.seq = nx.SeqStore(self.dir, clock=lambda: NOW, persist=False)
        self.keys = {}
        self.off = set()
        self.reader = rd.Reader(self.store, self.seq, OWN, keys=lambda c: (self.keys.get(c), c in self.keys),
                                allowed=lambda c, k: (c, k) not in self.off)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def read(self, head, rows=(), key=None, **kw):
        return self.reader.read(_record(nx.build(head, rows, key=key), **kw))

    def rows(self, call='MD2BBS', kind='routes', seq='a'):
        got = self.store.get(call, rd.STORE_KIND[kind], rd.seq_period(seq))
        return None if got is None else {r[0]: r for r in got['data']['rows']}


class TestWholeRun(_Base):
    def test_routes_stored_reported_by(self):
        self.assertEqual(self.read(_head(), [_route(1, 'MD3BBS'), _route(2, '#CD.DEU.EU', tkind='R', hops=3)]),
                         'stored')
        got = self.store.get('MD2BBS', 'netx_routes', '000a')
        self.assertEqual((got['via'], got['signed'], got['data']['complete']), ('MD2BBS', False, True))
        self.assertEqual(sorted(self.rows()), ['#CD.DEU.EU', 'MD3BBS'])
        self.assertEqual(self.rows()['MD3BBS'], ['MD3BBS', 'B', 'MD3BBS', 1, 0, 5])

    def test_links_stored(self):
        self.assertEqual(self.read(_head(kind='links'), [_link(1, 'MD4NOD-7'), ('l.2', 'MD5BBS,N,,,,3')]), 'stored')
        self.assertEqual(self.rows(kind='links')['MD5BBS'], ['MD5BBS', 'N', '', '', None, 3])

    def test_own_call_left_out(self):
        self.read(_head(), [_route(1, 'MD3BBS'), _route(2, OWN)])
        self.assertEqual(sorted(self.rows()), ['MD3BBS'])

    def test_parts_merged_complete(self):
        self.assertEqual(self.read(_head(part='1/2'), [_route(1, 'MD3BBS')]), 'part')
        self.assertFalse(self.store.get('MD2BBS', 'netx_routes', '000a')['data']['complete'])
        self.assertEqual(self.read(_head(part='2/2'), [_route(2, 'MD4BBS')]), 'complete')
        self.assertEqual(sorted(self.rows()), ['MD3BBS', 'MD4BBS'])
        self.assertTrue(self.store.get('MD2BBS', 'netx_routes', '000a')['data']['complete'])

    def test_row_in_two_parts_damaged(self):
        self.read(_head(part='1/2'), [_route(1, 'MD3BBS')])
        self.assertEqual(self.read(_head(part='2/2'), [_route(2, 'MD3BBS')]), 'damaged')

    def test_partner_switch_off(self):
        """ 3.2 / 6.4: netx or the kind off for this partner -> nothing stored, no seq, no rate """
        self.off.add(('MD2BBS', 'routes'))
        self.assertEqual(self.read(_head(), [_route(1, 'MD3BBS')]), 'off')
        self.assertIsNone(self.rows())
        self.assertEqual(self.seq.known('MD2BBS'), {})
        self.assertEqual(self.read(_head(kind='links'), [_link(1, 'MD3BBS')]), 'stored')     # counter test

    def test_default_reader_reads_nothing(self):
        reader = rd.Reader(self.store, self.seq, OWN)
        self.assertEqual(reader.read(_record(nx.build(_head(), [_route(1, 'MD3BBS')]))), 'off')

    def test_udb_and_ask_not_here(self):
        self.assertEqual(self.read(_head(kind='ask', want='routes')), 'ignored')

    def test_signed_run(self):
        self.keys['MD2BBS'] = KEY
        self.assertEqual(self.read(_head(), [_route(1, 'MD3BBS')], key=KEY), 'stored')
        self.assertTrue(self.store.get('MD2BBS', 'netx_routes', '000a')['signed'])
        # counter test: a key here, block without sig / with another key
        self.assertEqual(self.read(_head(seq='b'), [_route(1, 'MD3BBS')]), 'signature')
        self.assertEqual(self.read(_head(seq='c'), [_route(1, 'MD3BBS')], key=b'x' * 32), 'signature')


class TestOrigin(_Base):
    def test_foreign_sender_user(self):
        self.assertEqual(self.read(_head(), [_route(1, 'MD3BBS')], sender='MD7USR'), 'foreign')
        self.assertIsNone(self.rows())

    def test_foreign_lowest_r(self):
        self.assertEqual(self.read(_head(), [_route(1, 'MD3BBS')], r_call='MD6BBS'), 'foreign')

    def test_own_box(self):
        self.assertEqual(self.read(_head(call=OWN), [_route(1, 'MD3BBS')], call=OWN), 'foreign')


class TestRowTypes(_Base):
    def test_bad_rows_damaged(self):
        bad = ['MD3BBS,B,MD3BBS,1,0',            # field count
               'MD3BBS,X,MD3BBS,1,0,5',          # tkind
               'MD3BBS,B,#AB,1,0,5',             # via no call
               '#AB.DEU,B,MD3BBS,1,0,5',         # tkind B with a region
               'MD3BBS,B,MD3BBS,1a,0,5',         # number
               'MD3BBS,B,MD3BBS,100,0,5']        # hops over its top
        for value in bad:
            with self.subTest(value=value):
                self.assertEqual(self.read(_head(), [('r.1', value)]), 'damaged')
        self.assertIsNone(self.rows())

    def test_bad_links_damaged(self):
        for value in ('MD3BBS,F,X,1,90,0', 'MD3BBS,F,R,2,90,0', 'MD3BBS,F,R,1,101,0', 'MD3BBS-123,F,R,1,9,0'):
            with self.subTest(value=value):
                self.assertEqual(self.read(_head(kind='links'), [('l.1', value)]), 'damaged')

    def test_row_twice_damaged(self):
        self.assertEqual(self.read(_head(), [_route(1, 'MD3BBS'), _route(2, 'MD3BBS')]), 'damaged')


class TestDelta(_Base):
    def base(self, seq='a', key=None, kind='routes'):
        rows = [_route(1, 'MD3BBS'), _route(2, 'MD4BBS'), _route(3, '#CD.DEU.EU', tkind='R')] if kind == 'routes' \
            else [_link(1, 'MD3BBS'), _link(2, 'MD4BBS')]
        self.assertEqual(self.read(_head(seq=seq, kind=kind), rows, key=key), 'stored')

    def test_applied_on_exact_base(self):
        self.base()
        res = self.read(_head(seq='b', delta='a'), [_route(1, 'MD3BBS', hops=2), _route(2, 'MD5BBS'),
                                                    ('rx.1', 'MD4BBS')])
        self.assertEqual(res, 'delta_applied')
        rows = self.rows(seq='b')
        self.assertEqual(sorted(rows), ['#CD.DEU.EU', 'MD3BBS', 'MD5BBS'])
        self.assertEqual(rows['MD3BBS'][3], 2)
        self.assertEqual(self.store.get('MD2BBS', 'netx_routes', '000b')['data']['base'], 'a')
        self.assertEqual(sorted(self.rows(seq='a')), ['#CD.DEU.EU', 'MD3BBS', 'MD4BBS'])    # base unchanged

    def test_links_delta(self):
        self.base(kind='links')
        self.assertEqual(self.read(_head(seq='b', kind='links', delta='a'), [('lx.1', 'MD4BBS')]), 'delta_applied')
        self.assertEqual(sorted(self.rows(kind='links', seq='b')), ['MD3BBS'])

    def test_no_base(self):
        """ SOLL 1: without the stored base nothing is applied, never a part application """
        self.assertEqual(self.read(_head(seq='b', delta='a'), [_route(1, 'MD3BBS')]), 'delta_no_base')
        self.assertIsNone(self.rows(seq='b'))

    def test_other_base_seq(self):
        self.base()
        self.assertEqual(self.read(_head(seq='c', delta='b'), [('rx.1', 'MD4BBS')]), 'delta_no_base')
        self.assertIsNone(self.rows(seq='c'))

    def test_other_kind_base(self):
        self.base(kind='links')
        self.assertEqual(self.read(_head(seq='b', delta='a'), [('rx.1', 'MD4BBS')]), 'delta_no_base')

    def test_other_sender_cannot_touch(self):
        """ SOLL 1: a delta only changes rows of its own sender's base """
        self.base()
        res = self.read(_head(call='MD6BBS', seq='b', delta='a'), [('rx.1', 'MD4BBS')], call='MD6BBS')
        self.assertEqual(res, 'delta_no_base')
        self.assertEqual(sorted(self.rows(seq='a')), ['#CD.DEU.EU', 'MD3BBS', 'MD4BBS'])
        self.assertIsNone(self.rows(call='MD6BBS', seq='b'))

    def test_incomplete_base(self):
        self.assertEqual(self.read(_head(seq='a', part='1/2'), [_route(1, 'MD3BBS')]), 'part')
        self.assertEqual(self.read(_head(seq='b', delta='a'), [('rx.1', 'MD3BBS')]), 'delta_no_base')

    def test_delta_parts_wait(self):
        self.base()
        self.assertEqual(self.read(_head(seq='b', delta='a', part='1/2'), [('rx.1', 'MD4BBS')]), 'delta_wait')
        wait = self.store.get('MD2BBS', 'netx_routes', '000b')['data']
        self.assertEqual((wait['delta'], wait['complete'], wait['rows'], wait['gone']), ('a', False, [], ['MD4BBS']))
        self.assertEqual(self.read(_head(seq='b', delta='a', part='2/2'), [_route(1, 'MD7BBS')]), 'delta_applied')
        self.assertEqual(sorted(self.rows(seq='b')), ['#CD.DEU.EU', 'MD3BBS', 'MD7BBS'])

    def test_signature_needed(self):
        """ SOLL 1: the signature as for a whole run """
        self.keys['MD2BBS'] = KEY
        self.base(key=KEY)
        self.assertEqual(self.read(_head(seq='b', delta='a'), [('rx.1', 'MD4BBS')]), 'signature')
        self.assertEqual(self.read(_head(seq='b', delta='a'), [('rx.1', 'MD4BBS')], key=KEY), 'delta_applied')
        self.assertTrue(self.store.get('MD2BBS', 'netx_routes', '000b')['signed'])

    def test_unsigned_delta_never_on_signed_base(self):
        self.keys['MD2BBS'] = KEY
        self.base(key=KEY)
        del self.keys['MD2BBS']                 # key cleared on purpose: a delta must not change the signed base
        self.assertEqual(self.read(_head(seq='b', delta='a'), [('rx.1', 'MD4BBS')]), 'delta_no_base')

    def test_signed_delta_on_unsigned_base_stays_unsigned(self):
        """ review of A6 stage 2, F7: the key came after the base - the whole run is not signed """
        self.base()
        self.keys['MD2BBS'] = KEY
        self.assertEqual(self.read(_head(seq='b', delta='a'), [('rx.1', 'MD4BBS')], key=KEY), 'delta_applied')
        self.assertFalse(self.store.get('MD2BBS', 'netx_routes', '000b')['signed'])

    def test_signed_delta_over_another_way_stays_unsigned(self):
        self.keys['MD2BBS'] = KEY
        rec = _record(nx.build(_head(seq='a'), [_route(1, 'MD3BBS')], key=KEY))
        rec['partner'] = 'MD5BBS'                                       # the base came over another partner
        self.assertEqual(self.reader.read(rec), 'stored')
        self.assertTrue(self.store.get('MD2BBS', 'netx_routes', '000a')['signed'])
        self.assertEqual(self.read(_head(seq='b', delta='a'), [('rx.1', 'MD4BBS')], key=KEY), 'delta_applied')
        got = self.store.get('MD2BBS', 'netx_routes', '000b')
        self.assertEqual((got['signed'], got['via']), (False, 'MD2BBS'))

    def test_gone_unknown_ignored(self):
        self.base()
        self.assertEqual(self.read(_head(seq='b', delta='a'), [('rx.1', 'MD8BBS')]), 'delta_applied')
        self.assertEqual(sorted(self.rows(seq='b')), ['#CD.DEU.EU', 'MD3BBS', 'MD4BBS'])

    def test_delta_on_delta(self):
        self.base()
        self.read(_head(seq='b', delta='a'), [('rx.1', 'MD4BBS')])
        self.assertEqual(self.read(_head(seq='c', delta='b'), [('rx.1', 'MD3BBS')]), 'delta_applied')
        self.assertEqual(sorted(self.rows(seq='c')), ['#CD.DEU.EU'])

    def test_rate_counts_deltas(self):
        self.base(seq='a')
        self.assertEqual(self.read(_head(seq='b', delta='a'), [('rx.1', 'MD4BBS')]), 'delta_applied')
        self.assertEqual(self.read(_head(seq='c', delta='b'), [('rx.1', 'MD3BBS')]), 'delta_applied')
        self.assertEqual(self.read(_head(seq='d', delta='c'), [('rx.1', '#CD.DEU.EU')]), 'rate')


class TestGoneTypes(_Base):
    """ SOLL 2 """
    def setUp(self):
        super().setUp()
        self.read(_head(), [_route(1, 'MD3BBS'), _route(2, 'MD4BBS')])
        self.read(_head(kind='links'), [_link(1, 'MD3BBS')])

    def test_rx_target_pattern(self):
        self.assertEqual(self.read(_head(seq='b', delta='a'), [('rx.1', '#CD.DEU.EU')]), 'delta_applied')
        for bad in ('host-name', 'A' * 31, 'MD3BBS:1'):
            with self.subTest(bad=bad):
                try:
                    text = nx.build(_head(seq='c', delta='b'), [('rx.1', bad)])
                except ValueError:
                    continue                    # build refuses it already (VALUE_RE)
                self.assertEqual(self.reader.read(_record(text)), 'damaged')

    def test_lx_call_pattern_and_length(self):
        self.assertEqual(self.read(_head(seq='b', kind='links', delta='a'), [('lx.1', 'MD3BBS-15')]),
                         'delta_applied')
        for bad in ('#AB.DEU', 'MD3BBS-123', 'ABCDEFG', 'MD3BBS.X'):
            with self.subTest(bad=bad):
                self.assertEqual(self.read(_head(seq='c', kind='links', delta='b'), [('lx.1', bad)]), 'damaged')

    def test_same_id_in_r_and_rx_damaged(self):
        self.assertEqual(self.read(_head(seq='b', delta='a'), [_route(1, 'MD3BBS'), ('rx.1', 'MD3BBS')]),
                         'damaged')
        self.assertEqual(self.read(_head(seq='b', kind='links', delta='a'), [_link(1, 'MD3BBS'),
                                                                             ('lx.1', 'MD3BBS')]), 'damaged')
        # counter test: different ids are fine
        self.assertEqual(self.read(_head(seq='b', delta='a'), [_route(1, 'MD5BBS'), ('rx.1', 'MD3BBS')]),
                         'delta_applied')

    def test_damaged_never_counts_seq(self):
        self.read(_head(seq='b', delta='a'), [_route(1, 'MD3BBS'), ('rx.1', 'MD3BBS')])
        self.assertEqual(self.seq.known('MD2BBS')['kinds']['routes']['seq'], nx.seq_value('a'))


class TestStoreKinds(unittest.TestCase):
    def test_netx_kinds_keep_four(self):
        d = tempfile.mkdtemp()
        try:
            st = NetRepStore(d, clock=lambda: NOW)
            for n in range(6):
                self.assertEqual(st.put('MD2BBS', 'netx_routes', rd.seq_period(nx.seq36(n + 1)), GEN, {'n': n}),
                                 'stored')
            self.assertEqual(st.list()['stations'][0]['kinds']['netx_routes']['n'], 4)
            self.assertEqual(st.put('MD2BBS', 'netx_routes', 'A001', GEN, {}), 'refused')   # upper case seq
            # same gen replaces only with same_gen (a part merged)
            self.assertEqual(st.put('MD2BBS', 'netx_routes', '0006', GEN, {'x': 1}), 'older')
            self.assertEqual(st.put('MD2BBS', 'netx_routes', '0006', GEN, {'x': 1}, same_gen=True), 'replaced')
        finally:
            shutil.rmtree(d, ignore_errors=True)


class TestBbsWiring(unittest.TestCase):
    def bbs(self, fwd):
        from bbs.bbs_main import BBS
        b = BBS.__new__(BBS)
        b._fwd_cfg = fwd
        return b

    def test_partner_switches(self):
        on = {'netx': True, 'netx_routes': True, 'netx_links': False}
        b = self.bbs({'MD2BBS': on, 'MD3BBS': {'netx_routes': True}, 'MD4BBS': {'netx': 1, 'netx_routes': True}})
        self.assertTrue(b._netx_allowed('MD2BBS', 'routes'))
        self.assertTrue(b._netx_allowed('md2bbs', 'routes'))
        for call, kind in (('MD2BBS', 'links'), ('MD2BBS', 'udb'), ('MD2BBS', 'ask'), ('MD3BBS', 'routes'),
                           ('MD4BBS', 'routes'), ('MD5BBS', 'routes')):
            with self.subTest(call=call, kind=kind):
                self.assertFalse(b._netx_allowed(call, kind))

    def test_kept_and_new_partner_off(self):
        from bbs import bbs_cfg_compat as k1
        new = k1.factory_new_partner({})
        self.assertEqual([new[k] for k in ('netx', 'netx_routes', 'netx_links', 'netx_udb', 'netx_interval')],
                         [False, False, False, False, 'weekly'])
        self.assertFalse(k1.netx_on({}, 'routes'))

    def test_key_store_error_means_expected(self):
        from bbs.bbs_main import BBS
        with mock.patch('UserDB.sync.hub.get_hub', side_effect=OSError('x')):
            self.assertEqual(BBS._netx_key('MD2BBS'), (None, True))

    def test_counts_in_netrep_list(self):
        from core.netrep import ui_port as up
        b = self.bbs({})
        core = mock.Mock(get_bbs=lambda: b)
        self.assertIsNone(up._netx_state(core))
        b._netx_reader = rd.Reader(None, None, OWN)
        b._netx_reader.counts['off'] = 2
        self.assertEqual(up._netx_state(core)['off'], 2)


if __name__ == '__main__':
    unittest.main()
