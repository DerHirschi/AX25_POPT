"""
DEV-Core C1: pieces for running the core without GUI
(bounded buffers, QSO store, stop requests, console setup parsing, thread wait timeout).
"""
import threading
import time
import unittest

from classes.CLbuffers import ListBuffer
from core.core_buffers import BoundedBuffer
from core.qso_store import QsoStore


class TestBoundedBuffer(unittest.TestCase):

    def test_keeps_newest_and_counts_drops(self):
        buf = BoundedBuffer(3)
        for i in range(5):
            buf.buffer_write(i)
        self.assertEqual(buf.length, 3)
        self.assertEqual(buf.get_dropped(), 2)
        self.assertEqual(buf.buffer_read_n(10), [2, 3, 4])
        self.assertTrue(buf.is_empty)

    def test_listbuffer_contract(self):
        # same results as ListBuffer for the methods the core uses
        for buf in (ListBuffer(), BoundedBuffer(100)):
            self.assertIsNone(buf.buffer_read_n(5))
            self.assertEqual(buf.buffer_read_all(), [])
            self.assertIsNone(buf.buffer_read)
            for i in range(4):
                buf.buffer_write(i)
            self.assertEqual(buf.buffer_read_n(2), [0, 1])
            self.assertEqual(buf.buffer_read, 2)
            self.assertEqual(buf.buffer_read_all(), [3])

    def test_maxlen(self):
        with self.assertRaises(ValueError):
            BoundedBuffer(0)


class _Conn:
    def __init__(self, uid):
        self.uid = uid
        self.rx_tx_buf_guiData = ListBuffer()


class TestQsoStore(unittest.TestCase):

    def test_drain_empties_conn_buffer(self):
        store = QsoStore()
        conn = _Conn('MD1ABC:MD2ABC')
        conn.rx_tx_buf_guiData.buffer_write(('RX', b'hello'))
        conn.rx_tx_buf_guiData.buffer_write(('TX', b'hi'))
        self.assertEqual(store.drain_conn(conn), 2)
        self.assertTrue(conn.rx_tx_buf_guiData.is_empty)
        qso = store.get_qso('MD1ABC:MD2ABC')
        self.assertEqual([(t, d) for _ts, t, d in qso], [('RX', b'hello'), ('TX', b'hi')])
        self.assertEqual(store.drain_conn(conn), 0)

    def test_byte_limit(self):
        store = QsoStore(max_bytes=100)
        conn = _Conn('u')
        for _ in range(50):
            conn.rx_tx_buf_guiData.buffer_write(('RX', b'x' * 10))
        store.drain_conn(conn)
        self.assertLessEqual(store.get_size('u'), 100)
        self.assertEqual(len(store.get_qso('u')), 10)

    def test_entry_limit(self):
        # soak R39: many tiny entries; the byte limit alone let a ring hold 64 Ki of them
        store = QsoStore(max_entries=5)
        conn = _Conn('u')
        for i in range(20):
            conn.rx_tx_buf_guiData.buffer_write(('RX', bytes([65 + i])))
        store.drain_conn(conn)
        self.assertEqual([d for _ts, _t, d in store.get_qso('u')], [b'P', b'Q', b'R', b'S', b'T'])
        self.assertEqual(store.get_size('u'), 5)

    def test_conn_limit(self):
        store = QsoStore(max_conn=2)
        for uid in ('a', 'b', 'c'):
            conn = _Conn(uid)
            conn.rx_tx_buf_guiData.buffer_write(('RX', b'1'))
            store.drain_conn(conn)
            time.sleep(0.01)
        self.assertEqual(sorted(store.get_uids()), ['b', 'c'])


class TestShutdownRequest(unittest.TestCase):

    def test_first_sets_event_second_exits(self):
        from core.headless import ShutdownRequest
        codes = []
        req = ShutdownRequest(exit_fnc=codes.append)
        req.request('SIGTERM')
        self.assertTrue(req.is_set())
        self.assertEqual(codes, [])
        req.request('SIGINT')
        self.assertEqual(codes, [1])

    def test_run_core_closes(self):
        from core.headless import ShutdownRequest, run_core

        class _Core:
            is_running = True
            closed = 0

            def close_popt(self):
                self.closed += 1

        core = _Core()
        req = ShutdownRequest(exit_fnc=lambda c: None)
        threading.Timer(0.2, req.request, args=('test',)).start()
        run_core(core, req, poll=0.05)
        self.assertEqual(core.closed, 1)
        self.assertTrue(req.done.is_set())


class TestConsoleSetup(unittest.TestCase):

    def test_lang(self):
        from core.console_setup import _lang_from_str
        self.assertEqual(_lang_from_str('de'), 0)
        self.assertEqual(_lang_from_str('EN'), 1)
        self.assertEqual(_lang_from_str('1'), 1)
        self.assertIsNone(_lang_from_str('XX'))
        self.assertIsNone(_lang_from_str(''))

    def test_no_terminal_no_call(self):
        from core.console_setup import run_console_setup
        self.assertFalse(run_console_setup(None, interactive=False))


class TestThreadWaitTimeout(unittest.TestCase):

    def test_timeout(self):
        from core.thread_manager import ThreadManager
        tm = ThreadManager(None)
        stop = threading.Event()
        # thread hangs far longer than the limit below, so the limit really tests the timeout
        tm.add_thread(threading.Thread(target=stop.wait, args=(120,), name='hang_test'))
        t0 = time.monotonic()
        alive = tm.wait_for_GC_threads(timeout=0.3)
        self.assertLess(time.monotonic() - t0, 5)
        self.assertEqual(alive, ['hang_test'])
        stop.set()
        self.assertEqual(tm.wait_for_GC_threads(timeout=30), [])


if __name__ == '__main__':
    unittest.main()
