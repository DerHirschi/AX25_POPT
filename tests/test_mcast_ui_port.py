"""
S2 facade, area mcast (ax25/ax25_ports/mcast_ui_port.py): state of the running MCast server, reload, fetch;
R56 the changes of the MCast settings window (del_channel, del_member, move_member, release_fixed, add_member).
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

    def get_mcast_timeout_list(self):
        return {'MD2ABC': 1000.5, 'MD3DEF': 'junk'}

    @staticmethod
    def is_fixed(call):
        return call == 'MD2ABC'

    def del_channel(self, ch_id):
        self.calls.append(('del_channel', ch_id))
        return '' if ch_id == 1 else ('default channel' if ch_id == 0 else 'no channel')

    def del_member(self, member_call):
        self.calls.append(('del_member', member_call))
        return member_call in ('MD2ABC', 'MD3DEF')

    def move_member_to_channel(self, member_call, channel_id):
        self.calls.append(('move', member_call, channel_id))
        return channel_id in (0, 1)

    def release_fixed(self, member_call):
        self.calls.append(('release', member_call))
        return member_call == 'MD2ABC'

    def set_member_ip(self, member_call, axip_add):
        self.calls.append(('set_ip', member_call, tuple(axip_add)))
        return True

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

    def run_job(self, cmd, **args):
        self.rec.got.clear()
        self.admin.call(cmd, **args)
        for _ in range(300):                # slow ones (add_member): the worker thread runs it first
            tasker_round(self.core)
            done = [f for k, f in self.rec.got if k == 'job_done']
            if done:
                return done[-1]
            threading.Event().wait(0.01)
        self.fail(f'no job_done for {cmd}')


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


class TestWindowChanges(Base):
    """ R56: the MCast settings window changes the running server over these (not the live server any more) """
    def test_state_timeouts_and_fixed(self):
        got = self.admin.query('mcast.state', member_call='')
        self.assertEqual(got['timeouts'], {'MD2ABC': 1000.5})          # junk dropped
        self.assertEqual(got['fixed'], ['MD2ABC'])

    def test_del_channel(self):
        self.assertTrue(self.run_job('mcast.del_channel', channel=1)['ok'])
        done = self.run_job('mcast.del_channel', channel=0)             # counter-check: the default channel stays
        self.assertFalse(done['ok'])
        self.assertIn('default channel', done['error'])
        self.assertEqual(self.srv.calls, [('del_channel', 1), ('del_channel', 0)])

    def test_member_changes(self):
        self.assertTrue(self.run_job('mcast.del_member', member_call='md3def')['ok'])
        self.assertFalse(self.run_job('mcast.del_member', member_call='MD9XYZ')['ok'])
        self.assertTrue(self.run_job('mcast.move_member', member_call='MD2ABC', channel=1)['ok'])
        self.assertFalse(self.run_job('mcast.move_member', member_call='MD2ABC', channel=7)['ok'])
        self.assertTrue(self.run_job('mcast.release_fixed', member_call='MD2ABC')['ok'])
        self.assertFalse(self.run_job('mcast.release_fixed', member_call='MD3DEF')['ok'])
        self.assertEqual(self.srv.calls[:3], [('del_member', 'MD3DEF'), ('del_member', 'MD9XYZ'),
                                              ('move', 'MD2ABC', 1)])

    def test_not_a_call_refused(self):
        for call in ('', 'no call!'):
            self.assertFalse(self.run_job('mcast.del_member', member_call=call)['ok'], call)
        self.assertEqual(self.srv.calls, [])

    def test_add_member(self):
        from unittest import mock
        with mock.patch('fnc.socket_fnc.get_ip_by_hostname', return_value='192.0.2.20'):
            self.assertTrue(self.run_job('mcast.add_member', member_call='MD4GHI', host='192.0.2.20',
                                         port=10095)['ok'])
        self.assertEqual(self.srv.calls, [('set_ip', 'MD4GHI', ('192.0.2.20', 10095)), ('move', 'MD4GHI', 0)])
        with mock.patch('fnc.socket_fnc.get_ip_by_hostname', return_value=''):     # counter-check: no address
            done = self.run_job('mcast.add_member', member_call='MD4GHI', host='unknown.invalid', port=10095)
        self.assertFalse(done['ok'])
        self.assertFalse(self.run_job('mcast.add_member', member_call='MD4GHI', host='192.0.2.20', port=0)['ok'])
        self.assertEqual(len(self.srv.calls), 2)


class TestNoServer(Base):
    srv_cls = None

    def test_state_inactive(self):
        got = self.admin.query('mcast.state', member_call='MD2ABC')
        self.assertEqual((got['active'], got['port_id'], len(got['cfgs']), got['member_channel']),
                         (False, None, 0, None))

    def test_commands_fail(self):
        for cmd, args in (('mcast.reload', {}), ('mcast.fetch', {}), ('mcast.del_channel', {'channel': 1}),
                          ('mcast.del_member', {'member_call': 'MD2ABC'}),
                          ('mcast.move_member', {'member_call': 'MD2ABC', 'channel': 0}),
                          ('mcast.release_fixed', {'member_call': 'MD2ABC'})):
            with self.subTest(cmd):
                done = self.run_job(cmd, **args)
                self.assertFalse(done['ok'])
                self.assertIn('no MCast server', done['error'])


class TestRoles(Base):
    def test_admin_local_only(self):
        self.assertEqual(QUERIES['mcast.state'].role, 'admin')
        changes = ('mcast.del_channel', 'mcast.del_member', 'mcast.move_member', 'mcast.release_fixed',
                   'mcast.add_member')
        for cmd in ('mcast.reload', 'mcast.fetch') + changes:
            self.assertEqual(COMMANDS[cmd].role, 'admin')
            self.assertTrue(COMMANDS[cmd].local_only, cmd)
        self.assertTrue(COMMANDS['mcast.add_member'].slow)
        op = LocalClient(self.core, role='operator')
        with self.assertRaises(QueryRefused):
            op.query('mcast.state')
        net = NetSession(self.core, 'operator')
        with self.assertRaises(QueryRefused):
            net.query('mcast.state')
        for cmd in ('mcast.reload', 'mcast.fetch'):
            with self.subTest(cmd), self.assertRaises(CommandRefused):
                net.call(cmd)
        with self.assertRaises(CommandRefused):
            net.call('mcast.del_member', member_call='MD2ABC')
        with self.assertRaises(CommandRefused):
            op.call('mcast.del_member', member_call='MD2ABC')


if __name__ == '__main__':
    unittest.main()
