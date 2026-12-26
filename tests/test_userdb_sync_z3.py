"""UDS1 z=3 (R67, KOORDINATION>USERDB-82, spec userdb_sync.md 2.4 and 7): dictionary 3, sent only towards a
partner that knows it (PRP handshake), received always; a NAK dictionary turns it off until the link goes down.
Invented calls and values.
"""
import os
import unittest
from contextlib import contextmanager
from unittest import mock

from cfg_tmpdir import TmpDataDirMixin
import UserDB.UserDBmain, userdb_boot  # noqa: F401
from UserDB.sync import uds1

from uds1_hub_link import Clock, Station, wire  # noqa: E402

T = 1798000000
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
        plain = uds1.encode('DATA', 'MD2BBB', T, {'r': '9'}, records(50))
        z3 = uds1.encode('DATA', 'MD2BBB', T, {'r': '9'}, records(50), z3=True)
        self.assertIn(b' z=3', z3.split(b'\n', 1)[0])
        self.assertLess(len(z3), len(plain))
        self.assertEqual(uds1.decode(z3).records, uds1.decode(plain).records)

    def test_one_field_stays_raw(self):
        rec = [uds1.Record('MD5ABC', (uds1.Field('qth', 'Neuhausen', T, 'U'),))]
        self.assertEqual(uds1.encode('DATA', 'MD2BBB', T, {'r': '9'}, rec, z3=True),
                         uds1.encode('DATA', 'MD2BBB', T, {'r': '9'}, rec))

    def test_old_decoder_refuses_z3_with_dictionary(self):
        z3 = uds1.encode('DATA', 'MD2BBB', T, {'r': '9'}, records(50), z3=True)
        with old_decoder(), self.assertRaises(uds1.UDSError) as cm:
            uds1.decode(z3)
        self.assertEqual(cm.exception.reason, 'dictionary')

    def test_parts_keep_the_limit(self):
        for p in uds1.encode_parts('DATA', 'MD2BBB', T, {'r': '999'}, records(500), key=bytes(32), z3=True):
            self.assertLessEqual(uds1.prp_wire_len(p), uds1.MAX_PART)

    def test_dictionary_3_fixed(self):
        """ never change it (a new content needs a new id): its hash is pinned here """
        import hashlib
        self.assertEqual(hashlib.sha256(uds1.DICTS[3]).hexdigest()[:16], DICT3_SHA)
        self.assertTrue(uds1.DICTS[3].endswith(uds1.DICTS[1]))


DICT3_SHA = 'a2cdf74cbaae08d1'


class Hub(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.clock = Clock()
        tmp = self.tmp_data_dir if hasattr(self, 'tmp_data_dir') else os.getcwd()
        self.a = Station(tmp, 'a', 'MD1AAA', self.clock)
        self.b = Station(tmp, 'b', 'MD2BBB', self.clock)
        self.a.partners.set_partner('MD2BBB')
        self.b.partners.set_partner('MD1AAA')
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

    def test_link_down_resets(self):
        wire(self.a, self.b, z3=(True, True))
        self.assertTrue(self.b.hub._links['MD1AAA'].z3)
        self.b.hub.link_down('MD1AAA')
        self.assertTrue(self.b.hub._links['MD1AAA'].z3 is False)


if __name__ == '__main__':
    unittest.main()
