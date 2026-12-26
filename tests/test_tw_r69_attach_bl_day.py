"""
Testwache R69 hunt PRIO 88 (bbs_forward.md 3.9 "Bulletins with files", blind against the spec text): the day limit
per sender counts the base call (SSID ignored), only a sending that queued at least one part (a refused request -
too big, no route - does not count; a partial one does), 0 = no bulletin files, the next local day starts again.
Fixtures of test_bbs_attach_bulletin_r69 (fake BBS); calls invented.
"""
import time
import unittest

from bbs import bbs_attach as attach
from bbs.bbs_center_write import BbsCenterWrite
from test_bbs_attach_bulletin_r69 import ROW, SMALL, Base, fake_bbs


class DayLimit(Base):
    def send(self, bbs, own=('MD1ABC', 'MD1ABC-1', 'MD1ABC-7'), **row):
        return BbsCenterWrite(lambda: bbs, own_calls=lambda: list(own)).send_7plus(dict(ROW, **row))

    def test_ssid_is_the_same_sender(self):
        bbs = fake_bbs()
        for frm in ('MD1ABC', 'MD1ABC-1', 'MD1ABC-7'):
            self.assertEqual(self.send(bbs, from_call=frm, name='a.bin', data=SMALL)[0], attach.OK, frm)
        self.assertEqual(self.send(bbs, from_call='MD1ABC-1', name='a.bin', data=SMALL)[0], attach.BL_DAY)

    def test_refused_requests_do_not_count(self):
        bbs = fake_bbs()
        big = bytes((i * 7) % 251 for i in range(100 * 1024))
        for _ in range(5):
            self.assertEqual(self.send(bbs, name='a.bin', data=big)[0], attach.BL_TOO_BIG)
        for _ in range(3):
            self.assertEqual(self.send(bbs, name='a.bin', data=SMALL)[0], attach.OK)

    def test_no_route_does_not_count(self):
        bbs = fake_bbs()
        bbs.add_local_msg_to_fwd_by_id.side_effect = lambda *a: False      # no BL partner
        for _ in range(4):
            self.assertEqual(self.send(bbs, name='a.bin', data=SMALL)[0], attach.NO_ROUTE)
        bbs.add_local_msg_to_fwd_by_id.side_effect = lambda *a: True
        self.assertEqual(self.send(bbs, name='a.bin', data=SMALL)[0], attach.OK, 'no-route sendings counted')

    def test_partial_counts(self):
        bbs = fake_bbs()
        calls = []

        def fwd(*a):
            calls.append(a)
            return len(calls) % 2 == 1          # part 1 queued, part 2 not
        bbs.add_local_msg_to_fwd_by_id.side_effect = fwd
        for _ in range(3):
            self.assertEqual(self.send(bbs, name='a.bin', data=SMALL)[0], attach.PARTIAL)
        bbs.add_local_msg_to_fwd_by_id.side_effect = lambda *a: True
        self.assertEqual(self.send(bbs, name='a.bin', data=SMALL)[0], attach.BL_DAY)

    def test_zero_means_none(self):
        self.assertEqual(self.send(fake_bbs({'attach_bl_day_max': 0}), name='a.bin', data=SMALL),
                         (attach.BL_DAY, []))

    def test_next_day_again(self):
        bbs = fake_bbs()
        t0 = time.time()
        for _ in range(3):
            self.send(bbs, name='a.bin', data=SMALL)
        self.assertEqual(self.send(bbs, name='a.bin', data=SMALL)[0], attach.BL_DAY)
        c = attach.bl_day_count(bbs)
        self.assertEqual(c.used('MD1ABC', t0 + 86400), 0)

    def test_pn_never_counted(self):
        bbs = fake_bbs()
        for _ in range(5):
            self.assertEqual(self.send(bbs, typ='P', to_call='MD2XYZ', name='a.bin', data=SMALL)[0], attach.OK)
        self.assertEqual(self.send(bbs, name='a.bin', data=SMALL)[0], attach.OK)


if __name__ == '__main__':
    unittest.main()
