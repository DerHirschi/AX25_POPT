"""
TB-FG-4 (R75 report remote GUI on a bad network, KOORDINATION>WEB-43): the Tk thread never waits for a stalled
request of another thread on the control connection. NetClient keeps one request at a time there (_ctl_lock); the
main thread waits TK_LOCK_WAIT_S at most, then nothing is sent - the login stays, no resume, no lost. Since WEB-56
the caller gets CtlBusy (a refusal, 'try again'), no longer 'no connection' (test_net_client_ctl_busy_web56.py).
Other threads wait as before. Netzstoer check (hang 14 while a query_async waits): the main thread's query came
back after 10.2 s before, now after TK_LOCK_WAIT_S.

Counter check: on 103086a3e the main thread waits for the lock (the time test fails). Loopback only, calls MD<n>xxx.
"""
import threading
import time
import unittest

from core.ui_port.net import client as nc
from test_gui_net_client_r71 import Base


class TestCtlLock(Base):
    def hold(self, c, seconds):
        held = threading.Event()

        def run():
            with c._ctl_lock:
                held.set()
                time.sleep(seconds)
        th = threading.Thread(target=run, daemon=True)
        th.start()
        held.wait(2)
        self.addCleanup(th.join, seconds + 2)

    def test_main_thread_does_not_wait(self):
        c, events, _ = self.logged_in()
        self.hold(c, 3.0)                       # a request of the sender thread hangs in a stall
        t0 = time.monotonic()
        with self.assertRaises(nc.CtlBusy):
            c.query('channels')
        took = time.monotonic() - t0
        self.assertLess(took, nc.TK_LOCK_WAIT_S + 0.5)
        self.assertGreaterEqual(took, nc.TK_LOCK_WAIT_S - 0.05)
        self.assertEqual(c.state, 'connected')  # nothing sent: no resume, no lost
        self.assertEqual([f['state'] for k, f in events if k == 'client_state'], ['connected'])

    def test_main_thread_call_not_sent_is_refused_not_unknown(self):
        c, _events, _ = self.logged_in()
        self.hold(c, 2.0)
        with self.assertRaises(nc.CtlBusy):
            c.call('zzgui.mark', n=1)
        self.assertEqual(self.ran, [])          # it never went out

    def test_other_thread_waits_as_before(self):
        c, _events, _ = self.logged_in()
        self.hold(c, 1.0)
        got = []
        th = threading.Thread(target=lambda: got.append(c.query('channels')), daemon=True)
        t0 = time.monotonic()
        th.start()
        th.join(5)
        self.assertTrue(got)
        self.assertGreater(time.monotonic() - t0, 0.7)

    def test_free_lock_no_wait(self):
        c, _events, _ = self.logged_in()
        t0 = time.monotonic()
        self.assertIsInstance(c.query('channels'), (list, tuple, dict))
        self.assertLess(time.monotonic() - t0, 2.0)
        self.assertFalse(c._ctl_lock.locked())


if __name__ == '__main__':
    unittest.main()
