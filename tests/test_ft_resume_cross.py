"""
FT bug hunt r44 (resume between two instances): an AutoBIN reception cut off by a link loss, then the same file
with DIDADIT (WinSTOP case, ft_resume.adopt). PoPT's AutoBIN sender writes the name in capitals ('PROBE.BIN'),
DIDADIT keeps it ('probe.bin'): the fragment was never found, the whole file came again and the fragment stayed
in the store. Now the name is compared without case; the DIDADIT sender still checks PARTMD5, so another file of
the same name and size is sent from the start.
FT-N1 (Testwache R44): the AutoBIN sender also writes '_' for a blank and 'UE' for 'ü' - the fragment is found by
the name as PoPT's AutoBIN sender writes it.
"""
import os
import shutil
import tempfile
import unittest

from ft_loopback import FtLoopback, ft_env

DATA = os.urandom(30000)


def _join(conn):
    """ the MD5 worker of a sending DidaditMODE runs in a thread """
    th = getattr(getattr(conn.ft_obj, 'class_protocol', None), '_info_thread', None)
    if th is not None:
        th.join(10)


def _got(ft):
    f = getattr(getattr(ft, 'class_protocol', None), 'file', None)
    return max(ft.rx_count or 0, getattr(f, 'received', 0) or 0)


def _run(lb, steps=20000):
    idle = 0
    for _ in range(steps):
        _join(lb.tx)
        if lb.step():
            idle = 0
            continue
        if lb.tx.ft_obj is None and lb.rx.ft_obj is None and not lb.tx.ft_queue:
            idle += 1
            if idle > 3:
                return True
    return False


def _sent(lb):
    return sum(len(f) for c, f in lb.wire_log if c == 'MD1TX')


class TestAutobinThenDidadit(unittest.TestCase):
    NAME = 'probe.bin'

    def setUp(self):
        self.base = tempfile.mkdtemp(prefix='ft_rcross_')
        self.addCleanup(shutil.rmtree, self.base, True)
        self.dl = os.path.join(self.base, 'dl')
        os.makedirs(self.dl)
        self.src = os.path.join(self.base, self.NAME)
        with open(self.src, 'wb') as fh:
            fh.write(DATA)

    def _cut_autobin(self):
        """ AutoBIN up to ~40 %, then the link is gone on both sides """
        lb = FtLoopback(pac_len=128, link_frames=2)
        lb.start_tx(self.src, 'AutoBin')
        for _ in range(4000):
            lb.step()
            if lb.rx.ft_obj is not None and _got(lb.rx.ft_obj) > len(DATA) * 0.4:
                break
        self.assertGreater(_got(lb.rx.ft_obj), 0)
        for conn in (lb.tx, lb.rx):
            conn.ft_queue = []
            conn.ft_obj.ft_abort()
            conn.ft_obj = None
            conn.tx_wire = bytearray()

    def _files(self):
        return [os.path.join(r, n) for r, _d, names in os.walk(self.dl) for n in names]

    def _didadit(self):
        lb = FtLoopback(pac_len=128, link_frames=2)
        lb.start_tx(self.src, 'DIDADIT')
        self.assertTrue(_run(lb))
        return _sent(lb)

    def _final(self):
        files = self._files()
        self.assertEqual([os.path.basename(f) for f in files], [self.NAME])       # no fragment left
        with open(files[0], 'rb') as fh:
            return fh.read()

    def test_continued(self):
        with ft_env(self.dl):
            self._cut_autobin()
            sent = self._didadit()
        self.assertLess(sent, len(DATA) * 0.8)              # the AutoBIN fragment was taken over
        self.assertEqual(self._final(), DATA)

    def test_other_file_same_name_and_size_from_the_start(self):
        with ft_env(self.dl):
            self._cut_autobin()
            other = bytearray(DATA)
            other[100:200] = bytes(100)
            with open(self.src, 'wb') as fh:
                fh.write(other)
            sent = self._didadit()
        self.assertGreater(sent, len(DATA))                 # PARTMD5 differs: everything again
        self.assertEqual(self._final(), bytes(other))


class TestBlankInName(TestAutobinThenDidadit):
    """ FT-N1: AutoBIN 'PROBE_DATEI.BIN', DIDADIT 'Probe Datei.Bin' """
    NAME = 'Probe Datei.Bin'


class TestUmlautInName(TestAutobinThenDidadit):
    """ FT-N1: AutoBIN 'MUELLER.BIN', DIDADIT 'Müller.bin' """
    NAME = 'Müller.bin'


if __name__ == '__main__':
    unittest.main()
