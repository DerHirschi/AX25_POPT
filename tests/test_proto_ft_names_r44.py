"""
Testwache, independent check of doc/protokolle/file_transfer_popt.md (R44, DEV-FileTransfer feature/ft-r44):
written from the spec text, not from the code.

- TX name: only the last path element (also of a Windows path), NFC, a character the header cannot carry becomes its
  base letter (AutoBIN also ae/oe/ue/ss) or '_', never '?'. AutoBIN header ASCII, YAPP/DIDADIT Latin-1.
- RX name: valid UTF-8 is UTF-8; else a byte 0xC0-0xFF -> CP1252 (0x81 0x8D 0x8F 0x90 0x9D -> '_'); else a byte
  0x80-0x9F -> CP437; else Latin-1. '/' and '\\' separate, the last element counts; one letter + ':' at the start
  is a drive and goes, any other ':' becomes '_'.
- Resume AutoBIN -> DIDADIT: key station + name without case + size.
"""
import os
import shutil
import tempfile
import unicodedata
import unittest

from ax25.ax25_ft.ax25FileTransfer import tx_name
from ax25.ax25_ft.ft_rx_guard import decode_peer_name, sanitize_filename

UNDEF_1252 = (0x81, 0x8D, 0x8F, 0x90, 0x9D)


class TestTxName(unittest.TestCase):
    def test_header_can_carry_it_never_question_mark(self):
        """ every character U+0020..U+052F, a few symbols, CJK and emoji: the result fits the header charset """
        chars = [chr(c) for c in range(0x20, 0x530)] + list('€™…“”‚‘’—–•漢字😀ẞ')
        bad = []
        for charset in ('ascii', 'latin-1'):
            for ch in chars:
                if ch in '/\\':
                    continue
                name = f'a{ch}b.txt'
                out = tx_name(name, charset)
                try:
                    out.encode(charset)
                except UnicodeEncodeError:
                    bad.append((charset, hex(ord(ch)), out))
                    continue
                if (ch != '?' and '?' in out) or '/' in out or '\\' in out or not out.endswith('b.txt'):
                    bad.append((charset, hex(ord(ch)), out))
        self.assertEqual(bad, [])

    def test_latin1_kept_beyond_becomes_base_letter(self):
        for ch in (chr(c) for c in range(0xA0, 0x100)):
            self.assertEqual(tx_name(f'x{ch}.txt'), f'x{ch}.txt', hex(ord(ch)))
        self.assertEqual(tx_name('Ŝtraŭs Č.txt'), 'Straus C.txt')        # beyond Latin-1, with a base letter
        self.assertEqual(tx_name('Œuvre €.txt'), '_uvre _.txt')            # no base letter

    def test_macos_decomposed_all_latin1_letters(self):
        """ NFD of every Latin-1 letter comes back as the composed letter (YAPP/DIDADIT) """
        for ch in (chr(c) for c in range(0xC0, 0x100)):
            nfd = unicodedata.normalize('NFD', ch)
            self.assertEqual(tx_name(f'{nfd}.txt'), f'{ch}.txt', hex(ord(ch)))

    def test_autobin_umlauts(self):
        self.assertEqual(tx_name('ä ö ü ß.txt', 'ascii'), 'ae oe ue ss.txt')
        self.assertEqual(tx_name(unicodedata.normalize('NFD', 'Müller.txt'), 'ascii'), 'Mueller.txt')
        self.assertEqual(tx_name('café.txt', 'ascii'), 'cafe.txt')

    def test_last_path_element(self):
        for path in ('C:\\a\\b\\Bericht.txt', '/a/b/Bericht.txt', 'C:/a\\b/Bericht.txt', '..\\..\\Bericht.txt',
                     '\\\\server\\share\\Bericht.txt'):
            self.assertEqual(tx_name(path), 'Bericht.txt', path)


class TestRxName(unittest.TestCase):
    def test_utf8_first(self):
        self.assertEqual(decode_peer_name('Grüße €.txt'.encode()), 'Grüße €.txt')
        self.assertEqual(decode_peer_name('漢字.txt'.encode()), '漢字.txt')

    def test_cp1252_with_a_letter_byte(self):
        """ one byte 0xC0-0xFF -> every byte 0x80-0x9F as CP1252, the five undefined ones '_' """
        for b in range(0x80, 0xA0):
            raw = bytes([0x41, b, 0xE9]) + b'.txt'
            want = '_' if b in UNDEF_1252 else bytes([b]).decode('cp1252')
            self.assertEqual(decode_peer_name(raw), f'A{want}é.txt', hex(b))

    def test_cp437_with_c1_only(self):
        """ no byte >= 0xC0, a byte 0x80-0x9F -> CP437 (also 0xA0-0xBF then CP437) """
        for b in range(0x80, 0xA0):
            raw = bytes([0x41, b]) + b'.txt'
            self.assertEqual(decode_peer_name(raw), 'A' + bytes([b]).decode('cp437') + '.txt', hex(b))
        self.assertEqual(decode_peer_name(b'\x8e\x99\x9a \xa4.txt'), 'ÄÖÜ ñ.txt')

    def test_latin1_rest(self):
        for b in range(0xA0, 0xC0):
            self.assertEqual(decode_peer_name(bytes([0x41, b]) + b'.txt'), 'A' + chr(b) + '.txt', hex(b))

    def test_cp437_sharp_s_read_as_cp1252(self):
        """ spec: a CP437 name with a byte >= 0xC0 ('ß' = 0xE1) is read as CP1252 """
        self.assertEqual(decode_peer_name(b'Stra\xe1e.txt'), 'Straáe.txt')

    def test_colon(self):
        cases = {
            'A:B:C.txt': 'B_C.txt',
            'z:x.txt': 'x.txt',
            'x:y.txt': 'y.txt',
            'Bericht: 12:30.txt': 'Bericht_ 12_30.txt',
            'Ä:x.txt': 'Ä_x.txt',            # not an ASCII drive letter? at least never cut
            ':x.txt': '_x.txt',
        }
        for raw, want in cases.items():
            out = sanitize_filename(raw)
            self.assertNotIn(':', out, raw)
            if raw != 'Ä:x.txt':
                self.assertEqual(out, want, raw)
            else:
                self.assertTrue(out.endswith('x.txt') and len(out) > len('x.txt'), out)

    def test_every_byte_no_separator_left(self):
        """ any byte in the middle of a name: a str without '/', '\\', ':' and never '..' as the whole name """
        bad = []
        for b in range(256):
            for raw in (bytes([0x61, b, 0x62]) + b'.txt', b'..' + bytes([b]) + b'..', bytes([b])):
                out = sanitize_filename(raw)
                if not isinstance(out, str) or any(c in out for c in '/\\:') or out in ('.', '..'):
                    bad.append((hex(b), raw, out))
        self.assertEqual(bad, [])


try:
    from ft_loopback import FtLoopback, ft_env
    from tests.test_ft_resume_cross import _run, _got, _sent
    HAVE_LB = True
except ImportError:
    HAVE_LB = False


@unittest.skipUnless(HAVE_LB, 'FT loopback helpers not in this stand')
class TestResumeAutobinDidadit(unittest.TestCase):
    """ key: station + name without case + size """
    DATA = os.urandom(30000)        # not compressible: DIDADIT would pack a pattern

    def setUp(self):
        self.base = tempfile.mkdtemp(prefix='tw_r44_')
        self.addCleanup(shutil.rmtree, self.base, True)
        self.dl = os.path.join(self.base, 'dl')
        os.makedirs(self.dl)

    def _src(self, name, data):
        path = os.path.join(self.base, name)
        with open(path, 'wb') as fh:
            fh.write(data)
        return path

    def _cut_autobin(self, src):
        lb = FtLoopback(pac_len=128, link_frames=2)
        lb.start_tx(src, 'AutoBin')
        for _ in range(4000):
            lb.step()
            if lb.rx.ft_obj is not None and _got(lb.rx.ft_obj) > len(self.DATA) * 0.4:
                break
        self.assertGreater(_got(lb.rx.ft_obj), 0)
        for conn in (lb.tx, lb.rx):
            conn.ft_queue = []
            conn.ft_obj.ft_abort()
            conn.ft_obj = None
            conn.tx_wire = bytearray()

    def _didadit(self, src):
        lb = FtLoopback(pac_len=128, link_frames=2)
        lb.start_tx(src, 'DIDADIT')
        self.assertTrue(_run(lb))
        return _sent(lb)

    def _files(self):
        return sorted(os.path.join(r, n) for r, _d, names in os.walk(self.dl) for n in names)

    def _continued(self, name):
        src = self._src(name, self.DATA)
        with ft_env(self.dl):
            self._cut_autobin(src)
            sent = self._didadit(src)
        self.assertLess(sent, len(self.DATA) * 0.8)
        files = self._files()
        self.assertEqual(len(files), 1, files)
        self.assertEqual(os.path.basename(files[0]), name)
        with open(files[0], 'rb') as fh:
            self.assertEqual(fh.read(), self.DATA)

    def test_mixed_case_name_continued(self):
        self._continued('Probe.Bin')

    @unittest.expectedFailure   # TESTWACHE 23.12. (FT-N1): PoPT's AutoBIN sender also turns ' ' into '_' and 'ü' into
    # 'UE' ('PROBE_DATEI.BIN'), DIDADIT sends 'Probe Datei.Bin': the key differs beyond case, the whole file comes
    # again and the AutoBIN fragment stays in .popt_ft
    def test_name_with_space_continued(self):
        self._continued('Probe Datei.Bin')

    @unittest.expectedFailure   # TESTWACHE 23.12. (FT-N1): as above, umlaut
    def test_name_with_umlaut_continued(self):
        self._continued('Müller.bin')

    def test_other_size_not_continued(self):
        """ same name, other size: not the same key - the whole file, unchanged """
        src = self._src('probe.bin', self.DATA)
        with ft_env(self.dl):
            self._cut_autobin(src)
            longer = self.DATA + b'\x01' * 500
            self._src('probe.bin', longer)
            sent = self._didadit(src)
        self.assertGreater(sent, len(longer) * 0.9)
        done = [f for f in self._files() if os.path.basename(f) == 'probe.bin'
                or os.path.basename(f).startswith('probe') and not f.endswith(('.popt-part', '.json'))]
        got = []
        for f in done:
            with open(f, 'rb') as fh:
                got.append(fh.read())
        self.assertIn(longer, got)


if __name__ == '__main__':
    unittest.main()
