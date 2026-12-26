"""
UDS1 z=3 (KOORDINATION>USERDB-82, draft doc/protokolle/userdb_sync.md 2.4, fbe38f9e3): raw deflate with the preset
dictionary DICTS[3] followed by DICTS[1]. Independent tests of DEV-Testwache from the spec text:
  - the receiver takes z=3 whatever the handshake said; a body packed with another dictionary under z=3 and an
    unknown method are refused;
  - without being allowed (old partner below PRP_VER_UDS1_Z3, the file of case (b)) the sender never uses z=3;
  - allowed: per part the shortest of raw/z=1/z=2/z=3, the byte budget per part (prp_wire_len <= MAX_PART) kept;
  - "nothing new" and one field stay raw.
skipUnless built (DICTS[3]). ASSUMPTION for the sender tests: encode/encode_parts take allow_z3=True (name not in
the spec; KOORDINATION asked). Names generic, calls MD<n>xxx.
"""
import inspect
import unittest
import zlib

from UserDB.sync import uds1
from UserDB.sync.uds1 import Field, Record, UDSError

BUILT = 3 in getattr(uds1, 'DICTS', {})
SENDER_API = BUILT and 'allow_z3' in inspect.signature(uds1.encode).parameters
WHY = 'UDS1 z=3 not built yet (uds1.DICTS[3] missing)'
WHY_API = 'z=3 sender switch allow_z3 not there (name is an assumption, KOORDINATION asked)'
TS = 1_766_700_000
NAMES = ('Andreas', 'Sabine', 'Bad Neustadt', 'Neudorf', 'Oberhausen', 'Michael', 'Petra', 'Neuhausen')


def recs(n, fields=2):
    out = []
    for i in range(n):
        f = [Field('name', NAMES[i % len(NAMES)], TS - 60 * i, 'U'),
             Field('qth', NAMES[(i + 3) % len(NAMES)] + 'dorf', TS - 60 * i, 'U')][:fields]
        out.append(Record(f'MD{i % 9 + 1}{chr(65 + i % 26)}{chr(65 + i // 26 % 26)}X', tuple(f)))
    return out


def z3_message(records, zdict):
    raw = uds1.encode('DATA', 'MD1AAA', TS, {}, records, compress=False)
    head, body = raw.split(b'\n', 1)
    c = zlib.compressobj(9, zlib.DEFLATED, -15, 9, zlib.Z_DEFAULT_STRATEGY, zdict)
    return head + b' z=3\n' + c.compress(body) + c.flush()


def method(wire):
    head = wire.split(b'\n', 1)[0].decode()
    return next((p[2:] for p in head.split() if p.startswith('z=')), '')


@unittest.skipUnless(BUILT, WHY)
class Receiver(unittest.TestCase):
    def test_method_3_is_dict3_then_dict1(self):
        self.assertEqual(uds1.ZMETHODS['3'], uds1.DICTS[3] + uds1.DICTS[1])

    def test_dict_generic_ascii_no_calls(self):
        d = uds1.DICTS[3]
        self.assertTrue(d.isascii())
        self.assertNotRegex(d.decode(), r'[A-Z]{1,2}[0-9][A-Z]{1,3}', 'no callsigns in a generic list')

    def test_takes_z3_without_handshake(self):
        rs = recs(20)
        m = uds1.decode(z3_message(rs, uds1.DICTS[3] + uds1.DICTS[1]))
        self.assertEqual([r.call for r in m.records], [r.call for r in rs])
        self.assertEqual(m.records[0].fields[0].value, rs[0].fields[0].value)
        self.assertEqual(m.skipped, 0)

    def test_foreign_or_broken_dictionary_refused(self):
        """ the spec: a broken or foreign dictionary is refused. Allowed: UDSError, or exactly the sent records
            (a body that used no dictionary piece). Not allowed: other values taken without an error """
        rs = recs(20)
        want = sorted((r.call, tuple((f.key, f.value) for f in r.fields))
                      for r in uds1.decode(uds1.encode('DATA', 'MD1AAA', TS, {}, rs)).records)
        for name, zd in (('dict1 only', uds1.DICTS[1]), ('dict3 only', uds1.DICTS[3]),
                         ('foreign', b'Xaver\tYvonne\tZell' * 20)):
            with self.subTest(name):
                try:
                    m = uds1.decode(z3_message(rs, zd))
                except UDSError:
                    continue
                got = sorted((r.call, tuple((f.key, f.value) for f in r.fields)) for r in m.records)
                self.assertEqual(got, want, f'{name}: wrong values taken without an error ({m.skipped} skipped)')

    def test_unknown_method_still_dictionary(self):
        wire = z3_message(recs(5), uds1.ZMETHODS['3']).replace(b' z=3\n', b' z=4\n')
        with self.assertRaises(UDSError) as cm:
            uds1.decode(wire)
        self.assertEqual(cm.exception.reason, 'dictionary')


@unittest.skipUnless(BUILT, WHY)
class SenderNotAllowed(unittest.TestCase):
    """ old partner / file of case (b): only raw, z=1, z=2 - also when z=3 would be the shortest """

    def test_encode_default_never_z3(self):
        for n in (1, 10, 50, 200):
            with self.subTest(n=n):
                self.assertNotEqual(method(uds1.encode('DATA', 'MD1AAA', TS, {}, recs(n))), '3')

    def test_encode_parts_and_file_never_z3(self):
        for w in uds1.encode_parts('DATA', 'MD1AAA', TS, {}, recs(400)):
            self.assertNotEqual(method(w), '3')
        self.assertNotEqual(method(uds1.encode('FILE', 'MD1AAA', TS, {}, recs(300))), '3')


@unittest.skipUnless(SENDER_API, WHY_API)
class SenderAllowed(unittest.TestCase):
    def test_shortest_chosen(self):
        for n in (1, 10, 50):
            with self.subTest(n=n):
                rs = recs(n)
                got = uds1.encode('DATA', 'MD1AAA', TS, {}, rs, allow_z3=True)
                old = uds1.encode('DATA', 'MD1AAA', TS, {}, rs)
                self.assertLessEqual(len(got), len(old))
                self.assertEqual(uds1.decode(got).records, uds1.decode(old).records)

    def test_one_field_and_nothing_new_raw(self):
        one = uds1.encode('DATA', 'MD1AAA', TS, {}, recs(1, fields=1), allow_z3=True)
        self.assertEqual(method(one), '')
        self.assertEqual(method(uds1.encode('DATA', 'MD1AAA', TS, {}, [], allow_z3=True)), '')

    def test_budget_per_part_kept(self):
        parts = uds1.encode_parts('DATA', 'MD1AAA', TS, {}, recs(500), allow_z3=True)
        self.assertTrue(any(method(p) == '3' for p in parts), 'z=3 never chosen for name data')
        for p in parts:
            self.assertLessEqual(uds1.prp_wire_len(p), uds1.MAX_PART)
        got = [r for p in parts for r in uds1.decode(p).records]
        self.assertEqual(len(got), 500)


@unittest.skipUnless(BUILT, WHY)
class Version(unittest.TestCase):
    def test_version_constant_above_userdb_sync(self):
        from prp import prp_const
        v = getattr(prp_const, 'PRP_VER_UDS1_Z3', None)
        if v is None:
            self.skipTest('PRP_VER_UDS1_Z3 set by KOORDINATION with the merge')
        t = lambda s: tuple(int(x) for x in s.split('.'))
        self.assertGreater(t(v), t(prp_const.PRP_VER_USERDB_SYNC))


if __name__ == '__main__':
    unittest.main()
