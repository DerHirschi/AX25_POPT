"""DEV-Meshtastic R40: learned mesh node table kept over a restart (ax25/ax25_ports/mesh/node_store.py).
Conditions of DEV-Security (SECURITY>MESHTASTIC-2) and DEV-Config (CONFIG>MESHTASTIC-1): size limit,
strict values, symlink, mode 0600, throttled writing, int port id, port fingerprint."""
import json
import os
import shutil
import stat
import tempfile
import time
import unittest
from unittest import mock

from ax25.ax25_ports.mesh import node_store
from meshtastic_fake import FakeDriver, lib_packet, PEER_ID
from test_meshtastic_port import PEER, PORT_ID, PortCase, codec, frame_bytes, make_handler, setup_port_cfg

FP = node_store.port_fingerprint('MESHTASTIC', dict(conn='tcp', host='192.0.2.10', port=10093))
NODE = '!0000abcd'


def read(path):
    with open(path) as file:
        return file.read()


class StoreCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = os.path.join(self.dir, 'nodes_3.json')
        self.now = time.time()

    def write(self, body):
        with open(self.path, 'w') as file:
            file.write(body if isinstance(body, str) else json.dumps(body))

    def body(self, nodes, fp=FP):
        return dict(version=1, port=dict(typ='MESHTASTIC', id=fp), nodes=nodes)

    def load(self, max_entries=512):
        return node_store.load_nodes(self.path, FP, max_entries, now=self.now)


class TestNodeStore(StoreCase):
    def test_round_trip_mode_0600_and_only_three_fields(self):
        nodes = {'MD1ABC': dict(node=NODE, hops=1, seen=self.now - 60), 'MD2XY-7': dict(node='!0000beef', hops=-1, seen=self.now)}
        self.assertTrue(node_store.save_nodes(self.path, FP, 'MESHTASTIC', nodes))
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)
        with open(self.path) as file:
            data = json.load(file)
        self.assertEqual(set(data), {'version', 'port', 'nodes'})
        self.assertEqual(set(data['nodes']['MD1ABC']), {'node', 'hops', 'seen'})
        loaded = self.load()
        self.assertEqual(list(loaded), ['MD1ABC', 'MD2XY-7'])          # oldest first like the runtime table
        self.assertEqual(loaded['MD1ABC'], nodes['MD1ABC'])

    def test_missing_file_is_empty_and_quiet(self):
        with mock.patch.object(node_store, 'logger') as log:
            self.assertEqual(self.load(), {})
        self.assertEqual(log.method_calls, [])

    def test_other_port_fingerprint_learns_anew(self):
        self.write(self.body({'MD1ABC': dict(node=NODE, hops=1, seen=self.now)}, fp='0' * 16))
        with self.assertLogs('PoPT', level='INFO') as logs:
            self.assertEqual(self.load(), {})
        self.assertIn('another device', logs.output[0])

    def test_broken_json_and_bad_layout_warn_and_start_empty(self):
        for body in ('{"version": 1, "nodes": ', '\xff\xfe', '[]', json.dumps(dict(version=2, port={}, nodes={})),
                     json.dumps(dict(version=1, port=dict(id=FP), nodes=[]))):
            self.write(body)
            with self.assertLogs('PoPT', level='WARNING'):
                self.assertEqual(self.load(), {}, body)

    def test_oversized_file_is_not_parsed(self):
        self.write(self.body({'MD1ABC': dict(node=NODE, hops=1, seen=self.now)}))
        with mock.patch.object(node_store, 'MAX_FILE_BYTES', 50), mock.patch.object(node_store.json, 'loads') as loads:
            with self.assertLogs('PoPT', level='WARNING') as logs:
                self.assertEqual(self.load(), {})
        loads.assert_not_called()
        self.assertIn('larger than', logs.output[0])

    def test_symlink_is_neither_read_nor_written_through(self):
        target = os.path.join(self.dir, 'elsewhere.json')
        with open(target, 'w') as file:
            json.dump(self.body({'MD1ABC': dict(node=NODE, hops=1, seen=self.now)}), file)
        os.symlink(target, self.path)
        with self.assertLogs('PoPT', level='WARNING'):
            self.assertEqual(self.load(), {})
        before = read(target)
        with self.assertLogs('PoPT', level='WARNING'):
            self.assertFalse(node_store.save_nodes(self.path, FP, 'MESHTASTIC', {}))
        self.assertEqual(read(target), before)
        self.assertTrue(os.path.islink(self.path))

    def test_bad_values_are_dropped_one_by_one(self):
        good = dict(node=NODE, hops=2, seen=self.now)
        bad = {
            'md1abc': good, 'MD1ABC-16': good, 'MD1ABCDE': good, '../X': good, 'MD1A B': good,
            'MD2A': dict(good, node='0000abcd'), 'MD2B': dict(good, node='!0000abc'), 'MD2C': dict(good, node='!00000000'),
            'MD2D': dict(good, node=12), 'MD3A': dict(good, hops=8), 'MD3B': dict(good, hops=-2),
            'MD3C': dict(good, hops=True), 'MD3D': dict(good, hops='1'), 'MD3E': dict(good, hops=1.0),
            'MD4A': dict(good, seen='1'), 'MD4B': dict(good, seen=True), 'MD4D': dict(good, seen=self.now + 3 * 86400),
            'MD4E': dict(good, seen=self.now - (node_store.NODE_KEEP_DAYS + 1) * 86400), 'MD5A': 'x', 'MD5B': None,
        }
        body = json.dumps(self.body(dict(bad, MD9OK=good))).replace('"MD4B"', '"MD4C": {"node": "!0000abcd", "hops": 1, '
                                                                    '"seen": NaN}, "MD4B"')
        self.write(body)
        with self.assertLogs('PoPT', level='INFO') as logs:
            loaded = self.load()
        self.assertEqual(list(loaded), ['MD9OK'])
        self.assertIn(f'{len(bad) + 1} dropped', logs.output[0])

    def test_at_most_max_entries_the_newest_stay(self):
        nodes = {f'MD{i}AB': dict(node=NODE, hops=0, seen=self.now - 100 + i) for i in range(5)}
        self.write(self.body(nodes))
        with self.assertLogs('PoPT', level='INFO'):
            loaded = self.load(max_entries=3)
        self.assertEqual(list(loaded), ['MD2AB', 'MD3AB', 'MD4AB'])

    def test_port_id_only_as_int(self):
        self.assertEqual(os.path.basename(node_store.nodes_path(3)), 'nodes_3.json')
        self.assertEqual(os.path.basename(node_store.nodes_path('7')), 'nodes_7.json')
        for bad in ('../x', '3/..', None):
            with self.assertRaises((ValueError, TypeError)):
                node_store.nodes_path(bad)

    def test_fingerprint_hides_host_and_changes_with_it(self):
        other = node_store.port_fingerprint('MESHTASTIC', dict(conn='tcp', host='192.0.2.11', port=10093))
        self.assertNotEqual(FP, other)
        self.assertNotIn('192', FP)
        self.assertNotEqual(FP, node_store.port_fingerprint('MESHCORE', dict(conn='tcp', host='192.0.2.10', port=10093)))


class TestPortKeepsNodes(PortCase):
    def learn(self, port, from_id=PEER_ID):
        self.driver.inject(lib_packet(codec.encode_ax25(frame_bytes(info=b'CQ')), from_id=from_id))
        self.run_rx()
        self.assertEqual(port.node_of_call(PEER), from_id)

    def test_restart_knows_the_node_again(self):
        port = self.connected_port()
        self.learn(port)
        self.assertFalse(os.path.exists(port._nodes_path))           # not per packet
        port.close_device()
        self.assertTrue(os.path.exists(port._nodes_path))
        from ax25.ax25_ports.ax25Port_Meshtastic import MeshtasticPort
        again = MeshtasticPort(PORT_ID, make_handler(), driver=FakeDriver())
        self.addCleanup(again.close_device)
        self.assertEqual(again.node_of_call(PEER), PEER_ID)
        self.assertEqual(again.mesh_status()['nodes'], 1)

    def test_other_device_on_the_same_port_id_does_not_load_it(self):
        port = self.connected_port()
        self.learn(port)
        port.close_device()
        cfg_dir = node_store.DATA_DIR
        setup_port_cfg(parm=('192.0.2.11', 10093))
        node_store.DATA_DIR = cfg_dir
        from ax25.ax25_ports.ax25Port_Meshtastic import MeshtasticPort
        with self.assertLogs('PoPT', level='INFO') as logs:
            other = MeshtasticPort(PORT_ID, make_handler(), driver=FakeDriver())
        self.addCleanup(other.close_device)
        self.assertEqual(other.node_of_call(PEER), '')
        self.assertTrue(any('another device' in line for line in logs.output))

    def test_port_task_saves_throttled_and_only_after_a_change(self):
        port = self.connected_port()
        with mock.patch.object(node_store, 'save_nodes', return_value=True) as save:
            port._task_Port()                                        # interval not over
            port._nodes_next_save = 0.0
            port._task_Port()                                        # over, but nothing learned
            self.assertEqual(save.call_count, 0)
            self.learn(port)
            self.learn(port)
            port._task_Port()                                        # interval started again: waits
            self.assertEqual(save.call_count, 0)
            port._nodes_next_save = 0.0
            port._task_Port()
            port._task_Port()
            self.assertEqual(save.call_count, 1)
            self.assertGreater(port._nodes_next_save, time.monotonic() + node_store.SAVE_INTERVAL_SEC - 5)

    def test_failed_save_tries_again_next_time(self):
        port = self.connected_port()
        self.learn(port)
        with mock.patch.object(node_store, 'save_nodes', side_effect=[False, True]) as save:
            port._nodes_next_save = 0.0
            port._task_Port()
            port.close_device()
        self.assertEqual(save.call_count, 2)


if __name__ == '__main__':
    unittest.main()
