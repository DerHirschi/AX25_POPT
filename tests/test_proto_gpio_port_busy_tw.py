"""
Testwache P99 B GPIO, port part (KOORDINATION; feature/tnc-p99-gpio 32ae9f0e6, DEV-TNC): port.channel_busy_s()
picks its source by parm_dcd_source - dw_lines (the tracker), gpio (edge_service.edge_busy_s(port id)), off (None);
missing or unknown = dw_lines. Each source alone, per port, the 120 s cap through the GPIO service, bad answers
-> None, no I/O. Synthetic: a fake tracker and the real EdgeService over a fake input set.
"""
import cli  # noqa: F401
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_ports.tx_confirm_port import TxConfirmPortMixin
from poptGPIO import edge_service as es


class Port(TxConfirmPortMixin):
    def __init__(self, port_id=3, **cfg):
        self.port_id = port_id
        self._port_cfg = dict(cfg)
        self._txc = SimpleNamespace(channel_busy=lambda: 7.0)     # Dire Wolf's lines say: busy 7 s

    def is_multi_ch_slave(self):
        return False


class FakeInputs:
    def __init__(self, busy):
        self.busy = dict(busy)          # pin -> seconds or None

    def busy_s(self, pin):
        return self.busy.get(pin)

    def stop(self, t=0):
        return True


class PortSource(unittest.TestCase):
    def setUp(self):
        svc = es.EdgeService(FakeInputs({26: 2.5, 19: 130.0}), {3: 26, 4: 19})
        patcher = mock.patch.object(es, '_service', svc)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_default_and_unknown_are_dw_lines(self):
        for cfg in ({}, {'parm_dcd_source': 'x'}, {'parm_dcd_source': None}, {'parm_dcd_source': 'GPIO'}):
            with self.subTest(cfg=cfg):
                self.assertEqual(Port(**cfg).channel_busy_s(), 7.0)

    def test_dw_lines_ignores_gpio(self):
        self.assertEqual(Port(parm_dcd_source='dw_lines', parm_dcd_gpio_pin=26).channel_busy_s(), 7.0)

    def test_gpio_ignores_the_tracker(self):
        p = Port(parm_dcd_source='gpio', parm_dcd_gpio_pin=26)
        self.assertEqual(p.channel_busy_s(), 2.5)
        p._txc = None
        self.assertEqual(p.channel_busy_s(), 2.5, 'no tracker needed')

    def test_off_never_busy(self):
        p = Port(parm_dcd_source='off')
        self.assertIsNone(p.channel_busy_s())
        p._txc = None
        self.assertIsNone(p.channel_busy_s())

    def test_per_port_and_cap(self):
        self.assertIsNone(Port(4, parm_dcd_source='gpio').channel_busy_s(), 'port 4: 130 s, stuck: not trusted')
        self.assertIsNone(Port(5, parm_dcd_source='gpio').channel_busy_s(), 'port 5 has no input')

    def test_gpio_without_service(self):
        with mock.patch.object(es, '_service', None):
            self.assertIsNone(Port(parm_dcd_source='gpio').channel_busy_s())

    def test_bad_answers(self):
        for value in (True, False, 'x', [1], object()):
            with self.subTest(value=value):
                with mock.patch.object(es, 'edge_busy_s', lambda pid, v=value: v):
                    self.assertIsNone(Port(parm_dcd_source='gpio').channel_busy_s())
                p = Port()
                p._txc = SimpleNamespace(channel_busy=lambda v=value: v)
                self.assertIsNone(p.channel_busy_s())

    def test_errors_none(self):
        def boom(_pid):
            raise RuntimeError('edge')
        with mock.patch.object(es, 'edge_busy_s', boom):
            self.assertIsNone(Port(parm_dcd_source='gpio').channel_busy_s())
        p = Port()
        p._txc = SimpleNamespace(channel_busy=lambda: 1 / 0)
        self.assertIsNone(p.channel_busy_s())

    def test_no_port_cfg(self):
        p = Port()
        del p._port_cfg
        self.assertEqual(p.channel_busy_s(), 7.0)


if __name__ == '__main__':
    unittest.main()
