"""
R42 (order DEV-Koordination, spec doc/protokolle/TX_BESTAETIGUNG.md section 6): a NEW KISS port gets the TX
confirmation 'ptt' from every place that creates ports (port settings, port wizard, first start wizard, console).
Saved ports keep their value; an old config without the key is filled with 'off' (getNew_port_cfg). Without a
managed instance writing PTT lines the port stays off by itself.
"""
import unittest

import cli  # noqa: F401  (import order: avoids circular imports)
from cfg.default_config import getNew_port_cfg, port_type_defaults
from cfg.popt_config import Main_CFG
from core import console_port
from core.wizard import first_start, port_wizard
from gui.settings.port_settings import model


class _Cfg:
    _update_old_PORT_CFGs = Main_CFG._update_old_PORT_CFGs

    def __init__(self, port_cfgs):
        self._config = {'port_cfgs': port_cfgs}


class TestFactoryValue(unittest.TestCase):
    def test_old_configs_are_filled_with_off(self):
        self.assertEqual(getNew_port_cfg()['parm_tx_confirm'], 'off')

    def test_new_kiss_ports_get_ptt(self):
        self.assertEqual(port_type_defaults('KISSTCP')['parm_tx_confirm'], 'ptt')
        self.assertEqual(port_type_defaults('KISSSER')['parm_tx_confirm'], 'ptt')
        self.assertNotIn('parm_tx_confirm', port_type_defaults('AXIP'))

    def test_saved_values_stay(self):
        old = {'parm_PortNr': 1, 'parm_PortTyp': 'KISSTCP'}                  # saved before R41: no key
        cfg = _Cfg({1: dict(old), 2: dict(old, parm_PortNr=2, parm_tx_confirm='ptt'),
                    3: dict(old, parm_PortNr=3, parm_tx_confirm='off')})
        cfg._update_old_PORT_CFGs()
        got = {pid: c['parm_tx_confirm'] for pid, c in cfg._config['port_cfgs'].items()}
        self.assertEqual(got, {1: 'off', 2: 'ptt', 3: 'off'})

    def test_schema(self):
        import cfg.schema.ax25 as schema
        entry = [e for e in schema.ENTRIES if e['path'].endswith('parm_tx_confirm')]
        self.assertEqual(len(entry), 1)
        self.assertEqual([c[0] for c in entry[0]['choices']], ['off', 'ptt', 'gpio'])     # 'gpio': R79 S2


class TestEveryPlace(unittest.TestCase):
    def test_port_settings(self):
        cfg = model.apply_type_defaults(getNew_port_cfg(), 'DIREWOLF')      # Direwolf port: saved as KISSTCP
        self.assertEqual(cfg['parm_tx_confirm'], 'ptt')
        cfg.update(parm_PortNr=1, parm_PortName='P1', parm_PortTyp='KISSTCP', parm_PortParm=('192.0.2.1', 10093))
        new, errors = model.collect(cfg, model.form_from_cfg(cfg))
        self.assertEqual(errors, [])
        self.assertEqual(new['parm_tx_confirm'], 'ptt')
        model.apply_type_defaults(cfg, 'AXIP')                              # type changed back
        self.assertEqual(cfg['parm_tx_confirm'], 'off')

    def test_saved_port_in_the_settings_unchanged(self):
        cfg = getNew_port_cfg()
        cfg.update(parm_PortNr=1, parm_PortName='P1', parm_PortTyp='KISSTCP', parm_PortParm=('192.0.2.1', 10093))
        new, errors = model.collect(cfg, model.form_from_cfg(cfg))
        self.assertEqual(errors, [])
        self.assertEqual(new['parm_tx_confirm'], 'off')

    def test_wizards_and_console(self):
        cfg = port_wizard.build_port_cfg({'kind': 'modem', 'modem_host': '127.0.0.1', 'modem_port': '10093'},
                                         4, getNew_port_cfg())
        self.assertEqual(cfg['parm_tx_confirm'], 'ptt')
        state = {'way': 'modem', 'modem_host': '127.0.0.1', 'modem_port': '10093', 'call': 'MD1ABC'}
        self.assertEqual(first_start.build_port_cfg(state, 0, getNew_port_cfg())['parm_tx_confirm'], 'ptt')
        cfg = console_port.build_port_cfg(2, 'KISSTCP', '127.0.0.1', 10093, 'Modem', ['MD1ABC'])
        self.assertEqual(cfg['parm_tx_confirm'], 'ptt')


class TestOffByItself(unittest.TestCase):
    """ 'ptt' without a managed instance: no tracker, the link keeps T1 from handing over """

    def _port(self, **cfg):
        from ax25.ax25_ports.tx_confirm_port import TxConfirmPortMixin

        class Port(TxConfirmPortMixin):
            port_id = 1
            _popt_handler = None

            def is_multi_ch_slave(self):
                return False
        port = Port()
        port._port_cfg = dict(getNew_port_cfg(), **cfg)
        return port

    def test_no_instance(self):
        port = self._port(parm_tx_confirm='ptt')
        self.assertEqual(port._txc_wanted(), 'no managed instance')
        port._txc_start()
        self.assertIsNone(port._txc)

    def test_instance_unknown(self):
        port = self._port(parm_tx_confirm='ptt', parm_ext_instance='dw1')
        self.assertEqual(port._txc_wanted(), '')
        port._txc_start()
        self.assertIsNone(port._txc)


if __name__ == '__main__':
    unittest.main()
