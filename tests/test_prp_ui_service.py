"""
PRIO 76 U3b: PRP over UI wired in - one hub per core (prp/prp_ui/service.py), the UI receive path of the port,
settings ui_* local only (remote SET refused, a whole prp_cfg keeps the local values), off from the factory.
"""
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order, circular imports in PoPT)
from ax25.ax25_ports.ax25Port import AX25Port
from cfg.default_config import getNew_PRP_cfg
from prp.prp_admin.prp_admin_modules.prpAdminMod_config import keep_local_prp_values, protected_cfg_reason
from prp.prp_admin.prpAdmin_fields import lock_reason
from prp.prp_ui import service
from prp.prp_ui.frame import Datagram, encode


class Core:
    def __init__(self, ports):
        self.port_manager = SimpleNamespace(ax25_ports=ports)


def _conf(info):
    return {'pid_hex': '0xf0', 'payload': info, 'from_call_str': 'MD1ABC', 'to_call_str': 'MD2XYZ',
            'via_calls_str_c_bit': [], 'axip_add': ('', 0)}


INFO = encode(Datagram(1, 0, 1, b'', b'\0' * 6))


class ServiceTest(unittest.TestCase):
    def setUp(self):
        self.cfg = {'ui_enabled': True}
        patcher = mock.patch.object(service, '_prp_cfg', lambda: self.cfg)
        patcher.start()
        self.addCleanup(patcher.stop)
        avail = mock.patch.object(service, 'UI_AVAILABLE', True)      # the hub as it runs from R43 on
        avail.start()                                                # (until then: test_prp_ui_available)
        self.addCleanup(avail.stop)
        self.port = mock.Mock()
        self.port.quiet_for.return_value = 42.0
        self.port._port_cfg = {'parm_baud': 9600}
        self.core = Core({0: self.port})
        self.addCleanup(service.stop_hub, self.core)

    def test_factory_default_off(self):
        cfg = getNew_PRP_cfg()
        self.assertIs(cfg['ui_enabled'], False)
        self.cfg = cfg
        self.assertFalse(service.ui_rx(self.core, 0, _conf(INFO)))
        self.assertIsNone(service.get_hub(self.core, create=False))     # off: no hub, no thread

    def test_on_one_hub_per_core(self):
        self.assertTrue(service.ui_rx(self.core, 0, _conf(INFO)))
        hub = service.get_hub(self.core, create=False)
        self.assertIsNotNone(hub)
        self.assertIs(service.get_hub(self.core), hub)
        self.assertIsNot(service.get_hub(Core({})), hub)
        service.stop_hub(Core({}))
        self.assertFalse(service.ui_rx(self.core, 0, _conf(b'hallo')))   # not a datagram

    def test_hub_and_settings_share_one_store(self):
        """ two store objects on one file would write each other's old counters back (replay) """
        hub = service.get_hub(self.core)
        self.assertIs(hub._store, service.get_store())
        self.assertIs(service.get_store(), service.get_store())

    def test_only_true_switches_on(self):
        for value in ('1', 1, 'True', None):
            self.cfg = {'ui_enabled': value}
            self.assertFalse(service.ui_enabled(), value)

    def test_cfg_error_not_taken(self):
        with mock.patch.object(service, 'ui_enabled', side_effect=RuntimeError('cfg')):
            self.assertFalse(service.ui_rx(self.core, 0, _conf(INFO)))

    def test_burst_cfg(self):
        self.cfg = {'ui_enabled': True, 'ui_mode': 'passive', 'ui_burst': 3, 'admin_run_cmd': True}
        self.assertEqual(service.burst_cfg(), {'mode': 'passive', 'burst': 3})

    def test_port_functions(self):
        hub = service.get_hub(self.core)
        self.assertEqual(hub._quiet_for(0), 42.0)
        self.assertEqual(hub._quiet_for(7), 0.0)                       # unknown port: never quiet
        self.assertEqual(hub._baud(0), 9600)
        self.port.send_UI_frame.return_value = True
        hub._send_ui(0, 'MD1ABC', 'MD2XYZ', ('MD7DIG',), b'x')
        self.port.send_UI_frame.assert_called_with(own_call='MD1ABC', add_str='MD2XYZ MD7DIG', text=b'x',
                                                   pid=0xF0)
        self.port.send_UI_frame.return_value = False
        with self.assertRaises(OSError):
            hub._send_ui(0, 'MD1ABC', 'MD2XYZ', (), b'x')
        with self.assertRaises(LookupError):
            hub._send_ui(5, 'MD1ABC', 'MD2XYZ', (), b'x')


class LocalOnlyTest(unittest.TestCase):
    def test_remote_set_refused(self):
        for key in ('prp_cfg.ui_enabled', 'prp_cfg.ui_mode', 'prp_cfg.ui_burst', 'prp_cfg.admin_run_cmd'):
            self.assertTrue(protected_cfg_reason(key), key)
            self.assertTrue(lock_reason(key), key)
        self.assertIsNone(protected_cfg_reason('prp_cfg.handshake_timeout'))

    def test_whole_section_keeps_local(self):
        value = keep_local_prp_values({'ui_enabled': True, 'ui_mode': 'aggressive', 'handshake_timeout': 30},
                                      {'ui_enabled': False, 'ui_mode': 'normal'})
        self.assertEqual(value, {'ui_enabled': False, 'ui_mode': 'normal', 'handshake_timeout': 30})


class PortHookTest(unittest.TestCase):
    def _port(self):
        port = AX25Port.__new__(AX25Port)
        port.port_id = 3
        port._popt_handler = mock.Mock()
        return port

    def test_datagram_taken_before_aprs(self):
        port = self._port()
        frame = mock.Mock()
        frame.get_frame_conf.return_value = dict(_conf(INFO), to_call='MD2XYZ')
        frame.pid_byte.hex = 0xF0
        with mock.patch.object(service, 'ui_rx', return_value=True) as rx:
            self.assertFalse(port._rx_UI_handler(frame))
        rx.assert_called_once_with(port._popt_handler, 3, frame.get_frame_conf.return_value)
        port._popt_handler.get_aprs_ais.assert_not_called()

    def test_other_ui_goes_on(self):
        port = self._port()
        frame = mock.Mock()
        frame.get_frame_conf.return_value = dict(_conf(b'hallo'), to_call='APRS')
        frame.pid_byte.hex = 0xF0
        with mock.patch.object(service, 'ui_rx', return_value=False):
            port._rx_UI_handler(frame)
        port._popt_handler.get_aprs_ais.assert_called_once()


if __name__ == '__main__':
    unittest.main()
