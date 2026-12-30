"""
bbs_netx.md 3.2.3 (KOORDINATION>BBS-266, variant A): WP and NETX in one mail to a partner that reads it.
A partner of PoPT 2.127.101 or later (NETX_SOFTWARE 'wp') with NETX on gets its due WP /U lines before the block of
part 1 of its next NETX run (then one empty line); they wait at most one wp_out_interval (wait_since, kept over a
restart), then they go alone. Every other partner keeps two mails. The reader hands the lines before the block to
WP in (rank W) and the block to the NETX reader; a 2.127.99 reader ignores the text before the block (counter test
of the version switch). Calls MD<n>xxx, addresses invented.
"""
import cli  # noqa: F401  (import order)
import datetime
import shutil
import tempfile
import time
import unittest
from unittest import mock

from bbs import bbs_netx as nx
from bbs import bbs_netx_reader as rd
from bbs import bbs_netx_send as ns
from bbs import bbs_wp_out as wo
from core.netrep.store import NetRepStore
from log_assert import assert_no_logs

OWN = {'call': 'MD2BBS', 'bbs': 'MD2BBS.#AB.DEU.EU', 'sw': 'PoPT/2.127.101'}
ON = {'netx': True, 'netx_routes': True, 'netx_links': False, 'wp_out': 'on', 'wp_out_interval': 'daily',
      'regio': '#CD.DEU.EU'}
DAY = 86400


def _row(i, qth='Musterstadt'):
    return {'rev': i, 'call': f'MD2A{chr(64 + i)}', 'haddr': 'MD2BBS.#AB.DEU.EU', 'zip': '12345', 'name': 'Anna',
            'qth': qth, 'changed_date': datetime.date(2026, 12, 1)}


class FakeUserDb:
    """ wp_rows of the user DB: rows with a revision above the cursor, oldest first, `limit` rows -> the cursor of
        the last row looked at """
    def __init__(self, rows):
        self.rows = list(rows)

    def wp_rows(self, cursor, limit):
        out, new = [], cursor
        for row in sorted(self.rows, key=lambda r: r['rev']):
            if row['rev'] <= cursor:
                continue
            if len(out) >= limit:
                break
            new = row['rev']
            out.append({k: v for k, v in row.items() if k != 'rev'})
        return out, new


class _Box(unittest.TestCase):
    """ a BBS with the real WP out, NETX sender, SID store; the queue and the user DB are fakes """
    VERSION = '2.127.101'

    def setUp(self):
        from bbs.bbs_main import BBS
        from bbs.bbs_partner_sid import PartnerSid
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        b = object.__new__(BBS)
        b._logTag = 't '
        b._pms_cfg = {'user': 'MD2BBS'}
        b._own_bbs_address = OWN['bbs']
        b._fwd_cfg = {'MD9BBS': dict(ON)}
        self.mails = []
        b.new_msg = mock.Mock(side_effect=self._new_msg)
        b.add_local_msg_to_fwd_by_id = mock.Mock(return_value=True)
        self.db = FakeUserDb([_row(i) for i in range(1, 4)])
        b.get_userDB = lambda: self.db
        sid = b._partner_sid = PartnerSid(self.dir, persist=False)
        sid.note('MD9BBS', 'PoPTBOX', self.VERSION)
        b._wp_out = wo.WpOut(self.dir, persist=True)
        self.now = time.time()
        seq = nx.SeqStore(self.dir, clock=lambda: self.now, persist=False)
        b._netx_sender = ns.Sender(ns.SendState(self.dir, persist=False), seq, OWN, clock=lambda: self.now)
        b._netx_sender.wp_part = b._netx_wp_part
        self.routes = ([('MD3BBS', 'B', 'MD3BBS', 1, 0, 5)], False)
        self.box = b

    def _new_msg(self, msg):
        self.mails.append(dict(msg))
        return len(self.mails)

    def netx_run(self):
        """ 'send now': one whole run of routes """
        return self.box.netx_send_now('MD9BBS')

    def texts(self, sender=None):
        return [m['msg'].decode('ascii').replace('\r', '\n') for m in self.mails
                if sender is None or m['sender'] == sender]

    def wp_task(self, now):
        self.box._wp_out_next = 0
        return self.box._wp_out_task(now)


def _patch_rows(case):
    case.box._netx_rows_of = lambda kind: case.routes if kind == 'routes' else ([], False)


class Joined(_Box):
    def setUp(self):
        super().setUp()
        _patch_rows(self)

    def test_t1_one_mail_with_both_parts(self):
        self.assertEqual(self.netx_run(), 1)
        self.assertEqual(len(self.mails), 1)
        text = self.texts()[0]
        head, block = text.split(nx.BEGIN)
        lines = head.split('\n')
        self.assertEqual(lines[:3], [f'On 261201 MD2A{c}/U @ MD2BBS.#AB.DEU.EU zip 12345 Anna Musterstadt'
                                     for c in 'ABC'])
        self.assertEqual(lines[3:], ['', ''])            # one empty line, then the block
        self.assertEqual(nx.parse(text)[0], 'ok')
        self.assertEqual(self.box._wp_out.cursor('MD9BBS'), 3)
        self.assertEqual(self.box._netx_sender.counts['wp_joined'], 1)
        self.assertEqual(self.wp_task(time.time()), 0)                  # sent: no WP mail after it (S2)
        self.assertEqual(len(self.mails), 1)

    def test_g5_signature_covers_the_block_only(self):
        self.netx_run()
        text = self.texts()[0]
        self.assertEqual(nx.parse(text.replace('Musterstadt', 'Anderstadt'))[0], 'ok')
        self.assertNotEqual(nx.parse(text.replace('lines=', 'lines=9'))[0], 'ok')     # counter test: the block

    def test_t5_g1_nothing_changed_the_part_is_as_before(self):
        self.db.rows = []
        self.netx_run()
        self.assertTrue(self.texts()[0].startswith(nx.BEGIN))           # bit for bit the NETX part of today
        self.assertEqual(self.box._netx_sender.counts['wp_joined'], 0)

    def test_e4_wp_off(self):
        self.box._fwd_cfg['MD9BBS']['wp_out'] = 'off'
        self.netx_run()
        self.assertTrue(self.texts()[0].startswith(nx.BEGIN))

    def test_e5_udb_no_wp(self):
        self.box._netx_udb_on = lambda call: True
        self.netx_run()
        self.assertTrue(self.texts()[0].startswith(nx.BEGIN))
        self.assertEqual(self.wp_task(time.time()), 0)

    def test_e6_auto_like_on(self):
        self.box._fwd_cfg['MD9BBS']['wp_out'] = 'auto'
        self.box._wp_out.note_rx('MD9BBS')
        self.netx_run()
        self.assertIn('/U @', self.texts()[0].split(nx.BEGIN)[0])

    def test_t6_part_one_not_queued_nothing_moves(self):
        self.box.add_local_msg_to_fwd_by_id.return_value = False
        self.assertEqual(self.netx_run(), 0)
        self.assertEqual(self.box._wp_out.cursor('MD9BBS'), 0)
        self.assertTrue(self.box._wp_out.due('MD9BBS', self.box._fwd_cfg['MD9BBS']))

    def test_s1_ip_line_left_out_and_never_again(self):
        self.db.rows[1]['qth'] = 'Haus 10.0.0.5'
        self.db.rows[2]['qth'] = 'Bei 10.0.0.6'
        with self.assertLogs('BBS', 'WARNING') as logs:
            self.netx_run()
        warns = [r for r in logs.records if r.levelname == 'WARNING']
        self.assertEqual(len(warns), 1)                                 # one a run, with the number
        self.assertIn('2 line(s)', warns[0].getMessage())
        self.assertNotIn('10.0.0', warns[0].getMessage())               # never the line
        self.assertNotIn('Haus', warns[0].getMessage())
        head = self.texts()[0].split(nx.BEGIN)[0]
        self.assertNotIn('10.0.0.', head)
        self.assertEqual(head.count('/U @'), 1)
        self.assertEqual(self.box._wp_out.cursor('MD9BBS'), 3)         # past it: not sent next time either

    def test_g4_only_what_fits_rest_behind_the_cursor(self):
        sent = []

        def run():
            self.box.get_netx_sender()._run('MD9BBS', 'routes', [], False, None,
                                            lambda *a: sent.append(a[-1]) or True)
        run()
        full = len(sent[-1])                                           # three lines + block
        self.box._wp_out = wo.WpOut(tempfile.mkdtemp(dir=self.dir), persist=False)
        room = full - len(wo.wp_line(_row(1))) - 1                     # two lines fit, not three
        with mock.patch.object(nx, 'MAIL_MAX', room):
            run()
        self.assertEqual(sent[-1].split(nx.BEGIN)[0].count('/U @'), 2)
        self.assertEqual(self.box._wp_out.cursor('MD9BBS'), 2)          # the third waits behind the cursor
        self.assertLessEqual(len(sent[-1]), room)
        run()                                                          # next time: the rest
        self.assertEqual(sent[-1].split(nx.BEGIN)[0].count('/U @'), 0)  # not due again on the same day
        self.box._wp_out.sent('MD9BBS', 2, 0)                          # a day later
        run()
        self.assertEqual(sent[-1].split(nx.BEGIN)[0].count('MD2AC/U'), 1)

    def test_g4_not_one_line_fits_wp_alone(self):
        with mock.patch.object(nx, 'MAIL_MAX', 10):
            self.box.get_netx_sender()._run('MD9BBS', 'routes', [], False, None, lambda *a: True)
        self.assertEqual(self.box._netx_sender.counts['wp_alone'], 1)
        self.assertEqual(self.wp_task(time.time()), 1)                  # at once, no waiting
        self.assertEqual(self.mails[-1]['sender'], 'WP')

    def test_g3_lines_max(self):
        self.db.rows = [_row(i % 26 + 1) for i in range(1, 131)]
        for i, row in enumerate(self.db.rows, 1):
            row['rev'] = i
        self.netx_run()
        self.assertEqual(self.texts()[0].split(nx.BEGIN)[0].count('/U @'), wo.LINES_MAX)
        self.assertEqual(self.box._wp_out.cursor('MD9BBS'), wo.LINES_MAX)

    def test_wp_error_never_stops_the_run(self):
        self.box.get_userDB = mock.Mock(side_effect=RuntimeError('db'))
        self.assertEqual(self.netx_run(), 1)
        self.assertTrue(self.texts()[0].startswith(nx.BEGIN))


class Waiting(_Box):
    """ variant A: due lines wait for a NETX run, one interval at most """
    def test_a2_alone_after_one_interval(self):
        t0 = time.time()
        self.assertEqual(self.wp_task(t0), 0)                          # waits
        self.assertEqual(self.wp_task(t0 + DAY - 60), 0)               # counter test: not yet
        self.assertEqual(self.wp_task(t0 + DAY), 1)
        self.assertEqual(self.mails[-1]['sender'], 'WP')
        self.assertEqual(self.box._wp_out.get('MD9BBS').get('wait'), None)

    def test_a1_a3_the_run_takes_them_else_alone(self):
        _patch_rows(self)
        t0 = time.time()
        self.wp_task(t0)
        self.netx_run()                                               # within the wait: joined
        self.assertEqual([m['sender'] for m in self.mails], ['NETX'])
        self.assertEqual(self.wp_task(t0 + DAY), 0)                    # nothing left to go alone

    def test_a3_dropped_run_wp_alone_at_the_deadline(self):
        _patch_rows(self)
        self.routes = ([('MD3BBS', 'B', 'MD3BBS', 1, 0, 5)], False)
        t0 = time.time()
        self.wp_task(t0)
        with mock.patch.object(ns, 'has_ip', lambda text: nx.BEGIN in text):     # the NETX run is dropped (6.1)
            self.assertEqual(self.netx_run(), 0)
        self.assertEqual(self.mails, [])
        self.assertEqual(self.wp_task(t0 + DAY), 1)

    def test_a4_the_wait_survives_a_restart(self):
        t0 = time.time()
        self.wp_task(t0)
        self.box._wp_out = wo.WpOut(self.dir, persist=True)           # restart
        self.assertEqual(self.box._wp_out.get('MD9BBS')['wait'], t0)
        self.assertEqual(self.wp_task(t0 + DAY - 60), 0)
        self.assertEqual(self.wp_task(t0 + DAY), 1)

    def test_weekly_waits_a_week(self):
        self.box._fwd_cfg['MD9BBS']['wp_out_interval'] = 'weekly'
        t0 = time.time()
        self.wp_task(t0)
        self.assertEqual(self.wp_task(t0 + 6 * DAY), 0)
        self.assertEqual(self.wp_task(t0 + 7 * DAY), 1)

    def test_no_lines_nothing_waits(self):
        self.db.rows = []
        t0 = time.time()
        self.wp_task(t0)
        self.assertIsNone(self.box._wp_out.get('MD9BBS').get('wait'))


class TwoMails(_Box):
    """ T2 / E1: a partner below the 'wp' version, unknown or unreadable: WP at once alone, NETX without WP """
    VERSION = '2.127.100'

    def test_t2_older_partner(self):
        _patch_rows(self)
        self.netx_run()
        self.assertTrue(self.texts('NETX')[0].startswith(nx.BEGIN))
        self.assertEqual(self.wp_task(time.time()), 1)                  # no waiting
        self.assertEqual(self.mails[-1]['sender'], 'WP')

    def test_e1_unreadable_version(self):
        self.box._partner_sid.note('MD9BBS', 'PoPTBOX', 'x.y')
        self.assertEqual(self.wp_task(time.time()), 1)

    def test_t3_other_software(self):
        self.box._partner_sid.note('MD9BBS', 'FBB', '7.0.10')
        self.assertEqual(self.box._netx_partners(), [])
        self.assertEqual(self.wp_task(time.time()), 1)

    def test_t4_e3_netx_off_or_no_kind(self):
        self.box._partner_sid.note('MD9BBS', 'PoPTBOX', '2.127.101')
        for pcfg in ({'netx': False}, {'netx_routes': False, 'netx_links': False}):
            with self.subTest(pcfg=pcfg):
                self.box._fwd_cfg['MD9BBS'] = dict(ON, **pcfg)
                self.assertFalse(self.box._wp_joinable('MD9BBS', self.box._fwd_cfg['MD9BBS']))
        self.box._fwd_cfg['MD9BBS'] = dict(ON)
        self.assertTrue(self.box._wp_joinable('MD9BBS', ON))            # counter test


class Reader(_Box):
    """ the reader side: WP in for the lines before the block, the NETX reader for the block """
    def setUp(self):
        super().setUp()
        _patch_rows(self)
        from bbs.bbs_wp_in import WpIn
        self.applied = []
        self.box._wp_in = WpIn(own_calls=['MD9BBS'], apply=self._apply)
        self.box._fwd_cfg['MD2BBS'] = dict(ON)          # the receiving box knows the sender as a partner

    def _apply(self, rows, rank, partner, now):
        self.applied.append((sorted(r['call'] for r in rows), rank, partner))
        return {'taken': len(rows)}

    def record(self, text, sender='NETX', partner='MD2BBS'):
        return {'sender': sender, 'sender_bbs': OWN['bbs'], 'partner': partner, 'bid': 'N0001MD2BBS',
                'path': ['R:270104/0330Z @:MD2BBS.#AB.DEU.EU'], 'msg': text.replace('\n', '\r').encode()}

    def joined(self):
        self.netx_run()
        return self.texts()[0]

    def test_wp_part_read_rank_w(self):
        self.assertTrue(self.box._read_netx_wp(self.record(self.joined())))
        self.assertEqual(self.applied, [(['MD2AA', 'MD2AB', 'MD2AC'], 'W', 'MD2BBS')])
        self.assertEqual(self.box._wp_in.stats['netx_part'], 1)

    def test_counter_tests_who(self):
        text = self.joined()
        self.assertFalse(self.box._read_netx_wp(self.record(text, sender='MD2USR')))     # a user, not the box
        self.assertFalse(self.box._read_netx_wp(self.record(text, partner='MD5BBS')))    # not a partner
        self.assertFalse(self.box._read_netx_wp(self.record(text.split(nx.BEGIN)[0])))   # no block: no NETX mail
        self.assertEqual(self.applied, [])

    def test_t9_parts_two_to_eight_ignored(self):
        text = self.joined().replace('\npart=', '\nx=').replace(nx.BEGIN, nx.BEGIN + '\npart=2/3', 1)
        self.assertFalse(self.box._read_netx_wp(self.record(text)))
        self.assertEqual(self.applied, [])

    def test_t7_damaged_block_wp_still_read(self):
        text = self.joined().replace('crc=', 'crc=zz')
        self.assertNotEqual(nx.parse(text)[0], 'ok')
        self.assertTrue(self.box._read_netx_wp(self.record(text)))
        self.assertEqual(len(self.applied), 1)

    def test_l6_other_lines_skipped(self):
        text = 'Hallo\nkein WP\n' + self.joined()
        with assert_no_logs(self, 'BBS', level='ERROR'), assert_no_logs(self, 'PoPT', level='ERROR'):
            self.assertTrue(self.box._read_netx_wp(self.record(text)))
        self.assertEqual(self.applied[0][0], ['MD2AA', 'MD2AB', 'MD2AC'])

    def test_read_netx_pn_both(self):
        reader = self.box._netx_reader = mock.Mock()
        self.assertTrue(self.box._read_netx_pn(self.record(self.joined())))
        reader.read.assert_called_once()
        self.assertEqual(len(self.applied), 1)

    def test_l5_reader_of_2_127_99_ignores_the_wp_part(self):
        """ counter test of the version switch: the NETX reader as it is in 2.127.99 reads the block of the joined
            mail as before, without an error or WARNING """
        peer = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, peer, True)
        reader = rd.Reader(NetRepStore(peer, clock=lambda: self.now), nx.SeqStore(peer, persist=False), 'MD9BBS',
                           allowed=lambda c, k: True)
        text = self.joined()
        with assert_no_logs(self, 'BBS', level='WARNING'), assert_no_logs(self, 'PoPT', level='WARNING'):
            self.assertEqual(reader.read(self.record(text)), 'stored')


if __name__ == '__main__':
    unittest.main()
