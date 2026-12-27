"""PRIO 112 (doc/protokolle/linkprobe_lmin.md 3.2): link type L- on the measuring side."""
import unittest

from core import link_probe_proto as lp
from core.routing import local_measure as lm
from core.routing.config import LINK_TYPES, LOCAL_LINK_TYPES, local_type_id, link_type_id, normalize_link
from core.routing.constants import (LOCAL_P, LOCAL_M, MESSTIME, DEFAULT_PARAMS, HOST_MASK, HORIZON, TYPE_CODES,
                                    CODE_TYPES, is_secured)
from core.routing.engine import RoutingEngine
from core.routing.routing_db import Peer


class _Base(unittest.TestCase):
    typ = LOCAL_P

    def setUp(self):
        eng = RoutingEngine(popt_handler=None)
        eng.enabled = True
        eng.node_call = 'MD1ABC'
        eng.alias = 'POPTNO'
        eng.params = dict(DEFAULT_PARAMS)
        self.t = 1000
        self.clock = 5000.0
        eng.tic10 = lambda: self.t
        eng.lplus.now = lambda: self.clock
        eng.port_typ = lambda port_id: 'AXIP'          # IP port: listen 1 s
        self.peer = Peer(dict(call='MD2XYZ', alias='XYZ', port_id=0, typ=self.typ))
        eng.db.set_peers([self.peer])
        eng.links.setup_static_routes()
        self.e = eng

    def _requests(self, action):
        return [obj for act, obj in self.e.links._requests if act == action]

    def _sent(self):
        return [data for _conn, data in self._requests('send_text')]

    def _up(self, rtt_ticks=5):
        self.e.lplus.tick()
        self.assertEqual(self._requests('measure'), [self.peer])
        self.e.links._requests.clear()
        self.e.lplus.event(self.peer, 'CONN', 'connecting')
        self.t += rtt_ticks
        self.e.lplus.event(self.peer, 'CONN', 'up')

    def _wait(self, seconds):
        for _ in range(int(seconds)):
            self.clock += 1
            self.e.lplus.tick()

    def _probe_nonce(self):
        sent = self._sent()
        self.assertEqual(len(sent), 1)
        nonce = lp.parse_probe(sent[0])
        self.assertTrue(nonce)
        return nonce

    def _route(self):
        return self.e.db.iscall('MD2XYZ', HOST_MASK)


class TestType(unittest.TestCase):
    def test_code_and_lists(self):
        self.assertEqual(TYPE_CODES[LOCAL_P], 'L-')
        self.assertEqual(CODE_TYPES['L-'], LOCAL_P)
        self.assertIn('L-', LINK_TYPES)
        self.assertIn('L-', LOCAL_LINK_TYPES)
        self.assertEqual(local_type_id('l-'), LOCAL_P)
        self.assertEqual(local_type_id('L+'), LOCAL_M)
        self.assertEqual(link_type_id('L-'), LOCAL_P)
        self.assertEqual(link_type_id('N-') != LOCAL_P, True)
        self.assertTrue(is_secured(LOCAL_P))

    def test_config_keeps_l_minus(self):
        link = normalize_link(dict(call='MD2XYZ', typ='L-', port_id=1))
        self.assertEqual(link['typ'], 'L-')

    def test_node_console_types_without_local(self):
        from core.console_node import _link_types
        self.assertNotIn('L-', _link_types())
        self.assertIn('N-', _link_types())

    def test_measured_and_no_l2_link(self):
        peer = Peer(dict(call='MD2XYZ', port_id=0, typ=LOCAL_P))
        self.assertTrue(lm.LocalMeasure.measured(peer))
        eng = RoutingEngine(popt_handler=None)
        self.assertFalse(eng.links.needs_l2_link(peer))


class TestProbe(_Base):
    def test_listen_then_probe_then_ack(self):
        self._up()
        self.assertEqual(self._requests('disconnect_conn'), [])     # no DISC right after the UA
        self.assertEqual(self._sent(), [])
        self._wait(lm.LISTEN_IP_S)
        nonce = self._probe_nonce()
        self.t += 7
        self.e.lplus.event(self.peer, 'CONN', 'rx', lp.ack_line(nonce, {'sw': 'PoPT/2.127.92', 'up': 3}))
        self.assertEqual(self.peer.probe_state, 'ok')
        self.assertEqual(self.peer.last_rtt_data, 8)
        self.assertEqual(self.peer.probe_info['sw'], 'PoPT/2.127.92')
        self.assertEqual(self.peer.probe_info['up'], 3)
        self.assertEqual(self._requests('disconnect_conn'), ['CONN'])
        node, peer, quality = self._route()
        self.assertIs(peer, self.peer)
        self.assertEqual(self.peer.last_rtt, 6)                     # RTT_L2 counts for the quality
        self.assertEqual(self.peer.rttstart, 0)
        self.assertEqual(self.peer.rtt_time, MESSTIME)
        self.assertEqual(self.peer.last_error, '')

    def test_radio_port_listens_longer(self):
        self.e.port_typ = lambda port_id: 'KISSSER'
        self._up()
        self._wait(lm.LISTEN_RADIO_S - 1)
        self.assertEqual(self._sent(), [])
        self._wait(1)
        self.assertEqual(len(self._sent()), 1)

    def test_ack_in_pieces(self):
        self._up()
        self._wait(1)
        line = lp.ack_line(self._probe_nonce())
        self.e.lplus.event(self.peer, 'CONN', 'rx', line[:10])
        self.assertEqual(self.peer.probe_state, '')
        self.e.lplus.event(self.peer, 'CONN', 'rx', line[10:])
        self.assertEqual(self.peer.probe_state, 'ok')

    def _quality_ok(self):
        self._up()
        self._wait(1)
        self.e.lplus.event(self.peer, 'CONN', 'rx', lp.ack_line(self._probe_nonce()))
        return self.peer.quality

    def test_no_ack_halves_quality(self):
        good = self._quality_ok()
        other = _Base('run')
        other.setUp()
        other._up()
        other._wait(1)
        other._wait(lm.ACK_MAX_S)
        self.assertEqual(other.peer.probe_state, 'noack')
        self.assertEqual(other.peer.quality, min(HORIZON - 1, good * 2))
        self.assertEqual(other.peer.last_error, 'data not acknowledged')
        self.assertEqual(other._requests('disconnect_conn'), ['CONN'])
        self.assertIsNotNone(other._route()[1])                       # still reachable

    def test_ack_wait_follows_rtt(self):
        self._up(rtt_ticks=1)               # RTT_L2 2 ticks: T_ack = 10.04 s
        self._wait(1)
        self._wait(10)
        self.assertEqual(self.peer.probe_state, '')
        self._wait(1)
        self.assertEqual(self.peer.probe_state, 'noack')

    def test_wrong_nonce_is_unconfirmed(self):
        self._up()
        self._wait(1)
        nonce = self._probe_nonce()
        wrong = '00000000' if nonce != '00000000' else '11111111'
        self.e.lplus.event(self.peer, 'CONN', 'rx', lp.ack_line(wrong))
        self.assertEqual(self.peer.probe_state, 'noack')
        self.assertEqual(self.peer.last_error, 'data not acknowledged')

    def test_text_instead_of_ack_never_probes_again(self):
        self._up()
        self._wait(1)
        self._probe_nonce()
        self.e.lplus.event(self.peer, 'CONN', 'rx', b'Invalid command\r')
        self.assertEqual(self.peer.probe_state, 'foreign')
        self.assertEqual(self.peer.last_error, 'data not acknowledged')
        self.e.links._requests.clear()
        self.peer.rtt_time = 0
        self._up()
        self._wait(5)
        self.assertEqual(self._sent(), [])                           # listens only
        self.assertEqual(self._requests('disconnect_conn'), ['CONN'])
        self.assertEqual(self.peer.probe_state, 'foreign')
        self.assertEqual(self.peer.last_error, '')                   # silence counts as L+ again

    def test_disc_while_listening_counts_as_reachable(self):
        self._up()
        self.e.lplus.event(self.peer, 'CONN', 'down')
        self.assertIsNotNone(self._route()[1])
        self.assertEqual(self._requests('disconnect_conn'), [])
        self.assertEqual(self.peer.rttstart, 0)

    def test_link_reset_while_probing_is_ignored(self):
        self._up()
        self._wait(1)
        self.e.lplus.event(self.peer, 'CONN', 'up')
        self.assertEqual(self.peer.probe_state, '')
        self.assertEqual(self.peer.rttstart != 0, True)

    def test_no_answer_as_l_plus(self):
        self.e.lplus.tick()
        self.e.lplus.event(self.peer, 'CONN', 'connecting')
        self.e.lplus.event(self.peer, 'CONN', 'failed')
        self.assertEqual(self.peer.quality, 0)
        self.assertEqual(self.peer.link_state, 'down')

    def test_snapshot_fields(self):
        self._quality_ok()
        snap = self.peer.snapshot()
        self.assertEqual(snap['typ'], 'L-')
        self.assertEqual(snap['probe_state'], 'ok')
        self.assertTrue(snap['last_rtt_data'] > 0)
        self.assertIn('t', snap['probe_info'])


class TestText(_Base):
    CTEXT_POPT = b'{PoPT-2.127.92-4DCL?}\rWelcome to MD2XYZ\r'

    def test_c_text_counts_as_l_plus(self):
        self._up()
        self.e.lplus.event(self.peer, 'CONN', 'rx', b'{TNN-1.79-x}\r' + b'Hello\r')
        self.assertEqual(self.peer.probe_state, 'text')
        self.assertEqual(self._sent(), [])
        self.assertEqual(self._requests('disconnect_conn'), ['CONN'])
        self.assertIsNotNone(self._route()[1])
        self.assertEqual(self.peer.last_error, '')

    def test_popt_with_flag_gets_one_request_a_day(self):
        self._up()
        self.e.lplus.event(self.peer, 'CONN', 'rx', self.CTEXT_POPT)
        self.assertEqual(self.peer.probe_state, 'requested')
        sent = self._sent()
        self.assertEqual(len(sent), 1)
        self.assertEqual(lp.parse_req(sent[0]), ('MD1ABC', 'MD1ABC-15', MESSTIME))
        self.assertEqual(self._requests('disconnect_conn'), ['CONN'])
        # next measurement on the same day: no request
        self.e.links._requests.clear()
        self.peer.rtt_time = 0
        self.clock += lm.REQ_EVERY_S - 10
        self._up()
        self.e.lplus.event(self.peer, 'CONN', 'rx', self.CTEXT_POPT)
        self.assertEqual(self._sent(), [])
        self.assertEqual(self.peer.probe_state, 'text')
        # a day later: again
        self.e.links._requests.clear()
        self.peer.rtt_time = 0
        self.clock += 20
        self._up()
        self.e.lplus.event(self.peer, 'CONN', 'rx', self.CTEXT_POPT)
        self.assertEqual(len(self._sent()), 1)

    def test_no_request_without_flag_or_from_foreign(self):
        for text in (b'{PoPT-2.127.91-4DC?}\r', b'{TNN-2.127-4L}\r', b'xx {PoPT-2.127.92-4L} xx\r',
                     b'[PoPTBOX-2.127-L]\r', b'{PoPT-Conv-2.127.92-4L}\r'):
            with self.subTest(text=text):
                self.setUp()
                self._up()
                self.e.lplus.event(self.peer, 'CONN', 'rx', text)
                self.assertEqual(self._sent(), [])
                self.assertEqual(self.peer.probe_state, 'text')

    def test_text_waits_for_a_whole_line(self):
        self._up()
        self.e.lplus.event(self.peer, 'CONN', 'rx', b'{PoPT-2.127.92-4L')
        self.assertEqual(self.peer.probe_state, '')
        self.e.lplus.event(self.peer, 'CONN', 'rx', b'?}\r')
        self.assertEqual(self.peer.probe_state, 'requested')


class TestLPlusUnchanged(_Base):
    typ = LOCAL_M

    def test_up_disconnects_at_once_and_text_is_ignored(self):
        self._up()
        self.assertEqual(self._requests('disconnect_conn'), ['CONN'])
        self.e.lplus.event(self.peer, 'CONN', 'rx', b'{PoPT-2.127.92-4L}\r')
        self._wait(5)
        self.assertEqual(self._sent(), [])
        self.assertEqual(self.peer.probe_state, '')


if __name__ == '__main__':
    unittest.main()
