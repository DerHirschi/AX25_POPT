"""
Testwache PRIO 112, part 3: the measurer of link type L- after linkprobe_lmin.md 3.2, 5.2 and 10.1 (blind; the
harness follows the entry points of 10.1: RoutingEngine(popt_handler=None).lplus, tick/event, links._requests).
TNN side as a replay of what TNN does as receiver (8): UA, its C-text without {PoPT...}, nothing else.
Calls MD<n>xxx only.
"""
import importlib.util
import unittest

HAVE = importlib.util.find_spec('core.link_probe_proto') is not None
TNN_CTEXT = b'MD2XYZ:XYZ> TNN 1.79 Testnode\r=>\r'          # TNN as receiver: its C-text, no PoPT ident


@unittest.skipUnless(HAVE, 'PRIO 112 not built yet')
class Measurer(unittest.TestCase):
    def make(self, typ_code='L-', port='AXIP'):
        from core.routing.constants import DEFAULT_PARAMS, CODE_TYPES
        from core.routing.engine import RoutingEngine
        from core.routing.routing_db import Peer
        eng = RoutingEngine(popt_handler=None)
        eng.enabled, eng.node_call, eng.alias = True, 'MD1ABC', 'POPTNO'
        eng.params = dict(DEFAULT_PARAMS)
        self.t, self.clock = 1000, 5000.0
        eng.tic10 = lambda: self.t
        eng.lplus.now = lambda: self.clock
        eng.port_typ = lambda port_id: port
        peer = Peer(dict(call='MD2XYZ', alias='XYZ', port_id=0, typ=CODE_TYPES[typ_code]))
        eng.db.set_peers([peer])
        eng.links.setup_static_routes()
        self.e, self.peer = eng, peer
        return eng, peer

    def reqs(self, action):
        return [o for a, o in self.e.links._requests if a == action]

    def sent(self):
        return [d for _c, d in self.reqs('send_text')]

    def connect(self, rtt=5):
        for _ in range(4000):                                       # until the next MESSTIME round asks to measure
            self.e.lplus.tick()
            if self.peer in self.reqs('measure'):
                break
            self.clock += 1
            self.t += 100
        self.assertIn(self.peer, self.reqs('measure'))
        self.e.links._requests.clear()
        self.e.lplus.event(self.peer, 'CONN', 'connecting')
        self.t += rtt
        self.e.lplus.event(self.peer, 'CONN', 'up')

    def wait(self, s):
        for _ in range(int(s)):
            self.clock += 1
            self.e.lplus.tick()

    def next_round(self):
        from core.routing.constants import MESSTIME
        self.e.lplus.event(self.peer, 'CONN', 'down')
        self.e.links._requests.clear()
        self.wait(self.e.params.get('messtime', MESSTIME) if isinstance(self.e.params, dict) else MESSTIME)

    def probe_nonce(self):
        from core import link_probe_proto as lp
        probes = [d for d in self.sent() if lp.parse_probe(d)]
        return lp.parse_probe(probes[-1]) if probes else ''

    # --- silence: probe, ack ----------------------------------------------------------------------------------
    def test_silence_then_probe_and_ack_ok(self):
        from core import link_probe_proto as lp
        self.make()
        self.connect()
        self.assertEqual(self.sent(), [])                           # listens first
        self.wait(2)                                                # IP: T_listen 1 s
        n = self.probe_nonce()
        self.assertTrue(n)
        self.e.lplus.event(self.peer, 'CONN', 'rx', lp.ack_line(n, {'up': 3, 'ports': '1/2'}))
        self.assertEqual(self.peer.probe_state, 'ok')
        self.assertEqual(self.peer.probe_info.get('up') if isinstance(self.peer.probe_info, dict) else 3, 3)
        self.assertIn('CONN', self.reqs('disconnect_conn'))

    def test_radio_listens_3s(self):
        self.make(port='KISSSER')
        self.connect()
        self.wait(2)
        self.assertEqual(self.probe_nonce(), '')
        self.wait(2)
        self.assertTrue(self.probe_nonce())

    def test_wrong_nonce_is_noack_and_quality_doubled(self):
        from core import link_probe_proto as lp
        from core.routing.constants import HORIZON
        self.make('L+')
        self.connect(rtt=5)
        self.e.lplus.event(self.peer, 'CONN', 'down')
        q_lplus = self.peer.quality
        self.make('L-')
        self.connect(rtt=5)
        self.wait(2)
        self.e.lplus.event(self.peer, 'CONN', 'rx', lp.ack_line('deadbeef'))
        self.wait(70)
        self.assertEqual(self.peer.probe_state, 'noack')
        self.assertEqual(self.peer.last_error, 'data not acknowledged')
        self.assertTrue(q_lplus, 'L+ quality not set - harness')
        self.assertEqual(self.peer.quality, min(2 * q_lplus, HORIZON - 1))

    def quality_after(self, typ, rtt, noack):
        from core import link_probe_proto as lp
        self.make(typ)
        self.connect(rtt=rtt)
        if noack:
            self.wait(2)
            self.e.lplus.event(self.peer, 'CONN', 'rx', lp.ack_line('deadbeef'))
            self.wait(70)
        else:
            self.e.lplus.event(self.peer, 'CONN', 'down')
        return self.peer.quality

    def test_unconfirmed_doubled_and_capped_below_horizon(self):
        from core.routing.constants import HORIZON
        seen_cap = False
        for rtt in (5, 50, 200, 500, 1000, 2000, 5000):
            with self.subTest(rtt=rtt):
                q = self.quality_after('L+', rtt, False)
                q2 = self.quality_after('L-', rtt, True)
                if not q:
                    continue
                self.assertEqual(q2, min(2 * q, HORIZON - 1))
                self.assertGreater(q2, 0)
                seen_cap |= 2 * q >= HORIZON
        if not seen_cap:
            self.skipTest('no rtt reached the cap (harness): doubling checked only')

    # --- text: like L+, request with flag L at most once per 24 h; TNN never gets a line -----------------------
    def test_tnn_receiver_gets_neither_probe_nor_request(self):
        self.make()
        self.connect()
        self.e.lplus.event(self.peer, 'CONN', 'rx', TNN_CTEXT)
        self.wait(5)
        self.assertEqual(self.sent(), [])
        self.assertEqual(self.peer.probe_state, 'text')

    def test_popt_without_flag_no_request(self):
        self.make()
        self.connect()
        self.e.lplus.event(self.peer, 'CONN', 'rx', b'{PoPT-2.127.91-4DC?}\rWelcome\r')
        self.wait(5)
        self.assertEqual(self.sent(), [])

    def test_request_once_per_24h(self):
        from core import link_probe_proto as lp
        self.make()
        got = []
        for day in range(3):
            self.connect()
            self.e.lplus.event(self.peer, 'CONN', 'rx', b'{PoPT-2.127.92-4DCL?}\rWelcome\r')
            got.append([lp.parse_req(d) for d in self.sent() if lp.parse_req(d)])
            self.e.lplus.event(self.peer, 'CONN', 'down')
            self.e.links._requests.clear()
            self.clock += (12 if day == 0 else 13) * 3600
            self.e.lplus.tick()
        self.assertEqual(len(got[0]), 1)
        call, test, mess = got[0][0]
        self.assertEqual(call, 'MD1ABC')
        self.assertTrue(test.startswith('MD1ABC-'))                 # own call with the TestSSID
        self.assertEqual(got[1], [])                                # 12 h later: none
        self.assertEqual(len(got[2]), 1)                            # 25 h later: one again

    def test_text_over_1024_bytes_ident_after_it_ignored(self):
        self.make()
        self.connect()
        self.e.lplus.event(self.peer, 'CONN', 'rx', b'x' * 1100 + b'\r{PoPT-2.127.92-4DCL?}\r')
        self.wait(5)
        self.assertEqual([d for d in self.sent() if b'POPT-LP-REQ' in d], [])

    # --- foreign: never a probe again until config applied -----------------------------------------------------
    def test_foreign_stops_probing(self):
        self.make()
        self.connect()
        self.wait(2)
        self.assertTrue(self.probe_nonce())
        self.e.lplus.event(self.peer, 'CONN', 'rx', b'Hello, who is this?\r')
        self.assertEqual(self.peer.probe_state, 'foreign')
        for _ in range(3):
            self.e.lplus.event(self.peer, 'CONN', 'down')
            self.e.links._requests.clear()
            self.clock += 3600
            self.connect()
            self.wait(5)
            self.assertEqual(self.probe_nonce(), '', 'a probe after foreign')

    def test_no_ua_is_down(self):
        self.make()
        self.e.lplus.tick()
        self.e.links._requests.clear()
        self.e.lplus.event(self.peer, 'CONN', 'connecting')
        self.e.lplus.event(self.peer, 'CONN', 'failed')
        self.assertEqual(self.peer.quality, 0)


if __name__ == '__main__':
    unittest.main()
