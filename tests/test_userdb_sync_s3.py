"""UDS1 S3a/S3b (PRIO 91, plan PLAN_UDS1_S3): partners and keys (data/UserDB_sync_keys.json, 0600) and the
transport-neutral sync machine SyncHub. Two hubs with two user DBs are wired back to back - the transport is a
list, no PRP. Calls and values invented (MD<n>xxx), keys made up here, no user data.
"""
import json
import os
import stat
import unittest
from contextlib import ExitStack
from unittest import mock

from cfg_tmpdir import TmpDataDirMixin
import UserDB.UserDBmain, userdb_boot  # noqa: F401  the USER_DB singleton loads here, not in a test's temp dir
from UserDB.sync import keys, merge, session, state, uds1

KEY = 'a1b2c3d4' * 8           # 64 hex, made up for the test


from uds1_hub_link import Clock, Station, wire  # noqa: E402  the shared test interface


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
                                            'key_expected': True, 'apply_mail_direct': False})   # PRIO 122 S4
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
        self.assertEqual(self.a.hub.reviews(), [])                       # an empty fetch closes itself (B1)
        self.assertEqual(self.a.state.cursor('MD2BBB'), cur)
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
        self.assertEqual(self.a.hub.link_state('MD2BBB'), {'state': 'idle', 'link': False, 'error': 'link',
                                                          'own': '', 'next_full': 0, 'peer_full': 0,
                                                          'login': None})       # R83-2 D3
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
        # Nachtest 123 B1: a full fetch that timed out does not count for the brake (was E_RATE)
        self.assertEqual(self.a.hub.fetch('MD2BBB'), '')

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
        self.clock.t += 1                                                   # a new REQ, not a replay at B
        self.assertEqual(self.a.hub.fetch('MD2BBB', full=True), '')         # broken by link down: not counted (B1)
        self.assertEqual(self.a.hub.link_state('MD2BBB')['error'], 'nak:rate')     # B served the first: its brake
        self.assertEqual(self.a.hub.fetch('MD9ZZZ'), session.E_NOT_PARTNER)

    def test_refused_part_ends_the_fetch_with_nak_size(self):
        """ PRP>USERDB-8: a part the transport refuses -> NAK why=size, the fetcher stops at once """
        self.put(self.b, 'MD5ABC', name='Erika')
        wire(self.a, self.b, drop=lambda src, i, data: False)
        real = self.b.hub._links['MD1AAA'].send
        self.b.hub._links['MD1AAA'].send = lambda data: False if data.split(b' ', 2)[1] == b'DATA' else real(data)
        self.assertEqual(self.a.hub.fetch('MD2BBB', full=True), '')
        self.assertEqual(uds1.decode(self.b.out[-1]).params.get('why'), 'size')
        self.assertEqual(self.a.hub.link_state('MD2BBB')['state'], session.IDLE)
        self.assertEqual(self.a.hub.reviews(), [])

    def test_reviews_per_partner_bounded(self):
        self.put(self.b, 'MD5ABC', name='Erika')
        wire(self.a, self.b)
        for _ in range(4):
            self.clock.t += 1                                   # not the same message again (replay)
            self.b.hub.offer('MD1AAA')
            self.b.hub.state.reset('MD1AAA')                  # offer everything again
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

        def small(db, since, limit=uds1.MAX_RECORDS, skip_origin='', **kw):
            return orig(db, since, 10, skip_origin=skip_origin, **kw)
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

    def test_broken_file_not_moved_is_never_overwritten(self):
        """ SECURITY>USERDB-28 KANN 1: moving the broken file aside failed -> no write until it is gone """
        from unittest import mock
        p = self.a.partners
        with open(p.path, 'w', encoding='utf-8') as f:
            f.write('{kaputt')
        with mock.patch('UserDB.sync.keys.os.replace', side_effect=OSError('busy')), self.assertLogs('PoPT', 'WARNING'):
            again = keys.SyncPartners(p.path)
        with self.assertLogs('PoPT', 'ERROR'), self.assertRaises(keys.KeyError_) as cm:
            again.set_partner('MD3CCC')
        self.assertEqual(cm.exception.reason, 'save')
        with open(p.path, encoding='utf-8') as f:
            self.assertEqual(f.read(), '{kaputt')
        os.remove(p.path)                                               # the sysop saved it by hand
        self.assertEqual(again.set_partner('MD3CCC'), 'MD3CCC')
        self.assertFalse(again.accepts('MD3CCC'))                         # still expects a key

    def test_stale_request_and_offer_refused(self):
        """ KOORDINATION 25.12.: outside +-FRESH_S of now -> NAK why=stale (REQ and offers) """
        self.put(self.a, 'MD6XYZ', name='Otto')
        wire(self.a, self.b)
        for old in (int(self.clock()) - session.FRESH_S - 1, int(self.clock()) + session.FRESH_S + 1):
            self.b.hub.on_payload('MD1AAA', uds1.encode('REQ', 'MD1AAA', old, {'c': '0'}), True)
            self.assertEqual(uds1.decode(self.b.out[-1]).params.get('why'), 'stale')
            recs, _m, to = merge.export_delta(self.a.db, 0)
            for part in uds1.encode_parts('DATA', 'MD1AAA', old, {'r': str(to)}, recs):
                self.b.hub.on_payload('MD1AAA', part, True)
            self.assertEqual(uds1.decode(self.b.out[-1]).params.get('why'), 'stale')
        self.assertEqual(self.b.hub.reviews(), [])
        edge = int(self.clock()) - session.FRESH_S                       # the edge itself is fresh
        self.b.hub.on_payload('MD1AAA', uds1.encode('REQ', 'MD1AAA', edge, {'c': '0'}), True)
        self.assertEqual(uds1.decode(self.b.out[-1]).kind, 'DATA')
        self.assertEqual(self.a.hub.offer('MD2BBB'), '')                   # fresh offer: taken
        self.assertEqual(len(self.b.hub.reviews()), 1)

    def test_replay_refused_and_throttled(self):
        """ the same signed message again within the window -> NAK why=replay, audit throttled """
        self.a.partners.set_key('MD2BBB', KEY)
        self.b.partners.set_key('MD1AAA', KEY)
        self.put(self.b, 'MD5ABC', name='Erika')
        wire(self.a, self.b)
        req = uds1.encode('REQ', 'MD1AAA', int(self.clock()), {'c': '0'}, key=bytes.fromhex(KEY))
        self.b.hub.on_payload('MD1AAA', req, True)
        self.assertEqual(uds1.decode(self.b.out[-1]).kind, 'DATA')
        for _ in range(50):
            self.b.hub.on_payload('MD1AAA', req, True)
        self.assertEqual(uds1.decode(self.b.out[-1]).params.get('why'), 'replay')
        self.assertEqual([k['n'] for k in self.rejects(self.b) if k['why'] == 'replay'], [1])
        # an offer replayed
        self.assertEqual(self.b.hub.offer('MD1AAA'), '')
        self.assertEqual(len(self.a.hub.reviews()), 1)
        offer = self.b.out[-1]
        self.a.hub.on_payload('MD2BBB', offer, True)
        self.assertEqual(uds1.decode(self.a.out[-1]).params.get('why'), 'replay')
        self.assertEqual(len(self.a.hub.reviews()), 1)
        # counter check: a new REQ (one second later) is answered
        self.clock.t += 1
        self.b.hub.on_payload('MD1AAA', uds1.encode('REQ', 'MD1AAA', int(self.clock()), {'c': '1'},
                                                    key=bytes.fromhex(KEY)), True)     # a delta: no full rate
        self.assertEqual(uds1.decode(self.b.out[-1]).kind, 'DATA')

    def test_minute_tie_same_on_both_stations(self):
        """ KOORDINATION 25.12.: times in minutes; two origins in the same minute -> the smaller origin call wins,
            on both stations, whatever seconds each one knows """
        minute = int(self.clock()) // 60 * 60
        self.a.db.update('MD5ABC', {'qth': 'Altdorf'}, 'W', ts=minute + 5, create=True)      # MD1AAA, earlier
        self.b.db.update('MD5ABC', {'qth': 'Bergheim'}, 'W', ts=minute + 50, create=True)    # MD2BBB, later
        wire(self.a, self.b)
        for st, partner in ((self.a, 'MD2BBB'), (self.b, 'MD1AAA')):
            self.clock.t += 1
            self.assertEqual(st.hub.fetch(partner, full=True), '')
            (rev,) = st.hub.reviews()
            st.hub.apply(rev['id'])
        qth = [getattr(st.db.get_entry('MD5ABC', add_new=False), 'QTH', None) for st in (self.a, self.b)]
        self.assertEqual(qth, ['Altdorf', 'Altdorf'])
        # counter check: a whole minute later the newer value wins as before
        self.b.db.update('MD5ABC', {'qth': 'Bergheim'}, 'W', ts=minute + 120)
        self.clock.t += 1
        self.a.hub.fetch('MD2BBB')
        (rev,) = self.a.hub.reviews()
        self.a.hub.apply(rev['id'])
        self.assertEqual(getattr(self.a.db.get_entry('MD5ABC', add_new=False), 'QTH', None), 'Bergheim')

    def test_hub_link_interface(self):
        """ tests/uds1_hub_link.py: the interface the Testwache uses """
        a, b = self.a, self.b
        self.assertEqual(a.add_partner('md3ccc', key=KEY), 'MD3CCC')
        self.put(b, 'MD5ABC', name='Erika')
        wire(a, b)
        self.assertEqual(a.fetch('MD2BBB', full=True), '')
        (rev,) = a.previews()
        self.assertEqual({it.call for it in a.preview_items(rev['id'])}, {'MD5ABC'})
        self.assertEqual(a.apply(rev['id'], [0])[0], '')
        self.assertGreater(a.cursor('MD2BBB'), 0)
        self.assertEqual(b.offer('MD1AAA'), '')
        self.assertEqual(a.previews(), [])                  # only values a has already: closes itself (B1)
        self.put(b, 'MD5ABD', name='Neu')
        self.clock.t += 60
        self.assertEqual(b.offer('MD1AAA'), '')
        self.assertEqual(len(a.previews()), 1)

class TestSyncFiles356(Base):
    """ SECURITY>KOORDINATION-356: wrong form of the key file is broken (fail closed), file modes, cursor write
        errors cost no applied data and no audit line; the cursor file kept aside when broken """

    def keyfile(self, text):
        p = self.a.partners
        p.set_key('MD2BBB', KEY)
        with open(p.path, 'w', encoding='utf-8') as f:
            f.write(text)
        return p.path

    def test_wrong_form_is_broken_fail_closed(self):
        import json
        good = {'cap': 'W', 'enabled': True, 'key_expected': True, 'key': KEY}
        cases = {'list': [], 'null': None, 'partners list': {'v': 1, 'partners': []},
                 'bad call': {'partners': {'KEIN CALL': good}},
                 'missing field': {'partners': {'MD2BBB': {'cap': 'W', 'enabled': True, 'key': KEY}}},
                 'enabled text': {'partners': {'MD2BBB': dict(good, enabled='yes')}},
                 'key number': {'partners': {'MD2BBB': dict(good, key=5)}},
                 'bad cap': {'partners': {'MD2BBB': dict(good, cap='M')}},
                 'too many': {'partners': {f'MD{i % 9 + 1}{chr(65 + i // 26 % 26)}{chr(65 + i % 26)}X': good
                                           for i in range(keys.PARTNERS_MAX + 1)}}}
        for why, raw in cases.items():
            with self.subTest(why):
                path = self.keyfile(json.dumps(raw))
                for name in os.listdir(os.path.dirname(path)):
                    if '.broken-' in name:
                        os.remove(os.path.join(os.path.dirname(path), name))
                with self.assertLogs('PoPT', 'WARNING'):
                    again = keys.SyncPartners(path)
                self.assertTrue(again.load_failed)
                self.assertFalse(os.path.exists(path))                       # aside, nothing made anew
                aside = [n for n in os.listdir(os.path.dirname(path)) if '.broken-' in n]
                self.assertEqual(len(aside), 1)
                with open(os.path.join(os.path.dirname(path), aside[0]), encoding='utf-8') as f:
                    self.assertEqual(json.load(f), raw)                     # kept as it was
                again.set_partner('MD2BBB')
                self.assertFalse(again.accepts('MD2BBB'))                     # no unsigned exchange
        sound = self.keyfile(json.dumps({'v': 1, 'partners': {'MD2BBB': good}}))      # Gegenprobe
        ok = keys.SyncPartners(sound)
        self.assertFalse(ok.load_failed)
        self.assertTrue(ok.get('MD2BBB')['key_set'])

    def test_files_written_by_r64_r65_load_clean(self):
        """ SECURITY>USERDB-35 KANN: what keys.SyncPartners wrote since R64 (and the literal form of the spec)
            loads with the strict check """
        p = self.a.partners
        p.set_partner('MD3CCC', cap='C', enabled=False)
        p.set_key('MD2BBB', KEY)
        p.set_partner('MD4DDD')
        p.set_key('MD4DDD', KEY)
        p.clear_key('MD4DDD')
        again = keys.SyncPartners(p.path)
        self.assertFalse(again.load_failed)
        self.assertEqual(again.list(), p.list())
        literal = ('{"partners": {"MD2BBB": {"cap": "W", "enabled": true, "key": "%s", "key_expected": true}, '
                   '"MD3CCC": {"cap": "C", "enabled": false, "key": "", "key_expected": false}}, "v": 1}' % KEY)
        with open(p.path, 'w', encoding='utf-8') as f:
            f.write(literal)
        lit = keys.SyncPartners(p.path)
        self.assertFalse(lit.load_failed)
        self.assertEqual([x['call'] for x in lit.list()], ['MD2BBB', 'MD3CCC'])

    @unittest.skipUnless(os.name == 'posix', 'file modes')
    def test_key_file_mode_set_on_load(self):
        path = self.a.partners.path
        self.a.partners.set_key('MD2BBB', KEY)
        os.chmod(path, 0o644)
        with self.assertLogs('PoPT', 'WARNING') as log:
            keys.SyncPartners(path)
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        self.assertNotIn(KEY, repr(log.output))
        with open(path, 'w', encoding='utf-8') as f:
            f.write('[]')
        os.chmod(path, 0o644)
        with self.assertLogs('PoPT', 'WARNING'):
            keys.SyncPartners(path)
        (aside,) = [n for n in os.listdir(os.path.dirname(path)) if '.broken-' in n]
        self.assertEqual(os.stat(os.path.join(os.path.dirname(path), aside)).st_mode & 0o777, 0o600)
        from unittest import mock
        self.a.partners.set_partner('MD2BBB')
        os.chmod(path, 0o644)
        with mock.patch('UserDB.sync.keys.os.chmod', side_effect=OSError('ro')):
            with self.assertLogs('PoPT', 'WARNING') as log:
                keys.SyncPartners(path)
        self.assertIn('check it by hand', ' '.join(log.output))

    def test_cursor_write_error_keeps_audit_and_data(self):
        from unittest import mock
        self.put(self.b, 'MD5ABC', name='Erika')
        wire(self.a, self.b)
        self.a.fetch('MD2BBB', full=True)
        (rev,) = self.a.previews()
        with mock.patch('UserDB.sync.state.write_file_atomic', side_effect=OSError('full')), \
                self.assertLogs('PoPT', 'ERROR'):
            err, changed = self.a.hub.apply(rev['id'])
        self.assertEqual((err, changed), (session.E_CURSOR_UNSAVED, 1))
        self.assertEqual(self.name(self.a, 'MD5ABC'), 'Erika')
        self.assertEqual([k.get('n') for a, k in self.a.audit if a == ('userdb', 'sync_apply')], [1])
        self.put(self.a, 'MD6XYZ', name='Neu')
        self.clock.t += 60
        with mock.patch('UserDB.sync.state.write_file_atomic', side_effect=OSError('full')), \
                self.assertLogs('PoPT', 'ERROR'):
            self.assertEqual(self.a.hub.offer('MD2BBB'), session.E_OFFER_UNSAVED)   # sent: a warning (R65 hunt H2)
        self.assertTrue([1 for a, _k in self.a.audit if a == ('userdb', 'sync_offer')])

    def test_broken_cursor_file_kept_aside(self):
        path = self.a.state.path
        with open(path, 'w', encoding='utf-8') as f:
            f.write('[1, 2]')
        with self.assertLogs('PoPT', 'WARNING'):
            st = state.SyncState(path)
        self.assertEqual(st.cursor('MD2BBB'), 0)
        aside = [n for n in os.listdir(os.path.dirname(path)) if os.path.basename(path) + '.broken-' in n]
        self.assertEqual(len(aside), 1)


class TestNachtest123(Base):
    """ TESTBBS>KOORDINATION-123 (TEST02/03, 25.12.): N1 the reason of a NAK arrives, B1 failed full fetches do not
        count for the brake and the window learns when the next one goes, B2 an old error goes after a success """
    KEY2 = 'beef' * 16

    def keys_both(self):
        self.a.partners.set_key('MD2BBB', KEY)
        self.b.partners.set_key('MD1AAA', KEY)

    def err(self, st=None, call='MD2BBB'):
        return (st or self.a).hub.link_state(call)['error']

    def test_n1_rate_nak_signed_arrives(self):
        self.keys_both()
        wire(self.a, self.b)
        self.assertEqual(self.a.fetch('MD2BBB', full=True), '')
        self.a.hub._links['MD2BBB'].last_full = -1e18       # our own brake aside: B's brake answers
        self.clock.t += 60
        self.assertEqual(self.a.fetch('MD2BBB', full=True), '')
        self.assertEqual(self.err(), 'nak:rate')             # was 'signature' (NAK unsigned), reason 'size'
        naks = [k for a, k in self.a.audit if a == ('userdb', 'sync_nak')]
        self.assertEqual((naks[-1]['why'], naks[-1]['signed']), ('rate', True))

    def test_n1_not_partner_nak_unsigned_arrives(self):
        self.a.partners.set_key('MD2BBB', KEY)
        self.b.partners.remove('MD1AAA')                      # B does not know A: it has no key to sign with
        wire(self.a, self.b)
        self.a.fetch('MD2BBB')
        self.assertEqual(self.err(), 'nak:not-partner:unsigned')
        self.assertEqual(self.a.hub.link_state('MD2BBB')['state'], session.IDLE)
        for _ in range(9):                                      # 10 unsigned NAKs: one audit line (USERDB-37)
            self.clock.t += 1
            self.a.fetch('MD2BBB')
        self.assertEqual(len([k for a, k in self.a.audit if a == ('userdb', 'sync_nak') and not k['signed']]), 1)

    def test_n1_unsigned_only_a_known_nak_no_oracle(self):
        self.a.partners.set_key('MD2BBB', KEY)
        wire(self.a, self.b)
        nak = uds1.encode('NAK', 'MD2BBB', int(self.clock()), {'why': 'not-partner'})
        self.a.hub.on_payload('MD2BBB', nak, True)
        self.assertEqual(self.err(), 'signature')                # no fetch running: not taken (USERDB-37)
        for why in ('whatever', 'signature', 'rate', 'size', 'replay'):
            with self.subTest(why=why):
                data = uds1.encode('NAK', 'MD2BBB', int(self.clock()), {'why': why})
                self.a.hub.on_payload('MD2BBB', data, True)
                self.assertEqual(self.err(), 'signature')        # refused as before
        unsigned_data = uds1.encode('DATA', 'MD2BBB', int(self.clock()), {'r': '1'}, [])
        self.a.hub.on_payload('MD2BBB', unsigned_data, True)
        self.assertEqual(self.err(), 'signature')               # never data without a signature
        self.b.partners.set_key('MD1AAA', self.KEY2)             # wrong key at B: silent, no NAK (5.3)
        self.b.out.clear()
        self.a.fetch('MD2BBB', full=True)
        self.assertFalse([d for d in self.b.out if d.startswith(b'UDS1 NAK')])

    def test_b1_failed_full_fetch_does_not_count(self):
        self.b.partners.remove('MD1AAA')
        wire(self.a, self.b)
        self.assertEqual(self.a.fetch('MD2BBB', full=True), '')     # NAK not-partner
        self.assertEqual(self.a.fetch('MD2BBB', full=True), '')     # not braked
        wire(self.a, self.b, drop=lambda src, i, d: True)
        self.assertEqual(self.a.fetch('MD2BBB', full=True), '')
        self.clock.t += session.TIMEOUT_S + 1
        self.assertEqual(self.err(), 'timeout')
        self.assertEqual(self.a.fetch('MD2BBB', full=True), '')     # a timeout does not count either

    def test_b1_next_full_after_success_b2_error_gone(self):
        self.b.partners.remove('MD1AAA')
        wire(self.a, self.b)
        self.a.fetch('MD2BBB')
        self.assertEqual(self.err(), 'nak:not-partner')                # no key at A: a plain NAK, not 'unsigned'
        self.b.partners.set_partner('MD1AAA')
        self.put(self.b, 'MD5ABC', name='Erika')
        self.assertEqual(self.a.fetch('MD2BBB', full=True), '')
        self.assertEqual(self.err(), '')                          # B2: gone after a fetch that went through
        state = self.a.hub.link_state('MD2BBB')
        self.assertEqual(state['next_full'], int(self.clock() + session.FULL_EVERY_S))
        self.assertEqual(self.a.fetch('MD2BBB', full=True), session.E_RATE)
        self.clock.t += session.FULL_EVERY_S + 1
        self.assertEqual(self.a.hub.link_state('MD2BBB')['next_full'], 0)

    def test_b1_served_full_not_delivered_does_not_count(self):
        wire(self.a, self.b, drop=lambda src, i, d: src is self.b)
        self.b.hub.set_link('MD1AAA', lambda d: False, 'MD2BBB')    # B cannot send
        self.a.fetch('MD2BBB', full=True)
        self.assertEqual(self.b.hub._links['MD1AAA'].last_served_full, -1e18)


class TestHunt65(Base):
    """ R65 hunt (KOORDINATION 26.12.): the full brake after a restart (F2), an offer mark not saved (H2) """

    def test_f2_full_brake_outlives_a_restart(self):
        self.put(self.b, 'MD5ABC', name='Erika')
        wire(self.a, self.b)
        self.a.fetch('MD2BBB', full=True)
        (rev,) = self.a.previews()
        self.a.apply(rev['id'])
        self.clock.t += 60
        a2 = Station(self.tmp_data_dir if hasattr(self, 'tmp_data_dir') else os.getcwd(), 'a', 'MD1AAA', self.clock,
                     db=self.a.db)                         # restart: a new hub on the same files
        wire(a2, self.b)
        self.assertEqual(a2.hub.link_state('MD2BBB')['next_full'], int(self.clock()) - 60 + session.FULL_EVERY_S)
        self.b.out.clear()
        self.assertEqual(a2.fetch('MD2BBB', full=True), session.E_RATE)
        self.assertEqual(self.b.out, [])                    # no REQ went out, no NAK rate came back
        self.assertEqual(a2.fetch('MD2BBB'), '')            # a delta still goes

    def test_f2_removed_partner_brake_gone_after_restart(self):
        self.put(self.b, 'MD5ABC', name='Erika')
        wire(self.a, self.b)
        self.a.fetch('MD2BBB', full=True)
        (rev,) = self.a.previews()
        self.a.apply(rev['id'])
        self.a.hub.forget_partner('MD2BBB')                 # what partner_remove does in the hub
        a2 = Station(self.tmp_data_dir if hasattr(self, 'tmp_data_dir') else os.getcwd(), 'a', 'MD1AAA', self.clock,
                     db=self.a.db)
        wire(a2, self.b)
        self.assertEqual(a2.hub.link_state('MD2BBB')['next_full'], 0)

    def test_f2_brake_in_the_future_is_none(self):
        """ SECURITY>USERDB-38 KANN 1: the clock set back (NTP jump, a Pi without RTC) - a stored full brake one day
            ahead holds nothing back """
        self.a.state.set_cursor('MD2BBB', 1, full=True, now=int(self.clock()) + 86400)
        a2 = Station(self.tmp_data_dir if hasattr(self, 'tmp_data_dir') else os.getcwd(), 'a', 'MD1AAA', self.clock,
                     db=self.a.db)
        wire(a2, self.b)
        self.assertEqual(a2.hub.link_state('MD2BBB')['next_full'], 0)
        self.assertEqual(a2.fetch('MD2BBB', full=True), '')

    def test_h2_offer_mark_unsaved_is_said(self):
        self.put(self.a, 'MD6XYZ', name='Otto')
        wire(self.a, self.b)
        with mock.patch('UserDB.sync.state.write_file_atomic', side_effect=OSError(28, 'full')), \
                self.assertLogs('PoPT', 'ERROR'):
            self.assertEqual(self.a.offer('MD2BBB'), session.E_OFFER_UNSAVED)
        self.assertEqual(len(self.b.previews()), 1)         # it went out
        self.assertEqual(state.SyncState(self.a.state.path).offered('MD2BBB'), 0)   # not on disk: sent again


class TestH1DelivererBrake(Base):
    """ R66 H1: the deliverer's full brake outlives its restart; NAK rate says when (w=seconds) """

    def tmp(self):
        return self.tmp_data_dir if hasattr(self, 'tmp_data_dir') else os.getcwd()

    def test_lost_answer_brake_outlives_b_restart_and_says_when(self):
        self.a.partners.set_key('MD2BBB', KEY)
        self.b.partners.set_key('MD1AAA', KEY)
        self.put(self.b, 'MD5ABC', name='Erika')
        wire(self.a, self.b, drop=lambda src, i, d: src is self.b)      # the answer lost on the radio path
        self.assertEqual(self.a.fetch('MD2BBB', full=True), '')
        self.clock.t += session.TIMEOUT_S + 1
        self.a.hub.tick()                                  # a: timeout, its own brake back (B1)
        self.assertEqual(self.a.hub.link_state('MD2BBB')['next_full'], 0)
        b2 = Station(self.tmp(), 'b', 'MD2BBB', self.clock, db=self.b.db)  # b restarts
        b2.partners.set_key('MD1AAA', KEY)
        wire(self.a, b2)
        self.assertEqual(self.a.fetch('MD2BBB', full=True), '')
        self.assertIn(b' why=rate', b2.out[-1])
        self.assertIn(b' w=', b2.out[-1])
        st = self.a.hub.link_state('MD2BBB')
        self.assertEqual(st['error'], 'nak:rate')
        lost_at = int(self.clock()) - session.TIMEOUT_S - 1
        self.assertEqual(st['next_full'], 0)                       # our own brake: free (B1)
        self.assertAlmostEqual(st['peer_full'], lost_at + session.SERVE_FULL_EVERY_S, delta=2)
        b2.out.clear()
        self.assertEqual(self.a.fetch('MD2BBB', full=True), session.E_RATE)   # no needless REQ
        self.assertEqual(b2.out, [])

    def test_served_brake_in_the_future_is_none(self):
        """ SECURITY>USERDB-38 KANN 1: served_full one day ahead (clock set back) - b serves, no NAK rate """
        self.put(self.b, 'MD5ABC', name='Erika')
        self.b.state.set_served_full('MD1AAA', int(self.clock()) + 86400)
        b2 = Station(self.tmp(), 'b', 'MD2BBB', self.clock, db=self.b.db)
        wire(self.a, b2)
        self.assertEqual(self.a.fetch('MD2BBB', full=True), '')
        self.assertEqual(len(self.a.previews()), 1)
        self.assertNotIn(b' why=rate', b''.join(b2.out))

    def test_unsigned_or_wild_n_ignored(self):
        self.a.partners.set_key('MD2BBB', KEY)
        wire(self.a, self.b)
        link = self.a.hub._link('MD2BBB')
        for n in ('0', '3601', '99999999', 'x'):
            with self.subTest(n=n):
                msg = uds1.Message('NAK', 'MD2BBB', int(self.clock()), {'why': 'rate', 'w': n}, [])
                self.a.hub._on_nak('MD2BBB', link, msg, signed=True)
                self.assertEqual(self.a.hub.link_state('MD2BBB')['peer_full'], 0)
        msg = uds1.Message('NAK', 'MD2BBB', int(self.clock()), {'why': 'rate', 'w': '600'}, [])
        self.a.hub._on_nak('MD2BBB', link, msg, signed=False)
        self.assertEqual(self.a.hub.link_state('MD2BBB')['peer_full'], 0)
        self.a.hub._on_nak('MD2BBB', link, msg, signed=True)
        self.assertEqual(self.a.hub.link_state('MD2BBB')['peer_full'], int(self.clock()) + 600)


class TestClockJumpF7(Base):
    """ F7 (KOORDINATION 26.12.): the clock set back while a fetch waits - the fetch still times out after
        TIMEOUT_S of real waiting, not only once the clock has caught up (a day later) """

    def test_fetch_waiting_times_out_after_clock_set_back(self):
        wire(self.a, self.b, drop=lambda src, i, d: src is self.b)      # no answer comes
        self.assertEqual(self.a.fetch('MD2BBB'), '')
        self.clock.t -= 86400                                           # NTP jump / a Pi without RTC
        self.a.hub.tick()
        self.assertEqual(self.a.hub.link_state('MD2BBB')['state'], session.IDLE)
        self.assertEqual(self.a.hub.link_state('MD2BBB')['error'], 'timeout')
        self.assertEqual(self.a.fetch('MD2BBB'), '')                    # not busy for a day

    def test_clock_forward_jump_times_out_as_before(self):
        wire(self.a, self.b, drop=lambda src, i, d: src is self.b)
        self.a.fetch('MD2BBB')
        self.clock.t += 10
        self.a.hub.tick()
        self.assertNotEqual(self.a.hub.link_state('MD2BBB')['state'], session.IDLE)   # still waiting
        self.clock.t += session.TIMEOUT_S
        self.a.hub.tick()
        self.assertEqual(self.a.hub.link_state('MD2BBB')['state'], session.IDLE)


class TestInterop(Base):
    """ Findings of the interop run on TEST02/03 (TESTBBS>USERDB-3, KOORDINATION 25.12.) """

    def audits(self, st, action):
        return [k for a, k in st.audit if a == ('userdb', f'sync_{action}')]

    def test_f3_own_entry_never_from_a_partner(self):
        """ MUSS: the own station's entries (own base call, any SSID) are left out of the preview, audited """
        self.a.db.update('MD1AAA', {'name': 'Anton'}, 'U', ts=int(self.clock()) - 100, create=True)
        for call, name in (('MD1AAA', 'Fremd'), ('MD1AAA-7', 'Node'), ('MD5ABC', 'Erika')):
            self.put(self.b, call, name=name, qth='Von B')
        wire(self.a, self.b)
        self.assertEqual(self.a.fetch('MD2BBB', full=True), '')
        (rev,) = self.a.previews()
        self.assertEqual({it.call for it in self.a.preview_items(rev['id'])}, {'MD5ABC'})
        self.assertEqual([k['n'] for k in self.audits(self.a, 'own_dropped')], [2])     # personal: base entry
        self.a.apply(rev['id'])
        self.assertEqual(self.name(self.a, 'MD1AAA'), 'Anton')
        # apply() refuses it too, also for items built by hand (defence in depth)
        forged = merge.Item('MD1AAA-7', 'name', 'X', int(self.clock()), 'W', 'MD2BBB', 1, '', '', merge.NEW, True)
        self.assertEqual(merge.apply(self.a.db, [forged], own_calls=['MD1AAA']), 0)

    def test_b2_same_value_is_no_action(self):
        self.a.db.update('MD5ABC', {'name': 'Erika'}, 'I', ts=int(self.clock()) - 100, create=True)
        msg = uds1.Message('DATA', 'MD2BBB', int(self.clock()), {'r': '1'},
                           [uds1.Record('MD5ABC', (uds1.Field('name', 'Erika', int(self.clock()), 'W', 0, ''),))])
        (item,) = merge.preview(self.a.db, msg, own_calls=['MD1AAA'])
        self.assertEqual(item.action, merge.SAME)             # a better source alone is no change

    def test_b1_empty_fetch_closes_and_moves_cursor(self):
        self.put(self.b, 'MD5ABC', name='Erika')
        wire(self.a, self.b)
        self.a.fetch('MD2BBB', full=True)
        (rev,) = self.a.previews()
        self.a.apply(rev['id'])
        cur = self.a.cursor('MD2BBB')
        self.put(self.a, 'MD6XYZ', name='Von A')              # b takes a value of a: its rev goes up, but the
        self.a.offer('MD2BBB')                                # only change is a's own (no echo back, B3)
        self.b.apply(self.b.previews()[0]['id'])
        self.clock.t += 60
        self.a.fetch('MD2BBB')
        self.assertEqual(self.a.previews(), [])
        self.assertGreater(self.a.cursor('MD2BBB'), cur)

    def test_b3_offer_delta_per_partner_kept_no_echo(self):
        self.put(self.b, 'MD5ABC', name='Erika')
        wire(self.a, self.b)
        self.a.fetch('MD2BBB', full=True)
        self.a.apply(self.a.previews()[0]['id'])              # a has b's data now (origin MD2BBB)
        self.put(self.a, 'MD6XYZ', name='Neu')
        self.a.out.clear()
        self.assertEqual(self.a.offer('MD2BBB'), '')
        sent = [uds1.decode(d) for d in self.a.out if d.startswith(b'UDS1 DATA')]
        self.assertEqual({r.call for m in sent for r in m.records}, {'MD6XYZ'})     # no echo of MD5ABC
        (rev,) = self.b.previews()
        self.b.hub.discard(rev['id'])
        # a new hub (restart) over the same cursor file: nothing new to offer
        from UserDB.sync import state
        self.a.hub.state = state.SyncState(self.a.state.path)
        self.clock.t += 60
        self.a.out.clear()
        self.a.offer('MD2BBB')
        sent = [uds1.decode(d) for d in self.a.out if d.startswith(b'UDS1 DATA')]
        self.assertEqual([r for m in sent for r in m.records], [])
        self.assertEqual(self.b.previews(), [])

    def test_e1_wrong_key_silent_but_shown_on_both_sides(self):
        """ E2: no NAK on the line (no oracle); b shows it (link error, audit), a gets 'timeout' after 120 s """
        self.a.partners.set_key('MD2BBB', KEY)
        self.b.partners.set_key('MD1AAA', 'f' * 64)
        wire(self.a, self.b)
        self.b.out.clear()
        self.a.fetch('MD2BBB')
        self.assertFalse([d for d in self.b.out if d.startswith(b'UDS1 NAK')])
        self.assertEqual(self.b.hub.link_state('MD1AAA')['error'], 'signature')
        self.assertEqual([k['why'] for k in self.rejects(self.b)], ['signature'])
        self.clock.t += session.TIMEOUT_S + 1
        self.assertEqual(self.a.hub.link_state('MD2BBB')['error'], 'timeout')
        from gui.UserDB.userdb_sync_model import SyncModel
        from fnc.str_fnc import get_strTab
        model = SyncModel(None, 'MD2BBB', lambda k: get_strTab(k, 0))
        model.link = {'partner': 'MD2BBB', 'enabled': True, 'error': 'timeout'}
        self.assertIn(get_strTab('sync_win_err_timeout', 0), model.header())
        model.link['error'] = 'signature'
        self.assertIn(get_strTab('sync_win_err_signature', 0), model.header())

    def rejects(self, st):
        return [k for a, k in st.audit if a == ('userdb', 'sync_reject')]

    # -- SECURITY>USERDB-32 MUSS 1: every own call (central list), fail closed
    def own_source(self, calls=('MD1AAA', 'MD1BBS', 'TSTNOD-3'), errors=(), stations=('MD1AAA',), boom=None):
        """ hub._own_calls with a security guard of these own calls (BBS call, node alias: no station) """
        from contextlib import ExitStack
        from types import SimpleNamespace
        from unittest import mock
        guard = SimpleNamespace(own_calls_now=lambda: list(calls), _area_errors=list(errors))
        if boom is not None:
            guard.own_calls_now = mock.Mock(side_effect=boom)
        stack = ExitStack()
        stack.enter_context(mock.patch('core.security.get_security', return_value=SimpleNamespace(own_calls=guard)))
        stack.enter_context(mock.patch('cfg.popt_config.POPT_CFG.get_stat_CFG_keys', return_value=list(stations)))
        stack.enter_context(mock.patch('core.routing.config.get_own_calls', return_value=[]))
        self.addCleanup(stack.close)
        from UserDB.sync import hub as hub_mod
        return hub_mod._own_calls

    def test_own_calls_central_list_first_station_first(self):
        from UserDB.sync import hub as hub_mod
        self.own_source()
        self.assertEqual(hub_mod._own_calls(), ['MD1AAA', 'MD1BBS', 'TSTNOD-3'])

    def test_own_calls_fail_closed(self):
        """ an area that could not be read, no own call at all, a failing source: OwnCallsUnknown, never [] """
        for kw in ({'errors': ['bbs']}, {'calls': (), 'stations': ()}, {'boom': RuntimeError('x')}):
            with self.subTest(**{k: str(v) for k, v in kw.items()}):
                src = self.own_source(**kw)
                with self.assertRaises(session.OwnCallsUnknown):
                    src()
                self.doCleanups()               # the patches of this case go before the next one
        from types import SimpleNamespace
        from unittest import mock
        from core.security.own_calls import NullOwnCalls
        from UserDB.sync import hub as hub_mod
        with mock.patch('core.security.get_security', return_value=SimpleNamespace(own_calls=NullOwnCalls())):
            with self.assertRaises(session.OwnCallsUnknown):      # null security API: no guard, fail closed
                hub_mod._own_calls()

    def test_bbs_call_and_node_alias_left_out_foreign_taken(self):
        self.a.hub._own_calls = self.own_source()
        for call in ('MD1BBS', 'TSTNOD', 'MD5ABC'):
            self.put(self.b, call, name='Von B')
        wire(self.a, self.b)
        self.a.fetch('MD2BBB', full=True)
        (rev,) = self.a.previews()
        self.assertEqual({it.call for it in self.a.preview_items(rev['id'])}, {'MD5ABC'})
        self.assertEqual(self.a.apply(rev['id'])[0], '')
        self.assertEqual(self.name(self.a, 'MD5ABC'), 'Von B')          # Gegenprobe: a foreign call is taken

    def test_node_alias_and_local_entries_left_out(self):
        """ Nachtest 123 N2 (Security 002f9af77): the node alias and the local entries (call and alias) of the
            routing config are own calls too - a partner's record on them never reaches the preview """
        from types import SimpleNamespace
        from unittest import mock
        from core.security.own_calls import OwnCallGuard, popt_providers
        cfg = SimpleNamespace(get_stat_CFG_keys=lambda: ['MD1AAA'], get_BBS_cfg=lambda: {}, get_pipe_CFG=lambda: {},
                              get_routing_cfg=lambda: {'node_call': 'MD1AAA', 'alias': 'TSTND',
                                                       'local': [{'call': 'MD1APP-5', 'alias': 'TSTAP'}]})
        guard = OwnCallGuard(self.clock)
        for area, fnc in popt_providers(cfg).items():
            guard.register(area, fnc)
        if not {'TSTND', 'TSTAP'} <= set(guard.own_calls_now()):
            self.skipTest('the central list without the node alias (before 002f9af77)')
        stack = ExitStack()
        stack.enter_context(mock.patch('core.security.get_security', return_value=SimpleNamespace(own_calls=guard)))
        stack.enter_context(mock.patch('cfg.popt_config.POPT_CFG.get_stat_CFG_keys', return_value=['MD1AAA']))
        stack.enter_context(mock.patch('core.routing.config.get_own_calls', return_value=[]))
        self.addCleanup(stack.close)
        from UserDB.sync import hub as hub_mod
        self.a.hub._own_calls = hub_mod._own_calls
        for call in ('TSTND', 'TSTAP', 'MD1APP', 'MD5ABC'):
            self.put(self.b, call, name='Von B')
        wire(self.a, self.b)
        self.a.fetch('MD2BBB', full=True)
        (rev,) = self.a.previews()
        self.assertEqual({it.call for it in self.a.preview_items(rev['id'])}, {'MD5ABC'})   # foreign one stays

    def test_own_calls_unknown_no_preview_no_apply(self):
        self.put(self.b, 'MD5ABC', name='Erika')
        wire(self.a, self.b)
        self.a.fetch('MD2BBB', full=True)
        (rev,) = self.a.previews()
        good = self.a.hub._own_calls
        self.a.hub._own_calls = self.own_source(errors=['node'])
        with self.assertLogs('PoPT', 'ERROR'):
            self.assertEqual(self.a.apply(rev['id']), (session.E_OWN_UNKNOWN, 0))
        self.assertIsNone(self.name(self.a, 'MD5ABC'))
        self.assertEqual(len(self.a.previews()), 1)                     # kept: applied once they are known
        self.a.hub.discard(rev['id'])
        self.clock.t += 3600
        with self.assertLogs('PoPT', 'ERROR'):
            self.a.fetch('MD2BBB', full=True)
        self.assertEqual(self.a.previews(), [])
        self.assertEqual(self.a.hub.link_state('MD2BBB')['error'], 'own_unknown')
        self.assertTrue(self.audits(self.a, 'own_unknown'))
        self.a.hub._own_calls = good
        self.clock.t += 3600
        self.a.fetch('MD2BBB', full=True)
        self.assertEqual(len(self.a.previews()), 1)

    def test_own_dropped_notice_once_per_partner_and_day(self):
        from types import SimpleNamespace
        from unittest import mock
        sec = SimpleNamespace(notice=mock.Mock(return_value=1))
        self.put(self.b, 'MD1AAA', name='Fremd')
        self.put(self.b, 'MD5ABC', name='Erika')
        wire(self.a, self.b)
        with mock.patch('core.security.get_security', return_value=sec):
            self.a.fetch('MD2BBB', full=True)
            self.clock.t += 3600
            self.a.fetch('MD2BBB', full=True)
        keys = {c.kwargs['key'] for c in sec.notice.call_args_list}
        self.assertEqual(len(keys), 1)                                  # same partner, same day: one notice
        self.assertEqual(sec.notice.call_args.kwargs['args'], {'call': 'MD2BBB', 'n': 1})

    def test_offer_full_from_the_start(self):
        self.put(self.a, 'MD6XYZ', name='Neu')
        wire(self.a, self.b)
        self.a.offer('MD2BBB')
        self.b.hub.discard(self.b.previews()[0]['id'])
        self.clock.t += 60
        self.a.out.clear()
        self.a.offer('MD2BBB')
        self.assertEqual([r for d in self.a.out if d.startswith(b'UDS1 DATA') for r in uds1.decode(d).records], [])
        self.clock.t += 60
        self.a.out.clear()
        self.assertEqual(self.a.hub.offer('MD2BBB', full=True), '')
        self.assertEqual({r.call for d in self.a.out if d.startswith(b'UDS1 DATA') for r in uds1.decode(d).records},
                         {'MD6XYZ'})

    def test_opt29_info_line_once_per_link(self):
        with self.assertLogs('PoPT', 'INFO') as cm:
            for _ in range(3):
                self.a.hub.set_link('MD2BBB', lambda d: True, 'MD1AAA')
            self.a.hub.link_down('MD2BBB')
            self.a.hub.set_link('MD2BBB', lambda d: True, 'MD1AAA')
        lines = [r for r in cm.output if 'OPT 29 user DB sync with MD2BBB: on' in r]
        self.assertEqual(len(lines), 2)                         # once per link, again after it went down


class _nothing:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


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
        self.assertEqual(self.f.set_private(self.b.db, 'md6pri-3', True), '')
        self.assertEqual(self.f.set_private(self.b.db, 'MD9ZZZ', True), 'none')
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

    def test_private_saved_at_once(self):
        """ SECURITY-334 SOLL 2: UDB PRIVAT ON is written at once; a failed save is reported, not hidden """
        from unittest import mock
        self.b.db.update('MD6PRI', {'name': 'Privat'}, 'U', ts=int(self.clock()) - 100, create=True)
        with mock.patch.object(self.b.db, 'save_data', return_value=True) as save:
            self.assertEqual(self.f.set_private(self.b.db, 'MD6PRI', True), '')
        self.assertEqual(save.call_count, 1)
        for failing in (mock.Mock(return_value=False), mock.Mock(side_effect=OSError('full'))):
            with mock.patch.object(self.b.db, 'save_data', failing), self.assertLogs('PoPT', 'ERROR') \
                    if isinstance(failing.side_effect, OSError) else _nothing():
                self.assertEqual(self.f.set_private(self.b.db, 'MD6PRI', True), 'save')
        with mock.patch.object(self.b.db, 'save_data') as save:              # OFF: no rush
            self.assertEqual(self.f.set_private(self.b.db, 'MD6PRI', False), '')
        save.assert_not_called()
        # the real save: the file holds the objection
        self.assertEqual(self.f.set_private(self.b.db, 'MD6PRI', True), '')
        import json
        with open(os.path.join('data', 'UserDB.json'), encoding='utf-8') as fh:
            self.assertIs(json.load(fh)['MD6PRI'].get('udb_private'), True)

    def test_gate_frees_a_fetch_that_never_ended(self):
        """ FILETRANSFER>KOORDINATION-131: end_connection can drop a transfer without end() """
        g = self.f.FetchGate()
        t = 1798000000
        self.assertEqual(g.begin('MD5ABC', t), '')
        self.assertEqual(g.begin('MD6ABC', t), '')
        self.assertEqual(g.begin('MD7ABC', t + self.f.RUN_MAX_S - 1), self.f.E_BUSY)
        self.assertEqual(g.begin('MD7ABC', t + self.f.RUN_MAX_S), '')        # both slots free again
        self.assertEqual(g.begin('MD5ABC', t + self.f.RUN_MAX_S), self.f.E_DAY)    # the day still counts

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
