"""
U2c B3 (DIREWOLF>TNC-5, CONFIG>TNC-2): factory values per port type, only for NEW ports.
KISS over TCP needs no TNC init strings: a new KISSTCP port gets parm_kiss_send_init False from every place that
creates ports (port settings, port wizard, first start wizard, console). getNew_port_cfg() stays True (it also
fills missing keys of old configs); a saved port keeps its value; KISSSER stays True.
"""
import unittest

import cli  # noqa: F401  (import order: avoids circular imports)
from cfg.default_config import getNew_port_cfg, port_type_defaults, PORT_TYPE_DEFAULTS
from core import console_port
from core.wizard import first_start, port_wizard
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
        self.assertEqual(values, {'parm_kiss_send_init': False, 'parm_tx_confirm': 'ptt',   # R42: tx_confirm
                                  'parm_kiss_TXD': 30, 'parm_kiss_Pers': 63, 'parm_kiss_Slot': 10,
                                  'parm_kiss_Tail': 10})                                  # B25 R82
        values['parm_kiss_send_init'] = True
        self.assertFalse(PORT_TYPE_DEFAULTS['KISSTCP']['parm_kiss_send_init'])
        self.assertEqual(port_type_defaults('KISSSER'), {'parm_tx_confirm': 'ptt', 'parm_kiss_TXD': 50,
                                                         'parm_kiss_Pers': 63, 'parm_kiss_Slot': 10,
                                                         'parm_kiss_Tail': 15})          # B25 R82
        self.assertEqual(port_type_defaults(''), {})
        self.assertEqual(port_type_defaults(None), {})


class TestEveryPlace(unittest.TestCase):
    def test_port_settings_type_chosen(self):
        """ a NEW port takes the type values when the type is chosen (review CONFIG>TNC-3): the KISS window
            shows them, saving keeps them """
        cfg = getNew_port_cfg()
        model.apply_type_defaults(cfg, 'KISSTCP')
        self.assertFalse(cfg['parm_kiss_send_init'])
        cfg.update(parm_PortNr=1, parm_PortName='P1', parm_PortTyp='KISSTCP', parm_PortParm=('192.0.2.1', 10093))
        new, errors = model.collect(cfg, model.form_from_cfg(cfg))
        self.assertEqual(errors, [])
        self.assertFalse(new['parm_kiss_send_init'])

    def test_port_settings_user_choice_wins(self):
        """ new KISSTCP port, the KISS window sets 'send init' True: saving gives True (also saving again) """
        cfg = model.apply_type_defaults(getNew_port_cfg(), 'KISSTCP')
        cfg.update(parm_PortNr=1, parm_PortName='P1', parm_PortTyp='KISSTCP', parm_PortParm=('192.0.2.1', 10093))
        cfg['parm_kiss_send_init'] = True                   # GuiKissSettings OK
        for _ in range(2):
            new, _errors = model.collect(cfg, model.form_from_cfg(cfg))
            self.assertTrue(new['parm_kiss_send_init'])
            cfg = new

    def test_port_settings_type_changed_back(self):
        cfg = model.apply_type_defaults(getNew_port_cfg(), 'KISSTCP')
        model.apply_type_defaults(cfg, 'KISSSER')
        self.assertTrue(cfg['parm_kiss_send_init'])
        model.apply_type_defaults(cfg, 'DIREWOLF')          # Direwolf port: saved as KISSTCP
        self.assertFalse(cfg['parm_kiss_send_init'])

    def test_port_settings_saved_port_unchanged(self):
        cfg = port_cfg('KISSTCP', ('192.0.2.1', 10093))
        new, errors = model.collect(cfg, model.form_from_cfg(cfg))
        self.assertEqual(errors, [])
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
