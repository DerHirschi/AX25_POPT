"""
B28 (R82 gap audit, PRIO 71 A3): port failure and return in the audit window. The port thread writes a ring
(ax25/ax25_ports/port_events), PortStatProvider.events() reads it. Real KISS TCP port against the device fake
of G0, backoff shortened to 0.05 s.
"""
import logging
import unittest
from types import SimpleNamespace

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_ports import port_events
from ax25.ax25_ports.ax25Port_Classes import DEVICE_RUNNING
from core.statistics.port_provider import PortStatProvider
from cfg.string_tab_stat import STR_TABLE_STAT
from device_fakes import wait_for
from test_device_reconnect_g1 import _LoopCase


def setUpModule():
    logging.disable(logging.CRITICAL)


def tearDownModule():
    logging.disable(logging.NOTSET)


def kinds(port_id=7):
    return [e[2] for e in port_events.entries(0, 0) if e[1] == port_id]


class TestRing(unittest.TestCase):
    def setUp(self):
        port_events.clear()
        self.addCleanup(port_events.clear)

    def test_window_and_cut(self):
        port_events.record(1, port_events.PORT_DOWN, 'x' * 500, clock=lambda: 100.0)
        port_events.record(1, port_events.PORT_UP, down_s=3.04, clock=lambda: 200.0)
        self.assertEqual(len(port_events.entries(150, 0)), 1)
        self.assertEqual(len(port_events.entries(0, 150)[0][3]), port_events.TEXT_MAX)
        self.assertEqual(port_events.entries(150, 0)[0][4], 3.0)

    def test_bad_values_never_raise(self):
        port_events.record('no port', port_events.PORT_DOWN)
        self.assertEqual(port_events.entries(0, 0), [])

    def test_ring_bounded(self):
        for i in range(port_events.RING_MAX + 50):
            port_events.record(1, port_events.PORT_UP, clock=lambda: float(i))
        self.assertEqual(len(port_events.entries(0, 0)), port_events.RING_MAX)


class TestProvider(unittest.TestCase):
    def setUp(self):
        port_events.clear()
        self.addCleanup(port_events.clear)
        ports = {3: SimpleNamespace(portname='KISS2M')}
        self.prov = PortStatProvider(get_mh=lambda: None, get_ports=lambda: ports)

    def test_events(self):
        port_events.record(3, port_events.PORT_DOWN, 'refused', clock=lambda: 10.0)
        port_events.record(3, port_events.PORT_UP, down_s=5, clock=lambda: 15.0)
        port_events.record(3, port_events.PORT_FAILED, 'gone', clock=lambda: 20.0)
        evs = self.prov.events(0, 0)
        self.assertEqual([(e.kind, e.severity, e.entity_id) for e in evs],
                         [('port_down', 'warn', '3'), ('port_up', 'info', '3'), ('port_failed', 'alarm', '3')])
        self.assertEqual(evs[0].args['entity'], '3 KISS2M')
        self.assertEqual(evs[1].args['down_s'], '5')
        self.assertEqual([e.kind for e in self.prov.events(0, 0, kinds=['port_up'])], ['port_up'])

    def test_texts_format_in_every_language(self):
        evs_args = {'entity': '3 KISS2M', 'text': 'refused', 'down_s': '5'}
        for kind in port_events.KINDS:
            texts = STR_TABLE_STAT['stat_e_' + kind]
            self.assertEqual(len(texts), 11)
            for text in texts:
                self.assertIn('3 KISS2M', text.format(**evs_args))


class TestDama(unittest.TestCase):
    """ own DAMA master: first violation and the drop; DAMA slave: master change (ring via audit hook) """
    def setUp(self):
        port_events.clear()
        self.addCleanup(port_events.clear)

    def test_master_violation_once_and_drop(self):
        from ax25.ax25_ports.dama_master import DamaMaster
        from test_ax25_dama_master import Clock
        master = DamaMaster(dict(dama_max_poll_violations=3, dama_pause_every_s=0), clock=Clock())
        master.audit = port_events.recorder(5)
        master.add_link('A', 'MD1AAA')
        self.assertEqual([master.rx('A', poll=True) for _ in range(3)], [None, None, 'drop'])
        self.assertEqual(kinds(5), ['dama_violation', 'dama_drop'])
        self.assertIn('MD1AAA', port_events.entries(0, 0)[0][3])

    def test_master_without_hook(self):
        from ax25.ax25_ports.dama_master import DamaMaster
        from test_ax25_dama_master import Clock
        master = DamaMaster(dict(dama_max_poll_violations=1, dama_pause_every_s=0), clock=Clock())
        master.add_link('A', 'MD1AAA')
        self.assertEqual(master.rx('A', poll=True), 'drop')
        self.assertEqual(port_events.entries(0, 0), [])

    def test_hook_error_never_breaks_master(self):
        from ax25.ax25_ports.dama_master import DamaMaster
        from test_ax25_dama_master import Clock
        master = DamaMaster(dict(dama_max_poll_violations=1, dama_pause_every_s=0), clock=Clock())
        master.audit = lambda kind, text: 1 / 0
        master.add_link('A', 'MD1AAA')
        self.assertEqual(master.rx('A', poll=True), 'drop')

    def test_slave_master_change(self):
        from test_ax25_dama_slave import TestMasterChoice, conf
        case = TestMasterChoice()
        case.setUp()
        slave = case.slave()
        slave.audit = port_events.recorder(6)
        case.feed(slave, conf('MD9DIG', 'MD1AAA-2', 'UA', cmd=False, pf=True), conf('MD9DIG'), conf('MD9DIG'))
        self.assertEqual(slave.master(), 'MD9DIG')
        self.assertEqual(kinds(6), ['dama_master'])
        self.assertIn('MD9DIG', port_events.entries(0, 0)[0][3])

    def test_ports_set_the_hook(self):
        """ the port mixins hand the recorder of their port to master and slave """
        import inspect
        from ax25.ax25_ports import dama_master, dama_slave
        self.assertIn('port_events.recorder(', inspect.getsource(dama_master.DamaMasterPortMixin))
        self.assertIn('port_events.recorder(', inspect.getsource(dama_slave.DamaSlavePortMixin))


class TestPortLoop(_LoopCase):
    def setUp(self):
        super().setUp()
        port_events.clear()
        self.addCleanup(port_events.clear)

    def test_down_and_up(self):
        tnc, port = self.kiss_port(0)
        self.start(port)
        self.assertTrue(tnc.wait_client())
        tnc.close_client()
        self.assertTrue(tnc.wait_client(count=2))
        self.assertTrue(wait_for(lambda: port.device_state == DEVICE_RUNNING and kinds() == ['port_down', 'port_up'],
                                 3))

    def test_failed_without_restart(self):
        tnc, port = self.kiss_port(80, parm_dev_reconnect=False)
        thread = self.start(port)
        self.assertTrue(tnc.wait_client())
        tnc.close_client()
        thread.join(3)
        self.assertEqual(kinds(), ['port_failed'])


if __name__ == '__main__':
    unittest.main()
