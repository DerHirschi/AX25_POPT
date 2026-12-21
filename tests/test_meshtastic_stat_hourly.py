"""Mesh port feeds mesh_hourly; the statistics provider meshtastic reads port, series and node table (fake driver)."""
import time
from test_meshtastic_port import PortCase, frame_bytes, lib_packet, codec, PORT_ID, wait_for
from core.statistics.mesh_provider import MeshStatProvider
from core.statistics.types import Query


class TestMeshHourly(PortCase):
    def test_provider_reads_real_port(self):
        port = self.connected_port()
        self.driver.inject(lib_packet(codec.encode_ax25(frame_bytes(info=b'CQ via mesh')), hop_start=3, hop_limit=1))
        self.driver.inject(lib_packet('Hallo zusammen'.encode(), portnum='TEXT_MESSAGE_APP'))
        for _ in range(20):
            self.run_rx()
            if port.mesh_status()['rx_text'] and port.mesh_status()['rx_ax25']:
                break
            time.sleep(0.05)
        prov = MeshStatProvider(get_ports=lambda: {PORT_ID: port})
        now = time.time()
        rows = prov.table('ports', now - 60, now).rows
        self.assertEqual(rows[0][4:6], [1, 1])
        res = prov.series(Query(['rx_text', 'rx_ax25', 'nodes'], now - 3600, now + 1, resolution='hour'))
        vals = {s.metric_id: [v for v in s.values if v] for s in res.series}
        self.assertEqual(vals['rx_text'], [1.0])
        self.assertEqual(vals['nodes'], [1.0])
        self.assertEqual(prov.table('nodes', now - 60, time.time()).rows[0][0], 'MD2ABC')


class TestMeshHourlyUnknownSender(PortCase):
    def test_datagram_without_sender_is_no_node(self):
        from ax25.ax25_ports.mesh.config import UNKNOWN_NODE
        port = self.connected_port()
        self.driver.inject(lib_packet(codec.encode_ax25(frame_bytes(info=b"CQ")), from_id=UNKNOWN_NODE))
        self.assertTrue(wait_for(lambda: self.run_rx() or port.mesh_status()['rx_ax25'] == 1))
        now = time.time()
        res = MeshStatProvider(get_ports=lambda: {PORT_ID: port}).series(
            Query(['rx_ax25', 'nodes'], now - 3600, now + 1, resolution='hour'))
        vals = {s.metric_id: [v for v in s.values if v] for s in res.series}
        self.assertEqual(vals['rx_ax25'], [1.0])
        self.assertEqual(vals['nodes'], [])
