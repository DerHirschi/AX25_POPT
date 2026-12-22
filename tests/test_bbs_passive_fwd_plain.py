"""
Passive forward stage 1b (PRIO 57, bbs/bbs_passive_fwd.py): plain ASCII W0RLI/MBL forward heard between two
listed stations ('SP/SB ... $BID', OK/NO, subject and text up to ^Z or /EX). Calls are free inventions (MD<n>xxx).
"""
import unittest

from tests.test_bbs_passive_fwd import A, B, OWN, Air, Base, FakeBBS, mail_text, pf

SID_MBL = b'[MBL-5.14-BFHM$]\r'          # no FBB pair 'F' on both sides -> W0RLI
SID_W = b'[PoPT-2.0-HM$]\r'
SID_FBB = b'[FBB-7.0.10-ABFHMRX$]\r'


def plain(subject, bid, body=b'line\r' * 3, end=b'\x1a\r'):
    return subject + b'\r' + mail_text(bid, body) + end


class TestPlainTake(Base):

    def exchange(self, items, sid_a=SID_MBL, sid_b=SID_W, lose=(), air=None):
        """ items: (send command, answer, text or b'') in turn; B prompts, A sends """
        air = air or Air()
        air.sabm()
        air.send(B, sid_b + b'MD3BBB BBS>\r')
        air.send(A, sid_a)
        for n, (cmd, answer, text) in enumerate(items):
            air.send(A, cmd + b'\r')
            air.send(B, answer + b'\r')
            if text:
                air.send(A, text, lose=lose if n == 0 else ())
            air.send(B, b'>\r')
        air.send(A, b'*** Done\r')
        air.disc()
        return air

    def test_private_mail_taken_and_held(self):
        bid = b'201_MD2AAA'
        air = self.exchange([(b'SP MD6USR @ ' + OWN.encode() + b' < MD5USR $' + bid, b'OK',
                              plain(b'Hello', bid, b'x' * 9000))])
        bbs, p = self.run_air(air)
        self.assertEqual([(m['bid'], m['flag']) for m in bbs.inserted], [('201_MD2AAA', 'H')])
        msg = bbs.inserted[0]
        self.assertEqual(msg['receiver'], 'MD6USR')
        self.assertEqual(msg['sender'], 'MD5USR')
        self.assertEqual(msg['fwd_path'], [])
        self.assertIn(b'x' * 100, msg['msg'])           # longer than MAIL_SLACK: a text mail has no size
        self.assertEqual((p.stats().get('rx_P'), p.stats().get('rx_plain')), (1, 1))

    def test_bulletin_held_ex_end_and_two_mails(self):
        """ R37: text without checksum is held, a bulletin too; /EX ends a mail like ^Z; NO sends no text """
        air = self.exchange([(b'SB TEST @ WW < MD5USR $202_MD2AAA', b'OK', plain(b'One', b'202_MD2AAA', end=b'/EX\r')),
                             (b'SB TEST @ WW < MD5USR $203_MD2AAA', b'NO', b''),
                             (b'SB TEST @ WW < MD5USR $204_MD2AAA', b'ok', plain(b'Two', b'204_MD2AAA'))])
        bbs, _p = self.run_air(air)
        self.assertEqual([(m['bid'], m['flag']) for m in bbs.inserted], [('202_MD2AAA', 'H'), ('204_MD2AAA', 'H')])
        self.assertEqual(bbs.inserted[1]['subject'], 'Two')

    def test_not_for_us_and_known_skipped_stream_stays_in_step(self):
        bbs = FakeBBS(have={'206_MD2AAA'})
        air = self.exchange([(b'SP MD7XYZ @ MD9BBS < MD5USR $205_MD2AAA', b'OK', plain(b'Far', b'205_MD2AAA')),
                             (b'SB TEST @ WW < MD5USR $206_MD2AAA', b'OK', plain(b'Have', b'206_MD2AAA')),
                             (b'SB TEST @ WW < MD5USR $207_MD2AAA', b'OK', plain(b'New', b'207_MD2AAA'))])
        self.run_air(air, bbs)
        self.assertEqual([m['bid'] for m in bbs.inserted], ['207_MD2AAA'])
        self.assertEqual(bbs.inserted[0]['subject'], 'New')

    def test_gap_drops_mail_next_command_syncs(self):
        air = Air(paclen=32)
        self.exchange([(b'SB TEST @ WW < MD5USR $208_MD2AAA', b'OK', plain(b'Gap', b'208_MD2AAA')),
                       (b'SB TEST @ WW < MD5USR $209_MD2AAA', b'OK', plain(b'After', b'209_MD2AAA'))],
                      lose=(2,), air=air)
        bbs, p = self.run_air(air)
        self.assertEqual([m['bid'] for m in bbs.inserted], ['209_MD2AAA'])
        self.assertEqual(p.stats().get('drop_gap'), 1)

    def test_no_sid_no_take(self):
        """ a user typing SP by hand sends no SID: nothing is taken """
        air = self.exchange([(b'SB TEST @ WW < MD5USR $210_MD2AAA', b'OK', plain(b'Hand', b'210_MD2AAA'))],
                            sid_a=b'hello\r')
        bbs, _p = self.run_air(air)
        self.assertEqual(bbs.inserted, [])

    def test_fbb_pair_is_not_read_as_plain(self):
        air = self.exchange([(b'SB TEST @ WW < MD5USR $211_MD2AAA', b'OK', plain(b'Fbb', b'211_MD2AAA'))],
                            sid_a=SID_FBB, sid_b=SID_FBB)
        bbs, _p = self.run_air(air)
        self.assertEqual(bbs.inserted, [])

    def test_too_long_text_dropped(self):
        air = self.exchange([(b'SB TEST @ WW < MD5USR $212_MD2AAA', b'OK',
                              plain(b'Long', b'212_MD2AAA', b'y' * (pf.PLAIN_MAX + 10)))], air=Air(paclen=4096))
        bbs, p = self.run_air(air)
        self.assertEqual(bbs.inserted, [])
        self.assertEqual(p.stats().get('drop_limit'), 1)


if __name__ == '__main__':
    unittest.main()
