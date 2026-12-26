"""
S2 facade, area dama (ax25/ax25_ports/dama_ui_port.py): query dama.ports for the DAMA window and the MH window
(GUI-2>AX25-11). Fake core and ports, no Tk. Inventions only (MD<n>xxx).
"""
import enum
import threading
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace

import ax25.ax25_ports.dama_ui_port  # noqa: F401  (registers its names)
from ax25.ax25_ports import dama_diag
from core.ui_port import QUERIES, LocalClient, NetSession, QueryRefused
from test_ui_port_s2_facade import fake_core, tasker_round
from ui_port_area_check import AreaContract


class Mode(enum.Enum):
    AUTO = 'auto'


SLAVE = {'now': 100.0, 'mode': 'auto', 'master': 'MD1MST', 'heard': [dict(call='MD1MST', last_s=1.5, polls=4)],
         'events': [(99.0, 'master MD1MST')], 'held': 2, 'blocked': False}
MASTER = {'now': 100.0, 'current': 'MD2USR', 'users': [{'call': 'MD2USR'}], 'cycle_time_s': {'last': 1.0},
          'events': [(98.5, b'poll MD2USR')], 'blocked': False}


class Port:
    def __init__(self, name, slave=None, master=None, fail=False):
        self.portname, self._slave, self._master, self._fail = name, slave, master, fail

    def dama_snapshot(self):
        if self._fail:
            raise RuntimeError('test: port does not answer')
        return self._slave

    def dama_master_snapshot(self):
        return self._master


def _core(ports):
    core = fake_core()
    core.port_manager = SimpleNamespace(ax25_ports=ports)
    return core


class TestDamaUiPortContract(AreaContract, unittest.TestCase):
    MODULE = 'ax25.ax25_ports.dama_ui_port'
    AREA = 'dama'

    def make_core(self):
        return _core({0: Port('KISS 1200', slave=dict(SLAVE))})


class TestPorts(unittest.TestCase):
    def _ports(self, ports, role='admin'):
        core = _core(ports)
        self.addCleanup(core.ui_jobs.stop, 2.0)
        tasker_round(core)
        return LocalClient(core, role=role).query('dama.ports')

    def test_slave_and_master(self):
        got = self._ports({2: Port('Master', master=dict(MASTER)), 0: Port('Slave', slave=dict(SLAVE)),
                           1: Port('Off'), 3: None})
        self.assertEqual([p['port_id'] for p in got], [0, 1, 2])
        self.assertEqual([p['name'] for p in got], ['Slave', 'Off', 'Master'])
        self.assertEqual(got[0]['slave']['master'], 'MD1MST')
        self.assertEqual(list(got[0]['slave']['events'][0]), [99.0, 'master MD1MST'])
        self.assertIsNone(got[0]['master'])
        self.assertEqual((got[1]['slave'], got[1]['master']), (None, None))
        self.assertEqual(got[2]['master']['current'], 'MD2USR')
        self.assertEqual(got[2]['master']['events'][0][1], 'poll MD2USR')      # bytes as text

    def test_failing_port_counts_as_off(self):
        with self.assertLogs(dama_diag.logger, 'WARNING') as cm:     # dama_diag shows it (throttled)
            got = self._ports({0: Port('Bad', slave=dict(SLAVE), fail=True)})
        self.assertIn('slave snapshot failed', cm.output[0])
        self.assertEqual((got[0]['slave'], got[0]['master']), (None, None))

    def test_odd_values_made_plain(self):
        when = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)
        slave = dict(SLAVE, mode=Mode.AUTO, since=when, calls={'MD1MST'}, obj=object(), key={(1, 2): 'x'})
        got = self._ports({0: Port('Odd', slave=slave)})[0]['slave']
        self.assertEqual(got['mode'], 'auto')
        self.assertEqual(got['since'], when.timestamp())
        self.assertEqual(list(got['calls']), ['MD1MST'])
        self.assertIsInstance(got['obj'], str)
        self.assertEqual(dict(got['key']), {'(1, 2)': 'x'})

    def test_no_ports(self):
        core = fake_core()
        core.port_manager = None
        self.addCleanup(core.ui_jobs.stop, 2.0)
        tasker_round(core)
        self.assertEqual(list(LocalClient(core).query('dama.ports')), [])

    def test_roles(self):
        self.assertEqual(QUERIES['dama.ports'].role, 'operator')
        self.assertTrue(QUERIES['dama.ports'].local_only)
        self.assertEqual(len(self._ports({0: Port('P')}, role='operator')), 1)
        core = _core({0: Port('P')})
        self.addCleanup(core.ui_jobs.stop, 2.0)
        core.ui_tasker_thread = threading.current_thread()
        with self.assertRaises(QueryRefused):
            LocalClient(core, role='viewer').query('dama.ports')
        with self.assertRaises(QueryRefused):
            NetSession(core, 'operator').query('dama.ports')


if __name__ == '__main__':
    unittest.main()
