"""
Local interlink (user decision N18, 2026-12-19): a user in the CLI of one PoPT station connects
to another PoPT station of this host (node 'BBS', BBS 'NODE') without L3/L4 and without any
frame on a port. At most 3 local hops, no station twice; '*** Reconnected to' on the way back.
"""
import logging
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from classes.CLbuffers import ByteArrayBuffer
from cfg.popt_config import POPT_CFG
from ax25.ax25_netrom.l4_session import NetRomL4Session
from ax25.ax25_netrom.local_link import LocalLinkSession
from core.routing import local_link

STATIONS = {
    'MD1NOD': dict(stat_parm_cli='NODE'),
    'MD2BOX': dict(stat_parm_cli='BOX'),
    'MD3AAA': dict(stat_parm_cli='USER'),
    'MD3BBB': dict(stat_parm_cli='USER'),
    'MD3CCC': dict(stat_parm_cli='USER'),
    'MD4NOC': dict(stat_parm_cli='NO-CLI'),
    'MD5OFF': dict(stat_parm_cli='USER'),
}
ROUTING = dict(local=[dict(call='MD2BOX', alias='BBS'), dict(call='MD5OFF', alias='OFF', enabled=False),
                      dict(call='MD3AAA', alias='AAA', hidden=True)])
USER = 'MD9USR'


class FakeCLI:
    def __init__(self, conn):
        self.conn = conn
        self.state = 1
        self.inp = b''
        self._StateManager = SimpleNamespace(state_exec=lambda: f'CTEXT {conn.my_call_str}\r')

    def change_cli_state(self, state=1):
        self.state = int(state)

    def send_output(self, text, env_vars=False):
        self.conn.send_data(text.encode() if isinstance(text, str) else bytes(text))

    def send_prompt(self):
        self.conn.send_data(f'{self.conn.my_call_str}>'.encode())

    def cli_exec(self, inp=b''):
        self.inp += bytes(inp)

    def cli_cron(self):
        return


class FakeUser:
    """The user's AX.25 connection to a station CLI (AX25Conn link side)."""

    def __init__(self, my_call='MD1NOD', to_call=USER):
        self.my_call_str = my_call
        self.to_call_str = to_call
        self.port_id = 0
        self.tx_buf_rawData = ByteArrayBuffer()
        self.LINK_rx_buff = ByteArrayBuffer()
        self.LINK_Connection = None
        self.is_link = False
        self.out = b''
        self.cli = FakeCLI(self)

    def send_data(self, data, **_kw):
        self.tx_buf_rawData.buffer_write(bytes(data))

    def types(self, data: bytes):               # AX25Conn._process_recv_data()
        if self.is_link:
            self.LINK_rx_buff.buffer_write(data)
        self.cli.cli_exec(data)

    def crone(self):                            # AX25Conn._link_crone() + TX on the port
        if self.is_link and self.LINK_Connection is not None:
            self.LINK_Connection.tx_buf_rawData.buffer_write(self.LINK_rx_buff.buffer_flush())
            self.tx_buf_rawData.buffer_write(self.LINK_Connection.LINK_rx_buff.buffer_flush())
        self.out += bytes(self.tx_buf_rawData.buffer_flush())

    def del_link(self):
        self.LINK_Connection = None
        self.is_link = False

    def clear_tx_buff(self):                    # cli_conn_cleanup() calls it (DEV-CLI smoke test)
        self.tx_buf_rawData.buffer_clear()

    def disconnect(self):                       # AX25Conn.link_disco() when the user leaves
        if self.is_link and self.LINK_Connection is not None:
            self.LINK_Connection.conn_disco()
        self.del_link()


class TestLocalLink(unittest.TestCase):
    def setUp(self):
        patches = [
            mock.patch.object(POPT_CFG, 'get_stat_CFGs', lambda: dict(STATIONS)),
            mock.patch.object(POPT_CFG, 'get_routing_cfg', lambda: dict(ROUTING)),
            mock.patch.object(NetRomL4Session, '_init_cli', lambda s: setattr(s, 'cli', FakeCLI(s))),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.popt = mock.MagicMock()
        self.channels = []
        self.ended = []
        self.cm = SimpleNamespace(
            l4_sessions={}, del_link=lambda uid: None, end_connection=self.ended.append,
            insert_new_connection_PH=lambda new_conn, ind=1, is_service=False: self.channels.append(new_conn),
            accept_new_connection=lambda conn: None)
        self.popt.connection_manager = self.cm
        self.popt.userDB = SimpleNamespace(get_entry=lambda c, add_new=True: None)
        self.popt.get_gui = lambda: None
        # the whole test runs as the core thread (run_core = engine.core_task): session requests
        # (D6 request_*) are done at once, like in the real core thread
        self.eng = SimpleNamespace(node_call='MD1NOD', alias='POPTNO', popt=self.popt, in_core_thread=lambda: True,
                                   post_session_call=lambda *a, **k: self.fail('queued from the core thread'))
        self.popt.get_routing_engine = lambda: self.eng
        self.user = FakeUser()

    def run_core(self, rounds=8):
        for _ in range(rounds):
            for s in list(self.cm.l4_sessions.values()):      # engine.core_task()
                if not s.is_disco():
                    s.cron()
            self.user.crone()

    def connect(self, dest, conn=None):
        return local_link.connect(self.eng, conn or self.user, dest)

    def target_of(self, uplink):
        return uplink._wire

    # ---------------------------------------------------------------- targets
    def test_station_list(self):
        sts = {s['call']: s for s in local_link.local_stations(POPT_CFG, ROUTING, 'MD1NOD', 'POPTNO')}
        self.assertEqual(sts['MD1NOD']['alias'], 'POPTNO')       # node alias
        self.assertEqual(sts['MD2BOX']['alias'], 'BBS')
        self.assertTrue(sts['MD3AAA']['hidden'])
        self.assertFalse(sts['MD5OFF']['enabled'])
        self.assertEqual(sts['MD3BBB']['alias'], '')             # not in the routing list: still a target
        find = local_link.find_station
        stations = list(sts.values())
        self.assertEqual(find(stations, 'bbs')['call'], 'MD2BOX')
        self.assertEqual(find(stations, 'MD2BOX-0')['call'], 'MD2BOX')
        self.assertIsNone(find(stations, 'BB'))                  # no abbreviation
        twice = stations + [dict(call='MD7BOX', alias='BBS', cli='BOX', hidden=False, enabled=True)]
        self.assertIsNone(find(twice, 'BBS'))                    # ambiguous alias

    def test_not_a_local_station(self):
        self.assertEqual(self.connect('MD8XYZ'), (None, ''))
        self.assertEqual(self.connect('NODES'), (None, ''))

    # ---------------------------------------------------------------- node -> BBS
    def test_node_to_bbs_and_back(self):
        uplink, err = self.connect('BBS')
        self.assertEqual(err, '')
        self.assertIsInstance(uplink, LocalLinkSession)
        self.user.cli.change_cli_state(4)                        # CLI: waiting for the link
        target = self.target_of(uplink)
        self.assertEqual((target.my_call_str, target.to_call_str), ('MD2BOX', USER))
        self.assertEqual(target.via_calls, ['MD1NOD'])
        self.assertEqual(target.port_id, 0)                      # port of the user connection
        self.assertEqual(self.channels, [target])
        self.run_core()
        out = self.user.out.decode()
        self.assertIn('*** Connected to BBS:MD2BOX', out)
        self.assertLess(out.index('Connected to'), out.index('CTEXT MD2BOX'))
        self.assertEqual(self.user.cli.state, 5)
        # user -> BBS CLI, BBS -> user
        self.user.types(b'L\r')
        self.run_core()
        self.assertEqual(target.cli.inp, b'L\r')
        self.assertEqual(self.user.cli.inp, b'L\r')              # node CLI in state 5 sees it too (as AX25Conn)
        target.send_data(b'no mail\r')
        self.run_core()
        self.assertTrue(self.user.out.endswith(b'no mail\r'))
        # BBS 'B': last text, then back to the node
        self.user.out = b''
        target.send_data(b'73\r')
        target.conn_disco()
        self.run_core()
        out = self.user.out.decode()
        self.assertIn('73\r', out)
        self.assertIn('*** Reconnected to POPTNO:MD1NOD', out)
        self.assertLess(out.index('73'), out.index('Reconnected'))
        self.assertTrue(out.endswith('MD1NOD>'))
        self.assertEqual(self.user.cli.state, 1)
        self.assertFalse(self.user.is_link)
        self.assertEqual(self.cm.l4_sessions, {})
        self.assertTrue(uplink.is_disco() and target.is_disco())
        self.assertEqual(self.popt.port_manager.mock_calls, [])  # no frame on a port

    def test_user_leaves(self):
        uplink, _ = self.connect('MD2BOX')
        target = self.target_of(uplink)
        self.run_core()
        self.user.out = b''
        self.user.disconnect()
        self.run_core()
        self.assertTrue(target.is_disco())
        self.assertNotIn(b'Reconnected', self.user.out)
        self.assertEqual(self.cm.l4_sessions, {})
        self.assertIn(target, self.ended)

    # ---------------------------------------------------------------- refusals
    def test_refused(self):
        self.assertEqual(self.connect('OFF'), (None, '*** Failure with OFF:MD5OFF'))
        self.assertEqual(self.connect('MD4NOC'), (None, '*** Failure with MD4NOC'))
        self.assertEqual(self.connect('POPTNO'), (None, '*** Failure with POPTNO:MD1NOD'))   # own station
        self.connect('BBS')
        self.assertEqual(self.connect('AAA')[1], '*** Failure with AAA:MD3AAA')        # already linked
        self.assertEqual(len(self.cm.l4_sessions), 2)

    # ---------------------------------------------------------------- chains
    def test_bbs_on_to_another_station_and_back(self):
        up1, _ = self.connect('BBS')
        bbs = self.target_of(up1)
        self.run_core()
        self.assertEqual(self.connect('POPTNO', bbs), (None, '*** Failure with POPTNO:MD1NOD'))  # loop
        up2, err = self.connect('MD3BBB', bbs)
        self.assertEqual(err, '')
        bbs.cli.change_cli_state(4)
        st2 = self.target_of(up2)
        self.assertEqual(st2.local_chain, ('MD1NOD', 'MD2BOX', 'MD3BBB'))
        self.assertEqual(st2.via_calls, ['MD2BOX'])
        self.run_core()
        self.assertIn(b'CTEXT MD3BBB', self.user.out)
        self.user.types(b'hello\r')
        self.run_core()
        self.assertEqual(st2.cli.inp, b'hello\r')
        st2.send_data(b'answer\r')
        self.run_core()
        self.assertTrue(self.user.out.endswith(b'answer\r'))
        # MD3BBB ends: back into the BBS, still linked to the node user
        st2.conn_disco()
        self.run_core()
        self.assertIn(b'*** Reconnected to BBS:MD2BOX', self.user.out)
        self.assertTrue(self.user.out.endswith(b'MD2BOX>'))
        self.assertFalse(bbs.is_disco())
        self.assertEqual(bbs.cli.state, 1)
        self.assertTrue(self.user.is_link)

    def test_user_leaves_whole_chain(self):
        up1, _ = self.connect('BBS')
        bbs = self.target_of(up1)
        up2, _ = self.connect('MD3BBB', bbs)
        st2 = self.target_of(up2)
        self.run_core()
        self.user.disconnect()
        self.run_core()
        self.assertTrue(bbs.is_disco() and st2.is_disco(), self._chain_state(up1=up1, bbs=bbs, up2=up2, st2=st2))
        self.assertEqual(self.cm.l4_sessions, {}, self._chain_state(up1=up1, bbs=bbs, up2=up2, st2=st2))

    def _chain_state(self, **sessions):
        """ Testwache (flake R71 03:20, KOORDINATION): the state of every session of the chain, for the message
        of a failed assertion - which side did not end and why """
        def one(s):
            wire = getattr(s, '_wire', None)
            link = getattr(s, 'LINK_Connection', None)
            out = {k: getattr(s, k, '?') for k in ('uid', 'my_call_str', 'to_call_str', 'cli_uplink', 'is_link',
                                                  '_disconnected', '_wire_end', 'onward_detect', '_onward_taken')}
            out.update({
                'wire_uid': getattr(wire, 'uid', None), 'wire_end': getattr(wire, '_wire_end', None),
                'wire_disco': wire.is_disco() if wire is not None else None,
                'link': getattr(link, 'uid', type(link).__name__ if link is not None else None),
                'cli_state': getattr(getattr(s, 'cli', None), 'state', '?'),
                'rx_buf': len(getattr(getattr(s, '_wire_rx', None), 'buffer', b'') or b'')
                if hasattr(getattr(s, '_wire_rx', None), 'buffer') else '?'})
            return out
        lines = [f'{name}: {one(s)}' for name, s in sessions.items()]
        lines.append(f'l4_sessions: {sorted(map(str, self.cm.l4_sessions))}')
        lines.append(f'ended: {[getattr(e, "uid", e) for e in self.ended]}')
        lines.append(f'user: disco={getattr(self.user, "is_disco", lambda: "?")()} is_link='
                     f'{getattr(self.user, "is_link", "?")} out_tail={bytes(self.user.out[-80:])!r}')
        return '\n'.join(lines)

    def test_at_most_three_hops(self):
        conn = self.user
        for dest in ('MD3AAA', 'MD3BBB', 'MD3CCC'):
            up, err = self.connect(dest, conn)
            self.assertEqual(err, '', dest)
            conn = self.target_of(up)
        self.assertEqual(conn.local_chain, ('MD1NOD', 'MD3AAA', 'MD3BBB', 'MD3CCC'))
        self.assertEqual(self.connect('BBS', conn), (None, '*** Failure with BBS:MD2BOX'))

    # ---------------------------------------------------------------- CLI 'USER' (engine.user_rows)
    def test_user_rows(self):
        from tests.test_routing_sim import make_engine
        from ax25.ax25_netrom.l4 import CONNECTED, LINK_SETUP
        eng = make_engine('MD1NOD', 'POPTNO', [])
        eng.popt = self.popt
        up1, _ = self.connect('BBS')
        up2, _ = self.connect('AAA', self.target_of(up1))
        cir = eng.l4.circuits[3]
        cir.state, cir.l3node, cir.user_call, cir.window = CONNECTED, 'MD6FAR', 'MD9ABC', 4
        cir.txq = [[b'x', False, 0, 0, 0]]
        cir.srtt = 250
        cir.session = 'S'
        eng.l4.circuits[4].state = LINK_SETUP
        rows = eng.user_rows()
        l4 = [r for r in rows if r['kind'] == 'l4']
        self.assertEqual([r['st'] for r in l4], ['CON', 'SET'])
        r = l4[0]
        self.assertEqual((r['node'], r['user'], r['win'], r['tx'], r['rx'], r['rtt'], r['session']),
                         ('MD6FAR', 'MD9ABC', 4, 1, 0, 2.5, 'S'))
        loc = {r['node']: r for r in rows if r['kind'] == 'local'}
        self.assertEqual(set(loc), {'BBS:MD2BOX', 'AAA:MD3AAA'})          # user sides only
        self.assertIs(loc['BBS:MD2BOX']['session'], up1)
        self.assertEqual(loc['BBS:MD2BOX']['user'], USER)
        self.assertEqual(loc['BBS:MD2BOX']['chain'], ('MD1NOD', 'MD2BOX'))
        self.assertEqual(loc['AAA:MD3AAA']['chain'], ('MD1NOD', 'MD2BOX', 'MD3AAA'))
        self.assertTrue(loc['AAA:MD3AAA']['hidden'])
        self.assertIsNone(loc['BBS:MD2BOX']['win'])
        self.assertEqual(self.popt.port_manager.mock_calls, [])

    def test_user_rows_survive_a_broken_local_link(self):
        from tests.test_routing_sim import make_engine
        from ax25.ax25_netrom.l4 import CONNECTED
        eng = make_engine('MD1NOD', 'POPTNO', [])
        eng.popt = self.popt
        up1, _ = self.connect('BBS')
        up1.is_disco = mock.Mock(side_effect=RuntimeError('broken'))
        disabled = logging.root.manager.disable     # logging on, whatever an earlier test left behind
        logging.disable(logging.NOTSET)
        self.addCleanup(logging.disable, disabled)
        cir = eng.l4.circuits[3]
        cir.state, cir.l3node, cir.user_call = CONNECTED, 'MD6FAR', 'MD9ABC'
        with self.assertLogs(level='ERROR') as logs:
            rows = eng.user_rows()
            eng.user_rows()                     # same cause: logged once only
        self.assertEqual([r['kind'] for r in rows], ['l4'])
        self.assertEqual(len(logs.records), 1)


    def test_circuit_snapshot_names_the_linked_connection(self):
        from ax25.ax25_netrom.l4 import Circuit
        cir = Circuit(0)
        self.assertEqual((cir.snapshot()['session'], cir.snapshot()['link']), ('', ''))
        cir.session = SimpleNamespace(uid='NR-1', LINK_Connection=SimpleNamespace(uid='C7'))
        self.assertEqual((cir.snapshot()['session'], cir.snapshot()['link']), ('NR-1', 'C7'))


class TestEngineApi(unittest.TestCase):
    def test_engine_local_stations_without_routing(self):
        from core.routing.engine import RoutingEngine
        with mock.patch.object(POPT_CFG, 'get_stat_CFGs', lambda: dict(STATIONS)), \
                mock.patch.object(POPT_CFG, 'get_routing_cfg', lambda: dict(ROUTING)):
            eng = RoutingEngine(popt_handler=None)
            eng.enabled = False
            eng.node_call, eng.alias = 'MD1NOD', 'POPTNO'
            calls = [s['call'] for s in eng.local_stations()]
            self.assertIn('MD2BOX', calls)
            self.assertEqual(eng.local_connect(FakeUser(), 'MD8XYZ'), (None, ''))


class TestNodesLocalLine(unittest.TestCase):
    def setUp(self):
        from tests.test_routing_sim import make_engine
        self.e = make_engine('MD1NOD', 'POPTNO', [])
        stations = local_link.local_stations(SimpleNamespace(get_stat_CFGs=lambda: dict(STATIONS)), ROUTING,
                                             'MD1NOD', 'POPTNO')
        self.e.local_stations = lambda: stations

    def test_nodes_shows_local_stations(self):
        from core.routing import cli_view
        text, _ = cli_view.show_nodes(self.e, '')
        local = text.split('Local:', 1)[1]
        self.assertIn('BBS:MD2BOX(BOX)', local)
        self.assertIn('POPTNO:MD1NOD(NODE)', local)
        self.assertIn('MD3BBB(USER)', local)
        self.assertNotIn('MD4NOC', local)            # no CLI: no target
        self.assertNotIn('MD5OFF', local)            # switched off
        self.assertNotIn('MD3AAA', local)            # hidden
        self.assertTrue(all(len(line) <= 79 for line in text.split('\r')))
        self.assertIn('AAA:MD3AAA(USER)', cli_view.show_nodes(self.e, '*')[0])
        self.assertNotIn('Local:', cli_view.show_nodes(self.e, '', dest=True)[0])
        self.assertNotIn('Local:', cli_view.show_nodes(self.e, '50')[0])   # quality filter


if __name__ == '__main__':
    unittest.main()
