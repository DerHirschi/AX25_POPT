"""CLI connection matrix: what the CLI sends on connect and after it, per way, caller, called call and port.

Axis A (way, tests/conn_matrix_fake.py): L2 on the neighbour's radio port, L2 on a second radio port,
L2 via digi, AXIP, incoming NET/ROM L4, local link, telnet (proven / guest), the routing link itself.
Axis B (caller): unknown user, user in the UserDB, routing neighbour as a human, converse host, own second
station, sysop. Called call: the node call or another own call.
Axis C (port): port C-text '-' (PRIO 52 PORT_NO_CTEXT), station text variant on the port.
CLI types: NODE (all checks), BOX (C-text, new mail notice), MCAST (report only, see U2).

Checked: C-text, station ident, prompt, //N and #NAM# exchange, #REQUESTNAME, new mail notice (BOX),
bye text on QUIT, the rights request (the way never changes it; fixed level only for the telnet guest).

Expectations follow TNN and the decisions of DEV-Koordination (21.12., DECIDED below): no C-text only for
a node interlink the engine claimed and for a converse host on the way of its host link; a human always
gets it, whatever way. Decided errors stay red in TestKnownBugs (expectedFailure) until the owner's fix.
Report (DEV-Plan-Headless/berichte/CLI_VERBINDUNGSMATRIX.md):  python3 tests/test_cli_conn_matrix.py --table
"""
import sys
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import cli  # noqa: F401  (import cycle, see AGENTS/wissen)
from cli import station_texts as st
from cli.cli_frontends.cliNODE import NodeCLI
from cli.cli_frontends.cliBOX import BoxCLI
from cli.cli_frontends.cliMCAST import MCastCLI
from conn_matrix_fake import (FakeConn, WAYS, ROLES, NODE_CALL, STATION_CALL, PORT_RADIO, PORT_AXIP,
                              NEIGHBOUR, CONV_HOST, TELNET_GUEST_LEVEL)
from fnc.str_fnc import get_strTab

NOON = datetime(2026, 12, 22, 12, 0)        # fixed clock: no night schedule
USER_WAYS = tuple(WAYS)
TARGETS = (NODE_CALL, STATION_CALL)
TEXTS = {f'{NODE_CALL}.ctx': 'CTEXT-NORMAL', f'{NODE_CALL}.kurz.ctx': 'CTEXT-KURZ',
         f'{NODE_CALL}.btx': 'BYE-NORMAL', f'{NODE_CALL}.kurz.btx': 'BYE-KURZ'}


class _Noon(datetime):
    @classmethod
    def now(cls, tz=None):
        return NOON


class FakeBBS:
    bbs_id_flag = b'[PoPT-2.127-BFHM$]'
    features_flag = 'BFHM$'

    def get_new_pn_count_by_call(self, call):
        return 2

    def get_pms_cfg(self):
        return {'user': 'MD1BBS', 'regio': 'TEST', 'fwd_bbs_cfg': {}}

    def send_sysop_msg(self, **_kw):
        return True


class Cell:
    """ The CLI of one cell: connect, input, QUIT. Station texts and config of the station NODE_CALL. """
    def __init__(self, test, way, role, cli_typ='NODE', my_call=NODE_CALL, port_cfg=None, **conn_kw):
        self.test = test
        self.cfg = port_cfg or {}
        if cli_typ == 'BOX':
            conn_kw.setdefault('bbs', FakeBBS())
        self.conn = FakeConn(way, role, cli_typ, my_call=my_call, **conn_kw)
        self._patch('cli.station_texts.datetime', new=_Noon)
        self._patch('cli.cli_main.cliMain.POPT_CFG.get_station_text_cfg', create=True,
                    side_effect=lambda call: self.cfg)
        self._patch('cli.cli_main.cliMain.POPT_CFG.get_converse_cfg',
                    return_value={'host_links': self.conn.host_links})
        self._patch('cli.cli_main.cliMain.DefaultCLI.load_fm_file', new=lambda _s, name: TEXTS.get(name, ''))
        cls = {'NODE': NodeCLI, 'BOX': BoxCLI, 'MCAST': MCastCLI}[cli_typ]
        self.cli = cls(self.conn)
        self.cli._encoding = ('UTF-8', 'ignore')
        self.rights = MagicMock()
        self.rights.get_allowed_cli_commands.return_value = ['QUIT', 'BYE', 'NAME', 'I']
        self.rights.is_cli_right.return_value = False
        self.rights.is_remote_access_allowed.return_value = True
        self.rights.is_blocked.return_value = False
        self.cli.rights_manager = self.rights
        if cli_typ == 'BOX':
            self.cli._is_fwd_partner = lambda: False
            self.cli._login_gate = lambda: False

    def _patch(self, target, **kw):
        p = patch(target, **kw)
        p.start()
        self.test.addCleanup(p.stop)

    def connect(self) -> str:
        """ Incoming connect: state 0 like the first AX25Conn.exec_cli and NetRomL4Session.start_cli """
        self.conn.sent.clear()
        self.cli.change_cli_state(0)
        self.cli.cli_exec(b'')
        return self.conn.text()

    def send(self, line: bytes) -> str:
        self.conn.sent.clear()
        self.cli.cli_exec(line)
        return self.conn.text()

    def quit(self) -> str:
        self.conn.sent.clear()
        self.cli.cli_conn_cleanup = lambda: None
        self.cli._cmd_q()
        return self.conn.text()


def ident_in(out: str) -> bool:
    return '{PoPT' in out


# =====================================================================================================
# Expectation: C-text on connect (decisions of DEV-Koordination 21.12., see the report).
def expected_ctext(way: str, role: str, my_call: str = NODE_CALL):
    if role == 'convhost':
        return False     # U1: host link entry without mode = 'accept': no C-text on any way
    return True          # a human user, whatever way; also the neighbour's call (U7)


def known_bug(way: str, role: str, my_call: str = NODE_CALL, cli_typ: str = 'NODE') -> str:
    """ Cells that stay red until the owner's fix (asserted in TestKnownBugs, expectedFailure) """
    if cli_typ == 'MCAST' and role == 'convhost':
        return 'U2'
    if role == 'neighbour' and way in ('L2', 'L2_DIGI') and my_call == NODE_CALL:
        return 'U7'
    return ''


DECIDED = {
    'U1': "Converse-Host-Call: unterdrückt nach mode des host_links-Eintrags. 'l2' nur auf seinem Port, "
          "'l4' nur über L4, 'accept' oder ohne mode auf jedem Weg, 'tcp' und deaktiviert nie (DEV-CLI-Fix).",
    'U2': "MCast-Station: Es gilt dieselbe Regel wie bei NODE. Heute sendet MCastCLI.init den C-Text auch an "
          "Converse-Hosts. Fehler für DEV-Multicast/DEV-CLI.",
    'U3': "Ein Telnet-Gast ohne Login darf die UserDB des behaupteten Rufzeichens nicht ändern; #NAM#, "
          "#QTH# und #LOC# werden ignoriert. Fehler für DEV-CLI, Prüfung durch DEV-Security.",
    'U4': "Ein Telnet-Gast ohne Login sieht an der BOX keine PN-Zahl des behaupteten Rufzeichens. Fehler für "
          "DEV-BBS (Datenschutz).",
    'U5': "//SI (WinSTOP): Die Matrix wird nach dem Merge erweitert.",
    'U6': "Die Stationskennung {PoPT…} geht an jeden Weg und jede Rolle. Das bleibt so.",
    'U7': "Nachbar-Rufzeichen über L2 auf dem Port des Nachbarn an das Node-Rufzeichen: Der C-Text wird "
          "gesendet. Unterdrückt wird nur, wenn die Engine den Link wirklich beansprucht (l3_link). Fix: DEV-CLI.",
}


class TestConnectCtext(unittest.TestCase):
    """ C-text, ident, prompt on connect: way x role x called call """
    def test_matrix(self):
        for way in USER_WAYS:
            for role in ROLES:
                for my_call in TARGETS:
                    exp = expected_ctext(way, role, my_call)
                    with self.subTest(way=way, role=role, called=my_call):
                        out = Cell(self, way, role, my_call=my_call).connect()
                        self.assertTrue(ident_in(out), out)
                        self.assertIn(f'{my_call} (', out)                  # prompt
                        if not known_bug(way, role, my_call):
                            self.assertEqual('CTEXT-NORMAL' in out, exp, out)

    def test_mcast_same_rule(self):
        for way in USER_WAYS:
            for role in ROLES:
                if known_bug(way, role, NODE_CALL, 'MCAST'):
                    continue
                with self.subTest(way=way, role=role):
                    out = Cell(self, way, role, cli_typ='MCAST').connect()
                    self.assertEqual('CTEXT-NORMAL' in out, expected_ctext(way, role), out)

    def test_converse_host_by_mode(self):
        """ U1: the host link's mode decides on which way its call gets no C-text """
        def entry(**kw):
            return dict({'call': CONV_HOST, 'name': 'cv', 'enabled': True}, **kw)
        cases = [  # (entry, way, C-text?)
            (entry(mode='l2', port_id=PORT_RADIO), 'L2', False),
            (entry(mode='l2', port_id=PORT_RADIO), 'L2_P2', True),
            (entry(mode='l2', port_id=PORT_RADIO), 'L4', True),
            (entry(mode='l4'), 'L4', False),
            (entry(mode='l4'), 'L2', True),
            (entry(mode='accept'), 'L2', False),
            (entry(mode='accept'), 'TELNET', False),
            (entry(), 'L4', False),
            (entry(mode='tcp'), 'L2', True),
            (entry(mode='tcp'), 'TELNET', True),
            (entry(mode='accept', enabled=False), 'L2', True),
        ]
        for link, way, exp in cases:
            with self.subTest(link=link, way=way):
                out = Cell(self, way, 'convhost', host_links=(link,)).connect()
                self.assertEqual('CTEXT-NORMAL' in out, exp, out)

    def test_neighbour_over_l4_and_radio(self):
        """ The live error: the routing neighbour as a human gets the C-text over L4, over radio on another
            port, over AXIP, local link, telnet, and on the node's port when calling another own call """
        cases = [(w, NODE_CALL) for w in ('L4', 'L2_P2', 'AXIP', 'LOCAL', 'TELNET')]
        cases += [('L2', STATION_CALL), ('L2_DIGI', STATION_CALL)]
        for way, my_call in cases:
            with self.subTest(way=way, called=my_call):
                self.assertIn('CTEXT-NORMAL', Cell(self, way, 'neighbour', my_call=my_call).connect())

    def test_neighbour_peer_on_other_port(self):
        """ Peer known on the AXIP port: a connect from it over radio is a human """
        out = Cell(self, 'L2', 'neighbour', peers=((NEIGHBOUR, PORT_AXIP),)).connect()
        self.assertIn('CTEXT-NORMAL', out)

    def test_without_routing_engine(self):
        for way in ('L2', 'L4'):
            with self.subTest(way=way):
                self.assertIn('CTEXT-NORMAL', Cell(self, way, 'neighbour', engine=False).connect())

    def test_port_without_ctext(self):
        """ Axis C: port '-' wins on every way and for every role; ident and prompt still go """
        for way in USER_WAYS:
            for role in ROLES:
                with self.subTest(way=way, role=role):
                    cfg = {'port_variant': {WAYS[way]['port_id']: st.PORT_NO_CTEXT}}
                    out = Cell(self, way, role, port_cfg=cfg).connect()
                    self.assertNotIn('CTEXT', out)
                    self.assertTrue(ident_in(out))
                    self.assertIn(f'{NODE_CALL} (', out)

    def test_port_variant(self):
        """ Axis C: the variant of the connection's port (L4: the NET/ROM port, not the carrying one) """
        cfg = {'variants': ['kurz'], 'port_variant': {PORT_RADIO: 'kurz'}}
        for way in USER_WAYS:
            with self.subTest(way=way):
                out = Cell(self, way, 'userdb', port_cfg=cfg).connect()
                self.assertIn('CTEXT-KURZ' if WAYS[way]['port_id'] == PORT_RADIO else 'CTEXT-NORMAL', out)
        self.assertIn('CTEXT-NORMAL', Cell(self, 'L4', 'neighbour', port_cfg=cfg).connect())


class TestRoutingLink(unittest.TestCase):
    """ The routing link itself (AX25Conn.l3_link set): no CLI at all - no C-text, no prompt """
    @staticmethod
    def _conn(l3_link):
        return SimpleNamespace(l3_link=l3_link, ft_obj=None, pipe=None, app_bind=None, cli_remote=True,
                               is_link=False, cli=MagicMock())

    def test_l2_interlink_never_reaches_the_cli(self):
        from ax25.ax25_l3.ax25Connection import AX25Conn
        link = self._conn(object())
        self.assertFalse(AX25Conn.exec_cli(link, b''))
        self.assertFalse(AX25Conn._cron_cli(link))
        link.cli.cli_exec.assert_not_called()
        link.cli.cli_cron.assert_not_called()

    def test_user_connection_reaches_the_cli(self):
        from ax25.ax25_l3.ax25Connection import AX25Conn
        user = self._conn(None)
        self.assertTrue(AX25Conn.exec_cli(user, b''))
        user.cli.cli_exec.assert_called_once()

    def test_l4_start_only_incoming(self):
        from ax25.ax25_netrom.l4_session import NetRomL4Session
        for incoming in (True, False):
            sess = SimpleNamespace(_incoming_conn=incoming, cli=MagicMock())
            sess.cli._StateManager.state_exec.return_value = ''
            NetRomL4Session.start_cli(sess)
            self.assertEqual(sess.cli.change_cli_state.called, incoming)


class TestAfterConnect(unittest.TestCase):
    """ Name exchange and bye text: the same on every way and for every role """
    def test_name_back_to_popt_peer(self):
        # peer ident with '?' (does not know us): //N to a SYSOP peer, N to a NODE peer
        for way in USER_WAYS:
            for role in ROLES:
                with self.subTest(way=way, role=role):
                    c = Cell(self, way, role)
                    c.connect()
                    self.assertIn('//N Opa', c.send(b'{PoPT-2.127.55-4?}\r'))
                    c = Cell(self, way, role)
                    c.connect()
                    self.assertIn('\rN Opa', c.send(b'{PoPTNode-2.127.55-4?}\r'))

    def test_name_not_back_when_known(self):
        c = Cell(self, 'L4', 'neighbour')
        c.connect()
        self.assertNotIn('Opa', c.send(b'{PoPT-2.127.55-4}\r'))

    def test_nam_sets_userdb(self):
        for way in USER_WAYS:
            if way == 'TN_GUEST':
                continue               # U3: TestKnownBugs
            with self.subTest(way=way):
                c = Cell(self, way, 'unknown')
                c.connect()
                c.send(b'#NAM# Hans\r')
                self.assertEqual(c.conn.user_db_ent.Name, 'Hans')

    def test_requestname_answer(self):
        for way in USER_WAYS:
            with self.subTest(way=way):
                c = Cell(self, way, 'userdb')
                c.connect()
                self.assertIn('#NAM# Opa', c.send(b'#REQUESTNAME:+--#\r'))

    def test_bye_text(self):
        for way in USER_WAYS:
            for role in ROLES:
                with self.subTest(way=way, role=role):
                    c = Cell(self, way, role)
                    c.connect()
                    self.assertIn('BYE-NORMAL', c.quit())

    def test_bye_with_port_switch_and_variant(self):
        # '-' switches only the C-text off (TNN PORT CTEXT=0); the bye text stays
        c = Cell(self, 'L2', 'unknown', port_cfg={'port_variant': {PORT_RADIO: st.PORT_NO_CTEXT}})
        c.connect()
        self.assertIn('BYE-NORMAL', c.quit())
        c = Cell(self, 'L2', 'unknown', port_cfg={'variants': ['kurz'], 'port_variant': {PORT_RADIO: 'kurz'}})
        c.connect()
        self.assertIn('BYE-KURZ', c.quit())


class TestRights(unittest.TestCase):
    """ The way never changes the rights request (N60); only the telnet guest has a fixed level """
    def test_request_per_way(self):
        for way in USER_WAYS:
            for role in ROLES:
                with self.subTest(way=way, role=role):
                    c = Cell(self, way, role)
                    c.cli.get_allowed_cmds()
                    args, kw = c.rights.get_allowed_cli_commands.call_args
                    self.assertEqual(args[0], ROLES[role]['call'])
                    if way == 'TN_GUEST':
                        self.assertEqual(kw.get('level'), TELNET_GUEST_LEVEL)
                        self.assertTrue(c.cli.is_unproven_guest())
                    else:
                        self.assertNotIn('level', kw)
                        self.assertFalse(c.cli.is_unproven_guest())


class TestBox(unittest.TestCase):
    def test_box_ctext_and_mail_notice(self):
        """ BOX: C-text like NODE; new mail notice on every way but the telnet guest (U4) """
        for way in USER_WAYS:
            for role in ROLES:
                with self.subTest(way=way, role=role):
                    out = Cell(self, way, role, cli_typ='BOX').connect()
                    if way != 'TN_GUEST':
                        self.assertIn(MAIL_NOTICE, out)
                    if not known_bug(way, role, NODE_CALL, 'BOX'):
                        self.assertEqual('CTEXT-NORMAL' in out, expected_ctext(way, role), out)


MAIL_NOTICE = get_strTab('box_new_mail_ctext', 0).format(2).strip()


class TestKnownBugs(unittest.TestCase):
    """ Decided errors (DEV-Koordination 21.12.): red until the owner's fix. When a fix comes, the test
        is an unexpected success and fails the run: the owner removes the expectedFailure with the fix. """
    @unittest.expectedFailure
    def test_u2_mcast_no_ctext_to_converse_host(self):       # DEV-Multicast / DEV-CLI
        for way in USER_WAYS:
            self.assertNotIn('CTEXT', Cell(self, way, 'convhost', cli_typ='MCAST').connect())

    @unittest.expectedFailure
    def test_u3_guest_cannot_change_userdb(self):            # DEV-CLI, review DEV-Security
        c = Cell(self, 'TN_GUEST', 'userdb')
        c.connect()
        c.send(b'#NAM# Hans\r')
        c.send(b'#QTH# Irgendwo\r')
        c.send(b'#LOC# JO00AA\r')
        e = c.conn.user_db_ent
        self.assertEqual((e.Name, e.QTH, e.LOC), ('Anna', '', ''))

    @unittest.expectedFailure
    def test_u4_guest_sees_no_pn_count(self):                # DEV-BBS
        out = Cell(self, 'TN_GUEST', 'userdb', cli_typ='BOX').connect()
        self.assertNotIn(MAIL_NOTICE, out)

    @unittest.expectedFailure
    def test_u7_neighbour_call_on_its_port_unclaimed(self):  # DEV-CLI
        for way in ('L2', 'L2_DIGI'):
            for typ in ('NODE', 'BOX'):
                self.assertIn('CTEXT-NORMAL', Cell(self, way, 'neighbour', cli_typ=typ).connect())


# =====================================================================================================
# Report
def _actual(way, role, cli_typ='NODE', my_call=NODE_CALL, port_cfg=None) -> str:
    case = unittest.TestCase()
    try:
        return Cell(case, way, role, cli_typ=cli_typ, my_call=my_call, port_cfg=port_cfg).connect()
    finally:
        case.doCleanups()


def table() -> str:
    """ Markdown: expected / actual C-text per way, role and called call """
    sym = {True: 'ja', False: 'nein'}
    rows = ["| Weg | Rolle | gerufen | erwartet | NODE | BOX | MCAST | Port '-' |",
            '|---|---|---|---|---|---|---|---|']
    for way in USER_WAYS:
        for role in ROLES:
            for my_call in TARGETS:
                cells = ['ja' if 'CTEXT-NORMAL' in _actual(way, role, typ, my_call) else 'nein'
                         for typ in ('NODE', 'BOX', 'MCAST')]
                off = _actual(way, role, 'NODE', my_call, {'port_variant': {WAYS[way]['port_id']: st.PORT_NO_CTEXT}})
                exp = expected_ctext(way, role, my_call)
                bug = known_bug(way, role, my_call)
                mark = (f' **ROT ({bug})**' if bug else ' **ROT**') if (cells[0] == 'ja') != exp else ''
                called = 'Node' if my_call == NODE_CALL else 'Station'
                rows.append(f"| {way} | {role} | {called} | {sym[exp]} | {cells[0]}{mark} | {cells[1]} | "
                            f"{cells[2]} | {'ja' if 'CTEXT' in off else 'nein'} |")
    return '\n'.join(rows)


if __name__ == '__main__':
    if '--table' in sys.argv:
        print(table())
    else:
        unittest.main()
