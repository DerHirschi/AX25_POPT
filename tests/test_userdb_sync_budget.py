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
        return len(req) + sum(len(p) for p in parts), parts

    def test_nothing_new(self):
        total, parts = self.wire(lambda db: None)
        self.assertLessEqual(total, B.NOTHING_MAX)
        self.assertLessEqual(total, B.NOTHING_AIM + 5)
        self.assertEqual(len(parts), 1)

    def test_one_field(self):
        total, _ = self.wire(lambda db: db.update('MD5ABC', {'qth': 'Neustadt'}, 'U', ts=T - 3600, create=True))
        self.assertLessEqual(total, B.ONE_FIELD_MAX)

    def test_hundred_by_two_one_part(self):
        total, parts = self.wire(lambda db: fixture(db, 100))
        self.assertEqual(len(parts), 1)
        self.assertLessEqual(total, B.HUNDRED_MAX)
        self.assertLess(total, B.HUNDRED_AIM)

    def test_five_hundred_by_two(self):
        total, parts = self.wire(lambda db: fixture(db, 500))
        self.assertLessEqual(total, B.FIVE_HUNDRED_NOW)
        self.assertLessEqual(max(len(p) for p in parts), uds1.MAX_PART)


if __name__ == '__main__':
    unittest.main()
