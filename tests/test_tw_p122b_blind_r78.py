"""
    DEV-Testwache R78 (KOORDINATION>TESTWACHE-110): the rest of PRIO 122 blind, from doc/protokolle/bbs_netx.md
    2.5 / 3.7 / 3.8 / 6.4 and the names of doc/protokolle/userdb_sync_testschnittstelle.md (section PRIO 122) only.
    Red until built: behind POPT_FUNK_TW_P122_OPEN (as test_tw_p122_blind_r78).

    AxipOptIn   field A at the sender: only after the opt-in, only in records of the own calls with origin '',
                checked before sending (no private / loopback / link-local / CGNAT / multicast / IPv6 literal,
                port 1-65535); never a received A; key matches leaks.ADDR_KEY.
    RuleI       infra_kind by own configuration / observation; never SYSOP, never a user; G only for
                infrastructure; APRS thresholds 3 sources on 2 days, users that logged in excluded.
    WpRows      3.8: 'On <yymmdd> <CALL>/U @ <home H> zip <zip|?> <name|?> <qth|?>', only own users, only source
                U/M, name <= 12, QTH <= 30, 7 bit, at most 100 lines a call, cursor.
    MailParts   3.7: one UDS1 DATA part <= 6 KiB, uncompressed, signed with a partner key; rank signed = the
                partner's cap (default W), unsigned = C; nothing written without the sysop unless
                apply_mail_direct (default off).
    Not yet: WP sending per partner Off/On/Auto and the rank of WP bulletins (after the spec update of DEV-BBS,
    KOORDINATION>TESTWACHE-109).
    Calls MD<n>xxx; names example.net; addresses RFC 1918 / 5737 / 2001:db8::/32; ports 10093+n.
"""
import os
import re
import unittest

from cfg_tmpdir import TmpDataDirMixin
import UserDB.UserDBmain, userdb_boot  # noqa: F401,E401  the USER_DB singleton loads here, not in a temp dir
from UserDB.sync import merge, uds1
from uds1_hub_link import Clock, Station

OPEN = bool(os.environ.get('POPT_FUNK_TW_P122_OPEN'))
APRS_S3B = bool(os.environ.get('POPT_FUNK_TW_P122_S3B'))
WHY_S3B = ('TW-P122b: APRS counts (MIN_SOURCES 3 / MIN_DAYS 2) only with P122 S3b (Security 761 MUSS 2, '
           'KOORDINATION>TESTWACHE-138); POPT_FUNK_TW_P122_S3B=1 runs it')
WHY = 'TW-P122 (DEV-UserDB, PRIO 122 in the build): blind tests, red until built; POPT_FUNK_TW_P122_OPEN=1 runs them'
HOST = 'bbs.example.net:10093'
BAD = ('10.0.0.5:10093', '172.16.1.1:10093', '127.0.0.1:10093', '169.254.1.1:10093', '100.64.0.1:10093',
       '224.0.0.1:10093', '[2001:db8::1]:10093', '2001:db8::1', 'bbs.example.net', 'bbs.example.net:0',
       'bbs.example.net:65536', 'bbs.example.net:abc', '')


class _Db(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.clock = Clock()
        self.tmp = self.tmp_data_dir if hasattr(self, 'tmp_data_dir') else os.getcwd()
        self.a = Station(self.tmp, 'a', 'MD1AAA', self.clock)

    def put(self, st, call, src='U', **fields):
        return st.db.update(call, fields, src, ts=int(self.clock()) - 100, create=True)


def _values(records, call=None):
    return [(r.call, f.key, f.value, f.origin) for r in records if call is None or r.call == call for f in r.fields]


# ---------------------------------------------------------------------------------------------------- A, sender
@unittest.skipUnless(OPEN, WHY)
class AxipOptIn(_Db):
    def test_check_and_takes(self):
        from UserDB.sync import axip_pub
        self.assertEqual(axip_pub.check(HOST), HOST)
        for value in BAD:
            self.assertIsNone(axip_pub.check(value), value)
        self.assertTrue(axip_pub.takes('MD2BBB', 'MD2BBB', '', 0))
        self.assertTrue(axip_pub.takes('MD2BBB', 'MD2BBB', 'MD2BBB', 0))
        self.assertFalse(axip_pub.takes('MD4DDD', 'MD2BBB', '', 0), 'another call')
        self.assertFalse(axip_pub.takes('MD2BBB', 'MD2BBB', '', 1), 'hops > 0')
        self.assertFalse(axip_pub.takes('MD2BBB', 'MD2BBB', 'MD5EEE', 0), 'another origin')

    def test_key_matches_addr_key(self):
        from core.ui_port.leaks import ADDR_KEY
        for key in ('axip_reported', 'AXIP_reported'):
            self.assertTrue(ADDR_KEY.search(key), key)

    def test_default_off_nothing_sent(self):
        self.put(self.a, 'MD1AAA', name='Anna')
        records, _more, _rev = merge.export_delta(self.a.db, 0, own_calls=['MD1AAA'])
        self.assertFalse([v for v in _values(records) if v[1] == 'axip_reported'], 'no opt-in: no A')

    def test_opt_in_own_record_only(self):
        self.put(self.a, 'MD1AAA', src='M', name='Anna', axip_reported=HOST)
        self.put(self.a, 'MD4DDD', name='Dora')
        records, _more, _rev = merge.export_delta(self.a.db, 0, own_calls=['MD1AAA'])
        got = [v for v in _values(records) if v[1] == 'axip_reported']
        self.assertEqual([(c, val) for c, _k, val, _o in got], [('MD1AAA', HOST)])
        self.assertEqual(got[0][3], '', "origin '' (the sender itself)")

    def test_without_own_calls_never(self):
        self.put(self.a, 'MD1AAA', src='M', axip_reported=HOST)
        records, _more, _rev = merge.export_delta(self.a.db, 0)
        self.assertFalse([v for v in _values(records) if v[1] == 'axip_reported'])

    def test_received_a_never_sent_on(self):
        self.a.db.update('MD2BBB', {'axip_reported': HOST}, 'W', ts=int(self.clock()) - 100, origin='MD2BBB',
                         create=True)
        records, _more, _rev = merge.export_delta(self.a.db, 0, own_calls=['MD1AAA'])
        self.assertFalse([v for v in _values(records) if 'example.net' in str(v[2])], 'reported A never relayed')

    def test_bad_own_address_not_sent(self):
        for value in BAD[:-1]:
            with self.subTest(value=value):
                self.a.db.update('MD1AAA', {'axip_reported': value}, 'M', ts=int(self.clock()), create=True)
                records, _more, _rev = merge.export_delta(self.a.db, 0, own_calls=['MD1AAA'])
                sent = [v[2] for v in _values(records) if v[1] == 'axip_reported']
                self.assertNotIn(value, sent, f'{value}: checked before sending')
                self.clock.t += 60


# ---------------------------------------------------------------------------------------------------- rule I, G
@unittest.skipUnless(OPEN, WHY)
class RuleI(unittest.TestCase):
    def sources(self, **kw):
        from UserDB.sync import infra
        return infra.Sources(**kw)

    def kind(self, call, **kw):
        from UserDB.sync import infra
        return infra.infra_kind(call, self.sources(**kw))

    def test_kinds_from_own_configuration(self):
        self.assertEqual(self.kind('MD3BBS', partners=['MD3BBS']), 'BBS')
        self.assertEqual(self.kind('MD3NOD', netrom_neighbours=['MD3NOD']), 'NODE')
        self.assertEqual(self.kind('MD3DIG', own_path_digis=['MD3DIG']), 'DIGI')
        self.assertEqual(self.kind('MD3BOX', sysop_types={'MD3BOX': 'BBS'}), 'BBS')
        self.assertEqual(self.kind('MD3NO2', sysop_types={'MD3NO2': 'NODE'}), 'NODE')

    def test_never_sysop_never_user(self):
        self.assertIsNone(self.kind('MD7SYS', sysop_types={'MD7SYS': 'SYSOP'}), 'type SYSOP')
        self.assertIsNone(self.kind('MD9USR'), 'a user with no source')
        self.assertIsNone(self.kind('MD9USR', partners=['MD3BBS'], netrom_neighbours=['MD3NOD']))

    def test_g_only_for_infrastructure(self):
        from UserDB.sync import infra
        days = {'MD3BBS': '261227', 'MD9USR': '261227'}
        src = self.sources(partners=['MD3BBS'])
        self.assertEqual(infra.last_heard('MD9USR', src, days), '', 'a user: no G')
        g = infra.last_heard('MD3BBS', src, days)
        self.assertRegex(g, r'^\d{6}$', 'infrastructure: YYMMDD')

    @unittest.skipUnless(APRS_S3B, WHY_S3B)
    def test_aprs_thresholds(self):
        from UserDB.sync import infra
        self.assertEqual((infra.AprsSeen.MIN_SOURCES, infra.AprsSeen.MIN_DAYS), (3, 2))
        seen = infra.AprsSeen()
        for src, day in (('MD2AAA', '261226'), ('MD2BBB', '261227')):
            seen.note('APRS-DIGI', 'MD8DIG', src, day)
        self.assertEqual(seen.counts('APRS-DIGI', 'MD8DIG'), (2, 2))
        self.assertIsNone(infra.infra_kind('MD8DIG', infra.Sources(aprs=seen)), '2 sources: not yet')
        seen.note('APRS-DIGI', 'MD8DIG', 'MD2CCC', '261227')
        self.assertEqual(infra.infra_kind('MD8DIG', infra.Sources(aprs=seen)), 'APRS-DIGI', '3 sources, 2 days')
        self.assertIsNone(infra.infra_kind('MD8DIG', infra.Sources(aprs=seen, user_logins=['MD8DIG'])),
                          'a call that logged in as a user never counts as observed APRS digi')

    def test_aprs_one_day_not_enough(self):
        from UserDB.sync import infra
        seen = infra.AprsSeen()
        for src in ('MD2AAA', 'MD2BBB', 'MD2CCC', 'MD2DDD'):
            seen.note('IGATE', 'MD8IGT', src, '261227')
        self.assertIsNone(infra.infra_kind('MD8IGT', infra.Sources(aprs=seen)), 'all on one day: not yet')


# ---------------------------------------------------------------------------------------------------- WP lines
WP_LINE = re.compile(r'^On (\d{6}) ([A-Z0-9]{1,6})/U @ (\S+) zip (\S+) (\S+) (.+)$')


@unittest.skipUnless(OPEN, WHY)
class WpRows(_Db):
    OWN = 'MD1BOX'

    def rows(self, since=0, limit=100):
        from UserDB.sync import wp_rows
        return wp_rows.rows(self.a.db, self.OWN, since, limit=limit)

    def test_line_format_own_users_only(self):
        self.put(self.a, 'MD2AAA', name='Alexandermaximilian', qth='Ober' + 'x' * 40, zip='12345',
                 home_bbs='MD1BOX.#NRW.DEU.EU')
        self.put(self.a, 'MD2BBB', name='Berta', home_bbs='MD6OTH.#BAY.DEU.EU')
        lines, _cursor = self.rows()
        self.assertEqual(len(lines), 1, f'only users of the own box: {lines}')
        m = WP_LINE.match(lines[0])
        self.assertIsNotNone(m, lines[0])
        self.assertEqual(m.group(2), 'MD2AAA')
        self.assertTrue(m.group(3).startswith('MD1BOX'), 'home H address')
        self.assertEqual(m.group(4), '12345')
        self.assertLessEqual(len(m.group(5)), 12, 'name <= 12')
        self.assertLessEqual(len(m.group(6)), 30, 'QTH <= 30')
        self.assertNotIn('/G', lines[0])
        self.assertNotIn('/I', lines[0])

    def test_missing_fields_question_mark_and_7bit(self):
        self.put(self.a, 'MD2CCC', name='Jürgen', home_bbs='MD1BOX.#NRW.DEU.EU')
        lines, _cursor = self.rows()
        m = WP_LINE.match(lines[0])
        self.assertIsNotNone(m, lines[0])
        self.assertEqual(m.group(4), '?', 'no zip')
        self.assertEqual(m.group(6), '?', 'no QTH')
        self.assertTrue(all(ord(ch) < 128 for ch in lines[0]), f'7-bit ASCII: {lines[0]!r}')

    def test_only_fields_of_source_u_or_m(self):
        self.put(self.a, 'MD2DDD', src='W', name='Fromsync', home_bbs='MD1BOX.#NRW.DEU.EU')
        self.put(self.a, 'MD2DDD', src='U', qth='Bonn')
        lines, _cursor = self.rows()
        for line in lines:
            self.assertNotIn('Fromsync', line, 'a name from another station (source W) is never sent as /U')

    def test_100_lines_and_cursor(self):
        for i in range(150):
            self.put(self.a, f'MD{2 + i % 7}W{i:02d}'[:6] if i < 100 else f'MD9X{i - 100:02d}', name=f'N{i}',
                     home_bbs='MD1BOX.#NRW.DEU.EU')
            self.clock.t += 1
        lines, cursor = self.rows()
        self.assertEqual(len(lines), 100, 'at most 100 lines')
        rest, cursor2 = self.rows(since=cursor)
        self.assertTrue(0 < len(rest) <= 50, 'the rest after the cursor')
        self.assertFalse(set(lines) & set(rest), 'nothing twice')
        again, _ = self.rows(since=cursor2)
        self.assertEqual(again, [], 'nothing new after the cursor')


# ---------------------------------------------------------------------------------------------------- mail parts
KEY = '00112233445566778899aabbccddeeff'


@unittest.skipUnless(OPEN, WHY)
class MailParts(_Db):
    def setUp(self):
        super().setUp()
        self.b = Station(self.tmp, 'b', 'MD2BBB', self.clock)

    def pair(self, key=None, cap='W'):
        self.a.add_partner('MD2BBB', key=key)
        self.b.add_partner('MD1AAA', key=key, cap=cap)

    def part(self):
        from UserDB.sync import mail
        self.put(self.a, 'MD4DDD', name='Dora', qth='Bonn')
        return mail.build_part(self.a.hub, 'MD2BBB', 0)

    def take(self, data):
        from UserDB.sync import mail
        return mail.take_part(self.b.hub, 'MD1AAA', data)

    def test_part_bounded_uncompressed(self):
        from UserDB.sync import mail
        self.pair()
        for i in range(300):
            self.put(self.a, f'MD5{i:03d}'[:6], name=f'Name{i}', qth='Q' * 30)
        data = mail.build_part(self.a.hub, 'MD2BBB', 0)
        self.assertLessEqual(len(data), 6 * 1024, 'one part <= 6 KiB')
        msg = uds1.decode(data)
        self.assertEqual(msg.kind, 'DATA')
        self.assertNotIn('z', msg.params, 'uncompressed')

    def test_signed_with_partner_key(self):
        self.pair(key=KEY)
        msg = uds1.decode(self.part(), key=bytes.fromhex(KEY), need_signature=True)
        self.assertTrue(msg.signed)

    def ranks(self, review):
        items = self.b.preview_items(review)
        self.assertTrue(items, 'a preview')
        return {getattr(i, 'src', None) for i in items}

    def test_signed_rank_is_partner_cap(self):
        self.pair(key=KEY, cap='W')
        review = self.take(self.part())
        self.assertIsInstance(review, int, review)
        self.assertEqual(self.ranks(review), {'W'})

    def test_unsigned_rank_c(self):
        self.pair()
        review = self.take(self.part())
        self.assertIsInstance(review, int, review)
        self.assertEqual(self.ranks(review), {merge.FILE_CAP})
        self.assertEqual(merge.FILE_CAP, 'C')

    def test_nothing_written_without_sysop(self):
        self.pair(key=KEY)
        self.take(self.part())
        ent = self.b.db.get_entry('MD4DDD', add_new=False)
        self.assertFalse(ent is not None and getattr(ent, 'Name', '') == 'Dora', 'preview only (default off)')
        self.assertTrue(self.b.previews())

    def test_apply_mail_direct(self):
        self.pair(key=KEY)
        self.b.partners.set_partner('MD1AAA', 'W', apply_mail_direct=True)
        self.take(self.part())
        ent = self.b.db.get_entry('MD4DDD', add_new=False)
        self.assertEqual(getattr(ent, 'Name', None), 'Dora', 'apply_mail_direct: written at once')


if __name__ == '__main__':
    unittest.main()
