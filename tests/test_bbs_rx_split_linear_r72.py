"""R72 hunt (DEV-BBS): a long mail coming in was read again from the start on every call of split_next_mail.

The session calls it on each turn of the port loop while a mail comes in (state 4, connection_cron), the passive
forward on each I frame. Text 128 KiB in frames of 256 took 2 s, 1 MiB about 2 minutes of the port thread;
binary 1 MiB 4.4 s. MailSplitter reads a buffer that only grew at the end on from where it stopped; any other
buffer from the start. Checks: the same results as split_next_mail for every way the bytes come in, and the time
(generous bounds, one slow CI box must not fail it)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import random
import time
import unittest

from bbs.bbs_fwd_connection import MailSplitter, split_next_mail

LINE = b'Eine Zeile Text mit Umlaut \xfc und / Schraegstrich ...\r'


def text_mail(size, end=b'\x1a\r'):
    return LINE * (size // len(LINE)) + end


def bin_mail(size, seed=1):
    body = random.Random(seed).getrandbits(size * 8).to_bytes(size, 'little')     # Py 3.8: no randbytes
    hdr = b'Titel\x000\x00'
    data = b'\x01' + bytes([len(hdr)]) + hdr
    for i in range(0, len(body), 250):
        blk = body[i:i + 250]
        data += b'\x02' + bytes([len(blk) % 256]) + blk
    return data + b'\x04' + bytes([(-sum(body)) % 256])


def feed(data, bin_mode, chunk=256, splitter=None, ticks=1):
    """ the bytes as frames; `ticks` calls per frame (the port loop turns without new bytes too) """
    splitter = splitter or MailSplitter()
    buf, mails = b'', []
    for i in range(0, len(data), chunk):
        buf += data[i:i + chunk]
        for _ in range(ticks):
            mail, buf = splitter.split(buf, bin_mode=bin_mode)
            if mail:
                mails.append(mail)
    return mails, buf


def two_frames(split, data, cut):
    """ the bytes in two frames, split called after each (the old function is the reference: the same frames) """
    mail, rest = split(data[:cut])
    if mail:
        return mail, rest + data[cut:]
    return split(rest + data[cut:])


class TestSameResult(unittest.TestCase):
    def test_text_ends_split_over_frames(self):
        """ every end form, cut at every place over two frames: as the stateless function """
        for end in (b'\x1a\r', b'\x1a\r\n', b'\x1a\n', b'\r/EX\r', b'\r/ex\r\n', b'\n/Ex\n'):
            data = b'Hallo\r' + LINE * 3 + end + b'NEXT'
            for cut in range(1, len(data)):
                with self.subTest(end=end, cut=cut):
                    self.assertEqual(two_frames(MailSplitter().split, data, cut),
                                     two_frames(split_next_mail, data, cut))

    def test_ex_not_at_line_start_is_no_end(self):
        s = MailSplitter()
        self.assertEqual(s.split(b'text /ex')[0], b'')
        self.assertEqual(s.split(b'text /ex\r')[0], b'')

    def test_binary_over_frames_and_two_mails(self):
        data = bin_mail(3000) + bin_mail(700, seed=2)
        for chunk in (1, 7, 250, 256, 4096):
            with self.subTest(chunk=chunk):
                mails, rest = feed(data, True, chunk=chunk)
                while rest:                                          # one mail per call: the rest may hold one
                    mail, rest = MailSplitter().split(rest, True)
                    self.assertTrue(mail)
                    mails.append(mail)
                self.assertEqual(mails, [bin_mail(3000), bin_mail(700, seed=2)])

    def test_buffer_cut_at_the_front_is_read_again(self):
        s = MailSplitter()
        self.assertEqual(s.split(b'\rAAAA')[0], b'')
        self.assertEqual(s.split(b'AAAA\x1a\r'), (b'AAAA', b''))      # not a grown buffer: from the start
        s = MailSplitter()
        part = bin_mail(1000)[:600]
        self.assertEqual(s.split(b'xx' + part, True)[0], b'')       # SOH found after 'xx': buffer cut there
        self.assertEqual(s.split(part[1:] + b'zz', True)[0], b'')   # another buffer: no resume

    def test_mode_change_reads_again(self):
        s = MailSplitter()
        data = bin_mail(500)
        self.assertEqual(s.split(data[:300], True)[0], b'')
        self.assertEqual(s.split(data[:300] + b'\x1a\r', False), split_next_mail(data[:300] + b'\x1a\r'))

    def test_stateless_function_unchanged(self):
        self.assertEqual(split_next_mail(b''), (b'', b''))
        self.assertEqual(split_next_mail(b'a\x1a\rb'), (b'a', b'b'))
        self.assertEqual(split_next_mail(bin_mail(10), True), (bin_mail(10), b''))


class TestTime(unittest.TestCase):
    """ 1 MiB in frames of 256 with 3 turns of the port loop per frame: was minutes (text) / seconds (binary) """

    def test_text_1mib(self):
        data = text_mail(1024 * 1024)
        t = time.perf_counter()
        mails, _rest = feed(data, False, ticks=3)
        self.assertLess(time.perf_counter() - t, 5.0)
        self.assertEqual(len(mails[0]), len(data) - 2)

    def test_binary_1mib(self):
        data = bin_mail(1024 * 1024)
        t = time.perf_counter()
        mails, _rest = feed(data, True, ticks=3)
        self.assertLess(time.perf_counter() - t, 5.0)
        self.assertEqual(mails, [data])


if __name__ == '__main__':
    unittest.main()
