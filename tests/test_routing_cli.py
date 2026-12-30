"""
Phase 5: routing commands of the node CLI in TheNetNode syntax.

The expected texts are copied from the TNN test node TEST01 (TNN 1.79 CB,
captured 2026-12-17 via the sysop console), the routing DB is filled to
the same state.
"""
import time
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, PropertyMock, patch

from core.routing import cli_view
from core.routing.admin import RoutingAdmin, PARMS_TAB, L4PARMS_TAB, find_param, AdminError
from core.routing.config import normalize_routing_cfg, getNew_routing_cfg
from core.routing.constants import INP, NETROM, LOCAL, THENET, DEFAULT_PARAMS, PARAM_LIMITS
from core.routing.engine import RoutingEngine
from core.routing.l3_heard import L3Heard
from core.routing.routing_db import Peer


def tnn_like_engine():
    """Routing state of TEST01 at the capture time."""
    eng = RoutingEngine(popt_handler=None)
    eng.enabled = True
    eng.node_call = 'TEST01'
    eng.alias = 'TEST1'
    eng.params = dict(DEFAULT_PARAMS)
    eng.db.max_nodes = 12
    md1 = Peer(dict(call='MD1TES', alias='POPTNO', port_id=0, typ=NETROM))
    t2 = Peer(dict(call='TEST02', alias='TEST2', port_id=0, typ=INP, info='AutoRoute'))
    t3 = Peer(dict(call='TEST03', alias='TEST3', port_id=0, typ=INP, info='AutoRoute'))
    md2 = Peer(dict(call='MD2222', alias='md2222', port_id=0, typ=LOCAL))
    eng.db.set_peers([md1, t2, t3, md2])
    for peer, my_q, his_q, age in ((t2, 20, 20, 47 * 3600 + 120), (t3, 20, 10, 3600 + 21 * 60 + 5)):
        peer._apply_type(INP)               # detected at runtime (L3RTT / INP)
        peer.conn = object()
        peer.link_state = 'up'
        peer.quality = 2
        peer.my_quality, peer.his_quality = my_q, his_q
        peer.contime = time.time() - age
    db = eng.db
    for peer, call, alias, qual in ((md2, 'MD2222', 'md2222', 10), (t2, 'MDD2DD', 'mdd2dd', 30),
                                    (t2, 'TEST02', 'TEST2', 21), (t3, 'TEST03', 'TEST3', 24)):
        node = db.add_route(peer, call, qual)
        node.alias = alias
        db.update_lt(peer, call, 1)
    return eng


def lines(text):
    return [line.rstrip(' ') for line in text.split('\r')]


class TestNodesOrderTnn(unittest.TestCase):
    """NODES and DEST are sorted by call, not by alias (TEST02 capture 22.12.: 'N *' and 'D *')."""
    def setUp(self):
        eng = RoutingEngine(popt_handler=None)
        eng.enabled = True
        eng.node_call, eng.alias = 'TEST02', 'TEST2'
        eng.params = dict(DEFAULT_PARAMS)
        eng.db.max_nodes = 194
        t1 = Peer(dict(call='TEST01', alias='TEST1', port_id=0, typ=INP))
        nrt = Peer(dict(call='MD5NRT', alias='NRTST', port_id=0, typ=INP))
        mdd = Peer(dict(call='MDD2DD', alias='mdd2dd', port_id=0, typ=LOCAL))
        eng.db.set_peers([t1, nrt, mdd])
        for peer in (t1, nrt):
            peer._apply_type(INP)
            peer.conn = object()
            peer.link_state = 'up'
            peer.quality = 2
            peer.my_quality = peer.his_quality = 20
        for peer, call, alias, qual in ((t1, 'TEST03', 'TEST3', 50), (nrt, 'MD5NRT', 'NRTST', 95),
                                        (mdd, 'MDD2DD', 'mdd2dd', 10), (t1, 'TEST01', 'TEST1', 20),
                                        (t1, 'MD2222', 'md2222', 29)):
            node = eng.db.add_route(peer, call, qual)
            node.alias = alias
            eng.db.update_lt(peer, call, 1)
        self.eng = eng

    def test_nodes_star_like_tnn(self):
        text, _ = cli_view.show_nodes(self.eng, '*')
        self.assertEqual(lines(text)[:3], [
            'TEST2:TEST02> Nodes (5/194):',      # TNN order; columns as wide as needed (PRIO 95, R71)
            'md2222:MD2222 310/0  NRTST:MD5NRT 970/0  mdd2dd:MDD2DD 100/0',
            ' TEST1:TEST01 220/0  TEST3:TEST03 520/0',
        ])

    def test_dest_like_tnn(self):
        text, _ = cli_view.show_nodes(self.eng, '', dest=True)
        self.assertEqual(lines(text)[:2], ['TEST2:TEST02> Destinations (5/194):', 'MDD2DD 0-0'])

    def test_dest_star_lists_every_node_like_tnn(self):
        """'D *': nodes without a destination way too, with '-/ -', by call."""
        text, _ = cli_view.show_nodes(self.eng, '*', dest=True)
        self.assertEqual(lines(text)[:3], [
            'TEST2:TEST02> Destinations (5/194):',
            'MD2222 0-0 -/-  MD5NRT 0-0 -/-  MDD2DD 0-0 100/0  TEST01 0-0 -/-',
            'TEST03 0-0 -/-',
        ])

    def test_call_key_like_ax25(self):
        keys = sorted(['MD2AA-10', 'MD2AAA', 'MD2AA-2', 'MD2AA', 'MD2AA0'], key=cli_view._call_key)
        self.assertEqual(keys, ['MD2AA', 'MD2AA-2', 'MD2AA-10', 'MD2AA0', 'MD2AAA'])


class TestNodesView(unittest.TestCase):
    def setUp(self):
        self.eng = tnn_like_engine()

    def test_nodes_list(self):
        text, test_call = cli_view.show_nodes(self.eng, '')
        self.assertEqual(test_call, '')
        self.assertEqual(lines(text)[:2], [
            'TEST1:TEST01> Nodes (4/12):',
            'md2222:MD2222  mdd2dd:MDD2DD  TEST2:TEST02  TEST3:TEST03',
        ])

    def test_nodes_star_with_quality(self):
        text, _ = cli_view.show_nodes(self.eng, '*')
        self.assertEqual(lines(text)[:3], [
            'TEST1:TEST01> Nodes (4/12):',
            'md2222:MD2222 100/0  mdd2dd:MDD2DD 320/0  TEST2:TEST02 230/0',
            ' TEST3:TEST03 260/0',
        ])

    def test_nodes_filters(self):
        text, _ = cli_view.show_nodes(self.eng, '250')        # quality >= 250 ms
        self.assertIn('mdd2dd:MDD2DD', text)
        self.assertNotIn('TEST2:TEST02', text)
        text, _ = cli_view.show_nodes(self.eng, '-250')       # quality <= 250 ms
        self.assertIn('TEST2:TEST02', text)
        self.assertNotIn('mdd2dd', text)
        text, _ = cli_view.show_nodes(self.eng, 'TEST*')
        self.assertIn('TEST3:TEST03', text)
        self.assertNotIn('md2222', text)
        text, _ = cli_view.show_nodes(self.eng, '<TEST03')
        self.assertIn('TEST3:TEST03', text)
        self.assertNotIn('TEST2:TEST02', text)

    def test_nodes_filter_names_without_wildcards(self):
        """Handbook NODES <laufzeit> <name>: a name after a time, ':name' and 'name:' filter without '*'/'?'."""
        text, _ = cli_view.show_nodes(self.eng, '100 MDD2DD')
        self.assertIn('Nodes (4/12)', text)
        self.assertIn('mdd2dd:MDD2DD', text)
        self.assertNotIn('TEST2', text)
        text, _ = cli_view.show_nodes(self.eng, ':TEST02')
        self.assertIn('TEST2:TEST02', text)
        self.assertNotIn('TEST3', text)
        text, _ = cli_view.show_nodes(self.eng, ':TEST2')          # the call part only: no alias match
        self.assertNotIn('TEST2:TEST02', text)
        text, _ = cli_view.show_nodes(self.eng, 'TEST3:')
        self.assertIn('TEST3:TEST03', text)
        self.assertNotIn('TEST2:TEST02', text)
        text, _ = cli_view.show_nodes(self.eng, 'TEST3:TEST03')    # copied from the list: its alias part
        self.assertIn('TEST3:TEST03', text)
        self.assertNotIn('TEST2:TEST02', text)
        text, _ = cli_view.show_nodes(self.eng, '400 MDD2DD')      # time does not fit
        self.assertNotIn('mdd2dd:MDD2DD', text)
        text, _ = cli_view.show_nodes(self.eng, 'MDD2DD')          # a bare name stays one node
        self.assertTrue(text.startswith('Routes to'), text)

    def test_no_entry_line_stays_in_79_columns(self):
        text, _ = cli_view.show_nodes(self.eng, 'X' * 200)
        self.assertTrue(text.startswith('TEST1:TEST01> No entry for: XXX'), text)
        self.assertTrue(text.endswith('...\r'), text)
        self.assertLessEqual(max(len(line) for line in text.split('\r')), 79)
        self.assertEqual(cli_view.show_nodes(self.eng, 'MD9ZZZ')[0], 'TEST1:TEST01> No entry for: MD9ZZZ\r')

    def test_hidden_node_only_with_star(self):
        self.eng.db.nodes['MDD2DD'].alias = '#hid'
        self.assertNotIn('#hid', cli_view.show_nodes(self.eng, '')[0])
        self.assertIn('#hid', cli_view.show_nodes(self.eng, '*')[0])

    def test_single_local_node(self):
        text, test_call = cli_view.show_nodes(self.eng, 'md2222')
        self.assertEqual(test_call, '')
        self.assertEqual(lines(text), [
            'Routes to md2222:MD2222',
            '---T[ms]----RxT----TxT--LT-Mode-Obc-----RTT-Po-Route------------------------',
            '>    100    100      0   1   VC   0      10  0 MD2222',
            '',
            'TEST1:TEST01> TEST01 <local>',
            '',
            '',
        ])

    def test_single_netrom_node_starts_route_test(self):
        text, test_call = cli_view.show_nodes(self.eng, 'MDD2DD')
        self.assertEqual(test_call, 'MDD2DD')
        self.assertIn('>    320    300', text)
        self.assertIn('   DG ', text)

    def test_unknown_node(self):
        text, test_call = cli_view.show_nodes(self.eng, 'XX1XX')
        self.assertEqual(text, 'TEST1:TEST01> No entry for: XX1XX\r')
        self.assertEqual(test_call, '')


class TestRoutesLinksView(unittest.TestCase):
    def setUp(self):
        self.eng = tnn_like_engine()

    def test_routes(self):
        self.assertEqual(lines(cli_view.show_routes(self.eng)), [
            'Routes of TEST1:TEST01 (4/32)',
            'Node------SSID--Typ-Po--Dst/Rou---L3SRTT[ms]---MaxT[ms]-State--Route----Contime',
            'MD1TES      0    N   0    0/0      ----/----',
            'TEST02      0    I   0    2/2         2/2             0 conn.            1d,23h',
            'TEST03      0    I   0    1/1         2/1             0 conn.            1h,21m',
            'MD2222      0    L   0    1/1',
            '',
        ])

    def test_routes_versions(self):
        self.assertEqual(lines(cli_view.show_routes(self.eng, printver=True))[1:5], [
            'Node------SSID--Typ-Po--Dst/Rou---L3SRTT[ms]---MaxT[ms]-State--Software/Version',
            'MD1TES      0    N   0    0/0      ----/----                     NET/ROM (UI)',
            'TEST02      0    I   0    2/2         2/2             0 conn.    INP Node',
            'TEST03      0    I   0    1/1         2/1             0 conn.    INP Node',
        ])

    def test_routes_via(self):
        text = cli_view.show_routes_via(self.eng, 'TEST02')
        self.assertIn('All Nodes over TEST02 to be geroutet to show:', text)
        self.assertIn('MDD2DD', text)
        self.assertIn('Call does not stand in the links List!', cli_view.show_routes_via(self.eng, 'XX1XX'))

    def test_thenet_quality_column(self):
        peer = self.eng.db.find_peer('MD1TES')
        peer._apply_type(THENET)
        peer.quality = 40
        self.assertIn('MD1TES      0    N-  0    0/0      Qual:40', cli_view.show_routes(self.eng))

    def test_links(self):
        self.assertEqual(lines(cli_view.show_links(self.eng, sysop=True)), [
            'Syntax: L +/- TYP PORT ALIAS:CALL[-*] [Digi1 [Digi2]] [INFO=<text>]',
            'Links of TEST1:TEST01 (4/32)',
            'Type-Port--Alias:Call------Route--------------Info------------------------',
            'N      0  POPTNO:MD1TES',
            'I      0   TEST2:TEST02                       AutoRoute',
            'I      0   TEST3:TEST03                       AutoRoute',
            'L      0  md2222:MD2222',
            '',
        ])
        self.assertNotIn('Syntax', cli_view.show_links(self.eng, sysop=False))

    def test_connect_time(self):
        self.assertEqual(cli_view.connect_time(47 * 3600 + 120), ' 1d,23h')
        self.assertEqual(cli_view.connect_time(3600 + 21 * 60), ' 1h,21m')
        self.assertEqual(cli_view.connect_time(5), '     5s')
        self.assertEqual(cli_view.connect_time(0), ' ')


class TestParms(unittest.TestCase):
    def test_parms_table_format(self):
        params = dict(DEFAULT_PARAMS, min_quality=40, broadcast=5, l4_timeout=900)
        text = cli_view.show_parms('TEST1:TEST01> L4Parms:\r', L4PARMS_TAB, params, PARAM_LIMITS)
        self.assertEqual(lines(text), [
            'TEST1:TEST01> L4Parms:',
            '01:Min-Quality     40    04:Broadcast        5    05:L4-Busytim      20',
            '06:L4-Timeout     900',
            '',
        ])

    def test_single_param(self):
        text = cli_view.show_parms('Parms:\r', PARMS_TAB, DEFAULT_PARAMS, PARAM_LIMITS, 17)
        self.assertEqual(text, 'Parms:\r17: Min-Quality = 40 (0...255)\r')

    def test_find_param(self):
        self.assertEqual(find_param(PARMS_TAB, '17')[2], 'min_quality')
        self.assertEqual(find_param(PARMS_TAB, 'life')[2], 'lifetime')
        self.assertIsNone(find_param(PARMS_TAB, '3'))      # SaveConfig: not in PoPT


class TestL3Heard(unittest.TestCase):
    def test_rx_tx_and_capacity(self):
        heard = L3Heard(max_entries=2)
        heard.rx('AAA', 0, 10)
        heard.rx('BBB', 1, 5)
        heard.tx('AAA', 7)
        heard.tx('ZZZ', 7)                  # unknown: not added (mh_lookup)
        heard.rx('CCC', 0, 1)               # AAA is the oldest -> dropped
        self.assertEqual([e.call for e in heard.newest_first()], ['CCC', 'BBB'])
        heard.rx('BBB', 0, 5)
        self.assertEqual(heard.entries['BBB'].rx_bytes, 10)
        self.assertEqual(heard.set_max(1), 1)
        self.assertEqual(list(heard.entries), ['BBB'])

    def test_netrom_rx_updates_l3heard(self):
        eng = tnn_like_engine()
        from ax25.ax25_netrom import codec
        peer = eng.db.find_peer('TEST02')
        frame = codec.build_l3('MDD2DD', 'TEST01', 10, bytes(5) + b'hello')
        eng.l3.rx_frame(peer, frame)
        self.assertIn('MDD2DD', eng.l3heard.entries)
        text = cli_view.show_l3heard(eng)
        self.assertIn('MHEARD (1/10)', text)
        self.assertIn('MDD2DD', text)


class FakeCfg:
    def __init__(self):
        self.routing = normalize_routing_cfg(getNew_routing_cfg())
        self.saved = 0

    def get_routing_cfg(self):
        import copy
        return copy.deepcopy(self.routing)

    def set_routing_cfg(self, routing):
        self.routing = normalize_routing_cfg(routing)

    def save_MAIN_CFG_to_file(self):
        self.saved += 1


class TestAdmin(unittest.TestCase):
    def setUp(self):
        self.eng = MagicMock()
        self.eng.popt = None
        self.cfg = FakeCfg()
        self.admin = RoutingAdmin(self.eng)
        self.admin._cfg = lambda: self.cfg

    def test_link_add_update_delete(self):
        self.assertEqual(self.admin.link_add('I', 0, 'test2', 'TEST02', ['DIGI1']), 'Link is registered.')
        self.assertEqual(self.admin.link_add('N+', 0, 'test2', 'TEST02', []), 'Link is updated.')
        links = self.cfg.routing['links']
        self.assertEqual(len(links), 1)
        self.assertEqual((links[0]['typ'], links[0]['digis'], links[0]['alias']), ('N+', [], 'TEST2'))
        self.assertTrue(self.admin.link_delete(0, 'TEST02'))
        self.assertFalse(self.admin.link_delete(0, 'TEST02'))
        self.assertEqual(self.cfg.saved, 4)
        self.assertEqual(self.eng.reload_config.call_count, 4)

    def test_invalid_type(self):
        with self.assertRaises(AdminError):
            self.admin.link_add('X', 0, '', 'TEST02', [])

    def test_param_range(self):
        self.eng.params = dict(DEFAULT_PARAMS)
        self.assertEqual(self.admin.set_param('lifetime', 20), 20)
        self.assertEqual(self.cfg.routing['params']['lifetime'], 20)
        self.assertEqual(self.admin.set_param('lifetime', 500), DEFAULT_PARAMS['lifetime'])   # out of range
        self.assertEqual(self.cfg.routing['params']['lifetime'], 20)

    def test_link_set_and_l4para(self):
        self.admin.link_add('N-', 0, '', 'TEST01', [])
        self.assertEqual(self.admin.link_set('TEST01', enabled=False), 1)
        self.assertFalse(self.cfg.routing['links'][0]['enabled'])
        self.admin.peer_l4para('TEST01', 0, quality=60, constatus=0)
        self.assertFalse(self.cfg.routing['links'][0]['constatus'])
        self.eng.post.assert_called_with('peer_quality', 'TEST01', 0, 60)

    def test_engine_peer_quality_event(self):
        eng = tnn_like_engine()
        peer = eng.db.find_peer('MD1TES')
        peer._apply_type(THENET)
        eng._handle(('peer_quality', 'MD1TES', 0, 80))
        self.assertEqual(peer.quality, 80)
        eng._handle(('peer_quality', 'MD1TES', 0, 5))          # out of range: unchanged
        self.assertEqual(peer.quality, 80)


def make_node_cli(sysop=False, engine=None):
    from cli.cli_frontends.cliNODE import NodeCLI
    conn = MagicMock()
    conn.get_stat_cfg = {'stat_parm_Call': 'XXNONE'}
    conn.my_call_str, conn.to_call_str, conn.port_id = 'TEST01', 'MD8TES', 0
    conn.own_port.popt_handler.get_routing_engine.return_value = engine
    conn.own_port.link_port_allowed = None      # radio port: no port filter (Telnet port: a method)
    # no user DB entry (a MagicMock entry has a truthy 'blocked': the call counted as blocked, rights hunt R42)
    conn.own_port.popt_handler.userDB.get_entry.return_value = None
    with patch('cli.cli_main.cliMain.DefaultCLI.load_fm_file', return_value=''):
        cli = NodeCLI(conn)
    cli._BaycomAuth_srv._is_auth = sysop
    cli._encoding = ('UTF-8', 'ignore')
    cli._sys_login_sysop = lambda: True     # E12.08: MD8TES is an admin, SYS (sysop=True) makes him the sysop
    return cli


class TestNodeCliCommands(unittest.TestCase):
    def _resolve(self, cli, text):
        """Which command does the real _find_cmd() pick for `text`?"""
        cli._command_set = {k: (v[0], (lambda name: (lambda: name))(k), v[2], v[3])
                            for k, v in cli._command_set.items()}
        cli.get_allowed_cmds = lambda: list(cli._command_set)
        cli._cmd = text.encode()
        return cli._find_cmd()

    def test_tnn_abbreviations(self):
        cli = make_node_cli()
        for text, cmd in (('N', 'NODES'), ('NA', 'NAME'), ('R', 'ROUTES'), ('RT', 'RTT'), ('L', 'LINKS'),
                          ('L3', 'L3MHEARD'), ('L4', 'L4PARMS'), ('D', 'DEST'), ('PA', 'PARMS'),
                          ('PAT', 'PATH'), ('P', 'PORT'), ('LI', 'LINFO'), ('ROUTI', 'ROUTING'),
                          ('NODES', 'NODES'), ('ROUTES', 'ROUTES')):
            self.assertEqual(self._resolve(cli, text), cmd, text)

    def test_commands_in_node_base_list(self):
        from cli.cli_const import CLI_DEF_CMD_NODE, CLI_ROUTING_CMDS, CLI_DEF_CMD_ALL
        for cmd in CLI_ROUTING_CMDS:
            self.assertIn(cmd, CLI_DEF_CMD_NODE)
            self.assertIn(cmd, CLI_DEF_CMD_ALL)

    def _run(self, cli, cmd, args=''):
        cli.set_parameter([a.encode() for a in args.split()] if args else [])
        return cli._command_set[cmd][1]()

    def test_display_commands(self):
        eng = tnn_like_engine()
        cli = make_node_cli(engine=eng)
        self.assertIn('Nodes (4/12)', self._run(cli, 'NODES'))
        self.assertIn('Routes of TEST1:TEST01', self._run(cli, 'ROUTES'))
        self.assertIn('Links of TEST1:TEST01', self._run(cli, 'LINKS'))
        self.assertIn('Destinations (', self._run(cli, 'DEST'))
        self.assertIn('MHEARD (0/10)', self._run(cli, 'L3MHEARD'))
        self.assertIn('Routing:', self._run(cli, 'ROUTING'))
        self.assertIn('No circuits.', self._run(cli, 'ROUTING', 'CIRCUITS'))

    def test_route_test_answer_is_delivered(self):
        eng = tnn_like_engine()
        eng.route_trace = MagicMock(return_value=(7, ''))
        eng.get_route_traces = MagicMock(return_value=[dict(seq=1, uid=7, text='Route (DG): TEST01 TEST02 MDD2DD')])
        cli = make_node_cli(engine=eng)
        self.assertIn('Routes to mdd2dd:MDD2DD', self._run(cli, 'NODES', 'MDD2DD'))
        eng.route_trace.assert_called_once_with('MDD2DD', requester='MD8TES', via='', port_ok=None)
        self.assertEqual(cli._routing_cmds.cron(), '\rTEST1:TEST01> Route (DG): TEST01 TEST02 MDD2DD\r')
        self.assertEqual(cli._routing_cmds.cron(), '')

    def test_changes_need_sysop(self):
        eng = tnn_like_engine()
        eng.admin = MagicMock()
        cli = make_node_cli(sysop=False, engine=eng)
        # every change attempt: note + the table, nothing changed (display stays open for everyone)
        for cmd, args, table in (('LINKS', '+ I 0 test9:TEST09', 'Links of TEST1:TEST01'),
                                 ('PARMS', '21 20', 'Lifetime = 30'),
                                 ('L3MHEARD', '= 3', 'MHEARD'),
                                 ('L3MHEARD', '-', 'MHEARD'),
                                 ('ROUTING', 'OFF', 'Routing:'),
                                 ('ROUTING', 'ALIAS XYZ', 'Routing:'),
                                 ('ROUTING', 'AUTO UNKNOWN ON', 'Autorouting:'),
                                 ('ROUTING', 'AUTO PORT 0 2', 'Autorouting:'),
                                 ('ROUTING', 'AUTO OFF', 'Autorouting:'),
                                 ('ROUTING', 'CHECK ON', ''),
                                 ('ROUTING', 'BLOCK TEST02 TEST01', ''),
                                 ('ROUTING', 'DEBUG ALL ON', 'Debug log'),
                                 ('ROUTING', 'DEBUG BUNDLE', 'Debug log')):
            out = self._run(cli, cmd, args)
            self.assertIn('Sysop login', out, f'{cmd} {args}')
            self.assertIn(table, out, f'{cmd} {args}')
        self.assertEqual(eng.l3heard.max, 10)
        self.assertEqual([c for c in eng.admin.mock_calls if not c[0].endswith('__')], [])

    def test_ip_changes_need_sysop(self):
        eng = tnn_like_engine()
        eng.admin = MagicMock()
        cli = make_node_cli(sysop=False, engine=eng)
        for cmd, args in (('IPROUTE', ''), ('ARP', ''), ('IPADDR', ''), ('KERNELIF', 'STATUS'), ('IPSTAT', '')):
            self.assertNotIn('Sysop login', self._run(cli, cmd, args), cmd)
        for cmd, args, table in (('IPROUTE', '10.1.0.0/16 + 0 NETROM TEST02', 'IP-Routes'),
                                 ('ARP', '10.1.1.1 + NETROM DG TEST02', 'ARP-Table'),
                                 ('IPADDR', '10.9.9.9/24', 'My IP address'),
                                 ('KERNELIF', 'UP', 'KERNELIF STATUS')):
            out = self._run(cli, cmd, args)
            self.assertIn('Sysop login', out, cmd)
            self.assertIn(table, out, cmd)
        self.assertEqual([c for c in eng.admin.mock_calls if not c[0].endswith('__')], [])

    def test_tables_for_everyone(self):
        eng = tnn_like_engine()
        eng.admin = MagicMock()
        cli = make_node_cli(sysop=False, engine=eng)
        for cmd, args in (('ROUTING', 'AUTO'), ('ROUTING', 'CHECK'), ('ROUTING', 'DEBUG'), ('ROUTING', 'LOG'),
                          ('PARMS', ''), ('L4PARMS', ''), ('ROUTES', 'TEST02')):
            self.assertNotIn('Sysop login', self._run(cli, cmd, args), f'{cmd} {args}')

    def test_sysop_autoroute_switch(self):
        eng = tnn_like_engine()
        eng.admin = MagicMock()
        cli = make_node_cli(sysop=True, engine=eng)
        self.assertIn('Autorouting:', self._run(cli, 'ROUTING', 'AUTO OFF'))
        eng.admin.auto_enable.assert_called_once_with(False, 'MD8TES')
        self._run(cli, 'ROUTING', 'AUTO ON')
        eng.admin.auto_enable.assert_called_with(True, 'MD8TES')
        self.assertIn('ON|OFF | PORT', self._run(cli, 'ROUTING', 'AUTO OFF X'))
        self.assertEqual(eng.admin.auto_enable.call_count, 2)

    def test_sysop_changes(self):
        eng = tnn_like_engine()
        eng.admin = MagicMock()
        eng.admin.link_add.return_value = 'Link is registered.'
        cli = make_node_cli(sysop=True, engine=eng)
        self.assertIn('Link is registered.', self._run(cli, 'LINKS', '+ N- 0 test9:TEST09 DIGI1 INFO=Test Link'))
        eng.admin.link_add.assert_called_once_with('N-', 0, 'test9', 'TEST09', ['DIGI1'], 'Test Link')
        eng.admin.link_delete.return_value = True
        self.assertIn('Link is deleted.', self._run(cli, 'LINKS', '- N- 0 test9:TEST09'))
        eng.admin.link_delete.assert_called_once_with(0, 'TEST09')
        self.assertIn('Invalid callsign.', self._run(cli, 'LINKS', '+ I 0 x:'))
        self._run(cli, 'PARMS', 'Lifetime 20')
        eng.admin.set_param.assert_called_once_with('lifetime', 20)
        self.assertIn('Capacity set to 3 entries.', self._run(cli, 'L3MHEARD', '= 3'))
        self.assertEqual(eng.l3heard.max, 3)
        self._run(cli, 'ROUTING', 'OFF')
        eng.admin.set_enabled.assert_called_once_with(False)

    def _set_lang(self, cli, lang):
        patcher = patch.object(type(cli), 'cli_lang', new_callable=PropertyMock, return_value=lang)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_parms_help(self):
        """'PA ? <nr|name>': help text from param_doc, at most 79 columns, DE/EN, for everyone."""
        from core.routing import param_doc
        from core.routing.param_doc_tr import TR
        eng = tnn_like_engine()
        eng.admin = MagicMock()
        cli = make_node_cli(sysop=False, engine=eng)
        for lang, word in ((0, 'Herkunft'), (1, 'Origin'), (2, TR['Origin'][0])):     # R50: NL translated
            self._set_lang(cli, lang)
            for args in ('? 17', '?17', '? min', '? Min-Quality'):
                out = self._run(cli, 'PARMS', args)
                lines = out.strip('\r').split('\r')
                self.assertTrue(lines[0].startswith('Parms 17 Min-Quality = '), (lang, args, lines[0]))
                self.assertIn(word, out)
                self.assertIn('BPQ MINQUAL', out)
                self.assertNotIn('Sysop login', out)
                self.assertLessEqual(max(len(x) for x in lines), param_doc.CLI_WIDTH, (lang, args))
        self._set_lang(cli, 1)
        lines = self._run(cli, 'PARMS', '?').strip('\r').split('\r')
        self.assertEqual(len(lines), len(PARMS_TAB) + 1)
        self.assertTrue(all(len(x) <= param_doc.CLI_WIDTH for x in lines))
        self.assertIn('Parms ? 99: unknown', self._run(cli, 'PARMS', '? 99'))
        out = self._run(cli, 'L4PARMS', '? 6')
        self.assertTrue(out.startswith('\rL4Parms 06 L4-Timeout = '), out[:40])
        self.assertEqual([c for c in eng.admin.mock_calls if not c[0].endswith('__')], [])   # nothing set

    def test_routing_sysop_right_without_sys_login(self):
        from cli.cli_const import CLI_RIGHT_ROUTING_SYSOP
        cli = make_node_cli(sysop=False, engine=tnn_like_engine())
        cli.rights_manager = MagicMock()
        cli.rights_manager.is_cli_right.return_value = False
        cli.rights_manager.cli_right_named.return_value = True      # E12.08: the right is named in his rights
        self.assertFalse(cli.is_sysop_auth)
        cli.rights_manager.is_cli_right.return_value = True
        self.assertTrue(cli.is_sysop_auth)
        cli.rights_manager.is_cli_right.assert_called_with('MD8TES', CLI_RIGHT_ROUTING_SYSOP, False)

    def test_rights_manager_is_cli_right(self):
        from UserDB.rights_manager import PRPRightsManager
        rm = PRPRightsManager.__new__(PRPRightsManager)
        rm.is_remote_access_allowed = lambda call: True
        levels = {'guest': {'no_login': ['QUIT']}, 'basic': {'no_login': ['NODES'], 'with_login': ['all']},
                  'admin': {'no_login': ['all'], 'with_login': ['all']}}
        with patch('UserDB.rights_manager.POPT_CFG') as cfg:
            cfg.right_level_tab = levels
            rm._get_user_level = lambda call: ('basic', None)
            self.assertFalse(rm.is_cli_right('X', 'routing_sysop', False))
            self.assertTrue(rm.is_cli_right('X', 'routing_sysop', True))
            rm._get_user_level = lambda call: ('custom', {'no_login': ['NODES', 'routing_sysop']})
            self.assertTrue(rm.is_cli_right('X', 'routing_sysop', False))
            rm._get_user_level = lambda call: ('admin', None)
            # N54: admin rights ('all') only after the SYS login, without it like 'basic'
            self.assertFalse(rm.is_cli_right('X', 'routing_sysop', False))
            self.assertTrue(rm.is_cli_right('X', 'routing_sysop', True))

    def test_routes_l4para_for_thenet(self):
        eng = tnn_like_engine()
        eng.db.find_peer('MD1TES')._apply_type(THENET)
        eng.admin = MagicMock()
        cli = make_node_cli(sysop=True, engine=eng)
        text = self._run(cli, 'ROUTES', 'MD1TES QUAL=60 CONSTATUS=0')
        eng.admin.peer_l4para.assert_called_once_with('MD1TES', 0, quality=60, constatus=0)
        self.assertIn('MD1TES    60        0', text)

    def test_inactive_routing(self):
        cli = make_node_cli(engine=None)
        self.assertIn('not active', self._run(cli, 'NODES'))

    def test_connect_to_netrom_node_uses_l4(self):
        eng = tnn_like_engine()
        session = SimpleNamespace(to_call_str='MDD2DD', dest_alias='mdd2dd', port_id=0)
        eng.cli_l4_connect = MagicMock(return_value=(session, ''))
        cli = make_node_cli(engine=eng)
        cli.set_parameter([b'mdd2dd'])
        self.assertIn('TEST1:TEST01> Interlink setup (', cli._cmd_connect())
        self.assertEqual(cli.state_index, 4)

    def test_connect_with_via_is_plain_ax25(self):
        eng = tnn_like_engine()
        eng.cli_l4_connect = MagicMock()
        cli = make_node_cli(engine=eng)
        self.assertEqual(cli._routing_cmds.connect_routed([b'MDD2DD', b'DIGI1']), '')
        eng.cli_l4_connect.assert_not_called()


if __name__ == '__main__':
    unittest.main()
