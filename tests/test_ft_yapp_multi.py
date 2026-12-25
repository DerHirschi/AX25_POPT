"""
DEV-FileTransfer F3.4: several files in ONE YAPP transfer (SI once, HD/DT/EF per file, ET after the last).
Each file keeps its own FileTransport (queue, history, abort); after AF the next file of the same batch
takes over and starts with HD. Not ready / aborted: fall back to ET (+ SI of a transfer of its own).
"""
import os
import shutil
import tempfile
import unittest

from ax25.ax25_ft.ft_yapp import SI, ET
from ft_loopback import FtLoopback, ft_env

RR, RF, RT, AF, AT = b'\x06\x01', b'\x06\x02', b'\x06\x06', b'\x06\x03', b'\x06\x04'


def _blob(n, seed):
    return bytes((i * seed + 11) & 0xFF for i in range(n))


class _Base(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.mkdtemp(prefix='ft_ymulti_')
        self.dl = os.path.join(self.base, 'dl')
        os.makedirs(self.dl)
        self.files = {}
        for name, n, seed in (('a.bin', 700, 3), ('b.txt', 1500, 5), ('c.dat', 300, 7)):
            path = os.path.join(self.base, name)
            data = _blob(n, seed)
            with open(path, 'wb') as fh:
                fh.write(data)
            self.files[name] = (path, data)

    def tearDown(self):
        shutil.rmtree(self.base, ignore_errors=True)

    def read(self, name):
        with open(os.path.join(self.dl, name), 'rb') as fh:
            return fh.read()

    def start(self, lb, names, proto='Yapp', batch=True):
        token = object()
        objs = []
        for name in names:
            ft = lb.start_tx(self.files[name][0], proto)
            if batch:
                ft.yapp_batch = token
            objs.append(ft)
        return objs

    @staticmethod
    def wire(lb, call):
        return b''.join(f for c, f in lb.wire_log if c == call)


class TestBatch(_Base):
    def test_three_files_one_transfer(self):
        with ft_env(self.dl):
            lb = FtLoopback(pac_len=128, max_frame=3)
            objs = self.start(lb, ['a.bin', 'b.txt', 'c.dat'])
            self.assertTrue(lb.run())
        for name in ('a.bin', 'b.txt', 'c.dat'):
            self.assertEqual(self.read(name), self.files[name][1])
        self.assertEqual(self.wire(lb, 'MD2RX'), RR + RT + AF + RT + AF + RT + AF + AT)
        tx = self.wire(lb, 'MD1TX')
        self.assertEqual(tx.count(SI), 1)
        self.assertTrue(tx.endswith(ET))
        for ft in objs:
            self.assertTrue(ft.done)
            self.assertFalse(ft.abort)
        self.assertEqual(lb.tx.qso_rx, b'')
        self.assertEqual(lb.rx.qso_rx, b'')

    def test_plain_yapp_batch(self):
        with ft_env(self.dl, yappc=False):
            lb = FtLoopback(pac_len=128, max_frame=3)
            self.start(lb, ['a.bin', 'c.dat'])
            self.assertTrue(lb.run())
        self.assertEqual(self.read('c.dat'), self.files['c.dat'][1])
        self.assertEqual(self.wire(lb, 'MD2RX'), RR + RF + AF + RF + AF + AT)

    def test_without_batch_each_file_own_transfer(self):
        with ft_env(self.dl):
            lb = FtLoopback(pac_len=128, max_frame=3)
            self.start(lb, ['a.bin', 'c.dat'], batch=False)
            self.assertTrue(lb.run())
        self.assertEqual(self.read('a.bin'), self.files['a.bin'][1])
        self.assertEqual(self.read('c.dat'), self.files['c.dat'][1])
        tx = self.wire(lb, 'MD1TX')
        self.assertEqual(tx.count(SI), 2)
        self.assertEqual(self.wire(lb, 'MD2RX'), (RR + RT + AF + AT) * 2)

    def test_other_batch_is_not_taken_over(self):
        with ft_env(self.dl):
            lb = FtLoopback(pac_len=128, max_frame=3)
            first, second = self.start(lb, ['a.bin', 'c.dat'])
            second.yapp_batch = object()
            self.assertTrue(lb.run())
        self.assertEqual(self.wire(lb, 'MD1TX').count(SI), 2)
        self.assertEqual(self.read('c.dat'), self.files['c.dat'][1])

    def test_next_not_loaded_falls_back_to_et_and_si(self):
        with ft_env(self.dl):
            lb = FtLoopback(pac_len=128, max_frame=3)
            _first, second = self.start(lb, ['a.bin', 'c.dat'])
            second._loaded.clear()          # still loading when the first file gets AF
            for _ in range(5000):
                lb.step()
                if lb.tx.ft_obj is second:
                    break
            second._loaded.set()
            self.assertTrue(lb.run())
        self.assertFalse(second.yapp_cont)
        self.assertEqual(self.wire(lb, 'MD1TX').count(SI), 2)
        self.assertEqual(self.wire(lb, 'MD2RX'), (RR + RT + AF + AT) * 2)
        self.assertEqual(self.read('c.dat'), self.files['c.dat'][1])


class TestAbort(_Base):
    def test_aborted_middle_file_passes_on(self):
        with ft_env(self.dl):
            lb = FtLoopback(pac_len=128, max_frame=3)
            _a, b, _c = self.start(lb, ['a.bin', 'b.txt', 'c.dat'])
            b.request_abort()               # carried out when b comes to turn (port thread)
            self.assertTrue(lb.run())
        self.assertTrue(b.abort)
        self.assertFalse(os.path.exists(os.path.join(self.dl, 'b.txt')))
        self.assertEqual(self.read('a.bin'), self.files['a.bin'][1])
        self.assertEqual(self.read('c.dat'), self.files['c.dat'][1])
        self.assertEqual(self.wire(lb, 'MD1TX').count(SI), 1)
        self.assertEqual(self.wire(lb, 'MD2RX'), RR + RT + AF + RT + AF + AT)

    def test_aborted_last_file_sends_et(self):
        with ft_env(self.dl):
            lb = FtLoopback(pac_len=128, max_frame=3)
            _a, c = self.start(lb, ['a.bin', 'c.dat'])
            c.request_abort()
            self.assertTrue(lb.run())
        self.assertEqual(self.read('a.bin'), self.files['a.bin'][1])
        self.assertFalse(os.path.exists(os.path.join(self.dl, 'c.dat')))
        tx = self.wire(lb, 'MD1TX')
        self.assertEqual(tx.count(SI), 1)
        self.assertTrue(tx.endswith(ET))
        self.assertEqual(self.wire(lb, 'MD2RX'), RR + RT + AF + AT)
        self.assertEqual(lb.rx.ft_obj, None)        # the receiver ended cleanly, no timeout
        self.assertEqual(lb.tx.qso_rx, AT)          # AT of the ended batch: nobody waits for it any more

    def test_unreadable_next_file_is_not_taken_over(self):
        with ft_env(self.dl):
            lb = FtLoopback(pac_len=128, max_frame=3)
            _first, second = self.start(lb, ['a.bin', 'c.dat'])
            second.raw_data = b''
            self.assertTrue(lb.run())
        self.assertFalse(second.yapp_cont)
        self.assertTrue(self.wire(lb, 'MD1TX').endswith(ET) or second.e)
        self.assertEqual(self.wire(lb, 'MD2RX')[:8], RR + RT + AF + AT)


class TestDetect(unittest.TestCase):
    def test_si_frame_after_frame_without_cr(self):
        from ax25.ax25_ft.ax25FileTransfer import ft_rx_header_lookup
        with ft_env(tempfile.gettempdir()):
            self.assertTrue(ft_rx_header_lookup(SI, last_pack=ET))          # ET of the previous transfer
            self.assertTrue(ft_rx_header_lookup(SI, last_pack=b'hello'))
            self.assertFalse(ft_rx_header_lookup(b'x' + SI, last_pack=b''))
            self.assertFalse(ft_rx_header_lookup(SI + b'x', last_pack=b''))


class TestMark(unittest.TestCase):
    class _Ft:
        def __init__(self, proto):
            self.param_protocol = proto
            self.yapp_batch = None

    def test_mark_only_yapp_and_several(self):
        from core.ui_port.ft_port import mark_yapp_batch    # the core builds the batch now (ft.send, R58)
        two = [self._Ft('Yapp'), self._Ft('Yapp')]
        self.assertTrue(mark_yapp_batch(two))
        self.assertIsNotNone(two[0].yapp_batch)
        self.assertIs(two[0].yapp_batch, two[1].yapp_batch)
        self.assertTrue(mark_yapp_batch([self._Ft('YappC'), self._Ft('YappC')]))
        one = [self._Ft('Yapp')]
        self.assertFalse(mark_yapp_batch(one))
        self.assertIsNone(one[0].yapp_batch)
        bins = [self._Ft('AutoBin'), self._Ft('AutoBin')]
        self.assertFalse(mark_yapp_batch(bins))
        self.assertIsNone(bins[0].yapp_batch)
        self.assertFalse(mark_yapp_batch([self._Ft('DIDADIT'), self._Ft('Yapp')]))


if __name__ == '__main__':
    unittest.main()
