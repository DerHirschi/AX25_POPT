"""
UDS1 z=3 (KOORDINATION>USERDB-82, draft doc/protokolle/userdb_sync.md 2.4, fbe38f9e3): raw deflate with the preset
dictionary DICTS[3] followed by DICTS[1]. Independent tests of DEV-Testwache from the spec text:
  - the receiver takes z=3 whatever the handshake said; a body packed with another dictionary under z=3 and an
    unknown method are refused;
  - without being allowed (old partner below PRP_VER_UDS1_Z3, the file of case (b)) the sender never uses z=3;
  - allowed: per part the shortest of raw/z=1/z=2/z=3, the byte budget per part (prp_wire_len <= MAX_PART) kept;
  - "nothing new" and one field stay raw.
skipUnless built (DICTS[3]). Switch names from spec 2.4 (USERDB>TESTWACHE-12): uds1.encode/encode_parts(z3=True),
SyncHub.set_link(..., z3=True), tests/uds1_hub_link.wire(z3=(a, b)). Names generic, calls MD<n>xxx.
"""
import inspect
import unittest
import zlib

from UserDB.sync import uds1
from UserDB.sync.uds1 import Field, Record, UDSError

BUILT = 3 in getattr(uds1, 'DICTS', {})
SENDER_API = BUILT and 'z3' in inspect.signature(uds1.encode).parameters
WHY = 'UDS1 z=3 not built yet (uds1.DICTS[3] missing)'
WHY_API = 'z=3 sender switch z3= not there'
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
        z = uds1.ZMETHODS['3']
        self.assertTrue(z.endswith(uds1.DICTS[1]), 'dictionary 1 unchanged at the end, nearest to the data')
        self.assertGreater(len(z), len(uds1.DICTS[1]))
        self.assertEqual(uds1.SEND_METHODS, ('1', '2'))

    def test_dict_generic_no_calls(self):
        self.assertNotRegex(uds1.DICTS[3].decode('utf-8'), r'\b[A-Z]{1,2}[0-9][A-Z]{1,3}\b',
                            'no callsigns in a generic list')

    def test_takes_z3_without_handshake(self):
        rs = recs(20)
        m = uds1.decode(z3_message(rs, uds1.ZMETHODS['3']))
        self.assertEqual([r.call for r in m.records], [r.call for r in rs])
        self.assertEqual(m.records[0].fields[0].value, rs[0].fields[0].value)
        self.assertEqual(m.skipped, 0)

    def test_foreign_or_broken_dictionary_refused(self):
        """ the spec: a broken or foreign dictionary is refused. Allowed: UDSError, or exactly the sent records
            (a body that used no dictionary piece). Not allowed: other values taken without an error """
        rs = recs(20)
        want = sorted((r.call, tuple((f.key, f.value) for f in r.fields))
                      for r in uds1.decode(uds1.encode('DATA', 'MD1AAA', TS, {}, rs)).records)
        for name, zd in (('dict1 only', uds1.DICTS[1]), ('dict3 without dict1', uds1.ZMETHODS['3'][:-len(uds1.DICTS[1])]),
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
                got = uds1.encode('DATA', 'MD1AAA', TS, {}, rs, z3=True)
                old = uds1.encode('DATA', 'MD1AAA', TS, {}, rs)
                self.assertLessEqual(len(got), len(old))
                self.assertEqual(uds1.decode(got).records, uds1.decode(old).records)

    def test_one_field_and_nothing_new_raw(self):
        one = uds1.encode('DATA', 'MD1AAA', TS, {}, recs(1, fields=1), z3=True)
        self.assertEqual(method(one), '')
        self.assertEqual(method(uds1.encode('DATA', 'MD1AAA', TS, {}, [], z3=True)), '')

    def test_budget_per_part_kept(self):
        parts = uds1.encode_parts('DATA', 'MD1AAA', TS, {}, recs(500), z3=True)
        self.assertTrue(any(method(p) == '3' for p in parts), 'z=3 never chosen for name data')
        for p in parts:
            self.assertLessEqual(uds1.prp_wire_len(p), uds1.MAX_PART)
        got = [r for p in parts for r in uds1.decode(p).records]
        self.assertEqual(len(got), 500)


HUB_API = BUILT and 'z3' in inspect.signature(__import__('UserDB.sync.session', fromlist=['x']).SyncHub.set_link).parameters
KEY = 'c0ffee00' * 8
KEYB = bytes.fromhex(KEY)


@unittest.skipUnless(HUB_API, 'SyncHub.set_link(z3=) not there')
class Session(unittest.TestCase):
    """ negotiation per link (wire z3=), fallback on NAK dictionary until link down, an old partner """

    def setUp(self):
        import tempfile
        from tests.uds1_hub_link import Clock, Station
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.clock = Clock()
        self.a = Station(tmp.name, 'a', 'MD1AAA', self.clock)
        self.b = Station(tmp.name, 'b', 'MD2BBB', self.clock)
        self.a.add_partner('MD2BBB', KEY)
        self.b.add_partner('MD1AAA', KEY)
        for i in range(60):
            self.b.db.update(f'MD{i % 9 + 1}{chr(65 + i % 26)}{chr(65 + i // 26)}Q',
                             {'name': NAMES[i % len(NAMES)], 'qth': 'Neu' + NAMES[(i + 2) % len(NAMES)]}, 'U',
                             ts=int(self.clock()) - 100 - i, create=True)

    def wire(self, z3):
        from tests.uds1_hub_link import wire
        wire(self.a, self.b, z3=z3)

    def data_methods(self, st):
        return [method(d) for d in st.out if d.startswith(b'UDS1 DATA') or b' DATA ' in d.split(b'\n', 1)[0]]

    def full(self):
        self.b.out.clear()
        self.assertEqual(self.a.fetch('MD2BBB', full=True), '')
        ms = self.data_methods(self.b)
        self.assertTrue(ms, 'no DATA answer')
        return ms

    def z3_off_audits(self, st):
        return [a for a, k in st.audit if a == ('userdb', 'sync_z3_off')]

    def test_old_partner_never_z3(self):
        self.wire((True, False))                         # b (the deliverer) is not allowed: a is old for it
        self.assertNotIn('3', self.full())

    def test_allowed_partner_gets_z3_and_data_right(self):
        self.wire((False, True))
        self.assertIn('3', self.full())
        (rev,) = self.a.previews()
        self.assertEqual(rev['n'], 120, 'fields of 60 records')

    def test_signed_nak_dictionary_off_until_link_down(self):
        self.wire((False, True))
        nak = uds1.encode('NAK', 'MD1AAA', int(self.clock()), {'why': 'dictionary'}, key=KEYB)
        self.b.hub.on_payload('MD1AAA', nak, True)
        self.assertEqual(len(self.z3_off_audits(self.b)), 1)
        self.clock.t += 7200
        self.assertNotIn('3', self.full(), 'no z=3 after NAK dictionary on the same link')
        self.b.hub.set_link('MD1AAA', None)              # link down
        self.wire((False, True))                         # up again, handshake allows it
        self.clock.t += 7200
        self.assertIn('3', self.full(), 'z=3 again on the next link')

    def test_unsigned_nak_dictionary_does_not_switch_off(self):
        """ USERDB>TESTWACHE-12: 'after a signed NAK why=dictionary'; an unsigned one can come from anybody """
        self.wire((False, True))
        nak = uds1.encode('NAK', 'MD1AAA', int(self.clock()), {'why': 'dictionary'})
        self.b.hub.on_payload('MD1AAA', nak, True)
        self.assertEqual(self.z3_off_audits(self.b), [])
        self.assertIn('3', self.full())

    def test_budget_on_the_line(self):
        self.wire((False, True))
        self.full()
        for d in self.b.out:
            self.assertLessEqual(uds1.prp_wire_len(d), uds1.MAX_PART)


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
