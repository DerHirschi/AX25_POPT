"""Protocol tests: UserDB sync UDS1 (doc/protokolle/userdb_sync.md), codec and merge, hard inputs.

Runs only where UserDB/sync exists (feature/userdb, A3 S1); skipped elsewhere. Codec tests need no UserDB, the
merge tests use the real UserDB in a temp data dir. Calls and values invented (MD<n>xxx), no user data.
Findings stay as expectedFailure until the owner fixes them.
"""
import random
import time
import tracemalloc
import unittest
import zlib

from tests.proto_helpers import rng, mutate, FUZZ_CASES, long_fuzz

try:
    from UserDB.sync import uds1
except ImportError:                                 # not merged yet
    uds1 = None

T0 = 1798000000
NOW = T0 + 3600
SENDER = 'MD2TWB'
KEY = b'md-test-key-not-secret'


def need_uds1(cls):
    return unittest.skipIf(uds1 is None, 'UserDB.sync.uds1 not in this tree')(cls)


def rand_call(r):
    base = 'MD%d' % r.randint(0, 9) + ''.join(r.choice('ABCDEFGHIJKLMNOPQRSTUVWXYZ') for _ in range(r.randint(1, 3)))
    ssid = r.choice(('', '', '-%d' % r.randint(1, 15)))
    return base + ssid


def rand_value(r):
    pool = 'abcdefghijklmnopqrstuvwxyzÄÖÜäöüß0123456789 .-/@#éñ€漢字'
    text = ''.join(r.choice(pool) for _ in range(r.randint(1, 40)))
    return ' '.join(text.lstrip('@ ').split()) or 'x'     # '@...' is the call-relative home BBS form


def rand_record(r):
    keys = r.sample(sorted(uds1.KEYS), r.randint(1, 4))
    fields = tuple(uds1.Field(k, rand_value(r), T0 - r.randint(0, 10 ** 7), r.choice(uds1.RANKS),
                              r.randint(0, uds1.MAX_HOPS), r.choice(('', SENDER, 'MD7TWO')))
                   for k in keys)
    return uds1.Record(rand_call(r), fields)


def valid_messages(r, n=40):
    out = []
    for i in range(n):
        recs = [rand_record(r) for _ in range(r.randint(0, 6))]
        kind = r.choice(('DATA', 'DATA', 'FILE', 'REQ', 'SUM', 'NAK'))
        if kind not in uds1.RECORD_KINDS:
            recs = []
        key = KEY if i % 3 == 0 else None
        out.append((uds1.encode(kind, SENDER, T0, {'r': '1-9'}, recs, key=key, compress=bool(i % 2)), key))
    return out


@need_uds1
class TestUds1Conformance(unittest.TestCase):

    def test_roundtrip_random_records(self):
        r = rng('uds1-roundtrip')
        for _ in range(FUZZ_CASES):
            recs = [rand_record(r) for _ in range(r.randint(1, 20))]
            for key in (None, KEY):
                for comp in (False, True):
                    msg = uds1.decode(uds1.encode('DATA', SENDER, T0, {}, recs, key=key, compress=comp), key)
                    self.assertEqual(len(recs), len(msg.records))
                    for a, b in zip(recs, msg.records):
                        self.assertEqual(a.call, b.call)
                        # 2.2 S3: times go over the wire in whole minutes (floor); the field time is minute x 60
                        self.assertEqual([(f.key, f.value, int(f.ts) // 60 * 60, f.src, f.hops, f.origin or SENDER)
                                          for f in a.fields],
                                         [(f.key, f.value, f.ts, f.src, f.hops, f.origin) for f in b.fields])
                    self.assertEqual(bool(key), msg.signed)

    def test_base36_edges(self):
        for n in (0, 1, -1, 35, 36, -36, 36 ** 8 - 1, -(36 ** 8 - 1), 10 ** 12):
            self.assertEqual(n, uds1.from36(uds1.to36(n)))

    def test_header_rules(self):
        good = b'UDS1 DATA MD2TWB %s\n' % uds1.to36(T0).encode()
        self.assertEqual('DATA', uds1.decode(good).kind)
        for bad, reason in ((b'UDS2 DATA MD2TWB 1\n', 'version'), (b'UDS1 XXX MD2TWB 1\n', 'header'),
                            (b'UDS1 DATA md2twb 1\n', 'header'), (b'UDS1 DATA MD2TWB -1\n', 'header'),
                            (b'UDS1 DATA MD2TWB 1 n=1 n=1\n', 'header'), (b'UDS1 DATA MD2TWB 1', 'header'),
                            (b'UDS1 DATA MD2TWB 1 ' + b'a=' + b'x' * 600 + b'\n', 'header'),
                            (b'UDS1 REQ MD2TWB 1\nbody', 'body'), (b'UDS1 DATA MD2TWB 1 n=2\nMD5TWU\t@0UNx\n', 'count'),
                            (b'UDS1 DATA MD2TWB 1 z=7\nxx', 'dictionary'),
                            (b'UDS1 DATA MD2TWB 1 z=1\nnot deflate', 'inflate')):
            with self.assertRaises(uds1.UDSError) as cm:
                uds1.decode(bad)
            self.assertEqual(reason, cm.exception.reason, bad[:40])

    def test_signature_bound_to_header_and_body(self):
        wire = uds1.encode('DATA', SENDER, T0, {'r': '2'}, [rand_record(rng('sig'))], key=KEY)
        self.assertTrue(uds1.decode(wire, KEY).signed)
        with self.assertRaises(uds1.UDSError):
            uds1.decode(wire, b'other key')
        with self.assertRaises(uds1.UDSError):
            uds1.decode(wire.replace(b'r=2', b'r=3'), KEY)
        with self.assertRaises(uds1.UDSError):
            uds1.decode(wire[:-1] + bytes([wire[-1] ^ 1]), KEY)
        unsigned = uds1.encode('DATA', SENDER, T0, {}, [rand_record(rng('sig'))])
        with self.assertRaises(uds1.UDSError):
            uds1.decode(unsigned, KEY)
        with self.assertRaises(uds1.UDSError):
            uds1.decode(unsigned, need_signature=True)

    def test_tab_cr_and_controls_never_reach_a_value(self):
        rec = uds1.Record('MD5TWU', (uds1.Field('name', 'a\tb\rc\nd\x00e\x1bf', T0, 'U'),))
        msg = uds1.decode(uds1.encode('DATA', SENDER, T0, {}, [rec], compress=False))
        value = msg.records[0].fields[0].value
        self.assertFalse(any(ch in value for ch in '\t\r\n\x00\x1b'), repr(value))


@need_uds1
class TestUds1Limits(unittest.TestCase):

    def test_deflate_bomb_refused_small(self):
        comp = zlib.compressobj(9, zlib.DEFLATED, -15)
        body = comp.compress(b'A' * 50_000_000) + comp.flush()
        for kind in ('DATA', 'FILE'):
            wire = b'UDS1 %s MD2TWB %s z=2\n' % (kind.encode(), uds1.to36(T0).encode()) + body
            tracemalloc.start()
            t = time.monotonic()
            try:
                with self.assertRaises(uds1.UDSError):
                    uds1.decode(wire)
                peak = tracemalloc.get_traced_memory()[1]
            finally:
                tracemalloc.stop()
            self.assertLess(time.monotonic() - t, 2.0)
            self.assertLess(peak, 4 * uds1.FILE_MAX_BODY)

    def test_record_limits(self):
        line = b'MD5TWU\t@0U\tNx\n'
        def z(body):
            return zlib.compress(body, 9)[2:-4]
        ok = b'UDS1 DATA MD2TWB 1 z=2\n' + z(line * uds1.MAX_RECORDS)
        self.assertEqual(uds1.MAX_RECORDS, len(uds1.decode(ok).records))
        with self.assertRaises(uds1.UDSError):
            uds1.decode(b'UDS1 DATA MD2TWB 1 z=2\n' + z(line * (uds1.MAX_RECORDS + 1)))
        with self.assertRaises(uds1.UDSError):
            uds1.decode(b'UDS1 FILE MD2TWB 1 z=2\n' + z(line * (uds1.FILE_MAX_RECORDS + 1)))

    def test_plain_body_over_limit(self):
        with self.assertRaises(uds1.UDSError):
            uds1.decode(b'UDS1 DATA MD2TWB 1\n' + b'x' * (uds1.MAX_BODY + 1))

    def test_data_part_over_wire_limit_refused(self):
        """ spec: parts at most 2 KB (encode); decode refuses a non-FILE message over MAX_DATA_WIRE
            (found 22.12. on 6d7ab26b: no wire limit at all, fixed in 1a60857f) """
        limit = getattr(uds1, 'MAX_DATA_WIRE', uds1.MAX_PART)
        recs = [uds1.Record('MD5TW%s' % uds1.to36(i).upper(), (uds1.Field('name', 'x%d' % i * 60, T0, 'U'),))
                for i in range(30)]
        wire = uds1.encode('DATA', SENDER, T0, {'p': '1/1'}, recs, compress=False)
        self.assertGreater(len(wire), limit)
        with self.assertRaises(uds1.UDSError):
            uds1.decode(wire)

    def test_collector_total_body_capped(self):
        """ spec: at most 64 KB decompressed while receiving (all parts of one answer). Found 22.12. on 6d7ab26b:
            300 parts, about 14 MB joined. Here: compressed parts under the wire limit, 9 long fields per record. """
        keys = sorted(uds1.KEYS)
        col = uds1.PartCollector()
        joined = None
        body = 0
        n = 0
        try:
            for i in range(1, 65):
                recs = []
                for _ in range(7):             # 448 records: under MAX_RECORDS
                    n += 1
                    recs.append(uds1.Record('MD5%s' % uds1.to36(n).upper().rjust(3, 'A'),
                                            tuple(uds1.Field(k, ('v%d' % n) * 60, T0, 'U') for k in keys)))
                wire = uds1.encode('DATA', SENDER, T0, {'p': '%d/64' % i}, recs, compress=True)
                body += sum(len(f.value) for r in recs for f in r.fields)
                joined = col.add(uds1.decode(wire))
        except uds1.UDSError:
            return
        self.fail('joined %d KB of values from 64 parts' % (body // 1024) if joined else 'no error, nothing joined')

    def test_duplicate_code_and_tab_flood(self):
        """ USERDB>TESTWACHE-2: each field code once per record, at most MAX_LINE_PARTS TAB pieces """
        dup = uds1.decode(b'UDS1 DATA MD2TWB 1\nMD5TWU\t@0U\tNa\tNb\n')
        self.assertLessEqual(sum(1 for r in dup.records for f in r.fields if f.key == 'name'), 1)
        flood = b'MD5TWU' + b'\t@0U' * 200 + b'\tNa\n'
        msg = uds1.decode(b'UDS1 DATA MD2TWB 1\n' + flood)
        self.assertEqual((), msg.records)

@need_uds1
class TestUds1Parts(unittest.TestCase):

    def _parts(self, n=4, sender=SENDER):
        r = rng('parts')
        recs = [rand_record(r) for _ in range(60)]
        parts = uds1.encode_parts('DATA', sender, T0, {'r': '1-60'}, recs, max_part=600)
        self.assertGreaterEqual(len(parts), n)
        return [uds1.decode(p) for p in parts], recs

    def test_in_order_joins(self):
        parts, recs = self._parts()
        col = uds1.PartCollector()
        out = [col.add(p) for p in parts]
        self.assertTrue(all(o is None for o in out[:-1]))
        self.assertEqual(len(recs), len(out[-1].records))

    def test_wrong_orders_refused(self):
        parts, _ = self._parts()
        bad_orders = (parts[1:], [parts[0], parts[0]], [parts[0], parts[2]], list(reversed(parts)),
                      [parts[0], parts[1], parts[1]])
        for seq in bad_orders:
            col = uds1.PartCollector()
            with self.assertRaises(uds1.UDSError):
                for p in seq:
                    col.add(p)

    def test_other_sender_or_answer_refused(self):
        parts, _ = self._parts()
        col = uds1.PartCollector()
        col.add(parts[0])
        with self.assertRaises(uds1.UDSError):
            col.add(parts[1]._replace(sender='MD3TWC'))
        col = uds1.PartCollector()
        col.add(parts[0])
        with self.assertRaises(uds1.UDSError):
            col.add(parts[1]._replace(params=dict(parts[1].params, r='5-9')))

    def test_after_error_starts_fresh(self):
        parts, recs = self._parts()
        col = uds1.PartCollector()
        with self.assertRaises(uds1.UDSError):
            col.add(parts[1])
        out = [col.add(p) for p in parts]
        self.assertEqual(len(recs), len(out[-1].records))


@need_uds1
class TestUds1Fuzz(unittest.TestCase):

    def _run(self, cases, name):
        r = rng(name)
        seeds = valid_messages(r)
        others = []
        for case in range(cases):
            wire, key = r.choice(seeds)
            blob = wire
            for _ in range(r.randint(1, 3)):
                blob = mutate(r, blob, keep_head=r.choice((0, 5, 10)))
            if r.random() < .1:
                blob = blob[:r.randint(0, len(blob))]
            for k, need in ((None, False), (key, False), (None, True)):
                try:
                    msg = uds1.decode(blob, k, need)
                except uds1.UDSError:
                    continue
                except Exception as ex:             # anything else is a finding
                    others.append((type(ex).__name__, str(ex)[:60], blob[:60]))
                    continue
                self.assertLessEqual(len(msg.records), uds1.FILE_MAX_RECORDS)
                for rec in msg.records:
                    self.assertTrue(uds1.valid_call(rec.call), rec.call)
                    for f in rec.fields:
                        self.assertIn(f.key, uds1.KEYS)
                        self.assertIn(f.src, uds1.RANKS)
                        self.assertLessEqual(f.hops, uds1.MAX_HOPS)
                        self.assertEqual(f.value, uds1.clean_value(f.value))
        self.assertEqual([], others[:5])

    def test_mutated_messages_only_udserror(self):
        self._run(FUZZ_CASES * 3, 'uds1-fuzz')

    @long_fuzz
    def test_mutated_messages_long(self):
        self._run(FUZZ_CASES * 10, 'uds1-fuzz-long')


@need_uds1
class TestUds1Merge(unittest.TestCase):
    """ preview/apply with the real UserDB in a temp data dir """

    @classmethod
    def setUpClass(cls):
        from cfg_tmpdir import TmpDataDirMixin
        cls._mix = TmpDataDirMixin

    def setUp(self):
        from cfg_tmpdir import TmpDataDirMixin
        import UserDB.UserDBmain  # noqa: F401
        from UserDB.sync import merge
        self.merge = merge
        self._tmp = type('T', (TmpDataDirMixin, unittest.TestCase), {'runTest': lambda s: None})()
        self._tmp.setUp()
        from UserDB.UserDBmain import UserDB
        self.db = UserDB()
        self.db.get_entry('MD1TWA', add_new=True)

    def tearDown(self):
        self._tmp.tearDown()

    def test_foreign_m_never_m_and_only_public_keys(self):
        from UserDB.UserDBmain import LOCAL_ONLY_FIELDS
        r = rng('merge')
        recs = [rand_record(r) for _ in range(80)]
        recs.append(uds1.Record('MD5TWM', (uds1.Field('name', 'Sysop', NOW, 'M'),)))
        msg = self._via_parts(recs)
        for cap in ('M', 'U', 'W', None, 'Z'):
            items = self.merge.preview(self.db, msg, own_calls=('MD1TWA',), cap=cap, now=NOW)
            self.assertTrue(items)
            for it in items:
                self.assertNotEqual('M', it.src, it)
                self.assertNotIn(it.key, LOCAL_ONLY_FIELDS)
                self.assertLessEqual(it.ts, NOW + self.merge.FUTURE_SLACK)
        items = self.merge.preview(self.db, msg, own_calls=('MD1TWA',), cap='W', now=NOW)
        self.merge.apply(self.db, items)
        ent = self.db.get_entry('MD5TWM', add_new=False)
        self.assertTrue(ent)

    @staticmethod
    def _via_parts(recs):
        col = uds1.PartCollector()
        out = None
        for wire in uds1.encode_parts('DATA', SENDER, T0, {}, recs):
            out = col.add(uds1.decode(wire))
        return out

    def test_typ_sysop_never_taken_nor_exported(self):
        """ USERDB>TESTWACHE-2: TYP SYSOP is never exported and never taken over """
        msg = uds1.decode(b'UDS1 DATA MD2TWB %s\nMD5TWS\t@0U\tTSYSOP\tNa\n' % uds1.to36(T0).encode())
        items = self.merge.preview(self.db, msg, own_calls=('MD1TWA',), cap='W', now=NOW)
        self.merge.apply(self.db, items)
        ent = self.db.get_entry('MD5TWS', add_new=False)
        self.assertNotEqual('SYSOP', str(getattr(ent, 'TYP', '') or '').upper())
        own = self.db.get_entry('MD1TWA', add_new=False)
        own.TYP = 'SYSOP'
        self.db.update('MD1TWA', {'name': 'Own'}, 'M', ts=NOW)
        records, _more, _rev = self.merge.export_delta(self.db, 0)
        typs = [f.value.upper() for r in records for f in r.fields if f.key == 'typ']
        self.assertNotIn('SYSOP', typs)

    def test_far_times_clamped(self):
        lines = (b'MD5TWU\t@zzzzzzzzU\tNfuture\n', b'MD5TWV\t@-zzzzzzzzU\tNpast\n')
        msg = uds1.decode(b'UDS1 DATA MD2TWB %s\n' % uds1.to36(T0).encode() + b''.join(lines))
        items = self.merge.preview(self.db, msg, own_calls=('MD1TWA',), now=NOW)
        by = {it.call: it for it in items}
        self.assertLessEqual(by['MD5TWU'].ts, NOW)
        self.assertNotEqual(self.merge.INVALID, by['MD5TWU'].action)

    def test_merge_fuzz_no_exception(self):
        r = rng('merge-fuzz')
        for _ in range(max(20, FUZZ_CASES // 10)):
            wire, _key = r.choice(valid_messages(r, 6))
            blob = mutate(r, wire, keep_head=r.choice((0, 30)))
            try:
                msg = uds1.decode(blob)
            except uds1.UDSError:
                continue
            items = self.merge.preview(self.db, msg, own_calls=('MD1TWA',), cap=r.choice(('W', 'M', 'C')), now=NOW)
            self.merge.apply(self.db, items, selected=[r.randint(-3, len(items) + 3) for _ in range(5)])


if __name__ == '__main__':
    unittest.main()
