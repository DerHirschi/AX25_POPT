"""UDS1 byte budgets (tests/uds1_budget.py): REQ plus answer on the wire, signed, without PRP frame. The values are
invented but of realistic size (first names, town names, 2-3 letter suffixes, times over 30 days); no user data.
Counter check: the S1 format of 5bb5e1352 needs 111 B for "nothing new" (over NOTHING_MAX), seconds instead of
minutes 1331 B for 100 x 2 (ba567bb86, over HUNDRED_MAX)."""
import random
import unittest

from cfg_tmpdir import TmpDataDirMixin
import UserDB.UserDBmain, userdb_boot  # noqa: F401  the USER_DB singleton loads here, not in a test's temp dir
import uds1_budget as B
from UserDB.sync import merge, uds1

KEY = bytes(range(32))
T = 1798000000
FIRST = ('Anna', 'Bernd', 'Claudia', 'Dieter', 'Erika', 'Frank', 'Gabi', 'Heinz', 'Ilse', 'Jürgen', 'Karin',
         'Lothar', 'Monika', 'Norbert', 'Petra', 'Ralf', 'Sabine', 'Thomas', 'Ute', 'Werner')
TOWNS = ('Musterstadt', 'Neustadt', 'Altdorf', 'Bergheim', 'Talhausen', 'Seefeld', 'Waldkirchen', 'Rosenau',
         'Lindenberg', 'Kirchdorf')


def fixture(db, n):
    r = random.Random(1)
    calls = set()
    while len(calls) < n:
        calls.add('MD%d%s' % (r.randint(0, 9), ''.join(r.choice('ABCDEFGHIJKLMNOPQRSTUVWXYZ')
                                                       for _ in range(r.choice((2, 3, 3))))))
    r = random.Random(2)
    for call in sorted(calls):
        db.update(call, {'name': r.choice(FIRST), 'qth': r.choice(TOWNS)}, 'U',
                  ts=T - r.randint(60, 30 * 86400), create=True)


class Budget(TmpDataDirMixin, unittest.TestCase):
    def wire(self, fill):
        from UserDB.UserDBmain import UserDB
        db = UserDB()
        fill(db)
        req = uds1.encode('REQ', 'MD1AAA', T, {'c': '0'}, key=KEY)
        records, _more, to = merge.export_delta(db, 0)
        parts = uds1.encode_parts('DATA', 'MD2BBB', T, {'r': str(to)}, records, key=KEY)
        for p in parts:                                   # what is counted must also decode
            uds1.decode(p, KEY)
        self.wire_total = uds1.prp_wire_len(req) + sum(uds1.prp_wire_len(p) for p in parts)
        for p in parts:
            self.assertLessEqual(uds1.prp_wire_len(p), B.WIRE_PART_MAX)
        return len(req) + sum(len(p) for p in parts), parts

    def test_nothing_new(self):
        total, parts = self.wire(lambda db: None)
        self.assertLessEqual(total, B.NOTHING_MAX)
        self.assertLessEqual(total, B.NOTHING_AIM + 5)
        self.assertLessEqual(self.wire_total, B.WIRE_NOTHING_MAX)
        self.assertEqual(len(parts), 1)

    def test_nothing_new_at_a_large_rev(self):
        """ KOORDINATION 187/188 (variant B): "nothing new" grows with the digits of the rev - its budget is the fixed
            part plus the digits of c= and r= (decimal), checked up to the largest rev """
        for rev in (0, 99, 10 ** 6, uds1.REV_MAX):
            with self.subTest(rev=rev):
                req = uds1.encode('REQ', 'MD1AAA', T, {'c': str(rev)}, key=KEY)
                (ans,) = uds1.encode_parts('DATA', 'MD2BBB', T, {'r': str(rev)}, [], key=KEY)
                self.assertEqual(uds1.check_range(uds1.decode(ans, KEY), rev), rev)
                digits = 2 * len(str(rev))
                self.assertLessEqual(len(req) + len(ans), B.NOTHING_BASE + digits)
                self.assertLessEqual(uds1.prp_wire_len(req) + uds1.prp_wire_len(ans), B.WIRE_NOTHING_BASE + digits)

    def test_one_field(self):
        total, _ = self.wire(lambda db: db.update('MD5ABC', {'qth': 'Neustadt'}, 'U', ts=T - 3600, create=True))
        self.assertLessEqual(total, B.ONE_FIELD_MAX)
        self.assertLessEqual(self.wire_total, B.WIRE_ONE_FIELD_MAX)

    def test_hundred_by_two_one_part(self):
        total, parts = self.wire(lambda db: fixture(db, 100))
        self.assertEqual(len(parts), 1)
        self.assertLessEqual(total, B.HUNDRED_MAX)
        self.assertLess(total, B.HUNDRED_AIM)
        self.assertLessEqual(self.wire_total, B.WIRE_HUNDRED_MAX)

    def test_five_hundred_by_two(self):
        total, parts = self.wire(lambda db: fixture(db, 500))
        self.assertLessEqual(total, B.FIVE_HUNDRED_MAX)         # FIVE_HUNDRED_AIM is a target, not checked
        self.assertLessEqual(self.wire_total, B.WIRE_FIVE_HUNDRED_MAX)

    def test_parts_cut_by_line_length(self):
        """ every part fits one frame on the line although its bytes need escapes (0x8D/0x8F) """
        rec = uds1.Record('MD5ABC', (uds1.Field('name', 'x', T, 'U'),))
        records = [rec._replace(call='MD5%s' % uds1.to36(i).upper().rjust(3, 'A')) for i in range(400)]
        parts = uds1.encode_parts('DATA', 'MD2BBB', T, {'r': '1'}, records, key=KEY)
        for p in parts:
            self.assertLessEqual(uds1.prp_wire_len(p), B.WIRE_PART_MAX)
        self.assertEqual(uds1.prp_wire_len(b'a\x8db\x8f'), 7 + 4 + 2)
        from prp.prp_userdb_sync import prp_wire_len                  # the same count as PRP's own
        for p in parts + [b'\x8d' * 50, b'']:
            self.assertEqual(uds1.prp_wire_len(p), prp_wire_len(p))
        self.assertEqual(uds1.MAX_PART, 2048)


if __name__ == '__main__':
    unittest.main()
