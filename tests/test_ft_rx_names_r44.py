"""
FT R44, file names from a peer (coordination decisions):
- ':' : only a drive prefix at the start ('A:DATEI.TXT') is a separator, any other ':' becomes '_'
  ('Notiz 12:30.txt' -> 'Notiz 12_30.txt'; before: '30.txt').
- not UTF-8: a byte 0xC0-0xFF in it -> CP1252 ('Grüße €.txt' stays right, undefined bytes '_'); else bytes
  0x80-0x9F (C1 controls in Latin-1) -> CP437 of DOS programs ('M\\x81ller' -> 'Müller'; before: 'Mller');
  else Latin-1 as before.
Each with a counter check, for all three protocols (AutoBIN, YAPP, DIDADIT).
"""
import hashlib
import os
import shutil
import tempfile
import unittest

from ax25.ax25_ft import ft_didadit as dd
from ax25.ax25_ft.ft_rx_guard import decode_peer_name, sanitize_filename
from ft_loopback import FtLoopback, ft_env, autobin_raw_send, yapp_raw_send

DATA = b'hello world\n' * 20


class TestSanitize(unittest.TestCase):
    def test_colon_inside_the_name(self):
        self.assertEqual(sanitize_filename('Notiz 12:30.txt'), 'Notiz 12_30.txt')
        self.assertEqual(sanitize_filename('Notiz 12\uff1a30.txt'), 'Notiz 12_30.txt')     # fullwidth, NFKC

    def test_drive_prefix(self):
        self.assertEqual(sanitize_filename('A:DATEI.TXT'), 'DATEI.TXT')
        self.assertEqual(sanitize_filename('c:Datei.txt'), 'Datei.txt')
        self.assertEqual(sanitize_filename('C:\\Users\\Op\\bericht.txt'), 'bericht.txt')
        self.assertEqual(sanitize_filename('C:'), '')

    def test_counter_check_not_a_drive(self):
        self.assertEqual(sanitize_filename('AB:DATEI.TXT'), 'AB_DATEI.TXT')     # two letters: no drive
        self.assertEqual(sanitize_filename('1:DATEI.TXT'), '1_DATEI.TXT')
        self.assertEqual(sanitize_filename('../x/../evil.txt'), 'evil.txt')     # separators unchanged


class TestDecode(unittest.TestCase):
    def test_cp437_with_c1_bytes(self):
        self.assertEqual(decode_peer_name(b'M\x81ller.txt'), 'Müller.txt')
        self.assertEqual(decode_peer_name(b'K\x84se \x94l.txt'), 'Käse öl.txt')

    def test_cp1252_with_letters(self):
        self.assertEqual(decode_peer_name(b'Gr\xfc\xdfe \x80.txt'), 'Grüße €.txt')
        self.assertEqual(decode_peer_name(b'\x8aKODA \x84Z\xfcge\x93.txt'), 'ŠKODA „Züge“.txt')

    def test_cp1252_undefined_bytes(self):
        self.assertEqual(decode_peer_name(b'\xfc\x81\x8d\x8f\x90\x9d.txt'), 'ü_____.txt')

    def test_counter_check_latin1_and_utf8(self):
        self.assertEqual(decode_peer_name(b'M\xfcller.txt'), 'Müller.txt')       # CP1252 = Latin-1 here
        self.assertEqual(decode_peer_name(b'Preis \xa3 5.txt'), 'Preis £ 5.txt')  # only 0xA0-0xBF: Latin-1
        self.assertEqual(decode_peer_name(b'M\xc3\xbcller.txt'), 'Müller.txt')   # valid UTF-8
        self.assertEqual(decode_peer_name(b'plain.txt'), 'plain.txt')

    def test_sanitize_bytes(self):
        self.assertEqual(sanitize_filename(b'M\x81ller.txt'), 'Müller.txt')


class TestOverTheAir(unittest.TestCase):
    def setUp(self):
        self.dl = tempfile.mkdtemp(prefix='ft_names44_')
        self.addCleanup(shutil.rmtree, self.dl, True)

    def _names(self):
        return [n.replace('.popt-part', '') for _r, _d, names in os.walk(self.dl) for n in names
                if not n.endswith('.json')]

    def _autobin(self, raw):
        with ft_env(self.dl):
            autobin_raw_send(FtLoopback(), raw, DATA)
        return self._names()

    def _yapp(self, raw):
        with ft_env(self.dl):
            yapp_raw_send(FtLoopback(), raw, DATA)
        return self._names()

    def _didadit(self, raw):
        tags = dict(FILENAME=raw.decode('latin-1'), SIZE=len(DATA), MD5=hashlib.md5(DATA).hexdigest())
        with ft_env(self.dl):
            lb = FtLoopback()
            lb.inject_rx(b'\r#DIDADIT#\r' + dd.build_block(dd.INFO, dd.text_block_data(tags.items())))
            for _ in range(6):
                lb.rx._ft_cron()
            return lb.rx.ft_obj.class_protocol.file.name

    def test_cp437(self):
        self.assertEqual(self._autobin(b'M\x81ller.txt'), ['Müller.txt'])

    def test_cp437_yapp(self):
        self.assertEqual(self._yapp(b'M\x81ller.txt'), ['Müller.txt'])

    def test_cp437_didadit(self):
        self.assertEqual(self._didadit(b'M\x81ller.txt'), 'Müller.txt')

    def test_counter_check_latin1(self):
        self.assertEqual(self._yapp(b'M\xfcller.txt'), ['Müller.txt'])

    def test_cp1252_yapp(self):
        self.assertEqual(self._yapp(b'Gr\xfc\xdfe \x80.txt'), ['Grüße €.txt'])

    def test_cp1252_didadit(self):
        self.assertEqual(self._didadit(b'Gr\xfc\xdfe \x80.txt'), 'Grüße €.txt')

    def test_counter_check_latin1_didadit(self):
        self.assertEqual(self._didadit(b'M\xfcller.txt'), 'Müller.txt')

    def test_colon(self):
        self.assertEqual(self._yapp(b'Notiz 12:30.txt'), ['Notiz 12_30.txt'])

    def test_colon_autobin(self):
        self.assertEqual(self._autobin(b'Notiz 12:30.txt'), ['Notiz 12_30.txt'])


if __name__ == '__main__':
    unittest.main()
