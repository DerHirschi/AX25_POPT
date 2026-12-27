"""
KOORDINATION>PRP-43 (gap audit A8-A11, B3 b): while nothing used PRP over UI, a 'ui_enabled' or 'ui_obj_enabled'
= True saved before r42 could not be switched off in the greyed-out settings, so the core counted both as off; the
value in the file stays as it is.
R72 (KOORDINATION, PRIO 106): the datagrams (OPT 40) are open - remote GPIO is their first user. Objects over UI
(A8-A10: OPT 41/42, send_object, broadcast list) stay closed on their own switch ui_const.UI_OBJ_AVAILABLE,
whatever the file says: ui_rx does not take them, the hub's object side sees 'ui_obj_enabled' False.
"""
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from prp.prp_ui import service, ui_const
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


class Base(unittest.TestCase):
    def setUp(self):
        self.cfg = {'ui_enabled': True, 'ui_obj_enabled': True, 'ui_obj_bc_auto': True, 'ui_mode': 'aggressive'}
        self.saved = dict(self.cfg)
        p = mock.patch.object(service, '_prp_cfg', lambda: self.cfg)
        p.start()
        self.addCleanup(p.stop)
        self.core = _Core()
        self.addCleanup(service.stop_hub, self.core)


class TestR72(Base):
    def test_switches(self):
        self.assertIs(ui_const.UI_AVAILABLE, True)
        self.assertIs(ui_const.UI_OBJ_AVAILABLE, False)

    def test_factory_values_stay_off(self):
        from cfg.default_config import getNew_PRP_cfg
        cfg = getNew_PRP_cfg()
        for key in ('ui_enabled', 'ui_obj_enabled', 'ui_gpio_enabled'):
            self.assertIs(cfg.get(key), False, key)

    def test_datagrams_count_objects_not(self):
        self.assertTrue(service.ui_enabled())
        self.assertFalse(service.ui_obj_enabled())
        self.assertTrue(service.ui_rx(self.core, 0, _conf(INFO)))
        hub = service.get_hub(self.core, create=False)
        self.assertIsNotNone(hub)
        self.assertFalse(hub._obj_on())                                # old True in the file: objects stay off
        self.assertFalse(hub._obj_cfg_now()['ui_obj_bc_auto'])
        self.assertEqual(self.cfg, self.saved)                         # the file value is not touched

    def test_send_object_refused(self):
        service.ui_rx(self.core, 0, _conf(INFO))
        hub = service.get_hub(self.core, create=False)
        self.assertIs(hub.send_object('MD2XYZ', 'MD1ABC', 0, b'data'), False)

    def test_objects_need_their_own_switch_counter_check(self):
        with mock.patch.object(service, 'UI_OBJ_AVAILABLE', True):
            self.assertTrue(service.ui_obj_enabled())
            self.assertTrue(service._obj_prp_cfg()['ui_obj_enabled'])
        self.assertFalse(service._obj_prp_cfg()['ui_obj_enabled'])

    def test_datagram_switch_still_holds(self):
        with mock.patch.object(service, 'UI_AVAILABLE', False):
            self.assertFalse(service.ui_enabled())
            self.assertFalse(service.ui_rx(self.core, 0, _conf(INFO)))

    def test_settings_follow_the_core_switch(self):
        from gui.settings import prp_ui_section
        self.assertIs(prp_ui_section.AVAILABLE, service.UI_AVAILABLE)
        self.assertIs(prp_ui_section.OBJ_AVAILABLE, service.UI_OBJ_AVAILABLE)


if __name__ == '__main__':
    unittest.main()
