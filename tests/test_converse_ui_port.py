import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
Fern-S2 D (DEV-GUI-2, CONFIG>KOORDINATION-140 9/10): converse.state and converse.reload on the facade - contract,
the state as the settings page reads it, reload, no converse, rights. Fake converse, calls MD<n>xxx, RFC 5737.
"""
import unittest

import converse.converse_ui_port  # noqa: F401  registers converse.*
from core.ui_port.commands import CommandRefused
from core.ui_port.queries import QueryRefused
from test_ui_port_s2_facade import fake_core
from ui_port_area_check import AreaContract
from ui_port_area_jobs import JobsMixin


class FakeConverse:
    def __init__(self):
        self.reloads = 0

    def l4_available(self):
        return False

    def link_rows(self):
        return [{'name': 'MD2ABC', 'call': 'MD2ABC-9', 'mode': 'tcp', 'port_id': None, 'via': [], 'enabled': True,
                 'state': 'up', 'locked': False, 'tries': 0, 'next_try': None, 'loops': 0, 'reason': '',
                 'since': 1766500000.0, 'no_l4': False, 'host': 'md2abc', 'addr': '192.0.2.7', 'tcp_port': 3600,
                 'fallback': 'l4', 'to_radio': False, 'way': 'tcp', 'ups_24h': 2, 'pong_time': 0.4}]

    def tcp_server_state(self):
        return {'on': True, 'bind': '192.0.2.1', 'port': 3600, 'error': ''}

    def host_status(self):
        return {'state': 'up', 'active': 1, 'reason': '', 'enabled': True, 'hostname': 'md1xyz', 'ssid': 0,
                'station': 'MD1XYZ', 'own_call': 'MD1XYZ', 'links': 1, 'up': 1, 'locked': 0, 'since': None,
                'trace': False}

    def conditions(self):
        return [{'key': 'off_air', 'title_key': 'cv_cond_x', 'params': ('MD2ABC', 3), 'severity': 'warn',
                 'entity_id': 'MD2ABC', 'since': 1766500000.0, 'view': ('converse_settings', 'MD2ABC')}]

    def reload_cfg(self):
        self.reloads += 1


def core_with(conv):
    core = fake_core()
    core.get_loConverse = lambda: conv
    return core


class TestConverseUiPortContract(AreaContract, unittest.TestCase):
    MODULE = 'converse.converse_ui_port'
    AREA = 'converse'

    def make_core(self):
        return core_with(FakeConverse())


class TestConverseState(JobsMixin, unittest.TestCase):
    def setUp(self):
        self.conv = FakeConverse()
        self.setup_facade(core_with(self.conv))

    def test_all_parts_of_the_page(self):
        state = self.admin.query('converse.state')
        self.assertFalse(state['l4_available'])
        self.assertEqual(state['links'][0]['addr'], '192.0.2.7')
        self.assertEqual(state['tcp_server']['port'], 3600)
        self.assertEqual(state['host']['hostname'], 'md1xyz')
        self.assertEqual(list(state['conditions'][0]['params']), ['MD2ABC', 3])

    def test_no_converse_none_and_reload_fails(self):
        self.core.get_loConverse = lambda: None
        self.assertIsNone(self.admin.query('converse.state'))
        done = self.run_job(self.admin, 'converse.reload')
        self.assertFalse(done['ok'])
        self.assertIn('no converse', done['error'])

    def test_a_broken_part_is_its_default(self):
        def boom():
            raise RuntimeError('x')
        self.conv.conditions = boom
        self.conv.tcp_server_state = lambda: 'not a dict'               # CONVERSE>GUI-2-2: only a dict is a state
        state = self.admin.query('converse.state')
        self.assertEqual((state['conditions'], state['tcp_server']), ([], {}))
        self.assertEqual(len(state['links']), 1)

    def test_reload(self):
        done = self.run_job(self.admin, 'converse.reload')
        self.assertTrue(done['ok'], done)
        self.assertEqual(self.conv.reloads, 1)

    def test_admin_only(self):
        with self.assertRaises(QueryRefused):
            self.operator.query('converse.state')
        with self.assertRaises(CommandRefused):
            self.operator.call('converse.reload')


if __name__ == '__main__':
    unittest.main()
