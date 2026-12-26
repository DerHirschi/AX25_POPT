"""
UDS1 interop fixes R65 (KOORDINATION, TEST02/03): independent tests of DEV-Testwache from userdb_sync.md and the
test interface tests/uds1_hub_link.py (doc/protokolle/userdb_sync_testschnittstelle.md).
- F3: a record about one of our own base calls never comes from a partner - not in the preview, not applied;
  also not in other spellings (lower case, SSID, -0, spaces, look-alike Unicode letters).
- B1/B2: an equal value is no action; a preview with nothing to do is not kept, the cursor still moves.
- B3: an offer sends only what changed since the last offer to that partner, never fields whose origin is the
  partner (no echo).
Calls invented (MD<n>xxx), keys made up, no user data.
"""
import os
import unittest

from cfg_tmpdir import TmpDataDirMixin
from log_assert import assert_no_logs


def _have():
    try:
        import tests.uds1_hub_link  # noqa: F401
        from UserDB.sync import uds1  # noqa: F401
        return True
    except ImportError:
        return False


KEY = '5eed1234' * 8
T0 = 1798000000.0


@unittest.skipUnless(_have(), 'UDS1 hub test interface (tests/uds1_hub_link.py) not here')
class Base(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        from tests.uds1_hub_link import Clock, Station, wire
        self.clock = Clock(T0)
        tmp = os.getcwd()
        self.a = Station(tmp, 'a', 'MD1AAA', self.clock)
        self.b = Station(tmp, 'b', 'MD2BBB', self.clock)
        self.a.add_partner('MD2BBB', key=KEY)
        self.b.add_partner('MD1AAA', key=KEY)
        wire(self.a, self.b)

    def put(self, st, who, **fields):
        st.db.update(who, fields, 'U', ts=int(self.clock.t) - 100, create=True)

    def items(self, st):
        return [i for p in st.previews() for i in st.preview_items(p['id'])]

    def apply_all(self, st):
        for p in list(st.previews()):
            st.apply(p['id'])

    def offer_raw(self, records):
        """ an unasked DATA (offer) of b to a with records b's user DB could not hold (any call spelling) """
        from UserDB.sync import uds1
        data = uds1.encode('DATA', 'MD2BBB', int(self.clock.t), {'r': '9'}, records, key=bytes.fromhex(KEY))
        self.a.hub.on_payload('MD2BBB', data, True)

    def sent_calls(self, st, start):
        """ the record calls in st's DATA messages on the wire from index start (decoded, signature checked) """
        from UserDB.sync import uds1
        calls = []
        for data in st.out[start:]:
            msg = uds1.decode(data, bytes.fromhex(KEY))
            if msg.kind == 'DATA':
                calls += [r.call for r in msg.records]
        return calls

    def own(self):
        ent = self.a.db.get_entry('MD1AAA', add_new=False)
        return None if ent is None else (getattr(ent, 'Name', ''), getattr(ent, 'QTH', ''))


class F3OwnEntryTest(Base):
    def test_f3_own_entry_any_ssid_not_in_the_fetch(self):
        self.put(self.a, 'MD1AAA', name='Echt', qth='Hier')
        for who in ('MD1AAA', 'MD1AAA-7', 'MD1AAA-15'):
            self.put(self.b, who, name='Fake', qth='Fake')
        self.put(self.b, 'MD5ABC', name='Erika')
        self.assertEqual(self.a.fetch('MD2BBB', full=True), '')
        calls = {i.call for i in self.items(self.a)}
        self.assertEqual(calls, {'MD5ABC'})                   # counter: the foreign entry comes
        self.assertIn('sync_own_dropped', [x[0][1] for x in self.a.audit])
        self.apply_all(self.a)
        self.assertEqual(self.own(), ('Echt', 'Hier'))

    def test_f3_offer_about_the_receiver_itself(self):
        self.put(self.a, 'MD2BBB', name='Fake')
        self.put(self.a, 'MD5ABC', qth='Neustadt')
        self.assertEqual(self.a.offer('MD2BBB'), '')
        self.assertEqual({i.call for i in self.items(self.b)}, {'MD5ABC'})

    def test_f3_spellings_of_the_own_call(self):
        """ lower case, mixed case, SSID -0, spaces, look-alike letters (Cyrillic M/A, fullwidth digit): none of
            them reaches the own entry or shows up as a call in the preview """
        from UserDB.sync import uds1
        self.put(self.a, 'MD1AAA', name='Echt', qth='Hier')
        spellings = ['md1aaa', 'Md1AaA', 'MD1AAA-0', 'md1aaa-3', ' MD1AAA', 'MD1AAA ', 'MD1 AAA',
                     'МD1AAA', 'MD1АAA', 'MD１AAA', 'MD1AAA​']
        for n, call in enumerate(spellings):
            field = uds1.Field('name', 'Fake%d' % n, int(T0) - 60, 'U', 0, '')
            with self.subTest(call=repr(call)):
                self.clock.t += 120                           # a new offer, not a replay
                self.offer_raw([uds1.Record(call, (field,)), uds1.Record('MD5ABC', (
                    uds1.Field('qth', 'Ort%d' % n, int(T0) - 60, 'U', 0, ''),))])
                for item in self.items(self.a):
                    norm = str(item.call).strip().upper().split('-')[0]
                    self.assertNotEqual(norm, 'MD1AAA', item)
                    self.assertTrue(str(item.call).isascii() and ' ' not in str(item.call), item)
                self.apply_all(self.a)
                self.assertEqual(self.own(), ('Echt', 'Hier'))
        for call in spellings[7:]:                            # no entry under a look-alike call either
            self.assertIsNone(self.a.db.get_entry(call, add_new=False))

    def test_f3_apply_refuses_own_even_if_in_the_preview(self):
        """ apply() checks again: a preview item about the own call (here forced into it) changes nothing """
        self.put(self.a, 'MD1AAA', name='Echt', qth='Hier')
        self.put(self.b, 'MD5ABC', name='Erika')
        self.a.fetch('MD2BBB', full=True)
        (rev,) = self.a.previews()
        review = self.a.hub.review(rev['id'])
        try:
            first = review.items[0]
            forced = first._replace(call='MD1AAA', key='name', value='Fake', ts=int(self.clock.t), src='M')
            if 'new_entry' in first._fields:
                forced = forced._replace(new_entry=False)
            review.items.append(forced)
        except (AttributeError, TypeError, IndexError):
            self.skipTest('preview items cannot be forced here')
        self.a.apply(rev['id'])
        self.assertEqual(self.own(), ('Echt', 'Hier'))
        self.assertEqual(self.a.db.get_entry('MD5ABC', add_new=False).Name, 'Erika')   # counter: the rest applied


class B1B2SameValueTest(Base):
    def test_same_value_is_no_preview_and_the_cursor_moves(self):
        self.put(self.b, 'MD5ABC', name='Erika')
        self.put(self.a, 'MD5ABC', name='Erika')
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            self.assertEqual(self.a.fetch('MD2BBB', full=True), '')
        self.assertEqual(self.a.previews(), [])
        self.assertGreater(self.a.cursor('MD2BBB'), 0)

    def test_same_value_from_a_better_source_is_no_action(self):
        self.put(self.a, 'MD5ABC', name='Erika')
        self.b.db.update('MD5ABC', {'name': 'Erika'}, 'M', ts=int(T0) - 50, create=True)    # sysop, ranks higher
        self.a.fetch('MD2BBB', full=True)
        self.assertEqual([i for i in self.items(self.a) if i.key == 'name'], [])

    def test_counter_a_different_value_is_kept(self):
        self.put(self.a, 'MD5ABC', name='Erika')
        self.put(self.b, 'MD5ABC', name='Erik')
        self.a.fetch('MD2BBB', full=True)
        self.assertEqual([(i.call, i.value) for i in self.items(self.a)], [('MD5ABC', 'Erik')])


class B3OfferDeltaTest(Base):
    def test_no_echo_then_only_the_delta(self):
        self.put(self.b, 'MD5ABC', name='Erika')
        self.a.fetch('MD2BBB', full=True)
        self.apply_all(self.a)
        self.clock.t += 600
        n = len(self.a.out)
        self.assertEqual(self.a.offer('MD2BBB'), '')
        self.assertTrue(all(b'Erika' not in m for m in self.a.out[n:]))
        self.assertEqual(self.b.previews(), [])
        self.clock.t += 600
        self.put(self.a, 'MD5NEU', qth='Ort')
        self.assertEqual(self.a.offer('MD2BBB'), '')
        self.assertEqual({(i.call, i.key) for i in self.items(self.b)}, {('MD5NEU', 'qth')})

    def test_second_offer_without_changes_sends_nothing_new(self):
        self.put(self.a, 'MD5OFR', qth='Neustadt')
        self.a.offer('MD2BBB')
        self.apply_all(self.b)
        self.clock.t += 600
        n = len(self.a.out)
        self.a.offer('MD2BBB')
        self.assertEqual(self.b.previews(), [])
        self.assertEqual(self.sent_calls(self.a, n), [])          # on the wire: nothing again (B3, not only B2)

    def test_answer_to_a_req_leaves_out_the_partners_own_fields(self):
        """ b learned MD5ABC from a; when a asks, b does not send it back """
        self.put(self.a, 'MD5ABC', name='Erika')
        self.a.offer('MD2BBB')
        self.apply_all(self.b)
        self.put(self.b, 'MD5BBX', qth='Bort')               # counter: b's own news does go
        self.clock.t += 7200
        n = len(self.b.out)
        self.a.fetch('MD2BBB', full=True)
        self.assertEqual([i for i in self.items(self.a) if i.call == 'MD5ABC'], [])
        sent = self.sent_calls(self.b, n)
        self.assertNotIn('MD5ABC', sent)                         # on the wire too, not only dropped by B2
        self.assertIn('MD5BBX', sent)

    def test_counter_a_third_station_value_is_offered(self):
        """ a field b got from a is not echoed, but what b learned from c still goes to a """
        from tests.uds1_hub_link import Station, wire
        c = Station(os.getcwd(), 'c', 'MD3CCC', self.clock)
        c.add_partner('MD2BBB', key=KEY)
        self.b.add_partner('MD3CCC', key=KEY)
        wire(self.b, c)
        self.put(c, 'MD5CCC', qth='Drittort')
        c.offer('MD2BBB')
        self.apply_all(self.b)
        self.clock.t += 600
        self.b.offer('MD1AAA')
        self.assertIn(('MD5CCC', 'qth'), {(i.call, i.key) for i in self.items(self.a)})


if __name__ == '__main__':
    unittest.main()
