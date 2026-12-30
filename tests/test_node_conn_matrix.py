"""
Node connection matrix (KOORDINATION, 21.12. ~23:40, report DEV-Plan-Protokoll/berichte/NODE_VERBINDUNGSMATRIX.md).

Live fault: a routing neighbour that called the node as a person got no C-text on any way, because the tests
varied the call but not the way. This matrix runs the real NodeCLI for every way x role on the strict fake
connections of tests/conn_matrix_fake.py (owner DEV-Plan-Headless, shared with the CLI and BBS matrices) and a
real RoutingEngine/RoutingDB, and checks what TheNetNode does:

  ways   conn_matrix_fake.WAYS (L2 on the neighbour's port, L2 on a second port, L2 over a digipeater, AXIP,
         incoming NET/ROM L4, local link, Telnet, Telnet guest); routing link: no CLI
  roles  conn_matrix_fake.ROLES (unknown, userdb, neighbour, convhost, own2, sysop) + a foreign node
  checks identity line, C-text, prompt (default and TNN template), the commands C N R L MH INFO CONV BYE Q
         through the real input path, the same rights on every way (telnet guest limited), 'C <call>' onward
         (AX.25 with the user as link partner, node/alias -> NET/ROM L4), abort while the onward link is set up,
         reconnect/busy/failure texts, ending the onward link when the user goes.

Node-only stand-ins (converse entry, link_disco, request_cli_state, TX buffer) are set per instance here
(_node_conn), the shared FakeConn stays unchanged. Expected behaviour is TNN (protocol knowledge, no TNN
source). Known faults are expectedFailure with the report number (MX-n): once fixed they turn into 'unexpected
success', then the decorator goes. Unclear points are asserted as they are and listed as U-n in the report.
Calls are free inventions (MD<n>xxx).
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import re
import time
import unittest
from collections import deque
from types import SimpleNamespace
from unittest import mock

from core.routing.constants import DEFAULT_PARAMS, INP, LOCAL
from core.routing.engine import RoutingEngine
from core.routing.routing_db import Peer
from tests import conn_matrix_fake as cmf

NODE = cmf.NODE_CALL                     # MD1NODE
ALIAS = 'POPTNO'
FOREIGN_NODE = 'MD3FRN'                  # known node behind the neighbour, not a neighbour itself
LOCAL_BOX = 'MD1BOX'
WAYS = tuple(w for w in cmf.WAYS if w != 'TN_GUEST')       # the guest is a rights case of its own
ROLES = tuple(cmf.ROLES) + ('foreign_node',)
NODE_CMDS = ('CONNECT', 'NODES', 'ROUTES', 'LINKS', 'MH', 'INFO', 'CONV', 'BYE', 'QUIT')
CTEXT = 'C-TEXT OF MD1NODE'
PROMPT_RE = re.compile(r'\rMD1NODE \(\d\d:\d\d:\d\d\)>$')
TEXTS = {'ctx': CTEXT, 'btx': 'BYE-TEXT', 'itx': 'INFO-TEXT'}


def _load(self, filename):
    return TEXTS.get(filename.rsplit('.', 1)[-1], '')


def tnn_like_engine(popt=None):
    """Real RoutingEngine/DB: the neighbour of conn_matrix_fake (INP, link up, on PORT_RADIO) reports the
    foreign node; MD1BOX is a local station."""
    eng = RoutingEngine(popt_handler=popt)
    eng.enabled = True
    eng.node_call = NODE
    eng.alias = ALIAS
    eng.params = dict(DEFAULT_PARAMS)
    nbr = Peer(dict(call=cmf.NEIGHBOUR, alias='NBR', port_id=cmf.PORT_RADIO, typ=INP))
    box = Peer(dict(call=LOCAL_BOX, alias='BOX', port_id=cmf.PORT_RADIO, typ=LOCAL))
    eng.db.set_peers([nbr, box])
    nbr._apply_type(INP)
    nbr.conn = object()
    nbr.link_state = 'up'
    nbr.quality = 2
    nbr.my_quality = nbr.his_quality = 20
    nbr.contime = time.time() - 600
    for peer, call, alias, qual in ((nbr, cmf.NEIGHBOUR, 'NBR', 20), (nbr, FOREIGN_NODE, 'FRN', 40),
                                    (box, LOCAL_BOX, 'BOX', 10)):
        node = eng.db.add_route(peer, call, qual)
        node.alias = alias
        eng.db.update_lt(peer, call, 1)
    return eng


def _node_conn(way, role):
    """Shared strict FakeConn + the node-only stand-ins the node commands and link handling use."""
    conn = cmf.FakeConn(way, 'unknown' if role == 'foreign_node' else role)
    if role == 'foreign_node':
        conn.to_call_str = FOREIGN_NODE
    conn.ch_index = 1
    conn.cli_type = 'NODE'
    conn.noty_bell = False
    conn.is_tx_buff_empty = lambda: True
    conn.clear_tx_buff = mock.Mock()                            # QUIT/BYE
    conn.enter_converse_cli = mock.Mock(return_value=True)      # CONV
    conn.link_disco = mock.Mock()                               # abort while the onward link is set up
    conn.request_cli_state = mock.Mock()                        # back at the node (D6 path)
    conn.tx_buf_rawData = mock.Mock()                           # L2 reconnect text
    handler = conn.own_port.popt_handler
    # real rights manager: the user DB gives the connection's entry (a MagicMock entry would look blocked)
    handler.userDB = SimpleNamespace(get_entry=lambda call, add_new=True: conn.user_db_ent)

    def outgoing(**kw):
        # like ConnectionManager.new_outgoing_connection with link_conn: both sides are linked
        target = SimpleNamespace(to_call_str=kw.get('dest_call'), LINK_Connection=conn, is_link=True)
        conn.LINK_Connection, conn.is_link = target, True
        return target, '\r*** Link setup\r'
    handler.connection_manager.new_outgoing_connection.side_effect = outgoing
    return conn


def make_node_cli(way, role, prompt=''):
    """Real NodeCLI on the shared FakeConn with a real routing engine; conn = node_cli._connection."""
    from cli.cli_frontends.cliNODE import NodeCLI
    conn = _node_conn(way, role)
    engine = tnn_like_engine(conn.own_port.popt_handler)
    conn.own_port.popt_handler.get_routing_engine.return_value = engine
    conn.get_stat_cfg['stat_parm_prompt'] = prompt
    with mock.patch('cli.cli_main.cliMain.DefaultCLI.load_fm_file', _load), \
            mock.patch('cfg.popt_config.POPT_CFG.get_converse_cfg', return_value={'host_links': conn.host_links}):
        node_cli = NodeCLI(conn)
    node_cli._BaycomAuth_srv._is_auth = (role == 'sysop')
    node_cli._sys_login_sysop = lambda: role == 'sysop'     # E12.08: the sysop role is an admin (SYS makes him sysop)
    node_cli._encoding = ('UTF-8', 'ignore')
    node_cli.engine = engine
    return node_cli


def start(node_cli) -> str:
    """State 0 like after the SABM / L4 CONREQ: identity line, C-text, prompt."""
    conn = node_cli._connection
    conn.sent.clear()
    node_cli._s0()
    return conn.text()


def run(node_cli, line: str) -> str:
    """One input line through the real CLI input path (cli_exec -> state machine -> command)."""
    conn = node_cli._connection
    conn.sent.clear()
    with mock.patch('cli.cli_main.cliMain.DefaultCLI.load_fm_file', _load):
        node_cli.cli_exec(line.encode() + b'\r')
    return conn.text()


def new_out(node_cli):
    return node_cli._connection.own_port.popt_handler.connection_manager.new_outgoing_connection


class _FakeL4Session:
    """Stands in for NetRomL4Session inside engine.cli_l4_connect (no thread, no port)."""
    made = []

    def __init__(self, popt, dest_call='', own_call='', port_id=0, **kw):
        self.dest_call, self.own_call, self.port_id = dest_call, own_call, port_id
        self.uid = f'{own_call}>{dest_call}'
        _FakeL4Session.made.append(self)


class TestGreetingMatrix(unittest.TestCase):
    """Identity line, C-text and prompt on every way for every role."""

    def test_identity_and_prompt_on_every_way(self):
        for way in WAYS:
            for role in ROLES:
                with self.subTest(way=way, role=role):
                    text = start(make_node_cli(way, role))
                    self.assertTrue(text.startswith('{PoPTNode-'), text[:40])
                    self.assertRegex(text, PROMPT_RE)

    def test_ctext_for_plain_callers_on_every_way(self):
        for way in WAYS:
            for role in ('unknown', 'userdb', 'own2', 'sysop', 'foreign_node'):
                with self.subTest(way=way, role=role):
                    self.assertIn(CTEXT, start(make_node_cli(way, role)))

    def test_ctext_for_neighbour_as_person_on_every_way(self):
        """MX-1 (live fault, fixed by DEV-CLI 7984ecd7): TNN sends the C-text to every user session; PoPT
        suppressed it for every connection whose call was a routing peer, on every way. Coordination decision U7:
        no peer check at all - the real interlink is claimed by the engine (l3_link) and never reaches the CLI.
        So also L2 on the neighbour's own port to the node call and over a digipeater get the C-text."""
        missing = [way for way in WAYS if CTEXT not in start(make_node_cli(way, 'neighbour'))]
        self.assertEqual(missing, [])

    def test_neighbour_as_person_gets_identity_and_prompt(self):
        for way in WAYS:
            with self.subTest(way=way):
                self.assertRegex(start(make_node_cli(way, 'neighbour')), PROMPT_RE)

    def test_ctext_converse_host_as_it_is(self):
        """U-1: the converse host call (host_links entry without mode) gets no C-text on any way. Per DEV-CLI's
        rule (CLI>PLAN-PROTOKOLL-1) 'accept'/no mode suppresses everywhere, 'l2' only on its port, 'l4' only
        over L4, 'tcp'/disabled never."""
        for way in WAYS:
            with self.subTest(way=way):
                text = start(make_node_cli(way, 'convhost'))
                self.assertNotIn(CTEXT, text)
                self.assertRegex(text, PROMPT_RE)

    def test_tnn_prompt_template_on_every_way(self):
        for way in WAYS:
            with self.subTest(way=way):
                text = start(make_node_cli(way, 'unknown', prompt='$destCall de $ownCall ($hhmm)>'))
                self.assertRegex(text, r'\rMD2USR de MD1NODE \(\d\d:\d\d\)>$')

    def test_ctext_off_on_the_port(self):
        """PORT n CTEXT=0 (station text config '-'): no C-text, identity and prompt stay."""
        with mock.patch('cli.station_texts.ctext_off', return_value=True):
            text = start(make_node_cli('L2_P2', 'unknown'))
        self.assertNotIn(CTEXT, text)
        self.assertRegex(text, PROMPT_RE)


class TestRightsMatrix(unittest.TestCase):
    """What a role may do must not depend on the way (TNN: an L4 or digi user is a user like any other).
    Exception: an unproven telnet guest (fixed level)."""

    @staticmethod
    def _allowed(way, role):
        return set(make_node_cli(way, role).get_allowed_cmds())

    def test_same_rights_on_every_way(self):
        for role in ROLES:
            ref = self._allowed('L2_P2', role)
            for way in WAYS:
                with self.subTest(role=role, way=way):
                    self.assertEqual(self._allowed(way, role), ref)

    def test_node_commands_for_every_role_and_way(self):
        for way in WAYS:
            for role in ROLES:
                with self.subTest(way=way, role=role):
                    allowed = self._allowed(way, role)
                    self.assertEqual([c for c in NODE_CMDS if c not in allowed], [])

    def test_sysop_has_more(self):
        self.assertLess(self._allowed('L4', 'unknown'), self._allowed('L4', 'sysop'))

    def test_telnet_guest_is_limited(self):
        self.assertLess(self._allowed('TN_GUEST', 'unknown'), self._allowed('TELNET', 'unknown'))
        self.assertTrue(make_node_cli('TN_GUEST', 'unknown').is_unproven_guest())


class TestCommandsMatrix(unittest.TestCase):
    """N R L MH INFO CONV BYE Q through the real input path on every way."""

    @staticmethod
    def _cli(way, role='unknown'):
        node_cli = make_node_cli(way, role)
        start(node_cli)
        return node_cli

    def test_nodes_routes_links(self):
        for way in WAYS:
            with self.subTest(way=way):
                node_cli = self._cli(way)
                nodes = run(node_cli, 'N')
                self.assertIn('POPTNO:MD1NODE> Nodes', nodes)
                self.assertIn('FRN:MD3FRN', nodes)
                self.assertIn('Routes of POPTNO:MD1NODE', run(node_cli, 'R'))
                links = run(node_cli, 'L')
                self.assertIn('Links of POPTNO:MD1NODE', links)
                self.assertIn('NBR:MD2NB', links)
                self.assertRegex(links, PROMPT_RE)

    def test_mh_and_info(self):
        for way in WAYS:
            with self.subTest(way=way):
                node_cli = self._cli(way)
                self.assertRegex(run(node_cli, 'MH'), PROMPT_RE)
                self.assertIn('INFO-TEXT', run(node_cli, 'I'))

    def test_conv_enters_the_converse(self):
        for way in WAYS:
            with self.subTest(way=way):
                node_cli = self._cli(way)
                run(node_cli, 'CONV')
                node_cli._connection.enter_converse_cli.assert_called()

    def test_bye_and_quit(self):
        for way in WAYS:
            for line in ('B', 'BYE', 'Q', 'QUIT'):
                with self.subTest(way=way, line=line):
                    node_cli = self._cli(way)
                    self.assertIn('BYE-TEXT', run(node_cli, line))
                    self.assertEqual(node_cli._crone_state_index, 100)      # quit state: disconnect follows


class TestConnectMatrix(unittest.TestCase):
    """'C <call>' onward from every way: AX.25 call -> connection manager, node/alias -> NET/ROM L4 circuit."""

    def setUp(self):
        _FakeL4Session.made = []
        p = mock.patch('ax25.ax25_netrom.l4_session.NetRomL4Session', _FakeL4Session)
        p.start()
        self.addCleanup(p.stop)

    @staticmethod
    def _cli(way, role='unknown'):
        node_cli = make_node_cli(way, role)
        start(node_cli)
        return node_cli

    def test_c_call_goes_ax25_with_the_user_as_link_partner(self):
        for way in WAYS:
            for role in ('unknown', 'neighbour', 'sysop'):
                with self.subTest(way=way, role=role):
                    node_cli = self._cli(way, role)
                    text = run(node_cli, 'C MD7TGT')
                    new_out(node_cli).assert_called_once()
                    kw = new_out(node_cli).call_args.kwargs
                    self.assertEqual(kw['dest_call'], 'MD7TGT')
                    self.assertEqual(kw['own_call'], cmf.ROLES[role]['call'])
                    self.assertIs(kw['link_conn'], node_cli._connection)
                    self.assertIn('Link setup', text)
                    self.assertEqual(node_cli.state_index, 4)

    def test_c_node_alias_opens_l4_circuit(self):
        for way in WAYS:
            for dest in ('FRN', FOREIGN_NODE):
                with self.subTest(way=way, dest=dest):
                    _FakeL4Session.made = []
                    node_cli = self._cli(way)
                    text = run(node_cli, f'C {dest}')
                    self.assertIn('Interlink setup', text)
                    self.assertEqual([(s.dest_call, s.own_call) for s in _FakeL4Session.made],
                                     [(FOREIGN_NODE, 'MD2USR')])
                    new_out(node_cli).assert_not_called()
                    self.assertTrue(node_cli._connection.is_link)

    def test_c_local_station_links_inside_the_host(self):
        """U-5: 'C <own station>' links the user to the local station (engine.local_connect, nothing on the air),
        on every way. (The unproven telnet guest gets no connect at all: test_telnet_guest_gets_no_onward_connect.)"""
        for way in WAYS:
            for dest in (LOCAL_BOX, 'BOX'):
                with self.subTest(way=way, dest=dest):
                    node_cli = self._cli(way)
                    with mock.patch.object(node_cli.engine, 'local_connect',
                                           return_value=(object(), '')) as local:
                        run(node_cli, f'C {dest}')
                    local.assert_called_once_with(node_cli._connection, dest)
                    new_out(node_cli).assert_not_called()
                    self.assertEqual(node_cli.state_index, 4)

    def test_c_local_station_refused_text(self):
        node_cli = self._cli('L4')
        with mock.patch.object(node_cli.engine, 'local_connect', return_value=(None, '*** BOX busy')):
            self.assertIn('*** BOX busy', run(node_cli, f'C {LOCAL_BOX}'))
        new_out(node_cli).assert_not_called()

    def test_telnet_guest_gets_no_onward_connect(self):
        for dest in ('MD7TGT', 'FRN', LOCAL_BOX):
            with self.subTest(dest=dest):
                _FakeL4Session.made = []
                node_cli = self._cli('TN_GUEST')
                text = run(node_cli, f'C {dest}')
                self.assertNotIn('setup', text.lower())
                new_out(node_cli).assert_not_called()
                self.assertEqual(_FakeL4Session.made, [])

    def test_input_while_setting_up_aborts(self):
        """TNN: any input while the onward link is set up cancels it (cliMain._s4 -> link_disco)."""
        for way in WAYS:
            with self.subTest(way=way):
                node_cli = self._cli(way)
                run(node_cli, 'C MD7TGT')
                self.assertIsNotNone(node_cli._connection.LINK_Connection)
                text = run(node_cli, 'x')
                node_cli._connection.link_disco.assert_called()
                self.assertEqual(node_cli.state_index, 1)
                self.assertRegex(text, PROMPT_RE)

    def test_busy_text_when_the_connect_is_refused(self):
        node_cli = self._cli('L4')
        new_out(node_cli).side_effect = None
        new_out(node_cli).return_value = (None, 'no port')
        self.assertIn('*** Link Busy', run(node_cli, 'C MD7TGT'))
        self.assertEqual(node_cli.state_index, 1)


def _l4_popt(engine):
    popt = mock.MagicMock()
    popt.get_routing_engine.return_value = engine
    popt.userDB = SimpleNamespace(get_entry=lambda call, add_new=True: None)
    popt.connection_manager = SimpleNamespace(l4_sessions={}, del_link=lambda uid: None,
                                              end_connection=lambda conn: None,
                                              update_conn_history=lambda *a, **k: None)
    popt.get_gui = lambda: None
    popt.get_bbs = lambda: None
    engine.popt = popt
    return popt


class TestRealL4Session(unittest.TestCase):
    """The same checks on a real NetRomL4Session with its real NodeCLI (incoming circuit, start_cli())."""

    def _session(self, call):
        from ax25.ax25_netrom import l4_session as l4mod
        from ax25.ax25_netrom.l4_session import NetRomL4Session
        engine = tnn_like_engine()
        sent = []
        engine.l4_send = lambda cir, data: sent.append(bytes(data)) or True
        engine.l4_disconnect = lambda cir: None
        popt = _l4_popt(engine)
        with mock.patch.object(NetRomL4Session, '_init_prp', lambda s: l4mod._DummyPRP()), \
                mock.patch('cli.cli_main.cliMain.DefaultCLI.load_fm_file', _load), \
                mock.patch('cfg.popt_config.POPT_CFG.get_converse_cfg', return_value={'host_links': []}), \
                mock.patch('cfg.popt_config.POPT_CFG.get_stat_CFG_fm_call',
                           return_value={'stat_parm_Call': NODE, 'stat_parm_cli': 'NODE'}):
            session = NetRomL4Session(popt, call, NODE, port_id=cmf.PORT_NETROM, incoming=True,
                                      circuit=SimpleNamespace(state=2, tx_in=deque(), numtx=0, origin_node=call))
            session.start_cli()
            session.cron()
        return session, b''.join(sent).decode('UTF-8', 'replace')

    def test_user_gets_node_cli_ctext_and_prompt(self):
        session, text = self._session('MD2USR')
        self.assertEqual(session.cli_type, 'NODE')
        self.assertIn(CTEXT, text)
        self.assertRegex(text, PROMPT_RE)

    def test_neighbour_as_person_gets_prompt(self):
        session, text = self._session(cmf.NEIGHBOUR)
        self.assertEqual(session.cli_type, 'NODE')
        self.assertRegex(text, PROMPT_RE)

    def test_neighbour_as_person_gets_ctext(self):
        """MX-1 on the real L4 session (fixed, DEV-CLI 7984ecd7)."""
        _session, text = self._session(cmf.NEIGHBOUR)
        self.assertIn(CTEXT, text)


class TestNoCliWays(unittest.TestCase):
    """The routing link never reaches a CLI (TNN: L3 traffic, no user session). The CLI matrix checks the cron
    path as well (tests/test_cli_conn_matrix.py TestRoutingLink)."""

    def test_routing_link_does_not_run_the_cli(self):
        from ax25.ax25_l3.ax25Connection import AX25Conn
        conn = SimpleNamespace(l3_link=object(), ft_obj=None, pipe=None, app_bind=None, cli_remote=True,
                               cli=mock.Mock())
        self.assertFalse(AX25Conn.exec_cli(conn, b'N\r'))
        conn.cli.cli_exec.assert_not_called()

    def test_user_connection_runs_the_cli(self):
        from ax25.ax25_l3.ax25Connection import AX25Conn
        conn = SimpleNamespace(l3_link=None, ft_obj=None, pipe=None, app_bind=None, cli_remote=True, cli=mock.Mock())
        self.assertTrue(AX25Conn.exec_cli(conn, b'N\r'))
        conn.cli.cli_exec.assert_called_once_with(b'N\r')


class TestReconnectAndAbort(unittest.TestCase):
    """After the onward link ends the user is back at the node prompt with '*** Reconnected to ...' (TNN recmsg);
    when the user goes, the onward link is ended (TNN: both sides of a link go together)."""

    @staticmethod
    def _uplink(user_conn, engine):
        from ax25.ax25_netrom import l4_session as l4mod
        from ax25.ax25_netrom.l4_session import NetRomL4Session
        popt = _l4_popt(engine)
        with mock.patch.object(NetRomL4Session, '_init_prp', lambda s: l4mod._DummyPRP()), \
                mock.patch.object(NetRomL4Session, '_init_cli', lambda s: setattr(s, 'cli', mock.Mock())):
            session = NetRomL4Session(popt, dest_call=FOREIGN_NODE, own_call=user_conn.to_call_str,
                                      port_id=cmf.PORT_RADIO)
        session.cli_remote = False
        session.cli_uplink = True
        session.dest_alias = 'FRN'
        session.LINK_Connection, session.is_link = user_conn, True
        session._get_engine = lambda: engine
        return session

    def test_l4_onward_end_returns_user_with_alias_and_node(self):
        for way in WAYS:
            for reason, text in (('disc', '*** Reconnected to POPTNO:MD1NODE'), ('busy', '*** Busy from FRN:MD3FRN'),
                                 ('failure', '*** Failure with FRN:MD3FRN')):
                with self.subTest(way=way, reason=reason):
                    user = _node_conn(way, 'unknown')
                    session = self._uplink(user, tnn_like_engine())
                    session._return_cli_user(reason)
                    user.request_cli_state.assert_called_once()
                    self.assertEqual(user.request_cli_state.call_args.args[0], 1)
                    self.assertIn(text, user.request_cli_state.call_args.kwargs['text'])
                    self.assertTrue(user.request_cli_state.call_args.kwargs['prompt'])
                    self.assertIsNone(session.LINK_Connection)

    @staticmethod
    def _l2_side(link, remote=True, link_state=5):
        """AX25Conn methods on a stand-in: the onward AX.25 link (remote=True) or the user's side."""
        from ax25.ax25_l3.ax25Connection import AX25Conn
        link.l3_state_id = link_state
        side = SimpleNamespace(is_link=True, LINK_Connection=link, is_link_remote=remote, is_digi=False,
                               uid='side', _popt_handler=mock.MagicMock())
        side.send_to_link = lambda inp: AX25Conn.send_to_link(side, inp)
        side.del_link = lambda: AX25Conn.del_link(side)
        side._end_linked_side = AX25Conn._end_linked_side
        side._linked_cli_state = AX25Conn._linked_cli_state
        return AX25Conn, side

    def test_l2_onward_end_returns_user_to_the_prompt(self):
        for way in WAYS:
            with self.subTest(way=way):
                user = _node_conn(way, 'unknown')
                user.send_sys_Msg_to_gui = mock.Mock()
                ax25conn, onward = self._l2_side(user)
                ax25conn.link_disco(onward, reconnect=True)
                user.tx_buf_rawData.buffer_write.assert_called_once()
                user.request_cli_state.assert_called_once()
                self.assertEqual(user.request_cli_state.call_args.args[0], 1)
                self.assertTrue(user.request_cli_state.call_args.kwargs['prompt'])

    def test_l2_onward_end_names_alias_and_node_like_tnn(self):
        """MX-2 (decision KOORDINATION: what TNN fixes, like TNN): TNN's recmsg names ALIAS:NODECALL on every
        way, as PoPT's L4 path does. AX25Conn.link_disco sends only the station call
        ('*** Reconnected to MD1NODE'). Owner DEV-AX25."""
        user = _node_conn('L2_P2', 'unknown')
        user.send_sys_Msg_to_gui = mock.Mock()
        user.own_port.popt_handler.get_routing_engine.return_value = tnn_like_engine(user.own_port.popt_handler)
        ax25conn, onward = self._l2_side(user)
        ax25conn.link_disco(onward, reconnect=True)
        user.tx_buf_rawData.buffer_write.assert_called_once_with(b'\r*** Reconnected to POPTNO:MD1NODE\r')

    def test_user_leaves_onward_link_is_ended(self):
        target = mock.MagicMock()
        ax25conn, user_side = self._l2_side(target, remote=False)
        ax25conn.link_disco(user_side)
        target.request_link_disco.assert_called_once()
        self.assertEqual(target.request_link_disco.call_args.args[0], 'link ended')

    def test_user_leaves_while_onward_link_is_set_up(self):
        target = mock.MagicMock()
        ax25conn, user_side = self._l2_side(target, remote=False, link_state=1)
        ax25conn.link_disco(user_side)
        target.request_link_disco.assert_called_once()
        self.assertEqual(target.request_link_disco.call_args.args[0], 'link ended during setup')
        self.assertIsNone(user_side.LINK_Connection)


if __name__ == '__main__':
    unittest.main()
