"""
R83 A6 (bbs_netx.md 3.7, 2.2): the NETX kind udb - the user data of a PoPT partner by mail.
Sender: in the interval slot, a run of kind udb (no rows, the UDS1 part Base64 after END, parts i/n of one seq);
the cursor moves to rev_to once all parts are queued; nothing new / no sync partner: no mail. Reader: after the
same checks as routes / links (NETX sender, origin, signature, seq) the tail goes to the user DB (take_part); its
answer is the result. End to end with two user DBs (uds1_hub_link.Station). Every point with its counter test.
Invented calls only (MD<n>xxx).
"""
import cli  # noqa: F401  (import order)
import os
import shutil
import tempfile
import time
import unittest
from unittest import mock

import UserDB.UserDBmain, userdb_boot  # noqa: F401,E401  the USER_DB singleton loads here, not in a temp dir
from bbs import bbs_netx as nx
from bbs import bbs_netx_reader as rd
from bbs import bbs_netx_send as ns
from cfg_tmpdir import TmpDataDirMixin
from core.netrep.store import NetRepStore
from UserDB.sync import mail, wp
from uds1_hub_link import Clock, Station

A, B = 'MD1BOX', 'MD2BBB'
KEY = '00112233445566778899aabbccddeeff'
ON = {'netx': True, 'netx_udb': True}
OWN_HEAD = {'call': A, 'bbs': f'{A}.#AB.DEU.EU', 'sw': 'PoPT/2.127.102'}


def _monday_0330(after: float) -> float:
    t = after
    while True:
        tm = time.localtime(t)
        if tm.tm_wday == 0:
            at = time.mktime((tm.tm_year, tm.tm_mon, tm.tm_mday, 3, 30, 0, 0, 0, -1))
            if at >= after:
                return at
        t += 86400


MON = _monday_0330(1798761600.0)


def _record(text, call=A):
    return {'bid': 'X', 'kind': 'NETX', 'partner': call, 'sender': 'NETX', 'sender_bbs': f'{call}.#AB.DEU.EU',
            'path': [f'R:270104/0330Z @:{call}.#AB.DEU.EU #:1'], 'header': b'', 'msg': text.encode('latin-1')}


class _Pair(TmpDataDirMixin, unittest.TestCase):
    """ station A sends (Sender + mail.build_parts), station B reads (Reader + mail.take_part) """
    def setUp(self):
        super().setUp()
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.clock = Clock()
        self.clock.t = MON - 2 * 86400
        self.a = Station(self.tmp, 'a', A, self.clock)
        self.b = Station(self.tmp, 'b', B, self.clock)
        hints = wp._Hints
        q = mock.patch.object(wp, '_Hints', lambda: hints(os.path.join(self.tmp, 'hints.json')))
        q.start()
        self.addCleanup(q.stop)
        self.now = self.clock.t
        self.seq_a = nx.SeqStore(self.tmp, clock=lambda: self.now, persist=False)
        self.sender = ns.Sender(ns.SendState(self.tmp, persist=False), self.seq_a, OWN_HEAD, clock=lambda: self.now)
        self.sender.udb_parts = self.parts
        self.out, self.ok = [], True
        self.seq_b = nx.SeqStore(os.path.join(self.tmp, 'b'), clock=lambda: self.now, persist=False)
        self.reader = rd.Reader(NetRepStore(os.path.join(self.tmp, 'rep'), clock=lambda: self.now), self.seq_b, B,
                                keys=lambda c: (self.b.partners.key_bytes(c), bool(self.b.partners.key_bytes(c))),
                                allowed=lambda c, k: k == 'udb', udb_take=self.take)
        self.taken = []

    def pair(self, key=KEY):
        self.a.add_partner(B, key=key)
        self.b.add_partner(A, key=key)
        self.step(MON - 86400)          # switched on before the slot: a kind switched on waits for its slot

    def put(self, call, **fields):
        return self.a.db.update(call, fields, 'U', ts=int(self.clock()) - 100, create=True)

    def parts(self, call, since):
        from bbs.bbs_main import BBS
        with mock.patch('UserDB.sync.hub._own_calls', return_value=[A]):
            return BBS.udb_texts(self.a.hub, call, since)

    def take(self, call, tail, signed, seq, meta):
        self.taken.append((call, signed, seq, meta))
        with mock.patch('UserDB.sync.hub._own_calls', return_value=[B]):
            return mail.take_part(self.b.hub, call, tail, signed, seq, meta)

    def send(self, call, kind, seq, part, n, text):
        self.out.append((call, kind, seq, part, n, text))
        return self.ok

    def step(self, at):
        self.now = self.clock.t = at
        self.sender._state.partner(B)['offset'] = 0
        key = self.a.partners.key_bytes(B)
        return self.sender.step([(B, ON)], lambda k: ([], False), lambda c: key, self.send, now=at)


class EndToEnd(_Pair):
    def test_signed_run_reaches_the_review(self):
        self.pair()
        self.put('MD4DDD', name='Dora', qth='Bonn')
        self.assertEqual(self.out, [])                          # switched on: waited for the slot
        self.assertEqual(self.step(MON + 60), 1)
        (call, kind, seq, part, n, text), = self.out
        self.assertEqual((call, kind, part, n), (B, 'udb', 1, 1))
        res, block = nx.parse(text)
        self.assertEqual((res, block['rows'], block['gone']), ('ok', [], []))
        self.assertTrue(block['tail'])
        self.assertEqual(self.reader.read(_record(text)), 'stored')
        (tcall, signed, tseq, meta), = self.taken
        self.assertEqual((tcall, signed, tseq, meta['part']), (A, True, seq, '1/1'))
        previews = self.b.previews()
        self.assertEqual([p['partner'] for p in previews], [A])

    def test_cursor_moves_nothing_new_no_mail(self):
        self.pair()
        self.put('MD4DDD', name='Dora')
        self.step(MON + 60)
        rev = self.sender.state(B)['udb']['rev']
        self.assertGreater(rev, 0)
        self.out.clear()
        self.assertEqual(self.step(MON + 7 * 86400 + 60), 0)    # next slot, nothing changed
        self.assertEqual(self.out, [])
        self.put('MD5EEE', name='Emil')
        self.assertEqual(self.step(MON + 14 * 86400 + 60), 1)
        self.assertGreater(self.sender.state(B)['udb']['rev'], rev)

    def test_not_queued_stays_due(self):
        self.pair()
        self.put('MD4DDD', name='Dora')
        self.ok = False
        self.assertEqual(self.step(MON + 60), 0)
        self.assertEqual(self.sender.state(B)['udb']['rev'], 0)
        self.ok = True
        self.assertEqual(self.step(MON + 120), 1)

    def test_replayed_run_refused(self):
        self.pair()
        self.put('MD4DDD', name='Dora')
        self.step(MON + 60)
        text = self.out[0][5]
        self.assertEqual(self.reader.read(_record(text)), 'stored')
        self.assertIn(self.reader.read(_record(text)), ('replay', 'duplicate', 'older'))
        self.assertEqual(len(self.taken), 1)

    def test_counter_switched_on_in_the_slot_waits(self):
        self.a.add_partner(B, key=KEY)
        self.b.add_partner(A, key=KEY)
        self.put('MD4DDD', name='Dora')
        self.assertEqual(self.step(MON + 60), 0)
        self.assertEqual(self.step(MON + 7 * 86400 + 60), 1)

    def test_counter_no_sync_partner_no_mail(self):
        self.b.add_partner(A, key=KEY)              # A does not know B as a sync partner
        self.step(MON - 86400)
        self.put('MD4DDD', name='Dora')
        self.assertEqual((self.step(MON + 60), self.out), (0, []))

    def test_send_now_once_a_day(self):
        self.pair()
        self.put('MD4DDD', name='Dora')
        key = self.a.partners.key_bytes(B)
        got = self.sender.send_now(B, ON, lambda k: ([], False), lambda c: key, self.send, now=self.now)
        self.assertEqual(got, 1)
        self.put('MD5EEE', name='Emil')
        self.assertEqual(self.sender.send_now(B, ON, lambda k: ([], False), lambda c: key, self.send,
                                              now=self.now + 60), 0)


class ReaderUdb(_Pair):
    def block(self, tail='QUJD', **head):
        h = dict(OWN_HEAD, kind='udb', seq='a', gen=nx.gen_text(self.now - 60), **head)
        return nx.build(h, (), key=self.b.partners.key_bytes(A), tail=tail)

    def test_error_keys_mapped(self):
        self.pair()
        for got, want in ((7, 'stored'), ('uds_signature', 'signature'), ('uds_mail_replay', 'replay'),
                          ('uds_not_partner', 'refused'), ('uds_mail_format', 'refused'), (True, 'refused')):
            with self.subTest(got=got):
                self.reader._udb_take = lambda *a, g=got: g
                self.seq_b = nx.SeqStore(os.path.join(self.tmp, f'b{got}'), clock=lambda: self.now, persist=False)
                self.reader._seq = self.seq_b
                self.assertEqual(self.reader.read(_record(self.block())), want)

    def test_take_error_is_refused_not_raised(self):
        self.pair()
        self.reader._udb_take = mock.Mock(side_effect=OSError('db'))
        self.assertEqual(self.reader.read(_record(self.block())), 'refused')

    def test_counter_checks_before_the_user_db(self):
        self.pair()
        take = self.reader._udb_take = mock.Mock(return_value=1)
        self.assertEqual(self.reader.read(_record(self.block(), call='MD3CCC')), 'foreign')   # origin
        rec = _record(self.block())
        rec['sender'] = 'MD4DDD'
        self.assertEqual(self.reader.read(rec), 'foreign')                                     # not NETX
        self.reader._allowed = lambda c, k: False
        self.assertEqual(self.reader.read(_record(self.block())), 'off')
        take.assert_not_called()

    def test_without_udb_take_ignored(self):
        self.pair()
        reader = rd.Reader(None, self.seq_b, B, allowed=lambda c, k: True)
        self.assertEqual(reader.read(_record(self.block())), 'ignored')


class BbsSide(unittest.TestCase):
    def bbs(self, fwd, sid_version='2.127.102'):
        from bbs.bbs_main import BBS
        b = BBS.__new__(BBS)
        b._fwd_cfg = fwd
        sid = mock.Mock()
        sid.get.return_value = {'software': 'POPTBOX', 'version': sid_version} if sid_version else {}
        b.get_partner_sid = lambda: sid
        return b

    def test_udb_on_needs_the_switch_and_a_reader_at_the_partner(self):
        self.assertTrue(self.bbs({B: ON})._netx_udb_on(B))
        self.assertFalse(self.bbs({B: ON}, '2.127.101')._netx_udb_on(B))       # no udb reader: WP goes on
        self.assertFalse(self.bbs({B: ON}, None)._netx_udb_on(B))
        self.assertFalse(self.bbs({B: {'netx': True}})._netx_udb_on(B))

    def test_parts_none_without_udb_or_sync_partner(self):
        b = self.bbs({B: ON}, '2.127.101')
        self.assertIsNone(b._netx_udb_parts(B, 0))
        b = self.bbs({B: ON})
        hub = mock.Mock()
        hub.partners.accepts.return_value = False
        with mock.patch('UserDB.sync.hub.get_hub', return_value=hub):
            self.assertIsNone(b._netx_udb_parts(B, 0))

    def test_neg_netx_names_the_readers(self):
        from bbs.bbs_main import BBS
        self.assertEqual(BBS.NETX_READS, ('status', 'routes', 'links', 'udb'))


if __name__ == '__main__':
    unittest.main()
