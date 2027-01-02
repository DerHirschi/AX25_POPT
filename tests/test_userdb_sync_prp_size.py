"""UDS1 hub against the real PRP OPT 29 sender (prp/prp_userdb_sync.PRPUserDBSync.send, f9846dd89 "never silent"):
a part PRP refuses (over 2048 B on the line) ends the fetch at once with NAK why=size (PRP>USERDB-8,
KOORDINATION 25.12.). The part is made too large on purpose by giving encode_parts a larger limit; the refusal
itself is PRP's real return value. Calls invented (MD<n>xxx), no user data.
"""
import os
import unittest
from unittest import mock

from cfg_tmpdir import TmpDataDirMixin
import UserDB.UserDBmain, userdb_boot  # noqa: F401  the USER_DB singleton loads here, not in a test's temp dir
from UserDB.sync import keys, session, state, uds1
from prp.prp_const import PRP_USERDB_SYNC_WIRE_MAX
from prp.prp_userdb_sync import prp_wire_len
from tests.prp_uds1_link import PrpEnd, Link
from uds1_hub_link import Clock


class OversizePart(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        from UserDB.UserDBmain import UserDB
        self.clock = Clock()
        tmp = os.getcwd()
        hubs = {}
        for name, call in (('a', 'MD1AAA'), ('b', 'MD2BBB')):
            hubs[call] = session.SyncHub(UserDB(), keys.SyncPartners(os.path.join(tmp, f'{name}_keys.json')),
                                         state.SyncState(os.path.join(tmp, f'{name}_sync.json')),
                                         own_calls=lambda c=call: [c], clock=self.clock, audit=lambda *a, **k: None)
        self.ha, self.hb = hubs['MD1AAA'], hubs['MD2BBB']
        self.ha.partners.set_partner('MD2BBB')
        self.hb.partners.set_partner('MD1AAA')
        for i in range(400):
            self.hb.db.update(f'MD{i % 9 + 1}{chr(65 + i // 26 % 26)}{chr(65 + i % 26)}{chr(65 + i % 7)}',
                              {'name': f'Name{i}', 'qth': f'Ort{i * 7919}'}, 'U', ts=int(self.clock()) - 100,
                              create=True)
        self.a, self.b = PrpEnd('MD1AAA', self.ha), PrpEnd('MD2BBB', self.hb)
        self.link = Link(self.a, self.b)
        self.a.we_logged_in = True
        self.b.peer_logged_in = True
        self.link.task()

    def fetch(self, max_part):
        defaults = uds1.encode_parts.__defaults__              # (key, max_part, z3)
        with mock.patch.object(uds1.encode_parts, '__defaults__', (defaults[0], max_part) + defaults[2:]):
            self.assertEqual(self.ha.fetch('MD2BBB', full=True), '')
            self.link.pump()

    def test_refused_part_gives_nak_size_at_once(self):
        self.b.uid = f'MD2BBB:{self.id()}'                      # own throttle key for PRP's ERROR line
        with self.assertLogs(level='ERROR') as cm:
            self.fetch(4 * PRP_USERDB_SYNC_WIRE_MAX)
        self.assertIn('not sent', ''.join(cm.output))           # PRP refused it, really
        frames = [f for c, f in self.link.wire if c == 'MD2BBB']
        self.assertEqual(len(frames), 1)                        # only the NAK went out
        self.assertLessEqual(len(frames[0]), PRP_USERDB_SYNC_WIRE_MAX)
        self.assertEqual(self.ha.link_state('MD2BBB'), {'state': session.IDLE, 'link': True, 'error': 'nak:size',
                                                        'own': 'MD1AAA', 'next_full': 0, 'peer_full': 0,
                                                        'login': True})      # R83-2 D3
        self.assertEqual(self.hb.link_state('MD1AAA')['error'], 'send')
        self.assertEqual(self.ha.reviews(), [])

    def test_counter_check_parts_cut_right_are_sent(self):
        self.fetch(uds1.MAX_PART)
        self.assertGreater(len(self.link.wire), 2)
        for _c, frame in self.link.wire:
            self.assertLessEqual(len(frame), PRP_USERDB_SYNC_WIRE_MAX)
        (rev,) = self.ha.reviews()
        self.assertEqual(rev['n'], 798)              # 400 entries x 2 - MD1AAA, a's own entry (never from a partner)
        self.assertEqual(self.ha.link_state('MD2BBB')['error'], '')
        self.assertEqual(prp_wire_len(b'\x8d'), uds1.prp_wire_len(b'\x8d'))


if __name__ == '__main__':
    unittest.main()
