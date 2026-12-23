"""
FT bug hunt r44 (file names over the air, TX side): the announced name.
- macOS writes umlauts decomposed ('u' + U+0308): every protocol sent 'u?' ('nai_ve cafe_.txt' arrived).
- AutoBIN sent umlauts as '?' ('M?LLER.TXT'), YAPP/DIDADIT every character outside Latin-1: '?' is no valid name
  on Windows. Now: the base letter ('é' -> 'e', AutoBIN 'ü' -> 'ue') or '_'.
- Only the last path element, also of a Windows path: never the local folder (user name) over the air.
"""
import os
import shutil
import tempfile
import unicodedata
import unittest

from ax25.ax25_ft.ax25FileTransfer import tx_name
from ft_loopback import FtLoopback, ft_env

NFD = unicodedata.normalize('NFD', 'naïve café.txt')


class TestTxName(unittest.TestCase):
    def test_nfd_is_composed(self):
        self.assertEqual(tx_name(NFD), 'naïve café.txt')

    def test_ascii(self):
        self.assertEqual(tx_name('Müller Straße.txt', 'ascii'), 'Mueller Strasse.txt')
        self.assertEqual(tx_name(NFD, 'ascii'), 'naive cafe.txt')
        self.assertEqual(tx_name('Grüße €.txt', 'ascii'), 'Gruesse _.txt')

    def test_never_a_question_mark(self):
        for charset in ('latin-1', 'ascii'):
            for name in ('Привет.txt', 'Grüße €.txt', '½ 漢字.txt', NFD):
                self.assertNotIn('?', tx_name(name, charset), (name, charset))
                tx_name(name, charset).encode(charset)

    def test_latin1_kept(self):
        self.assertEqual(tx_name('résumé (1).pdf'), 'résumé (1).pdf')

    def test_last_path_element_only(self):
        self.assertEqual(tx_name('C:\\Users\\Op\\Müller.txt'), 'Müller.txt')
        self.assertEqual(tx_name('/home/op/dl/probe.bin'), 'probe.bin')
        self.assertEqual(tx_name(''), '')


class TestOverTheAir(unittest.TestCase):
    """ PoPT -> PoPT: what arrives """

    def _send(self, name, proto):
        base = tempfile.mkdtemp(prefix='ft_txname_')
        self.addCleanup(shutil.rmtree, base, True)
        dl = os.path.join(base, 'dl')
        src_dir = os.path.join(base, 'src')
        os.makedirs(dl)
        os.makedirs(src_dir)
        src = os.path.join(src_dir, name)
        with open(src, 'wb') as fh:
            fh.write(b'hello world\n' * 20)
        with ft_env(dl):
            lb = FtLoopback()
            lb.start_tx(src, proto)
            for _ in range(3000):
                th = getattr(getattr(lb.tx.ft_obj, 'class_protocol', None), '_info_thread', None)
                if th is not None:
                    th.join(10)         # DIDADIT: MD5 worker
                lb.step()
                if lb.tx.ft_obj is None and lb.rx.ft_obj is None and not lb.tx.ft_queue:
                    break
        return [n for _r, _d, names in os.walk(dl) for n in names]

    def test_macos_name(self):
        self.assertEqual(self._send(NFD, 'Yapp'), ['naïve_café.txt'])
        self.assertEqual(self._send(NFD, 'DIDADIT'), ['naïve café.txt'])
        self.assertEqual(self._send(NFD, 'AutoBin'), ['NAIVE_CAFE.TXT'])

    def test_autobin_umlauts(self):
        self.assertEqual(self._send('Müller Straße.txt', 'AutoBin'), ['MUELLER_STRASSE.TXT'])


if __name__ == '__main__':
    unittest.main()
