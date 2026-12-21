"""PRIO 34 (DEV-Core DisconnectAllStep): L4 circuits end cleanly when PoPT ends or a port is
reinitialised - l4_shutdown_begin / _pending / _force and l4_carrier_busy on the engine."""
import threading
import unittest

from tests.test_routing_l4_service import Owner, drain
from tests.test_routing_sim import FakeSession, RoutingSimBase, pump


class ShutdownBase(RoutingSimBase):
    def open_circuit(self):
        self.advance(15)
        session = FakeSession()
        cir = self.a.l4.connect(session, 'CCC', 'MD8USR')
        pump()
        self.advance(1)
        self.assertEqual(session.state, 'connected')
        return session, cir


class TestGraceful(ShutdownBase):
    def test_rest_of_the_data_then_disreq(self):
        session, cir = self.open_circuit()
        remote = self.c.sessions[0]
        self.a.l4.queue_user_data(cir, b'73 de MD1NOD\r')
        self.a.l4_shutdown_begin()
        self.assertEqual(self.a.l4_shutdown_pending(), ['L4 MD8USR>CCC'])
        drain(self.a)
        self.advance(3)
        self.assertEqual(bytes(remote.rx), b'73 de MD1NOD\r')      # sent before the DISREQ
        self.assertEqual(remote.state, 'disc:disc')
        self.assertEqual(session.state, 'disc:disc')                # DISACK received
        self.assertEqual(self.a.l4_shutdown_pending(), [])
        self.assertEqual(self.a.l4_shutdown_force(), 0)

    def test_no_new_circuits_after_begin(self):
        self.advance(15)
        self.a.l4_shutdown_begin()
        drain(self.a)
        owner = Owner()
        handle, _msg = self.a.l4_service_connect('AAA', 'CCC', owner.on_data, owner.on_state)
        drain(self.a)
        self.a.core_task()
        self.assertEqual(owner.states, ['failure'])                 # refused in the worker
        session = FakeSession()
        self.c.l4.connect(session, 'AAA', 'MD9USR')                 # incoming CONREQ: choked
        pump()
        self.advance(2)
        self.assertEqual(session.state, 'disc:busy')
        self.assertEqual(self.a.sessions, [])
        self.assertFalse(self.a.accept_l4('AAA', 'MD9USR'))

    def test_port_scope(self):
        _session, _cir = self.open_circuit()
        self.a.l4_shutdown_begin(1)                                  # reinit of another port
        drain(self.a)
        self.advance(2)
        self.assertEqual(self.a.l4_shutdown_pending(1), [])
        self.assertEqual(self.a.l4_shutdown_pending(0), ['L4 MD8USR>CCC'])
        self.assertEqual(len(self.a.l4.active()), 1)                 # untouched
        self.assertTrue(self.a.accept_l4('AAA', 'MD9USR'))           # a port reinit blocks nothing
        self.a.l4_shutdown_begin(0)
        drain(self.a)
        self.advance(3)
        self.assertEqual(self.a.l4.active(), [])


class TestForce(ShutdownBase):
    def test_force_closes_at_once_and_tells_the_other_node(self):
        session, _cir = self.open_circuit()
        remote = self.c.sessions[0]
        self.a.l4_shutdown_begin()                                   # worker never ran
        with self.assertLogs('PoPT', level='INFO') as logs:
            self.assertEqual(self.a.l4_shutdown_force(), 1)
        self.assertIn('1 L4 circuit(s) closed without DISACK', logs.output[-1])
        self.assertEqual(session.state, 'disc:aborted')
        self.assertEqual(self.a.l4.active(), [])
        self.assertEqual(self.a.l4_shutdown_pending(), [])
        pump()                                                       # the one DISREQ
        self.assertEqual(remote.state, 'disc:disc')

    def test_force_port_scope(self):
        _session, _cir = self.open_circuit()
        self.assertEqual(self.a.l4_shutdown_force(1), 0)
        self.assertEqual(self.a.l4_shutdown_force(0), 1)
        self.assertTrue(self.a.accept_l4('AAA', 'MD9USR'))           # port reinit: new circuits still ok

    def test_force_tells_the_session_outside_the_routing_lock(self):
        """Review R22a: on_netrom_disconnect (conn_cleanup, end_connection, CLI) never runs under
        db.lock. The callback needs the lock from another thread, like the core thread would."""
        session, _cir = self.open_circuit()
        got = []

        def needs_lock(reason=''):
            def other_thread():
                ok = self.a.db.lock.acquire(timeout=1.0)
                got.append(ok)
                if ok:
                    self.a.db.lock.release()
            t = threading.Thread(target=other_thread)
            t.start()
            t.join(2.0)
            session.state = 'disc:' + reason

        session.on_netrom_disconnect = needs_lock
        self.assertEqual(self.a.l4_shutdown_force(), 1)
        self.assertEqual(got, [True])
        self.assertEqual(session.state, 'disc:aborted')
        self.assertEqual(self.a.l4.active(), [])

    def test_force_survives_a_failing_session(self):
        session, _cir = self.open_circuit()

        def broken(reason=''):
            raise RuntimeError('session broken')

        session.on_netrom_disconnect = broken
        with self.assertLogs('PoPT', level='ERROR') as logs:
            self.assertEqual(self.a.l4_shutdown_force(), 1)
        self.assertIn('L4 session disconnect failed', logs.output[0])
        self.assertEqual(self.a.l4.active(), [])

    def test_force_without_begin_blocks_new_circuits(self):
        """Time limit 0 (DEV-Core): force(None) comes without begin."""
        self.assertEqual(self.a.l4_shutdown_force(), 0)
        self.assertFalse(self.a.accept_l4('AAA', 'MD9USR'))


class TestCarrier(ShutdownBase):
    def test_carrier_busy_while_a_circuit_uses_the_link(self):
        bbb = self.a.db.find_peer('BBB', 0)
        self.assertFalse(self.a.l4_carrier_busy(bbb.conn))
        _session, _cir = self.open_circuit()
        self.assertTrue(self.a.l4_carrier_busy(bbb.conn))
        self.assertTrue(self.b.l4_carrier_busy(self.b.db.find_peer('CCC', 0).conn) is False)  # transit only
        self.assertFalse(self.a.l4_carrier_busy(object()))           # no link connection
        self.a.l4_shutdown_begin()
        drain(self.a)
        self.advance(3)
        self.assertFalse(self.a.l4_carrier_busy(bbb.conn))


class TestBusyLock(ShutdownBase):
    def test_never_blocks_on_a_busy_routing_lock(self):
        _session, _cir = self.open_circuit()
        held, release = threading.Event(), threading.Event()

        def hold():
            with self.a.db.lock:
                held.set()
                release.wait(10)
        t = threading.Thread(target=hold, daemon=True)
        t.start()
        held.wait(5)
        try:
            self.a.l4_shutdown_begin()                               # flags only, no lock
            self.assertEqual(self.a.l4_shutdown_pending(), ['L4 (routing busy)'])
            self.assertTrue(self.a.l4_carrier_busy(self.a.db.find_peer('BBB', 0).conn))
            from unittest import mock
            with mock.patch('core.routing.engine.CLI_WAIT', 0.05), self.assertLogs('PoPT', level='WARNING'):
                self.assertEqual(self.a.l4_shutdown_force(), -1)
        finally:
            release.set()
            t.join(5)
        self.assertTrue(self.a.l4.active()[0].disc_wanted)          # begin worked without the lock


if __name__ == '__main__':
    unittest.main()
