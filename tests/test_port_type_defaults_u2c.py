"""
U2c B3 (DIREWOLF>TNC-5, CONFIG>TNC-2): factory values per port type, only for NEW ports.
KISS over TCP needs no TNC init strings: a new KISSTCP port gets parm_kiss_send_init False from every place that
creates ports (port settings, port wizard, first start wizard, console). getNew_port_cfg() stays True (it also
fills missing keys of old configs); a saved port keeps its value; KISSSER stays True.
"""
import unittest
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from cfg.default_config import getNew_port_cfg, port_type_defaults, PORT_TYPE_DEFAULTS
from core import console_port
from core.wizard import first_start, port_wizard
from gui.settings.port_settings import direwolf_model
from gui.settings.port_settings import model


def port_cfg(typ, parm, **extra):
    cfg = getNew_port_cfg()
    cfg.update(parm_PortNr=1, parm_PortName='P1', parm_PortTyp=typ, parm_PortParm=parm)
    cfg.update(extra)
    return cfg


class TestTable(unittest.TestCase):
    def test_new_port_cfg_unchanged(self):
        self.assertIs(getNew_port_cfg()['parm_kiss_send_init'], True)

    def test_copy_and_unknown(self):
        values = port_type_defaults('KISSTCP')
        self.assertEqual(values, {'parm_kiss_send_init': False})
        values['parm_kiss_send_init'] = True
        self.assertFalse(PORT_TYPE_DEFAULTS['KISSTCP']['parm_kiss_send_init'])
        self.assertEqual(port_type_defaults('KISSSER'), {})
        self.assertEqual(port_type_defaults(''), {})
        self.assertEqual(port_type_defaults(None), {})


class TestEveryPlace(unittest.TestCase):
    def test_port_settings_new_port(self):
        cfg = port_cfg('KISSTCP', ('192.0.2.1', 10093))
        new, errors = model.collect(cfg, model.form_from_cfg(cfg), is_new=True)
        self.assertEqual(errors, [])
        self.assertFalse(new['parm_kiss_send_init'])

    def test_port_settings_saved_port_unchanged(self):
        cfg = port_cfg('KISSTCP', ('192.0.2.1', 10093))
        new, errors = model.collect(cfg, model.form_from_cfg(cfg))
        self.assertEqual(errors, [])
        self.assertTrue(new['parm_kiss_send_init'])

    def test_port_settings_direwolf_new_port(self):
        """ Direwolf port: saved as KISSTCP by its hook, the type values come after it """
        cfg = port_cfg('KISSTCP', ('127.0.0.1', 10093))
        form = model.form_from_cfg(cfg)
        form['choice'] = 'DIREWOLF'

        def hook(new, form, errors, check_files=True):
            new['parm_PortTyp'] = direwolf_model.BASE_TYPE
        with mock.patch.object(direwolf_model, 'apply_to_cfg', side_effect=hook):
            new, _errors = model.collect(cfg, form, is_new=True)
        self.assertEqual(new['parm_PortTyp'], 'KISSTCP')
        self.assertFalse(new['parm_kiss_send_init'])

    def test_port_settings_kissser_stays(self):
        cfg = port_cfg('KISSSER', ('/dev/ttyUSB0', 9600))
        new, _errors = model.collect(cfg, model.form_from_cfg(cfg), is_new=True)
        self.assertTrue(new['parm_kiss_send_init'])

    def test_port_wizard(self):
        cfg = port_wizard.build_port_cfg({'kind': 'modem', 'modem_host': '127.0.0.1', 'modem_port': '10093'},
                                         4, getNew_port_cfg())
        self.assertEqual(cfg['parm_PortTyp'], 'KISSTCP')
        self.assertFalse(cfg['parm_kiss_send_init'])
        cfg = port_wizard.build_port_cfg({'kind': 'serial', 'serial_dev': '/dev/ttyUSB0', 'serial_baud': '9600'},
                                         5, getNew_port_cfg())
        self.assertTrue(cfg['parm_kiss_send_init'])

    def test_first_start_wizard(self):
        state = {'way': 'modem', 'modem_host': '127.0.0.1', 'modem_port': '10093', 'call': 'MD1ABC'}
        cfg = first_start.build_port_cfg(state, 0, getNew_port_cfg())
        self.assertEqual(cfg['parm_PortTyp'], 'KISSTCP')
        self.assertFalse(cfg['parm_kiss_send_init'])
        old = port_cfg('KISSTCP', ('127.0.0.1', 10093))          # existing port with the same connection
        cfg = first_start.build_port_cfg(state, 1, old, existing=True)
        self.assertTrue(cfg['parm_kiss_send_init'])

    def test_console(self):
        cfg = console_port.build_port_cfg(2, 'KISSTCP', '127.0.0.1', 10093, 'Modem', ['MD1ABC'])
        self.assertFalse(cfg['parm_kiss_send_init'])
        cfg = console_port.build_port_cfg(3, 'KISSSER', '/dev/ttyUSB0', 9600, 'TNC', ['MD1ABC'])
        self.assertTrue(cfg['parm_kiss_send_init'])


if __name__ == '__main__':
    unittest.main()
