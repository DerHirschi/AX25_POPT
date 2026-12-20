"""DEV-Core: ShutdownStep 'disconnect_all' (PRIO 34) with fake ports, connections and L4 engine."""
import unittest

from core import shutdown_disconnect as sd
from core.shutdown_steps import ShutdownCoordinator


class _Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


class _Conn:
    """ L2 connection: first conn_disco soft (gone after soft_s), second hard (gone at once) """

    def __init__(self, port, call, soft_s=1.0, clock=None):
        self.port, self.to_call_str, self.soft_s, self.clock = port, call, soft_s, clock
        self.discos = 0

    def conn_disco(self):
        self.discos += 1
        if self.discos >= 2 or self.soft_s == 0:
            self.port.connections.pop(self.to_call_str, None)
        elif self.soft_s is not None:
            self.port.gone_at[self.to_call_str] = self.clock() + self.soft_s


class _Port:
    def __init__(self, clock):
        self.connections = {}
        self.gone_at = {}
        self.block = 0
        self.clock = clock

    def set_block_incoming_conn(self, state=0):
        self.block = state

    def add(self, call, soft_s=1.0):
        conn = _Conn(self, call, soft_s, self.clock)
        self.connections[call] = conn
        return conn

    def tick(self):
        for call, t in list(self.gone_at.items()):
            if self.clock() >= t:
                self.connections.pop(call, None)
                del self.gone_at[call]


class _Engine:
    """ L4: circuits per port, gone l4_s after begin; carriers listed per circuit """

    def __init__(self, clock, circuits, l4_s=2.0):
        self.clock, self.circuits, self.l4_s = clock, dict(circuits), l4_s   # name -> (port_id, carrier)
        self.calls = []
        self.t_begin = None

    def _open(self, port_id):
        if self.t_begin is not None and self.clock() >= self.t_begin + self.l4_s:
            self.circuits = {}
        return {n: v for n, v in self.circuits.items() if port_id is None or v[0] == port_id}

    def l4_shutdown_begin(self, port_id=None):
        self.calls.append(('begin', port_id))
        self.t_begin = self.clock()

    def l4_shutdown_pending(self, port_id=None):
        return [f"L4 {n}" for n in sorted(self._open(port_id))]

    def l4_shutdown_force(self, port_id=None):
        self.calls.append(('force', port_id))
        self.circuits = {}

    def l4_carrier_busy(self, conn):
        return any(carrier is conn for _p, carrier in self._open(None).values())


class _Env:
    def __init__(self, timeout=10, n_ports=2):
        self.clock = _Clock()
        self.ports = {i: _Port(self.clock) for i in range(n_ports)}
        self.engine = None
        self.cfg = {'disconnect_timeout': timeout}
        self.step = sd.DisconnectAllStep(get_ports=lambda: self.ports, get_engine=lambda: self.engine,
                                         get_cfg=lambda: self.cfg)
        self.coord = ShutdownCoordinator(poll=0.5, clock=self.clock, sleep=self._sleep)
        self.coord.register(self.step)

    def _sleep(self, s):
        self.clock.sleep(s)
        for port in self.ports.values():
            port.tick()


class TestTimeout(unittest.TestCase):

    def test_values(self):
        self.assertEqual(sd.disconnect_timeout(None), 10)
        self.assertEqual(sd.disconnect_timeout({}), 10)
        self.assertEqual(sd.disconnect_timeout({'disconnect_timeout': 0}), 0)
        self.assertEqual(sd.disconnect_timeout({'disconnect_timeout': '25'}), 25)
        self.assertEqual(sd.disconnect_timeout({'disconnect_timeout': 999}), 120)
        self.assertEqual(sd.disconnect_timeout({'disconnect_timeout': -1}), 0)
        self.assertEqual(sd.disconnect_timeout({'disconnect_timeout': 'x'}), 10)
        self.assertEqual(sd.disconnect_timeout({'disconnect_timeout': True}), 10)

    def test_deadline_from_cfg(self):
        env = _Env(timeout=7)
        self.assertEqual(env.step.deadline, 7)

    def test_broken_cfg_getter_default(self):
        step = sd.DisconnectAllStep(get_ports=dict, get_cfg=lambda: 1 / 0)
        with self.assertLogs(sd.logger, 'ERROR'):
            self.assertEqual(step.deadline, 10)


class TestL2Only(unittest.TestCase):

    def test_soft_then_done_no_force(self):
        env = _Env()
        a = env.ports[0].add('MD1AAA', soft_s=1.0)
        b = env.ports[1].add('MD2BBB', soft_s=2.5)
        res = env.coord.run()
        self.assertEqual(res['done'], ['disconnect_all'])
        self.assertEqual((a.discos, b.discos), (1, 1))        # soft only
        self.assertEqual((env.ports[0].block, env.ports[1].block), (2, 2))
        self.assertLessEqual(env.clock.t, 3.0)

    def test_pending_texts(self):
        env = _Env()
        env.ports[1].add('MD2BBB', soft_s=None)                 # never answers UA
        env.step.begin(None)
        self.assertEqual(env.step.pending(None), ['L2 MD2BBB (Port 1)'])

    def test_forced_hard_after_limit(self):
        env = _Env(timeout=10)
        stuck = env.ports[0].add('MD1AAA', soft_s=None)
        res = env.coord.run()
        self.assertEqual(res['forced'], ['disconnect_all'])
        self.assertAlmostEqual(env.clock.t, 10.0)
        self.assertEqual(stuck.discos, 2)                       # soft, then hard
        self.assertEqual(env.ports[0].connections, {})

    def test_timeout_zero_hard_at_once(self):
        env = _Env(timeout=0)
        a = env.ports[0].add('MD1AAA', soft_s=None)
        res = env.coord.run()
        self.assertEqual(env.clock.t, 0.0)
        self.assertEqual(res['done'], ['disconnect_all'])      # nothing left after begin
        self.assertEqual(a.discos, 2)
        self.assertEqual(env.ports[0].block, 2)

    def test_port_scope_only_that_port(self):
        env = _Env()
        a = env.ports[0].add('MD1AAA', soft_s=0)
        b = env.ports[1].add('MD2BBB', soft_s=0)
        env.coord.run(port_id=1)
        self.assertEqual((a.discos, b.discos), (0, 1))
        self.assertEqual((env.ports[0].block, env.ports[1].block), (0, 2))

    def test_no_ports_no_engine(self):
        env = _Env()
        env.ports = {}
        self.assertEqual(env.coord.run()['done'], ['disconnect_all'])

    def test_failing_conn_does_not_stop_others(self):
        env = _Env()
        bad = env.ports[0].add('MD1BAD', soft_s=0)
        bad.conn_disco = lambda: 1 / 0
        good = env.ports[1].add('MD2BBB', soft_s=0)
        with self.assertLogs(sd.logger, 'ERROR'):
            env.step.begin(None)
        self.assertEqual(good.discos, 1)
        env.step.force(None)                                    # bad stays, no exception
        self.assertIn('MD1BAD', env.ports[0].connections)


class TestWithL4(unittest.TestCase):

    def test_l4_first_carrier_waits(self):
        env = _Env()
        carrier = env.ports[0].add('MD3NOD', soft_s=1.0)
        user = env.ports[1].add('MD1AAA', soft_s=1.0)
        env.engine = _Engine(env.clock, {'MD5XYZ': (0, carrier)}, l4_s=2.0)
        env.step.begin(None)
        self.assertEqual(env.engine.calls, [('begin', None)])
        self.assertEqual(user.discos, 1)
        self.assertEqual(carrier.discos, 0)                     # still carries a circuit
        self.assertIn('L4 MD5XYZ', env.step.pending(None))
        self.assertEqual(carrier.discos, 0)
        env.clock.t = 2.0                                       # circuit gone
        env.step.pending(None)
        self.assertEqual(carrier.discos, 1)                     # now its soft DISC

    def test_whole_run_done_in_time(self):
        env = _Env()
        carrier = env.ports[0].add('MD3NOD', soft_s=1.0)
        env.engine = _Engine(env.clock, {'MD5XYZ': (0, carrier)}, l4_s=2.0)
        res = env.coord.run()
        self.assertEqual(res['done'], ['disconnect_all'])
        self.assertEqual(carrier.discos, 1)
        self.assertLessEqual(env.clock.t, 4.0)
        self.assertEqual(env.ports[0].connections, {})

    def test_force_l4_then_carrier_hard(self):
        env = _Env(timeout=5)
        carrier = env.ports[0].add('MD3NOD', soft_s=None)
        env.engine = _Engine(env.clock, {'MD5XYZ': (0, carrier)}, l4_s=99)
        res = env.coord.run()
        self.assertEqual(res['forced'], ['disconnect_all'])
        self.assertIn(('force', None), env.engine.calls)
        self.assertEqual(carrier.discos, 2)                     # never soft before: soft + hard in force

    def test_engine_without_methods_skips_l4(self):
        env = _Env()
        env.engine = object()
        a = env.ports[0].add('MD1AAA', soft_s=0)
        self.assertEqual(env.coord.run()['done'], ['disconnect_all'])
        self.assertEqual(a.discos, 1)


class _QPort(_Port):
    """ Port with request_disco (DEV-AX25): requests are queued and done by the port loop (tick) """

    def __init__(self, clock):
        super().__init__(clock)
        self.requests = []
        self.queue = []
        self.fail = set()

    def request_disco(self, conn, hard=False):
        if conn.to_call_str in self.fail:
            raise RuntimeError('boom')
        self.requests.append((conn.to_call_str, hard))
        self.queue.append((conn, hard))

    def tick(self):
        while self.queue:
            conn, hard = self.queue.pop(0)
            if hard:
                conn.discos += 1
                self.connections.pop(conn.to_call_str, None)
            else:
                conn.conn_disco()
        super().tick()


class TestRequestDisco(unittest.TestCase):
    """ L2 disconnects go through port.request_disco when the port has it (port thread) """

    def _env(self, timeout=10):
        env = _Env(timeout=timeout, n_ports=0)
        env.ports = {0: _QPort(env.clock), 1: _QPort(env.clock)}
        return env

    def test_soft_via_request_disco(self):
        env = self._env()
        a = env.ports[0].add('MD1AAA', soft_s=1.0)
        env.ports[1].add('MD1BBB', soft_s=1.0)
        env.step.begin(None)
        self.assertEqual(a.discos, 0)       # nothing from the shutdown thread itself
        self.assertEqual(env.ports[0].requests, [('MD1AAA', False)])
        env.ports[0].requests, env.ports[1].requests = [], []
        env.ports[0].queue, env.ports[1].queue = [], []
        a.discos = 0
        self.assertEqual(env.coord.run()['done'], ['disconnect_all'])
        self.assertEqual(env.ports[0].requests, [('MD1AAA', False)])     # once only
        self.assertEqual(env.ports[1].requests, [('MD1BBB', False)])

    def test_force_hard_once(self):
        env = self._env(timeout=3)
        env.ports[0].add('MD1AAA', soft_s=None)                          # never answers
        result = env.coord.run()
        self.assertEqual(result['forced'], ['disconnect_all'])
        self.assertEqual(env.ports[0].requests, [('MD1AAA', False), ('MD1AAA', True)])
        env._sleep(0.5)
        self.assertEqual(env.ports[0].connections, {})

    def test_timeout_zero_only_hard(self):
        env = self._env(timeout=0)
        env.ports[0].add('MD1AAA')
        env.step.begin(None)
        self.assertEqual(env.ports[0].requests, [('MD1AAA', True)])
        self.assertEqual(env.ports[0].block, sd.BLOCK_REJECT)

    def test_carrier_waits_then_request(self):
        env = self._env()
        carrier = env.ports[0].add('MD1NOD', soft_s=0.5)
        env.engine = _Engine(env.clock, {'MD1USR>MD1CCC': (0, carrier)}, l4_s=2.0)
        env.step.begin(None)
        self.assertEqual(env.ports[0].requests, [])
        env._sleep(2.0)
        env.step.pending(None)
        self.assertEqual(env.ports[0].requests, [('MD1NOD', False)])

    def test_failing_request_others_continue(self):
        env = self._env()
        env.ports[0].add('MD1AAA')
        env.ports[0].add('MD1BBB')
        env.ports[0].fail.add('MD1AAA')
        with self.assertLogs(sd.logger, level='ERROR'):
            env.step.begin(None)
        self.assertEqual(env.ports[0].requests, [('MD1BBB', False)])

    def test_exit_sets_cleanup_force_reinit_not(self):
        env = self._env()
        a = env.ports[0].add('MD1AAA')
        b = env.ports[1].add('MD1BBB')
        env.step.begin(1)                                                 # port reinit
        self.assertFalse(getattr(b, 'cleanup_force', False))
        env.step.begin(None)                                              # PoPT exit
        self.assertTrue(a.cleanup_force)


if __name__ == '__main__':
    unittest.main()
