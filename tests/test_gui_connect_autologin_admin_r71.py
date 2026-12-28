"""
KOORDINATION R71 (SECURITY>CORE-84): a connect from the GUI never lets the stored SYS password go out
(UserDB sys_pw_autologin) unless the client's role is admin - every chan.connect, over a port too, not only
local=True (N191, 9111b0011). A remote operator or an unknown client: blocked (fail closed). The local GUI is admin.
Connects without a GUI client (forward, node links, scheduler) are not touched. Invented calls MD<n>xxx.
Since PRIO 108 c a remote operator connects only with its account call (tests/test_net_chan_prio108.TestConnect):
here that rule is passed (net_chan.connect_refusal ''), the auto login is what these tests check.
"""
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from cli.cli_main.cliMain import DefaultCLI
from core import auto_login_gate as gate
from core.ui_port import conn_port
from core.ui_port.clients import ClientRegistry


class FakeCM:
    def __init__(self, ok=True):
        self.ok, self.calls = ok, []

    def new_outgoing_connection(self, **kw):
        self.calls.append((gate.is_blocked(), kw))          # what a CLI built in this call would see
        return (SimpleNamespace(to_call_str=kw['dest_call']), '') if self.ok else (False, 'Busy')


class TestChanConnect(unittest.TestCase):
    def setUp(self):
        self.core = SimpleNamespace(connection_manager=FakeCM(), ui_clients=ClientRegistry())
        reg = self.core.ui_clients
        self.remote_op = reg.register('net', 'operator', 'MD2OPS').id
        self.remote_admin = reg.register('net', 'admin', 'MD2ADM').id
        self.local_gui = reg.register('local', 'admin').id
        p = mock.patch('core.ui_port.net_chan.connect_refusal', side_effect=self.c_rule)
        p.start()
        self.addCleanup(p.stop)

    @staticmethod
    def c_rule(core, rec, *args, **kw):
        return '' if rec is not None else 'no account'

    def connect(self, client):
        conn_port._chan_connect(self.core, client, ch_id=3, dest_call='MD3BOX', own_call='MD1NOD', via=[],
                                port_id=0, axip_host='', axip_port=0, local=False)
        return self.core.connection_manager.calls[-1][0]

    def test_remote_operator_no_auto_login(self):
        self.assertTrue(self.connect(self.remote_op))
        self.assertFalse(gate.is_blocked())                 # only inside the call

    def test_admin_and_local_gui_with(self):
        self.assertFalse(self.connect(self.remote_admin))
        self.assertFalse(self.connect(self.local_gui))

    def test_unknown_client_fail_closed(self):
        """ PRIO 108 c: an unknown client builds nothing at all now """
        from core.ui_port.jobs import JobFailed
        for client in ('net999', None):
            with self.subTest(client), self.assertRaisesRegex(JobFailed, 'no account'):
                self.connect(client)
        self.assertEqual(self.core.connection_manager.calls, [])

    def test_mark_on_the_connection(self):
        seen = {}

        def make(**kw):
            conn = SimpleNamespace()
            seen['conn'] = conn
            return conn, ''
        self.core.connection_manager.new_outgoing_connection = make
        conn_port._chan_connect(self.core, self.remote_op, ch_id=3, dest_call='MD3BOX', own_call='MD1NOD', via=[],
                                port_id=0, axip_host='', axip_port=0, local=False)
        self.assertIs(seen['conn'].auto_login_off, True)
        self.assertEqual(seen['conn'].built_by_client, 'account:MD2OPS')     # the login account (R72)
        conn_port._chan_connect(self.core, self.remote_admin, ch_id=3, dest_call='MD3BOX', own_call='MD1NOD',
                                via=[], port_id=0, axip_host='', axip_port=0, local=False)
        self.assertFalse(hasattr(seen['conn'], 'auto_login_off'))


class TestL4Connect(unittest.TestCase):
    """ routing.l4_connect (routing window, node list): the same rule """
    def setUp(self):
        from core.routing import routing_ui_port as m
        self.m = m
        self.seen = []
        session = SimpleNamespace(ch_index=4)

        def l4_connect(own, dest):
            self.seen.append(gate.is_blocked())
            return session, 'connected'
        self.session = session
        engine = SimpleNamespace(l4_connect=l4_connect,
                                 admin=SimpleNamespace(l4_own_calls=lambda: {'calls': ['MD1NOD'], 'node': 'MD1NOD',
                                                                        'sysop': ''}))
        self.core = SimpleNamespace(ui_clients=ClientRegistry())
        self.op = self.core.ui_clients.register('net', 'operator', 'MD2OPS').id
        self.adm = self.core.ui_clients.register('local', 'admin').id
        self.engine = engine

    def run_l4(self, client):
        from unittest import mock
        with mock.patch.object(self.m, '_engine', return_value=self.engine):
            return self.m._l4_connect(self.core, client=client, own_call='MD1NOD', dest='MD2NOD')

    def test_operator_blocked_admin_not(self):
        self.assertEqual(self.run_l4(self.op), [4, 'connected'])
        self.assertEqual(self.seen, [True])
        self.assertIs(self.session.auto_login_off, True)
        self.assertEqual(self.session.built_by_client, 'account:MD2OPS')
        del self.session.auto_login_off, self.session.built_by_client
        self.run_l4(self.adm)
        self.assertEqual(self.seen, [True, False])
        self.assertFalse(hasattr(self.session, 'auto_login_off'))

    def test_unknown_client_blocked(self):
        self.run_l4('local999')
        self.assertEqual(self.seen, [True])


class TestCliGate(unittest.TestCase):
    def cli(self):
        probe = object.__new__(DefaultCLI)
        probe._connection = SimpleNamespace(is_incoming_conn=False, to_call_str='MD3BOX')
        probe._logTag = 'test: '
        probe._to_call_str = 'MD3BOX'
        probe._sys_login = None
        probe._user_db_ent = SimpleNamespace(sys_pw_autologin=True, sys_pw='x', sys_pw_parm=[5, 80, 'SYS'])
        return probe

    def test_cli_built_in_the_gate_never_logs_in(self):
        probe = self.cli()
        with gate.blocked():
            self.assertFalse(probe._baycom_auto_login())
        self.assertIsNone(probe._sys_login)
        self.assertIs(probe._connection.auto_login_off, True)
        self.assertFalse(probe._auto_login_allowed())       # later too (state 6 check at run time)

    def test_outside_the_gate_unchanged(self):
        probe = self.cli()
        self.assertFalse(probe._auto_login_gate_closed())
        self.assertTrue(probe._auto_login_allowed())

    def test_gate_error_fails_closed(self):
        from unittest import mock
        probe = self.cli()
        with mock.patch.object(gate, 'is_blocked', side_effect=RuntimeError('x')), self.assertLogs('PoPT', 'WARNING'):
            self.assertTrue(probe._auto_login_gate_closed())

    def test_mark_without_dict_logs_debug(self):
        """ SECURITY>CORE-85 KANN 2: an object that cannot be marked shows up in the DEBUG log """
        with self.assertLogs('PoPT', 'DEBUG') as cm:
            gate.mark(object())
        self.assertIn('cannot be marked', cm.output[0])
        conn = SimpleNamespace()
        gate.mark(conn)
        self.assertIs(conn.auto_login_off, True)

    def test_nested_gate(self):
        with gate.blocked():
            with gate.blocked():
                self.assertTrue(gate.is_blocked())
            self.assertTrue(gate.is_blocked())
        self.assertFalse(gate.is_blocked())


if __name__ == '__main__':
    unittest.main()
