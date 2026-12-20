""" MS3a: the Meshtastic port can use PoPT's own driver ('builtin') instead of the library ('library'). """
import unittest
from unittest import mock

from ax25.ax25_ports.mesh import meshtastic_stream
from ax25.ax25_ports.mesh.config import (DRIVER_BUILTIN, DRIVER_DEFAULT, DRIVER_LIBRARY, PORTNUM_PRIVATE,
                                         normalize_mesh_cfg, normalize_meshcore_cfg)
from gui.settings.port_settings import mesh_model
from meshtastic_fake import wait_for
from meshtastic_stream_fake import FakeMeshtasticNode, MY_NUM, PEER_NUM
from test_meshtastic_port import PORT_ID, PortCase, frame_bytes, make_handler, setup_port_cfg, tx_frame
from ax25.ax25_ports.mesh import codec

NO_LIB = (False, "python package 'meshtastic' not installed")


class TestDriverOption(unittest.TestCase):
    def test_normalize(self):
        self.assertEqual(DRIVER_DEFAULT, DRIVER_LIBRARY)            # MS3a: the default stays the library
        self.assertEqual(normalize_mesh_cfg({})['driver'], DRIVER_LIBRARY)
        self.assertEqual(normalize_mesh_cfg(dict(driver='BUILTIN'))['driver'], DRIVER_BUILTIN)
        self.assertEqual(normalize_mesh_cfg(dict(driver='other'))['driver'], DRIVER_LIBRARY)
        self.assertEqual(normalize_mesh_cfg(dict(driver=None))['driver'], DRIVER_LIBRARY)

    def test_gui_model(self):
        form = mesh_model.mesh_form(dict(driver='builtin'))
        self.assertEqual(form['driver'], 'builtin')
        cfg, _parm, errors = mesh_model.mesh_collect(dict(form, driver='builtin'), '192.0.2.10', '4403')
        self.assertEqual((cfg['driver'], errors), ('builtin', []))
        self.assertIn('driver', mesh_model.MESHCORE_HIDDEN)
        self.assertTrue(mesh_model.library_hint_needed('mesh', 'library', False))
        self.assertFalse(mesh_model.library_hint_needed('mesh', 'builtin', False))
        self.assertFalse(mesh_model.library_hint_needed('mesh', 'library', True))
        self.assertFalse(mesh_model.library_hint_needed('meshcore', 'library', False))
        self.assertEqual(normalize_meshcore_cfg(dict(driver='builtin'))['driver'], 'builtin')   # unused there


class TestPortWithOwnDriver(PortCase):
    def setUp(self):
        self.fakes = []

        def factory(target, timeout):
            self.fakes.append(FakeMeshtasticNode())
            self.targets.append(target)
            return self.fakes[-1].transport()
        self.targets = []
        real = meshtastic_stream.MeshtasticStreamDriver
        patcher = mock.patch.object(meshtastic_stream, 'MeshtasticStreamDriver',
                                    side_effect=lambda: real(transport_factory=factory, config_timeout=2.0))
        patcher.start()
        self.addCleanup(patcher.stop)
        lib = mock.patch('ax25.ax25_ports.ax25Port_Meshtastic.library_available', return_value=NO_LIB)
        lib.start()
        self.addCleanup(lib.stop)

    def builtin_port(self, **mesh):
        from ax25.ax25_ports.ax25Port_Meshtastic import MeshtasticPort
        setup_port_cfg(mesh=dict(dict(driver='builtin'), **mesh))
        self.handler = make_handler()
        self.port = MeshtasticPort(PORT_ID, self.handler)
        self.addCleanup(self.port.close_device)
        self.assertTrue(self.port.device_is_running)
        self.port.link._tx_gap = 0.0
        self.assertTrue(wait_for(lambda: self.port.link.is_connected))
        return self.port

    def test_runs_without_library(self):
        port = self.builtin_port()
        status = port.mesh_status()
        self.assertEqual((status['driver'], status['my_id']), ('builtin', f'!{MY_NUM:08x}'))
        self.assertEqual(status['dev_node_infos'], 3)
        self.assertEqual(self.targets[0], dict(conn='tcp', host='192.0.2.10', port=10093))

    def test_ui_frame_both_ways_and_reconnect(self):
        port = self.builtin_port()
        port.tx(tx_frame(info=b'Moin'))
        self.assertTrue(wait_for(lambda: self.fakes[0].sent))
        payload, portnum, dest = self.fakes[0].sent[0][:3]
        self.assertEqual((portnum, dest), (PORTNUM_PRIVATE, 0xFFFFFFFF))
        self.assertEqual(codec.classify(payload)[0], codec.KIND_POPT)
        self.fakes[0].inject(codec.encode_ax25(frame_bytes(info=b'CQ')), PORTNUM_PRIVATE, src=PEER_NUM)
        self.assertTrue(wait_for(lambda: port.link.status()['rx'] == 1))
        self.assertEqual(len(self.run_rx()), 1)
        self.fakes[0].reboot()
        self.assertTrue(wait_for(lambda: len(self.fakes) == 2 and port.link.is_connected, timeout=8.0))

    def test_library_driver_without_library_names_both_ways(self):
        from ax25.ax25_ports.ax25Port_Meshtastic import MeshtasticPort
        setup_port_cfg(mesh=dict(driver='library'))
        with self.assertLogs('PoPT', level='ERROR') as logs:
            port = MeshtasticPort(PORT_ID, make_handler())
        self.assertFalse(port.device_is_running)
        self.assertIn('pip install', logs.output[0])
        self.assertIn("driver 'builtin'", logs.output[0])
        self.assertEqual(self.fakes, [])


if __name__ == '__main__':
    unittest.main()
