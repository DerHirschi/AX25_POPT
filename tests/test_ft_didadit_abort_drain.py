"""
FT bug hunt r42 (live A->TEST02->TEST03->B, DIDADIT 300 KB, 5 % loss): after the RECEIVER aborted, the blocks already
on the way (L2 buffers of the nodes, ~2.5 KB) arrived after the end of the transfer and showed as binary data in the
QSO window. Now they are discarded, not timed (Koordination R42): up to the first text frame of the peer, the start of
a new transfer or the end of the link; after the end of the transfer by the link (SessionDiscard).
"""
import hashlib
import os
import shutil
import tempfile
import unittest
from unittest import mock

import ax25.ax25_ft.ax25FileTransfer as ft_mod
from ax25.ax25_ft import ft_didadit as dd
from cfg.popt_config import POPT_CFG
from ft_loopback import FtLoopback, ft_env

DATA = os.urandom(30000)


class _Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def _join_prep(conn):
    """ the MD5 worker of a sending DidaditMODE runs in a thread """
    th = getattr(getattr(conn.ft_obj, 'class_protocol', None), '_info_thread', None)
    if th is not None:
        th.join(10)


class _Base(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.mkdtemp(prefix='ft_ddab_')
        self.addCleanup(shutil.rmtree, self.base, True)
        self.dl = os.path.join(self.base, 'dl')
        os.makedirs(self.dl)
        self.src = os.path.join(self.base, 'src.bin')
        with open(self.src, 'wb') as fh:
            fh.write(DATA)
        self.clock = _Clock()
        self.notes = []
        for patch in (mock.patch.object(ft_mod, '_now', self.clock),
                      mock.patch.object(POPT_CFG, 'get_guiCFG_language', lambda *a: 1)):
            patch.start()
            self.addCleanup(patch.stop)

    def receiving(self, lb):
        """ DIDADIT A -> B over a slow link until B has file data and blocks are still on the way """
        lb.rx.send_sys_Msg_to_gui = self.notes.append
        lb.start_tx(self.src, 'DIDADIT')
        for _ in range(400):
            lb.step()
            _join_prep(lb.tx)
            ft = lb.rx.ft_obj
            if ft is not None and ft.rx_count > 4000 and len(lb.tx.tx_wire) > 500:
                return ft
        self.fail('no DIDADIT data on the way')

    def abort_and_deliver(self, lb, ft, steps=60):
        ft.ft_abort()
        for _ in range(steps):
            lb.step()


BLOCK_REST = dd.build_block(dd.DATA, dd.pack_data(40960, os.urandom(100)), md5=b'0' * 16)[:120]


class TestReceiverAbort(_Base):
    def test_blocks_on_the_way_are_not_qso(self):
        with ft_env(self.dl):
            lb = FtLoopback(link_frames=2)
            ft = self.receiving(lb)
            on_the_way = len(lb.tx.tx_wire)
            self.abort_and_deliver(lb, ft)
            self.assertIsNone(lb.rx.ft_obj)                 # the transfer ended (no 'RX FILE' while discarding)
            self.assertIsNotNone(lb.rx.ft_discard)          # the link discards on
            lb.inject_rx(b'hello after the abort\r')        # the first text of the peer ends it
            for _ in range(3):
                lb.step()
        self.assertIsNone(lb.rx.ft_discard)
        self.assertEqual(lb.rx.qso_rx, b'hello after the abort\r')
        self.assertTrue(lb.tx.ft_obj is None or lb.tx.ft_obj.done)
        self.assertEqual(len(self.notes), 1)
        got = int(self.notes[0].split('(')[1].split()[0])
        self.assertGreaterEqual(got, on_the_way)            # all that was on the way, maybe a frame more

    def test_not_timed(self):
        with ft_env(self.dl, bin_abort_drain_s=15):
            lb = FtLoopback(link_frames=2)
            ft = self.receiving(lb)
            self.abort_and_deliver(lb, ft)
            self.clock.t += 3600
            lb.inject_rx(BLOCK_REST)                        # a rest an hour later: still no QSO text
            lb.step()
        self.assertEqual(lb.rx.qso_rx, b'')
        self.assertIsNotNone(lb.rx.ft_discard)
        self.assertEqual(self.notes, [])                    # the line comes at the end

    def test_a_new_transfer_ends_it(self):
        data = DATA[:3000]
        tags = dict(FILENAME='n.bin', SIZE=len(data), MD5=hashlib.md5(data).hexdigest())
        with ft_env(self.dl):
            lb = FtLoopback(link_frames=2)
            ft = self.receiving(lb)
            self.abort_and_deliver(lb, ft)
            lb.inject_rx(b'\r#DIDADIT#\r' + dd.build_block(dd.INFO, dd.text_block_data(tags.items())))
            new = lb.rx.ft_obj
        self.assertIsNotNone(new)                           # the header was not discarded: a new reception
        self.assertIsNot(new, ft)
        self.assertIsNone(lb.rx.ft_discard)
        self.assertEqual(len(self.notes), 1)

    def test_own_transfer_ends_it(self):
        conn = mock.Mock(ft_obj=None, spec=['ft_obj', 'ft_discard', 'send_sys_Msg_to_gui'])
        conn.send_sys_Msg_to_gui = self.notes.append
        conn.ft_discard = ft_mod.SessionDiscard(conn, 500)
        self.assertEqual(ft_mod.ft_discard_rx(conn, BLOCK_REST), b'')
        conn.ft_obj = mock.Mock(done=True)                  # the aborted one, not taken away yet: still a rest
        self.assertEqual(ft_mod.ft_discard_rx(conn, BLOCK_REST), b'')
        conn.ft_obj = mock.Mock(done=False)                 # our own new transfer runs
        self.assertEqual(ft_mod.ft_discard_rx(conn, BLOCK_REST), BLOCK_REST)
        self.assertIsNone(conn.ft_discard)
        self.assertEqual(len(self.notes), 1)
        self.assertIn(f'({500 + 2 * len(BLOCK_REST)} ', self.notes[0])

    def test_yapp_start_ends_it(self):
        conn = mock.Mock(ft_obj=None, spec=['ft_obj', 'ft_discard', 'send_sys_Msg_to_gui'])
        conn.ft_discard = ft_mod.SessionDiscard(conn)
        self.assertEqual(ft_mod.ft_discard_rx(conn, b'xx\x05\x01yy\xc0'), b'')    # SI inside data: a rest
        self.assertEqual(ft_mod.ft_discard_rx(conn, b'\x05\x01'), b'\x05\x01')   # SI frame: YAPP starts
        self.assertIsNone(conn.ft_discard)

    def test_off_keeps_the_old_behaviour(self):
        with ft_env(self.dl, bin_abort_drain_s=0):
            lb = FtLoopback(link_frames=2)
            ft = self.receiving(lb)
            self.abort_and_deliver(lb, ft)
        self.assertIsNone(lb.rx.ft_obj)
        self.assertIsNone(lb.rx.ft_discard)
        self.assertIn(dd.FEND, lb.rx.qso_rx)                # the blocks on the way, as before
        self.assertEqual(self.notes, [])


class TestTimeoutAbort(_Base):
    """ FT-QSO1 (Testwache funk sim seed 9): our engine gives up in RECV while the link stands still; when it moves
        again, the peer sends on until our ABORT block reaches it, one frame in 20-55 s - 1152 bytes of blocks were
        QSO text, with a quiet time of 15 s still 1024 """

    def test_slow_rest_after_giving_up_is_not_qso(self):
        with ft_env(self.dl, bin_abort_drain_s=15):
            lb = FtLoopback(link_frames=2)
            ft = self.receiving(lb)
            lb.link_frames = 0                              # the link stands still (answers lost over the digi)
            ft.class_protocol.engine.abort('Timeout')       # what _on_timeout does
            for _ in range(3):
                self.clock.t += 40
                lb.step()
            self.assertTrue(lb.rx.tx_wire)                  # our ABORT block waits for the link
            lb.link_frames = 1                              # the link moves again, slowly
            for _ in range(60):
                self.clock.t += 40                          # one frame in 40 s, longer than the quiet time
                lb.step()
            self.assertIsNone(lb.rx.ft_obj)
            lb.inject_rx(b'hello again\r')
            lb.step()
        self.assertEqual(lb.rx.qso_rx, b'hello again\r')
        self.assertEqual(len(self.notes), 1)

    def test_off(self):
        with ft_env(self.dl, bin_abort_drain_s=0):
            lb = FtLoopback(link_frames=2)
            ft = self.receiving(lb)
            ft.class_protocol.engine.abort('Timeout')
            for _ in range(60):
                lb.step()
        self.assertIsNone(lb.rx.ft_obj)
        self.assertIn(dd.FEND, lb.rx.qso_rx)


class TestTextFrame(unittest.TestCase):
    def test_text_and_blocks(self):
        t = ft_mod._is_text_frame
        self.assertTrue(t(b'hello\r'))
        self.assertTrue(t('Grüße aus München\r'.encode('latin-1')))
        self.assertTrue(t('Grüße\r\n\tok'.encode('utf-8')))
        self.assertFalse(t(b''))
        self.assertFalse(t(dd.build_block(dd.DATA, dd.pack_data(0, b'plain text'), md5=b'0' * 16)))
        self.assertFalse(t(b'text\xc0'))                     # FEND: the end of a block
        self.assertFalse(t(b'abc\x00def'))
        self.assertFalse(t(bytes(range(256))))


if __name__ == '__main__':
    unittest.main()
