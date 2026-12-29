"""
KOORDINATION>WEB-56 (live log of a remote GUI on a slow link: 'NetClient: control connection busy - query from the
GUI thread not sent', then 'GUI: query monitor failed: monitor: no connection to the core'):
(a) the GUI thread that finds the control connection in use longer than TK_LOCK_WAIT_S gets CtlBusy - a refusal
    'try again', never the text of a lost connection (ui_access.no_connection is False, transport passes it on);
(b, interim) the GUI thread goes first: while it waits, the next part of a large result waits for it. A part shorter
    than TK_LOCK_WAIT_S no longer makes the GUI's queries fail during the whole transfer.
The control connection is a stand-in with the link time of each request; the parts come from the real TransferStore.
Example address RFC 5737, no socket.
"""
import threading
import time
import unittest

from core.ui_port import wire
from core.ui_port.commands import CommandRefused
from core.ui_port.net import client as nc
from core.ui_port.net.transfers import TransferStore
from gui.guiMain import ui_access

SMALL = {'entries': [], 'seq': 1, 'more': False}
PART = 16 * 1024            # small parts: many of them, each part_s on the line


class LinkCtl:
    """ stands for _Conn: each part request takes part_s on the line, other requests small_s """

    def __init__(self, part_s, small_s=0.01, rows=4000):
        self.part_s, self.small_s = part_s, small_s
        self.store = TransferStore(part_bytes=PART)
        self.big = wire.dumps({'rows': ['x' * 100] * rows}).encode('utf-8')

    def request(self, method, way, body=None, token='', timeout=0.0):
        if way == 'query' and body['name'] == 'big':
            meta, part0 = self.store.offer('L1', 'big', self.big)
            time.sleep(self.part_s)
            return 200, {'transfer': meta, 'part': {'n': 0, 'data': part0}}
        if way == 'part':
            if body.get('cancel'):
                self.store.cancel('L1', body['transfer'])
                return 200, {}
            data, of, secret = self.store.part('L1', body['transfer'], body['n'])
            time.sleep(self.part_s)
            return 200, {'transfer': body['transfer'], 'n': body['n'], 'of': of, 'data': data, 'secret': secret}
        time.sleep(self.small_s)
        return 200, {'value': SMALL}

    def close(self):
        pass


def client(ctl):
    c = nc.NetClient('192.0.2.10', 10094, tls=False)
    c._ctl, c._token, c._gen = ctl, 'T', 1
    c._part_bytes = PART
    return c


def hold(c, seconds):
    held = threading.Event()

    def run():
        with c._ctl_lock:
            held.set()
            time.sleep(seconds)
    th = threading.Thread(target=run, daemon=True)
    th.start()
    held.wait(2)
    return th


class TestBusyText(unittest.TestCase):
    def test_busy_is_a_refusal_not_no_connection(self):
        c = client(LinkCtl(0.0))
        th = hold(c, 1.0)
        with self.assertRaises(nc.CtlBusy) as cm:
            c.query('monitor', since=0)
        th.join(3)
        text = str(cm.exception)
        self.assertIn(nc.CTL_BUSY, text)
        self.assertNotIn(nc.NO_CONNECTION, text)
        self.assertIsInstance(cm.exception, CommandRefused)        # every GUI caller handles it as a refusal
        self.assertNotIsInstance(cm.exception, OSError)             # transport() would make it 'no connection'
        self.assertFalse(ui_access.no_connection(text))

    def test_transport_passes_it_on(self):
        c = client(LinkCtl(0.0))
        c.origin = 'net'
        th = hold(c, 1.0)
        with self.assertRaises(nc.CtlBusy) as cm:
            ui_access.transport(c.query, 'monitor', 'monitor', since=0)
        th.join(3)
        self.assertNotIn(ui_access.NO_CONNECTION, str(cm.exception))

    def test_free_line_answers(self):
        c = client(LinkCtl(0.0))
        self.assertEqual(c.query('monitor', since=0), SMALL)
        self.assertFalse(c._ctl_lock.locked())


class TestGuiThreadFirst(unittest.TestCase):
    def test_waiting_gui_thread_before_a_waiting_other_thread(self):
        lock = nc._CtlLock()
        order = []
        gate = threading.Event()

        def holder():
            with lock:
                gate.wait(2)
        th = threading.Thread(target=holder, daemon=True)
        th.start()
        time.sleep(0.05)

        def other():
            lock.acquire(False)
            order.append('other')
            lock.release()
        tb = threading.Thread(target=other, daemon=True)
        tb.start()
        time.sleep(0.05)                                    # the other thread waits for the line now
        threading.Timer(0.05, gate.set).start()             # the holder lets go while the GUI thread waits
        self.assertTrue(lock.acquire(True, 2))
        order.append('gui')
        time.sleep(0.05)
        lock.release()
        tb.join(2)
        th.join(2)
        self.assertEqual(order, ['gui', 'other'])

    def test_gui_thread_gives_up_after_its_wait(self):
        lock = nc._CtlLock()
        th = threading.Thread(target=lambda: (lock.acquire(False), time.sleep(0.6), lock.release()), daemon=True)
        th.start()
        time.sleep(0.05)
        t0 = time.monotonic()
        self.assertFalse(lock.acquire(True, 0.2))
        self.assertLess(time.monotonic() - t0, 0.5)
        th.join(2)
        self.assertFalse(lock.locked())
        with self.assertRaises(RuntimeError):
            lock.release()

    def test_gui_queries_go_through_during_a_transfer(self):
        """ parts of 0.1 s on the line (below TK_LOCK_WAIT_S): before, the parts thread took the line again at once
        and most GUI queries were busy; now every one goes out between two parts """
        ctl = LinkCtl(part_s=0.1)
        c = client(ctl)
        result = {}

        def big():
            try:
                _status, answer = c._ctl_request(c._gen, 'query', {'name': 'big', 'args': {}})
                result['value'] = c._pull(c._gen, 'big', answer)
            except Exception as ex:     # noqa: BLE001 - reported by the assert below
                result['error'] = repr(ex)
        th = threading.Thread(target=big, daemon=True)
        th.start()
        time.sleep(0.05)
        ok = busy = 0
        while th.is_alive():
            try:
                c.query('monitor', since=0)
                ok += 1
            except nc.CtlBusy:
                busy += 1
            time.sleep(0.03)
        th.join(1)
        self.assertNotIn('error', result)
        self.assertEqual(len(result['value']['rows']), 4000)       # the large result is whole
        self.assertGreater(ok, 5)
        self.assertEqual(busy, 0)


if __name__ == '__main__':
    unittest.main()
