"""NETX S2 (bbs_netx.md 3.3/3.4, PRIO 129 a, KOORDINATION>BBS-195): the reader of the POPT-STATUS reports other
stations send (bbs/bbs_status_reader.py) and the report store (core/netrep). Invented calls (MD<n>xxx) only."""
import os
import shutil
import stat
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from bbs import bbs_status_reader as sr
from core.netrep import store as ns
from core.notify import status_block as sb

NOW = 1798761600.0          # 2027-01-01 00:00 UTC
OWN = 'MD1BBS'


def block(bbs='MD2BBS.#AB.DEU.EU', period=(2026, 12), now=NOW, call='MD2ABC'):
    return sb.build_block({'station': {'call': call, 'bbs': bbs, 'version': '2.127'}, 'period': period,
                           'conn': (3, 1)}, now)


def bulletin(text, sender_bbs='MD2BBS.#AB.DEU.EU', origin='MD2BBS', topic='POPTST', typ='B', flag='', top='MD3BBS'):
    path = [f'R:261231/1200Z @:{top}.#AB.DEU.EU #:7 $:PS2612MD2BBS',
            f'R:261231/1100Z @:{origin}.#AB.DEU.EU #:1 $:PS2612MD2BBS']
    return {'message_type': typ, 'flag': flag, 'receiver': topic, 'sender_bbs': sender_bbs, 'path': path,
            'msg': ('Status MD2BBS\r\n' + text + '\r\n73\r\n').encode('ascii'), 'bid_mid': 'PS2612MD2BBS'}


class TmpStore(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_netrep_')
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.clock = [NOW]
        self.store = ns.NetRepStore(self.dir, clock=lambda: self.clock[0])

    def reader(self, own=OWN, topic='POPTST'):
        return sr.StatusReader(store_getter=lambda: self.store, own_call_getter=lambda: own,
                               topic_getter=lambda: topic)


class TestStore(TmpStore):
    def test_put_replace_older(self):
        data = {'call': 'MD2ABC', 'conn': '3,1'}
        self.assertEqual(self.store.put('MD2BBS', 'status_m', '2026-12', '2027-01-01T03:00Z', data), 'stored')
        self.assertEqual(self.store.put('MD2BBS', 'status_m', '2026-12', '2027-01-01T03:00Z', data), 'older')
        self.assertEqual(self.store.put('MD2BBS', 'status_m', '2026-12', '2026-12-31T03:00Z', data), 'older')
        self.assertEqual(self.store.put('MD2BBS', 'status_m', '2026-12', '2027-01-02T03:00Z', {'x': '1'},
                                        via='MD3BBS'), 'replaced')
        got = self.store.get('MD2BBS', 'status_m')
        self.assertEqual((got['period'], got['gen'], got['via'], got['data'], got['signed']),
                         ('2026-12', '2027-01-02T03:00Z', 'MD3BBS', {'x': '1'}, False))

    def test_refused(self):
        gen = '2027-01-01T03:00Z'
        for args in (('MD2BBS.#AB', 'status_m', '2026-12', gen, {}), ('md2/bbs', 'status_m', '2026-12', gen, {}),
                     ('MD2BBS', 'netx', '2026-12', gen, {}), ('MD2BBS', 'status_m', '2026-13', gen, {}),
                     ('MD2BBS', 'status_m', '2026-W52', gen, {}), ('MD2BBS', 'status_w', '2026-12', gen, {}),
                     ('MD2BBS', 'status_m', '2026-12', 'yesterday', {}), ('MD2BBS', 'status_m', '2026-12', gen, []),
                     ('MD2BBS', 'status_m', '2026-12', gen, {'x': 'y' * ns.DATA_MAX})):
            self.assertEqual(self.store.put(*args), 'refused', args)
        self.assertEqual(self.store.list()['total'], 0)

    def test_file_0600(self):
        self.store.put('MD2BBS', 'status_m', '2026-12', '2027-01-01T03:00Z', {})
        mode = stat.S_IMODE(os.stat(os.path.join(self.dir, ns.FILE_NAME)).st_mode)
        self.assertEqual(mode & 0o077, 0)

    def test_keep_13_months_and_26_weeks(self):
        for m in range(1, 16):              # 15 months: 2025-10 .. 2026-12
            y, mo = (2025, 9 + m) if m <= 3 else (2026, m - 3)
            self.store.put('MD2BBS', 'status_m', f'{y}-{mo:02d}', '2027-01-01T03:00Z', {})
        for w in range(1, 29):
            self.store.put('MD2BBS', 'status_w', f'2026-W{w:02d}', '2027-01-01T03:00Z', {})
        row = self.store.list()['stations'][0]
        self.assertEqual(row['kinds']['status_m'], {'period': '2026-12', 'gen': '2027-01-01T03:00Z', 'n': 13})
        self.assertEqual(row['kinds']['status_w']['n'], 26)
        self.assertIsNone(self.store.get('MD2BBS', 'status_m', '2025-11'))     # the two oldest went
        self.assertIsNotNone(self.store.get('MD2BBS', 'status_m', '2025-12'))
        self.assertEqual(self.store.list()['truncated'], {'rows': 4, 'stations': 0, 'via': 0})

    def test_500_stations_oldest_heard_out(self):
        with mock.patch.object(ns, 'STATIONS_MAX', 3):
            for n, call in enumerate(('MD2AAA', 'MD2BBB', 'MD2CCC', 'MD2DDD')):
                self.clock[0] = NOW + n
                self.store.put(call, 'status_m', '2026-12', '2027-01-01T03:00Z', {})
            self.clock[0] = NOW + 10            # a fresh report of the oldest keeps it, the next oldest goes
            calls = [s['call'] for s in self.store.list()['stations']]
        self.assertEqual(calls, ['MD2DDD', 'MD2CCC', 'MD2BBB'])
        self.assertEqual(self.store.list()['truncated']['stations'], 1)

    def test_gen_far_ahead_refused(self):
        """ SECURITY>BBS-108 SOLL 1: a gen of '2099' would hold its period for ever """
        self.assertEqual(ns.gen_epoch('2027-01-01T00:00Z'), NOW)
        for gen in ('2099-12-01T03:00Z', '2026-13-40T03:00Z'):
            self.assertEqual(self.store.put('MD2BBS', 'status_m', '2026-12', gen, {}), 'refused', gen)
        ahead_ok = time.strftime('%Y-%m-%dT%H:%MZ', time.gmtime(NOW + ns.GEN_AHEAD_S - 60))
        ahead_no = time.strftime('%Y-%m-%dT%H:%MZ', time.gmtime(NOW + ns.GEN_AHEAD_S + 120))
        self.assertEqual(self.store.put('MD2BBS', 'status_m', '2026-12', ahead_no, {}), 'refused')
        self.assertEqual(self.store.put('MD2BBS', 'status_m', '2026-12', ahead_ok, {}), 'stored')

    def test_the_real_report_after_a_refused_future_one(self):
        self.store.put('MD2BBS', 'status_m', '2026-12', '2099-01-01T00:00Z', {'fake': '1'})
        real = time.strftime('%Y-%m-%dT%H:%MZ', time.gmtime(NOW))
        self.assertEqual(self.store.put('MD2BBS', 'status_m', '2026-12', real, {'x': '1'}), 'stored')
        self.assertEqual(self.store.get('MD2BBS', 'status_m')['data'], {'x': '1'})

    def test_one_partner_cannot_push_out_the_others(self):
        """ SECURITY>BBS-108 SOLL 2: a partner with made-up boxes loses its own oldest, not those of others """
        gen = time.strftime('%Y-%m-%dT%H:%MZ', time.gmtime(NOW))
        with mock.patch.object(ns, 'STATIONS_MAX', 6), mock.patch.object(ns, 'VIA_STATIONS_MAX', 3):
            for n, call in enumerate(('MD2AAA', 'MD2BBB')):
                self.clock[0] = NOW + n
                self.store.put(call, 'status_m', '2026-12', gen, {}, via='MD3OK')
            for n in range(6):                  # MD4BAD floods: 6 made-up boxes
                self.clock[0] = NOW + 10 + n
                self.store.put(f'MD5X{n:02d}', 'status_m', '2026-12', gen, {}, via='MD4BAD')
            calls = {s['call'] for s in self.store.list()['stations']}
            trunc = self.store.list()['truncated']
        self.assertEqual(calls, {'MD2AAA', 'MD2BBB', 'MD5X03', 'MD5X04', 'MD5X05'})
        self.assertEqual((trunc['via'], trunc['stations']), (3, 0))

    def test_via_limit_keeps_the_rows_of_another_partner(self):
        gen = time.strftime('%Y-%m-%dT%H:%MZ', time.gmtime(NOW))
        with mock.patch.object(ns, 'VIA_STATIONS_MAX', 1):
            self.store.put('MD2AAA', 'status_m', '2026-12', gen, {}, via='MD3OK')
            self.store.put('MD2AAA', 'status_w', '2026-W52', gen, {}, via='MD4BAD')
            self.clock[0] = NOW + 5
            self.store.put('MD5X00', 'status_w', '2026-W52', gen, {}, via='MD4BAD')
        self.assertIsNotNone(self.store.get('MD2AAA', 'status_m'))          # MD3OK's row stays
        self.assertIsNone(self.store.get('MD2AAA', 'status_w'))             # MD4BAD's own oldest went

    def test_list_pages(self):
        for n in range(5):
            self.clock[0] = NOW + n
            self.store.put(f'MD{n}BBS', 'status_m', '2026-12', '2027-01-01T03:00Z', {})
        first = self.store.list(0, 2)
        self.assertEqual(([s['call'] for s in first['stations']], first['total'], first['next']),
                         (['MD4BBS', 'MD3BBS'], 5, 2))
        last = self.store.list(4, 2)
        self.assertEqual(([s['call'] for s in last['stations']], last['next']), (['MD0BBS'], None))
        self.assertEqual(len(self.store.list(0, 10 ** 6)['stations']), 5)       # capped at PAGE_MAX, not more
        self.assertIsNone(self.store.get('MD9BBS', 'status_m'))
        self.assertIsNone(self.store.get('MD0BBS', 'other'))


class TestReader(TmpStore):
    def test_report_of_a_partner_is_stored(self):
        rd = self.reader()
        self.assertTrue(rd.take(bulletin(block()), 'MD3BBS'))
        self.assertEqual(rd.state()['waiting'], 1)
        self.assertEqual(rd.run(), 1)
        got = self.store.get('MD2BBS', 'status_m')
        self.assertEqual((got['period'], got['via'], got['data']['call'], got['data']['conn']),
                         ('2026-12', 'MD3BBS', 'MD2ABC', '3,1'))
        self.assertEqual(rd.state()['counts']['stored'], 1)

    def test_weekly(self):
        rd = self.reader()
        rd.take(bulletin(block(period=(2026, 52, 1))), 'MD3BBS')
        rd.run()
        self.assertEqual(self.store.get('MD2BBS', 'status_w')['period'], '2026-W52')

    def test_origin_checks(self):
        """ the box of the block must be the sender's BBS and the lowest R: line; never the own box """
        cases = ((bulletin(block(), sender_bbs='MD4BBS.#AB.DEU.EU'), 'foreign'),
                 (bulletin(block(), origin='MD4BBS'), 'foreign'),
                 (bulletin(block(bbs='MD4BBS.#AB.DEU.EU')), 'foreign'),
                 (bulletin(block(bbs='')), 'foreign'),
                 (bulletin(block(bbs=f'{OWN}.#AB.DEU.EU'), sender_bbs=OWN, origin=OWN), 'own'),
                 (dict(bulletin(block()), path=[]), 'foreign'))
        for msg, want in cases:
            rd = self.reader()
            self.assertTrue(rd.take(msg, 'MD3BBS'))
            rd.run()
            self.assertEqual(rd.state()['counts'][want], 1, want)
        self.assertEqual(self.store.list()['total'], 0)

    def test_the_top_r_line_does_not_count(self):
        """ the last hop (top R: line) may be any box; only the lowest is the origin """
        rd = self.reader()
        rd.take(bulletin(block(), top='MD7XXX'), 'MD3BBS')
        rd.run()
        self.assertEqual(rd.state()['counts']['stored'], 1)

    def test_damaged_and_unsupported(self):
        text = block()
        bad = text.replace('conn=3,1', 'conn=3,2')                      # crc no longer fits
        v2 = text.replace('fmt=POPT-STATUS/1', 'fmt=POPT-STATUS/2')
        for raw, want in ((bad, 'damaged'), (v2, 'unsupported'), (text + '\n' + text, 'damaged')):
            rd = self.reader()
            rd.take(bulletin(raw), 'MD3BBS')
            rd.run()
            self.assertEqual(rd.state()['counts'][want], 1, want)

    def test_not_taken(self):
        rd = self.reader(topic='MYREP')
        self.assertFalse(rd.take(bulletin(block()), 'MD3BBS'))                 # other topic
        self.assertTrue(rd.take(bulletin(block(), topic='MYREP'), 'MD3BBS'))
        rd = self.reader()
        self.assertFalse(rd.take(bulletin(block(), typ='P'), 'MD3BBS'))
        self.assertFalse(rd.take(bulletin(block(), flag='H'), 'MD3BBS'))
        self.assertFalse(rd.take(bulletin('no block here'), 'MD3BBS'))
        self.assertFalse(rd.take(bulletin(block() + 'x' * sr.TEXT_MAX), 'MD3BBS'))
        self.assertEqual(rd.state()['waiting'], 0)

    def test_queue_bound_and_step(self):
        rd = self.reader()
        for _ in range(sr.QUEUE_MAX):
            self.assertTrue(rd.take(bulletin(block()), 'MD3BBS'))
        with self.assertLogs('BBS', 'WARNING'):
            self.assertFalse(rd.take(bulletin(block()), 'MD3BBS'))
        self.assertEqual(rd.state()['counts']['queue_full'], 1)
        self.assertEqual(rd.run(), sr.STEP_MAX)
        self.assertEqual(rd.state()['waiting'], sr.QUEUE_MAX - sr.STEP_MAX)

    def test_younger_gen_replaces(self):
        rd = self.reader()
        rd.take(bulletin(block(now=NOW)), 'MD3BBS')
        rd.take(bulletin(block(now=NOW + 3600)), 'MD3BBS')
        rd.take(bulletin(block(now=NOW)), 'MD3BBS')
        rd.run()
        self.assertEqual({k: v for k, v in rd.state()['counts'].items() if v},
                         {'stored': 1, 'replaced': 1, 'older': 1})


class TestWiring(TmpStore):
    def test_bbs_only_for_configured_partners(self):
        from bbs.bbs_main import BBS
        rd = self.reader()
        bbs = SimpleNamespace(_fwd_cfg={'MD3BBS': {}}, get_status_reader=lambda: rd)
        self.assertFalse(BBS.note_status_bulletin(bbs, bulletin(block()), 'MD9BBS'))
        self.assertTrue(BBS.note_status_bulletin(bbs, bulletin(block()), 'MD3BBS-1'))

    def test_cron_step_registered(self):
        from bbs.bbs_main import BBS
        bbs = SimpleNamespace(**{name: (lambda: None) for name in dir(BBS) if name.endswith('_task')})
        bbs._prune_dead_fwd_conns = lambda: None
        steps = dict(BBS._main_cron_steps(bbs))
        self.assertIn('status_reader', steps)
        rd = self.reader()
        rd.take(bulletin(block()), 'MD3BBS')
        BBS._status_reader_task(type('B', (), {})())          # no reader yet: nothing happens
        holder = type('B', (), {})()
        holder._status_reader = rd
        BBS._status_reader_task(holder)
        self.assertEqual(rd.state()['counts']['stored'], 1)

    def test_forward_session_hands_it_over(self):
        from bbs.bbs_fwd_connection import BBSConnection
        got = []
        conn = SimpleNamespace(_bbs=SimpleNamespace(note_status_bulletin=lambda msg, partner: got.append(partner)),
                               _rx_msg_header={'B1': {'x': 1}}, _dest_bbs_call='MD3BBS', _logTag='')
        BBSConnection._note_status_bulletin(conn, 'B1')
        self.assertEqual(got, ['MD3BBS'])
        import inspect
        src = inspect.getsource(BBSConnection)
        self.assertLess(src.index('self._note_wp_bulletin(bid)'), src.index('self._note_status_bulletin(bid)'))

    def test_facade(self):
        from core.ui_port.queries import QUERIES
        import core.netrep.ui_port as up
        for name in ('netrep.list', 'netrep.get'):
            q = QUERIES[name]
            self.assertEqual((q.role, q.slow, q.local_only), ('admin', True, False), name)
        self.store.put('MD2BBS', 'status_m', '2026-12', '2027-01-01T03:00Z', {'call': 'MD2ABC'})
        rd = self.reader()
        bbs = type('B', (), {})()
        bbs._status_reader = rd
        core = SimpleNamespace(get_bbs=lambda: bbs)
        with mock.patch('core.netrep.store.get_store', return_value=self.store):
            listed = up._list(core, 'c1', 0, 100)
            one = up._get(core, 'c1', 'MD2BBS', 'status_m', '')
        self.assertEqual(listed['stations'][0]['call'], 'MD2BBS')
        self.assertEqual(listed['reader']['waiting'], 0)
        self.assertEqual(one['data'], {'call': 'MD2ABC'})
        with mock.patch('core.netrep.store.get_store', return_value=self.store):
            self.assertIsNone(up._list(SimpleNamespace(get_bbs=lambda: None), 'c1', 0, 1)['reader'])     # BBS off

    def test_answer_size_at_the_limits(self):
        """ a full page of 100 stations with both kinds stays far below the 256 KiB of the remote GUI """
        import json
        for n in range(ns.PAGE_MAX):
            call = f'MD{n % 10}{chr(65 + n // 26 % 26)}{chr(65 + n % 26)}X'
            self.store.put(call, 'status_m', '2026-12', '2027-01-01T03:00Z', {})
            self.store.put(call, 'status_w', '2026-W52', '2027-01-01T03:00Z', {})
        page = self.store.list(0, ns.PAGE_MAX)
        self.assertEqual(len(page['stations']), ns.PAGE_MAX)
        self.assertLess(len(json.dumps(page)), 64 * 1024)
        values = sb.parse_block(block())[1]
        values.update({f'x.{i}': 'A' * 40 for i in range(100)})
        self.store.put('MD2BBS', 'status_m', '2026-11', '2027-01-01T03:00Z', values)
        self.assertLess(len(json.dumps(self.store.get('MD2BBS', 'status_m', '2026-11'))), 16 * 1024)


if __name__ == '__main__':
    unittest.main()
