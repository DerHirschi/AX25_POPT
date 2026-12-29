import cli  # noqa: F401  (import order: avoids circular imports)
""" KOORDINATION>CORE-229 (R80): the remote config's preload made queries of the GUI thread fail (CtlBusy after
TK_LOCK_WAIT_S: channel, chan.mine in the role test of P176). R79 held the preload in RemoteCopy (GUI_QUIET_S,
DEV-GUI 5af69295a); now the net client itself orders it: requests of a thread inside NetClient.yielding() take the
control line only after the GUI thread asked nothing for YIELD_QUIET_S, and while one of them holds the line the
GUI thread waits for it up to YIELD_HOLD_WAIT_S instead of being refused. Every other thread as before (WEB-56,
TB-FG-4). Counter-check: on ed934cb3e test_gui_waits_for_a_yielding_holder and test_yielding_waits_for_quiet
fail. Tk-free, no socket. """
import contextlib
import threading
import time
import unittest
from unittest import mock

from cfg import cfg_mirror as M
from cfg import cfg_remote_copy as R
from cfg.popt_config import Main_CFG
from core.ui_port.net import client as nc


def _in_thread(fn):
    out = {}

    def run():
        out['t0'] = time.monotonic()
        out['value'] = fn()
        out['t1'] = time.monotonic()
    t = threading.Thread(target=run, daemon=True)
    t.start()
    return t, out


def _hold(lock, low, seconds, started):
    def fn():
        lock.acquire(False, None, low=low)
        started.set()
        time.sleep(seconds)
        lock.release()
        return True
    return fn


class Lock(unittest.TestCase):
    def test_gui_waits_for_a_yielding_holder(self):
        lock = nc._CtlLock()
        started = threading.Event()
        t, _out = _in_thread(_hold(lock, True, 0.6, started))
        self.assertTrue(started.wait(2))
        t0 = time.monotonic()
        got = lock.acquire(True, nc.TK_LOCK_WAIT_S)
        took = time.monotonic() - t0
        self.assertTrue(got)            # the own preload: never a CtlBusy of the window
        self.assertGreater(took, nc.TK_LOCK_WAIT_S)
        lock.release()
        t.join(2)

    def test_gui_refused_after_the_hold_wait(self):
        lock = nc._CtlLock()
        started = threading.Event()
        with mock.patch.object(nc, 'YIELD_HOLD_WAIT_S', 0.5):
            t, _out = _in_thread(_hold(lock, True, 1.2, started))
            self.assertTrue(started.wait(2))
            t0 = time.monotonic()
            self.assertFalse(lock.acquire(True, nc.TK_LOCK_WAIT_S))      # a hanging preload: the bound holds
            self.assertLess(time.monotonic() - t0, 0.5 + 0.3)
        t.join(3)

    def test_other_holder_refused_as_before(self):
        lock = nc._CtlLock()
        started = threading.Event()
        t, _out = _in_thread(_hold(lock, False, 1.0, started))
        self.assertTrue(started.wait(2))
        t0 = time.monotonic()
        self.assertFalse(lock.acquire(True, nc.TK_LOCK_WAIT_S))          # TB-FG-4 unchanged
        self.assertLess(time.monotonic() - t0, nc.TK_LOCK_WAIT_S + 0.3)
        t.join(3)

    def test_yielding_waits_for_quiet(self):
        lock = nc._CtlLock()
        with mock.patch.object(nc, 'YIELD_QUIET_S', 0.4):
            self.assertTrue(lock.acquire(True, nc.TK_LOCK_WAIT_S))       # the GUI thread on the line
            lock.release()
            t, out = _in_thread(lambda: lock.acquire(False, None, low=True))
            t.join(3)
            self.assertTrue(out['value'])
            self.assertGreaterEqual(out['t1'] - out['t0'], 0.3)
            lock.release()

    def test_gui_request_meanwhile_moves_the_quiet_on(self):
        lock = nc._CtlLock()
        with mock.patch.object(nc, 'YIELD_QUIET_S', 0.4):
            lock.acquire(True, nc.TK_LOCK_WAIT_S)
            lock.release()
            t, out = _in_thread(lambda: lock.acquire(False, None, low=True))
            time.sleep(0.25)
            self.assertTrue(lock.acquire(True, nc.TK_LOCK_WAIT_S))       # the window asks again
            lock.release()
            t.join(3)
            self.assertGreaterEqual(out['t1'] - out['t0'], 0.25 + 0.3)
            lock.release()

    def test_others_never_wait_for_quiet(self):
        lock = nc._CtlLock()
        with mock.patch.object(nc, 'YIELD_QUIET_S', 5.0):
            lock.acquire(True, nc.TK_LOCK_WAIT_S)
            lock.release()
            t, out = _in_thread(lambda: lock.acquire(False, None))
            t.join(2)
            self.assertTrue(out['value'])                               # the sender thread as before
            lock.release()

    def test_before_any_gui_request_no_wait(self):
        lock = nc._CtlLock()
        t, out = _in_thread(lambda: lock.acquire(False, None, low=True))
        t.join(2)
        self.assertTrue(out['value'])
        lock.release()


class _Ctl:
    def __init__(self, lock):
        self.lock = lock
        self.low = []

    def request(self, method, way, body, token=None, timeout=None):
        self.low.append(self.lock._held_low)
        return 200, {'value': 1}


class Client(unittest.TestCase):
    def client(self):
        c = nc.NetClient('192.0.2.1', 10093, tls=False)
        c._ctl, c._token = _Ctl(c._ctl_lock), 't'
        c._maybe_tune = lambda gen: None
        return c

    def test_only_inside_yielding_and_only_off_the_gui_thread(self):
        c = self.client()

        def background():
            c._ctl_request(c._gen, 'query', {})
            with c.yielding():
                c._ctl_request(c._gen, 'query', {})
                with c.yielding():
                    pass
                c._ctl_request(c._gen, 'query', {})        # nested: still yielding
            c._ctl_request(c._gen, 'query', {})
        t, _out = _in_thread(background)
        t.join(3)
        self.assertEqual(c._ctl.low, [False, True, True, False])
        with c.yielding():                                 # in the GUI thread: nothing changes
            c._ctl_request(c._gen, 'query', {})
        self.assertEqual(c._ctl.low[-1], False)


class YieldingClient:
    origin = 'net'

    def __init__(self):
        self.asked = []
        self._on = threading.local()

    @contextlib.contextmanager
    def yielding(self):
        self._on.v = True
        try:
            yield self
        finally:
            self._on.v = False

    def query(self, name, **args):
        self.asked.append((args.get('area'), getattr(self._on, 'v', False),
                           threading.current_thread() is threading.main_thread()))
        return {'area': args.get('area'), 'version': 3, 'value': {}, 'epoch': 'e1'}


class RemoteCopyYields(unittest.TestCase):
    def test_the_loader_reads_inside_yielding(self):
        local = Main_CFG()
        client = YieldingClient()
        for p in (mock.patch.object(R, 'PAUSE_S', 0.0), mock.patch('cfg.cfg_mirror._main_cfg', lambda: local)):
            p.start()
            self.addCleanup(p.stop)
        mirror = M.CfgMirror(client=client)
        self.addCleanup(mirror.close)
        first = set(getattr(R, 'FIRST', ()))
        end = time.monotonic() + 5
        while time.monotonic() < end and len([a for a in client.asked if a[0] not in first]) < 3:
            time.sleep(0.01)
        loader = [a for a in client.asked if not a[2]]
        login = [y for a, y, _m in loader if a not in first]
        self.assertTrue(login)
        self.assertTrue(all(login))                             # the login's reads (rank 1) yield
        # GUI 446f7e6b2 (GUI>CORE-32): the ports and stations go first with rank 0 - never behind the GUI's quiet
        self.assertEqual([y for a, y, _m in loader if a in first], [False] * len(first & {a for a, *_ in loader}))

    def test_rank_0_never_yields(self):
        """ GUI>CORE-32: a change (and the ports and stations first) is read at once, never behind the GUI's quiet """
        local = Main_CFG()
        client = YieldingClient()
        for p in (mock.patch.object(R, 'PAUSE_S', 0.0), mock.patch('cfg.cfg_mirror._main_cfg', lambda: local)):
            p.start()
            self.addCleanup(p.stop)
        with mock.patch.object(R.RemoteCopy, 'prefetch', lambda self, areas=None: None):
            mirror = M.CfgMirror(client=client)
        self.addCleanup(mirror.close)
        mirror._remote.on_changed('digi_cfg', 99)               # rank 0
        end = time.monotonic() + 3
        while time.monotonic() < end and not client.asked:
            time.sleep(0.01)
        self.assertEqual(client.asked, [('digi_cfg', False, False)])


if __name__ == '__main__':
    unittest.main()
