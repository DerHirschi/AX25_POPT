"""
UDS1 Nachtest (Testwache, R65 d1e91e3e1), written from doc/protokolle/userdb_sync.md only:
  §2.1 NAK: signed taken; unsigned only why=not-partner/header and only while our own fetch runs (SECURITY>USERDB-37),
       it ends that fetch and sets the link error "(unsigned)"; every other unsigned message is dropped as signature;
  §5.1 brake: one full sync per partner and hour; a failed full fetch (NAK, timeout, link down, send error) does not
       count; a fetch that went through clears the old link error;
  §4 rule 0: the own node alias and local entries are own calls (Security 44f96a339), never changed by a partner.
Calls MD<n>xxx only.
"""
import os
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
        self.a = Station(self._tmp.name, 'a', 'MD1AAA', self.clock)
        self.b = Station(self._tmp.name, 'b', 'MD2BBB', self.clock)

    def keyed(self):
        self.a.add_partner('MD2BBB', KEY)
        self.b.add_partner('MD1AAA', KEY)

    def nak(self, why, key=KEYB, sender='MD2BBB'):
        return uds1.encode('NAK', sender, int(self.clock()), {'why': why}, key=key)

    def link(self, call='MD2BBB'):
        return self.a.hub.link_state(call)

    def running_fetch(self, full=True):
        """ a's fetch is sent, b's answer never comes (dropped) """
        wire(self.a, self.b, drop=lambda src, i, d: True)
        self.assertEqual(self.a.fetch('MD2BBB', full=full), '')
        self.assertNotEqual(self.link()['state'], session.IDLE)


# ----------------------------------------------------------------------------------------------- NAK
class NakTest(Base):
    def test_signed_nak_ends_fetch_with_its_reason(self):
        self.keyed()
        self.running_fetch()
        self.a.hub.on_payload('MD2BBB', self.nak('rate'), True)
        st = self.link()
        self.assertEqual(st['state'], session.IDLE)
        self.assertIn('rate', st['error'])
        self.assertNotIn('unsigned', st['error'])

    def test_unsigned_nak_taken_for_the_two_whys_while_fetching(self):
        for why in session.NAK_UNSIGNED_WHYS:
            with self.subTest(why=why):
                self.setUp()
                self.keyed()
                self.running_fetch()
                self.a.hub.on_payload('MD2BBB', self.nak(why, key=None), True)
                st = self.link()
                self.assertEqual(st['state'], session.IDLE)
                self.assertIn(why, st['error'])
                self.assertIn('unsigned', st['error'])
        self.assertEqual(set(session.NAK_UNSIGNED_WHYS), {'not-partner', 'header'})

    def test_unsigned_nak_other_why_dropped_as_signature(self):
        for why in ('rate', 'stale', 'replay', 'size', 'version', 'signature', 'Not-Partner', 'x'):
            with self.subTest(why=why):
                self.setUp()
                self.keyed()
                self.running_fetch()
                self.a.hub.on_payload('MD2BBB', self.nak(why, key=None), True)
                st = self.link()
                self.assertEqual(st['error'], 'signature', 'dropped as signature, not taken as NAK')
                self.assertIn('signature', [r.get('why') for r in self.a.rejects()])

    def test_unsigned_nak_without_running_fetch_dropped(self):
        self.keyed()
        wire(self.a, self.b, drop=lambda src, i, d: True)
        self.a.hub.on_payload('MD2BBB', self.nak('not-partner', key=None), True)
        st = self.link()
        self.assertNotIn('nak', st['error'])
        self.assertIn('signature', [r.get('why') for r in self.a.rejects()])

    def test_unsigned_nak_after_fetch_ended_dropped(self):
        self.keyed()
        self.running_fetch()
        self.a.hub.on_payload('MD2BBB', self.nak('rate'), True)       # the fetch ends
        self.a.hub.on_payload('MD2BBB', self.nak('header', key=None), True)
        self.assertNotIn('unsigned', self.link()['error'])

    def test_unsigned_nak_from_other_sender_dropped(self):
        self.keyed()
        self.running_fetch()
        self.a.hub.on_payload('MD2BBB', self.nak('not-partner', key=None, sender='MD3CCC'), True)
        self.assertEqual(self.link()['error'], 'signature')

    def test_unsigned_data_never_taken_during_fetch(self):
        self.keyed()
        self.running_fetch()
        rec = uds1.Record('MD5ABC', [uds1.Field('name', 'Erika', int(self.clock()) - 60, 'U', 0, 'MD2BBB')])
        data = uds1.encode('DATA', 'MD2BBB', int(self.clock()), {'r': '1'}, [rec], key=None)
        self.a.hub.on_payload('MD2BBB', data, True)
        self.assertEqual(self.a.previews(), [])
        self.assertEqual(self.link()['error'], 'signature')

    def test_wrong_signature_nak_dropped_no_answer(self):
        self.keyed()
        self.running_fetch()
        n_out = len(self.a.out)
        self.a.hub.on_payload('MD2BBB', self.nak('not-partner', key=bytes(32)), True)
        self.assertEqual(self.link()['error'], 'signature')
        self.assertEqual(self.link()['next_full'], 0, 'a dropped answer: the full does not count')
        self.assertEqual(len(self.a.out), n_out, 'no NAK to a wrong signature (no oracle)')

    def test_nak_carries_no_text_and_unknown_why_sanitized(self):
        self.keyed()
        self.running_fetch()
        self.a.hub.on_payload('MD2BBB', self.nak('a<b>c' + 'x' * 40), True)
        err = self.link()['error']
        self.assertNotIn('<', err)
        self.assertLessEqual(len(err), 40)

    def test_unsigned_nak_audit_once_a_minute(self):
        self.keyed()
        for _ in range(3):
            self.running_fetch()
            self.a.hub.on_payload('MD2BBB', self.nak('not-partner', key=None), True)
            self.clock.t += 3601
        lines = [k for a, k in self.a.audit if a == ('userdb', 'sync_nak')]
        self.assertEqual(len(lines), 3)                   # an hour apart: one line each
        self.setUp()
        self.keyed()
        for _ in range(3):
            self.running_fetch()
            self.a.hub.on_payload('MD2BBB', self.nak('not-partner', key=None), True)
            self.clock.t += 1
        lines = [k for a, k in self.a.audit if a == ('userdb', 'sync_nak')]
        self.assertEqual(len(lines), 1)

    def test_partner_without_key_sends_signed_nak_with_its_key(self):
        """ the NAK answer itself is signed when the sender has a key (N1) """
        self.a.add_partner('MD2BBB', KEY)                  # b does not know a: answers not-partner
        wire(self.a, self.b)
        self.assertEqual(self.a.fetch('MD2BBB', full=True), '')
        st = self.link()
        self.assertEqual(st['state'], session.IDLE)
        self.assertIn('not-partner', st['error'])
        self.assertIn('unsigned', st['error'])


# ----------------------------------------------------------------------------------------------- brake
class RateTest(Base):
    def test_full_ok_then_rate_for_an_hour(self):
        self.keyed()
        self.b.db.update('MD5ABC', {'name': 'Erika'}, 'U', ts=int(self.clock()) - 100, create=True)
        wire(self.a, self.b)
        self.assertEqual(self.a.fetch('MD2BBB', full=True), '')
        self.assertEqual(self.link()['state'], session.IDLE)
        self.clock.t += 3599
        self.assertEqual(self.a.fetch('MD2BBB', full=True), session.E_RATE)
        self.assertGreater(self.link()['next_full'], 0)
        self.clock.t += 2
        self.assertEqual(self.a.fetch('MD2BBB', full=True), '')

    def _failed_full(self, how):
        self.keyed()
        if how == 'send':
            self.a.hub.set_link('MD2BBB', lambda d: False, 'MD1AAA')
            self.assertEqual(self.a.fetch('MD2BBB', full=True), session.E_SEND)
            return
        self.running_fetch()
        if how == 'nak':
            self.a.hub.on_payload('MD2BBB', self.nak('size'), True)
        elif how == 'nak-unsigned':
            self.a.hub.on_payload('MD2BBB', self.nak('not-partner', key=None), True)
        elif how == 'timeout':
            self.clock.t += session.TIMEOUT_S + 1
            self.a.hub.tick()
        elif how == 'link':
            self.a.hub.link_down('MD2BBB')
        self.assertEqual(self.link()['state'], session.IDLE)

    def test_failed_full_does_not_count(self):
        for how in ('nak', 'nak-unsigned', 'timeout', 'link', 'send'):
            with self.subTest(how=how):
                self.setUp()
                self._failed_full(how)
                wire(self.a, self.b)
                self.assertEqual(self.link()['next_full'], 0)
                self.assertEqual(self.a.fetch('MD2BBB', full=True), '', f'after {how}: no rate')

    def test_failed_full_keeps_an_earlier_brake(self):
        """ a full that went through, then a failed one: the brake of the first stays (prev_full) """
        self.keyed()
        wire(self.a, self.b)
        self.assertEqual(self.a.fetch('MD2BBB', full=True), '')
        self.clock.t += 3601
        self.running_fetch()                                # second full, never answered
        self.clock.t += session.TIMEOUT_S + 1
        self.a.hub.tick()
        wire(self.a, self.b)
        self.assertEqual(self.a.fetch('MD2BBB', full=True), '')        # first was > 1 h ago

    def test_failed_full_after_recent_ok_still_braked(self):
        self.keyed()
        wire(self.a, self.b)
        self.assertEqual(self.a.fetch('MD2BBB', full=True), '')
        self.clock.t += 10
        self.assertEqual(self.a.fetch('MD2BBB', full=True), session.E_RATE)

    def test_success_clears_old_error(self):
        self._failed_full('nak')
        self.assertTrue(self.link()['error'])
        wire(self.a, self.b)
        self.assertEqual(self.a.fetch('MD2BBB'), '')
        self.assertEqual(self.link()['error'], '')

    def test_delta_fetch_not_braked(self):
        self.keyed()
        wire(self.a, self.b)
        self.assertEqual(self.a.fetch('MD2BBB', full=True), '')
        for p in self.a.previews():
            self.a.apply(p['id'])
        self.b.db.update('MD5ABC', {'name': 'Erika'}, 'U', ts=int(self.clock()) - 5, create=True)
        self.clock.t += 5
        if self.a.cursor('MD2BBB') > 0:
            self.assertEqual(self.a.fetch('MD2BBB'), '')

    def test_forget_partner_resets_brake(self):
        """ Testwache 26.12.: remove + add again -> the first full is not braked """
        self.keyed()
        wire(self.a, self.b)
        self.assertEqual(self.a.fetch('MD2BBB', full=True), '')
        self.a.partners.remove('MD2BBB')
        self.a.hub.forget_partner('MD2BBB')
        self.a.add_partner('MD2BBB', KEY)
        self.assertEqual(self.a.fetch('MD2BBB', full=True), '')

    def test_deliverer_rate_answer_counts_as_failed(self):
        """ b refuses a second full within the hour with NAK rate; a's attempt does not count """
        self.keyed()
        wire(self.a, self.b)
        self.assertEqual(self.a.fetch('MD2BBB', full=True), '')
        self.a.hub.forget_partner('MD2BBB')                 # a's own brake gone, b's still there
        self.clock.t += 60                                  # not the same REQ again (replay)
        wire(self.a, self.b)
        self.assertEqual(self.a.fetch('MD2BBB', full=True), '')
        st = self.link()
        self.assertIn('rate', st['error'])
        self.assertEqual(st['next_full'], 0)


# ----------------------------------------------------------------------------------------------- rule 0
class OwnAliasTest(Base):
    def test_node_provider_gives_alias_and_local_entries(self):
        from core.security.own_calls import popt_providers

        class Cfg:
            def get_routing_cfg(self):
                return {'node_call': 'MD1NOD', 'alias': 'MDNODE',
                        'local': [{'call': 'MD1LOC', 'alias': 'MDLOC'}, 'junk', {'call': ''}],
                        'links': [{'call': 'MD7NBR', 'alias': 'MDNBR'}]}

            def __getattr__(self, name):
                return lambda *a, **k: {}
        node = popt_providers(Cfg())['node']()
        self.assertEqual(set(node), {'MD1NOD', 'MDNODE', 'MD1LOC', 'MDLOC'})
        self.assertNotIn('MD7NBR', node)
        self.assertNotIn('MDNBR', node)

    def _offer_from_b(self, own):
        clock = self.clock
        a = Station(self._tmp.name, 'a2', 'MD1AAA', clock)
        a.hub._own_calls = lambda: own
        a.add_partner('MD2BBB', KEY)
        self.b.add_partner('MD1AAA', KEY)
        for call in ('MDNODE', 'MD1LOC-3', 'MD5ABC'):
            self.b.db.update(call, {'name': 'Fremd'}, 'U', ts=int(clock()) - 100, create=True)
        wire(a, self.b)
        self.assertEqual(a.fetch('MD2BBB', full=True), '')
        calls = {it.call.split('-')[0] for p in a.previews() for it in a.preview_items(p['id'])}
        return a, calls

    def test_alias_and_local_never_in_preview(self):
        a, calls = self._offer_from_b(['MD1AAA', 'MDNODE', 'MD1LOC'])
        self.assertIn('MD5ABC', calls)
        self.assertNotIn('MDNODE', calls)
        self.assertNotIn('MD1LOC', calls)
        self.assertTrue(any(k.get('n') for x, k in a.audit if x == ('userdb', 'sync_own_dropped')))

    def test_without_alias_in_own_calls_it_would_be_offered(self):
        """ counter-check of the setup: with only the base call the alias is foreign and shows up """
        a, calls = self._offer_from_b(['MD1AAA'])
        self.assertIn('MDNODE', calls)


if __name__ == '__main__':
    unittest.main()
