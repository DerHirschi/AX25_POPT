"""
Node connection matrix (KOORDINATION, 21.12. ~23:40, report DEV-Plan-Protokoll/berichte/NODE_VERBINDUNGSMATRIX.md).

Live fault: a routing neighbour that called the node as a person got no C-text on any way, because the tests
varied the call but not the way. This matrix runs the real NodeCLI for every way x role (tests/conn_matrix_fakes.py,
shared with DEV-Plan-Headless's CLI matrix) and checks what TheNetNode does:

  ways   L2 direct, L2 over a digipeater, AXIP, incoming NET/ROM L4, Telnet  (+ routing link and L4 transit: no CLI)
  roles  user, routing neighbour as a person, foreign node, converse host, sysop
  checks identity line, C-text, prompt (default and TNN template), the commands C N R L MH INFO CONV BYE Q,
         rights per way (incl. telnet guest), 'C <call>' onward (AX.25, NET/ROM L4), abort while the link is set
         up, reconnect texts.

Expected behaviour is TNN (protocol knowledge, no TNN source). Known faults are marked with
unittest.expectedFailure and the report number (MX-n); they turn into 'unexpected success' once fixed, then the
decorator goes. Behaviour that is not clear (TNN vs. PoPT decision) is asserted as it is and listed as 'unklar' (U-n)
in the report. Calls are free inventions (MD<n>xxx).
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import re
import unittest
from collections import deque
from types import SimpleNamespace
from unittest import mock

from tests import conn_matrix_fakes as fx

NODE_CMDS = ('CONNECT', 'NODES', 'ROUTES', 'LINKS', 'MH', 'INFO', 'CONV', 'BYE', 'QUIT')
CTEXT = 'C-TEXT OF MD1NOD'
PROMPT_RE = re.compile(r'\rMD1NOD \(\d\d:\d\d:\d\d\)>$')


def run(node_cli, line: str) -> str:
    """One input line through the real CLI input path (cli_exec -> state machine -> command)."""
    node_cli.conn.sent.clear()
    with mock.patch('cli.cli_main.cliMain.DefaultCLI.load_fm_file', node_cli._matrix_load):
        node_cli.cli_exec(line.encode() + b'\r')
    return fx.sent_text(node_cli.conn)


def start(node_cli) -> str:
    """State 0 like after the SABM / L4 CONREQ: identity line, C-text, prompt."""
    node_cli.conn.sent.clear()
    node_cli._s0()
    return fx.sent_text(node_cli.conn)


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
        for way in fx.WAYS:
            for role in fx.ROLES:
                with self.subTest(way=way, role=role):
                    text = start(fx.make_node_cli(way, role))
                    self.assertTrue(text.startswith('{PoPTNode-'), text[:40])
                    self.assertRegex(text, PROMPT_RE)

    def test_ctext_for_user_foreign_node_sysop_on_every_way(self):
        for way in fx.WAYS:
            for role in ('user', 'foreign_node', 'sysop'):
                with self.subTest(way=way, role=role):
                    self.assertIn(CTEXT, start(fx.make_node_cli(way, role)))

    @unittest.expectedFailure
    def test_ctext_for_neighbour_as_person_off_its_interlink(self):
        """MX-1 (live fault): TNN sends the C-text to every user session; only the interlink (the neighbour's
        call on its link port to the node call) gets none. PoPT suppresses it for every connection whose call
        is in db.peers (cliMain._ctext_suppressed -> station_texts.is_link_partner), on every way. Ways off the
        interlink: AXIP (other port), incoming L4, Telnet. Fix: DEV-CLI (CLI>PLAN-PROTOKOLL-1)."""
        missing = [way for way in ('axip', 'l4_in', 'telnet')
                   if CTEXT not in start(fx.make_node_cli(way, 'neighbour'))]
        self.assertEqual(missing, [])

    def test_no_ctext_for_neighbour_on_its_interlink(self):
        """TNN: L2 on the neighbour's link port to the node call is the interlink -> no C-text (also after the
        MX-1 fix, DEV-CLI). Identity and prompt still go out."""
        text = start(fx.make_node_cli('l2', 'neighbour'))
        self.assertNotIn(CTEXT, text)
        self.assertRegex(text, PROMPT_RE)

    def test_ctext_neighbour_over_digi_on_its_port_as_it_is(self):
        """U-8: the neighbour over a digipeater on its link port to the node call: no C-text today (and with the
        DEV-CLI fix, which looks at port and call only). TNN's link entry carries the digi path; unclear."""
        self.assertNotIn(CTEXT, start(fx.make_node_cli('digi', 'neighbour')))

    def test_ctext_converse_host_as_it_is(self):
        """U-1: a converse host call gets no C-text on any way (station_texts.is_link_partner, host_links).
        The fixtures build host_links with mode 'accept': per DEV-CLI's rule (CLI>PLAN-PROTOKOLL-1) that mode
        suppresses on every way; 'l2' only on its port, 'l4' only over L4, 'tcp'/disabled never."""
        for way in fx.WAYS:
            with self.subTest(way=way):
                text = start(fx.make_node_cli(way, 'conv_host'))
                self.assertNotIn(CTEXT, text)
                self.assertRegex(text, PROMPT_RE)

    def test_tnn_prompt_template_on_every_way(self):
        for way in fx.WAYS:
            with self.subTest(way=way):
                text = start(fx.make_node_cli(way, 'user', prompt='$destCall de $ownCall ($hhmm)>'))
                self.assertRegex(text, r'\rMD5USR de MD1NOD \(\d\d:\d\d\)>$')

    def test_ctext_off_on_the_port(self):
        """PORT n CTEXT=0 (station text config '-'): no C-text, identity and prompt stay."""
        with mock.patch('cli.station_texts.ctext_off', return_value=True):
            text = start(fx.make_node_cli('l2', 'user'))
        self.assertNotIn(CTEXT, text)
        self.assertRegex(text, PROMPT_RE)


class TestRightsMatrix(unittest.TestCase):
    """What a role may do must not depend on the way (TNN: an L4 or digi user is a user like any other).
    Exception: an unproven telnet guest (fixed level)."""

    def _allowed(self, way, role, guest=False):
        return set(fx.make_node_cli(way, role, guest=guest).get_allowed_cmds())

    def test_same_rights_on_every_way(self):
        for role in fx.ROLES:
            ref = self._allowed('l2', role)
            for way in fx.WAYS[1:]:
                with self.subTest(role=role, way=way):
                    self.assertEqual(self._allowed(way, role), ref)

    def test_node_commands_for_every_role_and_way(self):
        for way in fx.WAYS:
            for role in fx.ROLES:
                with self.subTest(way=way, role=role):
                    allowed = self._allowed(way, role)
                    self.assertEqual([c for c in NODE_CMDS if c not in allowed], [])

    def test_sysop_has_more(self):
        self.assertLess(self._allowed('l4_in', 'user'), self._allowed('l4_in', 'sysop'))

    def test_telnet_guest_is_limited(self):
        guest = self._allowed('telnet', 'user', guest=True)
        self.assertLess(guest, self._allowed('telnet', 'user'))
        node_cli = fx.make_node_cli('telnet', 'user', guest=True)
        self.assertTrue(node_cli.is_unproven_guest())


class TestCommandsMatrix(unittest.TestCase):
    """N R L MH INFO CONV BYE Q through the real input path on every way (user)."""

    def _cli(self, way, role='user'):
        node_cli = fx.make_node_cli(way, role)
        start(node_cli)
        return node_cli

    def test_nodes_routes_links(self):
        for way in fx.WAYS:
            with self.subTest(way=way):
                node_cli = self._cli(way)
                nodes = run(node_cli, 'N')
                self.assertIn('POPTNO:MD1NOD> Nodes', nodes)
                self.assertIn('FRN:MD3FRN', nodes)
                self.assertIn('Routes of POPTNO:MD1NOD', run(node_cli, 'R'))
                links = run(node_cli, 'L')
                self.assertIn('Links of POPTNO:MD1NOD', links)
                self.assertIn('NBR:MD2NBR', links)
                self.assertRegex(links, PROMPT_RE)

    def test_mh_and_info(self):
        for way in fx.WAYS:
            with self.subTest(way=way):
                node_cli = self._cli(way)
                self.assertRegex(run(node_cli, 'MH'), PROMPT_RE)
                self.assertIn('INFO-TEXT', run(node_cli, 'I'))

    def test_conv_enters_the_converse(self):
        for way in fx.WAYS:
            with self.subTest(way=way):
                node_cli = self._cli(way)
                run(node_cli, 'CONV')
                node_cli.conn.enter_converse_cli.assert_called()

    def test_bye_and_quit(self):
        for way in fx.WAYS:
            for line in ('B', 'BYE', 'Q', 'QUIT'):
                with self.subTest(way=way, line=line):
                    node_cli = self._cli(way)
                    text = run(node_cli, line)
                    self.assertIn('BYE-TEXT', text)
                    self.assertEqual(node_cli._crone_state_index, 100)      # quit state: disconnect follows


class TestConnectMatrix(unittest.TestCase):
    """'C <call>' onward from every way: AX.25 call -> connection manager, node/alias -> NET/ROM L4 circuit."""

    def setUp(self):
        _FakeL4Session.made = []
        p = mock.patch('ax25.ax25_netrom.l4_session.NetRomL4Session', _FakeL4Session)
        p.start()
        self.addCleanup(p.stop)

    def _cli(self, way, role='user', guest=False):
        node_cli = fx.make_node_cli(way, role, guest=guest)
        start(node_cli)
        return node_cli

    def test_c_call_goes_ax25_with_the_user_as_link_partner(self):
        for way in fx.WAYS:
            for role in ('user', 'neighbour', 'sysop'):
                with self.subTest(way=way, role=role):
                    node_cli = self._cli(way, role)
                    text = run(node_cli, 'C MD7TGT')
                    new_out = node_cli.handler.connection_manager.new_outgoing_connection
                    new_out.assert_called_once()
                    kw = new_out.call_args.kwargs
                    self.assertEqual(kw['dest_call'], 'MD7TGT')
                    self.assertEqual(kw['own_call'], fx.CALLS[role])
                    self.assertIs(kw['link_conn'], node_cli.conn)
                    self.assertIn('Link setup', text)
                    self.assertEqual(node_cli.state_index, 4)

    def test_c_node_alias_opens_l4_circuit(self):
        for way in fx.WAYS:
            for dest in ('FRN', 'MD3FRN'):
                with self.subTest(way=way, dest=dest):
                    _FakeL4Session.made = []
                    node_cli = self._cli(way)
                    text = run(node_cli, f'C {dest}')
                    self.assertIn('Interlink setup', text)
                    self.assertEqual([(s.dest_call, s.own_call) for s in _FakeL4Session.made],
                                     [('MD3FRN', 'MD5USR')])
                    node_cli.handler.connection_manager.new_outgoing_connection.assert_not_called()
                    self.assertTrue(node_cli.conn.is_link)

    def test_telnet_guest_gets_no_onward_connect(self):
        for dest in ('MD7TGT', 'FRN'):
            with self.subTest(dest=dest):
                _FakeL4Session.made = []
                node_cli = self._cli('telnet', guest=True)
                text = run(node_cli, f'C {dest}')
                self.assertNotIn('setup', text.lower())
                node_cli.handler.connection_manager.new_outgoing_connection.assert_not_called()
                self.assertEqual(_FakeL4Session.made, [])

    def test_input_while_setting_up_aborts(self):
        """TNN: any input while the onward link is set up cancels it (cliMain._s4 -> link_disco)."""
        for way in fx.WAYS:
            with self.subTest(way=way):
                node_cli = self._cli(way)
                run(node_cli, 'C MD7TGT')
                run(node_cli, 'x')
                node_cli.conn.link_disco.assert_called()

    def test_busy_text_when_the_connect_is_refused(self):
        node_cli = self._cli('l4_in')
        node_cli.handler.connection_manager.new_outgoing_connection.return_value = (None, 'no port')
        text = run(node_cli, 'C MD7TGT')
        self.assertIn('*** Link Busy', text)
        self.assertEqual(node_cli.state_index, 1)


class TestRealL4Session(unittest.TestCase):
    """The same checks on a real NetRomL4Session with its real NodeCLI (incoming circuit, start_cli())."""

    def _session(self, role):
        from ax25.ax25_netrom import l4_session as l4mod
        from ax25.ax25_netrom.l4_session import NetRomL4Session
        engine = fx.tnn_like_engine()
        sent = []
        engine.l4_send = lambda cir, data: sent.append(bytes(data)) or True
        engine.l4_disconnect = lambda cir: None
        popt = fx.make_handler(engine)
        popt.connection_manager = SimpleNamespace(l4_sessions={}, del_link=lambda uid: None,
                                                  end_connection=lambda conn: None,
                                                  update_conn_history=lambda *a, **k: None)
        popt.get_gui = lambda: None
        popt.get_bbs = lambda: None
        engine.popt = popt
        call = fx.CALLS[role]
        texts = {'ctx': CTEXT}
        with mock.patch.object(NetRomL4Session, '_init_prp', lambda s: l4mod._DummyPRP()), \
                mock.patch('cli.cli_main.cliMain.DefaultCLI.load_fm_file',
                           lambda self, name: texts.get(name.rsplit('.', 1)[-1], '')), \
                mock.patch('cfg.popt_config.POPT_CFG.get_converse_cfg', return_value=fx.converse_cfg()), \
                mock.patch('cfg.popt_config.POPT_CFG.get_stat_CFG_fm_call',
                           return_value={'stat_parm_Call': fx.STATION, 'stat_parm_cli': 'NODE'}):
            session = NetRomL4Session(popt, call, fx.NODE_CALL, port_id=0, incoming=True,
                                      circuit=SimpleNamespace(state=2, tx_in=deque(), numtx=0, origin_node=call))
            session.start_cli()
            session.cron()
        return session, b''.join(sent).decode('UTF-8', 'replace')

    def test_user_gets_node_cli_ctext_and_prompt(self):
        session, text = self._session('user')
        self.assertEqual(session.cli_type, 'NODE')
        self.assertIn(CTEXT, text)
        self.assertRegex(text, PROMPT_RE)

    def test_neighbour_as_person_gets_prompt(self):
        session, text = self._session('neighbour')
        self.assertEqual(session.cli_type, 'NODE')
        self.assertRegex(text, PROMPT_RE)

    @unittest.expectedFailure
    def test_neighbour_as_person_gets_ctext(self):
        """MX-1 on the real L4 session."""
        _session, text = self._session('neighbour')
        self.assertIn(CTEXT, text)


class TestNoCliWays(unittest.TestCase):
    """Routing link and L4 transit never reach a CLI (TNN: L3 traffic, no user session)."""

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

    def _uplink(self, user_conn, engine):
        from ax25.ax25_netrom import l4_session as l4mod
        from ax25.ax25_netrom.l4_session import NetRomL4Session
        popt = fx.make_handler(engine)
        popt.connection_manager = SimpleNamespace(l4_sessions={}, del_link=lambda uid: None,
                                                  end_connection=lambda conn: None,
                                                  update_conn_history=lambda *a, **k: None)
        engine.popt = popt
        with mock.patch.object(NetRomL4Session, '_init_prp', lambda s: l4mod._DummyPRP()), \
                mock.patch.object(NetRomL4Session, '_init_cli', lambda s: setattr(s, 'cli', mock.Mock())):
            session = NetRomL4Session(popt, dest_call='MD3FRN', own_call=user_conn.to_call_str, port_id=0)
        session.cli_remote = False
        session.cli_uplink = True
        session.dest_alias = 'FRN'
        session.LINK_Connection, session.is_link = user_conn, True
        session._get_engine = lambda: engine
        return session

    def test_l4_onward_end_returns_user_with_alias_and_node(self):
        for way in fx.WAYS:
            for reason, text in (('disc', '*** Reconnected to POPTNO:MD1NOD'), ('busy', '*** Busy from FRN:MD3FRN'),
                                 ('failure', '*** Failure with FRN:MD3FRN')):
                with self.subTest(way=way, reason=reason):
                    node_cli = fx.make_node_cli(way, 'user')
                    session = self._uplink(node_cli.conn, node_cli.engine)
                    session._return_cli_user(reason)
                    req = node_cli.conn.request_cli_state
                    req.assert_called_once()
                    self.assertEqual(req.call_args.args[0], 1)
                    self.assertIn(text, req.call_args.kwargs['text'])
                    self.assertTrue(req.call_args.kwargs['prompt'])
                    self.assertIsNone(session.LINK_Connection)

    def _l2_side(self, link, remote=True, link_state=5):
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

    def test_l2_onward_end_returns_user_with_station_call(self):
        """U-2: over L2 the text names only the station call (L4: ALIAS:CALL)."""
        for way in fx.WAYS:
            with self.subTest(way=way):
                user = fx.make_node_cli(way, 'user').conn
                ax25conn, onward = self._l2_side(user)
                ax25conn.link_disco(onward, reconnect=True)
                user.tx_buf_rawData.buffer_write.assert_called_once_with(b'\r*** Reconnected to MD1NOD\r')
                user.request_cli_state.assert_called_once()
                self.assertEqual(user.request_cli_state.call_args.args[0], 1)
                self.assertTrue(user.request_cli_state.call_args.kwargs['prompt'])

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
