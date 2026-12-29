"""
PRIO 122 S4: WP out/in for DEV-BBS (UserDB/sync/wp.py) and UDS1 by mail (UserDB/sync/mail.py) -
bbs_netx.md 3.7-3.9, BBS>USERDB-10/13, SECURITY>USERDB-61 (MUSS 1 replay, MUSS 2 direct only signed, SOLL 1-3).
"""
import datetime
import os
import tempfile
import unittest
from unittest import mock

from cfg_tmpdir import TmpDataDirMixin
import UserDB.UserDBmain, userdb_boot  # noqa: F401,E401  the USER_DB singleton loads here, not in a temp dir
from UserDB.sync import mail, merge, uds1, wp
from uds1_hub_link import Clock, Station

KEY = '00112233445566778899aabbccddeeff'
OWN = 'MD1BOX'
NOW = 1798000000.0


class _Db(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.clock = Clock()
        self.tmp = tempfile.mkdtemp()
        self.a = Station(self.tmp, 'a', OWN, self.clock)
        p = mock.patch('UserDB.sync.hub._own_calls', return_value=[OWN])
        p.start()
        self.addCleanup(p.stop)
        hints = wp._Hints
        q = mock.patch.object(wp, '_Hints', lambda: hints(os.path.join(self.tmp, 'hints.json')))
        self.Hints = hints
        q.start()
        self.addCleanup(q.stop)

    def put(self, st, call, src='U', **fields):
        return st.db.update(call, fields, src, ts=int(self.clock()) - 100, create=True)


class WpRows(_Db):
    def rows(self, cursor=0, limit=100):
        return wp.wp_rows(self.a.db, OWN, cursor, limit)

    def test_raw_rows_own_users_u_m_only(self):
        self.put(self.a, 'MD2AAA', name='Alexandermaximilian', qth='Ober' + 'x' * 40, zip='12345',
                 home_bbs='MD1BOX.#NRW.DEU.EU')
        self.put(self.a, 'MD2BBB', name='Berta', home_bbs='MD6OTH.#BAY.DEU.EU')
        rows, cursor = self.rows()
        self.assertEqual([r['call'] for r in rows], ['MD2AAA'])
        row = rows[0]
        self.assertEqual(row['haddr'], 'MD1BOX.#NRW.DEU.EU')
        self.assertEqual(row['zip'], '12345')
        self.assertLessEqual(len(row['name']), 12)
        self.assertLessEqual(len(row['qth']), 30)
        self.assertIsInstance(row['changed_date'], datetime.date)
        self.assertIsInstance(cursor, int)
        self.assertEqual(set(row), {'call', 'haddr', 'changed_date', 'zip', 'name', 'qth'}, 'never A, G, locator')

    def test_seven_bit_and_missing(self):
        self.put(self.a, 'MD2CCC', name='Jürgen', home_bbs='MD1BOX.#NRW.DEU.EU')
        row = self.rows()[0][0]
        self.assertTrue(all(ord(ch) < 128 for ch in row['name']), row)
        self.assertEqual((row['zip'], row['qth']), ('', ''))

    def test_sync_change_makes_no_row(self):
        """ SOLL 3: a value from another station (W, C) never makes a line, not even next to a U value """
        self.put(self.a, 'MD2DDD', src='W', name='Fromsync', home_bbs='MD1BOX.#NRW.DEU.EU')
        self.assertEqual(self.rows()[0], [], 'only W: nothing')
        self.put(self.a, 'MD2EEE', src='U', home_bbs='MD1BOX.#NRW.DEU.EU', name='Eva')
        _rows, cursor = self.rows()
        self.put(self.a, 'MD2EEE', src='C', qth='Fremdort')
        self.assertEqual(self.rows(cursor)[0], [], 'a C change after the cursor: no line')
        self.put(self.a, 'MD2EEE', src='U', qth='Bonn')
        rows = self.rows(cursor)[0]
        self.assertEqual([(r['call'], r['qth']) for r in rows], [('MD2EEE', 'Bonn')])

    def test_foreign_field_left_out_of_a_row(self):
        """ a row of an own user carries only its U/M fields: a name from a sync stays out """
        self.put(self.a, 'MD2FFF', src='W', name='Fromsync', qth='Fremdort')
        self.put(self.a, 'MD2FFF', src='U', home_bbs='MD1BOX.#NRW.DEU.EU', zip='53111')
        row = self.rows()[0][0]
        self.assertEqual((row['name'], row['qth'], row['zip']), ('', '', '53111'))

    def test_private_blocked_sysop_own_never(self):
        """ SOLL 3: the privacy switch, a blocked entry, SYSOP, an own call """
        for call in ('MD2PRI', 'MD2BLK', 'MD2SYS'):
            self.put(self.a, call, name='X', home_bbs='MD1BOX.#NRW.DEU.EU')
        self.a.db.get_entry('MD2PRI', add_new=False).udb_private = True
        self.a.db.get_entry('MD2BLK', add_new=False).blocked = True
        self.a.db.get_entry('MD2SYS', add_new=False).TYP = 'SYSOP'
        self.put(self.a, OWN, name='Box', home_bbs='MD1BOX.#NRW.DEU.EU')
        self.assertEqual(self.rows()[0], [])

    def test_limit_cursor_nothing_twice(self):
        for i in range(150):
            self.put(self.a, f'MD{2 + i % 7}W{i:03d}'[:6] if i < 100 else f'MD9X{i - 100:02d}', name=f'N{i}',
                     home_bbs='MD1BOX.#NRW.DEU.EU')
        rows, cursor = self.rows()
        self.assertEqual(len(rows), 100)
        rest, cursor2 = self.rows(cursor)
        self.assertTrue(0 < len(rest) <= 50)
        self.assertFalse({r['call'] for r in rows} & {r['call'] for r in rest})
        self.assertEqual(self.rows(cursor2)[0], [])

    def test_own_calls_unknown_nothing(self):
        self.put(self.a, 'MD2AAA', name='A', home_bbs='MD1BOX.#NRW.DEU.EU')
        with mock.patch('UserDB.sync.hub._own_calls', side_effect=RuntimeError('x')):
            self.assertEqual(self.rows(), ([], 0))


class WpApply(_Db):
    def apply(self, rows, rank='W', partner='MD3PAR', now=NOW):
        return wp.wp_apply(self.a.db, rows, rank, partner, now)

    def ent(self, call):
        return self.a.db.get_entry(call, add_new=False)

    def row(self, call='MD4AAA', **kw):
        kw.setdefault('date', datetime.date(2026, 12, 28))
        return dict(call=call, kind='U', **kw)

    def test_w_fills_empty_home_and_fields(self):
        got = self.apply([self.row(name='Anna', qth='Bonn', zip='53111', haddr='MD5BBS.#NRW.DEU.EU')])
        self.assertEqual(got['taken'], 4)
        e = self.ent('MD4AAA')
        self.assertEqual((e.Name, e.QTH, e.ZIP, e.PRmail), ('Anna', 'Bonn', '53111', 'MD5BBS.#NRW.DEU.EU'))
        self.assertEqual(self.a.db.get_meta('MD4AAA')['home_bbs']['src'], 'W')

    def test_b_never_home_bbs(self):
        got = self.apply([self.row(name='Bert', haddr='MD5BBS.#NRW.DEU.EU')], rank='B')
        e = self.ent('MD4AAA')
        self.assertEqual((e.Name, e.PRmail), ('Bert', ''))
        self.assertEqual(got['taken'], 1)

    def test_never_over_u_or_m(self):
        self.put(self.a, 'MD4AAA', src='U', name='Selbst', home_bbs='MD1BOX.#NRW.DEU.EU')
        self.apply([self.row(name='Fremd', haddr='MD5BBS.#NRW.DEU.EU')])
        e = self.ent('MD4AAA')
        self.assertEqual((e.Name, e.PRmail), ('Selbst', 'MD1BOX.#NRW.DEU.EU'))

    def test_one_partner_only_a_hint_two_partners_change(self):
        self.apply([self.row(haddr='MD5BBS.#NRW.DEU.EU')], partner='MD3PAR')
        got = self.apply([self.row(haddr='MD6NEW.#BAY.DEU.EU')], partner='MD3PAR')
        self.assertEqual((got['hints'], self.ent('MD4AAA').PRmail), (1, 'MD5BBS.#NRW.DEU.EU'))
        got = self.apply([self.row(haddr='MD6NEW.#BAY.DEU.EU')], partner='MD3PAR-1')
        self.assertEqual(self.ent('MD4AAA').PRmail, 'MD5BBS.#NRW.DEU.EU', 'SOLL 2: the same box by its base call')
        got = self.apply([self.row(haddr='MD6NEW.#BAY.DEU.EU')], partner='MD3TWO')
        self.assertEqual(self.ent('MD4AAA').PRmail, 'MD6NEW.#BAY.DEU.EU', 'two partners')

    def test_hint_older_than_30_days_does_not_count(self):
        self.apply([self.row(haddr='MD5BBS.#NRW.DEU.EU')])
        self.apply([self.row(haddr='MD6NEW.#BAY.DEU.EU')], partner='MD3PAR', now=NOW - 31 * 86400)
        self.apply([self.row(haddr='MD6NEW.#BAY.DEU.EU')], partner='MD3TWO')
        self.assertEqual(self.ent('MD4AAA').PRmail, 'MD5BBS.#NRW.DEU.EU')

    def test_hint_table_bounded(self):
        h = self.Hints(os.path.join(self.tmp, 'h2.json'))
        for i in range(6):
            h.confirmed('MD4AAA', f'MD6N{i:02d}', 'MD3PAR', NOW + i)
        self.assertEqual(len(h.data['MD4AAA']), wp.HINTS_PER_CALL)
        with mock.patch.object(wp, 'HINTS_MAX', 10):
            for i in range(20):
                h.confirmed(f'MD7{i:03d}', 'MD6NEW', 'MD3PAR', NOW + 100 + i)
            self.assertLessEqual(sum(len(v) for v in h.data.values()), 10)
            self.assertIn('MD7019', h.data, 'the newest stay')

    def test_own_call_never_and_unknown_own(self):
        got = self.apply([self.row(call=OWN, name='Fremd')])
        self.assertEqual(got['own'], 1)
        with mock.patch('UserDB.sync.hub._own_calls', return_value=[]):
            got = self.apply([self.row(name='X')])
        self.assertEqual((got['taken'], got['skipped']), (0, 1))
        self.assertIsNone(self.ent('MD4AAA'))

    def test_limits_and_cleaning(self):
        """ SOLL 1: at most LINES_MAX rows, the rest counted; name/QTH cleaned again """
        with mock.patch.object(wp, 'LINES_MAX', 3):
            got = self.apply([self.row(call=f'MD4A{i:02d}', name='N') for i in range(5)])
        self.assertEqual(got['dropped'], 2)
        self.apply([self.row(name='Ab\x07cdefghijklmnop', qth='Q\x1b' + 'y' * 50)])
        e = self.ent('MD4AAA')
        self.assertEqual(e.Name, 'Abcdefghijkl')
        self.assertEqual(len(e.QTH), 30)
        self.assertNotIn('\x1b', e.QTH)

    def test_bad_call_makes_no_entry(self):
        """ SECURITY>USERDB-62 SOLL A """
        got = self.apply([self.row(call='MD$X!', name='X'), self.row(call='ABCDEFGHI', name='X')])
        self.assertEqual((got['taken'], got['skipped']), (0, 2))
        self.assertIsNone(self.ent('ABCDEF'))

    def test_b_origin_is_the_echo_mark_never_a_home_origin(self):
        """ SOLL B: B carries the partner as origin (never sent back to it, never as our own value) and never
            counts for the two-partner rule """
        self.apply([self.row(name='Bert', haddr='MD5BBS.#NRW.DEU.EU')], rank='B', partner='MD3PAR')
        self.assertEqual(self.a.db.get_meta('MD4AAA')['name']['origin'], 'MD3PAR')
        self.apply([self.row(haddr='MD5BBS.#NRW.DEU.EU')], partner='MD3TWO')
        self.apply([self.row(haddr='MD6NEW.#BAY.DEU.EU')], partner='MD3TWO')
        self.apply([self.row(haddr='MD6NEW.#BAY.DEU.EU')], rank='B', partner='MD3PAR')
        self.assertEqual(self.ent('MD4AAA').PRmail, 'MD5BBS.#NRW.DEU.EU', 'B confirms nothing')
        records, _m, _r = merge.export_delta(self.a.db, 0, skip_origin='MD3PAR', own_calls=[OWN])
        self.assertFalse([f for r in records for f in r.fields if f.key == 'name'], 'no echo to MD3PAR')

    def test_b_new_entries_bounded(self):
        """ KANN 3 """
        with mock.patch.object(wp, 'B_NEW_MAX', 3):
            got = self.apply([self.row(call=f'MD4B{i:02d}', name='N') for i in range(5)], rank='B')
            self.assertEqual((got['taken'], got['skipped']), (3, 2))
            got = self.apply([self.row(call='MD4B00', qth='Q')], rank='B')
        self.assertEqual(got['taken'], 1, 'a known entry still takes its fields')

    def test_hints_file_bounded_on_load(self):
        """ KANN 2 """
        path = os.path.join(self.tmp, 'h3.json')
        import json
        with open(path, 'w') as f:
            json.dump({f'MD7{i:03d}': [['MD6NEW', 'MD3PAR', NOW + i]] for i in range(30)}, f)
        with mock.patch.object(wp, 'HINTS_MAX', 10):
            self.assertLessEqual(sum(len(v) for v in self.Hints(path).data.values()), 10)
        with mock.patch.object(wp, 'HINT_FILE_MAX', 10), self.assertLogs('', 'WARNING'):
            self.assertEqual(self.Hints(path).data, {})

    def test_never_raises(self):
        with mock.patch.object(self.a.db, 'update', side_effect=RuntimeError('x')), self.assertLogs('', 'ERROR'):
            got = self.apply([self.row(name='X')])
        self.assertIn('error', got)
        self.assertEqual(wp.wp_apply(self.a.db, [1, None], 'W', 'MD3PAR', NOW)['skipped'], 2)
        self.assertEqual(wp.wp_apply(self.a.db, [self.row()], 'U', 'MD3PAR', NOW)['skipped'], 1, 'W or B only')


class Mail(_Db):
    def setUp(self):
        super().setUp()
        self.b = Station(self.tmp, 'b', 'MD2BBB', self.clock)

    def pair(self, key=None, cap='W'):
        self.a.add_partner('MD2BBB', key=key)
        self.b.add_partner(OWN, key=key, cap=cap)

    def part(self, **kw):
        self.put(self.a, 'MD4DDD', name='Dora', qth='Bonn')
        return mail.build_part(self.a.hub, 'MD2BBB', 0)

    def take(self, data, signed=None):
        with mock.patch('UserDB.sync.hub._own_calls', return_value=['MD2BBB']):
            return mail.take_part(self.b.hub, OWN, data, signed)

    def ranks(self, rid):
        return {i.src for i in self.b.hub.review(rid).items}

    def test_part_bounded_uncompressed_text(self):
        self.pair()
        for i in range(300):
            self.put(self.a, f'MD5{i:03d}', name=f'Name{i}', qth='Q' * 30)
        parts, _rev = mail.build_parts(self.a.hub, 'MD2BBB', 0)
        self.assertTrue(1 < len(parts) <= mail.PARTS_MAX)
        for part in parts:
            self.assertLessEqual(len(part), mail.RAW_MAX)
            self.assertNotIn('z', uds1.decode(part).params)
            text = mail.to_text(part)
            self.assertLessEqual(len(text), 5632)
            self.assertTrue(all(len(line) <= 64 for line in text.split('\n')))
            self.assertEqual(mail.from_text(text), part)

    def test_signed_rank_cap_unsigned_c(self):
        self.pair(key=KEY, cap='W')
        rid = self.take(self.part())
        self.assertIsInstance(rid, int, rid)
        self.assertEqual(self.ranks(rid), {'W'})
        b2 = Station(self.tmp, 'c', 'MD2CCC', self.clock)
        self.a.add_partner('MD2CCC')
        b2.add_partner(OWN, cap='W')
        part = mail.build_part(self.a.hub, 'MD2CCC', 0)
        with mock.patch('UserDB.sync.hub._own_calls', return_value=['MD2CCC']):
            rid = mail.take_part(b2.hub, OWN, part)
        self.assertEqual({i.src for i in b2.hub.review(rid).items}, {merge.FILE_CAP})

    def test_bbs_says_unsigned_lowers(self):
        self.pair(key=KEY, cap='W')
        rid = self.take(self.part(), signed=False)
        self.assertEqual(self.ranks(rid), {'C'})

    def test_inner_signature_never_raises_and_marks_audited(self):
        """ BBS>USERDB-14: an old signed UDS1 part in an unsigned NETX frame stays C; 'suspicious' is audited """
        self.pair(key=KEY, cap='W')
        rid = self.take(self.part(), signed=False)
        self.assertEqual(self.ranks(rid), {'C'})
        with mock.patch('UserDB.sync.hub._own_calls', return_value=['MD2BBB']):
            self.clock.t += 120
            rid = mail.take_part(self.b.hub, OWN, self.part(), True, 7, {'gen': 1, 'part': (1, 1),
                                                                        'marks': {'suspicious'}})
        self.assertEqual(self.ranks(rid), {'W'})
        self.assertTrue([a for a in self.b.audit if a[0][1] == 'sync_mail_suspicious'], self.b.audit)

    def test_wrong_key_refused(self):
        self.a.add_partner('MD2BBB', key=KEY)
        self.b.add_partner(OWN, key='ff' * 16)
        self.assertEqual(self.take(self.part()), mail.E_SIGNATURE)

    def test_replay_refused_nothing_changed(self):
        """ MUSS 1 """
        self.pair(key=KEY)
        self.b.partners.set_partner(OWN, 'W', apply_mail_direct=True)
        data = self.part()
        self.assertIsInstance(self.take(data), int)
        self.b.db.update('MD4DDD', {'name': 'Neu'}, 'M', create=True)
        self.assertEqual(self.take(data), mail.E_REPLAY)
        self.assertEqual(self.b.db.get_entry('MD4DDD', add_new=False).Name, 'Neu')
        self.clock.t -= 3600
        old = self.part()
        self.assertEqual(self.take(old), mail.E_REPLAY, 'an older run')

    def test_far_future_part_refused(self):
        """ KANN 1 """
        self.pair(key=KEY)
        self.clock.t += 3 * 86400
        data = self.part()
        self.clock.t -= 3 * 86400
        self.assertEqual(self.take(data), mail.E_FORMAT)

    def test_nothing_written_without_sysop(self):
        self.pair(key=KEY)
        self.take(self.part())
        ent = self.b.db.get_entry('MD4DDD', add_new=False)
        self.assertFalse(ent is not None and getattr(ent, 'Name', '') == 'Dora')
        self.assertTrue(self.b.hub.reviews())

    def test_direct_only_signed(self):
        """ MUSS 2 """
        self.pair()
        self.b.partners.set_partner(OWN, 'W', apply_mail_direct=True)
        self.take(self.part())
        ent = self.b.db.get_entry('MD4DDD', add_new=False)
        self.assertFalse(ent is not None and getattr(ent, 'Name', '') == 'Dora', 'unsigned: always a preview')

    def test_direct_signed_written(self):
        self.pair(key=KEY)
        self.b.partners.set_partner(OWN, 'W', apply_mail_direct=True)
        self.take(self.part())
        self.assertEqual(self.b.db.get_entry('MD4DDD', add_new=False).Name, 'Dora')

    def test_not_partner_and_wrong_sender(self):
        self.a.add_partner('MD2BBB')
        self.assertEqual(self.take(self.part()), mail.E_NOT_PARTNER)
        self.b.add_partner('MD9ZZZ')
        with mock.patch('UserDB.sync.hub._own_calls', return_value=['MD2BBB']):
            self.assertEqual(mail.take_part(self.b.hub, 'MD9ZZZ', self.part()), mail.E_FORMAT)
        self.assertEqual(mail.take_part(self.b.hub, 'MD9ZZZ', 'not base64 !!'), mail.E_FORMAT)

    def test_switch_kept_and_default_off(self):
        self.b.add_partner(OWN)
        self.assertFalse(self.b.partners.get(OWN)['apply_mail_direct'])
        self.b.partners.set_partner(OWN, 'W', apply_mail_direct=True)
        from UserDB.sync.keys import SyncPartners
        self.assertTrue(SyncPartners(self.b.partners.path).get(OWN)['apply_mail_direct'])
        self.b.partners.set_partner(OWN, 'C')
        self.assertTrue(self.b.partners.get(OWN)['apply_mail_direct'], 'None keeps it')


if __name__ == '__main__':
    unittest.main()
