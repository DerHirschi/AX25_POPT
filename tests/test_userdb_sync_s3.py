"""UDS1 S3a/S3b (PRIO 91, plan PLAN_UDS1_S3): partners and keys (data/UserDB_sync_keys.json, 0600) and the
transport-neutral sync machine SyncHub. Two hubs with two user DBs are wired back to back - the transport is a
list, no PRP. Calls and values invented (MD<n>xxx), keys made up here, no user data.
"""
import json
import os
import stat
import unittest

from cfg_tmpdir import TmpDataDirMixin
import UserDB.UserDBmain, userdb_boot  # noqa: F401  the USER_DB singleton loads here, not in a test's temp dir
from UserDB.sync import keys, merge, session, state, uds1

KEY = 'a1b2c3d4' * 8           # 64 hex, made up for the test


class Clock:
    def __init__(self, t=1798000000.0):
        self.t = t

    def __call__(self):
        return self.t


class Station:
    """ one PoPT station: user DB, partners, cursors, hub, audit lines and its outgoing wire """

    def __init__(self, tmp, name, call, clock):
        from UserDB.UserDBmain import UserDB
        self.call = call
        self.db = UserDB()
        self.partners = keys.SyncPartners(os.path.join(tmp, f'{name}_keys.json'))
        self.state = state.SyncState(os.path.join(tmp, f'{name}_sync.json'))
        self.audit = []
        self.hub = session.SyncHub(self.db, self.partners, self.state, own_calls=lambda: [call], clock=clock,
                                   audit=lambda *a, **k: self.audit.append((a, k)))
        self.out = []


def wire(a, b, drop=None, mangle=None):
    """ a <-> b: what a sends goes to b at once (sysop_ok True) unless drop(i, data) / mangle(i, data) """
    def sender(src, dst):
        def send(data):
            i = len(src.out)
            src.out.append(data)
            if drop and drop(src, i, data):
                return True
            if mangle:
                data = mangle(src, i, data)
            dst.hub.on_payload(src.call, data, True)
            return True
        return send
    a.hub.set_link(b.call, sender(a, b), a.call)
    b.hub.set_link(a.call, sender(b, a), b.call)


class Base(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.clock = Clock()
        tmp = self.tmp_data_dir if hasattr(self, 'tmp_data_dir') else os.getcwd()
        self.a = Station(tmp, 'a', 'MD1AAA', self.clock)
        self.b = Station(tmp, 'b', 'MD2BBB', self.clock)
        self.a.partners.set_partner('MD2BBB')
        self.b.partners.set_partner('MD1AAA')

    def put(self, st, call, **fields):
        st.db.update(call, fields, 'U', ts=int(self.clock()) - 100, create=True)

    def name(self, st, call):
        ent = st.db.get_entry(call, add_new=False)
        return getattr(ent, 'Name', None) if ent else None


class TestPartnersKeys(Base):
    def test_file_mode_and_no_key_out(self):
        p = self.a.partners
        p.set_key('md2bbb', KEY.upper())
        self.assertEqual(stat.S_IMODE(os.stat(p.path).st_mode), 0o600)
        self.assertEqual(p.get('MD2BBB'), {'call': 'MD2BBB', 'cap': 'W', 'enabled': True, 'key_set': True,
                                            'key_expected': True})
        self.assertNotIn(KEY, repr(p.list()))
        self.assertEqual(p.key_bytes('MD2BBB'), bytes.fromhex(KEY))
        again = keys.SyncPartners(p.path)
        self.assertEqual(again.key_bytes('MD2BBB'), bytes.fromhex(KEY))

    def test_refused_values(self):
        p = self.a.partners
        for bad in ('', 'abc', 'g' * 32, 'a' * 31, 'a' * 66):
            with self.assertRaises(keys.KeyError_):
                p.set_key('MD2BBB', bad)
        with self.assertRaises(keys.KeyError_):
            p.set_key('MD9ZZZ', KEY)                                     # not a partner
        for cap in ('M', 'U', 'X', ''):
            with self.assertRaises(keys.KeyError_):
                p.set_partner('MD3CCC', cap=cap)
        with self.assertRaises(keys.KeyError_):
            p.set_partner('NO CALL')
        self.assertEqual(p.key_bytes('MD2BBB'), None)

    def test_new_key_once_and_clear(self):
        p = self.a.partners
        k = p.new_key('MD2BBB')
        self.assertEqual(len(k), 64)
        self.assertEqual(p.key_bytes('MD2BBB'), bytes.fromhex(k))
        self.assertTrue(p.clear_key('MD2BBB'))
        self.assertEqual(p.get('MD2BBB')['key_expected'], False)
        self.assertTrue(p.accepts('MD2BBB'))

    def test_broken_file_refuses_expected_key(self):
        """ E2: the key is gone (broken entry) but was expected: the partner is refused, not synced unsigned """
        p = self.a.partners
        p.set_key('MD2BBB', KEY)
        with open(p.path, encoding='utf-8') as f:
            raw = json.load(f)
        raw['partners']['MD2BBB']['key'] = 'kaputt'
        with open(p.path, 'w', encoding='utf-8') as f:
            json.dump(raw, f)
        again = keys.SyncPartners(p.path)
        self.assertFalse(again.accepts('MD2BBB'))
        with open(p.path, 'w', encoding='utf-8') as f:
            f.write('{kaputt')
        with self.assertLogs('PoPT', 'WARNING'):
            self.assertEqual(keys.SyncPartners(p.path).list(), [])


class TestHub(Base):
    def test_fetch_review_apply_cursor_idempotent(self):
        self.put(self.b, 'MD5ABC', name='Erika', qth='Musterstadt')
        wire(self.a, self.b)
        self.assertEqual(self.a.hub.fetch('MD2BBB', full=True), '')
        (rev,) = self.a.hub.reviews()
        self.assertEqual((rev['partner'], rev['kind']), ('MD2BBB', 'fetch'))
        self.assertIsNone(self.name(self.a, 'MD5ABC'))                   # nothing before apply
        err, changed = self.a.hub.apply(rev['id'])
        self.assertEqual(err, '')
        self.assertGreaterEqual(changed, 2)
        self.assertEqual(self.name(self.a, 'MD5ABC'), 'Erika')
        cur = self.a.state.cursor('MD2BBB')
        self.assertGreater(cur, 0)
        self.assertEqual(self.a.hub.fetch('MD2BBB'), '')                 # delta: nothing new
        (rev,) = self.a.hub.reviews()
        self.assertEqual(rev['n'], 0)
        self.assertEqual(self.a.hub.apply(rev['id'])[1], 0)
        self.assertEqual(self.a.state.cursor('MD2BBB'), cur)

    def test_offer_goes_to_review_never_cursor(self):
        self.put(self.a, 'MD6XYZ', name='Otto')
        wire(self.a, self.b)
        self.assertEqual(self.a.hub.offer('MD2BBB'), '')
        (rev,) = self.b.hub.reviews()
        self.assertEqual(rev['kind'], 'offer')
        self.b.hub.apply(rev['id'])
        self.assertEqual(self.name(self.b, 'MD6XYZ'), 'Otto')
        self.assertEqual(self.b.state.cursor('MD1AAA'), 0)

    def test_not_partner(self):
        self.b.partners.remove('MD1AAA')
        wire(self.a, self.b)
        self.assertEqual(self.a.hub.fetch('MD2BBB', full=True), '')
        nak = uds1.decode(self.b.out[-1])
        self.assertEqual((nak.kind, nak.params.get('why')), ('NAK', 'not-partner'))
        self.assertEqual(self.a.hub.link_state('MD2BBB')['state'], 'idle')
        self.assertEqual(self.a.hub.reviews(), [])
        self.assertEqual(self.b.hub.offer('MD1AAA'), session.E_NOT_PARTNER)
        self.a.hub.offer('MD2BBB')                                       # offer to a station that refuses
        self.assertEqual(self.b.hub.reviews(), [])

    def test_sysop_not_ok_refused(self):
        wire(self.a, self.b)
        req = uds1.encode('REQ', 'MD1AAA', int(self.clock()), {'c': '0'})
        self.b.hub.on_payload('MD1AAA', req, False)
        self.assertEqual(uds1.decode(self.b.out[-1]).params.get('why'), 'not-partner')

    def test_signature_mandatory_with_key(self):
        self.put(self.b, 'MD5ABC', name='Erika')
        self.a.partners.set_key('MD2BBB', KEY)
        wire(self.a, self.b)                                              # B has no key: unsigned answer
        self.a.hub.fetch('MD2BBB', full=True)
        self.assertEqual(self.a.hub.reviews(), [])
        self.assertIn((('userdb', 'sync_reject'), {'call': 'MD2BBB', 'by': 'uds1', 'why': 'signature', 'n': 1}),
                      self.a.audit)
        self.b.partners.set_key('MD1AAA', KEY)
        self.clock.t += 2 * session.FULL_EVERY_S
        self.a.hub.fetch('MD2BBB', full=True)
        self.assertEqual(len(self.a.hub.reviews()), 1)
        self.assertNotIn(KEY, repr(self.a.audit) + repr(self.b.audit))

    def test_parts_out_of_order_and_link_down(self):
        import random
        rnd = random.Random(7)
        for i in range(200):                          # varied values: several parts even compressed
            self.put(self.b, f'MD{i % 9 + 1}X{i:03d}'[:6], name=''.join(rnd.choice('abcdefghijklmnop') for _ in range(18)),
                     qth=''.join(rnd.choice('ABCDEFGHIJKLMNOPQRSTUVWXYZ') for _ in range(36)))
        dropped = []
        wire(self.a, self.b, drop=lambda src, i, d: src is self.b and i == 1 and not dropped.append(i))
        self.a.hub.fetch('MD2BBB', full=True)
        self.assertGreater(len(self.b.out), 2)                            # several parts
        self.assertEqual(self.a.hub.reviews(), [])
        self.assertEqual(self.a.state.cursor('MD2BBB'), 0)
        self.assertEqual(self.a.hub.link_state('MD2BBB')['error'], 'part')
        # link breaks while receiving: nothing applied
        self.b.out.clear()
        wire(self.a, self.b, drop=lambda src, i, d: src is self.b and i >= 1)
        self.clock.t += 2 * session.FULL_EVERY_S
        self.a.hub.fetch('MD2BBB', full=True)
        self.assertEqual(self.a.hub.link_state('MD2BBB')['state'], 'receiving')
        self.a.hub.link_down('MD2BBB')
        self.assertEqual(self.a.hub.link_state('MD2BBB'), {'state': 'idle', 'link': False, 'error': 'link'})
        self.assertEqual(self.a.hub.reviews(), [])

    def test_timeout(self):
        wire(self.a, self.b, drop=lambda src, i, d: src is self.b)
        self.a.hub.fetch('MD2BBB', full=True)
        self.clock.t += session.TIMEOUT_S - 1
        self.a.hub.tick()
        self.assertEqual(self.a.hub.link_state('MD2BBB')['state'], 'requested')
        self.clock.t += 2
        self.a.hub.tick()
        self.assertEqual(self.a.hub.link_state('MD2BBB')['state'], 'idle')
        self.assertEqual(self.a.hub.fetch('MD2BBB'), session.E_RATE)     # cursor 0 = full: once an hour

    def test_range_refused(self):
        self.put(self.b, 'MD5ABC', name='Erika')

        def mangle(src, i, data):
            if src is self.b and data.startswith(b'UDS1 DATA'):
                return data.replace(b' r=', b' r=9999999', 1)       # to far beyond since + REV_STEP_MAX
            return data
        wire(self.a, self.b, mangle=mangle)
        self.a.hub.fetch('MD2BBB', full=True)
        self.assertEqual(self.a.hub.reviews(), [])
        self.assertEqual(self.a.hub.link_state('MD2BBB')['error'], 'range')

    def test_full_rate_and_busy_and_no_link(self):
        self.assertEqual(self.a.hub.fetch('MD2BBB'), session.E_NO_LINK)
        wire(self.a, self.b, drop=lambda src, i, d: src is self.b)
        self.assertEqual(self.a.hub.fetch('MD2BBB', full=True), '')
        self.assertEqual(self.a.hub.fetch('MD2BBB', full=True), session.E_BUSY)
        self.a.hub.link_down('MD2BBB')
        wire(self.a, self.b)
        self.assertEqual(self.a.hub.fetch('MD2BBB', full=True), session.E_RATE)
        self.assertEqual(self.a.hub.fetch('MD9ZZZ'), session.E_NOT_PARTNER)

    def test_reviews_per_partner_bounded(self):
        wire(self.a, self.b)
        for _ in range(4):
            self.b.hub.offer('MD1AAA')
            self.b.hub.delivered_since.clear()
        self.assertEqual(len(self.a.hub.reviews()), session.REVIEWS_PER_PARTNER)

    def test_payload_fuzz_never_raises(self):
        wire(self.a, self.b)
        import random
        rnd = random.Random(4711)
        for _ in range(300):
            blob = bytes(rnd.randrange(256) for _ in range(rnd.randrange(0, 300)))
            if rnd.random() < 0.5:
                blob = b'UDS1 DATA MD2BBB tqhdog r=2 p=1/1 ' + blob
            self.a.hub.on_payload('MD2BBB', blob, True)
        self.a.hub.on_payload(None, None, True)
        self.a.hub.on_payload('MD2BBB', 'text', True)
        self.assertEqual(self.a.hub.reviews(), [])

    def test_follow_ups_into_one_review(self):
        for i in range(30):
            self.put(self.b, f'MD{i % 9 + 1}Y{i:02d}', name=f'N{i}')
        orig = merge.export_delta

        def small(db, since, limit=uds1.MAX_RECORDS):
            return orig(db, since, 10)
        merge.export_delta = small
        try:
            wire(self.a, self.b)
            self.a.hub.fetch('MD2BBB', full=True)
        finally:
            merge.export_delta = orig
        reqs = [d for d in self.a.out if d.startswith(b'UDS1 REQ')]
        self.assertGreaterEqual(len(reqs), 3)
        (rev,) = self.a.hub.reviews()
        self.a.hub.apply(rev['id'])
        self.assertEqual(self.name(self.a, 'MD3Y29'), 'N29')


if __name__ == '__main__':
    unittest.main()


class TestSecurity27(Base):
    """ SECURITY>USERDB-27: SOLL 1 throttled reject audit, SOLL 2 memory = file, SOLL 3 broken file aside and keys
        expected, KANN 1 stale REQ / offer refused """

    def rejects(self, st):
        return [k for a, k in st.audit if a == ('userdb', 'sync_reject')]

    def test_reject_audit_throttled(self):
        self.a.partners.set_key('MD2BBB', KEY)
        wire(self.a, self.b)
        bad = uds1.encode('REQ', 'MD2BBB', int(self.clock()), {'c': '0'}, key=bytes.fromhex('00' * 32))
        for _ in range(1000):
            self.a.hub.on_payload('MD2BBB', bad, True)
        self.assertEqual([k['n'] for k in self.rejects(self.a)], [1])
        self.clock.t += session.REJECT_AUDIT_S
        self.a.hub.on_payload('MD2BBB', bad, True)
        self.assertEqual([k['n'] for k in self.rejects(self.a)], [1, 1000])
        self.a.hub.on_payload('MD9ZZZ', bad, True)                       # another (partner, why): at once
        self.assertEqual(len(self.rejects(self.a)), 3)

    def test_failed_write_changes_nothing(self):
        from unittest import mock
        p = self.a.partners
        with open(p.path, 'rb') as f:
            before = f.read()
        for op, args in ((p.set_key, ('MD2BBB', KEY)), (p.set_partner, ('MD3CCC',)), (p.remove, ('MD2BBB',)),
                         (p.clear_key, ('MD2BBB',))):
            with self.subTest(op.__name__), \
                    mock.patch('UserDB.sync.keys.write_file_atomic', side_effect=OSError('full')), \
                    self.assertLogs('PoPT', 'ERROR'):
                with self.assertRaises(keys.KeyError_) as cm:
                    op(*args)
                self.assertEqual(cm.exception.reason, 'save')
            with open(p.path, 'rb') as f:
                self.assertEqual(f.read(), before)
            self.assertEqual(p.list(), keys.SyncPartners(p.path).list())

    def test_broken_file_kept_aside_and_keys_expected(self):
        p = self.a.partners
        p.set_key('MD2BBB', KEY)
        with open(p.path, 'w', encoding='utf-8') as f:
            f.write('{kaputt')
        with self.assertLogs('PoPT', 'WARNING'):
            again = keys.SyncPartners(p.path)
        self.assertTrue(again.load_failed)
        aside = [n for n in os.listdir(os.path.dirname(p.path)) if '.broken-' in n]
        self.assertEqual(len(aside), 1)
        again.set_partner('MD2BBB')
        self.assertFalse(again.accepts('MD2BBB'))                         # no key yet: refused
        again.set_key('MD2BBB', KEY)
        self.assertTrue(again.accepts('MD2BBB'))
        with open(os.path.join(os.path.dirname(p.path), aside[0]), encoding='utf-8') as f:
            self.assertEqual(f.read(), '{kaputt')                       # not overwritten
        # counter check: a sound file - a new partner without key is accepted as before
        sound = keys.SyncPartners(p.path)
        self.assertFalse(sound.load_failed)
        sound.set_partner('MD3CCC')
        self.assertTrue(sound.accepts('MD3CCC'))

    def test_stale_request_and_offer_refused(self):
        self.put(self.a, 'MD6XYZ', name='Otto')
        wire(self.a, self.b)
        old = int(self.clock()) - session.FRESH_S - 1
        self.b.hub.on_payload('MD1AAA', uds1.encode('REQ', 'MD1AAA', old, {'c': '0'}), True)
        self.assertEqual(uds1.decode(self.b.out[-1]).params.get('why'), 'header')
        recs, _m, to = merge.export_delta(self.a.db, 0)
        for part in uds1.encode_parts('DATA', 'MD1AAA', old, {'r': str(to)}, recs):
            self.b.hub.on_payload('MD1AAA', part, True)
        self.assertEqual(self.b.hub.reviews(), [])
        self.assertEqual(self.a.hub.offer('MD2BBB'), '')                   # fresh offer: taken
        self.assertEqual(len(self.b.hub.reviews()), 1)


class TestUdbFile(Base):
    """ S3d: the UDB GET file (case b) - privacy, limits, gate, reading back into a file preview """

    def setUp(self):
        super().setUp()
        from UserDB.sync import udb_file
        self.f = udb_file

    def test_only_person_sysop_wp_and_not_private(self):
        t = int(self.clock()) - 100
        self.b.db.update('MD5ABC', {'name': 'Erika', 'qth': 'Musterstadt'}, 'U', ts=t, create=True)
        self.b.db.update('MD5ABC', {'loc': 'JO50AB'}, 'A', ts=t)                   # APRS: not in the file
        self.b.db.update('MD6PRI', {'name': 'Privat'}, 'U', ts=t, create=True)
        self.assertTrue(self.f.set_private(self.b.db, 'md6pri-3', True))
        self.assertFalse(self.f.set_private(self.b.db, 'MD9ZZZ', True))
        self.assertIsNone(self.b.db.get_entry('MD9ZZZ', add_new=False))
        data, n, cut = self.f.build_file(self.b.db, 'MD2BBB', self.clock())
        self.assertFalse(cut)
        msg = self.f.read_file(data, 'MD2BBB-8')
        self.assertEqual(msg.kind, 'FILE')
        calls = {r.call for r in msg.records}
        self.assertIn('MD5ABC', calls)
        self.assertNotIn('MD6PRI', calls)
        keys_ = {f.key for r in msg.records for f in r.fields}
        self.assertNotIn('loc', keys_)
        self.assertNotIn(b' s=', data.split(b'\n')[0])
        self.assertEqual(self.f.file_name('MD2BBB-1', 1798000000), 'MD2BBB_udb_261223.uds')

    def test_since_and_foreign_header(self):
        self.b.db.update('MD5OLD', {'name': 'Alt'}, 'U', ts=int(self.clock()) - 10 * 86400, create=True)
        self.b.db.update('MD5NEU', {'name': 'Neu'}, 'U', ts=int(self.clock()) - 100, create=True)
        data, n, _ = self.f.build_file(self.b.db, 'MD2BBB', self.clock(), since_ts=int(self.clock()) - 86400)
        self.assertEqual({r.call for r in self.f.read_file(data, 'MD2BBB').records}, {'MD5NEU'})
        with self.assertRaises(uds1.UDSError):
            self.f.read_file(data, 'MD3CCC')                                       # 5.3: header call != link
        with self.assertRaises(uds1.UDSError):
            self.f.read_file(uds1.encode('REQ', 'MD2BBB', 1798000000, {'c': '0'}), 'MD2BBB')

    def test_limits_wire_and_records(self):
        import random
        rnd = random.Random(5)
        t = int(self.clock()) - 100
        for i in range(2500):
            call = 'MD%d%s' % (i % 9 + 1, ''.join(chr(65 + (i // 26 ** k) % 26) for k in range(3)))
            self.b.db.update(call, {'name': ''.join(rnd.choice('abcdefghijklmnopqrstuvwxyz') for _ in range(20)),
                                    'qth': ''.join(rnd.choice('ABCDEFGHIJKLMNOPQRSTUVWXYZ') for _ in range(40))},
                             'U', ts=t - i, create=True)
        data, n, cut = self.f.build_file(self.b.db, 'MD2BBB', self.clock())
        self.assertTrue(cut)
        self.assertLessEqual(len(data), uds1.FILE_MAX_WIRE)
        msg = self.f.read_file(data, 'MD2BBB')
        self.assertEqual((len(msg.records), msg.params.get('m')), (n, '1'))
        self.assertGreater(n, 100)

    def test_gate(self):
        g = self.f.FetchGate()
        day = 1798000000
        self.assertEqual(g.begin('MD5ABC-1', day), '')
        self.assertEqual(g.begin('MD5ABC', day + 10), self.f.E_DAY)
        self.assertEqual(g.begin('MD6ABC', day), '')
        self.assertEqual(g.begin('MD7ABC', day), self.f.E_BUSY)
        g.end('MD5ABC')
        self.assertEqual(g.begin('MD7ABC', day), '')
        g.end('MD6ABC')
        g.end('MD7ABC')
        self.assertEqual(g.begin('MD5ABC', day + 86400), '')

    def test_file_review_cap_c(self):
        self.b.db.update('MD5ABC', {'name': 'Erika'}, 'M', ts=int(self.clock()) - 100, create=True)
        data, _n, _ = self.f.build_file(self.b.db, 'MD2BBB', self.clock())
        rid = self.a.hub.file_review(self.f.read_file(data, 'MD2BBB'), 'MD2BBB')
        rev = self.a.hub.review(rid)
        self.assertEqual(rev.kind, 'file')
        self.assertEqual({it.src for it in rev.items}, {'C'})                      # M from outside: capped to C
        self.assertEqual(self.a.hub.apply(rid)[0], '')
        self.assertEqual(self.name(self.a, 'MD5ABC'), 'Erika')
        self.assertEqual(self.a.state.cursor('MD2BBB'), 0)
