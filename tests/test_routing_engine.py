import unittest

from ax25.ax25_l3.ax25Connection import AX25Conn
from ax25.ax25_netrom.codec import decode_nodes_broadcast, encode_RIF, encode_info
from ax25.ax25_netrom.router import NetRomRouter
from cfg.default_config import getNew_routing_cfg
from core.routing.engine import RoutingEngine
from core.routing.optional_protocols import FlexNetRouter, InternodeRouter, RoseRouter
from core.routing.models import Route, norm_call


class _UserDB:
    def get_all_calls(self):
        return ['TEST01-7']


class _Handler:
    def __init__(self):
        self.userDB = _UserDB()


class RoutingEngineTests(unittest.TestCase):
    def test_best_route(self):
        engine = RoutingEngine(_Handler())
        router = NetRomRouter(engine)
        engine.register_protocol(router)
        engine.routing_table.add_route(Route(
            destination='TEST02',
            next_hop='TEST01',
            port_id=0,
            protocol='netrom',
            quality=200,
        ))
        route = engine.find_route('TEST02')
        self.assertIsNotNone(route)
        self.assertEqual(route.next_hop, 'TEST01')

    def test_ui_frame_updates_table(self):
        engine = RoutingEngine(_Handler())
        router = NetRomRouter(engine)
        engine.register_protocol(router)
        router.start()
        frame_conf = dict(
            pid_hex='0xcf',
            from_call_str='TEST02',
            port_id=1,
            payload=b'\xffNODES TEST02\x9eTEST02\xaeT2\x00\x00\x00TEST01\x9e\xc8',
            netrom_cfg=dict(
                node_call='TEST02',
                node_id='NODES',
                node_nb_list={
                    'TEST02': dict(dest_call='TEST02', dest_id='T2', best_neighbor_call='TEST01', qual=200)
                },
            ),
        )
        handled = engine.handle_ui_frame(frame_conf)
        self.assertTrue(handled)
        route = engine.routing_table.best_route('TEST02', protocol='netrom')
        self.assertIsNotNone(route)


class _ConfiguredRoutingEngine(RoutingEngine):
    def get_config(self):
        return {
            'enabled': True,
            'netrom': {
                'enabled': True,
                'node_call': 'MD1TES',
                'neighbors': [
                    {'call': 'TEST01', 'port_id': 1, 'enabled': True},
                ],
            },
        }


class _RoutingEngineStub:
    def __init__(self, router):
        self.netrom = router


class _HandlerStub:
    def __init__(self, router):
        self._engine = _RoutingEngineStub(router)

    def get_routing_engine(self):
        return self._engine


class NetRomNeighborLinkClassificationTests(unittest.TestCase):
    def _conn(self, marker=False, incoming=False, local_call='MD2SAW'):
        conn = AX25Conn.__new__(AX25Conn)
        conn._netrom_neighbor_link_marker = marker
        conn._incoming_conn = incoming
        conn.to_call_str = 'TEST01'
        conn.my_call_str = local_call
        conn.port_id = 1
        router = NetRomRouter(_ConfiguredRoutingEngine(_Handler()))
        router.enabled = True
        conn._popt_handler = _HandlerStub(router)
        return conn

    def test_manual_outgoing_to_neighbor_is_not_service_link(self):
        conn = self._conn(marker=False, incoming=False, local_call='MD2SAW')
        self.assertFalse(conn._is_netrom_neighbor_link())

    def test_manual_outgoing_from_node_to_neighbor_is_not_service_link(self):
        conn = self._conn(marker=False, incoming=False, local_call='MD1TES')
        self.assertFalse(conn._is_netrom_neighbor_link())

    def test_explicit_marker_is_service_link(self):
        conn = self._conn(marker=True, incoming=False, local_call='MD2SAW')
        self.assertTrue(conn._is_netrom_neighbor_link())

    def test_incoming_to_node_call_is_service_link(self):
        conn = self._conn(marker=False, incoming=True, local_call='MD1TES')
        self.assertTrue(conn._is_netrom_neighbor_link())

    def test_incoming_to_sysop_call_is_not_service_link(self):
        conn = self._conn(marker=False, incoming=True, local_call='MD2SAW')
        self.assertFalse(conn._is_netrom_neighbor_link())


class _PortStub:
    def __init__(self):
        self.frames = []

    def send_UI_frame(self, own_call, dest_call, payload, pid=None):
        self.frames.append((own_call, dest_call, bytes(payload), pid))


class _PortsHandler(_Handler):
    def __init__(self, ports):
        super().__init__()
        self._ports = ports

    def get_all_ports(self):
        return self._ports


class _BroadcastRoutingEngine(RoutingEngine):
    def get_config(self):
        return {
            'enabled': True,
            'netrom': {
                'enabled': True,
                'node_call': 'MD1TES',
                'alias': 'POPTNO',
                'nodes_interval': 3600,
                'ports': {
                    '0': {'enabled': False, 'nodes_interval': 300},
                    '1': {'enabled': True, 'nodes_interval': 30},
                },
            },
        }


class _INPConnectionStub:
    uid = 'inp-test'
    my_call_str = 'MD1TES'

    def __init__(self):
        self.to_call_str = 'TEST01'
        self.port_id = 1
        self.sent = []

    def send_protocol_data(self, data):
        self.sent.append(bytes(data))


class OptionalProtocolSkeletonTests(unittest.TestCase):
    def test_skeleton_names_and_defaults(self):
        engine = RoutingEngine(_Handler())
        for protocol_class in (InternodeRouter, FlexNetRouter, RoseRouter):
            protocol = protocol_class(engine)
            engine.register_protocol(protocol)
            self.assertFalse(protocol.can_handle_ui(dict(pid_hex='0xcf', payload=b'')))
        config = getNew_routing_cfg()
        self.assertFalse(config['internode']['enabled'])
        self.assertFalse(config['flexnet']['enabled'])
        self.assertFalse(config['rose']['enabled'])


class INPRoutingTests(unittest.TestCase):
    def _router(self):
        engine = _ConfiguredRoutingEngine(_Handler())
        router = NetRomRouter(engine)
        engine.register_protocol(router)
        router.start()
        return router

    def test_rif_updates_inp_route(self):
        router = self._router()
        conn = _INPConnectionStub()
        payload = encode_RIF([dict(
            call='TEST02',
            hop_count=2,
            transport_time=30,
            alias='T2',
            ip='192.168.1.169/24',
        )])
        self.assertTrue(router.handle_i(conn, dict(pid_hex='0xcf', payload=payload)))
        route = router.routing_table.best_route('TEST02', protocol='inp')
        self.assertIsNotNone(route)
        self.assertEqual(route.next_hop, 'TEST01')
        self.assertEqual(route.rtt, 300)

    def test_nodes_broadcast_honors_port_selection(self):
        ports = {0: _PortStub(), 1: _PortStub()}
        engine = _BroadcastRoutingEngine(_PortsHandler(ports))
        router = NetRomRouter(engine)
        engine.register_protocol(router)
        router._broadcast_nodes(0.0)
        self.assertEqual(ports[0].frames, [])
        self.assertEqual(len(ports[1].frames), 1)
        own_call, dest_call, payload, pid = ports[1].frames[0]
        self.assertEqual(own_call, 'MD1TES')
        self.assertEqual(dest_call, 'NODES')
        self.assertEqual(pid, 0xCF)
        self.assertEqual(payload[0], 0xFF)

    def test_l3rtt_reflected_and_marks_inp_neighbor(self):
        router = self._router()
        conn = _INPConnectionStub()
        payload = encode_info('TEST02', 'L3RTT', 2, 0, 0, 0, 0, b'ping $N')
        self.assertTrue(router.handle_i(conn, dict(pid_hex='0xcf', payload=payload)))
        self.assertEqual(conn.sent[0], payload)
        self.assertTrue(any(b'$N' in p and b'L3RTT:' in p for p in conn.sent[1:]))
        neighbor = router.routing_table.get_neighbor('TEST01', 1, 'inp')
        self.assertIsNotNone(neighbor)


class _LocalBroadcastRoutingEngine(RoutingEngine):
    def get_config(self):
        return {
            'enabled': True,
            'netrom': {
                'enabled': True,
                'node_call': 'MD1TES',
                'alias': 'POPTNO',
                'default_quality': 255,
                'local_stations': [
                    {'call': 'MD2TES', 'alias': 'T2', 'quality': 200},
                ],
                'local_station_hidden': ['MD2BOX'],
                'neighbors': [
                    {'call': 'TEST01', 'port_id': 1, 'enabled': True, 'quality': 200},
                ],
                'ports': {'1': {'enabled': True}},
            },
        }


class LocalStationBroadcastTests(unittest.TestCase):
    def test_hidden_local_station_is_not_broadcast(self):
        ports = {1: _PortStub()}
        engine = _LocalBroadcastRoutingEngine(_PortsHandler(ports))
        router = NetRomRouter(engine)
        engine.register_protocol(router)
        entries = router._local_station_entries()
        by_call = {norm_call(entry['call']): entry for entry in entries}
        self.assertIn('MD2TES', by_call)
        self.assertFalse(by_call['MD2TES']['hidden'])
        self.assertIn('MD2BOX', by_call)
        self.assertTrue(by_call['MD2BOX']['hidden'])

    def test_local_station_and_neighbor_are_advertised(self):
        ports = {1: _PortStub()}
        engine = _LocalBroadcastRoutingEngine(_PortsHandler(ports))
        router = NetRomRouter(engine)
        engine.register_protocol(router)
        router._broadcast_nodes(0.0, ports=[1])
        self.assertEqual(len(ports[1].frames), 1)
        own_call, dest_call, payload, pid = ports[1].frames[0]
        self.assertEqual(own_call, 'MD1TES')
        self.assertEqual(dest_call, 'NODES')
        self.assertEqual(pid, 0xCF)
        decoded = decode_nodes_broadcast(payload, own_call)
        nodes = decoded['node_nb_list']
        self.assertIn('MD1TES', nodes)
        self.assertIn('MD2TES', nodes)
        self.assertIn('TEST01', nodes)
        self.assertNotIn('MD2BOX', nodes)
        self.assertEqual(nodes['TEST01']['best_neighbor_call'], 'TEST01')
        self.assertEqual(nodes['MD2TES']['best_neighbor_call'], 'MD1TES')


if __name__ == '__main__':
    unittest.main()
