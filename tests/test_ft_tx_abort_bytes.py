"""
FT bug hunt r42 (live A->B over TEST02/TEST03 with 25 % loss): an aborted #BIN# send was recorded with the whole file
as sent ('END ABORT bytes=1048576' in the FT log, the same in the transfer history), because the abort empties the
send buffers before the end is recorded. Now the bytes that never went on the link are kept (tx_unsent).
"""
import logging
import os
import shutil
import tempfile
import unittest
from unittest import mock

from ax25.ax25_ft import ft_history, ft_log
from ft_loopback import FtLoopback, ft_env

DATA = os.urandom(20000)


class _Base(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.mkdtemp(prefix='ft_txab_')
        self.dl = os.path.join(self.base, 'dl')
        os.makedirs(self.dl)
        self.src = os.path.join(self.base, 'src.bin')
        with open(self.src, 'wb') as fh:
            fh.write(DATA)
        self.addCleanup(shutil.rmtree, self.base, True)

    def slow_link(self, protocol='AutoBin', steps=12):
        """ a slow link: at most 2 frames of 128 bytes per step; the receiver got part of the file """
        lb = FtLoopback(link_frames=2)
        ft = lb.start_tx(self.src, protocol)
        for _ in range(steps):
            lb.step()
        self.assertFalse(ft.done)
        return lb, ft

    def unsent_now(self, lb, ft) -> int:
        return len(ft.ft_tx_buf) + len(lb.tx.tx_wire)

    def entry(self):
        got = [e for e in ft_history.entries() if e['dir'] == 'TX']
        self.assertEqual(len(got), 1)
        return got[0]


class TestOwnAbort(_Base):
    def test_history_and_log_count_what_went_out(self):
        with ft_env(self.dl):
            lb, ft = self.slow_link()
            unsent = self.unsent_now(lb, ft)
            self.assertGreater(unsent, 0)
            with mock.patch.object(ft_log, 'enabled', lambda: True), \
                    self.assertLogs(ft_log.FT_LOG, level=logging.INFO) as log:
                ft.ft_abort()
                lb.run(200)
            e = self.entry()
        sent = len(DATA) - unsent
        self.assertEqual((e['result'], e['bytes'], e['size']), ('ABORT', sent, len(DATA)))
        self.assertLess(0, sent)
        self.assertTrue(any(f'END ABORT bytes={sent} ' in line for line in log.output), log.output)

    def test_done_counts_the_whole_file(self):
        with ft_env(self.dl):
            lb = FtLoopback()
            lb.start_tx(self.src, 'AutoBin')
            self.assertTrue(lb.run())
            e = self.entry()
        self.assertEqual((e['result'], e['bytes']), ('DONE', len(DATA)))


class TestPeerAbort(_Base):
    def test_receiver_aborts(self):
        with ft_env(self.dl):
            lb, ft = self.slow_link()
            lb.rx.ft_obj.request_abort()
            for _ in range(3):
                lb.rx._ft_cron()
            lb.run(200)
            e = self.entry()
        self.assertEqual(e['result'], 'ABORT')
        self.assertLess(e['bytes'], len(DATA))
        self.assertGreater(e['bytes'], 0)



class TestAbortNote(_Base):
    """ FBB (BPUT, live r42) ignores '#ABORT#' and keeps waiting for the rest; the operator gets one QSO line """
    def setUp(self):
        super().setUp()
        from cfg.popt_config import POPT_CFG
        patch = mock.patch.object(POPT_CFG, 'get_guiCFG_language', lambda *a: 1)
        patch.start()
        self.addCleanup(patch.stop)

    def test_own_abort_tells_the_bytes_not_sent(self):
        with ft_env(self.dl):
            lb, ft = self.slow_link()
            notes = []
            lb.tx.send_sys_Msg_to_gui = notes.append
            unsent = self.unsent_now(lb, ft)
            ft.ft_abort()
            lb.run(200)
        self.assertEqual(len(notes), 1)
        self.assertTrue(notes[0].startswith(f'*** FT: sending aborted, {unsent} bytes not sent.'), notes)

    def test_no_note_when_the_receiver_aborts_or_all_was_sent(self):
        with ft_env(self.dl):
            lb, _ft = self.slow_link()
            notes = []
            lb.tx.send_sys_Msg_to_gui = notes.append
            lb.rx.ft_obj.request_abort()
            lb.run(200)
            lb2 = FtLoopback()
            lb2.tx.send_sys_Msg_to_gui = notes.append
            lb2.start_tx(self.src, 'AutoBin')
            self.assertTrue(lb2.run())
        self.assertEqual(notes, [])


if __name__ == '__main__':
    unittest.main()
