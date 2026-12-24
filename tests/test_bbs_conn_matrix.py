"""BBS connection matrix (KOORDINATION, live bug 'routing neighbour calling as a human got no C-text'):
every way into the BBS x every role, checked on what the caller sees and what the BBS does.

Ways and roles come from tests/conn_matrix_fake.py (shared with the CLI matrix of DEV-Plan-Headless); the
BBS needs three more traits of the real connection (BbsConn below). The BBS itself is a fake (get_bbs);
BoxCLI is the real one, with its real C-text loading and suppression. No ports, no network.

Reference: FBB and OpenBCM. A test marked @expectedFailure states the wanted behaviour of a finding
(report DEV-Plan-Wizard/berichte/BBS_VERBINDUNGSMATRIX.md); it is reported to DEV-BBS, not fixed here.
Tests named test_ist_* pin today's behaviour where the wanted one is still open (table 'Unklar').
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import importlib.util
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from conn_matrix_fake import FakeConn, NEIGHBOUR, CONV_HOST, PORT_RADIO, PORT_AXIP
from bbs import bbs_user_login
from bbs.bbs_constant import GET_MSG_STRUC
from cli.cli_const import CLI_DEF_CMD_BOX, CLI_GUEST_CMDS
from cli.cli_main import login_pw as lp

# B4 (/EX in any case, Ctrl-Z anywhere) is fixed by DEV-BBS in feature/bbs-rework (bbs/bbs_submit.py, not in
# r38): there these tests must pass, before it they are expected failures
_B4_FIXED = importlib.util.find_spec('bbs.bbs_submit') is not None
expected_failure_until_b4 = (lambda f: f) if _B4_FIXED else unittest.expectedFailure

BBS_CALL = 'MD1BBS'
CTEXT = 'CTEXT-MD1BBS-WILLKOMMEN\r'
OUR_SID = '[PoPT-2.127-BFHM$]'
HUMAN_WAYS = ('L2', 'L2_P2', 'L2_DIGI', 'AXIP', 'L4', 'LOCAL', 'TELNET', 'TN_GUEST')
# forward partners by software: call and the SID they send
PARTNERS = {
    'FBB':     ('MD5FBB', '[FBB-7.0.10-AB1FHMRX$]'),
    'OpenBCM': ('MD5BCM', '[BCM-1.36-AB1FHMRX$]'),
    'BayCom':  ('MD5BAY', '[BAYCOM-1.40-HM$]'),
    'PoPT':    ('MD5PPT', '[PoPT-2.127-BFHM$]'),
}

# the BBS-relevant traits of the real connection of each way (bbs/bbs_fwd_partner.conn_way)
_PORT_TRAITS = {
    'AXIP':     dict(port_kind='AX25', port_typ='AXIP'),
    'TELNET':   dict(port_kind='TELNET', port_typ='TELNET'),
    'TN_GUEST': dict(port_kind='TELNET', port_typ='TELNET'),
}
# Telnet reaches the BBS through the port's node station and a local link (virtual_l2.py): as LOCAL
_LOCAL_LINK = ('LOCAL', 'TELNET', 'TN_GUEST')


class BbsConn(FakeConn):
    """ FakeConn plus what the BBS reads: is_local_link(), own_port.port_kind/port_typ, bbsFwd_start. """
    def __init__(self, way, role, call=None, typ='', new_user=False, **kw):
        super().__init__(way, role, cli_typ='BOX', **kw)
        traits = _PORT_TRAITS.get(way, dict(port_kind='AX25', port_typ='KISSTCP'))
        for key, value in traits.items():
            setattr(self.own_port, key, value)
        if way == 'L4':
            pass                     # the circuit (FakeConn) makes it L4
        else:
            self.circuit = None
        self._local = way in _LOCAL_LINK
        if call:
            self.to_call_str = call
        self.user_db_ent.TYP = typ
        self.user_db_ent.bbs_newUser = new_user
        self.fwd_started = []

    def is_local_link(self):
        return self._local

    def clear_tx_buff(self):
        pass

    def bbsFwd_start(self):
        self.fwd_started.append(True)
        return True


def fake_bbs(partners=None, new_mail=0):
    bbs = MagicMock()
    bbs.get_pms_cfg.return_value = {'user': BBS_CALL, 'regio': 'TEST', 'fwd_bbs_cfg': dict(partners or {}),
                                    'local_theme': [], 'local_dist': []}
    bbs.bbs_id_flag = OUR_SID.encode()
    bbs.features_flag = 'BFHM'
    bbs.get_new_pn_count_by_call.return_value = new_mail
    # stored mails, whichever way the BBS stores them (r38: new_msg + add_cli_msg_to_fwd_by_id;
    # feature/bbs-rework: submit_prepared) - so the matrix runs on both
    bbs.stored = []
    bbs.new_msg.side_effect = lambda msg: bbs.stored.append(dict(msg)) or 42
    bbs.add_cli_msg_to_fwd_by_id.return_value = ('42-MD1BBS', ['MD2BBS'])
    bbs.submit_prepared.side_effect = lambda msg, **kw: bbs.stored.append(dict(msg)) or dict(
        ok=True, mid=42, bid='42-MD1BBS', fwd_bbs=['MD2BBS'], size=len(msg.get('msg', b'')), text_key='', args=())
    return bbs


def partner_cfg(call, way='L2', l4=False):
    port = {'AXIP': PORT_AXIP}.get(way, PORT_RADIO)
    cfg = {'dest_call': call, 'port_id': port, 'fwd_in_l4': l4}
    if way == 'AXIP':
        cfg['axip_add'] = ('192.0.2.10', 10093)
    return {call.split('-')[0]: cfg}


class _Base(unittest.TestCase):
    def setUp(self):
        bbs_user_login.reset()
        self.pw = {}            # base call -> (type, password)
        self.security = MagicMock()
        self.security.login_wait.return_value = 0.0
        patches = (
            patch('cli.cli_main.cliMain.DefaultCLI.load_fm_file',
                  side_effect=lambda name, *a, **k: CTEXT if str(name).endswith('.ctx') else ''),
            patch('cfg.popt_config.POPT_CFG.get_converse_cfg',
                  return_value={'host_links': [{'call': CONV_HOST, 'name': 'cv'}]}),
            patch('cfg.popt_config.POPT_CFG.get_station_text_cfg', return_value={}, create=True),
            patch('cfg.popt_config.POPT_CFG.get_stat_CFG_keys', return_value=['MD1NODE']),
            patch('bbs.bbs_user_login.user_pw_cfg',
                  side_effect=lambda db, call: self.pw.get(bbs_user_login.base_call(call), (lp.PW_TYPE_OFF, ''))),
            patch('cli.cli_frontends.cliBOX.get_security', return_value=self.security),
        )
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def box(self, way, role='userdb', call=None, typ='', new_user=False, partners=None, new_mail=0,
            allowed=None, **kw):
        from cli.cli_frontends.cliBOX import BoxCLI
        bbs = fake_bbs(partners, new_mail)
        conn = BbsConn(way, role, call=call, typ=typ, new_user=new_user, bbs=bbs, **kw)
        conn.own_port.popt_handler.userDB = MagicMock()
        c = BoxCLI(conn)
        c._aprs_chat_cmds = MagicMock()
        c._aprs_chat_cmds.aprs_cText_noty.return_value = ''
        c.rights_manager = MagicMock()
        c.rights_manager.is_remote_access_allowed.return_value = True
        c.rights_manager.get_allowed_cli_commands.return_value = list(CLI_DEF_CMD_BOX if allowed is None
                                                                      else allowed)
        c.rights_manager.is_cli_right.return_value = False
        return c, conn, bbs

    def welcome(self, way, **kw):
        c, conn, bbs = self.box(way, **kw)
        c._s0()
        return c, conn, bbs, conn.text()

    @staticmethod
    def feed(c, conn, text):
        conn.sent.clear()
        c.cli_exec(text.encode('latin-1') if isinstance(text, str) else text)
        return conn.text()


# =====================================================================================================
# 1. Welcome: SID line, C-text, new-mail hint, prompt - per way and role
class TestWelcome(_Base):

    def test_user_every_way(self):
        for way in HUMAN_WAYS:
            with self.subTest(way=way):
                _c, _conn, _bbs, out = self.welcome(way, new_mail=2)
                self.assertTrue(out.startswith(OUR_SID + '\r'), out)       # FBB: SID first
                self.assertIn(CTEXT, out)
                if way != 'TN_GUEST':       # the guest: decided error U4 (DEV-BBS), in test_cli_conn_matrix
                    self.assertIn('2', out.split(CTEXT, 1)[1])              # new-mail hint after the C-text
                self.assertRegex(out, r'\(\d\d:\d\d:\d\d\) MD1NODE>\r$')     # prompt last

    def test_new_user_every_way(self):
        """ Unknown user: C-text, then the language menu (registration), the sysop gets a PN.
            A Telnet guest without login only claims its call: no registration (U3 / MUSS-1, DEV-Security),
            the entry keeps bbs_newUser for the real user. """
        for way in HUMAN_WAYS:
            with self.subTest(way=way):
                c, _conn, bbs, out = self.welcome(way, role='unknown', new_user=True)
                self.assertIn(CTEXT, out)
                self.assertTrue(out.rstrip().endswith('>'), out)
                if way == 'TN_GUEST':
                    self.assertEqual(c.state_index, 1)
                    self.assertIn('Guest', out)
                    self.assertTrue(c._user_db_ent.bbs_newUser)
                    bbs.send_sysop_msg.assert_not_called()
                    continue
                self.assertEqual(c.state_index, 9)
                bbs.send_sysop_msg.assert_called_once()

    def test_roles_every_way(self):
        """ Known user, sysop (SYS password set) and a second own call: the same user BBS everywhere. """
        for role in ('userdb', 'sysop', 'own2'):
            for way in HUMAN_WAYS:
                with self.subTest(role=role, way=way):
                    c, _conn, _bbs, out = self.welcome(way, role=role)
                    self.assertIn(CTEXT, out)
                    self.assertEqual(c.state_index, 1)

    def test_neighbour_other_ssid_gets_ctext(self):
        for way in HUMAN_WAYS:
            with self.subTest(way=way):
                *_x, out = self.welcome(way, role='neighbour', call=NEIGHBOUR + '-2')
                self.assertIn(CTEXT, out)

    def test_neighbour_as_human_gets_ctext(self):
        """ FINDING B1 (the live bug in the BBS): a routing neighbour calling as a human under its peer call
        gets no C-text on any way. cliMain._ctext_suppressed (PRIO 52, TNN send_ctext) also runs for
        the BBS; FBB/OpenBCM greet every caller, TNN suppresses only on the node interlink.
        Decided (DEV-Koordination 21.12., U7 of the CLI matrix): no C-text only when the routing engine
        really claimed the link; fix DEV-CLI in cliMain, which removes this marker with it. """
        missing = [way for way in HUMAN_WAYS if CTEXT not in self.welcome(way, role='neighbour')[3]]
        self.assertEqual(missing, [])

    def test_converse_host_no_ctext(self):
        """ Decided (DEV-Koordination 21.12., U1 of the CLI matrix): a host link entry without mode
        ('accept') gets no C-text on any way - also at the BOX. The mode rules are in the CLI matrix. """
        for way in HUMAN_WAYS:
            with self.subTest(way=way):
                self.assertNotIn(CTEXT, self.welcome(way, role='convhost')[3])

    def test_userdb_typ_node_human_gets_ctext(self):
        """ B2 (fixed by DEV-BBS 3fc6b344, decision of the coordination): the UserDB type NODE/BBS/SYS-BBS
        decides nothing any more; only a configured partner or a BBS connection is a remote station. """
        missing = [typ for typ in ('NODE', 'BBS', 'SYS-BBS') if CTEXT not in self.welcome('L2', typ=typ)[3]]
        self.assertEqual(missing, [])

    def test_userdb_ctext_overrides(self):
        c, conn, _bbs = self.box('L2')
        self.assertEqual(c._c_text, CTEXT)
        conn2 = BbsConn('L2', 'userdb', bbs=fake_bbs())
        conn2.user_db_ent.CText = 'EIGENER-TEXT\r'
        conn2.own_port.popt_handler.userDB = MagicMock()
        from cli.cli_frontends.cliBOX import BoxCLI
        self.assertEqual(BoxCLI(conn2)._c_text, 'EIGENER-TEXT\r')


# =====================================================================================================
# 2. SID exchange and forward recognition
class TestForward(_Base):

    def test_partner_gets_sid_without_ctext_then_forward(self):
        for soft, (call, sid) in PARTNERS.items():
            for way in ('L2', 'L2_DIGI', 'AXIP'):
                with self.subTest(soft=soft, way=way):
                    c, conn, _bbs, out = self.welcome(way, call=call, partners=partner_cfg(call, way))
                    self.assertNotIn(CTEXT, out)
                    self.assertTrue(out.startswith('[PoPT'), out)
                    self.feed(c, conn, sid + '\r')
                    self.assertEqual(conn.fwd_started, [True])

    def test_partner_over_l4(self):
        call, sid = PARTNERS['FBB']
        c, conn, _bbs, out = self.welcome('L4', call=call, partners=partner_cfg(call, l4=True))
        self.assertNotIn(CTEXT, out)
        self.feed(c, conn, sid + '\r')
        self.assertEqual(conn.fwd_started, [True])

    def test_partner_over_l4_not_enabled(self):
        call, sid = PARTNERS['OpenBCM']
        c, conn, bbs, out = self.welcome('L4', call=call, partners=partner_cfg(call, l4=False))
        self.assertIn(CTEXT, out)                                      # a normal user there
        answer = self.feed(c, conn, sid + '\r')
        self.assertIn('*** Forward over NET/ROM L4 is not enabled here', answer)
        self.assertEqual(conn.fwd_started, [])
        bbs.note_refused_fwd.assert_called_once()

    def test_partner_never_over_telnet_or_local_link(self):
        call, sid = PARTNERS['FBB']
        for way in ('LOCAL', 'TELNET', 'TN_GUEST'):
            with self.subTest(way=way):
                c, conn, _bbs, out = self.welcome(way, call=call, partners=partner_cfg(call))
                self.assertIn(CTEXT, out)
                self.assertIn('*** No forward partner here', self.feed(c, conn, sid + '\r'))
                self.assertEqual(conn.fwd_started, [])

    def test_partner_wrong_port_is_a_user(self):
        # another SSID on the right way is the partner (user decision BBS-76), the wrong port is not
        call, sid = PARTNERS['FBB']
        for way, caller in (('L2_P2', call), ('L2_P2', call + '-1')):
            with self.subTest(way=way, caller=caller):
                c, conn, _bbs, out = self.welcome(way, call=caller, partners=partner_cfg(call))
                self.assertIn(CTEXT, out)
                self.assertIn('*** No forward partner here', self.feed(c, conn, sid + '\r'))

    def test_axip_partner_other_address(self):
        call, sid = PARTNERS['PoPT']
        cfg = partner_cfg(call, 'AXIP')
        cfg[call]['axip_add'] = ('198.51.100.7', 10093)
        c, conn, _bbs, out = self.welcome('AXIP', call=call, partners=cfg)
        self.assertIn(CTEXT, out)
        self.assertIn('*** No forward partner here', self.feed(c, conn, sid + '\r'))
        _c, _conn, bbs = c, conn, c._bbs
        bbs.note_refused_fwd.assert_called_once()

    def test_non_partner_sends_bbs_sid(self):
        for way in HUMAN_WAYS:
            with self.subTest(way=way):
                c, conn, bbs, _out = self.welcome(way)
                self.assertIn('*** No forward partner here', self.feed(c, conn, PARTNERS['FBB'][1] + '\r'))
                self.assertEqual(c._crone_state_index, 100)
                bbs.note_refused_fwd.assert_not_called()          # sysop PN only for a configured partner

    def test_partner_as_human(self):
        """ U1 (decided, DEV-BBS 3fc6b344): a configured partner (exact call, its way) whose first input is
        text instead of a SID gets the user BBS: SID again, C-text, prompt; that first line is used up, no
        forward starts. An empty first line still waits for the SID. """
        call = PARTNERS['FBB'][0]
        c, conn, _bbs, out = self.welcome('L2', call=call, partners=partner_cfg(call))
        self.assertNotIn(CTEXT, out)                        # first only the partner SID
        answer = self.feed(c, conn, 'LB\r')
        self.assertEqual(conn.fwd_started, [])
        self.assertIn(CTEXT, answer)
        self.assertIn(OUR_SID, answer)

    def test_partner_empty_first_line_waits_for_sid(self):
        call, sid = PARTNERS['FBB']
        c, conn, _bbs, _out = self.welcome('L2', call=call, partners=partner_cfg(call))
        self.assertNotIn(CTEXT, self.feed(c, conn, '\r'))
        self.feed(c, conn, sid + '\r')
        self.assertEqual(conn.fwd_started, [True])


# =====================================================================================================
# 3. Login and password (BBS password per user, BayCom/MD5)
class TestLogin(_Base):

    def test_password_before_ctext_every_way(self):
        for way in HUMAN_WAYS:
            with self.subTest(way=way):
                bbs_user_login.reset()
                self.pw = {'MD2DEF': (lp.PW_TYPE_BAYCOM, 'abcdefghijklmnopqrstuvwxyz0123456789')}
                c, _conn, _bbs, out = self.welcome(way)
                self.assertNotIn(CTEXT, out)
                self.assertNotIn(OUR_SID, out)
                self.assertEqual(c.state_index, c._USER_LOGIN_STATE)
                self.assertRegex(out, r'^MD1BBS> \d+ \d+ \d+ \d+ \d+\r$')      # BayCom question only

    def test_right_answer_then_ctext(self):
        pw = 'abcdefghijklmnopqrstuvwxyz0123456789'
        self.pw = {'MD2DEF': (lp.PW_TYPE_BAYCOM, pw)}
        c, conn, _bbs, out = self.welcome('L4')
        pos = lp.parse_login_prompt(out)['baycom']
        answer = self.feed(c, conn, lp.baycom_expected(pw, pos) + '\r')
        self.assertIn(CTEXT, answer)
        self.assertEqual(c.state_index, 1)

    def test_wrong_answer_quits(self):
        self.pw = {'MD2DEF': (lp.PW_TYPE_BAYCOM, 'abcdefghijklmnopqrstuvwxyz0123456789')}
        c, conn, _bbs, _out = self.welcome('L2')
        self.feed(c, conn, 'falsch\r')
        self.assertEqual(c._crone_state_index, 100)

    def test_partner_skips_login(self):
        call = PARTNERS['FBB'][0]
        self.pw = {call: (lp.PW_TYPE_BAYCOM, 'abcdefghijklmnopqrstuvwxyz0123456789')}
        c, _conn, _bbs, out = self.welcome('L2', call=call, partners=partner_cfg(call))
        self.assertTrue(out.startswith('[PoPT'))
        self.assertNotEqual(c.state_index, c._USER_LOGIN_STATE)


# =====================================================================================================
# 4. Commands L R S K LM I H B Q (FBB/OpenBCM names)
class TestCommands(_Base):

    def resolve(self, text, allowed=None):
        c, _conn, _bbs = self.box('L2', allowed=allowed)
        c._command_set = {k: (v[0], (lambda name: (lambda: name))(k), v[2], v[3])
                          for k, v in c._command_set.items()}
        c._cmd = text.encode()
        return c._find_cmd()

    def test_known_commands(self):
        for text, cmd in (('R', 'R'), ('K', 'K'), ('LM', 'LM'), ('LB', 'LB'), ('LN', 'LN'), ('SP', 'SP'),
                          ('SB', 'SB'), ('I', 'INFO'), ('H', 'HELP'), ('B', 'BYE'), ('Q', 'QUIT')):
            with self.subTest(text=text):
                self.assertEqual(self.resolve(text), cmd)

    def test_l_lists_like_fbb(self):
        """ B3 (fixed by DEV-BBS 1a662db6): 'L' lists the new messages since the last L, like FBB/OpenBCM. """
        self.assertIn(self.resolve('L'), ('LN', 'LM', 'L'))

    def test_s_sends_like_fbb(self):
        """ B3 (fixed by DEV-BBS 1a662db6): 'S <call>' sends, P or B from the address, like FBB/OpenBCM. """
        self.assertIn(self.resolve('S'), ('SP', 'S'))

    def test_quit_and_bye_end_on_every_way(self):
        for way in HUMAN_WAYS:
            for text in ('Q', 'B'):
                with self.subTest(way=way, text=text):
                    c, conn, _bbs, _out = self.welcome(way)
                    self.feed(c, conn, text + '\r')
                    self.assertEqual(c._crone_state_index, 100)

    def test_guest_rights_on_telnet_guest(self):
        """ Rights per way: only the Telnet guest has a fixed level (read and send like FBB, no K). """
        for way in HUMAN_WAYS:
            with self.subTest(way=way):
                c, _conn, _bbs = self.box(way)
                self.assertEqual(bool(c._fixed_rights_level), way == 'TN_GUEST')
        for cmd in ('R', 'LB', 'LM', 'SP', 'SB'):
            self.assertIn(cmd, CLI_GUEST_CMDS)
        for cmd in ('K', 'KM'):
            self.assertNotIn(cmd, CLI_GUEST_CMDS)


# =====================================================================================================
# 5. Sending: subject, body, end of message, abort
class TestSend(_Base):

    def start(self, way='L2'):
        c, conn, bbs, _out = self.welcome(way)
        c._parameter = [b'MD2XYZ@MD2BBS.#SAW.SAA.DEU.EU']
        c._cmd_box_sp()
        self.assertEqual(c.state_index, 8)
        self.feed(c, conn, 'Betreff\r')
        return c, conn, bbs

    def test_end_marks_every_way(self):
        for way in ('L2', 'AXIP', 'L4', 'TELNET'):
            for eom in ('/EX\r', '/ex\r', '\x1a\r', '/EX\r\n'):
                with self.subTest(way=way, eom=eom):
                    c, conn, bbs = self.start(way)
                    self.feed(c, conn, 'Zeile 1\rZeile 2\r')
                    self.feed(c, conn, eom)
                    self.assertEqual(len(bbs.stored), 1)
                    body = bbs.stored[0]['msg']
                    self.assertIn('Zeile 2', body.decode('latin-1') if isinstance(body, bytes) else body)
                    self.assertNotIn('/EX', body.decode('latin-1').upper() if isinstance(body, bytes) else body)
                    self.assertEqual(c.state_index, 1)

    @expected_failure_until_b4
    def test_ex_any_case(self):
        """ FINDING B4: FBB ends with /EX in any case ('/Ex'); here only /EX and /ex.
        (feature/bbs-rework a7f6366c changes this, not in r38.) """
        c, conn, bbs = self.start()
        self.feed(c, conn, 'Text\r/Ex\r')
        self.assertEqual(len(bbs.stored), 1)

    @expected_failure_until_b4
    def test_ctrl_z_at_line_end(self):
        """ FINDING B4: FBB ends at a Ctrl-Z anywhere ('Text^Z'), the text before it is kept.
        (feature/bbs-rework a7f6366c changes this, not in r38.) """
        c, conn, bbs = self.start()
        self.feed(c, conn, 'Text\x1a\r')
        self.assertEqual(len(bbs.stored), 1)

    def test_end_mark_split_over_frames(self):
        """ FINDING B5: '/EX' and its CR in two frames (frame boundary in a mail sent in one go) do not
        end the message: the '/EX' without CR goes into the body. FBB/OpenBCM read whole lines. """
        c, conn, bbs = self.start()
        self.feed(c, conn, 'Text\r/EX')
        self.feed(c, conn, '\r')
        self.assertEqual(len(bbs.stored), 1)

    def test_empty_subject_aborts(self):
        c, conn, bbs, _out = self.welcome('L2')
        c._parameter = [b'MD2XYZ']
        c._cmd_box_sp()
        self.feed(c, conn, '\r')
        self.assertEqual(c.state_index, 1)
        self.assertEqual(bbs.stored, [])

    def test_disconnect_mid_send_stores_nothing(self):
        """ Abort in the middle of sending: the link goes down. Nothing is stored (FBB/OpenBCM alike). """
        c, conn, bbs = self.start()
        self.feed(c, conn, 'Halber Text\r')
        c.cli_conn_cleanup()
        self.assertEqual(bbs.stored, [])

    def test_abort_while_writing(self):
        """ U3 (decided, DEV-BBS b6f523fe): a whole line '/ABORT' (any case, blanks around it) throws the mail
        away like FBB: nothing stored, back at the prompt - on every way. """
        for way in ('L2', 'AXIP', 'L4', 'TELNET'):
            for line in ('/ABORT\r', '/abort\r', '  /Abort  \r'):
                with self.subTest(way=way, line=line):
                    c, conn, bbs = self.start(way)
                    self.feed(c, conn, 'Zeile 1\r')
                    out = self.feed(c, conn, line)
                    self.assertEqual(bbs.stored, [])
                    self.assertEqual(c.state_index, 1)
                    self.assertTrue(out.endswith('>\r'), out)
                    self.feed(c, conn, '/EX\r')               # no mail open any more
                    self.assertEqual(bbs.stored, [])

    def test_abort_only_as_whole_line(self):
        """ Not an abort: '/ABORT' inside a line, '/ABORTED', '/ABORT' still without its line end. """
        for text in ('Text /ABORT\r', '/ABORTED\r'):
            with self.subTest(text=text):
                c, conn, bbs = self.start()
                self.feed(c, conn, text)
                self.feed(c, conn, '/EX\r')
                self.assertEqual(len(bbs.stored), 1)
        c, conn, bbs = self.start()
        self.feed(c, conn, 'Text\r/ABORT')                    # waits for the rest of the line (like B5)
        self.assertEqual(c.state_index, 8)
        self.feed(c, conn, 'X\r/EX\r')                       # '/ABORTX' is text
        self.assertEqual(len(bbs.stored), 1)

    def test_output_with_prp(self):
        """ PRP: the BBS output asks for PRP on every way (the connection decides whether it is on). """
        c, conn, _bbs, _out = self.welcome('L2')
        calls = []
        conn.send_data = lambda data, use_prp=False: calls.append(use_prp)
        c.send_output('x\r')
        self.assertEqual(calls, [True])


if __name__ == '__main__':
    unittest.main()
