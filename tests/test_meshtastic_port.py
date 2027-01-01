"""DEV-Meshtastic M3: port type MESHTASTIC (UI only) with a fake driver – no library, nothing on air."""
import atexit
import shutil
import sys
import tempfile
import unittest
from unittest import mock
from unittest.mock import MagicMock

from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_ports.mesh import codec, node_store
from ax25.ax25_ports.mesh.config import FIXED_PORT_PARAMS, PORTNUM_PRIVATE, PORTNUM_TEXT
from cfg.default_config import getNew_port_cfg
from cfg.popt_config import POPT_CFG
from meshtastic_fake import FakeDriver, lib_packet, wait_for, MY_ID, PEER_ID

PORT_ID = 9
OWN = 'MD1MSH'
PEER = 'MD2ABC'


_NODE_DIRS = tempfile.mkdtemp(prefix='popt_mesh_nodes_')
atexit.register(shutil.rmtree, _NODE_DIRS, True)


def setup_port_cfg(port_id=PORT_ID, mesh=None, parm=('192.0.2.10', 10093)):
    node_store.DATA_DIR = tempfile.mkdtemp(dir=_NODE_DIRS)    # no node table of an earlier test, nothing in data/
    cfg = getNew_port_cfg()
    cfg.update(parm_PortNr=port_id, parm_PortName='MESH', parm_PortTyp='MESHTASTIC', parm_PortParm=parm,
               parm_StationCalls=[OWN], parm_meshtastic=dict(mesh or {}, tx_gap=0.0, reconnect_min=1.0))
    POPT_CFG.set_port_CFG_fm_id(port_id, cfg)


def make_handler():
    handler = MagicMock()
    handler.is_running = True
    handler.port_manager.rx_echo_on = False
    handler.get_routing_engine = lambda: None
    handler.get_MH.get_AXIP_fm_DB_MH.return_value = ('', 0)
    return handler


def frame_bytes(flag='UI', info=b'hello', frm=PEER, to='CQ', pid=0xF0, digis=()) -> bytes:
    frame = AX25Frame(dict(from_call_str=frm, to_call_str=to, via_calls=list(digis)))
    getattr(frame.ctl_byte, f'{flag}cByte')()
    if flag in ('UI', 'I'):
        frame.pid_byte.pac_types[pid]()
        frame.payload = info
    frame.ctl_byte.cmd = True
    frame.encode_ax25frame()
    return bytes(frame.data_bytes)


def tx_frame(flag='UI', info=b'hello', pid=0xF0):
    frame = AX25Frame()
    frame.decode_ax25frame(frame_bytes(flag, info, frm=OWN, to='BEACON', pid=pid))
    return frame


class PortCase(unittest.TestCase):
    def make_port(self, mesh=None, driver=None, parm=('192.0.2.10', 10093)):
        from ax25.ax25_ports.ax25Port_Meshtastic import MeshtasticPort
        setup_port_cfg(mesh=mesh, parm=parm)
        self.handler = make_handler()
        self.driver = driver if driver is not None else FakeDriver()
        self.port = MeshtasticPort(PORT_ID, self.handler, driver=self.driver)
        if self.port.link is not None:
            self.port.link._tx_gap = 0.0       # test speed; the 1 s floor is tested in test_tx_gap_floor
        self.addCleanup(self.port.close_device)
        return self.port

    def connected_port(self, mesh=None):
        port = self.make_port(mesh)
        self.assertTrue(wait_for(lambda: port.link.is_connected))
        return port

    def run_rx(self, max_calls=10):
        bufs = []
        for _ in range(max_calls):
            buf = self.port._rx()
            if buf is None:
                break
            bufs.append(buf)
            self.port._process_rx_buf(buf)
        return bufs


class TestMeshtasticPortSetup(PortCase):
    def test_registered_without_library_import(self):
        from ax25.ax25_ports import AX25DeviceTAB
        from ax25.ax25_ports.ax25Port_Meshtastic import MeshtasticPort
        self.assertIs(AX25DeviceTAB['MESHTASTIC'], MeshtasticPort)
        self.assertNotIn('meshtastic', sys.modules)
        self.assertNotIn('pubsub', sys.modules)

    def test_fixed_params_and_running(self):
        port = self.make_port()
        cfg = POPT_CFG.get_port_CFG_fm_id(PORT_ID)
        for key, value in FIXED_PORT_PARAMS.items():
            self.assertEqual(cfg[key], value)
        self.assertTrue(port.device_is_running)
        self.assertTrue(port.is_mesh_port)
        self.assertFalse(port.is_virtual_port)
        self.assertTrue(wait_for(lambda: port.mesh_status()['state'] == 'connected'))
        self.assertEqual(port.mesh_status()['backend'], 'Meshtastic')
        self.assertEqual(self.driver.current.target, dict(conn='tcp', host='192.0.2.10', port=10093))

    def test_serial_target(self):
        self.make_port(mesh=dict(conn='serial'), parm=('/dev/ttyFAKE0', 0))
        self.assertTrue(wait_for(lambda: self.driver.opened))
        self.assertEqual(self.driver.current.target, dict(conn='serial', device='/dev/ttyFAKE0'))

    def test_missing_library_one_clear_error(self):
        from ax25.ax25_ports.ax25Port_Meshtastic import MeshtasticPort
        setup_port_cfg()
        with mock.patch('ax25.ax25_ports.ax25Port_Meshtastic.library_available',
                        return_value=(False, "python package 'meshtastic' not installed")):
            with self.assertLogs('PoPT', level='ERROR') as logs:
                port = MeshtasticPort(PORT_ID, make_handler())
        self.assertFalse(port.device_is_running)
        self.assertIsNone(port.link)
        self.assertEqual(len(logs.records), 1)
        self.assertIn("'meshtastic' not installed", logs.output[0])
        self.assertIn('-m pip install "meshtastic>=2.3"', logs.output[0])
        self.assertIn('doc/anleitungen/meshtastic_install.txt', logs.output[0])

    def test_no_target(self):
        with self.assertLogs('PoPT', level='ERROR') as logs:
            port = self.make_port(parm=('', 0))
        self.assertFalse(port.device_is_running)
        self.assertIn('no device configured', logs.output[0])

    def test_tx_gap_floor(self):
        """ R18 S3: tx_gap 0 is raised to the floor, with one warning; the budget is set. """
        with self.assertLogs('PoPT', level='WARNING') as logs:
            from ax25.ax25_ports.ax25Port_Meshtastic import MeshtasticPort
            setup_port_cfg()
            port = MeshtasticPort(PORT_ID, make_handler(), driver=FakeDriver())
        self.addCleanup(port.close_device)
        self.assertEqual(port.mesh_cfg['tx_gap'], 1.0)
        self.assertEqual(port.link._tx_gap, 1.0)
        self.assertEqual(port.link._budget, 120)
        self.assertTrue(any('below the minimum' in line for line in logs.output))

    def test_close_device_stops_link(self):
        port = self.connected_port()
        port.close_device()
        self.assertEqual(port.link.state, 'stopped')
        self.assertTrue(self.driver.current.closed)
        self.assertFalse(port.device_is_running)


class TestMeshtasticPortTx(PortCase):
    def test_beacon_as_broadcast(self):
        port = self.connected_port(dict(channel_index=2, hop_limit=4))
        self.assertTrue(port.send_UI_frame(OWN, 'BEACON', b'PoPT mesh beacon'))
        port._tx_handler()
        self.assertTrue(wait_for(lambda: self.driver.sent))
        _iface, payload, portnum, dest, channel, hops, ack, _t = self.driver.sent[0]
        self.assertEqual((portnum, dest, channel, hops, ack), (PORTNUM_PRIVATE, '^all', 2, 4, False))
        kind, ptype, raw = codec.classify(payload)
        self.assertEqual((kind, ptype), (codec.KIND_POPT, codec.TYPE_AX25))
        frame = AX25Frame()
        frame.decode_ax25frame(raw)
        self.assertEqual((frame.from_call.call_str, frame.to_call.call_str, frame.payload),
                         (OWN, 'BEACON', b'PoPT mesh beacon'))
        self.assertTrue(self.handler.update_monitor.called)
        self.assertEqual(port.mesh_status()['tx_ax25'], 1)

    def test_text_portnum_option(self):
        port = self.connected_port(dict(ax25_portnum='text'))
        port.tx(tx_frame())
        self.assertTrue(wait_for(lambda: self.driver.sent))
        self.assertEqual(self.driver.sent[0][2], PORTNUM_TEXT)
        self.assertEqual(codec.classify(self.driver.sent[0][1])[0], codec.KIND_POPT)

    def test_connected_frames_refused_and_not_monitored(self):
        port = self.connected_port()
        for flag in ('SABM', 'DISC', 'RR'):
            port.tx(tx_frame(flag))
        port.tx(tx_frame('I'))
        self.assertEqual(port.mesh_status()['tx_refused_conn'], 4)
        self.assertFalse(self.handler.update_monitor.called)
        self.assertEqual(self.driver.sent, [])

    def test_nodes_and_ip_refused(self):
        port = self.connected_port()
        for pid in (0xCF, 0xCC):
            port.tx(tx_frame(pid=pid))
        self.assertEqual(port.mesh_status()['tx_blocked_pid'], 2)
        self.assertEqual(self.driver.sent, [])

    def test_digipeated_and_flexnet_refused(self):
        """ R18 S6/N5: frames with H bit set (APRS digi) and FlexNet never go into the mesh. """
        port = self.connected_port()
        frame = AX25Frame()
        frame.decode_ax25frame(frame_bytes(frm=OWN, to='APRS', digis=['MD9DIG']))
        frame.via_calls[0].c_bit = True
        port.tx(frame)
        port.tx(tx_frame(pid=0xCE))
        status = port.mesh_status()
        self.assertEqual((status['tx_refused_digi'], status['tx_blocked_pid']), (1, 1))
        self.assertEqual(self.driver.sent, [])

    def test_too_long_refused(self):
        port = self.connected_port()
        port.tx(tx_frame(info=b'x' * (codec.max_info_len(0) + 1)))
        self.assertEqual(port.mesh_status()['tx_too_long'], 1)
        port.tx(tx_frame(info=b'x' * codec.max_info_len(0)))
        self.assertTrue(wait_for(lambda: len(self.driver.sent) == 1))

    def test_not_connected_dropped_not_raised(self):
        port = self.make_port(driver=FakeDriver(fail_times=100))
        port.tx(tx_frame())             # never raises AX25DeviceFAIL for one packet
        self.assertEqual(port.mesh_status()['tx_dropped'], 1)
        self.assertTrue(port.device_is_running)

    def test_outgoing_connection_refused(self):
        port = self.connected_port()
        self.assertFalse(port._new_connection(MagicMock()))


class TestMeshtasticPortRx(PortCase):
    def test_ui_frame_to_monitor_mh_and_node_table(self):
        port = self.connected_port()
        self.driver.inject(lib_packet(codec.encode_ax25(frame_bytes(info=b'CQ via mesh')), hop_start=3, hop_limit=1))
        bufs = self.run_rx()
        self.assertEqual(len(bufs), 1)
        self.assertTrue(self.handler.update_monitor.called)
        conf = self.handler.update_monitor.call_args.kwargs['ax25frame_conf']
        self.assertEqual((conf['from_call_str'], conf['tx']), (PEER, False))
        self.assertTrue(self.handler.get_MH.mh_input.called)
        self.assertEqual(port.node_of_call(PEER), PEER_ID)
        self.assertEqual(port.mesh_nodes()[0]['hops'], 2)

    def test_phone_chat_is_not_ax25(self):
        port = self.connected_port()
        self.driver.inject(lib_packet('Hallo zusammen'.encode(), portnum='TEXT_MESSAGE_APP'))
        self.assertEqual(self.run_rx(), [])
        self.assertEqual(port.mesh_status()['rx_text'], 1)
        self.assertFalse(self.handler.update_monitor.called)

    def test_foreign_binary_and_unknown_version(self):
        port = self.connected_port()
        self.driver.inject(lib_packet(b'\xff\x00\x01foreign app'))
        self.driver.inject(lib_packet(bytes((codec.MAGIC, 0x21)) + frame_bytes()))
        self.assertEqual(self.run_rx(), [])
        status = port.mesh_status()
        self.assertEqual((status['rx_foreign'], status['rx_unknown']), (1, 1))

    def test_channel_filter_and_direct_message(self):
        port = self.connected_port(dict(channel_index=1))
        payload = codec.encode_ax25(frame_bytes())
        self.driver.inject(lib_packet(payload, channel=0))
        self.assertEqual(self.run_rx(), [])
        self.assertEqual(port.mesh_status()['rx_other_channel'], 1)
        self.driver.inject(lib_packet(payload, channel=1))
        self.driver.inject(lib_packet(payload, channel=0, to_id=MY_ID))
        self.driver.inject(lib_packet(payload, channel=1, to_id='!0000c003'))      # DM to someone else
        self.assertEqual(len(self.run_rx()), 2)

    def test_incoming_connect_ignored_nothing_sent(self):
        port = self.connected_port()
        port.set_block_incoming_conn(0)
        self.driver.inject(lib_packet(codec.encode_ax25(frame_bytes('SABM', to=OWN))))
        self.run_rx()
        port._tx_handler()
        self.assertEqual(port.connections, {})
        self.assertEqual(self.driver.sent, [])

    def test_nodes_broadcast_not_routed(self):
        port = self.connected_port()
        engine = MagicMock()
        self.handler.get_routing_engine = lambda: engine
        self.driver.inject(lib_packet(codec.encode_ax25(frame_bytes(pid=0xCF, info=b'\xffMD1NOD', to='NODES'))))
        self.run_rx()
        self.assertFalse(engine.on_ui_frame.called)

    def test_digi_never(self):
        port = self.connected_port()
        self.driver.inject(lib_packet(codec.encode_ax25(frame_bytes(digis=[OWN]))))
        self.run_rx()
        port._tx_handler()
        self.assertEqual(self.driver.sent, [])


class TestSourceCall(unittest.TestCase):
    def test_source_call(self):
        from ax25.ax25_ports.ax25Port_Mesh import ax25_source_call
        self.assertEqual(ax25_source_call(frame_bytes(frm='MD3XY-7')), 'MD3XY-7')
        self.assertEqual(ax25_source_call(frame_bytes(frm='MD3XY')), 'MD3XY')
        self.assertEqual(ax25_source_call(b'\x00' * 5), '')


if __name__ == '__main__':
    unittest.main()
