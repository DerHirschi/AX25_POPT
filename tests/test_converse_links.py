"""Tests of the converse host link transport (V2b): permlink table, dialing, accepting, link CLI,
shutdown step. Two LocalConverse facades joined by fake AX.25 connections; no PoPT, no network.
Host names, callsigns and ports are invented (MD<n>xxx)."""
import logging
import unittest
from collections import deque
from types import SimpleNamespace
from unittest.mock import patch, MagicMock

from cli.LocalConverse import LocalConverse, ConverseShutdownStep
from cli.cli_frontends.cliConvLink import ConverseLinkCLI, LineAssembler
from converse import permlinks as pl


class Clock:
    def __init__(self, t=1_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


def cfg(**kw):
    base = {'rate_lines': 20, 'rate_window': 10, 'host_enabled': True, 'host_links': []}
    base.update(kw)
    return base


def link_cfg(name, call, mode='l2', port_id=0, via=(), enabled=True):
    return {'name': name, 'call': call, 'mode': mode, 'port_id': port_id, 'via': list(via), 'enabled': enabled}


class Wire:
    """ Frames between fake connections, delivered by pump() """

    def __init__(self):
        self.q = deque()

    def pump(self, limit=5000):
        n = 0
        while self.q and n < limit:
            fn = self.q.popleft()
            fn()
            n += 1
        if self.q:
            raise AssertionError('traffic does not settle')


class FakeConn:
    def __init__(self, wire, to_call, port_id=0):
        self.wire = wire
        self.to_call_str = to_call
        self.port_id = port_id
        self.l3_state_id = 2            # link setup
        self.peer = None
        self.cli = SimpleNamespace(cli_exec=lambda d: None, cli_conn_cleanup=lambda: None)
        self.cli_type = ''
        self.sent = []
        self.frames = []                # what went over the air, one entry per I-frame
        self.cleaned = 0
        self._txbuf = b''

    @property
    def get_tx_buff_len(self):
        return len(self._txbuf)

    get_unACK_buff_len = 0

    def send_data(self, data, gui_echo=True, file_trans=False, use_prp=False):
        """ Like AX.25: everything sent before the next delivery leaves in one I-frame """
        assert use_prp is False         # host links never go through PRP
        self.sent.append(bytes(data))
        if self.peer is not None and self.l3_state_id == 5:
            if not self._txbuf:
                self.wire.q.append(self._deliver)
            self._txbuf += bytes(data)
        return True

    def _deliver(self):
        frame, self._txbuf = self._txbuf, b''
        if frame and self.peer is not None and self.l3_state_id == 5:
            self.frames.append(frame)
            self.peer.cli.cli_exec(frame)

    def conn_disco(self):
        if self.l3_state_id == 0:
            return
        self.l3_state_id = 0
        self.wire.q.append(self.cleanup)
        if self.peer is not None and self.peer.l3_state_id:
            self.peer.l3_state_id = 0
            self.wire.q.append(self.peer.cleanup)

    def cleanup(self):
        self.cleaned += 1
        self.cli.cli_conn_cleanup()


class NodeCLI:
    """ The node prompt of the called side. A frame is one command; 'convers' enters the converse
    (like CONV) and the lines after it in the same frame go to the CLI that follows (DEV-CLI) """

    def __init__(self, conn, converse):
        self.conn = conn
        self.converse = converse
        self.got = []

    def cli_exec(self, data):
        self.got.append(data)
        first, _, rest = data.replace(b'\n', b'\r').partition(b'\r')
        if first.strip().lower() == b'convers':
            self.converse.accept_host_link(self.conn)
            if rest and self.conn.cli is not self:
                self.conn.cli.cli_exec(rest)

    def cli_conn_cleanup(self):
        pass


class Station:
    """ LocalConverse with a fake port handler; dialing creates a connection pair """

    def __init__(self, name, wire, clock, converse_cfg, peers):
        self.incoming = []
        self.name = name
        self.wire = wire
        self.peers = peers              # call -> Station (who answers a connect)
        self.dialed = []
        self.coord = MagicMock()
        handler = MagicMock()
        handler.get_routing_engine.return_value = SimpleNamespace(node_call=name.upper())
        handler.connection_manager.new_outgoing_connection.side_effect = self._dial
        handler.get_shutdown_coordinator.return_value = self.coord
        with patch('cfg.popt_config.POPT_CFG.get_converse_cfg', return_value=converse_cfg):
            self.lc = LocalConverse(handler, clock=clock)
        self.lc.engine.limits['host_timeout'] = 60

    def _dial(self, dest_call, own_call, via_calls=None, port_id=-1, exclusive=False, channel=1, **kw):
        self.dialed.append((dest_call, own_call, list(via_calls or []), port_id, exclusive))
        other = self.peers.get(dest_call.split('-')[0])
        out = FakeConn(self.wire, dest_call, port_id)
        if other is None:
            return out, 'ok'            # nobody answers: stays in link setup
        inc = FakeConn(self.wire, own_call, port_id)
        out.peer, inc.peer = inc, out
        inc.cli = NodeCLI(inc, other.lc)
        out.l3_state_id = inc.l3_state_id = 5
        other.incoming.append(inc)
        # like the PoPT/TNN node: greeting and a prompt WITHOUT CR right after the connect
        inc.send_data(b'{PoPTNode-9.9}\r\rMD2NOD (12:00)>')
        return out, 'ok'


class FakeL4Engine:
    """ Routing engine with l4_service_connect (DEV-NetRom, NETROM>CONVERSE-2/3): the circuit is a
    pair of fake connections; 'up' and the end are reported over the wire like the real thing """

    class Handle:
        def __init__(self, out):
            self.out = out
            self.closed = 0

        def send(self, data):
            return self.out.send_data(bytes(data))

        def close(self):
            self.closed += 1
            self.out.conn_disco()

        @property
        def tx_pending(self):
            return self.out.get_tx_buff_len

    def __init__(self, wire, peers, node_call, result=None, end_at_once=False, origin=None):
        self.wire = wire
        self.origin = origin            # origin node the partner sees (None: the caller's node)
        self.peers = peers
        self.node_call = node_call
        self.result = result            # e.g. (None, 'no route')
        self.end_at_once = end_at_once
        self.calls = []
        self.handles = []

    def l4_service_connect(self, own_call, dest, on_data, on_state):
        self.calls.append((own_call, dest))
        if self.result is not None:
            return self.result
        other = self.peers.get(dest.split('-')[0])
        out = FakeConn(self.wire, dest, port_id=None)
        out.cli = SimpleNamespace(cli_exec=on_data, cli_conn_cleanup=lambda: on_state('down'))
        handle = self.Handle(out)
        self.handles.append(handle)
        if self.end_at_once:
            on_state('failed')
            return handle
        if other is None:
            return handle               # no answer: never up
        inc = FakeConn(self.wire, own_call, port_id=None)
        inc.net_label = 'NET/ROM'                           # like NetRomL4Session
        inc.circuit = SimpleNamespace(origin_node=self.origin or own_call)
        out.peer, inc.peer = inc, out
        inc.cli = NodeCLI(inc, other.lc)
        out.l3_state_id = inc.l3_state_id = 5
        other.incoming.append(inc)
        self.wire.q.append(lambda: on_state('up'))
        inc.send_data(b'{PoPTNode-9.9}\r\rMD2NOD (12:00)>')
        return handle


def station(name, wire, clock, converse_cfg, peers):
    s = Station(name, wire, clock, converse_cfg, peers)
    peers[name.upper()] = s
    return s


class TestPermLinks(unittest.TestCase):

    def setUp(self):
        self.clock = Clock()
        self.p = pl.PermLinks(self.clock)

    def test_normalize(self):
        self.assertIsNotNone(pl.normalize_link(link_cfg('md2nod', 'MD2NOD-3', via=['MD3DIG'])))
        self.assertIsNone(pl.normalize_link(link_cfg('md2nod', 'not a call')))
        self.assertIsNone(pl.normalize_link(link_cfg('md2nod', 'MD2NOD', mode='tcp')))
        self.assertIsNone(pl.normalize_link(link_cfg('md2nod', 'MD2NOD', port_id=-1)))
        self.assertIsNone(pl.normalize_link(link_cfg('md2nod', 'MD2NOD', via=['X'] * 8)))
        self.assertIsNotNone(pl.normalize_link(link_cfg('md2nod', 'MD2NOD', mode='l4', port_id=-1)))
        self.assertEqual(pl.normalize_link({'call': 'MD2NOD', 'port_id': 1})['name'], 'md2nod')

    def test_invalid_entries_dropped_and_max_ten(self):
        entries = [link_cfg(f'md{i}nod', f'MD{i}NOD') for i in range(1, 10)] + \
                  [{'call': '??'}, link_cfg('md9xyz', 'MD9XYZ'), link_cfg('md9abc', 'MD9ABC')]
        dropped = self.p.configure(entries)
        self.assertEqual(len(self.p.items()), 9)
        self.assertEqual(len(dropped), 3)

    def test_retry_clock_like_tnn(self):
        self.p.configure([link_cfg('md2nod', 'MD2NOD')])
        first = self.p.due()
        self.assertEqual([x.name for x in first], ['md2nod'])
        p = first[0]
        self.p.connecting(p, 'h')
        self.p.failed(p)
        self.clock.t += 149
        self.assertEqual(self.p.due(), [])
        self.clock.t += 2
        self.assertEqual(len(self.p.due()), 1)      # 150 s, then 300 s ...
        self.assertEqual(p.waittime, 300)

    def test_after_link_loss_9s_after_loop_1h(self):
        self.p.configure([link_cfg('md2nod', 'MD2NOD')])
        p = self.p.due()[0]
        self.p.up(p, 'h')
        self.p.down(p, 'md1nod<>md2nod broken')
        self.clock.t += 10
        self.assertEqual(len(self.p.due()), 1)
        self.p.up(p, 'h')
        self.p.down(p, 'loop detect')
        self.assertTrue(p.locked)
        self.assertEqual(p.nlcks, 1)
        self.clock.t += 3599
        self.assertEqual(self.p.due(), [])
        self.clock.t += 2
        self.assertEqual(len(self.p.due()), 1)
        self.assertFalse(p.locked)

    def test_accept_only_is_never_dialed(self):
        self.p.configure([link_cfg('md2nod', 'MD2NOD', mode='accept')])
        self.assertEqual(self.p.due(), [])
        self.assertIsNotNone(self.p.match_incoming('MD2NOD-7', 'l2', 0))
        self.assertIsNone(self.p.match_incoming('MD3XYZ', 'l2', 0))

    def test_incoming_only_over_the_configured_way(self):
        """ Review R21: a partner call alone is not enough """
        self.p.configure([link_cfg('md2nod', 'MD2NOD', port_id=1), link_cfg('md3nod', 'MD3NOD', mode='accept'),
                          link_cfg('md4nod', 'MD4NOD', mode='l4', port_id=-1),
                          link_cfg('md5nod', 'MD5NOD', mode='l4', port_id=2)])
        m = self.p.match_incoming
        self.assertIsNotNone(m('MD2NOD', 'l2', 1))
        self.assertIsNone(m('MD2NOD', 'l2', 0))                         # other port
        self.assertIsNone(m('MD2NOD', 'l4', None, 'MD2NOD'))            # 'l2' partner over NET/ROM
        self.assertIsNone(m('MD2NOD', 'l2'))                            # port unknown
        self.assertIsNotNone(m('MD3NOD', 'l4', None, 'MD3NOD-1'))       # 'accept': either way
        self.assertIsNotNone(m('MD3NOD', 'l2', 0))
        self.assertIsNotNone(m('MD4NOD-3', 'l4', None, 'MD4NOD'))
        self.assertIsNone(m('MD4NOD', 'l4', None, 'MD6XYZ'))            # faked call from another node
        self.assertIsNone(m('MD4NOD', 'l4', None, ''))
        self.assertIsNone(m('MD4NOD', 'l2', 0))                         # 'l4' without a port: no AX.25
        self.assertIsNotNone(m('MD5NOD', 'l2', 2))                      # 'l4' with a port: its neighbour
        self.assertIsNone(m('MD5NOD', 'l2', 0))
        self.assertIsNone(m('MD5NOD', 'telnet', 2))

    def test_configure_keeps_state(self):
        self.p.configure([link_cfg('md2nod', 'MD2NOD')])
        p = self.p.due()[0]
        self.p.configure([link_cfg('md2nod', 'MD2NOD'), link_cfg('md3nod', 'MD3NOD')])
        self.assertIs(self.p.get('md2nod'), p)


class TestLineAssembler(unittest.TestCase):

    def test_lines(self):
        la = LineAssembler()
        self.assertEqual(la.feed(b'/\xff\x80PI'), [])
        self.assertEqual(la.feed(b'NG\r\n/\xff\x80PONG 3\rrest'), [b'/\xff\x80PING', b'/\xff\x80PONG 3'])
        self.assertEqual(la.feed(b'\r'), [b'rest'])

    def test_backspace_and_escape(self):
        self.assertEqual(LineAssembler().feed(b'abx\x08c\x1bd\r'), [b'abcd'])

    def test_overlong_line_is_cut(self):
        la = LineAssembler(max_line=10)
        self.assertEqual(la.feed(b'x' * 25), [b'x' * 10])


class TestTransport(unittest.TestCase):

    def setUp(self):
        # the link CLI is a NoneCLI; the CLI framework needs a real connection
        patcher = patch('cli.cli_main.cliMain.DefaultCLI.__init__', lambda self, conn: None)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.clock = Clock()
        self.wire = Wire()
        self.peers = {}
        self.A = station('md1nod', self.wire, self.clock,
                         cfg(host_links=[link_cfg('md2nod', 'MD2NOD', port_id=1, via=['MD5DIG'])]), self.peers)
        self.B = station('md2nod', self.wire, self.clock,
                         cfg(host_links=[link_cfg('md1nod', 'MD1NOD', mode='accept', port_id=1)]), self.peers)

    def tick(self, seconds=1):
        self.clock.t += seconds
        self.A.lc.tick()
        self.B.lc.tick()
        self.wire.pump()

    def connect(self):
        """ dial, convers, HOST, mark up """
        for _ in range(4):
            self.tick()

    def test_off_by_default(self):
        s = station('md3nod', self.wire, self.clock, {'rate_lines': 20, 'rate_window': 10,
                                                      'host_links': [link_cfg('md1nod', 'MD1NOD')]}, {})
        s.lc.tick()
        self.assertEqual(s.dialed, [])
        conn = FakeConn(self.wire, 'MD1NOD')
        self.assertFalse(s.lc.accept_host_link(conn))

    def test_dial_and_handshake(self):
        self.tick()
        self.assertEqual(self.A.dialed, [('MD2NOD', 'MD1NOD', ['MD5DIG'], 1, True)])
        out = self.A.lc._permlinks.get('md2nod').handle
        self.assertIsInstance(out.cli, ConverseLinkCLI)
        self.tick()
        self.assertEqual(out.frames, [b'convers\r'])
        inc = self.B.incoming[0]
        self.assertIsInstance(inc.cli, ConverseLinkCLI)
        self.tick()
        self.assertTrue(out.frames[1].startswith(b'/\xff\x80HOST md1nod '))   # a frame of its own
        self.tick()
        self.assertEqual([l['state'] for l in self.A.lc.engine.link_items()], ['host'])
        self.assertEqual([r['state'] for r in self.A.lc.link_rows()], ['up'])
        self.assertEqual([r['state'] for r in self.B.lc.link_rows()], ['up'])

    def test_users_meet_over_the_link(self):
        self.connect()
        sent_a, sent_b = [], []
        self.A.lc.engine.login('ua', 'MD1AAA', sent_a.append)
        self.B.lc.engine.login('ub', 'MD2BBB', sent_b.append)
        self.wire.pump()
        sent_b.clear()
        self.A.lc.engine.on_line('ua', b'hello')
        self.wire.pump()
        self.assertEqual(b''.join(sent_b), b'<md1aaa>: hello\r')

    def test_link_loss_and_redial_after_9s(self):
        self.connect()
        out = self.A.lc._permlinks.get('md2nod').handle
        out.conn_disco()
        self.wire.pump()
        p = self.A.lc._permlinks.get('md2nod')
        self.assertEqual(p.state, 'idle')
        self.assertEqual(self.A.lc.engine.link_items(), [])
        self.assertEqual(self.B.lc.engine.link_items(), [])
        self.tick(8)
        self.assertEqual(len(self.A.dialed), 1)
        self.tick(2)
        self.assertEqual(len(self.A.dialed), 2)

    def test_stale_host_session_of_partner_is_dropped_and_redialed_soon(self):
        """ R42 interop TEST03: after a quick restart TNN takes our SABM as a reset of its old L2
        session; 'convers' and our HOST land in the old host session, TNN sends CMSG/USER there
        but never answers HOST. Before: 60 s timeout, then 150 s to the next try. """
        stale = SimpleNamespace(incoming=[], lc=SimpleNamespace(accept_host_link=lambda conn: True))
        self.peers['MD2NOD'] = stale
        for _ in range(3):
            self.tick()                                     # dial, convers, HOST (no answer)
        out = self.A.lc._permlinks.get('md2nod').handle
        self.assertTrue(out.frames[1].startswith(b'/\xff\x80HOST md1nod '))
        stale.incoming[0].send_data(b'/\xff\x80CMSG md9abc 0 still here\r')
        with self.assertLogs('', 'INFO') as logs:
            self.wire.pump()
        self.assertIn('the partner still holds the old link', '\n'.join(logs.output))
        p = self.A.lc._permlinks.get('md2nod')
        self.assertEqual((p.state, p.reason), ('idle', 'stale host session'))
        self.assertEqual(out.l3_state_id, 0)                # the partner sees the old link end
        self.tick(4)
        self.assertEqual(len(self.A.dialed), 1)
        self.tick(2)
        self.assertEqual(len(self.A.dialed), 2)             # 5 s, not 150 s
        # a second stale answer: back on the normal retry clock
        for _ in range(2):
            self.tick()
        stale.incoming[1].send_data(b'/\xff\x80USER md9abc xx0xx 0 -1 0\r')
        self.wire.pump()
        self.tick(10)
        self.assertEqual(len(self.A.dialed), 2)

    def test_silent_stale_partner_is_redialed_soon_after_the_timeout(self):
        """ Converse hunt R42 round 2 (TEST03): after kill + quick restart TNN took our SABM as a reset
        of its old session and sent nothing at all (no PING): 60 s HOST timeout, then 90 s more to the
        next dial. Now the first timeout in a row dials again after 5 s; the second keeps the clock and
        still gets the setup hint. """
        silent = SimpleNamespace(incoming=[], lc=SimpleNamespace(accept_host_link=lambda conn: True))
        self.peers['MD2NOD'] = silent
        for _ in range(3):
            self.tick()                                     # dial, convers, HOST (no answer)
        self.tick(61)
        p = self.A.lc._permlinks.get('md2nod')
        self.assertEqual((p.state, p.reason), ('idle', 'timeout'))
        self.assertEqual(len(self.A.dialed), 1)
        self.tick(4)
        self.assertEqual(len(self.A.dialed), 1)
        self.tick(2)
        self.assertEqual(len(self.A.dialed), 2)             # 5 s, not 90 s
        for _ in range(2):
            self.tick()
        with self.assertLogs('', 'INFO') as logs:
            self.tick(61)                                   # second timeout in a row
        self.assertIn('no HOST answer from the partner', '\n'.join(logs.output))
        self.tick(10)
        self.assertEqual(len(self.A.dialed), 2)             # back on the normal retry clock

    def test_engine_drop_disconnects_with_reason(self):
        self.connect()
        out = self.A.lc._permlinks.get('md2nod').handle
        self.A.lc.engine.link_input(out, b'/\xff\x80DEST md1nod 5')     # our own name: loop
        self.wire.pump()
        p = self.A.lc._permlinks.get('md2nod')
        self.assertEqual((p.state, p.locked, p.reason), ('idle', True, 'loop detect'))
        self.assertEqual(out.l3_state_id, 0)

    def test_stranger_is_a_user(self):
        conn = FakeConn(self.wire, 'MD7XYZ')
        self.assertFalse(self.B.lc.accept_host_link(conn))

    def test_partner_without_host_line_times_out(self):
        conn = FakeConn(self.wire, 'MD1NOD-2', 1)
        conn.l3_state_id = 5
        self.assertTrue(self.B.lc.accept_host_link(conn))
        self.tick(61)
        self.assertEqual(conn.l3_state_id, 0)
        self.assertEqual(self.B.lc.engine.link_items(), [])

    def test_l4_not_available_yet(self):
        s = station('md3nod', self.wire, self.clock,
                    cfg(host_enabled=False, host_links=[link_cfg('md4nod', 'MD4NOD', mode='l4', port_id=-1),
                                                        link_cfg('md5nod', 'MD5NOD', port_id=1)]), {})
        self.assertFalse(s.lc.l4_available())
        rows = s.lc.link_rows()
        # shown before any dial and with the master switch off too (KOORDINATION>CONVERSE-16)
        self.assertEqual([(r['no_l4'], r['reason']) for r in rows],
                         [(True, 'NET/ROM not available'), (False, '')])
        s.lc._host_enabled = True
        s.lc.tick()
        self.assertEqual([d[0] for d in s.dialed], ['MD5NOD'])
        self.assertEqual(s.lc.link_rows()[0]['reason'], 'NET/ROM not available')

    def _l4_station(self, **kw):
        a = station('md3nod', self.wire, self.clock,
                    cfg(host_links=[link_cfg('md2nod', 'MD2NOD-4', mode='l4', port_id=-1)]), self.peers)
        self.B.lc.reload_cfg = lambda *x: None
        self.B.lc._permlinks.configure([link_cfg('md3nod', 'MD3NOD', mode='accept')])
        a.lc.reload_cfg = lambda *x: None       # TestSysopInterface: never the shared store
        engine = FakeL4Engine(self.wire, self.peers, 'MD3NOD', **kw)
        a.lc._port_handler.get_routing_engine.return_value = engine
        return a, engine

    def test_partner_without_us_in_its_list_is_explained(self):
        """ TNN on TEST01 (21.12.): a caller not in its partner list is a user, HOST is ignored """
        self.B.lc._permlinks.configure([])
        with self.assertLogs('', 'INFO') as logs:
            for _ in range(66):                             # the timeout, before the quick retry (5 s)
                self.tick()
        rows = self.A.lc.link_rows()
        self.assertEqual((rows[0]['state'], rows[0]['reason']), ('idle', 'timeout'))
        # the first timeout alone: only a note, the partner may just be starting (TestBBS r39)
        self.assertEqual([line for line in logs.output if 'no HOST answer' in line],
                         ['INFO:PoPT:Converse: host link md2nod: no HOST answer yet, trying again'])
        with self.assertLogs('', 'INFO') as logs:
            for _ in range(200):
                self.tick()
        hints = [line for line in logs.output if 'no HOST answer' in line]
        self.assertEqual(len(hints), 1)
        self.assertTrue(hints[0].startswith('WARNING'), hints[0])
        self.assertIn('(md1nod)', hints[0])
        # trusted host entry for TNN (interop test TEST02 21.12.): TNN only accepts, never dials
        self.assertIn("'/l + md1nod MD1NOD 254'", hints[0])

    def test_l4_faked_partner_call_is_a_user(self):
        """ Review R21: the partner call over a circuit from another node is no host link """
        a, engine = self._l4_station(origin='MD6XYZ')
        with self.assertLogs('', 'WARNING') as logs:
            for _ in range(4):
                self.tick()
                a.lc.tick()
                self.wire.pump()
        self.assertEqual(engine.calls, [('MD3NOD', 'MD2NOD-4')])
        self.assertEqual(self.B.lc.engine.link_items(), [])
        self.assertNotEqual([r['state'] for r in self.B.lc.link_rows() if r['name'] == 'md3nod'], ['up'])
        self.assertTrue(any('came another way' in line for line in logs.output))

    def test_l4_host_link(self):
        """ NET/ROM: the same handshake over a service circuit; users meet; loss and redial """
        a, engine = self._l4_station()
        for _ in range(4):
            self.tick()
            a.lc.tick()
            self.wire.pump()
        self.assertEqual(engine.calls, [('MD3NOD', 'MD2NOD-4')])
        self.assertEqual(a.dialed, [])                                  # no AX.25 connect
        self.assertTrue(a.lc.l4_available())
        self.assertEqual([r['no_l4'] for r in a.lc.link_rows()], [False])
        out = engine.handles[0].out
        self.assertEqual(out.frames[0], b'convers\r')
        self.assertTrue(out.frames[1].startswith(b'/\xff\x80HOST md3nod '))
        self.assertEqual([r['state'] for r in a.lc.link_rows()], ['up'])
        self.assertEqual([r['state'] for r in self.B.lc.link_rows() if r['name'] == 'md3nod'], ['up'])
        got = []
        self.B.lc.engine.login('ub', 'MD2BBB', got.append)
        a.lc.engine.login('ua', 'MD3AAA', [].append)
        self.wire.pump()
        got.clear()
        a.lc.engine.on_line('ua', b'via netrom')
        self.wire.pump()
        self.assertEqual(b''.join(got), b'<md3aaa>: via netrom\r')
        self.assertEqual(a.lc.open_links(port_id=0), [])               # no radio port: no port reinit
        # partner side ends the circuit
        self.B.incoming[-1].conn_disco()
        self.wire.pump()
        p = a.lc._permlinks.get('md2nod')
        self.assertEqual(p.state, 'idle')
        self.assertEqual(a.lc.engine.link_items(), [])
        self.clock.t += 10
        a.lc.tick()
        self.assertEqual(len(engine.calls), 2)                          # dialed again after 9 s

    def test_l4_no_route_and_early_end(self):
        a, engine = self._l4_station(result=(None, 'no route to MD2NOD'))
        a.lc.tick()
        row = a.lc.link_rows()[0]
        self.assertEqual((row['state'], row['reason']), ('idle', 'no route to MD2NOD'))
        self.assertEqual(a.lc._conn_peer, {})
        b, engine = self._l4_station(end_at_once=True)                  # ends before it returns
        b.lc.tick()
        self.wire.pump()
        self.assertEqual(b.lc.link_rows()[0]['state'], 'idle')
        self.assertEqual(engine.handles[0].closed, 1)                   # the returned circuit is closed
        self.assertEqual(b.lc._conn_peer, {})

    def test_l4_close_by_us(self):
        a, engine = self._l4_station()
        for _ in range(4):
            self.tick()
            a.lc.tick()
            self.wire.pump()
        a.lc.shutdown_links(None)
        self.wire.pump()
        self.assertEqual(engine.handles[0].closed, 1)
        self.assertEqual(a.lc.link_rows()[0]['state'], 'idle')
        self.assertEqual([r['state'] for r in self.B.lc.link_rows() if r['name'] == 'md3nod'], ['idle'])

    def test_l4_refused_send_closes_the_link(self):
        # NETROM>CONVERSE-4: send() is False with more than 16 KiB unacknowledged; a lost line
        # would break both hosts, so the circuit is closed; its end comes later from the routing
        from cli.converse_l4 import L4HostLink
        got, reasons = [], []
        lc = SimpleNamespace(link_line=lambda c, l: True, link_lost=lambda c: got.append('lost'),
                             note_close_reason=lambda c, r: reasons.append(r))
        link = L4HostLink(lc, 'MD2NOD')
        sent = []
        handle = SimpleNamespace(send=lambda d: sent.append(d) or len(sent) < 2,
                                 close=lambda: got.append('closed'))
        link.attach(handle)
        link.on_state('connected')
        self.assertTrue(link.send_data(b'one\r'))
        self.assertFalse(link.send_data(b'two\r'))
        self.assertFalse(link.send_data(b'three\r'))                  # nothing after the refusal
        self.assertEqual((sent, got, reasons), ([b'one\r', b'two\r'], ['closed'], ['send queue full']))
        link.on_state('disc')                                           # end from the routing
        self.assertEqual(got, ['closed', 'lost'])

    def test_l4_link_buffers_data_before_attach(self):
        from cli.converse_l4 import L4HostLink
        got = []
        lc = SimpleNamespace(link_line=lambda c, l: got.append(l) or True, link_lost=lambda c: got.append('lost'))
        link = L4HostLink(lc, 'MD2NOD')
        link.on_data(b'/\xff\x80PI')
        self.assertEqual(got, [])
        self.assertFalse(link.send_data(b'x'))                          # nothing to send on yet
        handle = SimpleNamespace(send=lambda d: True, close=lambda: got.append('closed'))
        link.attach(handle)
        link.on_data(b'NG\r')
        self.assertEqual(got, [b'/\xff\x80PING'])
        link.on_state('connected')
        self.assertEqual(link.l3_state_id, 5)
        link.conn_disco()
        link.conn_disco()
        link.on_state('down')
        self.assertEqual(got[1:], ['closed', 'lost'])                  # closed and lost only once
        self.assertEqual(link.l3_state_id, 0)
        self.assertFalse(link.send_data(b'x'))

    def test_nobody_answers(self):
        s = station('md3nod', self.wire, self.clock, cfg(host_links=[link_cfg('md9zzz', 'MD9ZZZ')]), {})
        s.lc.tick()
        conn = s.lc._permlinks.get('md9zzz').handle
        self.assertEqual(s.lc.link_rows()[0]['state'], 'connecting')
        conn.l3_state_id = 0
        conn.cleanup()                  # L2 gave up (N2)
        self.assertEqual(s.lc.link_rows()[0]['state'], 'idle')
        self.assertEqual(conn.sent, [])

    def test_shutdown_step(self):
        self.connect()
        step = self.A.coord.register.call_args[0][0]
        self.assertIsInstance(step, ConverseShutdownStep)
        self.assertEqual(step.pending(1), ['Converse link md2nod'])
        self.assertEqual(step.pending(2), [])
        step.begin(2)
        self.wire.pump()
        self.assertEqual(self.A.lc.link_rows()[0]['state'], 'up')
        step.begin(1)
        self.wire.pump()
        self.assertEqual(self.A.lc.link_rows()[0]['state'], 'idle')
        self.assertEqual(step.pending(1), [])

    def test_no_dialing_after_exit(self):
        self.connect()
        step = self.A.coord.register.call_args[0][0]
        step.begin(None)
        self.wire.pump()
        self.assertEqual(step.pending(None), [])
        self.tick(20)
        self.assertEqual(len(self.A.dialed), 1)

    def test_tnn_caller_sends_convers_and_host_in_one_frame(self):
        inc = FakeConn(self.wire, 'MD1NOD', 1)
        tnn = FakeConn(self.wire, 'MD2NOD', 1)
        inc.peer, tnn.peer = tnn, inc
        inc.l3_state_id = tnn.l3_state_id = 5
        inc.cli = NodeCLI(inc, self.B.lc)
        tnn.send_data(b'convers\r')
        tnn.send_data(b'/\xff\x80HOST md1nod 3.14t Admpun\r')
        self.wire.pump()
        self.assertEqual(len(tnn.frames), 1)
        self.assertEqual([l['state'] for l in self.B.lc.engine.link_items()], ['host'])
        self.assertTrue(tnn.cli is not None)

    def test_partner_prompt_is_not_part_of_host_line(self):
        """ Local AXIP test 2026-12-20: the node prompt (no CR) was glued to the HOST answer.
        connect() goes through it (the fake node sends a prompt); afterwards lines are not cut """
        self.connect()
        self.assertEqual([l['state'] for l in self.A.lc.engine.link_items()], ['host'])
        out = self.A.lc._permlinks.get('md2nod').handle
        self.assertTrue(out.cli.cli_exec(b'MD2NOD (12:01)>/\xff\x80PING 5\r') == '')
        self.wire.pump()
        self.assertFalse(any(f.startswith(b'/\xff\x80PONG ') for f in out.frames))   # after the handshake:
        # a line is taken as it is (review R17 NIT); only before /..HOST is a prompt cut off

    def test_prompt_before_host_on_the_accepting_side(self):
        conn = FakeConn(self.wire, 'MD1NOD', 1)
        conn.l3_state_id = 5
        self.assertTrue(self.B.lc.accept_host_link(conn))
        conn.cli.cli_exec(b'MD1NOD (12:00)>/\xff\x80HOST md1nod 3.14t Admpun\r')
        self.assertEqual([l['state'] for l in self.B.lc.engine.link_items()], ['host'])

    def test_partner_says_locked(self):
        self.tick(), self.tick()
        out = self.A.lc._permlinks.get('md2nod').handle
        self.B.incoming[0].send_data(b'Locked!\r')
        self.wire.pump()
        p = self.A.lc._permlinks.get('md2nod')
        self.assertEqual((p.state, p.reason), ('idle', 'locked by partner'))
        self.assertEqual(out.l3_state_id, 0)

    def test_loop_during_setup_locks(self):
        """ Review CONVERSE-8/1: 'loop detect' before the link was up must lock as well """
        self.tick(), self.tick()
        self.clock.t += 1
        self.A.lc.tick()                            # /..HOST sent, link not up yet
        out = self.A.lc._permlinks.get('md2nod').handle
        self.A.lc.engine.link_input(out, b'/\xff\x80HOST md1nod 3.14t Admpun')   # our own name
        self.wire.pump()
        p = self.A.lc._permlinks.get('md2nod')
        self.assertEqual((p.state, p.locked, p.reason), ('idle', True, 'loop detect'))
        self.tick(200)
        self.assertEqual(len(self.A.dialed), 1)

    def test_exit_closes_links_in_setup(self):
        """ Review CONVERSE-8/3 """
        s = station('md3nod', self.wire, self.clock, cfg(host_links=[link_cfg('md9zzz', 'MD9ZZZ')]), {})
        s.lc.tick()
        conn = s.lc._permlinks.get('md9zzz').handle
        step = s.coord.register.call_args[0][0]
        self.assertEqual(step.pending(None), ['Converse link md9zzz'])
        step.begin(None)
        self.wire.pump()
        self.assertEqual(conn.l3_state_id, 0)
        self.assertEqual(step.pending(None), [])

    def _links_table(self, lc, sysop, call='MD1VVV'):
        out = []
        lc._ensure_hostname()           # as add_participant does before a login
        lc.engine.login('viewer', call, out.append, sysop=sysop)
        self.wire.pump()
        out.clear()
        lc.engine.on_line('viewer', b'/links')
        return b''.join(out).decode('latin-1')

    def test_links_table_with_partners(self):
        """ V2c: /links like TNN disp_links, from the partner table; the way only for a sysop """
        out = self._links_table(self.A.lc, sysop=True)
        self.assertIn('Host      State        Quality Revision  Since NextTry Tries Queue    RX    TX\r', out)
        self.assertRegex(out, r'md2nod +Disconnected   ---  ')
        self.assertIn('(MD2NOD on port 1 via MD5DIG)\r', out)
        self.connect()
        out = self._links_table(self.A.lc, sysop=False)
        self.assertRegex(out, r'md2nod +Connected .* +0 +0K +0K\r')
        self.assertNotIn('MD5DIG', out)
        self.assertIn('(MD1NOD, accept only)', self._links_table(self.B.lc, sysop=True, call='MD2WWW'))

    def test_own_call_with_ssid(self):
        s = station('md3nod', self.wire, self.clock,
                    cfg(host_ssid=7, host_links=[link_cfg('md9zzz', 'MD9ZZZ')]), {})
        s.lc.tick()
        self.assertEqual(s.dialed[0][1], 'MD3NOD-7')



class TestSysopInterface(TestTransport):
    """ set_link/remove_link/enable_link/set_hostname/set_host_enabled/host_status (DEV-CLI CONV C/H/S) """

    def setUp(self):
        super().setUp()
        from cfg.converse_cfg import normalize_converse_cfg
        self.store = normalize_converse_cfg(cfg(host_links=[link_cfg('md2nod', 'MD2NOD', port_id=1,
                                                                      via=['MD5DIG'])]))
        self.saves = 0

        def get():
            return normalize_converse_cfg(self.store)

        def put(value):
            self.store = normalize_converse_cfg(value)

        def save():
            self.saves += 1
            return True
        for name, fn in (('get_converse_cfg', get), ('set_converse_cfg', put), ('request_save', save)):
            patcher = patch(f'cfg.popt_config.POPT_CFG.{name}', side_effect=fn)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_host_name_learned_and_stored(self):
        """ KOORDINATION>CONVERSE-21: partner named 'tnn' calls itself md2nod: taken over, stored,
        the link stays up; afterwards the name is fixed and another one is refused with a warning """
        self.store['host_links'] = [link_cfg('tnn', 'MD2NOD', port_id=1, via=['MD5DIG'])]
        self.A.lc.reload_cfg()
        with self.assertLogs('', 'INFO') as logs:
            self.connect()
            self.tick()
        self.assertEqual(self.store['host_links'][0]['host'], 'md2nod')
        self.assertTrue(any("calls itself 'md2nod', taken over" in line for line in logs.output))
        rows = self.A.lc.link_rows()
        self.assertEqual([(r['name'], r['state'], r['host']) for r in rows], [('tnn', 'up', 'md2nod')])
        # fixed now: the partner renamed (here: we expect another name) -> refused, both names logged
        self.assertTrue(self.A.lc.set_link(dict(link_cfg('tnn', 'MD2NOD', port_id=1, via=['MD5DIG']),
                                                host='md2xx'))[0])
        with self.assertLogs('', 'WARNING') as logs:
            for _ in range(6):
                self.tick()
        row = self.A.lc.link_rows()[0]
        self.assertEqual(row['reason'], 'wrong host: md2nod')
        warn = [line for line in logs.output if 'calls itself' in line]
        self.assertEqual(len(warn), 1)
        self.assertIn("'md2nod'", warn[0])
        self.assertIn("'md2xx'", warn[0])

    def test_learned_name_the_settings_cannot_keep(self):
        """ A name with characters the settings refuse is never stored (that would drop the partner) """
        self.A.lc._host_learned('md2nod', 'muster_stadt')
        with self.assertLogs('', 'WARNING') as logs:
            self.A.lc._store_learned()
        self.assertEqual([(l['name'], l['host']) for l in self.store['host_links']], [('md2nod', '')])
        self.assertTrue(any('cannot be stored' in line for line in logs.output))
        self.A.lc._host_learned('md2nod', 'musterstadt')
        self.A.lc._store_learned()
        self.assertEqual(self.store['host_links'][0]['host'], 'musterstadt')

    def test_hostname_command_of_the_sysop(self):
        """ /hostname in the converse (TNN): through set_hostname, stored like CONV H """
        class UserConn:                     # a local user: output goes through PRP
            def __init__(self, call):
                self.to_call_str, self.my_call_str, self.sent = call, 'MD1NOD', []

            def send_data(self, data, use_prp=True, **_kw):
                self.sent.append(bytes(data))
        sysop, user = UserConn('MD1SYS'), UserConn('MD1AAA')
        lc = self.A.lc
        self.assertTrue(lc.add_participant(sysop, sysop=True))
        self.assertTrue(lc.add_participant(user))
        out = lambda c: b''.join(c.sent).decode('latin-1')
        lc.on_line(user, b'/hostname md1abc')
        self.assertIn('You must be an operator', out(user))
        lc.on_line(sysop, b'/hostname md1abc')
        self.assertIn('changed to md1abc', out(sysop))
        self.assertEqual((self.store['hostname'], lc.engine.hostname), ('md1abc', 'md1abc'))
        self.connect()
        sysop.sent.clear()
        lc.on_line(sysop, b'/hostname md1xyz')
        self.assertIn('Not while host links are open', out(sysop))
        self.assertEqual(self.store['hostname'], 'md1abc')

    def test_set_link_validates_and_stores(self):
        lc = self.A.lc
        self.assertEqual(lc.set_link({'call': 'bad call', 'port_id': 0}), (False, 'bad entry'))
        self.assertEqual(lc.set_link({'name': 'md3nod', 'call': 'MD3NOD', 'mode': 'accept'}), (True, 'md3nod'))
        self.assertEqual([l['name'] for l in self.store['host_links']], ['md2nod', 'md3nod'])
        self.assertEqual([r['name'] for r in lc.link_rows()], ['md2nod', 'md3nod'])
        self.assertEqual(self.saves, 1)
        for i in range(8):
            self.assertTrue(lc.set_link({'call': f'MD{i}X', 'mode': 'accept'})[0])
        self.assertEqual(lc.set_link({'call': 'MD9Y', 'mode': 'accept'}), (False, 'max 10 links'))

    def test_change_redials_with_new_route(self):
        self.connect()
        old = self.A.lc._permlinks.get('md2nod').handle
        self.assertEqual(self.A.lc.set_link(link_cfg('md2nod', 'MD2NOD', port_id=1)), (True, 'md2nod'))
        self.wire.pump()
        self.assertEqual(old.l3_state_id, 0)
        self.tick()
        self.assertEqual(self.A.dialed[-1][2], [])                  # without the digi now

    def test_remove_and_switch_off_close_the_link(self):
        self.connect()
        out = self.A.lc._permlinks.get('md2nod').handle
        self.assertEqual(self.A.lc.enable_link('md2nod', False), (True, 'md2nod'))
        self.wire.pump()
        self.assertEqual(out.l3_state_id, 0)
        self.tick(20)
        self.assertEqual(len(self.A.dialed), 1)                     # off: not dialed
        self.assertEqual(self.A.lc.link_rows()[0]['state'], 'off')
        self.assertEqual(self.A.lc.set_link({'name': 'md2nod', 'call': 'MD2NOD', 'port_id': 2})[0], True)
        self.assertFalse(self.store['host_links'][0]['enabled'])    # 'enabled' kept on change
        self.assertEqual(self.A.lc.remove_link('MD2NOD-5'), (True, 'md2nod'))     # TNN: by call
        self.assertEqual(self.A.lc.link_rows(), [])
        self.assertEqual(self.A.lc.remove_link('md2nod'), (False, 'unknown name'))
        self.assertEqual(self.A.lc.enable_link('xx', True), (False, 'unknown name'))

    def test_master_switch(self):
        self.connect()
        out = self.A.lc._permlinks.get('md2nod').handle
        self.assertEqual(self.A.lc.set_host_enabled(False), (True, 'off'))
        self.wire.pump()
        self.assertEqual(out.l3_state_id, 0)
        self.assertFalse(self.A.lc.host_status()['enabled'])
        self.tick(20)
        self.assertEqual(len(self.A.dialed), 1)
        self.assertEqual(self.A.lc.set_host_enabled(True), (True, 'on'))
        self.tick()
        self.assertEqual(len(self.A.dialed), 2)

    def test_hostname(self):
        lc = self.A.lc
        self.assertEqual(lc.set_hostname('ab'), (False, 'bad name'))
        self.assertEqual(lc.set_hostname('cb0xyz'), (True, 'cb0xyz'))
        self.assertEqual(self.store['hostname'], 'cb0xyz')
        self.assertEqual(lc.host_status()['hostname'], 'cb0xyz')
        self.assertEqual(lc.set_hostname('-'), (True, 'md1nod'))   # node call again
        self.tick(), self.tick()
        self.assertEqual(lc.set_hostname('other'), (False, 'links open'))

    def test_rows_show_off(self):
        """ Review CONVERSE-9: a switched off partner is 'off', also with the master switch off """
        lc = self.A.lc
        self.assertEqual([(r['state'], r['enabled']) for r in lc.link_rows()], [('idle', True)])
        lc.enable_link('md2nod', False)
        row = lc.link_rows()[0]
        self.assertEqual((row['state'], row['enabled'], row['next_try']), ('off', False, None))
        lc.enable_link('md2nod', True)
        lc.set_host_enabled(False)
        self.assertEqual([(r['name'], r['state'], r['enabled']) for r in lc.link_rows()],
                         [('md2nod', 'off', True)])
        self.tick(20)
        self.assertEqual(self.A.dialed, [])
        self.assertFalse(lc.accept_host_link(FakeConn(self.wire, 'MD2NOD')))    # master off: a user

    def test_hostname_from_settings(self):
        """ Review CONVERSE-9: '' in the settings means node call again; no change while links are open """
        lc = self.A.lc
        lc.set_hostname('cb0xyz')
        self.store['hostname'] = ''
        lc.reload_cfg()
        self.assertEqual(lc.engine.hostname, 'md1nod')         # Review CONVERSE-10: never empty
        self.connect()
        self.store['hostname'] = 'other'
        lc.reload_cfg()
        self.assertEqual(lc.engine.hostname, 'md1nod')
        self.store['hostname'] = ''
        lc.reload_cfg()
        self.assertEqual(lc.engine.hostname, 'md1nod')

    def test_status(self):
        self.connect()
        self.assertEqual(self.A.lc.host_status(), {'state': 'up', 'active': 1, 'reason': '',
                                                   'enabled': True, 'hostname': 'md1nod', 'ssid': 0,
                                                   'station': '', 'own_call': 'MD1NOD',
                                                   'links': 1, 'up': 1, 'locked': 0, 'since': None,
                                                   'trace': False})
        self.assertEqual(self.A.lc.restart_links(), (True, 'restarted'))

    def test_summary_state(self):
        """ One word for the settings tab and the system schema (user report R23) """
        self.assertEqual(self.A.lc.host_status()['state'], 'connecting')      # first try not yet made
        self.tick()
        self.assertEqual(self.A.lc.host_status()['state'], 'connecting')
        self.connect()
        self.assertEqual(self.A.lc.host_status()['state'], 'up')
        self.A.lc._permlinks.get('md2nod').handle.conn_disco()
        self.wire.pump()
        status = self.A.lc.host_status()
        self.assertEqual((status['state'], status['up'], status['active']), ('error', 0, 1))
        self.assertTrue(status['reason'])
        self.A.lc._host_enabled = False
        self.assertEqual(self.A.lc.host_status()['state'], 'off')
        self.A.lc._host_enabled = True
        self.A.lc._permlinks.configure([link_cfg('md2nod', 'MD2NOD', port_id=1, enabled=False)])
        self.assertEqual(self.A.lc.host_status()['state'], 'none')

    def test_conditions_for_the_status_hub(self):
        """ KOORDINATION>CONVERSE-27: the host link problems as conditions (provider 'converse' of the
        status hub, DEV-Statistik): stable key while the problem lasts, gone when it is solved """
        lc = self.A.lc
        keys = lambda: [c['key'] for c in lc.conditions() if c['severity'] != 'info']
        self.assertEqual(keys(), [])                    # not up yet, but not long enough
        self.connect()
        self.assertEqual([c['key'] for c in lc.conditions()], ['learned:md2nod'])     # name taken (info)
        self.assertEqual((keys(), lc.host_status()['since']), ([], None))
        self.B.lc._host_enabled = False                 # the partner stops answering
        lc._permlinks.get('md2nod').handle.conn_disco()
        self.wire.pump()
        self.tick()
        since = lc.host_status()['since']
        self.assertIsNotNone(since)
        self.tick(100)
        self.assertEqual(keys(), [])
        for _ in range(25):
            self.tick(10)
        conds = [c for c in lc.conditions() if c['severity'] != 'info']
        self.assertEqual([(c['key'], c['title_key'], c['severity'], c['entity_id'], c['since'], c['view'])
                          for c in conds],
                         [('down:md2nod', 'cv_cond_down', 'warn', 'md2nod', since, ('converse_settings', 'md2nod'))])
        self.assertEqual(conds[0]['params'][0], 'md2nod')
        self.assertEqual(lc.host_status()['since'], since)
        lc._host_enabled = False
        self.assertEqual([(c['key'], c['params']) for c in lc.conditions()], [('master_off', (1,))])
        lc._host_enabled = True
        self.B.lc._host_enabled = True
        for _ in range(40):
            self.tick(10)
        self.assertEqual((keys(), lc.host_status()['since']), ([], None))     # up again: gone

    def test_conditions_name_learned_then_refused(self):
        """ info while a learned name is new; a fixed other name: warning with both names """
        self.store['host_links'] = [link_cfg('tnn', 'MD2NOD', port_id=1, via=['MD5DIG'])]
        self.A.lc.reload_cfg()
        self.connect()
        self.tick()
        conds = self.A.lc.conditions()
        self.assertEqual([(c['key'], c['severity'], c['params']) for c in conds],
                         [('learned:tnn', 'info', ('tnn', 'md2nod'))])
        self.tick(700)
        self.assertEqual(self.A.lc.conditions(), [])
        self.A.lc.set_link(dict(link_cfg('tnn', 'MD2NOD', port_id=1, via=['MD5DIG']), host='md2xx'))
        for _ in range(6):
            self.tick()
        conds = self.A.lc.conditions()
        self.assertEqual([(c['key'], c['title_key'], c['params']) for c in conds],
                         [('wrong_host:tnn', 'cv_cond_wrong_host', ('tnn', 'md2nod'))])


class TestConditionsMatrix(TestTransport):
    """ Test matrix of LocalConverse.conditions(), the 'converse' provider of the status hub
    (KOORDINATION>CONVERSE-27, preparation of round 26). A = md1nod calls B = md2nod (l2).

    case                                     expected conditions of A
    ---------------------------------------  ------------------------------------------------
    up                                       none (only 'learned' info after the 1st link)
    link lost, back within DOWN_GRACE        none; host_status since None once up again
    link lost longer                         down:md2nod, key and since stable while it lasts
    rebuilt, lost again                      down:md2nod again with a new since
    two partners announce the same host      host_in_use:<second>; the first stays clean
    master switch off                        only master_off (no down/wrong host), none
                                             without an active partner; gone when on again
    partner switched off (enabled False)     never a condition, also when down
    no node call                             no_call
    NET/ROM partner, no NET/ROM service      no_l4:<partner> at once (no grace)
    loop detected                            locked:<partner>
    'accept' partner never comes (side B)    down:<partner> after DOWN_GRACE
    always                                   keys unique; every field present
    """

    FIELDS = {'key', 'title_key', 'params', 'severity', 'entity_id', 'since', 'view'}

    def problems(self, lc=None):
        conds = (lc or self.A.lc).conditions()
        for c in conds:
            self.assertEqual(set(c), self.FIELDS)
            self.assertIn(c['severity'], ('info', 'warn', 'alarm'))
        keys = [c['key'] for c in conds]
        self.assertEqual(len(keys), len(set(keys)), keys)
        return {c['key']: c for c in conds if c['severity'] != 'info'}

    def lose_link(self):
        self.A.lc._permlinks.get('md2nod').handle.conn_disco()
        self.wire.pump()

    def wait(self, seconds, step=10):
        for _ in range(int(seconds // step)):
            self.tick(step)

    def test_up_and_short_loss(self):
        self.connect()
        self.assertEqual(self.problems(), {})
        self.lose_link()
        self.tick()
        self.assertEqual(self.problems(), {})               # within the grace time
        self.assertIsNotNone(self.A.lc.host_status()['since'])
        self.wait(60)                                       # redialed after a few seconds
        self.assertEqual(self.A.lc.link_rows()[0]['state'], 'up')
        self.assertEqual((self.problems(), self.A.lc.host_status()['since']), ({}, None))

    def test_long_loss_stable_key_then_new_since(self):
        self.connect()
        self.B.lc._host_enabled = False                     # the partner refuses for a while
        self.lose_link()
        self.tick()
        self.wait(pl_grace() + 10)
        first = self.problems()
        self.assertEqual(list(first), ['down:md2nod'])
        self.wait(120)
        again = self.problems()
        self.assertEqual(again['down:md2nod']['since'], first['down:md2nod']['since'])   # stable
        self.B.lc._host_enabled = True
        self.wait(400)                                      # back off: next try within minutes
        self.assertEqual(self.problems(), {})
        self.B.lc._host_enabled = False
        self.lose_link()
        self.tick()
        self.wait(pl_grace() + 10)
        self.assertGreater(self.problems()['down:md2nod']['since'], first['down:md2nod']['since'])

    def test_two_partners_announce_the_same_host(self):
        self.C = station('md3nod', self.wire, self.clock,
                         cfg(hostname='md2nod', host_links=[link_cfg('md1nod', 'MD1NOD', mode='accept', port_id=1)]),
                         self.peers)
        self.A.lc._permlinks.configure([link_cfg('md2nod', 'MD2NOD', port_id=1, via=['MD5DIG']),
                                        link_cfg('md3nod', 'MD3NOD', port_id=1)])
        for _ in range(6):
            self.tick()
            self.C.lc.tick()
        problems = self.problems()
        self.assertEqual(list(problems), ['host_in_use:md3nod'])
        self.assertEqual(problems['host_in_use:md3nod']['params'], ('md3nod', 'md2nod'))
        self.assertEqual({r['name']: r['state'] for r in self.A.lc.link_rows()}['md2nod'], 'up')

    def test_master_switch_off(self):
        self.connect()
        self.lose_link()
        self.A.lc._host_enabled = False
        self.wait(pl_grace() + 10)
        self.assertEqual(list(self.problems()), ['master_off'])
        self.A.lc._permlinks.configure([link_cfg('md2nod', 'MD2NOD', port_id=1, enabled=False)])
        self.assertEqual(self.problems(), {})               # nothing active: nothing to say
        self.A.lc._permlinks.configure([link_cfg('md2nod', 'MD2NOD', port_id=1, via=['MD5DIG'])])
        self.A.lc._host_enabled = True
        self.assertNotIn('master_off', self.problems())

    def test_partner_switched_off_is_never_a_condition(self):
        self.A.lc._permlinks.configure([link_cfg('md2nod', 'MD2NOD', port_id=1, enabled=False)])
        self.wait(pl_grace() + 60)
        self.assertEqual(self.problems(), {})

    def test_no_node_call(self):
        self.A.lc._node_call = lambda: ''
        self.assertIn('no_call', self.problems())

    def test_netrom_partner_without_service(self):
        self.A.lc._permlinks.configure([link_cfg('md2nod', 'MD2NOD', mode='l4', port_id=-1)])
        self.tick()
        self.assertEqual(list(self.problems()), ['no_l4:md2nod'])

    def test_loop_locks_the_partner(self):
        self.connect()
        p = self.A.lc._permlinks.get('md2nod')
        self.A.lc._permlinks.down(p, pl.LOOP_REASON)
        self.tick()
        self.assertEqual(list(self.problems()), ['locked:md2nod'])

    def test_accept_partner_that_never_comes(self):
        self.A.lc._host_enabled = False                     # A never calls B
        self.wait(pl_grace() + 10)
        self.assertEqual(list(self.problems(self.B.lc)), ['down:md1nod'])


def pl_grace():
    from cli.LocalConverse import DOWN_GRACE
    return DOWN_GRACE


class TestStateLog(unittest.TestCase):
    """ User report R23: a partner was active, the master switch off - and the log said nothing """

    def setUp(self):
        patcher = patch('cli.cli_main.cliMain.DefaultCLI.__init__', lambda self, conn: None)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.wire = Wire()
        self.clock = Clock()

    def test_master_off_with_active_partner_is_logged(self):
        with self.assertLogs('', 'INFO') as logs:
            station('md3nod', self.wire, self.clock,
                    cfg(host_enabled=False, host_links=[link_cfg('md9zzz', 'MD9ZZZ', mode='l4', port_id=-1)]), {})
        text = '\n'.join(logs.output)
        self.assertIn('host links off, 1 of 1 partners active', text)
        self.assertIn('WARNING', text)
        self.assertIn('master switch', text)

    def test_state_line_without_warning(self):
        with self.assertLogs('', 'INFO') as logs:
            station('md3nod', self.wire, self.clock, cfg(host_links=[link_cfg('md9zzz', 'MD9ZZZ')]), {})
        self.assertTrue(any('host links on, 1 of 1 partners active' in line for line in logs.output))
        self.assertFalse(any(line.startswith('WARNING') for line in logs.output))

    def test_no_node_call_is_logged_once(self):
        s = station('md3nod', self.wire, self.clock, cfg(host_links=[link_cfg('md9zzz', 'MD9ZZZ')]), {})
        s.lc._own_call = lambda: ''
        with self.assertLogs('', 'WARNING') as logs:
            for _ in range(3):
                s.lc._permlinks.get('md9zzz').retrytime = 0
                s.lc.tick()
        self.assertEqual(sum('not dialed: no node call' in line for line in logs.output), 1)

    def test_core_start_before_the_routing_engine(self):
        """ Live 2.127.41: LocalConverse is built before the routing engine (PoPTCore.__init__);
        get_routing_engine() then raises AttributeError. No warning, no provisional host name:
        the node call of the routing is taken once it is there """
        class Core:
            def get_routing_engine(self):
                return self._routing_engine           # not built yet: AttributeError
        core = Core()
        with self.assertLogs('', 'INFO') as logs, \
                patch('cfg.popt_config.POPT_CFG.get_converse_cfg',
                      return_value=cfg(host_links=[link_cfg('md9zzz', 'MD9ZZZ')])), \
                patch('cfg.popt_config.POPT_CFG.get_stat_CFGs_by_typ', return_value=['MD8STA']):
            lc = LocalConverse(core, clock=self.clock)
            logging.getLogger('').info('marker')
        self.assertEqual([line for line in logs.output if 'WARNING' in line or 'host links' in line], [])
        self.assertEqual(lc.engine.hostname, '')      # not the NODE station as a stand-in
        core._routing_engine = SimpleNamespace(node_call='MD7NOD')
        core.connection_manager = MagicMock()
        with self.assertLogs('', 'INFO') as logs:
            lc.tick()
        self.assertEqual(lc.engine.hostname, 'md7nod')
        self.assertEqual(sum('host links on, 1 of 1 partners active' in line for line in logs.output), 1)
        self.assertFalse(any(line.startswith('WARNING') and 'node call' in line for line in logs.output))


if __name__ == '__main__':
    unittest.main()
