"""Gap audit r42 part 2, L9 (KOORDINATION>TNC-19): the AGWPE server does not offer parm_agw_port.

Everything PoPT sends is lost at the server, the port still counts as running, and before only the log said so.
Now: one system line in the monitor (throttled) and a hint in the AGW part of the port settings. Counter checks:
no line when the port is offered or -1 (all ports), the second event within the throttle gives no line.
"""
import unittest
from types import SimpleNamespace

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_l2.ax25AGWPE import AGWPEHandler
from ax25.ax25_ports import port_notice
from ax25.ax25_ports.ax25Port_AGWPE_TCP import AGWPE_TCP
from cfg.string_tab import STR_TABLE
from device_fakes import FakeAgwpe, agw_frame, make_port, minimal_handler, port_cfg, wait_for
from gui.settings.port_settings import agw_model


def g_frame(count: int) -> bytes:
    text = f'{count};' + ''.join(f'Port{n + 1} x;' for n in range(count))
    return agw_frame('G', data=text.encode() + b'\x00')


class TestHandlerFlag(unittest.TestCase):
    def test_missing_port_is_kept(self):
        agw = AGWPEHandler({'parm_agw_port': 2})
        agw.decode_tnc(g_frame(1))
        self.assertEqual(agw.port_missing, (2, 1))

    def test_offered_port_is_not_missing(self):
        agw = AGWPEHandler({'parm_agw_port': 1})
        agw.decode_tnc(g_frame(2))
        self.assertIsNone(agw.port_missing)

    def test_all_ports_never_missing(self):
        agw = AGWPEHandler({})
        agw.decode_tnc(g_frame(0))
        self.assertIsNone(agw.port_missing)

    def test_answer_after_a_server_change_clears_it(self):
        agw = AGWPEHandler({'parm_agw_port': 1})
        agw.decode_tnc(g_frame(1))
        agw.decode_tnc(g_frame(2))
        self.assertIsNone(agw.port_missing)


class TestMonitorLine(unittest.TestCase):
    def setUp(self):
        port_notice.reset()
        self.addCleanup(port_notice.reset)
        self.sent = []
        self.handler = minimal_handler()
        self.handler.api = SimpleNamespace(sysmsg_to_gui=self.sent.append)

    def _port(self, agw_port):
        agw = FakeAgwpe(0, ports=('Port1 a',))
        self.addCleanup(agw.close)
        port = make_port(AGWPE_TCP, port_cfg(7, 'AGWPE-TCP', agw.address, parm_agw_port=agw_port), self.handler)
        self.addCleanup(port.close_device)
        self.assertTrue(wait_for(lambda: port.tnc_protocol.server_ports is not None or len(agw.requests) >= 2))
        return port

    def test_missing_port_one_line_in_the_monitor(self):
        port = self._port(3)
        self.assertTrue(wait_for(lambda: port.tnc_protocol.port_missing is not None))
        port._agw_port_notice()
        self.assertEqual(len(self.sent), 1, self.sent)
        self.assertIn('7', self.sent[0])
        self.assertIn('3', self.sent[0])

    def test_throttled(self):
        port = self._port(3)
        self.assertTrue(wait_for(lambda: port.tnc_protocol.port_missing is not None))
        for _n in range(5):
            port._agw_port_notice()
        self.assertEqual(len(self.sent), 1)

    def test_offered_port_no_line(self):
        port = self._port(0)
        port._agw_port_notice()
        self.assertEqual(self.sent, [])

    def test_without_gui_nothing_and_no_error(self):
        port = SimpleNamespace(port_id=4, _popt_handler=SimpleNamespace(),
                               tnc_protocol=SimpleNamespace(port_missing=(2, 1)))
        self.assertFalse(port_notice.port_sysmsg(port, 't2e_sysmsg_agw_port_missing', 4, 2, 1))


class TestSettingsHint(unittest.TestCase):
    def test_hint_values(self):
        port = SimpleNamespace(tnc_protocol=SimpleNamespace(port_missing=(2, 1)))
        self.assertEqual(agw_model.port_missing(port), (2, 1))

    def test_no_hint(self):
        self.assertIsNone(agw_model.port_missing(None))
        self.assertIsNone(agw_model.port_missing(SimpleNamespace(tnc_protocol=SimpleNamespace(port_missing=None))))


class TestTexts(unittest.TestCase):
    def test_every_language_and_placeholders(self):
        for key, args in (('t2e_sysmsg_agw_port_missing', 3), ('t2e_agw_port_missing_hint', 2)):
            texts = STR_TABLE[key]
            self.assertEqual(len(texts), 11, key)
            for text in texts:
                self.assertEqual(text.count('{}'), args, (key, text))
                text.format(*range(args))


if __name__ == '__main__':
    unittest.main()
