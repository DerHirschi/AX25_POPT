"""
KOORDINATION>PRP-43 (gap audit A8-A11, B3 b): until R43 the PRP-UI settings are greyed out, so a 'ui_enabled' or
'ui_obj_enabled' = True saved before r42 could not be switched off any more and the port kept taking datagrams /
objects (service.ui_rx). Now the core counts both as off while prp/prp_ui/service.UI_AVAILABLE is False; the value
in the file stays as it is (R43 switches it on again as the user left it).
"""
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from prp.prp_ui import service
from prp.prp_ui.frame import Datagram, encode

INFO = encode(Datagram(1, 0, 1, b'', b'\0' * 6))


def _conf(info):
    return {'pid_hex': '0xf0', 'payload': info, 'from_call_str': 'MD1ABC', 'to_call_str': 'MD2XYZ',
            'via_calls_str_c_bit': [], 'axip_add': ('', 0)}


class _Core:
    def __init__(self):
        port = mock.Mock()
        port.quiet_for.return_value = 42.0
        port._port_cfg = {'parm_baud': 9600}
        self.port_manager = SimpleNamespace(ax25_ports={0: port})


class TestUntilR43(unittest.TestCase):
    def setUp(self):
        self.cfg = {'ui_enabled': True, 'ui_obj_enabled': True, 'ui_mode': 'aggressive'}
        self.saved = dict(self.cfg)
        p = mock.patch.object(service, '_prp_cfg', lambda: self.cfg)
        p.start()
        self.addCleanup(p.stop)
        self.core = _Core()
        self.addCleanup(service.stop_hub, self.core)

    def test_switch_is_off_in_r42(self):
        self.assertFalse(service.UI_AVAILABLE)

    def test_old_true_counts_as_off(self):
        self.assertFalse(service.ui_enabled())
        self.assertFalse(service.ui_obj_enabled())
        self.assertFalse(service.ui_rx(self.core, 0, _conf(INFO)))
        self.assertIsNone(service.get_hub(self.core, create=False))     # no hub, no thread
        self.assertEqual(self.cfg, self.saved)                         # the file value is not touched

    def test_from_r43_the_saved_value_counts_counter_check(self):
        with mock.patch.object(service, 'UI_AVAILABLE', True):
            self.assertTrue(service.ui_enabled())
            self.assertTrue(service.ui_obj_enabled())
            self.assertTrue(service.ui_rx(self.core, 0, _conf(INFO)))

    def test_settings_follow_the_core_switch(self):
        from gui.settings import prp_ui_section
        self.assertIs(prp_ui_section.AVAILABLE, service.UI_AVAILABLE)


if __name__ == '__main__':
    unittest.main()
