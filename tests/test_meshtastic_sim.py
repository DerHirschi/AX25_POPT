"""DEV-Meshtastic M4: two MESHTASTIC ports over the mesh simulator (delay, loss, duplicates, duty cycle)."""
import unittest

from ax25.ax25_ports.mesh import codec
from meshtastic_fake import wait_for
from meshtastic_sim import MeshSim, airtime
from test_meshtastic_port import setup_port_cfg, make_handler, OWN

ID_A, ID_B, ID_PHONE = '!0000a001', '!0000b002', '!0000c003'


class SimCase(unittest.TestCase):
    def build(self, **sim_kw):
        from ax25.ax25_ports.ax25Port_Meshtastic import MeshtasticPort
        self.sim = MeshSim(**sim_kw)
        self.ports, self.handlers = {}, {}
        for port_id, node_id in ((8, ID_A), (9, ID_B)):
            node = self.sim.add_node(node_id)
            setup_port_cfg(port_id=port_id)
            handler = make_handler()
            port = MeshtasticPort(port_id, handler, driver=node.driver)
            port.link._tx_gap = 0.0    # virtual clock of the simulator; floor tested in test_meshtastic_port
            self.addCleanup(port.close_device)
            self.ports[node_id], self.handlers[node_id] = port, handler
        for port in self.ports.values():
            self.assertTrue(wait_for(lambda p=port: p.link.is_connected))

    def beacon(self, node_id, text: bytes):
        port = self.ports[node_id]
        before = len(self.sim.nodes[node_id].driver.sent)
        port.send_UI_frame(OWN, 'BEACON', text)
        port._tx_handler()
        self.assertTrue(wait_for(lambda: len(self.sim.nodes[node_id].driver.sent) == before + 1))

    def received_texts(self, node_id):
        port, handler = self.ports[node_id], self.handlers[node_id]
        while True:
            buf = port._rx()
            if buf is None:
                break
            port._process_rx_buf(buf)
        return [call.kwargs['ax25frame_conf']['payload'] for call in handler.update_monitor.call_args_list
                if not call.kwargs['ax25frame_conf']['tx']]


class TestMeshSim(SimCase):
    def test_delivery_after_delay(self):
        self.build(seed=1, delay=(2.0, 20.0))
        self.beacon(ID_A, b'beacon 1')
        self.sim.advance(1.0)
        self.assertEqual(self.received_texts(ID_B), [])
        self.sim.advance(30.0)
        self.assertEqual(self.received_texts(ID_B), [b'beacon 1'])
        self.assertEqual(self.ports[ID_B].node_of_call(OWN), ID_A)

    def test_loss(self):
        self.build(seed=7, delay=(0.1, 0.2), loss=0.3)
        for i in range(30):
            self.beacon(ID_A, b'b%02d' % i)
            self.sim.advance(5.0)               # firmware queue drains
        self.assertEqual(self.sim.stats['refused_queue'], 0)
        got = self.received_texts(ID_B)
        self.assertEqual(len(got), 30 - self.sim.stats['lost'])
        self.assertTrue(0 < self.sim.stats['lost'] < 30)

    def test_reordering_and_duplicates_do_not_break_rx(self):
        self.build(seed=3, delay=(1.0, 30.0), duplicate=0.5)
        texts = [b'm%d' % i for i in range(10)]
        for text in texts:
            self.beacon(ID_A, text)
        self.sim.advance(600.0)
        got = self.received_texts(ID_B)
        self.assertEqual(sorted(set(got)), sorted(texts))
        self.assertEqual(len(got), 10 + self.sim.stats['duplicated'])

    def test_duty_cycle_budget(self):
        t_air = airtime(codec.HEADER_LEN + 17)     # UI frame without digis, 1 byte info
        # budget of 3.5 packets in the window
        self.build(seed=1, delay=(0.1, 0.2), duty_cycle=(3.5 * t_air) / 100.0, duty_window=100.0)
        for i in range(6):
            self.beacon(ID_A, b'%d' % i)
        self.assertEqual((self.sim.stats['sent'], self.sim.nodes[ID_A].refused_duty), (3, 3))
        self.sim.advance(50.0)
        self.assertEqual(len(self.received_texts(ID_B)), self.sim.stats['sent'])

    def test_firmware_queue_limit(self):
        self.build(seed=1, delay=(0.1, 0.2), queue_max=2)
        for i in range(5):
            self.beacon(ID_A, b'%d' % i)
        self.assertEqual(self.sim.nodes[ID_A].refused_queue, 3)

    def test_phone_chat_and_foreign_data_stay_out_of_ax25(self):
        self.build(seed=1, delay=(0.1, 0.2))
        self.sim.inject_from(ID_PHONE, 'Hallo aus der App'.encode(), portnum=1)
        self.sim.inject_from(ID_PHONE, b'\xfe\x01binary of another app', portnum=256)
        self.sim.advance(10.0)
        self.assertEqual(self.received_texts(ID_A), [])
        status = self.ports[ID_A].mesh_status()
        self.assertEqual((status['rx_text'], status['rx_foreign']), (1, 1))

    def test_both_directions(self):
        self.build(seed=2, delay=(0.5, 1.0))
        self.beacon(ID_A, b'from A')
        self.beacon(ID_B, b'from B')
        self.sim.advance(5.0)
        self.assertEqual(self.received_texts(ID_B), [b'from A'])
        self.assertEqual(self.received_texts(ID_A), [b'from B'])


if __name__ == '__main__':
    unittest.main()
