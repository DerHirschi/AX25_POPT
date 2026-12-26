"""UDS1 z=3 over PRP (R67, KOORDINATION>USERDB-82, PRP>USERDB-13): the hub link gets z3 from the peer's handshake
version (PRP_VER_UDS1_Z3), fail closed; a peer with exactly PRP_VER_USERDB_SYNC gets no z=3. Invented calls.
"""
import unittest
from unittest import mock

import test_prp_userdb_sync as T
from prp import prp_userdb_sync as P
from prp.prp_const import PRP_VER_USERDB_SYNC, PRP_VER_UDS1_Z3

NEW = '2.200.0'


def identy(software, version):
    return type('I', (), {'software': software, 'version': version})()


class Supports(unittest.TestCase):
    def test_placeholder_reached_by_no_station(self):
        self.assertGreater(P._version_tuple(PRP_VER_UDS1_Z3), P._version_tuple(PRP_VER_USERDB_SYNC))
        self.assertFalse(P.remote_supports_uds1_z3(identy('PoPT', PRP_VER_USERDB_SYNC)))

    def test_gate_above_the_last_version_without_z3(self):
        """ R67 hunt Z1: an older PoPT refuses a z=3 message as 'signature' without a NAK, so the sender never
            falls back - the gate is its only protection. 2.127.84 (R66) is the last version without z=3 """
        self.assertGreater(P._version_tuple(PRP_VER_UDS1_Z3), (2, 127, 84))
        self.assertFalse(P.remote_supports_uds1_z3(identy('PoPT', '2.127.84')))

    def test_fail_closed(self):
        with mock.patch.object(P, 'PRP_VER_UDS1_Z3', NEW):
            self.assertTrue(P.remote_supports_uds1_z3(identy('PoPT', NEW)))
            for ident in (None, identy('TNN', '9.999.0'), identy('PoPT', 'x.y'), identy('PoPT', '2.199.99'),
                          identy('PoPT', PRP_VER_USERDB_SYNC), object()):
                self.assertFalse(P.remote_supports_uds1_z3(ident), repr(ident))


class OverPRP(T.Base):
    def fill(self, n=30):
        for i in range(n):
            self.put('MD2BBB', 'MD%d%s' % (i % 10, 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'[i % 26] * 2 + 'KLMN'[i // 10 % 4]),
                     name=('Andreas', 'Sabine', 'Wolfgang', 'Petra')[i % 4], qth=('Neuhausen', 'Oberdorf')[i % 2])

    def data_heads(self):
        return [f.split(b'\n', 1)[0] for _c, f in self.link.wire if b'UDS1 DATA' in f[:20]]

    def fetch(self):
        self.assertEqual(self.ha.fetch('MD2BBB', full=True), '')
        self.link.pump()
        (rev,) = self.ha.reviews()
        self.assertEqual(self.ha.apply(rev['id'])[0], '')

    def test_both_new_z3_on_the_line(self):
        self.ha.partners.set_key('MD2BBB', 'a1b2c3d4' * 8)       # z=3 signed only (SECURITY>USERDB-40 V1)
        self.hb.partners.set_key('MD1AAA', 'a1b2c3d4' * 8)
        self.fill()
        with mock.patch.object(P, 'PRP_VER_UDS1_Z3', NEW):
            self.a.identy.version = self.b.identy.version = NEW
            self.login_a_at_b()
            self.fetch()
        self.assertTrue(any(b' z=3' in h for h in self.data_heads()), self.data_heads())

    def test_peer_with_the_sync_version_only_gets_no_z3(self):
        """ PRP>USERDB-13: exactly PRP_VER_USERDB_SYNC -> z3 False (with keys: only the version decides) """
        self.ha.partners.set_key('MD2BBB', 'a1b2c3d4' * 8)
        self.hb.partners.set_key('MD1AAA', 'a1b2c3d4' * 8)
        self.fill()
        with mock.patch.object(P, 'PRP_VER_UDS1_Z3', NEW):
            self.b.identy.version = PRP_VER_USERDB_SYNC        # what b sees of a (prp_uds1_link: the peer's)
            self.a.identy.version = NEW
            self.login_a_at_b()
            self.fetch()
        self.assertTrue(self.data_heads())
        self.assertFalse(any(b' z=3' in h for h in self.data_heads()))

    def test_check_raises_link_stays_without_z3(self):
        self.ha.partners.set_key('MD2BBB', 'a1b2c3d4' * 8)
        self.hb.partners.set_key('MD1AAA', 'a1b2c3d4' * 8)
        self.fill()
        with mock.patch.object(P, 'remote_supports_uds1_z3', side_effect=RuntimeError('x')):
            self.login_a_at_b()
            self.assertTrue(self.ha.has_link('MD2BBB'))
            self.assertTrue(self.hb.has_link('MD1AAA'))
            self.fetch()
        self.assertFalse(any(b' z=3' in h for h in self.data_heads()))


if __name__ == '__main__':
    unittest.main()
