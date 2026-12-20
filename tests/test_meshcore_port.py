"""DEV-Meshtastic MC: port type MESHCORE (UI only) with the real driver on a fake companion device."""
import sys
import unittest
from unittest.mock import MagicMock

from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_ports.mesh import codec, meshcore_proto as mp
from ax25.ax25_ports.mesh.config import MESHCORE_FIXED_PORT_PARAMS, MESHCORE_MAX_PAYLOAD
from ax25.ax25_ports.mesh.meshcore_driver import MeshCoreDriver, UNKNOWN_NODE, node_of_name
from ax25.ax25_ports.mesh.text_bridge import MeshChatLog
from cfg.popt_config import POPT_CFG
from meshcore_fake import FakeMeshCore
from meshtastic_fake import wait_for
from test_meshtastic_port import OWN, PEER, PORT_ID, frame_bytes, make_handler, setup_port_cfg


def setup_meshcore_cfg(mesh=None, parm=('192.0.2.10', 0)):
    setup_port_cfg(parm=parm)
    cfg = dict(POPT_CFG.get_port_CFG_fm_id(PORT_ID))
    cfg.update(parm_PortTyp='MESHCORE', parm_meshcore=dict(mesh or {}, tx_gap=0.0, reconnect_min=1.0))
    cfg.pop('parm_meshtastic', None)
    POPT_CFG.set_port_CFG_fm_id(PORT_ID, cfg)


class MeshCorePortCase(unittest.TestCase):
    def make_port(self, mesh=None, parm=('192.0.2.10', 0)):
        from ax25.ax25_ports.ax25Port_MeshCore import MeshCorePort
        setup_meshcore_cfg(mesh, parm)
        self.fakes, self.targets = [], []

        def factory(target, timeout):
            self.targets.append(target)
            self.fakes.append(FakeMeshCore())
            return self.fakes[-1].transport()
        self.handler = make_handler()
        self.driver = MeshCoreDriver(transport_factory=factory, command_timeout=1.0, sync_poll=0.2)
        self.port = MeshCorePort(PORT_ID, self.handler, driver=self.driver)
        if self.port.link is not None:
            self.port.link._tx_gap = 0.0       # test speed; the 1 s floor is tested in test_tx_gap_floor
        self.addCleanup(self.port.close_device)
        return self.port

    def connected_port(self, mesh=None):
        port = self.make_port(mesh)
        self.assertTrue(wait_for(lambda: port.link.is_connected))
        return port

    @property
    def fake(self):
        return self.fakes[-1]

    def run_rx(self, max_calls=10, wait=True):
        if wait:
            wait_for(lambda: self.port.link.status()['rx_queued'] > 0, timeout=2.0)
        bufs = []
        for _ in range(max_calls):
            buf = self.port._rx()
            if buf is None:
                break
            bufs.append(buf)
            self.port._process_rx_buf(buf)
        return bufs


class TestMeshCorePort(MeshCorePortCase):
    def test_registered_and_running(self):
        from ax25.ax25_ports import AX25DeviceTAB
        from ax25.ax25_ports.ax25Port_MeshCore import MeshCorePort
        self.assertIs(AX25DeviceTAB['MESHCORE'], MeshCorePort)
        port = self.connected_port()
        self.assertNotIn('meshtastic', sys.modules)
        self.assertTrue(port.device_is_running)
        self.assertEqual(self.targets[0], dict(conn='tcp', host='192.0.2.10', port=5000))
        status = port.mesh_status()
        self.assertEqual((status['backend'], status['my_id']), ('MeshCore', node_of_name('MD1ABC node')))
        cfg = POPT_CFG.get_port_CFG_fm_id(PORT_ID)
        for key, value in MESHCORE_FIXED_PORT_PARAMS.items():
            self.assertEqual(cfg[key], value)
        self.assertEqual(cfg['parm_PacLen'], 146)

    def test_serial_target(self):
        self.make_port(mesh=dict(conn='serial'), parm=('/dev/ttyFAKE0', 0))
        self.assertTrue(wait_for(lambda: self.targets))
        self.assertEqual(self.targets[0], dict(conn='serial', device='/dev/ttyFAKE0'))

    def test_converse_bridge_forced_off(self):
        port = self.make_port(mesh=dict(bridge_converse=True, ax25_portnum='text'))
        self.assertFalse(port.mesh_cfg['bridge_converse'])
        self.assertEqual(port.mesh_cfg['ax25_portnum'], 'private')
        self.assertIsNone(port.bridge)

    def test_beacon_as_channel_datagram(self):
        port = self.connected_port(dict(channel_index=2))
        self.assertTrue(port.send_UI_frame(OWN, 'BEACON', b'PoPT MeshCore beacon'))
        port._tx_handler()
        self.assertTrue(wait_for(lambda: self.fake.sent))
        kind, channel, data_type, data = self.fake.sent[0]
        self.assertEqual((kind, channel, data_type, data[0]), ('data', 2, mp.DATA_TYPE_POPT, 1))
        self.assertEqual(codec.classify(data[1:])[:2], (codec.KIND_POPT, codec.TYPE_AX25))
        frame = AX25Frame()
        frame.decode_ax25frame(codec.classify(data[1:])[2])
        self.assertEqual(frame.from_call.call_str, OWN)

    def test_paclen_fits_one_packet(self):
        """ R18 S4 / N4: a UI frame with PacLen info bytes fits one MeshCore datagram, one more does not. """
        self.assertEqual(MESHCORE_MAX_PAYLOAD, mp.MAX_CHANNEL_DATA - 1)
        port = self.connected_port()
        paclen = MESHCORE_FIXED_PORT_PARAMS['parm_PacLen']
        self.assertTrue(port.send_UI_frame(OWN, 'BEACON', b'x' * paclen))
        port._tx_handler()
        self.assertTrue(wait_for(lambda: self.fake.sent))
        self.assertEqual(len(self.fake.sent[0][3]), mp.MAX_CHANNEL_DATA)
        with self.assertLogs('PoPT', level='WARNING'):
            self.assertTrue(port.send_UI_frame(OWN, 'BEACON', b'x' * (paclen + 1)))
            port._tx_handler()
        self.assertEqual(port.mesh_status()['tx_too_long'], 1)

    def test_too_long_refused(self):
        port = self.connected_port()
        self.assertTrue(port.send_UI_frame(OWN, 'BEACON', b'x' * 200))
        port._tx_handler()
        self.assertEqual(port.mesh_status()['tx_too_long'], 1)
        self.assertEqual(self.fake.sent, [])

    def test_rx_ui_frame_and_channel_filter(self):
        port = self.connected_port(dict(channel_index=1))
        self.fake.channel_data(codec.encode_ax25(frame_bytes(info=b'CQ via MeshCore')), channel=1)
        bufs = self.run_rx()
        self.assertEqual(len(bufs), 1)
        conf = self.handler.update_monitor.call_args.kwargs['ax25frame_conf']
        self.assertEqual((conf['from_call_str'], conf['tx']), (PEER, False))
        self.assertEqual(port.node_of_call(PEER), '')      # no sender id: not learned (R18 S1)
        self.assertEqual(port.call_of_node(UNKNOWN_NODE), '')
        self.fake.channel_data(codec.encode_ax25(frame_bytes()), channel=0)
        self.assertTrue(wait_for(lambda: port.link.status()['rx'] == 2))
        self.assertEqual(self.run_rx(wait=False), [])
        self.assertEqual(port.mesh_status()['rx_other_channel'], 1)

    def test_text_bridge_console(self):
        log = MeshChatLog()
        with unittest.mock.patch('ax25.ax25_ports.mesh.text_bridge.get_chat_log', return_value=log):
            port = self.connected_port(dict(bridge_console=True))
        self.fake.channel_text('MD2XYZ', 'Hallo aus MeshCore')
        self.assertEqual(self.run_rx(), [])
        self.assertTrue(wait_for(lambda: port.mesh_status()['rx_text'] == 1))
        self.assertEqual(port.mesh_status()['rx_text'], 1)
        self.assertTrue(port.mesh_send_text('a' * 300))
        self.assertTrue(wait_for(lambda: len(self.fake.sent) == 3))
        chunks = [text for _kind, _chan, text in self.fake.sent]
        self.assertTrue(all(len(c.encode()) <= mp.MAX_CHANNEL_TEXT - mp.MAX_NAME - 2 for c in chunks))
        self.assertEqual(''.join(chunks), 'a' * 300)

    def test_anonymous_text_gets_no_callsign(self):
        """ R18 S1: channel text without 'Name: ' must not inherit the call of the last datagram sender. """
        log = MeshChatLog()
        with unittest.mock.patch('ax25.ax25_ports.mesh.text_bridge.get_chat_log', return_value=log):
            port = self.connected_port(dict(bridge_console=True, bridge_nodes={node_of_name(PEER): PEER}))
        self.handler.userDB.get_entry.side_effect = lambda call, add_new=False: object() if call == PEER else None
        self.fake.channel_data(codec.encode_ax25(frame_bytes(info=b'CQ')))
        self.assertEqual(len(self.run_rx()), 1)
        self.fake.channel_text('x', 'y', notify=False)
        self.fake.offline[-1] = self.fake.offline[-1][:11] + b'anonymous text'
        self.fake.channel_text(PEER, 'named text')
        self.assertTrue(wait_for(lambda: port.link.status()['rx'] == 3))
        self.run_rx(wait=False)
        self.assertEqual(port.bridge.resolve_call(UNKNOWN_NODE), '')
        self.assertEqual(port.bridge.stats['rx_refused'], 1)
        self.assertEqual([(e['call'], e['text']) for e in log.lines()], [(PEER, 'named text')])

    def test_reconnect_after_loss(self):
        port = self.connected_port()
        self.fake.drop_connection()
        self.assertTrue(wait_for(lambda: len(self.fakes) == 2 and port.link.is_connected, timeout=5.0))

    def test_incoming_connect_ignored(self):
        port = self.connected_port()
        self.fake.channel_data(codec.encode_ax25(frame_bytes(flag='SABM', to=OWN)))
        self.run_rx()
        self.assertEqual(self.fake.sent, [])
        self.assertFalse(port._new_connection(MagicMock()))


if __name__ == '__main__':
    unittest.main()
