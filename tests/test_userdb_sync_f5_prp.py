"""UDS1 F5 (R66, KOORDINATION 26.12.): a fetch over PRP that breaks off - the complete answers before the break stay
as a preview, the cursor goes only up to the last complete answer, the next fetch goes on as a delta (no NAK rate
of the partner's full brake), no gap, no duplicate. Real PRP frames (tests/prp_uds1_link.py), invented calls.
"""
import random
import unittest

from test_prp_userdb_sync import Base
from tests.prp_uds1_link import PrpEnd, Link
from UserDB.sync import session

N = 2000                # 4 answers of 500 records, 3 parts each: 12 parts from b
FIELDS = ('name', 'qth')


class TestF5(Base):
    def fill(self):
        r = random.Random(5)
        calls = set()
        while len(calls) < N:
            calls.add('MD%d%s' % (r.randint(2, 9), ''.join(r.choice('ABCDEFGHIJKLMNOPQRSTUVWXYZ') for _ in range(3))))
        for i, call in enumerate(sorted(calls)):
            self.dbs['MD2BBB'].update(call, {'name': f'Name{i}', 'qth': f'Ort {i} am See'}, 'U',
                                      ts=int(self.clock()) - 100 - i, create=True)
        return sorted(calls)

    def cut_after(self, n_frames):
        seen = []

        def tap(src, frame):
            if src == 'MD2BBB':
                seen.append(frame)
                if len(seen) > n_frames:
                    return None             # the link is gone: nothing more arrives
            return frame
        self.link.tap = tap
        return seen

    def relink(self):
        self.a.prp_userdb_sync.close()
        self.b.prp_userdb_sync.close()
        self.a, self.b = PrpEnd('MD1AAA', self.ha), PrpEnd('MD2BBB', self.hb)
        self.link = Link(self.a, self.b)
        self.clock.t += 10
        self.login_a_at_b()

    def items_of(self, rev):
        return list(self.ha.review(rev['id']).items)

    def test_break_after_part_3_of_12_keeps_answer_1_and_goes_on(self):
        calls = self.fill()
        self.login_a_at_b()
        seen = self.cut_after(3)
        self.assertEqual(self.ha.fetch('MD2BBB', full=True), '')
        self.link.pump()
        self.assertEqual(len(seen), 6)          # parts 1-3 (answer 1) arrived, answer 2 (parts 4-6 of 12) is lost
        self.assertIn(b' p=3/3 ', seen[2])
        self.assertIn(b' m=1 ', seen[2])
        self.relink()                                           # close() of the old ends: link_down
        (rev,) = self.ha.reviews()
        kept = self.items_of(rev)
        self.assertEqual(len(kept), 500 * len(FIELDS))          # answer 1 complete, nothing of answer 2
        self.assertEqual(self.states['MD1AAA'].cursor('MD2BBB'), 0)     # moves only when applied
        self.assertEqual(self.ha.apply(rev['id'])[0], '')
        first_to = self.states['MD1AAA'].cursor('MD2BBB')
        self.assertGreater(first_to, 0)
        self.assertEqual(self.states['MD1AAA'].last_full('MD2BBB'), 0)     # a part is no full fetch (USERDB-39)
        self.assertEqual(self.ha._links['MD2BBB'].collected_to, 0)
        seen_keys = {(it.call, it.key) for it in kept}
        for _ in range(10):                                     # go on: delta from the kept answer
            self.b.out.clear()
            self.assertEqual(self.ha.fetch('MD2BBB'), '')
            self.link.pump()
            self.assertNotEqual(self.ha.link_state('MD2BBB')['error'], 'nak:rate')
            revs = self.ha.reviews()
            if not revs:
                break
            for r in revs:
                keys = {(it.call, it.key) for it in self.items_of(r)}
                self.assertFalse(keys & seen_keys)              # no duplicate
                seen_keys |= keys
                self.ha.apply(r['id'])
            self.clock.t += 2
        self.assertEqual(len(seen_keys), N * len(FIELDS))       # no gap
        for call in calls:
            self.assertIsNotNone(getattr(self.dbs['MD1AAA'].get_entry(call, add_new=False), 'Name', None))
        self.assertGreater(self.states['MD1AAA'].cursor('MD2BBB'), first_to)

    def test_break_inside_answer_1_keeps_nothing(self):
        self.fill()
        self.login_a_at_b()
        self.cut_after(2)
        self.ha.fetch('MD2BBB', full=True)
        self.link.pump()
        self.relink()
        self.assertEqual(self.ha.reviews(), [])                 # half an answer is never a preview
        self.assertEqual(self.states['MD1AAA'].cursor('MD2BBB'), 0)
        self.assertEqual(self.ha.link_state('MD2BBB')['next_full'], 0)     # our brake back (B1)

    def test_timeout_in_answer_2_keeps_answer_1(self):
        self.fill()
        self.login_a_at_b()
        self.cut_after(4)
        self.ha.fetch('MD2BBB', full=True)
        self.link.pump()
        self.clock.t += session.TIMEOUT_S + 1
        self.ha.tick()
        (rev,) = self.ha.reviews()
        self.assertEqual(len(self.items_of(rev)), 500 * len(FIELDS))


if __name__ == '__main__':
    unittest.main()
