"""
UDS1 H1 (R66, doc/protokolle/userdb_sync.md §5.1 limits): independent tests of DEV-Testwache, from the spec only.
  - the deliverer keeps its full brake in its state file (served_full): it outlives a restart; a full answer that was
    sent (also if lost on the way) counts there;
  - its signed NAK why=rate carries w=<seconds> until the next full answer goes (1-3600);
  - the fetcher sends no full REQ before then (udbsync.link peer_full; its own next_full stays as it is);
  - a w outside 1-3600 or in an unsigned NAK is ignored;
  - a stored brake in the future (clock set back) holds nothing back (SECURITY>USERDB-38).
Calls MD<n>xxx only.
"""
import tempfile
import unittest

from UserDB.sync import session, uds1
from tests.uds1_hub_link import Clock, Station, wire

KEY = 'c0ffee00' * 8
KEYB = bytes.fromhex(KEY)


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.clock = Clock()
        self.a = self.station('a', 'MD1AAA')
        self.b = self.station('b', 'MD2BBB')
        self.a.add_partner('MD2BBB', KEY)
        self.b.add_partner('MD1AAA', KEY)
        self.b.db.update('MD5ABC', {'name': 'Erika'}, 'U', ts=int(self.clock()) - 100, create=True)

    def station(self, name, call):
        return Station(self._tmp.name, name, call, self.clock)

    def restart_b(self):
        db = self.b.db
        self.b = Station(self._tmp.name, 'b', 'MD2BBB', self.clock, db=db)

    def link(self, st=None, call='MD2BBB'):
        return (st or self.a).hub.link_state(call)

    def naks(self, st):
        out = []
        for d in st.out:
            try:
                m = uds1.decode(d, key=KEYB)
            except uds1.UDSError:
                continue
            if m.kind == 'NAK':
                out.append(m.params)
        return out

    def full_ok(self):
        wire(self.a, self.b)
        self.assertEqual(self.a.fetch('MD2BBB', full=True), '')
        self.assertEqual(self.link()['state'], session.IDLE)
        self.assertNotIn('rate', self.link()['error'])

    def nak(self, params, key=KEYB):
        return uds1.encode('NAK', 'MD2BBB', int(self.clock()), params, key=key)


class DelivererBrake(Base):
    def test_brake_outlives_restart_nak_rate_with_w(self):
        self.full_ok()
        self.restart_b()
        a2 = self.station('a2', 'MD1AAA')             # a fetcher without its own brake (e.g. new install)
        a2.add_partner('MD2BBB', KEY)
        self.clock.t += 600
        wire(a2, self.b)
        a2.fetch('MD2BBB', full=True)
        (nak,) = self.naks(self.b)[-1:]
        self.assertEqual(nak.get('why'), 'rate')
        self.assertIn(int(nak.get('w')), (3000, 3001), 'seconds until the next full answer goes (rounded up)')

    def test_w_counts_down_and_ends_after_the_hour(self):
        self.full_ok()
        for passed, want in ((1, 3599), (1800, 1800), (3599, 1)):
            with self.subTest(passed=passed):
                a2 = self.station('a%d' % passed, 'MD1AAA')
                a2.add_partner('MD2BBB', KEY)
                self.clock.t = 1798000000.0 + passed
                self.b.out.clear()
                wire(a2, self.b)
                a2.fetch('MD2BBB', full=True)
                self.assertIn(int(self.naks(self.b)[-1].get('w')), (want, want + 1))
        self.clock.t = 1798000000.0 + 3601
        a3 = self.station('a3', 'MD1AAA')
        a3.add_partner('MD2BBB', KEY)
        self.b.out.clear()
        wire(a3, self.b)
        self.assertEqual(a3.fetch('MD2BBB', full=True), '')
        self.assertEqual(self.naks(self.b), [], 'after the hour the full answer goes')

    def test_lost_answer_counts_at_the_deliverer(self):
        wire(self.a, self.b, drop=lambda src, i, d: src is self.b)   # b's answer never arrives
        self.assertEqual(self.a.fetch('MD2BBB', full=True), '')
        self.clock.t += session.TIMEOUT_S + 1
        self.a.hub.tick()
        self.assertEqual(self.link()['next_full'], 0, 'a failed full does not count for the fetcher')
        wire(self.a, self.b)
        self.clock.t += 5
        self.a.fetch('MD2BBB', full=True)
        self.assertEqual(self.naks(self.b)[-1].get('why'), 'rate', 'but at the deliverer it counts')

    def test_clock_set_back_stored_brake_holds_nothing(self):
        self.full_ok()
        self.clock.t -= 7200                              # the deliverer's clock goes back two hours
        self.restart_b()
        a2 = self.station('a2', 'MD1AAA')
        a2.add_partner('MD2BBB', KEY)
        self.b.out.clear()
        wire(a2, self.b)
        self.assertEqual(a2.fetch('MD2BBB', full=True), '')
        self.assertEqual(self.naks(self.b), [])

    def test_delta_not_braked_by_the_deliverer(self):
        self.full_ok()
        for p in self.a.previews():
            self.a.apply(p['id'])
        self.clock.t += 60
        self.b.out.clear()
        self.assertEqual(self.a.fetch('MD2BBB'), '')
        self.assertEqual([n for n in self.naks(self.b) if n.get('why') == 'rate'], [])


class FetcherWaits(Base):
    def running(self):
        wire(self.a, self.b, drop=lambda src, i, d: True)
        self.assertEqual(self.a.fetch('MD2BBB', full=True), '')

    def test_signed_w_peer_full_and_no_full_req_before(self):
        self.running()
        self.a.hub.on_payload('MD2BBB', self.nak({'why': 'rate', 'w': '900'}), True)
        st = self.link()
        self.assertEqual(int(st.get('peer_full', 0)), int(self.clock()) + 900)
        self.assertEqual(st['next_full'], 0, "the fetcher's own next_full stays as it is")
        n_out = len(self.a.out)
        self.clock.t += 899
        self.assertNotEqual(self.a.fetch('MD2BBB', full=True), '', 'no full REQ before peer_full')
        self.assertEqual(len(self.a.out), n_out)
        self.clock.t += 2
        self.assertEqual(self.a.fetch('MD2BBB', full=True), '')
        self.assertEqual(len(self.a.out), n_out + 1)

    def test_w_outside_or_unsigned_ignored(self):
        for params, key in (({'why': 'rate', 'w': '0'}, KEYB), ({'why': 'rate', 'w': '3601'}, KEYB),
                            ({'why': 'rate', 'w': '-5'}, KEYB), ({'why': 'rate', 'w': 'x'}, KEYB),
                            ({'why': 'rate', 'w': '99999999999'}, KEYB),
                            ({'why': 'rate', 'w': '900'}, None),
                            ({'why': 'not-partner', 'w': '900'}, None), ({'why': 'header', 'w': '900'}, None)):
            with self.subTest(params=params, signed=key is not None):
                self.setUp()
                self.running()
                self.a.hub.on_payload('MD2BBB', self.nak(params, key), True)
                self.assertFalse(self.link().get('peer_full'), 'w ignored')
                wire(self.a, self.b)
                self.clock.t += 5
                self.assertEqual(self.a.fetch('MD2BBB', full=True), '', 'nothing held back')

    def test_w_edges_taken(self):
        for w in ('1', '3600'):
            with self.subTest(w=w):
                self.setUp()
                self.running()
                self.a.hub.on_payload('MD2BBB', self.nak({'why': 'rate', 'w': w}), True)
                self.assertEqual(int(self.link().get('peer_full', 0)), int(self.clock()) + int(w))

    def test_w_only_with_rate(self):
        self.running()
        self.a.hub.on_payload('MD2BBB', self.nak({'why': 'size', 'w': '900'}), True)
        self.assertFalse(self.link().get('peer_full'))

    def test_end_to_end_second_fetcher(self):
        """ a second station of the same call (restart without state) learns the wait from the NAK """
        self.full_ok()
        a2 = self.station('a2', 'MD1AAA')
        a2.add_partner('MD2BBB', KEY)
        self.clock.t += 1200
        wire(a2, self.b)
        a2.fetch('MD2BBB', full=True)
        st = a2.hub.link_state('MD2BBB')
        self.assertIn('rate', st['error'])
        self.assertIn(int(st.get('peer_full', 0)) - 1798000000, (3600, 3601))
        n = len(a2.out)
        self.clock.t += 60
        self.assertNotEqual(a2.fetch('MD2BBB', full=True), '')
        self.assertEqual(len(a2.out), n)


class WindowText(unittest.TestCase):
    def test_text_other_side_full_fetch_from(self):
        from fnc.str_fnc import get_strTab
        import cfg.string_tab_userdb as tab
        keys = [k for k, v in tab.__dict__.items() if isinstance(v, dict)]
        texts = repr([d for k in keys for d in getattr(tab, k).items()])
        self.assertTrue(any(s in texts for s in ('Gegenseite', 'other side')), 'a text for peer_full in the window')
        del get_strTab


if __name__ == '__main__':
    unittest.main()
