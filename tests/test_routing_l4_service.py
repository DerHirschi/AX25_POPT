"""L4 service circuits (engine.l4_service_connect, core/routing/l4_service.py): Converse host
links over NET/ROM without channel and CLI. Owner callbacks run only in the core thread
(engine.core_task), never in the routing worker under db.lock."""
import unittest
from collections import deque
from types import SimpleNamespace
from unittest import mock

from core.routing import l4_service
from core.routing.l4_service import ServiceLink, TX_LIMIT
from tests.test_routing_sim import RoutingSimBase, make_engine, pump


def drain(eng):
    """Run the events other threads queued for the worker (here: in the test thread)."""
    while not eng._q.empty():
        event = eng._q.get()
        if event[0] != 'wake':
            eng._handle(event)


class Owner:
    def __init__(self):
        self.data = []
        self.states = []

    def on_data(self, data):
        self.data.append(bytes(data))

    def on_state(self, state):
        self.states.append(state)


class TestServiceSim(RoutingSimBase):
    """AAA opens a service circuit to CCC (over BBB), like a Converse host link."""

    def _open(self, dest='NODEC', own='AAA-3'):
        self.advance(15)                  # routes learnt
        owner = Owner()
        handle, msg = self.a.l4_service_connect(own, dest, owner.on_data, owner.on_state)
        self.assertIsNotNone(handle, msg)
        self.assertEqual(msg, '')
        return owner, handle

    def test_end_to_end(self):
        owner, handle = self._open()
        self.assertIs(self.a.services[handle.uid], handle)
        with self.a.db.lock:              # the worker part: only queued, no owner code
            drain(self.a)
        pump()
        self.advance(1)
        self.assertEqual(owner.states, [])
        self.a.core_task()
        self.assertEqual(owner.states, ['connected'])
        self.assertEqual(handle.state, 'connected')
        rcir = self.c.l4.active()[0]
        self.assertEqual(rcir.user_call, 'AAA-3')           # the node call with the service SSID
        remote = self.c.sessions[0]

        self.assertTrue(handle.send(b'convers\r'))
        self.assertGreater(handle.tx_pending, 0)
        self.advance(3)
        self.assertEqual(bytes(remote.rx), b'convers\r')
        self.assertEqual(handle.tx_pending, 0)              # acknowledged

        self.c.l4.queue_user_data(rcir, b'*** conversd\r')
        self.advance(3)
        self.assertEqual(owner.data, [])                    # not yet: the core thread hands it out
        self.a.core_task()
        self.assertEqual(owner.data, [b'*** conversd\r'])

        handle.close()
        drain(self.a)
        self.advance(3)
        self.a.core_task()
        self.assertEqual(owner.states, ['connected', 'disc'])
        self.assertEqual(remote.state, 'disc:disc')
        self.assertEqual(self.a.services, {})
        self.assertEqual(self.a.l4.active(), [])
        self.assertFalse(handle.send(b'late'))

    def test_remote_ends(self):
        owner, handle = self._open('CCC', own='AAA')
        drain(self.a)
        pump()
        self.advance(1)
        rcir = self.c.l4.active()[0]
        self.c.l4.request_disconnect(rcir)
        self.advance(3)
        self.a.core_task()
        self.assertEqual(owner.states, ['connected', 'disc'])
        self.assertEqual(self.a.services, {})

    def test_no_circuit_free(self):
        owner, handle = self._open()
        with mock.patch.object(self.a.l4, 'connect', lambda *a, **kw: None):
            drain(self.a)
        self.a.core_task()
        self.assertEqual(owner.states, ['failure'])
        self.assertEqual(self.a.services, {})

    def test_close_before_the_circuit_exists(self):
        owner, handle = self._open()
        handle.close()                    # the worker has not built the circuit yet
        self.a.core_task()
        self.assertEqual(owner.states, ['failure'])
        drain(self.a)                     # now the worker builds it - and ends it at once
        pump()
        self.advance(5)
        self.a.core_task()
        self.assertEqual(owner.states, ['failure'])
        self.assertEqual(self.a.l4.active(), [])
        self.assertEqual(owner.data, [])


class TestRefused(unittest.TestCase):
    def setUp(self):
        self.eng = make_engine('MD1NOD', 'NODE', [('MD2NOD', 0)])
        self.owner = Owner()

    def connect(self, own='MD1NOD-3', dest='MD2NOD', on_data=None):
        return self.eng.l4_service_connect(own, dest, on_data or self.owner.on_data, self.owner.on_state)

    def test_refused(self):
        self.assertEqual(self.connect(own='MD9XXX'), (None, 'NET/ROM: MD9XXX is not a call of this node'))
        self.assertEqual(self.connect(own='MD1NOD-99')[0], None)          # no valid call
        self.assertEqual(self.connect(on_data='x'), (None, 'NET/ROM: callbacks missing'))
        self.assertEqual(self.connect(dest='MD7XXX'), (None, 'NET/ROM: MD7XXX unknown'))
        self.eng.enabled = False
        self.assertEqual(self.connect(), (None, 'NET/ROM routing is disabled'))
        self.assertTrue(self.eng._q.empty())
        self.assertEqual(self.eng.services, {})

    def test_limit(self):
        for _ in range(2):
            self.eng.services[f'X{_}'] = SimpleNamespace(ended=False)
        with mock.patch.object(l4_service, 'MAX_SERVICES', 2):
            self.assertEqual(self.connect(), (None, 'NET/ROM: more than 2 service circuits'))


class _Eng:
    def __init__(self):
        self.sent = []
        self.discs = []

    def l4_send(self, cir, data):
        cir.tx_in.append(data)
        self.sent.append(data)
        return True

    def l4_disconnect(self, cir):
        self.discs.append(cir)


def _cir():
    return SimpleNamespace(tx_in=deque(), txq=[], disc_wanted=False)


class TestHandle(unittest.TestCase):
    def setUp(self):
        self.eng, self.owner = _Eng(), Owner()
        self.h = ServiceLink(self.eng, 'MD1NOD-3', 'MD2NOD', self.owner.on_data, self.owner.on_state)

    def test_tx_limit(self):
        self.assertFalse(self.h.send(b'x'))                # no circuit yet
        self.h.circuit = cir = _cir()
        self.assertTrue(self.h.send(b'a' * 1000))
        cir.txq.append([b'b' * 500, False, 0, 0, 0])
        self.assertEqual(self.h.tx_pending, 1500)
        self.assertFalse(self.h.send(b'c' * (TX_LIMIT - 1499)))
        self.assertTrue(self.h.send(b'c' * (TX_LIMIT - 1500)))
        self.assertFalse(self.h.send(b''))

    def test_order_and_end(self):
        self.h.circuit = _cir()
        self.h.on_netrom_connected()
        self.h.receive_netrom_data(b'one')
        self.h.receive_netrom_data(b'two')
        self.h.on_netrom_disconnect('aborted')             # node lost: failure
        self.h.receive_netrom_data(b'late')
        self.h.on_netrom_disconnect('disc')
        self.assertEqual(self.owner.states, [])
        self.h.dispatch()
        self.assertEqual(self.owner.states, ['connected', 'failure'])
        self.assertEqual(self.owner.data, [b'one', b'two'])
        self.assertTrue(self.h.ended)
        self.assertIsNone(self.h.circuit)

    def test_close_hands_out_no_more_data(self):
        self.h.circuit = cir = _cir()
        self.h.on_netrom_connected()
        self.h.receive_netrom_data(b'before close')
        self.h.close()
        self.h.close()
        self.assertEqual(self.eng.discs, [cir])
        self.h.receive_netrom_data(b'after')
        self.h.on_netrom_disconnect('disc')
        self.h.dispatch()
        self.assertEqual(self.owner.data, [])
        self.assertEqual(self.owner.states, ['disc'])      # closed before 'connected' was handed out

    def test_busy(self):
        self.h.circuit = _cir()
        self.h.on_netrom_disconnect('busy')
        self.h.dispatch()
        self.assertEqual(self.owner.states, ['busy'])

    def test_failing_callback_is_logged(self):
        def boom(_data):
            raise ValueError('owner bug')
        h = ServiceLink(self.eng, 'MD1NOD-3', 'MD2NOD', boom, self.owner.on_state)
        h.circuit = _cir()
        h.on_netrom_connected()
        h.receive_netrom_data(b'x')
        h.on_netrom_disconnect('disc')
        with self.assertLogs('PoPT', level='ERROR') as logs:
            h.dispatch()
        self.assertIn('callback failed', logs.output[0])
        self.assertEqual(self.owner.states, ['connected', 'disc'])


if __name__ == '__main__':
    unittest.main()
