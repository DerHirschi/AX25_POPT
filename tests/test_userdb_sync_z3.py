"""UDS1 z=3 (R67, KOORDINATION>USERDB-82, spec userdb_sync.md 2.4 and 7): dictionary 3, sent only towards a
partner that knows it (PRP handshake), received always; a NAK dictionary turns it off until the link goes down.
Invented calls and values.
"""
import hashlib
import os
import unittest
from contextlib import contextmanager
from unittest import mock

from cfg_tmpdir import TmpDataDirMixin
import UserDB.UserDBmain, userdb_boot  # noqa: F401
from UserDB.sync import uds1

from uds1_hub_link import Clock, Station, wire  # noqa: E402

T = 1798000000
KEY = bytes(range(32))
HEXKEY = KEY.hex()
NAMES = ('Andreas', 'Sabine', 'Wolfgang', 'Petra', 'Stefan', 'Karin', 'Thomas', 'Monika')
TOWNS = ('Neuhausen', 'Oberdorf', 'Bad Steinfeld', 'Lindenberg', 'Kirchheim', 'Waldkirchen')


def records(n):
    return [uds1.Record('MD%d%s' % (i % 10, 'ABCDEFGHIJ'[i % 10] + 'KLMNOPQRST'[i // 10 % 10] + 'X'),
                        (uds1.Field('name', NAMES[i % len(NAMES)], T - 600 * i, 'U'),
                         uds1.Field('qth', TOWNS[i * 7 % len(TOWNS)], T - 600 * i, 'U')))
            for i in range(n)]


@contextmanager
def old_decoder():
    """ the decoder of R65/R66: z=1 and z=2 only """
    with mock.patch.dict(uds1.ZMETHODS, clear=True, values={'1': uds1.DICTS[1], '2': b''}):
        yield


class Codec(unittest.TestCase):
    def test_not_sent_without_z3(self):
        for n in (1, 10, 50):
            msg = uds1.encode('DATA', 'MD2BBB', T, {'r': '9'}, records(n))
            self.assertNotIn(b' z=3', msg.split(b'\n', 1)[0])
            with old_decoder():
                self.assertEqual(len(uds1.decode(msg).records), n)        # an old partner reads all of it

    def test_z3_smaller_and_read_back(self):
        plain = uds1.encode('DATA', 'MD2BBB', T, {'r': '9'}, records(50), key=KEY)
        z3 = uds1.encode('DATA', 'MD2BBB', T, {'r': '9'}, records(50), key=KEY, z3=True)
        self.assertIn(b' z=3', z3.split(b'\n', 1)[0])
        self.assertLess(len(z3), len(plain))
        self.assertEqual(uds1.decode(z3, KEY).records, uds1.decode(plain, KEY).records)

    def test_z3_signed_only(self):
        """ V1: without a key the encoder never takes z=3; an unsigned z=3 is refused """
        self.assertNotIn(b' z=3', uds1.encode('DATA', 'MD2BBB', T, {'r': '9'}, records(50), z3=True)[:80])
        z3 = uds1.encode('DATA', 'MD2BBB', T, {'r': '9'}, records(50), key=KEY, z3=True)
        head, body = z3.split(b'\n', 1)
        unsigned = head[:head.rfind(b' s=')] + b'\n' + body
        for data, key in ((unsigned, None), (z3, None), (unsigned, KEY)):
            with self.assertRaises(uds1.UDSError) as cm:
                uds1.decode(data, key)
            self.assertEqual(cm.exception.reason, 'signature')

    def test_other_dictionary_refused_before_inflate(self):
        """ V2': the hash of dictionary 3 is in the HMAC - another dictionary 3 fails the signature, nothing is
            inflated """
        z3 = uds1.encode('DATA', 'MD2BBB', T, {'r': '9'}, records(50), key=KEY, z3=True)
        with mock.patch.object(uds1, 'Z3_SIGN_EXTRA', bytes(32)), \
                mock.patch.object(uds1, '_inflate', side_effect=AssertionError('inflated')), \
                self.assertRaises(uds1.UDSError) as cm:
            uds1.decode(z3, KEY)
        self.assertEqual(cm.exception.reason, 'dictionary')

    def test_z1_signature_does_not_pass_as_z3(self):
        """ SECURITY>USERDB-40: a z=1 message with z=3 written into its head is refused """
        z1 = uds1.encode('DATA', 'MD2BBB', T, {'r': '9'}, records(50), key=KEY)
        self.assertIn(b' z=1 ', z1.split(b'\n', 1)[0])
        with self.assertRaises(uds1.UDSError) as cm:
            uds1.decode(z1.replace(b' z=1 ', b' z=3 ', 1), KEY)
        self.assertEqual(cm.exception.reason, 'dictionary')

    def test_one_field_stays_raw(self):
        rec = [uds1.Record('MD5ABC', (uds1.Field('qth', 'Neuhausen', T, 'U'),))]
        self.assertEqual(uds1.encode('DATA', 'MD2BBB', T, {'r': '9'}, rec, key=KEY, z3=True),
                         uds1.encode('DATA', 'MD2BBB', T, {'r': '9'}, rec, key=KEY))

    def test_old_decoder_refuses_z3_with_dictionary(self):
        z3 = uds1.encode('DATA', 'MD2BBB', T, {'r': '9'}, records(50), key=KEY, z3=True)
        with old_decoder(), self.assertRaises(uds1.UDSError) as cm:
            uds1.decode(z3, KEY)
        self.assertEqual(cm.exception.reason, 'dictionary')

    def test_parts_keep_the_limit(self):
        for p in uds1.encode_parts('DATA', 'MD2BBB', T, {'r': '999'}, records(500), key=KEY, z3=True):
            self.assertLessEqual(uds1.prp_wire_len(p), uds1.MAX_PART)

    def test_dictionary_3_fixed(self):
        """ never change it (a new content needs a new id): its hash is pinned here """
        self.assertEqual(hashlib.sha256(uds1.DICTS[3]).hexdigest()[:16], DICT3_SHA)
        self.assertTrue(uds1.DICTS[3].endswith(uds1.DICTS[1]))
        self.assertEqual(hashlib.sha256(uds1.DICTS[1]).hexdigest()[:16], DICT1_SHA)     # V4: dictionary 1 too


DICT3_SHA = 'a2cdf74cbaae08d1'
DICT1_SHA = 'ecc3f5b8be365a60'


class Hub(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.clock = Clock()
        tmp = self.tmp_data_dir if hasattr(self, 'tmp_data_dir') else os.getcwd()
        self.a = Station(tmp, 'a', 'MD1AAA', self.clock)
        self.b = Station(tmp, 'b', 'MD2BBB', self.clock)
        self.a.partners.set_partner('MD2BBB')
        self.b.partners.set_partner('MD1AAA')
        self.a.partners.set_key('MD2BBB', HEXKEY)       # z=3 signed only (V1)
        self.b.partners.set_key('MD1AAA', HEXKEY)
        for i, rec in enumerate(records(40)):
            self.b.db.update(rec.call, {'name': rec.fields[0].value, 'qth': rec.fields[1].value}, 'U',
                             ts=int(self.clock()) - 100 - i, create=True)

    def data_heads(self, st):
        return [m.split(b'\n', 1)[0] for m in st.out if m.startswith(b'UDS1 DATA')]

    def test_fetch_with_z3(self):
        wire(self.a, self.b, z3=(True, True))
        self.assertEqual(self.a.fetch('MD2BBB'), '')
        self.assertTrue(any(b' z=3' in h for h in self.data_heads(self.b)))
        (rev,) = self.a.previews()
        self.assertEqual(self.a.apply(rev['id'])[0], '')
        self.assertGreater(self.a.cursor('MD2BBB'), 0)

    def test_no_z3_towards_an_old_partner(self):
        wire(self.a, self.b, z3=(True, False))
        self.a.fetch('MD2BBB')
        self.assertFalse(any(b' z=3' in h for h in self.data_heads(self.b)))
        self.assertEqual(len(self.a.previews()), 1)

    def test_nak_dictionary_turns_z3_off(self):
        """ the handshake said yes, the partner's decoder says no: one NAK, then z=1/2 until link down """
        real = self.a.hub.on_payload

        def old_a(*args, **kw):
            with old_decoder():
                return real(*args, **kw)
        self.a.hub.on_payload = old_a
        wire(self.a, self.b, z3=(False, True))
        self.a.fetch('MD2BBB')
        self.assertTrue(any(b' z=3' in h for h in self.data_heads(self.b)))
        self.assertIn(('userdb', 'sync_z3_off'), [a for a, _k in self.b.audit])
        self.clock.t += 7200
        n = len(self.b.out)
        self.a.fetch('MD2BBB')
        heads = [m.split(b'\n', 1)[0] for m in self.b.out[n:] if m.startswith(b'UDS1 DATA')]
        self.assertTrue(heads)
        self.assertFalse(any(b' z=3' in h for h in heads))
        self.assertEqual(len(self.a.previews()), 1)

    def _old_a(self):
        real = self.a.hub.on_payload

        def old_a(*args, **kw):
            with old_decoder():
                return real(*args, **kw)
        self.a.hub.on_payload = old_a

    def _rate_naks(self):
        return [m for m in self.b.out if m.startswith(b'UDS1 NAK') and b'why=rate' in m]

    def test_retry_after_dictionary_nak_not_braked(self):
        """ R67 hunt Z1 (two real PoPT over PRP): the full answer the partner could not read does not count for
            the deliverer's brake - the retry right after it (now z=1/z=2) is served, not NAK rate w=3600 """
        self._old_a()
        wire(self.a, self.b, z3=(False, True))
        self.a.fetch('MD2BBB')
        self.assertIn(('userdb', 'sync_z3_off'), [a for a, _k in self.b.audit])
        self.assertEqual(self.a.previews(), [])
        self.clock.t += 5
        n = len(self.b.out)
        self.assertEqual(self.a.fetch('MD2BBB'), '')
        heads = [m.split(b'\n', 1)[0] for m in self.b.out[n:] if m.startswith(b'UDS1 DATA')]
        self.assertTrue(heads)
        self.assertFalse(any(b' z=3' in h for h in heads))
        self.assertEqual(self._rate_naks(), [])
        self.assertEqual(len(self.a.previews()), 1)
        self.clock.t += 5                       # the retry counts: a third full fetch is braked as before
        self.a.hub._links['MD2BBB'].last_full = -1e18
        self.a.fetch('MD2BBB', full=True)
        self.assertEqual(len(self._rate_naks()), 1)

    def test_dictionary_nak_unbrakes_once_an_hour(self):
        """ Z1: a partner with the key cannot get a full answer each time it brings the link up again (z3 on
            again) and answers NAK dictionary: the brake is undone once an hour per partner """
        from UserDB.sync import session
        served = []
        for i in range(3):
            n = len(self.b.out)
            # the partner's own code: it reads the answer (no NAK of its own) and then sends NAK dictionary itself
            wire(self.a, self.b, z3=(True, True))
            self.clock.t += 5
            self.a.hub._links['MD2BBB'].last_full = -1e18
            self.a.hub._links['MD2BBB'].state = session.IDLE
            self.a.fetch('MD2BBB', full=True)
            served.append(bool([m for m in self.b.out[n:] if m.startswith(b'UDS1 DATA')]))
            nak = uds1.encode('NAK', 'MD1AAA', int(self.clock()) + i, {'why': 'dictionary'}, [], key=KEY)
            self.b.hub.on_payload('MD1AAA', nak, True)
            self.b.hub.link_down('MD1AAA')
            self.a.hub.link_down('MD2BBB')
        self.assertEqual(served, [True, True, False])       # undone once; the second NAK leaves the brake on
        self.assertEqual(len(self._rate_naks()), 1)

    def test_late_dictionary_nak_keeps_the_brake(self):
        """ Z1: only a NAK within TIMEOUT_S of the full answer undoes the brake """
        from UserDB.sync import session
        held = []
        wire(self.a, self.b, z3=(True, True), drop=lambda src, i, d: src is self.b and held.append(d) is None)
        self.a.fetch('MD2BBB')
        self.assertTrue(held)
        self.clock.t += session.TIMEOUT_S + 1
        nak = uds1.encode('NAK', 'MD1AAA', int(self.clock()), {'why': 'dictionary'}, [], key=KEY)
        self.b.hub.on_payload('MD1AAA', nak, True)
        self.assertFalse(self.b.hub._links['MD1AAA'].z3)
        self.a.hub._links['MD2BBB'].last_full = -1e18
        self.a.hub._links['MD2BBB'].state = session.IDLE
        self.a.fetch('MD2BBB', full=True)
        self.assertEqual(len(self._rate_naks()), 1)

    def _nak_after(self, wall, mono):
        """ B serves a full z=3 answer, then the wall clock moves by wall and the monotonic one by mono before
            A's signed NAK dictionary; returns how many NAK rate the retry got """
        from UserDB.sync import session
        tick = [1000.0]
        self.b.hub._mono = lambda: tick[0]
        wire(self.a, self.b, z3=(True, True), drop=lambda src, i, d: src is self.b)
        self.a.fetch('MD2BBB')
        self.clock.t += wall
        tick[0] += mono
        nak = uds1.encode('NAK', 'MD1AAA', int(self.clock()), {'why': 'dictionary'}, [], key=KEY)
        self.b.hub.on_payload('MD1AAA', nak, True)
        self.assertFalse(self.b.hub._links['MD1AAA'].z3)
        self.a.hub._links['MD2BBB'].last_full = -1e18
        self.a.hub._links['MD2BBB'].state = session.IDLE
        self.a.fetch('MD2BBB', full=True)
        return len(self._rate_naks())

    def test_window_on_the_monotonic_clock_wall_jump(self):
        """ SECURITY KANN (Z1): the TIMEOUT_S window runs on the monotonic clock - a wall clock jump forward right
            after the answer does not close it """
        from UserDB.sync import session
        self.assertEqual(self._nak_after(wall=session.TIMEOUT_S + 200, mono=5), 0)

    def test_window_on_the_monotonic_clock_no_wall_move(self):
        """ the other way round: the monotonic time past TIMEOUT_S closes it, whatever the wall clock says """
        from UserDB.sync import session
        self.assertEqual(self._nak_after(wall=5, mono=session.TIMEOUT_S + 1), 1)

    def test_no_key_no_z3(self):
        self.a.partners.clear_key('MD2BBB')
        self.b.partners.clear_key('MD1AAA')
        wire(self.a, self.b, z3=(True, True))
        self.a.fetch('MD2BBB')
        self.assertTrue(self.data_heads(self.b))
        self.assertFalse(any(b' z=3' in h for h in self.data_heads(self.b)))

    def test_forged_z3_frames_one_nak_per_window(self):
        """ B1: garbage z=3 frames give a signed NAK dictionary once a link and DICT_NAK_S, no more """
        from UserDB.sync import session
        wire(self.a, self.b, z3=(True, True))
        junk = uds1.encode('DATA', 'MD2BBB', int(self.clock()), {'r': '9'}, records(20), key=KEY, z3=True)
        head, body = junk.split(b'\n', 1)
        forged = head[:head.rfind(b' s=') + 3] + b'AAAAAAAAAAA\n' + body
        def naks():
            return [m for m in self.a.out if m.startswith(b'UDS1 NAK') and b'why=dictionary' in m]
        with self.assertLogs('PoPT', level='WARNING') as cm:
            for _ in range(5):
                self.clock.t += 10
                self.a.hub.on_payload('MD2BBB', forged, True)
        self.assertEqual(sum('z=3 refused from MD2BBB: dictionary or key mismatch' in x for x in cm.output), 1)
        self.assertEqual(len(naks()), 1)
        self.assertTrue(uds1.decode(naks()[0], KEY).signed)
        self.clock.t += session.DICT_NAK_S
        self.a.hub.on_payload('MD2BBB', forged, True)
        self.assertEqual(len(naks()), 2)

    def test_nak_throttle_monotonic(self):
        """ SECURITY>USERDB-41 KANN 2: with the real clock the NAK throttle runs on time.monotonic """
        import time
        from UserDB.sync import session
        hub = session.SyncHub(self.a.db, self.a.partners, self.a.state)
        self.assertIs(hub._mono, time.monotonic)
        self.assertIs(self.a.hub._mono, self.clock)              # a test clock drives both

    def test_z3_off_warns_once(self):
        real = self.a.hub.on_payload

        def old_a(*args, **kw):
            with old_decoder():
                return real(*args, **kw)
        self.a.hub.on_payload = old_a
        wire(self.a, self.b, z3=(False, True))
        with self.assertLogs('PoPT', level='WARNING') as cm:
            self.a.fetch('MD2BBB')
        self.assertEqual(sum('z=3 off for MD1AAA: dictionary or key mismatch' in line for line in cm.output), 1)

    def test_link_down_resets(self):
        wire(self.a, self.b, z3=(True, True))
        self.assertTrue(self.b.hub._links['MD1AAA'].z3)
        self.b.hub.link_down('MD1AAA')
        self.assertTrue(self.b.hub._links['MD1AAA'].z3 is False)

    def test_new_link_may_nak_dictionary_again(self):
        """ TESTWACHE>KOORDINATION-193 steps 1-4: the NAK throttle is per link instance. A receiver that cannot
            read z=3 says so on the new link too (within DICT_NAK_S), so the sender falls back again instead of
            sending z=3 that ends in a timeout """
        from UserDB.sync import session
        self._old_a()

        def naks():
            return [m for m in self.a.out if m.startswith(b'UDS1 NAK') and b'why=dictionary' in m]
        wire(self.a, self.b, z3=(False, True))
        self.a.fetch('MD2BBB')                                  # 1. NAK dictionary, the sender turns z=3 off
        self.assertEqual(len(naks()), 1)
        self.assertFalse(self.b.hub._links['MD1AAA'].z3)
        self.a.hub.link_down('MD2BBB')                          # 2. the link goes and comes back within 600 s
        self.b.hub.link_down('MD1AAA')
        self.clock.t += 60
        wire(self.a, self.b, z3=(False, True))
        self.assertTrue(self.b.hub._links['MD1AAA'].z3)
        self.a.hub._links['MD2BBB'].last_full = -1e18
        self.a.hub._links['MD2BBB'].state = session.IDLE
        self.a.fetch('MD2BBB', full=True)                       # 3. z=3 again: the receiver says no again
        self.assertEqual(len(naks()), 2)
        self.assertFalse(self.b.hub._links['MD1AAA'].z3)        # 4. the sender is back on z=1/z=2

    def test_forged_frames_one_nak_per_link_instance(self):
        """ B1 stays: within one link instance garbage z=3 frames get one NAK dictionary in DICT_NAK_S """
        wire(self.a, self.b, z3=(True, True))
        junk = uds1.encode('DATA', 'MD2BBB', int(self.clock()), {'r': '9'}, records(20), key=KEY, z3=True)
        head, body = junk.split(b'\n', 1)
        forged = head[:head.rfind(b' s=') + 3] + b'AAAAAAAAAAA\n' + body
        for _ in range(4):
            self.clock.t += 10
            self.a.hub.on_payload('MD2BBB', forged, True)
        self.assertEqual(len([m for m in self.a.out if b'why=dictionary' in m]), 1)


if __name__ == '__main__':
    unittest.main()
