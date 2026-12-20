"""DEV-TNC T6: TNC2-EMU in the device table and the port config default (shared files)."""
import unittest

import cli  # noqa: F401  import order (circular imports in PoPT)
from ax25.ax25_ports.tnc_emu.config import PORT_TYPE
from cfg.default_config import getNew_port_cfg


class TestRegistration(unittest.TestCase):
    """ Shared-file part (review diff T6): device table and port config default. """

    def test_device_table(self):
        from ax25.ax25_ports import AX25DeviceTAB
        from ax25.ax25_ports.ax25Port_TNC2EMU import TNC2EMUPort
        self.assertIs(AX25DeviceTAB[PORT_TYPE], TNC2EMUPort)

    def test_parm_tnc2emu_survives_port_cfg_update(self):
        from types import SimpleNamespace
        from cfg.popt_config import Main_CFG
        stored = getNew_port_cfg()
        stored.update(parm_PortNr=3, parm_PortTyp=PORT_TYPE, parm_tnc2emu=dict(radio_port=1, channels=4))
        fake = SimpleNamespace(_config={'port_cfgs': {3: stored}})
        Main_CFG._update_old_PORT_CFGs(fake)
        self.assertEqual(fake._config['port_cfgs'][3]['parm_tnc2emu'], dict(radio_port=1, channels=4))
        self.assertEqual(getNew_port_cfg()['parm_tnc2emu'], {})


if __name__ == '__main__':
    unittest.main()
