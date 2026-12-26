"""
UDS1 z=3 (KOORDINATION>USERDB-82, draft doc/protokolle/userdb_sync.md 2.4, fbe38f9e3): raw deflate with the preset
dictionary DICTS[3] followed by DICTS[1]. Independent tests of DEV-Testwache from the spec text:
  - the receiver takes z=3 whatever the handshake said; a body packed with another dictionary under z=3 and an
    unknown method are refused;
  - without being allowed (old partner below PRP_VER_UDS1_Z3, the file of case (b)) the sender never uses z=3;
  - allowed: per part the shortest of raw/z=1/z=2/z=3, the byte budget per part (prp_wire_len <= MAX_PART) kept;
  - "nothing new" and one field stay raw.
skipUnless built (DICTS[3]). Switch names from spec 2.4 (USERDB>TESTWACHE-12): uds1.encode/encode_parts(z3=True, key=KEYB0),
SyncHub.set_link(..., z3=True, key=KEYB0), tests/uds1_hub_link.wire(z3=(a, b)). Names generic, calls MD<n>xxx.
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


KEYB0 = bytes.fromhex('c0ffee00' * 8)


def z3_message(records, zdict, key=KEYB0, sig_dict=None):
    """ a z=3 DATA message packed with zdict; signed as a sender whose dictionary 3 is sig_dict (spec 2.4 V2':
        s = HMAC(key, header + LF + SHA256(DICTS[3]) + body)); key None: unsigned """
    import hashlib
    raw = uds1.encode('DATA', 'MD1AAA', TS, {}, records, compress=False)
    head, body = raw.split(b'\n', 1)
    c = zlib.compressobj(9, zlib.DEFLATED, -15, 9, zlib.Z_DEFAULT_STRATEGY, zdict)
    head, body = head + b' z=3', c.compress(body) + c.flush()
    if key is None:
        return head + b'\n' + body
    extra = hashlib.sha256(uds1.DICTS[3] if sig_dict is None else sig_dict).digest()
    return head + b' s=' + uds1.sign(key, head + b'\n' + extra + body).encode() + b'\n' + body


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
        m = uds1.decode(z3_message(rs, uds1.ZMETHODS['3']), key=KEYB0)
        self.assertEqual([r.call for r in m.records], [r.call for r in rs])
        self.assertEqual(m.records[0].fields[0].value, rs[0].fields[0].value)
        self.assertEqual(m.skipped, 0)

    def test_foreign_or_broken_dictionary_refused(self):
        """ V2': a sender with another dictionary 3 signs with its hash - refused before inflate: dictionary """
        rs = recs(20)
        other = b'Xaver\tYvonne\tZell' * 20
        for name, zd in (('other dict3', other), ('dict1 as dict3', uds1.DICTS[1]),
                         ('own data, other hash', uds1.ZMETHODS['3'])):
            with self.subTest(name):
                with self.assertRaises(UDSError) as cm:
                    uds1.decode(z3_message(rs, zd, sig_dict=other if name != 'dict1 as dict3' else uds1.DICTS[1]),
                                key=KEYB0)
                self.assertEqual(cm.exception.reason, 'dictionary')

    def test_refused_before_inflate(self):
        from unittest import mock
        with mock.patch.object(uds1.zlib, 'decompressobj', side_effect=AssertionError('inflated')):
            with self.assertRaises(UDSError):
                uds1.decode(z3_message(recs(5), uds1.ZMETHODS['3'], sig_dict=b'other'), key=KEYB0)

    def test_unsigned_z3_refused(self):
        for key in (None, KEYB0):
            with self.subTest(receiver_key=bool(key)):
                with self.assertRaises(UDSError) as cm:
                    uds1.decode(z3_message(recs(5), uds1.ZMETHODS['3'], key=None), key=key)
                self.assertEqual(cm.exception.reason, 'signature')

    def test_z1_with_z3_written_in_refused(self):
        w = uds1.encode('DATA', 'MD1AAA', TS, {}, recs(20), key=KEYB0)
        self.assertEqual(method(w), '1')
        with self.assertRaises(UDSError):
            uds1.decode(w.replace(b' z=1', b' z=3', 1), key=KEYB0)

    def test_dictionaries_pinned(self):
        import hashlib
        self.assertEqual(hashlib.sha256(uds1.DICTS[3]).digest(), uds1.Z3_SIGN_EXTRA)

    def test_unknown_method_still_dictionary(self):
        wire = z3_message(recs(5), uds1.ZMETHODS['3'], key=None).replace(b' z=3\n', b' z=4\n')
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
                got = uds1.encode('DATA', 'MD1AAA', TS, {}, rs, z3=True, key=KEYB0)
                old = uds1.encode('DATA', 'MD1AAA', TS, {}, rs, key=KEYB0)
                self.assertLessEqual(len(got), len(old))
                self.assertEqual(uds1.decode(got, key=KEYB0).records, uds1.decode(old, key=KEYB0).records)

    def test_shortest_form_wins_also_one_field(self):
        """ KOORDINATION 26.12.: no rule for one field - the shortest of raw, z=1, z=2, z=3 wins """
        import hashlib
        for rs in (recs(1, fields=1), recs(1), recs(3), recs(30)):
            with self.subTest(n=len(rs)):
                got = uds1.encode('DATA', 'MD1AAA', TS, {}, rs, z3=True, key=KEYB0)
                raw = uds1.encode('DATA', 'MD1AAA', TS, {}, rs, compress=False)
                body = raw.split(b'\n', 1)[1]
                lens = {'': len(body)}
                for zid, zd in uds1.ZMETHODS.items():
                    c = zlib.compressobj(9, zlib.DEFLATED, -15, 9, zlib.Z_DEFAULT_STRATEGY, zd) if zd else \
                        zlib.compressobj(9, zlib.DEFLATED, -15, 9)
                    lens[zid] = len(c.compress(body) + c.flush()) + 3 + len(zid)
                best = min(lens.values())
                self.assertEqual(lens[method(got)], best, lens)

    def test_nothing_new_raw_and_no_key_no_z3(self):
        self.assertEqual(method(uds1.encode('DATA', 'MD1AAA', TS, {}, [], z3=True, key=KEYB0)), '')
        self.assertNotEqual(method(uds1.encode('DATA', 'MD1AAA', TS, {}, recs(50), z3=True)), '3',
                            'z=3 signed only: no key, no z=3')

    def test_budget_per_part_kept(self):
        parts = uds1.encode_parts('DATA', 'MD1AAA', TS, {}, recs(500), z3=True, key=KEYB0)
        self.assertTrue(any(method(p) == '3' for p in parts), 'z=3 never chosen for name data')
        for p in parts:
            self.assertLessEqual(uds1.prp_wire_len(p), uds1.MAX_PART)
        got = [r for p in parts for r in uds1.decode(p, key=KEYB0).records]
        self.assertEqual(len(got), 500)


def z3_bad_from_b(records):
    """ a z=3 DATA from MD2BBB signed with the right key but another dictionary 3 (or a forged frame) """
    import hashlib
    raw = uds1.encode('DATA', 'MD2BBB', TS, {}, records, compress=False)
    head, body = raw.split(b'\n', 1)
    c = zlib.compressobj(9, zlib.DEFLATED, -15, 9, zlib.Z_DEFAULT_STRATEGY, uds1.ZMETHODS['3'])
    head, body = head + b' z=3', c.compress(body) + c.flush()
    sig = uds1.sign(KEYB0, head + b'\n' + hashlib.sha256(b'another').digest() + body)
    return head + b' s=' + sig.encode() + b'\n' + body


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

    def test_bad_z3_frames_one_nak_a_link_and_10_min(self):
        from unittest import mock
        self.wire((False, True))
        mono = [5000.0]
        p = mock.patch.object(self.a.hub, '_mono', lambda: mono[0])
        p.start()
        self.addCleanup(p.stop)
        bad = z3_bad_from_b(recs(5))

        def naks():
            out = []
            for d in self.a.out:
                try:
                    m = uds1.decode(d, key=KEYB)
                except UDSError:
                    continue
                if m.kind == 'NAK' and m.params.get('why') == 'dictionary':
                    out.append(m)
            return out
        with self.assertLogs(level='WARNING') as cm:
            for _ in range(5):
                self.a.hub.on_payload('MD2BBB', bad, True)
        self.assertEqual(len(naks()), 1, 'at most one NAK dictionary a link and 600 s')
        self.assertEqual(len([x for x in cm.output if 'z=3 refused' in x]), 1)
        mono[0] += 601
        self.a.hub.on_payload('MD2BBB', bad, True)
        self.assertEqual(len(naks()), 2)

    def test_z3_off_one_warning_no_body(self):
        self.wire((False, True))
        nak = uds1.encode('NAK', 'MD1AAA', int(self.clock()), {'why': 'dictionary'}, key=KEYB)
        with self.assertLogs(level='WARNING') as cm:
            self.b.hub.on_payload('MD1AAA', nak, True)
            self.b.hub.on_payload('MD1AAA', uds1.encode('NAK', 'MD1AAA', int(self.clock()) + 1,
                                                       {'why': 'dictionary'}, key=KEYB), True)
        self.assertEqual(len([x for x in cm.output if 'z=3 off' in x]), 1, cm.output)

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
