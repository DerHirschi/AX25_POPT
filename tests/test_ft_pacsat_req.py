"""
PACSAT stage 2, developer tests (doc/protokolle/PACSAT_BROADCAST.md 3.5): the parts the Testwache contract does not
reach - the link to the real ports (fail-closed), the configuration in ft_cfg, the pair building.
The protocol rules themselves are tested by tests/test_proto_pacsat_req.py (DEV-Testwache).
"""
import os
import random
import tempfile
import unittest

from ax25.ax25_ft.pacsat import pb_frame, pb_req
from ax25.ax25_ft.pacsat.pb_link import PortLink
from ax25.ax25_ft.pacsat.pb_rx import PacsatReceiver, effective_cfg
from cfg.ft_cfg import getNew_ft_cfg, normalize_ft_cfg


class _Conn:
    def __init__(self, waiting=False):
        self.tx_buf_2send = ['I'] if waiting else []
        self.tx_buf_rawData = b''


class _Port:
    def __init__(self, raw=True, quiet=10.0, cfg=None):
        if raw:
            self.UI_RAW_PID = True
        self._quiet = quiet
        self._port_cfg = dict(parm_PacLen=200, parm_baud=1200, parm_MaxFrame=3, **(cfg or {}))
        self.connections = {}
        self.sent = []

    def quiet_for(self):
        if isinstance(self._quiet, Exception):
            raise self._quiet
        return self._quiet

    def send_UI_frame(self, **kw):
        self.sent.append(kw)
        return True


class _PM:
    def __init__(self, ports):
        self.ax25_ports = ports


class _Handler:
    def __init__(self, ports):
        self.port_manager = _PM(ports)


class PortLinkTest(unittest.TestCase):
    def link(self, port):
        self.handler = _Handler({0: port})
        link = PortLink(self.handler)
        link.own_call = lambda port_id: 'MD1XYZ'
        return link

    def test_send_raw_pid(self):
        port = _Port()
        self.assertTrue(self.link(port).send('MD2ABC', 0xBB, b'\x12', '0'))
        self.assertEqual(port.sent, [dict(own_call='MD1XYZ', add_str='MD2ABC', text=b'\x12', pid=0xBB,
                                          cmd_poll=(True, False))])

    def test_raw_pid_by_connected_waiting(self):
        port = _Port(raw=False)
        port.connected_waiting = lambda: False      # B-0566: both came in one commit of DEV-AX25
        self.assertTrue(self.link(port).send('MD2ABC', 0xBB, b'\x12', '0'))
        self.assertEqual(len(port.sent), 1)

    def test_invalid_call_nothing_sent(self):
        port = _Port()
        link = self.link(port)
        for dest, digis in (('MD2ABC MD3ABC', ()), ('MD2ABC-99', ()), ('', ()), ('MD2ABC', ('Ä1ABC',))):
            self.assertFalse(link.send(dest, 0xBB, b'\x12', '0', digis), dest)
        self.assertEqual(port.sent, [])
        self.assertTrue(link.send('md2abc-11', 0xBB, b'\x12', '0', ('MD7ABC-1',)))
        self.assertEqual(port.sent[0]['add_str'], 'md2abc-11 MD7ABC-1')

    def test_no_raw_pid_nothing_sent(self):
        port = _Port(raw=False)
        self.assertFalse(self.link(port).send('MD2ABC', 0xBB, b'\x12', '0'))
        self.assertEqual(port.sent, [])

    def test_unknown_port_fail_closed(self):
        link = self.link(_Port())
        self.assertFalse(link.send('MD2ABC', 0xBB, b'\x12', '7'))
        self.assertEqual(link.quiet('7'), 0.0)
        self.assertTrue(link.connected('7'))
        self.assertEqual(link.baud('7'), 0)
        self.assertEqual(link.maxframe('7'), 1)

    def test_quiet_error_counts_busy(self):
        self.assertEqual(self.link(_Port(quiet=RuntimeError('x'))).quiet('0'), 0.0)

    def test_connected_waiting(self):
        port = _Port()
        link = self.link(port)
        self.assertFalse(link.connected('0'))
        port.connections['a'] = _Conn(waiting=True)
        self.assertTrue(link.connected('0'))
        port.connected_waiting = lambda: False         # the port's own helper wins (DEV-AX25)
        self.assertFalse(link.connected('0'))

    def test_paclen_baud_maxframe(self):
        link = self.link(_Port())
        self.assertEqual((link.paclen_of('0'), link.baud('0'), link.maxframe('0')), (200, 1200, 3))


class RealLinkTest(unittest.TestCase):
    """ the receiver with the real link class on a fake port: the request goes out through send_UI_frame """

    def setUp(self):
        try:
            from tests import pacsat_ref as ref
        except ImportError:
            import pacsat_ref as ref
        self.ref = ref
        tmp = tempfile.TemporaryDirectory(prefix='popt_pbreq_')
        self.addCleanup(tmp.cleanup)
        self.now = [1798070400.0]
        self.port = _Port()
        self.handler = _Handler({0: self.port})        # PortLink holds the handler weakly
        link = PortLink(self.handler, rng=random.Random(1))
        link.own_call = lambda port_id: 'MD1XYZ'
        self.cfg = dict(pb_rx_enabled=True, pb_rx_ports=['0'], pb_req_enabled=True, pb_req_ports=['0'])
        self.rx = PacsatReceiver(os.path.join(tmp.name, 'ft_pacsat'), cfg_fn=lambda: self.cfg,
                                 now_fn=lambda: self.now[0], history_fn=lambda *a: None, free_fn=lambda: False,
                                 own_calls_fn=lambda: ['MD1XYZ'], link=link)

    def run_for(self, seconds):
        for _ in range(seconds):
            self.now[0] += 1
            self.rx.housekeeping()

    def feed_with_hole(self):
        data = self.ref.build_file(bytes(range(256)) * 8, [(0x26, b'x.bin')], file_number=7)
        for off in range(0, len(data), 100):
            if off != 1000:
                self.rx.on_frame('0', 'MD2ABC', 'QST-1', 0xBB, 'UI',
                                 self.ref.encode_broadcast(7, 0, off, data[off:off + 100]))
        self.assertEqual(self.rx.state('MD2ABC', '0', 7), 'active')

    def test_request_through_the_port(self):
        self.feed_with_hole()
        self.run_for(200)
        self.assertEqual(len(self.port.sent), 1)
        sent = self.port.sent[0]
        self.assertEqual((sent['add_str'], sent['pid'], sent['own_call']), ('MD2ABC', 0xBB, 'MD1XYZ'))
        req, _ = pb_frame.parse_request(sent['text'])
        self.assertEqual((req.cc, req.file_id, req.block_size, req.holes), (2, 7, 187, ((1000, 100),)))
        self.assertEqual(self.rx.counters.get('req_sent'), 1)

    def test_port_without_raw_pid_sends_nothing(self):
        del self.port.UI_RAW_PID
        self.feed_with_hole()
        self.run_for(200)
        self.assertEqual(self.port.sent, [])
        self.assertEqual(self.rx.counters.get('req_refused'), 1)
        self.run_for(200)
        self.assertEqual(self.rx.counters.get('req_refused'), 1, 'a refusal waits the gap like a request')

    def test_receiving_only_sends_nothing(self):
        self.cfg['pb_req_enabled'] = False
        self.feed_with_hole()
        self.run_for(600)
        self.assertEqual(self.port.sent, [])


class PairsTest(unittest.TestCase):
    def test_long_hole_split_into_16_bit_pairs(self):
        pairs = pb_req.to_pairs([(0, 70000)], 256)
        self.assertEqual(pairs, [(0, 65535), (65535, 4465)])
        info = pb_frame.build_request(1, pb_frame.CC_HOLES, 243, pairs)
        req, reason = pb_frame.parse_request(info)
        self.assertEqual((req.holes, reason), (tuple(pairs), ''))

    def test_tiny_paclen_no_pair(self):
        self.assertEqual(pb_req.to_pairs([(0, 10)], 11), [])

    def test_merge_keeps_large_neighbours(self):
        self.assertEqual(pb_req.merge_holes([(0, 40), (45, 90)], 32), [(0, 40), (45, 90)])
        self.assertEqual(pb_req.merge_holes([(0, 2), (5, 90)], 32), [(0, 90)])

    def test_heard_sources_bounded(self):
        planner = pb_req.RequestPlanner(None, None, None, None, None, lambda name: None)
        for n in range(pb_req.SERVERS_MAX + 100):
            planner.heard('0', 'MD1A%03d' % n, float(n))
        self.assertEqual(len(planner.server_seen), pb_req.SERVERS_MAX)
        self.assertNotIn(('0', 'MD1A000'), planner.server_seen, 'the longest silent goes first')

    def test_destination_lookup(self):
        cfg = {'pb_req_dest': {'MD2ABC': 'MD7ABC-11', 'MD2ABC-3': 'MD8ABC-11'}}
        self.assertEqual(pb_req.RequestPlanner.destination(cfg, 'md2abc-3'), 'MD8ABC-11')
        self.assertEqual(pb_req.RequestPlanner.destination(cfg, 'MD2ABC-5'), 'MD7ABC-11')
        self.assertEqual(pb_req.RequestPlanner.destination(cfg, 'MD4ABC'), 'MD4ABC')


class ConfigTest(unittest.TestCase):
    def test_factory_off(self):
        cfg = getNew_ft_cfg()
        self.assertFalse(cfg['pb_req_enabled'])
        self.assertEqual((cfg['pb_req_ports'], cfg['pb_req_dest']), ([], []))
        eff = effective_cfg(normalize_ft_cfg(cfg))
        self.assertFalse(eff['pb_req_enabled'])
        self.assertEqual((eff['pb_req_max_per_hour'], eff['pb_req_min_gap_s'], eff['pb_quiet_s']), (6, 300, 5))

    def test_normalize(self):
        raw = dict(getNew_ft_cfg(), pb_req_enabled='yes', pb_req_ports=[1, 99, 'x', 1], pb_req_max_per_hour=500,
                   pb_quiet_s=0, pb_req_dest=['md2abc=md7abc-11', 'MD2ABC=MD9ABC', 'bad', 'MD3ABC=../x', 5,
                                          'MD3ABC-3 = MD3ABC-11'])
        cfg = normalize_ft_cfg(raw)
        self.assertFalse(cfg['pb_req_enabled'])
        self.assertEqual(cfg['pb_req_ports'], [1])
        self.assertEqual((cfg['pb_req_max_per_hour'], cfg['pb_quiet_s']), (6, 5))
        self.assertEqual(cfg['pb_req_dest'], ['MD2ABC=MD7ABC-11', 'MD3ABC-3=MD3ABC-11'])
        eff = effective_cfg(cfg)
        self.assertEqual(eff['pb_req_dest'], {'MD2ABC': 'MD7ABC-11', 'MD3ABC-3': 'MD3ABC-11'})

    def test_effective_lists_are_copies(self):
        one, two = effective_cfg({}), effective_cfg({})
        one['pb_req_dest']['X'] = 'Y'
        one['pb_req_ports'].append(3)
        self.assertEqual((two['pb_req_dest'], two['pb_req_ports']), ({}, []))


if __name__ == '__main__':
    unittest.main()
