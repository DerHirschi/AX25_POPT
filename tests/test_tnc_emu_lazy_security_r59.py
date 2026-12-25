"""R59 (DEV-TNC, KOORDINATION>TNC-28 F2): the TNC2 emulator's transport loads core.security only when a port
asks for it. Config, settings model, setup core and the console import tnc_emu without the security core and
its state (core.security keeps the instance); a running port still gets the same security object.
"""
import unittest

from tests.test_ax25_ports_lazy_r59 import run


class TestLazySecurity(unittest.TestCase):
    def test_imports_without_core_security(self):
        for mod in ('ax25.ax25_ports.tnc_emu.transport', 'ax25.ax25_ports.tnc_emu.config',
                    'ax25.ax25_ports.tnc_emu.setup', 'gui.settings.port_settings.tnc2emu_model'):
            loaded = run(f'import {mod}\nprint(json.dumps(sorted(m for m in sys.modules if m.startswith("core."))))')
            self.assertEqual([m for m in loaded if m.startswith('core.security')], [], mod)

    def test_port_gets_the_security_of_core(self):
        from ax25.ax25_ports.tnc_emu import transport
        import core.security
        self.assertIs(transport.get_security(), core.security.get_security())


if __name__ == '__main__':
    unittest.main()
