"""PRIO 9: MAIL beacon in the format of FBB BEACONx.SYS (bbs/bbs_mail_beacon.py). Invented calls."""
import time
import unittest
from unittest import mock

from bbs import bbs_mail_beacon as mb

NOW = time.struct_time((2026, 12, 20, 18, 5, 0, 6, 354, 0))
VALUES = {'O': 'MD1BBS', 'c': 'Musterstadt', 'N': 42}


class TestParse(unittest.TestCase):
    def test_fbb_manual_example(self):
        res = mb.parse_beacon_file('%15\n! MAIL v MD9DIG\n$d $T <<< Mailbox $O $c >>> $N active messages.\n'
                                   'Messages for$W$Q\n')
        self.assertEqual(res['interval'], 15)
        self.assertEqual(res['paths'], [('MAIL', ['MD9DIG'])])
        self.assertEqual(res['body'], '$d $T <<< Mailbox $O $c >>> $N active messages.\rMessages for$W$Q\r')

    def test_paths(self):
        res = mb.parse_beacon_file('! MAIL VIA MD9DIG-3,MD8DIG\n! MAILS\nx')
        self.assertEqual(res['paths'], [('MAIL', ['MD9DIG-3', 'MD8DIG']), ('MAILS', [])])
        self.assertEqual(res['body'], 'x')
        self.assertEqual(mb.parse_beacon_file('Text\n')['paths'], [('MAIL', [])])          # default MAIL
        self.assertEqual(mb.parse_beacon_file('Text\n')['interval'], 15)
        self.assertEqual(mb.parse_path(' mail v md9dig-16'), ('MAIL', ['MD9DIG']))         # SSID > 15 ignored

    def test_crlf_file(self):
        self.assertEqual(mb.parse_beacon_file('%30\r\nA\r\nB')['body'], 'A\rB')


class TestRotation(unittest.TestCase):
    def test_empty_is_none(self):
        self.assertEqual(mb.CallRotation().take([]), ' None')

    def test_sorted_unique_and_rotating(self):
        rot = mb.CallRotation()
        calls = ['MD3CCC', 'md1aaa', 'MD2BBB', 'MD1AAA', 'MD4DDD', 'MD5EEE']
        self.assertEqual(rot.take(calls, 2), ' MD1AAA MD2BBB')
        self.assertEqual(rot.take(calls, 2), ' MD3CCC MD4DDD')
        self.assertEqual(rot.take(calls, 2), ' MD5EEE MD1AAA')            # goes round
        self.assertEqual(rot.take(calls, 20), ' MD2BBB MD3CCC MD4DDD MD5EEE MD1AAA')   # each call once

    def test_call_gone(self):
        rot = mb.CallRotation()
        rot.take(['MD1AAA', 'MD2BBB'], 1)
        self.assertEqual(rot.take(['MD3CCC'], 1), ' MD3CCC')


class TestRender(unittest.TestCase):
    def test_variables(self):
        out = mb.render('$d $T <<< Mailbox $O $c >>> $N active messages.\rMessages for$W$Q\r',
                        dict(VALUES, Q=' MD2ABC MD3DEF'), now=NOW)
        self.assertEqual(out, '20-Dec 18:05 <<< Mailbox MD1BBS Musterstadt >>> 42 active messages.\r'
                              'Messages for\r MD2ABC MD3DEF\r')

    def test_time_is_utc(self):
        """ R37 (TESTBBS>BBS-25): $d $T in UTC like FBB, also when the local zone differs """
        stamp = 1_798_000_000.0                        # 2026-12-23 ... UTC
        utc = time.gmtime(stamp)
        with mock.patch.object(mb.time, 'gmtime', return_value=utc), \
                mock.patch.object(mb.time, 'localtime', return_value=time.localtime(stamp + 3600)):
            self.assertEqual(mb.render('$d $T', {}), f"{utc.tm_mday:02d}-Dec {utc.tm_hour:02d}:{utc.tm_min:02d}")

    def test_unknown_variable_stays(self):
        self.assertEqual(mb.render('a $Z b $', {}, now=NOW), 'a $Z b $')


class TestFrames(unittest.TestCase):
    def test_hard_cut_at_paclen(self):
        frames = mb.split_frames('x' * 300, 128)
        self.assertEqual([len(f) for f in frames], [128, 128, 44])
        self.assertEqual([len(f) for f in mb.split_frames('x' * 10, 5000)], [10])    # max 256
        self.assertEqual(mb.split_frames('x' * 40, 10)[0], b'x' * 30)               # min 30

    def test_latin1_like_fbb_bytes(self):
        """ Review R17b NIT: FBB sends the bytes of the file; Latin-1 keeps umlauts, other chars -> '?'. """
        self.assertEqual(mb.split_frames('Müller', 128), [b'M\xfcller'])
        self.assertEqual(mb.split_frames('MD1 \u20ac', 128), [b'MD1 ?'])
        self.assertEqual(mb.split_frames('Müller', 128, encoding='ascii'), [b'M?ller'])


class TestReviewNits(unittest.TestCase):
    def test_min_interval(self):
        self.assertEqual(mb.parse_beacon_file('%0\nText\n')['interval'], 0)            # E6: off like FBB
        self.assertEqual(mb.parse_beacon_file('%1\nText\n')['interval'], mb.MIN_INTERVAL_MIN)
        self.assertEqual(mb.parse_beacon_file('%30\nText\n')['interval'], 30)

    def test_path_after_text_gives_mail_plus_path(self):
        res = mb.parse_beacon_file('Text\n! MAILS v MD9DIG\n')
        self.assertEqual(res['paths'], [('MAIL', []), ('MAILS', ['MD9DIG'])])
        res = mb.parse_beacon_file('! MAILS\nText\n')
        self.assertEqual(res['paths'], [('MAILS', [])])

    def test_percent_variables(self):
        vals = {'%O': 'MD2SYS', '%R': 'MD1BBS.#TST.DEU.EU'}
        self.assertEqual(mb.render('100%% %O %R %M', vals), '100% MD2SYS MD1BBS.#TST.DEU.EU %M')
        self.assertEqual(mb.render('%O', {}), '%O')                   # not known: stays


class TestCallsFromRows(unittest.TestCase):
    NOW = __import__('datetime').datetime(2026, 12, 21, 12, 0, 0)

    def row(self, bid, to_call, to_bbs='MD1BBS.#TST.DEU.EU', new=1, flag='IN', frm='MD5ABC'):
        return (1, bid, frm, 'MD5BBS', to_call, to_bbs, 'Subj', '261221/1100', new, flag)

    def test_notice_of_the_box_itself_not_listed(self):
        """ R37 (TESTBBS>BBS-25): '*** new user ***' from the own BBS call to the sysop is no mail for $Q """
        rows = [self.row('S1', 'MD7SYP', frm='MD1BBS'), self.row('S2', 'MD8NEW', frm='md1bbs-1'),
                self.row('S3', 'MD7SYP', frm='MD5ABC')]
        self.assertEqual(mb.beacon_calls_from_rows(rows, {}, 'MD1BBS', now=self.NOW), ['MD7SYP'])
        self.assertEqual(mb.beacon_calls_from_rows(rows[:2], {}, 'MD1BBS', now=self.NOW), [])

    def test_rules_like_fbb_ins_iliste(self):
        rows = [self.row('B1', 'MD3USR'), self.row('B2', 'md4usr-2', to_bbs=''),
                self.row('B3', 'MD6USR', new=0),                          # read
                self.row('B4', 'MD7USR', flag='H'),                       # held
                self.row('B5', 'WP'),                                     # WP
                self.row('B6', 'MD8USR', to_bbs='MD9BBS.#X.DEU.EU'),      # for another BBS
                self.row('B7', 'MD2OLD'),                                 # too old
                self.row('B8', 'MD3USR')]                                 # second mail: once
        rx = {'B7': '2026-12-10 08:00:00', 'B1': '2026-12-21 11:00:00'}
        self.assertEqual(mb.beacon_calls_from_rows(rows, rx, 'MD1BBS', 7, now=self.NOW),
                         ['MD3USR', 'MD4USR'])

    def test_bad_rows_skipped(self):
        self.assertEqual(mb.beacon_calls_from_rows([None, (1, 2)], {}, 'MD1BBS', now=self.NOW), [])


class TestSendTimerAndWatch(unittest.TestCase):
    def test_send_timer(self):
        t = mb.SendTimer()
        self.assertFalse(t.due(1, 30, 0))                 # first one an interval after start
        self.assertFalse(t.due(1, 30, 30 * 60 - 1))
        self.assertTrue(t.due(1, 30, 30 * 60))
        self.assertFalse(t.due(1, 30, 30 * 60 + 5))
        self.assertFalse(t.due(2, 1, 0))
        self.assertFalse(t.due(2, 1, 5 * 60))             # 1 min -> at least MIN_INTERVAL_MIN
        self.assertTrue(t.due(2, 1, mb.MIN_INTERVAL_MIN * 60))
        t.forget([1])
        self.assertFalse(t.due(2, 30, 10 ** 6))           # port 2 forgotten: starts again

    def test_watch_once_until_gone(self):
        w = mb.BeaconWatch()
        own = ['MD3USR-2', 'MD4USR']
        self.assertEqual(w.on_beacon('MD1BBS', ['MD3USR', 'MD9XYZ'], own, 0.0), ['MD3USR'])
        self.assertEqual(w.on_beacon('MD1BBS', ['MD3USR'], own, 10.0), [])                 # once
        self.assertEqual(w.on_beacon('MD2BBS', ['MD3USR'], own, 20.0), ['MD3USR'])         # other BBS
        self.assertEqual(w.on_beacon('MD1BBS', [], own, 30.0), [])                         # gone
        gap = mb.BeaconWatch.NOTE_GAP_S
        self.assertEqual(w.on_beacon('MD1BBS', ['MD3USR', 'MD4USR'], own, gap), ['MD3USR', 'MD4USR'])

    def test_watch_note_gap_n1(self):
        """ N1: a faked empty list in between gives at most one note per (bbs, call) and hour """
        w, own, gap = mb.BeaconWatch(), ['MD3USR'], mb.BeaconWatch.NOTE_GAP_S
        notes = []
        for n in range(120):                                # every 30 s for an hour: list, empty, list ...
            notes += w.on_beacon('MD1BBS', ['MD3USR'] if n % 2 == 0 else [], own, n * 30.0)
        self.assertEqual(notes, ['MD3USR'])
        self.assertEqual(w.on_beacon('MD1BBS', [], own, gap + 10), [])
        self.assertEqual(w.on_beacon('MD1BBS', ['MD3USR'], own, gap + 20), ['MD3USR'])

    def test_watch_bounded_s3(self):
        w, own = mb.BeaconWatch(), ['MD3USR']
        for n in range(1000):                               # many senders, most without our call
            w.on_beacon(f'MD{n % 10}B{n:03d}', ['MD9XYZ'], own, float(n))
        self.assertEqual(w._listed, {})                     # nothing of ours: nothing kept
        for n in range(mb.BeaconWatch.MAX_BBS + 50):
            w.on_beacon(f'MD{n % 10}B{n:03d}', ['MD3USR'], own, 2000.0 + n)
        self.assertEqual(len(w._listed), mb.BeaconWatch.MAX_BBS)
        self.assertIn('MD9B249', w._listed)                 # the newest stay
        self.assertNotIn('MD0B000', w._listed)
        self.assertEqual(len(w._noted), mb.BeaconWatch.MAX_BBS)    # hard cap, also within the hour
        self.assertIn(('MD9B249', 'MD3USR'), w._noted)
        w.on_beacon('MD1XXX', ['MD3USR'], own, 2000.0 + 10 * mb.BeaconWatch.NOTE_GAP_S)
        self.assertEqual(len(w._noted), 1)                  # old notes forgotten once there are many

    def test_call_word_ascii_only_s1(self):
        for word in ('MD2ABC-\xb2', 'MD\xb2ABC', 'MD2\xc4BC', 'MD2ABC-\u0661', 'MD2ABC-16', 'MD2ABC-', 'md2abc'):
            with self.subTest(word=word):
                self.assertEqual(mb._call_word(word), '')
        self.assertEqual(mb.beacon_calls('Mail for MD2ABC-\xb2 MD3USR'), [])            # list ends at the bad word
        self.assertEqual(mb.beacon_calls('Mail for MD3USR MD2ABC-15'), ['MD2ABC', 'MD3USR'])

    def test_has_call_list(self):
        self.assertTrue(mb.has_call_list('Messages for None'))
        self.assertFalse(mb.has_call_list(' MD3USR MD4USR'))


class TestBuild(unittest.TestCase):
    def test_default_template(self):
        rot = mb.CallRotation()
        paths, frames = mb.build_beacon('', ['MD2ABC', 'MD3DEF'], VALUES, rot, now=NOW)
        self.assertEqual(paths, [('MAIL', [])])
        self.assertEqual(b''.join(frames), b'20-Dec 18:05 <<< Mailbox MD1BBS Musterstadt >>> 42 active messages.'
                                           b'\rMessages for\r MD2ABC MD3DEF\r')

    def test_empty_list(self):
        rot = mb.CallRotation()
        self.assertEqual(mb.build_beacon('', [], VALUES, rot, now=NOW)[1], [])          # nothing to send
        frames = mb.build_beacon('', [], VALUES, rot, send_if_empty=True, now=NOW)[1]
        self.assertTrue(b''.join(frames).endswith(b'Messages for\r None\r'))           # like FBB

    def test_many_calls_several_frames(self):
        calls = [f'MD{i % 10}X{chr(65 + i // 10)}{chr(65 + i % 26)}' for i in range(40)]
        rot = mb.CallRotation()
        _, frames = mb.build_beacon('Messages for$W$Q', calls, VALUES, rot, max_calls=20, paclen=64, now=NOW)
        data = b''.join(frames)
        self.assertEqual(data.count(b' MD'), 20)
        self.assertTrue(all(len(f) <= 64 for f in frames))


class TestReceive(unittest.TestCase):
    def test_fbb_beacon(self):
        text = '20-Dec 18:05 <<< Mailbox MD1BBS Musterstadt >>> 42 active messages.\rMessages for\r MD2ABC MD3DEF-5\r'
        self.assertEqual(mb.beacon_calls(text), ['MD2ABC', 'MD3DEF'])

    def test_other_forms(self):
        self.assertEqual(mb.beacon_calls('Mail for: md4xyz, MD5UVW'), ['MD4XYZ', 'MD5UVW'])
        self.assertEqual(mb.beacon_calls('Messages for\r None\r'), [])
        self.assertEqual(mb.beacon_calls('Hallo Welt MD2ABC'), [])                        # no list head

    def test_own_output_roundtrip(self):
        rot = mb.CallRotation()
        _, frames = mb.build_beacon('', ['MD2ABC', 'MD7QRS'], VALUES, rot, now=NOW)
        self.assertEqual(mb.beacon_calls(b''.join(frames).decode()), ['MD2ABC', 'MD7QRS'])


class TestFwdTrigger(unittest.TestCase):
    def test_random_delay_in_range_and_gap(self):
        import random
        trig = mb.FwdTrigger(rng=random.Random(1))
        self.assertTrue(trig.on_beacon('md7box', 1000.0, 60, 600))
        at = trig.pending()['MD7BOX']
        self.assertTrue(1060.0 <= at <= 1600.0)
        self.assertFalse(trig.on_beacon('MD7BOX', 1010.0))                 # already planned
        self.assertEqual(trig.due(at - 1), [])
        self.assertEqual(trig.due(at), ['MD7BOX'])
        self.assertEqual(trig.due(at + 1), [])                              # only once
        self.assertFalse(trig.on_beacon('MD7BOX', at + 14 * 60))            # min. 15 min gap
        self.assertTrue(trig.on_beacon('MD7BOX', at + 15 * 60))

    def test_spread_over_stations(self):
        import random
        trig = mb.FwdTrigger(rng=random.Random(2))
        for i in range(20):
            trig.on_beacon(f'MD{i % 10}BX{i}', 0.0, 0, 900)
        times = sorted(trig.pending().values())
        self.assertGreater(times[-1] - times[0], 300)                       # not all at once

    def test_swapped_and_negative_range(self):
        trig = mb.FwdTrigger()
        trig.on_beacon('MD7BOX', 0.0, 300, 60)
        self.assertTrue(60 <= trig.pending()['MD7BOX'] <= 300)
        trig2 = mb.FwdTrigger()
        trig2.on_beacon('MD7BOX', 0.0, -5, -1)
        self.assertEqual(trig2.pending()['MD7BOX'], 0.0)


class TestFbbLikeE6E8(unittest.TestCase):
    """ CONVERSE>BBS-5 (decided by the coordination): %0 = off, $$ = $, $D $H $L $V like FBB """

    def test_e6_percent_zero_sends_nothing(self):
        paths, frames = mb.build_beacon('%0\n! MAIL\nMessages for$Q\n', ['MD2ABC'], VALUES, mb.CallRotation(),
                                        send_if_empty=True, now=NOW)
        self.assertEqual((paths, frames), ([('MAIL', [])], []))

    def test_e7_double_dollar(self):
        self.assertEqual(mb.render('$$Q costs $$5', {'Q': 'x'}, now=NOW), '$Q costs $5')

    def test_e8_variables(self):
        out = mb.render('$D $H $L $V', dict(VALUES, L=4711, V='MD1BBS'), now=NOW)
        self.assertEqual(out, '261220 18:05 4711 MD1BBS')

    def test_e8_others_stay(self):
        self.assertEqual(mb.render('$X $h $l', {}, now=NOW), '$X $h $l')


if __name__ == '__main__':
    unittest.main()
