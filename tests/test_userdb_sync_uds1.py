"""A3 S1: UDS1 codec - wire format, signature, compression, limits, parts (doc/protokolle/userdb_sync.md section 2).

Calls and values invented (MD<n>xxx), no user data.
"""
import random
import unittest
import zlib

from UserDB.sync import uds1
from UserDB.sync.uds1 import Field, Record, UDSError

T0 = 1798000000
KEY = b'test-key-not-secret'


def rec(call, *fields):
    return Record(call, tuple(fields))


def sample_records(n=3, seed=1):
    """ Invented records; origin given (decode fills the sender in for an empty one). """
    rnd = random.Random(seed)
    out = []
    for i in range(n):
        call = 'MD%d%s' % (i % 10, 'ABCDEFGHIJ'[i // 10 % 10] + 'ABCDEFGHIJ'[i // 100 % 10] + 'Y')
        word = ''.join(rnd.choice('abcdefghijklmnopqrstuvwxyz') for _ in range(rnd.randint(4, 12)))
        out.append(rec(call,
                       Field('name', 'Otto %d' % i, T0 - 3600, 'U', 0, 'MD2BBB'),
                       Field('qth', word.capitalize(), T0 - 3600, 'U', 0, 'MD2BBB'),
                       Field('home_bbs', call + '@MD1BBS.#XX.YYY.DEU.EU', T0 - 7200, 'R', 1, 'MD1BBS'),
                       Field('typ', 'SYSOP', T0 - 10, 'A', 0, 'MD2BBB')))
    return out


def minutes(recs):
    """ what comes back: S3 sends whole minutes """
    return tuple(r._replace(fields=tuple(f._replace(ts=f.ts // 60 * 60) for f in r.fields)) for r in recs)


class Base36Test(unittest.TestCase):
    def test_round_trip(self):
        for n in (0, 1, 35, 36, 18000, -18000, 10 ** 9, -1):
            self.assertEqual(uds1.from36(uds1.to36(n)), n)
        self.assertEqual(uds1.to36(18000), 'dw0')           # the example in the spec: base + 5 h


class LineTest(unittest.TestCase):
    def test_spec_example(self):
        r = rec('MD2ABC', Field('name', 'Erika', T0 + 18000, 'U'), Field('qth', 'Musterstadt', T0 + 18000, 'U'),
                Field('home_bbs', 'MD2ABC@MD1BBS.#XX.YYY.DEU.EU', T0 + 18000, 'U'))
        line = uds1.encode_line(r, 'MD2BBB', T0)
        self.assertEqual(line, 'MD2ABC\t@8cU\tNErika\tQMusterstadt\tH@MD1BBS.#XX.YYY.DEU.EU')    # 300 min
        back, bad = uds1.decode_line(line, 'MD2BBB', T0)
        self.assertEqual(bad, 0)
        self.assertEqual(back.fields[2].value, 'MD2ABC@MD1BBS.#XX.YYY.DEU.EU')
        self.assertEqual(back.fields[0].origin, 'MD2BBB')                    # default origin = sender

    def test_meta_switch_hops_origin(self):
        r = rec('MD3XYZ', Field('home_bbs', 'MD1BBS.#XX.EU', T0 + 1656, 'R', 0, 'MD1BBS'),
                Field('qth', 'Neustadt', T0 - 5, 'U', 2, 'MD3XYZ'))
        line = uds1.encode_line(r, 'MD2BBB', T0)
        # S3: minutes, each @ relative to the one before (T0 is 40 s into its minute)
        self.assertEqual(line, 'MD3XYZ\t@sR/MD1BBS\tHMD1BBS.#XX.EU\t@-sU^2/MD3XYZ\tQNeustadt')
        back, _ = uds1.decode_line(line, 'MD2BBB', T0)
        self.assertEqual(back.fields[0].ts, T0 - 40 + 28 * 60)
        self.assertEqual(back.fields[1], Field('qth', 'Neustadt', T0 - 40, 'U', 2, 'MD3XYZ'))

    def test_values_one_line(self):
        r = rec('MD1ABC', Field('name', 'A\tB\r\nC\x1b', T0, 'U'))
        line = uds1.encode_line(r, 'MD2BBB', T0)
        self.assertEqual(line.count('\t'), 2)
        self.assertNotIn('\n', line)
        self.assertNotIn('\x1b', line)

    def test_broken_pieces_skipped(self):
        cases = {
            'md1abc\t@0U\tNx': (None, 1),                                    # bad call
            'MD1ABC\tNx': ((), 1),                                           # field before any meta
            'MD1ABC\t@0Q\tNx': ((), 2),                                      # unknown source: meta + field
            'MD1ABC\t@0U^99\tNx': ((), 2),                                   # too many hops
            'MD1ABC\t@0U\tXunknown\tEmail\tNok': (('name',), 0),             # unknown / reserved codes ignored
            'MD1ABC\t@0U\tN' + 'x' * 300: ((), 1),                           # too long
        }
        for line, (keys, bad) in cases.items():
            back, skipped = uds1.decode_line(line, 'MD2BBB', T0)
            self.assertEqual(skipped, bad, line[:30])
            if keys is None:
                self.assertIsNone(back)
            else:
                self.assertEqual(tuple(f.key for f in back.fields), keys, line[:30])

    def test_fields_per_record_bounded(self):
        """ SECURITY>USERDB-3 MUSS-1a: 10 000 fields in one line = broken line; a code counts once """
        line = 'MD1ABC\t@0U' + '\tNx' * 10000
        back, skipped = uds1.decode_line(line, 'MD2BBB', T0)
        self.assertEqual((back, skipped), (None, 1))
        back, skipped = uds1.decode_line('MD1ABC\t@0U\tNa\tNb\tQc\t@1U\tNd', 'MD2BBB', T0)
        self.assertEqual(([f.value for f in back.fields], skipped), (['a', 'c'], 2))

    def test_code_counts_once_also_when_first_broken(self):
        """ U1 (spec 5.1, SPEC_CODE_ABGLEICH_R66): a broken first N does not let a second N in """
        for line in ('MD1ABC\t@0U\tN' + 'x' * 300 + '\tNb\tQc',            # first too long
                     'MD1ABC\tNa\t@0U\tNb\tQc'):                         # first before any meta
            back, skipped = uds1.decode_line(line, 'MD2BBB', T0)
            self.assertEqual(([f.key for f in back.fields], skipped), (['qth'], 2), line[:20])

    def test_cleared_field(self):
        back, _ = uds1.decode_line('MD1ABC\t@0U\tQ', 'MD2BBB', T0)
        self.assertEqual(back.fields[0].value, '')


class MessageTest(unittest.TestCase):
    def test_round_trip_compressed_and_signed(self):
        recs = sample_records(40)
        wire = uds1.encode('DATA', 'MD2BBB', T0, {'r': '80'}, recs, KEY)
        header = wire.split(b'\n', 1)[0].decode()
        self.assertRegex(header, r'^UDS1 DATA MD2BBB tqhdog r=80 z=[12] s=[A-Za-z0-9_-]{11}$')      # S3: compact
        msg = uds1.decode(wire, KEY)
        self.assertTrue(msg.signed)
        self.assertEqual(msg.records, minutes(recs))

    def test_small_body_not_compressed(self):
        wire = uds1.encode('DATA', 'MD2BBB', T0, {}, [rec('MD1ABC', Field('qth', 'X', T0, 'U'))])
        self.assertNotIn(b'z=1', wire)
        self.assertEqual(uds1.decode(wire).records[0].fields[0].value, 'X')

    def test_dictionary_helps(self):
        recs = sample_records(5)
        body = ''.join(uds1.encode_line(r, 'MD2BBB', T0) + '\n' for r in recs).encode()
        plain = zlib.compressobj(9, zlib.DEFLATED, -15)
        plain_len = len(plain.compress(body) + plain.flush())
        wire = uds1.encode('DATA', 'MD2BBB', T0, {}, recs)
        self.assertLess(len(wire.split(b'\n', 1)[1]), plain_len)

    def test_signature(self):
        wire = uds1.encode('DATA', 'MD2BBB', T0, {'r': '1-3'}, sample_records(3), KEY)
        with self.assertRaises(UDSError) as cm:
            uds1.decode(wire, b'other key')
        self.assertEqual(cm.exception.reason, 'signature')
        tampered = wire.replace(b'r=1-3', b'r=1-4')
        self.assertRaises(UDSError, uds1.decode, tampered, KEY)
        body_flip = wire[:-3] + bytes([wire[-3] ^ 1]) + wire[-2:]
        self.assertRaises(UDSError, uds1.decode, body_flip, KEY)
        unsigned = uds1.encode('DATA', 'MD2BBB', T0, {}, sample_records(3))
        self.assertRaises(UDSError, uds1.decode, unsigned, KEY)               # key known: signature required
        self.assertRaises(UDSError, uds1.decode, unsigned, None, True)
        self.assertFalse(uds1.decode(unsigned).signed)                        # PRP: optional

    def test_requests(self):
        wire = uds1.encode('REQ', 'MD1AAA', T0, {'since': '40'}, key=KEY)
        msg = uds1.decode(wire, KEY)
        self.assertEqual((msg.kind, msg.sender, msg.param_int('since')), ('REQ', 'MD1AAA', 40))
        self.assertEqual(uds1.decode(b'UDS1 NAK MD2BBB 1 why=not-partner\n').params['why'], 'not-partner')
        self.assertRaises(UDSError, uds1.decode, b'UDS1 REQ MD1AAA 1 since=1\nbody')
        self.assertRaises(ValueError, uds1.encode, 'REQ', 'MD1AAA', T0, {}, sample_records(1))
        self.assertEqual(uds1.decode(b'UDS1 REQ MD1AAA 1 since=x\n').param_int('since', -1), -1)

    def test_header_errors(self):
        bad = {
            b'UDS2 DATA MD2BBB 1 n=0\n': 'version',
            b'XYZ\n': 'header',
            b'UDS1 DATA MD2BBB 1 n=0': 'header',                           # no LF
            b'UDS1 HELLO MD2BBB 1\n': 'header',
            b'UDS1 DATA md2bbb 1\n': 'header',
            b'UDS1 DATA MD2BBB -1\n': 'header',
            b'UDS1 DATA MD2BBB 1 s=0123456789a n=0\n': 'header',           # s not last
            b'UDS1 DATA MD2BBB 1 n=0 s=0123456789abcdef\n': 'header',      # S1 hex signature: refused
            b'UDS1 DATA MD2BBB 1 n=0 n=0\n': 'header',                     # twice
            b'UDS1 DATA MD2BBB 1 N=0\n': 'header',
            b'UDS1 DATA MD2BBB 1 n=2\nMD1ABC\t@0U\tNx\n': 'count',
            b'UDS1 DATA MD2BBB 1 z=7\n\x00': 'dictionary',
            b'UDS1 DATA MD2BBB 1 z=1\n\xff\xff\xff': 'inflate',
            b'UDS1 DATA MD2BBB 1798000000\n': 'header',                   # S1 decimal base-ts: 10 characters
            b'UDS1 DATA MD2BBB 1 ' + b'x=' + b'a' * 600 + b'\n': 'header',
        }
        for wire, reason in bad.items():
            with self.assertRaises(UDSError, msg=wire[:40]) as cm:
                uds1.decode(wire)
            self.assertEqual(cm.exception.reason, reason, wire[:40])
        msg = uds1.decode(b'UDS1 DATA MD2BBB 1 later=x n=1\nMD1ABC\t@0U\tNx\n')      # unknown param ignored
        self.assertEqual(msg.params['later'], 'x')

    def test_decompression_bomb(self):
        body = b'MD1ABC\t@0U\tN' + b'x' * 200 + b'\n'
        bomb = body * 2000                                                  # ~420 KB, compresses to a few KB
        comp = zlib.compressobj(9, zlib.DEFLATED, -15)
        wire = b'UDS1 DATA MD2BBB 1 z=1\n' + comp.compress(bomb) + comp.flush()
        self.assertLess(len(wire), 4000)
        with self.assertRaises(UDSError) as cm:
            uds1.decode(wire)
        self.assertEqual(cm.exception.reason, 'size')

    def test_record_limit(self):
        recs = [rec('MD%dA%s' % (i % 10, uds1.to36(i).upper().rjust(2, 'A')), Field('qth', 'X', T0, 'U'))
                for i in range(uds1.MAX_RECORDS + 1)]
        wire = uds1.encode('DATA', 'MD2BBB', T0, {}, recs)
        with self.assertRaises(UDSError) as cm:
            uds1.decode(wire)
        self.assertEqual(cm.exception.reason, 'records')
        file_wire = uds1.encode('FILE', 'MD2BBB', T0, {}, recs)
        self.assertEqual(len(uds1.decode(file_wire).records), uds1.MAX_RECORDS + 1)

    def test_bad_utf8_line_skipped(self):
        msg = uds1.decode(b'UDS1 DATA MD2BBB 1\nMD1ABC\t@0U\tN\xff\nMD2ABC\t@0U\tNok\n')
        self.assertEqual((len(msg.records), msg.skipped), (1, 1))

    def test_random_garbage_never_crashes(self):
        rnd = random.Random(5)
        good = uds1.encode('DATA', 'MD2BBB', T0, {}, sample_records(10))
        for _ in range(500):
            data = bytearray(good)
            for _k in range(rnd.randint(1, 8)):
                data[rnd.randrange(len(data))] = rnd.randrange(256)
            try:
                uds1.decode(bytes(data))
            except UDSError:
                pass


class PartsTest(unittest.TestCase):
    def test_split_and_join(self):
        recs = sample_records(300)
        parts = uds1.encode_parts('DATA', 'MD2BBB', T0, {'r': '1-300'}, recs, KEY)
        self.assertGreater(len(parts), 1)
        self.assertTrue(all(len(p) <= uds1.MAX_PART for p in parts))
        col = uds1.PartCollector()
        out = None
        for i, wire in enumerate(parts, 1):
            out = col.add(uds1.decode(wire, KEY))
            if i < len(parts):
                self.assertIsNone(out)
        self.assertEqual(sorted(out.records), sorted(minutes(recs)))
        self.assertTrue(out.signed)
        self.assertEqual(out.params['r'], '1-300')

    def test_too_many_parts_and_body_sum(self):
        """ SECURITY>USERDB-3 MUSS-1b: at most MAX_PARTS parts, MAX_BODY over all parts """
        col = uds1.PartCollector()
        empty = uds1.decode(b'UDS1 DATA MD2BBB 1 r=1-2 p=1/9999 n=0\n')
        with self.assertRaises(UDSError) as cm:
            col.add(empty)
        self.assertEqual(cm.exception.reason, 'part')
        total = uds1.MAX_PARTS
        col = uds1.PartCollector()
        line = 'MD1ABC\t@0U\tN' + 'x' * 250 + '\n'
        body = (line * 4).encode()
        out = None
        with self.assertRaises(UDSError) as cm:
            for i in range(1, total + 1):
                part = uds1.Message('DATA', 'MD2BBB', T0, {'r': '1-2', 'p': f'{i}/{total}'},
                                    (uds1.Record('MD1ABC', ()),), 0, False, len(body) * 20)
                out = col.add(part)
        self.assertEqual(cm.exception.reason, 'size')
        self.assertIsNone(out)

    def test_data_part_size_on_the_wire(self):
        """ SECURITY>USERDB-3 MUSS-1c: a DATA message over MAX_DATA_WIRE is refused before inflating """
        rnd = random.Random(9)
        recs = [rec('MD%dA%s' % (i % 10, uds1.to36(i).upper().rjust(2, 'A')),
                    Field('qth', ''.join(rnd.choice('abcdefghijklmnopqrstuvwxyz') for _ in range(30)), T0, 'U'))
                for i in range(200)]
        wire = uds1.encode('DATA', 'MD2BBB', T0, {}, recs)
        self.assertGreater(len(wire), uds1.MAX_DATA_WIRE)
        with self.assertRaises(UDSError) as cm:
            uds1.decode(wire)
        self.assertEqual(cm.exception.reason, 'size')
        self.assertEqual(len(uds1.decode(uds1.encode('FILE', 'MD2BBB', T0, {}, recs)).records), 200)
        for part in uds1.encode_parts('DATA', 'MD2BBB', T0, {}, recs, KEY):
            uds1.decode(part, KEY)

    def test_order_and_mixing(self):
        parts = [uds1.decode(p) for p in uds1.encode_parts('DATA', 'MD2BBB', T0, {'r': '1-300'},
                                                            sample_records(300), max_part=800)]
        self.assertGreater(len(parts), 3)
        col = uds1.PartCollector()
        self.assertRaises(UDSError, col.add, parts[1])                       # missing first part
        col.add(parts[0])
        self.assertRaises(UDSError, col.add, parts[2])                       # gap
        col.add(parts[0])                                                    # reset: start again works
        other = uds1.decode(uds1.encode('DATA', 'MD3CCC', T0, {'r': '1-300', 'p': '2/%d' % len(parts)},
                                        sample_records(1)))
        self.assertRaises(UDSError, col.add, other)                          # other sender
        small = uds1.PartCollector(max_records=10)
        self.assertRaises(UDSError, small.add, parts[0])


if __name__ == '__main__':
    unittest.main()
