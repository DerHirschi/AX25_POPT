""" Review R20b: node ids are '!' + exactly 8 hex digits of one node - never signs, never the broadcast number,
never the anonymous placeholder; on_lost of a device fires once even when reader and writer see the loss. """
import threading
import unittest

from ax25.ax25_ports.mesh import meshtastic_proto as mt
from ax25.ax25_ports.mesh.config import is_node_id, normalize_mesh_cfg
from ax25.ax25_ports.mesh.meshcore_driver import MeshCoreDevice
from ax25.ax25_ports.mesh.meshtastic_stream import MeshtasticDevice
from gui.settings.port_settings import mesh_model

BAD = ('!-0000001', '!+000abcd', '!ffffffff', '!FFFFFFFF', '!00000000', '! 000abcd', '!0x00abcd', '!0000abcg',
       '!000abcd', '!0000abcde', '0000abcd!', '', None, '^all')


class TestNodeIds(unittest.TestCase):
    def test_is_node_id(self):
        self.assertTrue(is_node_id('!0000abcd'))
        self.assertTrue(is_node_id('!0000ABCD'))
        for text in BAD:
            self.assertFalse(is_node_id(text), text)

    def test_config_table(self):
        nodes = {node: 'MD1ABC' for node in BAD if node is not None}
        nodes['!0000ABCD'] = 'md2xyz'
        cfg = normalize_mesh_cfg(dict(bridge_nodes=nodes))
        self.assertEqual(cfg['bridge_nodes'], {'!0000abcd': 'MD2XYZ'})

    def test_gui_table(self):
        nodes, bad = mesh_model.parse_nodes('!-0000001 MD1ABC\n!ffffffff MD2ABC\n!0000beef MD3ABC')
        self.assertEqual((nodes, bad), ({'!0000beef': 'MD3ABC'}, [1, 2]))

    def test_destination(self):
        self.assertEqual(mt.node_num('!0000ABCD'), 0xabcd)
        self.assertEqual(mt.node_num('^all'), mt.BROADCAST_NUM)
        for text in BAD:
            if text == '^all':
                continue
            with self.assertRaises(ValueError, msg=text):
                mt.node_num(text)


class _Transport:
    def read(self):
        return b''

    def write(self, data):
        pass

    def close(self):
        pass


class TestLostOnce(unittest.TestCase):
    def check(self, dev):
        calls = []
        dev.on_lost = lambda: calls.append(1)
        barrier = threading.Barrier(8)

        def hit():
            barrier.wait()
            dev._set_lost()
        threads = [threading.Thread(target=hit) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(calls, [1])

    def test_meshtastic_device(self):
        for _ in range(20):
            self.check(MeshtasticDevice(_Transport()))

    def test_meshcore_device(self):
        for _ in range(20):
            self.check(MeshCoreDevice(_Transport()))


if __name__ == '__main__':
    unittest.main()
