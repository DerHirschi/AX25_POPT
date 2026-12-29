""" NETX sender routes/links (bbs_netx.md 2.1, 3.2, 3.2.1, 5.1, 6.1; KOORDINATION>BBS-255). Invented calls only.
Every point with its counter test; the end-to-end case reads the sent parts back with bbs_netx_reader. """
import cli  # noqa: F401  (import order)
import os
import shutil
import stat
import tempfile
import time
import unittest

from bbs import bbs_netx as nx
from bbs import bbs_netx_reader as rd
from bbs import bbs_netx_send as ns
from core.netrep.store import NetRepStore

OWN = {'call': 'MD2BBS', 'bbs': 'MD2BBS.#AB.DEU.EU', 'sw': 'PoPT/2.127.99'}
ON = {'netx': True, 'netx_routes': True, 'netx_links': True}
MIN = 60


def _monday_0330(after: float) -> float:
    """ the local Monday 03:30 on or after `after` """
    t = after
    while True:
        tm = time.localtime(t)
        if tm.tm_wday == 0:
            at = time.mktime((tm.tm_year, tm.tm_mon, tm.tm_mday, 3, 30, 0, 0, 0, -1))
            if at >= after:
                return at
        t += 86400


MON = _monday_0330(1798761600.0)        # first Monday 03:30 after 2027-01-01


def _route(target, via='MD3BBS', hops=1, n30=5, tkind='B'):
    return (target, tkind, via, hops, 0, n30)


class _Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.now = MON - 2 * 86400
        self.seq = nx.SeqStore(self.dir, clock=lambda: self.now, persist=False)
        self.state = ns.SendState(self.dir, persist=False)
        self.sender = ns.Sender(self.state, self.seq, OWN, clock=lambda: self.now)
        self.rows = {'routes': ([_route('MD3BBS'), _route('MD4BBS')], False), 'links': ([], False)}
        self.out = []
        self.ok = True

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def send(self, call, kind, seq, part, n, text):
        self.out.append((call, kind, seq, part, n, text))
        return self.ok

    def step(self, at=None, change_on=True, pcfg=None, quiet=30):
        self.now = self.now if at is None else at
        self.state.partner('MD9BBS')['offset'] = 0
        return self.sender.step([('MD9BBS', ON if pcfg is None else pcfg)], lambda k: self.rows[k],
                                lambda c: None, self.send, change_on=change_on, quiet_min=quiet, now=self.now)

    def blocks(self):
        return [nx.parse(t)[1] for *_x, t in self.out]


class TestSchedule(_Base):
    def test_slots_weekly_monthly(self):
        self.assertEqual(ns.last_slot('weekly', MON + 1, 0), MON)
        before = ns.last_slot('weekly', MON - 1, 0)
        self.assertTrue(MON - 8 * 86400 < before < MON and time.localtime(before).tm_wday == 0)
        self.assertEqual(ns.next_slot('weekly', MON - 1, 0), MON)
        self.assertEqual(ns.last_slot('weekly', MON + 1000, 900), MON + 900)
        self.assertLessEqual(time.localtime(ns.last_slot('monthly', MON + 40 * 86400, 0)).tm_mday, 7)

    def test_switched_on_waits_for_slot(self):
        self.assertEqual(self.step(), 0)
        self.assertEqual(self.out, [])
        self.assertEqual(self.step(MON + 60), 2)            # routes and links at the slot
        self.assertEqual([o[1] for o in self.out], ['routes', 'links'])
        self.assertEqual(self.step(MON + 3600), 0)          # once per slot
        self.assertEqual(self.step(MON + 7 * 86400 + 60), 2)

    def test_offset_spread(self):
        self.step()
        self.state.partner('MD9BBS')['offset'] = 1200
        self.assertEqual(self.sender.step([('MD9BBS', ON)], lambda k: self.rows[k], lambda c: None, self.send,
                                          now=MON + 600), 0)
        self.assertEqual(self.sender.step([('MD9BBS', ON)], lambda k: self.rows[k], lambda c: None, self.send,
                                          now=MON + 1300), 2)
        self.assertTrue(all(0 <= ns._new_partner()['offset'] <= 1800 for _ in range(50)))

    def test_switch_off_nothing(self):
        for pcfg in ({}, {'netx': True}, {'netx': False, 'netx_routes': True}, {'netx': 1, 'netx_routes': True}):
            with self.subTest(pcfg=pcfg):
                self.assertEqual(self.step(MON + 60, pcfg=pcfg), 0)
        self.assertEqual(self.out, [])

    def test_monthly(self):
        pcfg = dict(ON, netx_interval='monthly')
        self.step(pcfg=pcfg)
        first = ns.next_slot('monthly', self.now, 0)
        self.assertEqual(self.step(first - 60, pcfg=pcfg), 0)
        self.assertEqual(self.step(first + 60, pcfg=pcfg), 2)


class TestParts(unittest.TestCase):
    def head(self):
        return dict(OWN, kind='routes', seq='a', gen='2027-01-01T03:30Z')

    def rows(self, n):
        return [(f'r.{i}', f'MD{i:03d},B,MD3BBS,1,0,5') for i in range(1, n + 1)]

    def test_one_part(self):
        texts, trunc = ns.split(self.head(), self.rows(3))
        self.assertEqual((len(texts), trunc), (1, False))
        self.assertNotIn('part', nx.parse(texts[0])[1]['head'])

    def test_many_parts_each_fits(self):
        texts, trunc = ns.split(self.head(), self.rows(400))
        self.assertFalse(trunc)
        self.assertGreater(len(texts), 1)
        heads = [nx.parse(t)[1]['head'] for t in texts]
        self.assertEqual([h['part'] for h in heads], [f'{i}/{len(texts)}' for i in range(1, len(texts) + 1)])
        self.assertTrue(all(len(t) <= nx.PART_MAX for t in texts))
        self.assertEqual(sum(len(nx.parse(t)[1]['rows']) for t in texts), 400)

    def test_over_eight_parts_trunc(self):
        texts, trunc = ns.split(self.head(), self.rows(400), parts_max=2)
        self.assertTrue(trunc)
        self.assertEqual(len(texts), 2)
        self.assertTrue(all(nx.parse(t)[1]['head'].get('trunc') == '1' for t in texts))

    def test_empty_run(self):
        texts, trunc = ns.split(self.head(), [])
        self.assertEqual((len(texts), nx.parse(texts[0])[0]), (1, 'ok'))


class TestChange(_Base):
    def setUp(self):
        super().setUp()
        self.step()
        self.step(MON + 60)                 # the whole runs: the base
        self.out.clear()

    def test_change_after_quiet_time_delta(self):
        self.rows['routes'] = ([_route('MD3BBS', hops=2), _route('MD4BBS')], False)
        self.assertEqual(self.step(MON + 120), 0)                   # quiet time running
        self.assertEqual(self.step(MON + 120 + 29 * MIN), 0)
        self.assertEqual(self.step(MON + 120 + 31 * MIN), 1)
        block = self.blocks()[0]
        self.assertEqual(block['head']['delta'], nx.seq36(1))         # on the whole routes run
        self.assertEqual([v for _k, v in block['rows']], ['MD3BBS,B,MD3BBS,2,0,5'])

    def test_further_change_restarts_quiet(self):
        self.rows['routes'] = ([_route('MD3BBS', hops=2), _route('MD4BBS')], False)
        self.step(MON + 120)
        self.rows['routes'] = ([_route('MD3BBS', hops=3), _route('MD4BBS')], False)
        self.step(MON + 120 + 20 * MIN)
        self.assertEqual(self.step(MON + 120 + 31 * MIN), 0)
        self.assertEqual(self.step(MON + 120 + 51 * MIN), 1)

    def test_drift_never_triggers(self):
        self.rows['routes'] = ([(*_route('MD3BBS')[:4], 7, 9), _route('MD4BBS')], False)     # age_d, n30
        self.assertEqual(self.step(MON + 3 * 3600), 0)
        self.assertEqual(self.out, [])

    def test_went_back(self):
        old = self.rows['routes']
        self.rows['routes'] = ([_route('MD3BBS', hops=2), _route('MD4BBS')], False)
        self.step(MON + 120)
        self.rows['routes'] = old
        self.assertEqual(self.step(MON + 120 + 40 * MIN), 0)
        self.assertEqual(self.sender.counts['went_back'], 1)

    def test_one_a_day(self):
        self.rows['routes'] = ([_route('MD3BBS', hops=2), _route('MD4BBS')], False)
        self.step(MON + 120)
        self.assertEqual(self.step(MON + 120 + 31 * MIN), 1)
        self.rows['routes'] = ([_route('MD3BBS', hops=3), _route('MD4BBS')], False)
        self.step(MON + 3 * 3600)
        self.assertEqual(self.step(MON + 4 * 3600), 0)              # daily cap
        nxt = MON + 86400 * 2
        self.assertEqual(self.step(nxt), 1)                        # next UTC day

    def test_interval_soon_waits(self):
        self.rows['routes'] = ([_route('MD3BBS', hops=2), _route('MD4BBS')], False)
        late = MON + 7 * 86400 - 20 * 3600
        self.step(late)
        self.assertEqual(self.step(late + 40 * MIN), 0)             # the whole run within 24 h carries it

    def test_big_delta_goes_whole(self):
        self.rows['routes'] = ([_route('MD5BBS'), _route('MD6BBS')], False)
        self.step(MON + 120)
        self.assertEqual(self.step(MON + 120 + 31 * MIN), 1)
        self.assertNotIn('delta', self.blocks()[0]['head'])

    def test_switch_off_change_update(self):
        self.rows['routes'] = ([_route('MD3BBS', hops=2), _route('MD4BBS')], False)
        self.step(MON + 120, change_on=False)
        self.assertEqual(self.step(MON + 120 + 31 * MIN, change_on=False), 0)

    def test_back_to_base_after_delta_whole(self):
        old = self.rows['routes']
        self.rows['routes'] = ([_route('MD3BBS', hops=2), _route('MD4BBS')], False)
        self.step(MON + 120)
        self.step(MON + 120 + 31 * MIN)
        self.rows['routes'] = old
        self.step(MON + 86400 * 2)
        self.out.clear()
        self.assertEqual(self.step(MON + 86400 * 2 + 31 * MIN), 1)
        self.assertNotIn('delta', self.blocks()[0]['head'])


class TestSafety(_Base):
    def test_ip_drops_run(self):
        self.step()
        self.rows['links'] = ([('MD3BBS', 'F', 'R', '1', '90', '0')], False)
        orig = ns.has_ip
        ns.has_ip = lambda text: 'MD3BBS,F' in text
        try:
            self.assertEqual(self.step(MON + 60), 1)                # routes go, links dropped
        finally:
            ns.has_ip = orig
        self.assertEqual(self.sender.counts['ip_dropped'], 1)
        self.assertTrue(ns.has_ip('l.1=MD3BBS 203.0.113.5'))
        self.assertFalse(ns.has_ip('bbs=MD2BBS.#AB.DEU.EU'))

    def test_no_seq_no_mail(self):
        self.step()
        self.seq.next_seq = lambda: None
        self.assertEqual(self.step(MON + 60), 0)
        self.assertEqual((self.out, self.sender.counts['no_seq']), ([], 2))

    def test_not_queued_stays_due(self):
        self.step()
        self.ok = False
        self.assertEqual(self.step(MON + 60), 0)
        self.ok = True
        self.assertEqual(self.step(MON + 120), 2)

    def test_send_now_once_a_day(self):
        self.step()
        n = self.sender.send_now('MD9BBS', ON, lambda k: self.rows[k], lambda c: None, self.send, now=self.now)
        self.assertEqual(n, 2)
        self.assertEqual(self.sender.send_now('MD9BBS', ON, lambda k: self.rows[k], lambda c: None, self.send,
                                              now=self.now + 60), 0)
        self.assertEqual(self.sender.send_now('MD9BBS', ON, lambda k: self.rows[k], lambda c: None, self.send,
                                              now=self.now + 86400), 2)

    def test_signed_runs(self):
        self.step()
        self.sender.step([('MD9BBS', ON)], lambda k: self.rows[k], lambda c: b'k' * 32, self.send, now=MON + 60)
        self.assertTrue(all(b['sig'] for b in self.blocks()))


class TestState(unittest.TestCase):
    def test_file_0600_round_trip_and_broken(self):
        d = tempfile.mkdtemp()
        try:
            st = ns.SendState(d)
            st.partner('MD9BBS')['kinds']['routes'] = {'whole_seq': 3, 'whole_ts': 5.0, 'snap': {'X': ['B']},
                                                       'sent': None}
            self.assertTrue(st.save())
            path = os.path.join(d, ns.FILE_NAME)
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
            self.assertEqual(ns.SendState(d).get('MD9BBS')['kinds']['routes']['whole_seq'], 3)
            for bad in ('{"v": 1, "partners": {"MD9BBS": {"offset": 99999, "kinds": {}, "now_day": {}}}}',
                        '{"v": 1, "partners": {"x y": {}}}', 'no json',
                        '{"v": 1, "partners": {"MD9BBS": {"offset": 1, "kinds": {"routes": {"whole_seq": true}},'
                        ' "now_day": {}}}}'):
                with self.subTest(bad=bad):
                    with open(path, 'w') as f:
                        f.write(bad)
                    self.assertEqual(ns.SendState(d).get('MD9BBS'), {})
        finally:
            shutil.rmtree(d, ignore_errors=True)


class TestEndToEnd(_Base):
    """ the sender's parts read back by the reader of the partner: whole run, then the delta applied """
    def test_whole_then_delta(self):
        peer = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, peer, True)
        store = NetRepStore(peer, clock=lambda: self.now)
        reader = rd.Reader(store, nx.SeqStore(peer, clock=lambda: self.now, persist=False), 'MD9BBS',
                           allowed=lambda c, k: True)

        def deliver():
            res = []
            for _call, _kind, _seq, _part, _n, text in self.out:
                res.append(reader.read({'sender': 'NETX', 'sender_bbs': OWN['bbs'], 'partner': 'MD2BBS',
                                        'path': ['R:270104/0330Z @:MD2BBS.#AB.DEU.EU'], 'msg': text.encode()}))
            self.out.clear()
            return res

        self.rows['routes'] = ([_route(f'MD{i}X', n30=9 - i) for i in range(3, 9)], False)
        self.step()
        self.step(MON + 60)
        self.assertEqual(deliver(), ['stored', 'stored'])
        self.rows['routes'] = ([_route(f'MD{i}X', n30=9 - i) for i in range(3, 8)], False)    # MD8X gone
        self.step(MON + 120)
        self.step(MON + 120 + 31 * MIN)
        self.assertEqual(deliver(), ['delta_applied'])
        got = store.get('MD2BBS', 'netx_routes', rd.seq_period(nx.seq36(3)))
        self.assertEqual(sorted(r[0] for r in got['data']['rows']), [f'MD{i}X' for i in range(3, 8)])


class TestBbsGlue(unittest.TestCase):
    """ BBS._netx_send_pn / _netx_partners / _netx_send_task """
    def setUp(self):
        from unittest import mock
        from bbs.bbs_main import BBS
        from bbs.bbs_partner_sid import PartnerSid
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        b = object.__new__(BBS)
        b._logTag = 't '
        b._pms_cfg = {'user': 'MD2BBS'}
        b._own_bbs_address = 'MD2BBS.#AB.DEU.EU'
        b._fwd_cfg = {'MD9BBS': dict(ON, regio='#CD.DEU.EU'), 'MD8BBS': dict(ON, regio='#CD.DEU.EU'),
                      'MD7BBS': dict(ON, regio='#CD.DEU.EU'), 'MD6BBS': {'regio': '#CD.DEU.EU'}}
        b.new_msg = mock.Mock(return_value=7)
        b.add_local_msg_to_fwd_by_id = mock.Mock(return_value=True)
        sid = b._partner_sid = PartnerSid(self.dir, persist=False)
        sid.note('MD9BBS', 'PoPTBOX', '2.127.99')
        sid.note('MD8BBS', 'PoPTBOX', '2.127.96')       # older than the reader (NETX_SOFTWARE)
        sid.note('MD7BBS', 'FBB', '7.0.10')
        sid.note('MD6BBS', 'PoPTBOX', '2.127.99')       # netx off
        self.box = b

    def test_only_popt_partners_of_min_version(self):
        self.assertEqual([c for c, _p in self.box._netx_partners()], ['MD9BBS'])

    def test_pn_form(self):
        self.assertTrue(self.box._netx_send_pn('MD9BBS', 'routes', 1406, 2, 3, 'a\nb'))
        msg = self.box.new_msg.call_args[0][0]
        self.assertEqual((msg['message_type'], msg['sender'], msg['sender_bbs'], msg['receiver'],
                          msg['recipient_bbs'], msg['subject'], msg['bid_mid'], msg['msg']),
                         ('P', 'NETX', 'MD2BBS.#AB.DEU.EU', 'NETX', 'MD9BBS.#CD.DEU.EU', 'NETX routes 132',
                          'N01322MD2BBS', b'a\rb\r'))
        self.box.add_local_msg_to_fwd_by_id.assert_called_once_with(7, fwd_bbs_call='MD9BBS')

    def test_pn_not_queued(self):
        self.box.add_local_msg_to_fwd_by_id.return_value = False
        self.assertFalse(self.box._netx_send_pn('MD9BBS', 'links', 1, 1, 1, 'x'))
        self.box._fwd_cfg['MD9BBS']['regio'] = ''
        self.assertFalse(self.box._netx_send_pn('MD9BBS', 'links', 1, 1, 1, 'x'))

    def test_box_keys(self):
        self.assertEqual([self.box._netx_box_key(k) for k in ('netx_change_update', 'netx_change_quiet_min',
                                                               'netx_tell_ip_links')], [True, 30, False])
        self.box._pms_cfg.update(netx_change_update=False, netx_change_quiet_min=5, netx_tell_ip_links=1)
        self.assertEqual([self.box._netx_box_key(k) for k in ('netx_change_update', 'netx_change_quiet_min',
                                                               'netx_tell_ip_links')], [False, 30, False])

    def test_link_candidates(self):
        from types import SimpleNamespace as NS
        from bbs import bbs_netx_change as nc
        peers = [NS(call='MD4NOD', port_id=1, link_state='up', heard_t=time.time() - 3 * 86400),
                 NS(call='MD5NOD', port_id=2, link_state='connecting', heard_t=0)]
        ports = {1: NS(port_kind='KISS'), 2: NS(port_kind='AXIP')}
        self.box._port_handler = NS(get_routing_engine=lambda: NS(db=NS(peers=peers)), get_all_ports=lambda: ports)
        src = NS(partners=('MD9BBS',), own_path_digis=('MD3DIG',))
        cands = self.box._netx_link_candidates(src)
        rows, _t = nc.links_rows(cands, lambda c: True, tell_ip=False)
        self.assertEqual(rows, [('MD3DIG', 'D', '', '', '', '0'), ('MD4NOD', 'N', 'R', '1', '', '3'),
                                ('MD5NOD', 'N', '', '', '', '0'), ('MD9BBS', 'F', '', '', '', '0')])
        rows, _t = nc.links_rows(cands, lambda c: True, tell_ip=True)
        self.assertIn(('MD5NOD', 'N', 'I', '', '', '0'), rows)

    def test_task_every_5_min_and_no_partner(self):
        self.box._fwd_cfg = {}
        self.assertEqual(self.box._netx_send_task(1000.0), 0)
        self.box._netx_send_next = 2000.0
        self.box._netx_partners = lambda: self.fail('ran before its time')
        self.assertEqual(self.box._netx_send_task(1500.0), 0)


if __name__ == '__main__':
    unittest.main()
