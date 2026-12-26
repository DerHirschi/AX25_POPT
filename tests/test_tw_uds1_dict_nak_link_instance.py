"""
UDS1 z=3, doc/protokolle/userdb_sync.md 2.4 (TESTWACHE>KOORDINATION-193, decided: per link instance):
NAK dictionary at most once per link instance and DICT_NAK_S (monotonic clock, B1: forged frames give no
amplification); the throttle starts anew when the link goes down. Independent tests of DEV-Testwache:
- one link: many forged z=3 frames in DICT_NAK_S -> one NAK and one WARNING;
- the same link after DICT_NAK_S -> again one;
- link down and up within DICT_NAK_S -> a NAK at once on the new link;
- the link registered again while up (no down) -> still throttled (no reset by a refresh);
- two partners: each has its own throttle.
Calls MD<n>xxx only.
"""
import cli  # noqa: F401
import logging
import os
import unittest
from unittest import mock

from cfg_tmpdir import TmpDataDirMixin
import UserDB.UserDBmain, userdb_boot  # noqa: F401
from UserDB.sync import session, uds1
from uds1_hub_link import Clock, Station, wire

KEY = bytes(range(32))
HEX = KEY.hex()


NAMES = ('Andrea', 'Bernd', 'Clara', 'Dieter')
TOWNS = ('Nordheim', 'Suedstadt', 'Westerdorf')


def recs(n):
    """ typical user DB records: names and towns repeat, so the encoder picks z=3 (dictionary) """
    return [uds1.Record(f'MD{i % 9 + 1}R{chr(65 + i % 26)}X',
                        (uds1.Field('name', NAMES[i % 4], 1797990000 - 600 * i, 'U'),
                         uds1.Field('qth', TOWNS[i % 3], 1797990000 - 600 * i, 'U')))
            for i in range(n)]


class TestDictNakPerLink(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.clock = Clock()
        tmp = getattr(self, 'tmp_data_dir', os.getcwd())
        self.a = Station(tmp, 'a', 'MD1AAA', self.clock)
        self.b = Station(tmp, 'b', 'MD2BBB', self.clock)
        self.a.partners.set_partner('MD2BBB')
        self.b.partners.set_partner('MD1AAA')
        self.a.partners.set_key('MD2BBB', HEX)
        self.b.partners.set_key('MD1AAA', HEX)
        self.mono = [1000.0]
        p = mock.patch.object(self.a.hub, '_mono', lambda: self.mono[0])
        p.start()
        self.addCleanup(p.stop)

    def forged(self, frm='MD2BBB'):
        raw = uds1.encode('DATA', frm, int(self.clock()), {'r': '9'}, recs(20), key=KEY, z3=True)
        head, body = raw.split(b'\n', 1)
        assert b' z=3' in head, head            # the frame must be a z=3 one, else the test checks nothing
        return head[:head.rfind(b' s=') + 3] + b'AAAAAAAAAAA\n' + body

    def naks(self, st=None):
        return [m for m in (st or self.a).out if m.startswith(b'UDS1 NAK') and b'why=dictionary' in m]

    def hit(self, n=1, step=10, frm='MD2BBB'):
        for _ in range(n):
            self.clock.t += step
            self.mono[0] += step
            self.a.hub.on_payload(frm, self.forged(frm), True)

    def warnings(self, cm):
        return [r for r in cm.records if r.levelno == logging.WARNING and 'z=3 refused' in r.getMessage()]

    def test_one_nak_and_one_warning_per_window(self):
        wire(self.a, self.b, z3=(True, True))
        with self.assertLogs(level='INFO') as cm:
            self.hit(6, step=20)                    # 120 s < DICT_NAK_S
            logging.getLogger().info('end')
        self.assertEqual(len(self.naks()), 1)
        self.assertEqual(len(self.warnings(cm)), 1, 'one WARNING with each NAK, not per frame')

    def test_same_link_after_the_window_again(self):
        wire(self.a, self.b, z3=(True, True))
        self.hit()
        self.mono[0] += session.DICT_NAK_S - 20
        self.hit()                                  # just inside: none
        self.assertEqual(len(self.naks()), 1)
        self.mono[0] += 20
        self.hit()                                  # DICT_NAK_S after the first (+10 steps): again
        self.assertEqual(len(self.naks()), 2)

    def test_new_link_instance_naks_at_once(self):
        wire(self.a, self.b, z3=(True, True))
        self.hit()
        self.a.hub.link_down('MD2BBB')
        self.b.hub.link_down('MD1AAA')
        wire(self.a, self.b, z3=(True, True))       # 10 s later: a new link
        self.hit()
        self.assertEqual(len(self.naks()), 2, 'the throttle starts anew with the link (2.4)')
        self.hit(3)
        self.assertEqual(len(self.naks()), 2, 'and holds again on the new link (B1)')

    def test_registered_again_while_up_keeps_the_throttle(self):
        wire(self.a, self.b, z3=(True, True))
        self.hit()
        link = self.a.hub._links['MD2BBB']
        self.a.hub.set_link('MD2BBB', link.send, own_call='MD1AAA', z3=True)   # refresh, no link down
        self.hit(3)
        self.assertEqual(len(self.naks()), 1, 'only a link down starts the throttle anew')

    def test_each_partner_its_own_throttle(self):
        tmp = getattr(self, 'tmp_data_dir', os.getcwd())
        c = Station(tmp, 'c', 'MD3CCC', self.clock)
        self.a.partners.set_partner('MD3CCC')
        c.partners.set_partner('MD1AAA')
        self.a.partners.set_key('MD3CCC', HEX)
        c.partners.set_key('MD1AAA', HEX)
        wire(self.a, self.b, z3=(True, True))
        wire(self.a, c, z3=(True, True))
        self.hit(2, frm='MD2BBB')
        self.hit(2, frm='MD3CCC')
        to = [m.split(b'\n', 1)[0] for m in self.naks()]
        self.assertEqual(len(to), 2, to)


if __name__ == '__main__':
    unittest.main()
