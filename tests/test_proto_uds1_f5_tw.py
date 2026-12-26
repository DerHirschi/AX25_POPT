"""
UDS1 F5 (R66, doc/protokolle/userdb_sync.md §4): independent tests of DEV-Testwache, from the spec only.
  - a fetch breaks off (timeout, NAK, broken part, link down) in a follow-up answer (m=1): the complete answers
    before stay as a fetch preview, cursor up to the r= of the last complete one, moved only when the sysop
    applies it; audit sync_kept;
  - the preview of a full fetch that broke off is no full fetch (SECURITY>USERDB-39);
  - the next REQ goes on from there as a delta: no NAK rate at the partner;
  - without a complete answer the cursor stays and there is no preview.
Calls MD<n>xxx only.
"""
import tempfile
import unittest

from UserDB.sync import session
from tests.uds1_hub_link import Clock, Station, wire

KEY = 'c0ffee00' * 8
N = 1200                                    # > 2 answers of at most 500 records


def header(data):
    line = (data if isinstance(data, str) else data.decode('latin-1')).split('\n', 1)[0]
    words = line.split()
    params = dict(w.split('=', 1) for w in words[4:] if '=' in w)
    return (words[1] if len(words) > 1 else ''), params


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.clock = Clock()
        self.a = Station(self._tmp.name, 'a', 'MD1AAA', self.clock)
        self.b = Station(self._tmp.name, 'b', 'MD2BBB', self.clock)
        self.a.add_partner('MD2BBB', KEY)
        self.b.add_partner('MD1AAA', KEY)
        for i in range(N):
            self.b.db.update('MD5%03d' % i if i < 1000 else 'MD6%03d' % (i - 1000), {'name': 'Nm%d' % i}, 'U',
                             ts=int(self.clock()) - 1000 + i % 500, create=True)

    def kept(self):
        return [k for a, k in self.a.audit if a and a[-1] in ('sync_kept', 'kept')]

    def break_in(self, answer, how='timeout'):
        """ answer 1..: from this answer of b on, only its first part goes through (or none), then the fetch ends """
        seen_r = []

        def drop(src, i, data):
            if src is not self.b:
                return False
            kind, p = header(data)
            if kind != 'DATA':
                return False
            if p.get('r') not in seen_r:
                seen_r.append(p.get('r'))
            n = seen_r.index(p.get('r')) + 1
            if n < answer:
                return False
            part = p.get('p', '1/1').split('/')
            return not (n == answer and part[0] == '1' and part[1] != '1')   # keep half an answer if it has parts
        wire(self.a, self.b, drop=drop)
        self.assertEqual(self.a.fetch('MD2BBB', full=True), '')
        if how == 'timeout':
            self.clock.t += session.TIMEOUT_S + 1
            self.a.hub.tick()
        elif how == 'link_down':
            self.a.hub.link_down('MD2BBB')
        self.assertEqual(self.a.hub.link_state('MD2BBB')['state'] if how != 'link_down' else session.IDLE,
                         session.IDLE)
        self.assertGreaterEqual(len(seen_r), min(answer, 2), 'the deliverer sent several answers (m=1)')
        return seen_r

    def first_r(self):
        for d in self.b.out:
            kind, p = header(d)
            if kind == 'DATA':
                return int(p['r'])


class KeptPreview(Base):
    def test_break_in_answer_2_keeps_answer_1(self):
        for how in ('timeout', 'link_down'):
            with self.subTest(how=how):
                self.setUp()
                self.break_in(2, how)
                revs = self.a.previews()
                self.assertEqual(len(revs), 1, revs)
                calls = {it.call for it in self.a.preview_items(revs[0]['id'])}
                self.assertEqual(len(calls), 500, 'exactly the entries of the complete answer 1')
                self.assertIs(self.a.hub.review(revs[0]['id']).full, False, 'a kept part of a full fetch is no full fetch')
                self.assertEqual(self.a.cursor('MD2BBB'), 0, 'cursor moves only on apply')
                self.assertEqual(len(self.kept()), 1, 'audit sync_kept once')

    def test_apply_moves_cursor_to_last_complete(self):
        self.break_in(2)
        r1 = self.first_r()
        (rev,) = self.a.previews()
        err, _ = self.a.apply(rev['id'])
        self.assertEqual(err, '')
        self.assertEqual(self.a.cursor('MD2BBB'), r1)
        self.assertEqual(self.a.hub.link_state('MD2BBB')['next_full'], 0, 'applying it does not start the full brake')
        calls = {it.call for it in self.a.preview_items(rev['id'])} or None
        self.assertIsNone(calls, 'the preview is gone after apply')

    def test_next_fetch_goes_on_as_delta_no_rate(self):
        self.break_in(2)
        (rev,) = self.a.previews()
        self.a.apply(rev['id'])
        self.b.out.clear()
        wire(self.a, self.b)
        self.clock.t += 30
        self.assertEqual(self.a.fetch('MD2BBB'), '')
        self.assertEqual([p for k, p in map(header, self.b.out) if k == 'NAK'], [], 'no NAK rate')
        for r in self.a.previews():
            self.a.apply(r['id'])
        self.assertGreater(self.a.cursor('MD2BBB'), self.first_r())
        names = {self.a.db.get_entry(c, add_new=False) is not None for c in ('MD5000', 'MD6199')}
        self.assertEqual(names, {True}, 'first and last entry arrived over the two fetches')

    def test_break_in_answer_3_keeps_two_answers(self):
        self.break_in(3)
        revs = self.a.previews()
        self.assertEqual(len(revs), 1, 'collected into one preview')
        self.a.apply(revs[0]['id'])
        rs = sorted({int(p['r']) for k, p in map(header, self.b.out) if k == 'DATA'})
        self.assertEqual(self.a.cursor('MD2BBB'), rs[1], 'cursor = r of the second complete answer')

    def test_no_complete_answer_nothing_kept(self):
        for how in ('timeout', 'link_down'):
            with self.subTest(how=how):
                self.setUp()
                self.break_in(1, how)
                self.assertEqual(self.a.previews(), [])
                self.assertEqual(self.a.cursor('MD2BBB'), 0)
                self.assertEqual(self.kept(), [])

    def test_complete_fetch_is_not_kept(self):
        wire(self.a, self.b)
        self.assertEqual(self.a.fetch('MD2BBB', full=True), '')
        self.assertEqual(len(self.a.previews()), 1)
        self.assertEqual(self.kept(), [])


if __name__ == '__main__':
    unittest.main()
