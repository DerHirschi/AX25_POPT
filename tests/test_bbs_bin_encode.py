"""TESTBBS>BBS-45 F1: the B1 encoding of a long mail ran in the BBS tasker on the main thread, once per forward
partner (62 kB: 11 s stand still of the whole station). Now a long mail is encoded once by a worker thread and
queued when ready; short mails as before. Calls invented (MD<n>xxx)."""
import cli  # noqa: F401  (import order)
import logging
import threading
import unittest
from unittest import mock

from bbs import bbs_bin_encode as be

BIG = b'Zeile 1234567890 abcdefghijklmnopqrstuvwxyz\r\n' * 400        # > SYNC_MAX


class Encoder(unittest.TestCase):

    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        self.calls = []
        self.gate = threading.Event()
        self.ready = threading.Event()

    def enc(self, content, title):
        self.calls.append((threading.current_thread() is threading.main_thread(), len(content)))
        self.gate.wait(5)
        return b'B1:' + title.encode()

    def test_short_mail_at_once(self):
        e = be.BinEncoder(encode=lambda c, t: b'X' + c)
        self.assertEqual(e.get('1_MD2BBS', 'T', b'abc'), b'Xabc')

    def test_long_mail_off_main_thread_once(self):
        e = be.BinEncoder(on_ready=self.ready.set, encode=self.enc)
        self.assertIsNone(e.get('7_MD4BBS', 'T', BIG))           # not ready: caller does not wait
        self.assertIsNone(e.get('7_MD4BBS', 'T', BIG))           # second partner: no second job
        self.assertTrue(e.busy())
        self.gate.set()
        self.assertTrue(self.ready.wait(5))
        self.assertEqual(e.get('7_MD4BBS', 'T', BIG), b'B1:T')
        self.assertEqual(e.get('7_MD4BBS', 'T', BIG), b'B1:T')   # from the cache
        self.assertEqual(self.calls, [(False, len(BIG))])

    def test_changed_content_is_encoded_again(self):
        self.gate.set()
        e = be.BinEncoder(on_ready=self.ready.set, encode=self.enc)
        e.get('7_MD4BBS', 'T', BIG)
        self.assertTrue(self.ready.wait(5))
        self.ready.clear()
        self.assertIsNone(e.get('7_MD4BBS', 'T', BIG + b'x'))
        self.assertTrue(self.ready.wait(5))
        self.assertEqual(len(self.calls), 2)

    def test_worker_error_falls_back_to_the_caller(self):
        fails = [True]

        def enc(content, title):
            if fails.pop(0) if fails else False:
                raise ValueError('boom')
            return b'OK'
        e = be.BinEncoder(on_ready=self.ready.set, encode=enc)
        self.assertIsNone(e.get('7_MD4BBS', 'T', BIG))
        self.assertTrue(self.ready.wait(5))
        self.assertEqual(e.get('7_MD4BBS', 'T', BIG), b'OK')     # once more in the caller, no endless job

    def test_cache_bounded(self):
        e = be.BinEncoder()
        for i in range(be.CACHE_MAX + 5):
            e._done[(str(i), 'x')] = b'y'
            e._prune()
        self.assertEqual(len(e._done), be.CACHE_MAX)

    def test_real_encoder_output_unchanged(self):
        from bbs.bbs_fnc import encode_fa_header
        e = be.BinEncoder(on_ready=self.ready.set)
        self.assertIsNone(e.get('7_MD4BBS', 'Titel', BIG))
        self.assertTrue(self.ready.wait(30))
        self.assertEqual(e.get('7_MD4BBS', 'Titel', BIG), bytes(encode_fa_header(mail_content=BIG, title='Titel')))


class QueueBuild(unittest.TestCase):
    """ bbs_main leaves a long binary mail out of the queue until it is encoded, then builds the queue again """

    def test_queued_when_ready(self):
        from bbs.bbs_main import BBS
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        bbs = BBS.__new__(BBS)
        bbs._logTag = 'T '
        bbs._pms_cfg = {'bin_mode': True}
        bbs._fwd_cfg = {'MD2BBS': {'dest_call': 'MD2BBS'}}
        bbs._fwd_BBS_q = {'MD2BBS': {'bbs_fwd_q': {}}}
        bbs._tasker_q_prio, bbs._tasker_q = [], []
        task = ('F1', '7_MD4BBS', '7', 'MD8TES', 'MD4BBS', 'MD4BBS', 'MD3USR', 'MD2BBS', 'MD2BBS', 'MD2BBS',
                str(len(BIG)), 'Test', 'P', 'F', '0', '')
        bbs._db = mock.MagicMock()
        bbs._db.pms_get_active_fwd_q.return_value = [task]
        bbs._db.bbs_get_outMsg_by_BID.return_value = [('7_MD4BBS', 'Test', b'Test\rR:261221/0200z @:MD4BBS\r', BIG)]
        gate = threading.Event()

        def enc(**kw):
            self.assertIsNot(threading.current_thread(), threading.main_thread())
            gate.wait(5)
            return b'BIN'
        with mock.patch('bbs.bbs_main.encode_fa_header', side_effect=enc):
            bbs._build_new_fwd_Q_task()
            self.assertEqual(bbs._fwd_BBS_q['MD2BBS']['bbs_fwd_q'], {})
            gate.set()
            bbs._bin_encoder._worker and bbs._bin_encoder._worker.join(5)
            self.assertIn('_build_new_fwd_Q', bbs._tasker_q_prio)    # the worker asked for a new build
            bbs._build_new_fwd_Q_task()
        self.assertEqual(bbs._fwd_BBS_q['MD2BBS']['bbs_fwd_q']['7_MD4BBS']['comp_msg'], b'BIN')

    def test_build_does_not_wait_for_the_real_encoder(self):
        """ KOORDINATION>BBS-53: time limit - a 62 kB bulletin for two partners, the real LZHUF encoder """
        import random
        import time
        from bbs.bbs_main import BBS
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        rng = random.Random(3)
        words = [bytes(rng.choice(b'abcdefghijklmnopqrstuvwxyz') for _ in range(rng.randint(2, 9))) for _ in range(800)]
        big = b'\r'.join(b'%04d ' % i + b' '.join(rng.choice(words) for _ in range(10)) for i in range(900))
        bbs = BBS.__new__(BBS)
        bbs._logTag = 'T '
        bbs._pms_cfg = {'bin_mode': True}
        bbs._fwd_cfg = {c: {'dest_call': c} for c in ('MD2BBS', 'MD3BBS')}
        bbs._fwd_BBS_q = {c: {'bbs_fwd_q': {}} for c in ('MD2BBS', 'MD3BBS')}
        bbs._tasker_q_prio, bbs._tasker_q = [], []
        tasks = [(f'F{n}', '9_MD4BBS', '9', 'MD8TES', 'MD4BBS', 'MD4BBS', 'TST', 'WW', 'WW', c,
                  str(len(big)), 'Test', 'B', 'F', '0', '') for n, c in enumerate(('MD2BBS', 'MD3BBS'))]
        bbs._db = mock.MagicMock()
        bbs._db.pms_get_active_fwd_q.return_value = tasks
        bbs._db.bbs_get_outMsg_by_BID.return_value = [('9_MD4BBS', 'Test', b'Test\rR:261221/0200z @:MD4BBS\r', big)]
        t = time.perf_counter()
        bbs._build_new_fwd_Q_task()
        self.assertLess(time.perf_counter() - t, 0.5)               # was 2 x 5.5 s on a small box
        bbs._bin_encoder._worker.join(60)
        bbs._build_new_fwd_Q_task()
        msgs = [bbs._fwd_BBS_q[c]['bbs_fwd_q']['9_MD4BBS']['comp_msg'] for c in ('MD2BBS', 'MD3BBS')]
        self.assertIs(msgs[0], msgs[1])                             # encoded once for both partners


if __name__ == '__main__':
    unittest.main()
