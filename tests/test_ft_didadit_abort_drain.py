"""
FT bug hunt r42 (live A->TEST02->TEST03->B, DIDADIT 300 KB, 5 % loss): after the RECEIVER aborted, the blocks already
on the way (L2 buffers of the nodes, ~2.5 KB) arrived after the end of the transfer and showed as binary data in the
QSO window. Now they are discarded up to the first text frame of the peer or bin_abort_drain_s without data.
"""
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


class TestReceiverAbort(_Base):
    def test_blocks_on_the_way_are_not_qso(self):
        with ft_env(self.dl):
            lb = FtLoopback(link_frames=2)
            ft = self.receiving(lb)
            on_the_way = len(lb.tx.tx_wire)
            self.abort_and_deliver(lb, ft)
            self.assertIs(lb.rx.ft_obj, ft)                 # still discarding: no header detection, no QSO
            lb.inject_rx(b'hello after the abort\r')        # the first text of the peer ends it
            for _ in range(3):
                lb.step()
        self.assertIsNone(lb.rx.ft_obj)
        self.assertEqual(lb.rx.qso_rx, b'hello after the abort\r')
        self.assertTrue(lb.tx.ft_obj is None or lb.tx.ft_obj.done)
        self.assertEqual(len(self.notes), 1)
        got = int(self.notes[0].split('(')[1].split()[0])
        self.assertGreaterEqual(got, on_the_way)            # all that was on the way, maybe a frame more

    def test_quiet_time_ends_it(self):
        with ft_env(self.dl, bin_abort_drain_s=15):
            lb = FtLoopback(link_frames=2)
            ft = self.receiving(lb)
            self.abort_and_deliver(lb, ft)
            self.clock.t += 14
            lb.step()
            self.assertIs(lb.rx.ft_obj, ft)
            self.clock.t += 2
            for _ in range(3):
                lb.step()
        self.assertIsNone(lb.rx.ft_obj)
        self.assertEqual(lb.rx.qso_rx, b'')
        self.assertEqual(len(self.notes), 1)

    def test_off_keeps_the_old_behaviour(self):
        with ft_env(self.dl, bin_abort_drain_s=0):
            lb = FtLoopback(link_frames=2)
            ft = self.receiving(lb)
            self.abort_and_deliver(lb, ft)
        self.assertIsNone(lb.rx.ft_obj)
        self.assertIn(dd.FEND, lb.rx.qso_rx)                # the blocks on the way, as before
        self.assertEqual(self.notes, [])



class TestTimeoutAbort(_Base):
    """ FT-QSO1 (Testwache funk sim seed 9): our engine gives up in RECV while the link stands still; when it moves
        again, the peer sends on until our ABORT block reaches it - 1152 bytes of blocks were QSO text """

    def give_up_on_a_standing_link(self, lb, ft):
        lb.link_frames = 0                                  # the link stands still (answers lost over the digi)
        ft.class_protocol.engine.abort('Timeout')           # what _on_timeout does
        for _ in range(3):
            lb.step()
        self.assertIs(lb.rx.ft_obj, ft)
        self.assertTrue(lb.rx.tx_wire)                      # our ABORT block waits for the link

    def test_blocks_after_giving_up_are_not_qso(self):
        with ft_env(self.dl, bin_abort_drain_s=15):
            lb = FtLoopback(link_frames=2)
            ft = self.receiving(lb)
            self.give_up_on_a_standing_link(lb, ft)
            self.clock.t += 60                              # longer than the quiet time: the ABORT block holds it
            lb.step()
            self.assertIs(lb.rx.ft_obj, ft)
            lb.link_frames = 2                              # the link moves again
            for _ in range(60):
                lb.step()
            lb.inject_rx(b'hello again\r')
            for _ in range(3):
                lb.step()
        self.assertIsNone(lb.rx.ft_obj)
        self.assertEqual(lb.rx.qso_rx, b'hello again\r')
        self.assertEqual(len(self.notes), 1)

    def test_a_link_that_never_moves_ends_it(self):
        with ft_env(self.dl, bin_abort_drain_s=15):
            lb = FtLoopback(link_frames=2)
            ft = self.receiving(lb)
            self.give_up_on_a_standing_link(lb, ft)
            self.clock.t += 15 * ft_mod.DD_DRAIN_HOLD_MAX - 1
            lb.step()
            self.assertTrue(ft.rx_drain_dd)                 # held by the ABORT block
            self.clock.t += 17
            for _ in range(3):
                lb.step()
        self.assertFalse(ft.rx_drain_dd)                    # bounded: the discarding ends
        self.assertEqual(self.notes, [])                    # nothing came, nothing discarded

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
