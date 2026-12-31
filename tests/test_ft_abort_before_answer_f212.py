"""
F212-1 (TESTWACHE-212 module 2, tests/test_cli_states_ft_get_tw.py): the sender aborts an AutoBIN send after its
'#BIN#' head, before the receiver's '#OK#' came in (no data sent yet, time_start 0). ft_abort only ended the
transfer then and sent no '#ABORT#': a receiver that answered '#OK#' meanwhile waited for data that never came
(real PoPT receiver: still in RX after 50 s). Rule (doc/protokolle/foreign_protocols_file_transfer.md 1): after a
head of ours the abort always says '#ABORT#'; before the head nothing went out, nothing is said.
"""
import os
import shutil
import tempfile
import unittest

from ft_loopback import FtLoopback, ft_env

DATA = os.urandom(5000)


class TestAbortBeforeTheAnswer(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.mkdtemp(prefix='ft_f212_')
        self.dl = os.path.join(self.base, 'dl')
        os.makedirs(self.dl)
        self.src = os.path.join(self.base, 'src.bin')
        with open(self.src, 'wb') as fh:
            fh.write(DATA)
        self.addCleanup(shutil.rmtree, self.base, True)

    def tx_frames(self, lb) -> bytes:
        return b''.join(f for who, f in lb.wire_log if who == lb.tx.my_call_str)

    def head_at_the_receiver(self, lb, ft):
        """ the head on the link, the receiver took it and answered; the answer is not back yet """
        for _ in range(10):
            lb.tx._ft_cron()
            if lb.tx.tx_wire:
                break
        self.assertIn(b'#BIN#', bytes(lb.tx.tx_wire))
        lb._move(lb.tx, lb.rx)
        for _ in range(10):
            lb.rx._ft_cron()
            if lb.rx.tx_wire:
                break
        self.assertTrue(bytes(lb.rx.tx_wire).startswith(b'#OK#'), bytes(lb.rx.tx_wire))
        self.assertIsNotNone(lb.rx.ft_obj, 'the receiver waits for the data')
        self.assertFalse(ft.time_start, 'no data sent yet: the moment of F212-1')

    def test_abort_after_the_head_says_abort(self):
        with ft_env(self.dl):
            lb = FtLoopback()
            ft = lb.start_tx(self.src, 'AutoBin')
            self.head_at_the_receiver(lb, ft)
            ft.ft_abort()
            lb.run(300)
            sent = self.tx_frames(lb)
            self.assertIn(b'#ABORT#', sent)
            self.assertNotIn(DATA[:64], sent, 'no data after the abort')
            self.assertIsNone(lb.tx.ft_obj, 'the sender ended')
            self.assertIsNone(lb.rx.ft_obj, 'the receiver ended too, it does not wait for data')
            self.assertFalse([n for n in os.listdir(self.dl) if not n.startswith('.')
                              and not n.endswith('.popt-part')], 'no finished file')

    def test_abort_before_the_head_says_nothing(self):
        """ counter-check: before the head nothing went out, so nothing is said """
        with ft_env(self.dl):
            lb = FtLoopback()
            ft = lb.start_tx(self.src, 'AutoBin')
            ft.ft_abort()
            lb.run(300)
            self.assertEqual(self.tx_frames(lb), b'')
            self.assertIsNone(lb.tx.ft_obj)


if __name__ == '__main__':
    unittest.main()
