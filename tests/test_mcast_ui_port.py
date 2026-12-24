"""
S2 facade, area mcast (ax25/ax25_ports/mcast_ui_port.py): state of the running MCast server, reload, fetch.
Fake core and server, no Tk, no socket. Inventions only (MD<n>xxx, RFC 5737 addresses, port 10093+n).
"""
import threading
import unittest

import ax25.ax25_ports.mcast_ui_port  # noqa: F401  (registers its names)
from core.ui_port import COMMANDS, QUERIES, CommandRefused, LocalClient, NetSession, QueryRefused
from test_ui_port_s2_facade import Rec, fake_core, tasker_round
from ui_port_area_check import AreaContract


class FakeServer:
    def __init__(self):
        self.calls = []

    def mcast_snapshot(self):
        return {'active': True, 'members': 2, 'ts': 1.0}

    def get_mcast_port_id(self):
        return 3

    def get_mcast_cfgs(self):
        return {'mcast_default_ch': 0,
                'mcast_ch_conf': {0: {'ch_id': 0, 'ch_name': 'Default', 'ch_members': ['MD2ABC']},
                                  1: {'ch_id': 1, 'ch_name': 'Test', 'ch_members': ['MD3DEF']}},
                'mcast_axip_list': {'MD2ABC': ('192.0.2.10', 10093), 'MD3DEF': ('198.51.100.7', 10094)},
                'mcast_fixed_add': ['MD2ABC']}

    def get_member_channel(self, call):
        return {'MD2ABC': 0, 'MD3DEF': 1}.get(call)

    def reinit_mcast_cfgs(self):
        self.calls.append('reinit')

    def mcast_save_cfgs(self):
        self.calls.append('save')


def _core(srv):
    core = fake_core()
    core.get_mcast_server = lambda: srv
    return core


class TestMcastUiPortContract(AreaContract, unittest.TestCase):
    MODULE = 'ax25.ax25_ports.mcast_ui_port'
    AREA = 'mcast'
    SAMPLE_ARGS = {'member_call': 'MD3DEF'}

    def make_core(self):
        return _core(FakeServer())


class Base(unittest.TestCase):
    srv_cls = FakeServer

    def setUp(self):
        self.srv = self.srv_cls() if self.srv_cls else None
        self.core = _core(self.srv)
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.core.ui_tasker_thread = threading.current_thread()
        self.admin = LocalClient(self.core)
        self.rec = Rec()
        self.admin.subscribe(self.rec, kinds={'job_done'})

    def run_job(self, cmd):
        self.admin.call(cmd)
        tasker_round(self.core)
        return [f for k, f in self.rec.got if k == 'job_done'][-1]


class TestState(Base):
    def test_state(self):
        got = self.admin.query('mcast.state', member_call='md3def')
        self.assertTrue(got['active'])
        self.assertEqual((got['port_id'], got['member_channel']), (3, 1))
        self.assertEqual(list(got['cfgs']['mcast_axip_list']['MD2ABC']), ['192.0.2.10', 10093])
        self.assertEqual(got['cfgs']['mcast_ch_conf'][1]['ch_name'], 'Test')

    def test_no_member_asked(self):
        self.assertIsNone(self.admin.query('mcast.state')['member_channel'])
        self.assertIsNone(self.admin.query('mcast.state', member_call='MD9XXX')['member_channel'])

    def test_commands(self):
        self.assertTrue(self.run_job('mcast.reload')['ok'])
        self.assertTrue(self.run_job('mcast.fetch')['ok'])
        self.assertEqual(self.srv.calls, ['reinit', 'save'])


class TestNoServer(Base):
    srv_cls = None

    def test_state_inactive(self):
        got = self.admin.query('mcast.state', member_call='MD2ABC')
        self.assertEqual((got['active'], got['port_id'], len(got['cfgs']), got['member_channel']),
                         (False, None, 0, None))

    def test_commands_fail(self):
        for cmd in ('mcast.reload', 'mcast.fetch'):
            with self.subTest(cmd):
                done = self.run_job(cmd)
                self.assertFalse(done['ok'])
                self.assertIn('no MCast server', done['error'])


class TestRoles(Base):
    def test_admin_local_only(self):
        self.assertEqual(QUERIES['mcast.state'].role, 'admin')
        for cmd in ('mcast.reload', 'mcast.fetch'):
            self.assertEqual(COMMANDS[cmd].role, 'admin')
        op = LocalClient(self.core, role='operator')
        with self.assertRaises(QueryRefused):
            op.query('mcast.state')
        net = NetSession(self.core, 'admin')
        with self.assertRaises(QueryRefused):
            net.query('mcast.state')
        for cmd in ('mcast.reload', 'mcast.fetch'):
            with self.subTest(cmd), self.assertRaises(CommandRefused):
                net.call(cmd)


if __name__ == '__main__':
    unittest.main()
