"""
D6/S1 (KOORDINATION, NETROM-72): the routing worker never calls an L4 session under db.lock.
Connected, data (CLI, GUI, PRP) and the end are queued and handed over by
engine.dispatch_sessions() in the core thread (engine.core_task), in order. Bytes for a linked
AX.25 connection go into its locked buffer at once. Incoming sessions are built in the core thread.
Simulation like tests/test_routing_sim.py; the worker is modelled by _handle() under db.lock.
"""
import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
import threading
import time
import unittest
from types import SimpleNamespace

from ax25.ax25_netrom.l4 import Circuit, CONNECTED
from classes.CLbuffers import ByteArrayBuffer
from ax25.ax25_netrom.l4_session import NetRomL4Session
from core.routing.constants import INP
from tests import test_routing_sim as S


def lock_free(eng) -> bool:
    """db.lock is not held by anybody (checked from another thread: RLock is reentrant)."""
    result = []

    def probe():
        got = eng.db.lock.acquire(blocking=False)
        if got:
            eng.db.lock.release()
        result.append(got)
    t = threading.Thread(target=probe)
    t.start()
    t.join(2)
    return bool(result and result[0])


class CheckingSession(S.FakeSession):
    """Records for every callback whether db.lock was free and which thread called."""
    def __init__(self, eng, slow=0.0):
        super().__init__()
        self.eng = eng
        self.slow = slow
        self.calls = []             # (kind, lock_free, thread name)
        self.chunks = []
        self.in_cli = threading.Event()
        self.go_on = threading.Event()

    def _note(self, kind):
        self.calls.append((kind, lock_free(self.eng), threading.current_thread().name))

    def receive_netrom_data(self, data):
        self._note('data')
        self.chunks.append(bytes(data))
        if self.slow:
            # a slow CLI command (e.g. a big listing): the routing must not stand still meanwhile
            self.in_cli.set()
            self.go_on.wait(self.slow)
        super().receive_netrom_data(data)

    def on_netrom_connected(self):
        self._note('connected')
        super().on_netrom_connected()

    def on_netrom_disconnect(self, reason=''):
        self._note('end')
        super().on_netrom_disconnect(reason)


class DispatchBase(S.RoutingSimBase):
    typ_ab = INP
    typ_bc = INP

    def setUp(self):
        super().setUp()
        self.advance(15)
        for eng in (self.a, self.b, self.c):
            eng.dispatch_sessions()

    def worker_pump(self, dispatch=True):
        """Like engine._worker: every frame is handled under db.lock; core thread afterwards."""
        while S.WIRE:
            target, conn, pid, data = S.WIRE.pop(0)
            for eng in S.ENGINES.values():
                eng._sim_t += 1
            if pid == 'UI':
                continue
            with target.db.lock:
                target._handle(('rx', conn, pid, data))
            if dispatch:
                target.dispatch_sessions()

    def open_circuit(self, session):
        cir = self.a.l4.connect(session, 'CCC', 'USER1')
        self.assertIsNotNone(cir)
        self.worker_pump()
        self.assertEqual(session.state, 'connected')
        return cir


class TestNoLockInCallbacks(DispatchBase):
    def test_callbacks_run_without_db_lock(self):
        session = CheckingSession(self.a)
        cir = self.open_circuit(session)
        rcir = self.c.l4.active()[0]
        with self.c.db.lock:
            self.c.l4.queue_user_data(rcir, b'hello\r')
        self.advance(3)
        self.a.l4.request_disconnect(cir)
        self.advance(3)
        kinds = [kind for kind, _free, _thread in session.calls]
        self.assertEqual(kinds[0], 'connected')
        self.assertIn('data', kinds)
        self.assertEqual(kinds[-1], 'end')
        self.assertTrue(all(free for _kind, free, _thread in session.calls), session.calls)

    def test_worker_only_queues(self):
        """Under db.lock (the worker) no callback runs; dispatch_sessions() does it later."""
        session = CheckingSession(self.a)
        self.a.l4.connect(session, 'CCC', 'USER1')
        self.worker_pump(dispatch=False)
        self.assertEqual(session.calls, [])
        self.assertGreater(self.a.dispatch_sessions(), 0)
        self.assertEqual([kind for kind, _f, _t in session.calls], ['connected'])
        self.assertTrue(session.calls[0][1])

    def test_core_task_dispatches(self):
        session = CheckingSession(self.a)
        self.a.l4.connect(session, 'CCC', 'USER1')
        self.worker_pump(dispatch=False)
        self.a.popt = None
        self.a.core_task()
        self.assertEqual(session.state, 'connected')


class TestSlowCli(DispatchBase):
    def test_routing_runs_on_while_a_cli_command_is_slow(self):
        session = CheckingSession(self.a, slow=5.0)
        self.open_circuit(session)
        rcir = self.c.l4.active()[0]
        with self.c.db.lock:
            self.c.l4.queue_user_data(rcir, b'LIST\r')
        with self.c.db.lock:
            self.c.l4.fast_service()
        while S.WIRE:                                   # frames to A: worker under db.lock
            target, conn, pid, data = S.WIRE.pop(0)
            if pid == 'UI':
                continue
            with target.db.lock:
                target._handle(('rx', conn, pid, data))
        core = threading.Thread(target=self.a.dispatch_sessions, name='Core')
        core.start()
        try:
            self.assertTrue(session.in_cli.wait(2), 'the slow command never started')
            # the CLI command is busy in the core thread: the worker gets db.lock and works on
            started = time.monotonic()
            self.assertTrue(self.a.db.lock.acquire(timeout=1), 'db.lock held during the CLI command')
            try:
                self.a.l3.l3rtt_service()
                self.a.l4.fast_service()
            finally:
                self.a.db.lock.release()
            self.assertLess(time.monotonic() - started, 1)
        finally:
            session.go_on.set()
            core.join(5)
        self.assertFalse(core.is_alive())
        self.assertEqual(session.calls[-1][2], 'Core')
        self.assertTrue(session.calls[-1][1])


class TestOrder(DispatchBase):
    def test_order_per_circuit(self):
        session = CheckingSession(self.a)
        self.open_circuit(session)
        rcir = self.c.l4.active()[0]
        parts = [f'{n:04d}:'.encode() + bytes([65 + n % 26]) * 200 for n in range(40)]
        with self.c.db.lock:
            for part in parts:
                self.c.l4.queue_user_data(rcir, part)
        self.advance(30)
        self.assertEqual(b''.join(session.chunks), b''.join(parts))

    def test_data_before_the_session_is_attached(self):
        """CONREQ and the first data in one go: the frames wait until the core thread built the session."""
        session = CheckingSession(self.a)
        self.open_circuit(session)
        a_cir = self.a.l4.active()[0]
        with self.a.db.lock:
            self.a.l4.queue_user_data(a_cir, b'first\r')
        self.advance(2)
        remote = self.c.sessions[-1]
        self.assertEqual(bytes(remote.rx), b'first\r')
        # a second circuit, C does not dispatch until all frames are in
        session2 = CheckingSession(self.a)
        cir2 = self.a.l4.connect(session2, 'CCC', 'USER2')
        before = len(self.c.sessions)

        def rounds(count):
            for _ in range(count):
                for eng in (self.a, self.b, self.c):
                    eng._sim_t += 100
                    with eng.db.lock:
                        eng.l4.fast_service()
                while S.WIRE:
                    target, conn, pid, data = S.WIRE.pop(0)
                    if pid == 'UI':
                        continue
                    with target.db.lock:
                        target._handle(('rx', conn, pid, data))
                    if target is not self.c:
                        target.dispatch_sessions()
        rounds(5)
        self.assertEqual(session2.state, 'connected')           # CONACK came from C's worker
        with self.a.db.lock:
            self.assertTrue(self.a.l4.queue_user_data(cir2, b'early\r'))
        rounds(10)
        self.assertTrue(cir2.stats['tx_bytes'] or cir2.stats['tx_frames'])
        self.assertEqual(len(self.c.sessions), before)          # not built under the lock
        self.c.dispatch_sessions()
        self.assertEqual(len(self.c.sessions), before + 1)
        self.assertEqual(bytes(self.c.sessions[-1].rx), b'early\r')


class TestCoreTasker(DispatchBase):
    """DEV-Core 88879b63: popt_handler.wake_routing_task() / core_tasker_running() (getattr)."""
    def test_wake_on_every_event(self):
        woken = []
        self.a.popt = SimpleNamespace(wake_routing_task=lambda: woken.append(1))
        session = CheckingSession(self.a)
        self.a.l4.connect(session, 'CCC', 'USER1')
        self.worker_pump(dispatch=False)
        self.assertTrue(woken)
        self.assertEqual(session.calls, [])

    def test_old_core_without_the_helpers(self):
        self.a.popt = None
        self.assertTrue(self.a.core_running())
        self.a._post_session(CheckingSession(self.a), 'connected')      # no wake: no error

    def test_pending_hands_over_without_core(self):
        """GUI quit: the core loop is gone, the shutdown thread polls l4_shutdown_pending()."""
        session = CheckingSession(self.a)
        self.a.l4.connect(session, 'CCC', 'USER1')
        self.worker_pump(dispatch=False)
        self.a.popt = SimpleNamespace(core_tasker_running=lambda: True)
        self.a.l4_shutdown_pending()
        self.assertEqual(session.calls, [])                 # the core thread will do it
        self.a.popt = SimpleNamespace(core_tasker_running=lambda: False)
        self.a.l4_shutdown_pending()
        self.assertEqual([kind for kind, _f, _t in session.calls], ['connected'])

    def test_stop_hands_over(self):
        session = CheckingSession(self.a)
        self.a.l4.connect(session, 'CCC', 'USER1')
        self.worker_pump(dispatch=False)
        self.a.stop()
        self.assertEqual(session.state, 'connected')


class TestIncomingGoneBeforeCore(unittest.TestCase):
    def test_no_session_for_a_circuit_that_ended(self):
        eng = SimpleNamespace(db=SimpleNamespace(lock=threading.RLock()), popt=None)
        cir = Circuit(1)
        cir.state = CONNECTED
        key = (cir.my_id, cir.created)
        cir.attach_pending = False                      # _detach(): DISREQ before the core thread
        from core.routing.engine import RoutingEngine
        RoutingEngine._new_incoming_session(eng, cir, key)   # popt None: would fail if it went on
        self.assertIsNone(cir.session)

    def test_reused_circuit_is_not_taken(self):
        eng = SimpleNamespace(db=SimpleNamespace(lock=threading.RLock()), popt=None)
        cir = Circuit(1)
        cir.state = CONNECTED
        cir.attach_pending = True
        key = (cir.my_id, cir.created - 5)              # the event was about an earlier use
        from core.routing.engine import RoutingEngine
        RoutingEngine._new_incoming_session(eng, cir, key)
        self.assertIsNone(cir.session)


class TestSessionSide(unittest.TestCase):
    def test_conn_disco_after_the_end_is_queued(self):
        called = []
        fake = SimpleNamespace(_disconnected=False, end_pending=True, circuit=None,
                               _get_engine=lambda: called.append('engine'),
                               on_netrom_disconnect=lambda reason: called.append(reason))
        NetRomL4Session.conn_disco(fake)
        self.assertEqual(called, [])

    def test_link_bytes_at_once_rest_later(self):
        buf = ByteArrayBuffer()
        seen = []
        fake = SimpleNamespace(is_link=True, LINK_Connection=object(), bbs_connection=None, ft_obj=None,
                               _disconnected=False, LINK_rx_buff=buf, rx_byte_count=0, rx_pack_count=0,
                               rx_buf_last_data=bytearray(), rx_buf_rawData=bytearray(), downlink=False,
                               _send_gui_QSO_rx=lambda d: seen.append(('gui', d)),
                               exec_cli=lambda d: seen.append(('cli', d)))
        self.assertTrue(NetRomL4Session.rx_to_link(fake, b'abc'))
        self.assertEqual(bytes(buf.buffer_flush()), b'abc')       # in the buffer before any dispatch
        NetRomL4Session.receive_netrom_data(fake, b'abc', link_done=True)
        self.assertEqual(fake.rx_byte_count, 3)
        self.assertEqual(seen, [('gui', b'abc'), ('cli', b'abc')])

    def test_rx_raw_keeps_only_the_newest_bytes(self):
        """Security review COMP B5 (as AX25Conn): the QSO text for the PMS forward start is bounded."""
        from ax25.ax25_netrom import l4_session as L4S
        seen = []
        fake = SimpleNamespace(is_link=False, LINK_Connection=None, bbs_connection=None, rx_byte_count=0,
                               rx_pack_count=0, rx_buf_last_data=bytearray(), rx_buf_rawData=b'old',
                               downlink=True, _send_gui_QSO_rx=seen.append, exec_cli=seen.append)
        NetRomL4Session.receive_netrom_data(fake, b'x' * (L4S.RX_RAW_MAX - 1), link_done=True)
        self.assertEqual(len(fake.rx_buf_rawData), L4S.RX_RAW_MAX)
        self.assertEqual(bytes(fake.rx_buf_rawData[:2]), b'dx')     # the two oldest bytes went
        NetRomL4Session.receive_netrom_data(fake, b'MD1ABC>\r', link_done=True)
        self.assertEqual(len(fake.rx_buf_rawData), L4S.RX_RAW_MAX)
        self.assertTrue(bytes(fake.rx_buf_rawData).endswith(b'MD1ABC>\r'))   # the prompt at the end stays

    def test_not_linked_goes_the_normal_way(self):
        fake = SimpleNamespace(is_link=False, LINK_Connection=None, bbs_connection=None, ft_obj=None,
                               _disconnected=False)
        self.assertFalse(NetRomL4Session.rx_to_link(fake, b'abc'))


if __name__ == '__main__':
    unittest.main()
