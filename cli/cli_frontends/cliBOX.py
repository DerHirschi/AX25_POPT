import logging
import re
import time
from cli.cli_send import send_cli
from datetime import datetime

from bbs import bbs_fwd_pw, bbs_fwd_w0rli, bbs_user_login
from bbs.bbs_fwd_partner import is_partner_conn, partner_cfg, sysop_hint, why_not_partner
from bbs.bbs_Error import bbsInitError
from bbs.bbs_constant import GET_MSG_STRUC, CNTRL_Z
from bbs.bbs_charset import display_text, display_addr, subject_from_bytes
from bbs.bbs_fnc import generate_sid, reply_subject, display_body
from bbs.bbs_status import format_cli as format_status_cli
from bbs import bbs_hold, bbs_hold_cli
from bbs import bbs_empty_at
from bbs import bbs_fwdneg
from bbs.bbs_submit import end_of_text, is_abort, mail_type, split_address, subject_has_ctrl, ROUTE_LOCAL
from cfg.constant import BBS_SW_ID, LANG_IND, CLI_TYP_BOX
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger, BBS_LOG
from cfg.popt_config import POPT_CFG
from core.security import conn_ip, get_security
from cli.StringVARS import replace_StringVARS
from cli.cli_help.registry import CliCmd, ACCESS_SYSOP, DENY_ALL
from cli.cli_main import login_pw as lp
from cli import cli_cmd_log as cmd_log
from cli.cli_commands.cli_cmd_userDB import GUEST_NO_USERDB_TEXT
from cli.cli_commands.cli_cmd_guestbook import CliCmdGuestbook, guestbook_cfg
from cli.cli_main.cliMain import DefaultCLI
from cli.cliStationIdent import get_station_id_obj
from core import qso_secret
from fnc.str_fnc import zeilenumbruch, find_eol
from fnc.line_end import to_cr

# R44: the one answer to the BBS login challenge that goes to FWDNEG (bbs_fwdneg.md 2.2, PLAN-PROTOKOLL>BBS-2 SOLL 3)
_FWDNEG_LINE_RE = re.compile(rb'FWDNEG [0-9]{1,5}')

# KOORDINATION>CORE-201: 'ALTER PW <new>' carries the password in its own line - '***' in the QSO (core/qso_secret);
# the words as _cmd_box_alter takes them (ALTER from 1 letter, PASSWORD from 2, PW)
qso_secret.register_command('ALTER', 1, 'PASSWORD', 2, ('PW',))
qso_secret.register_command('WEBCODE', 4)        # BBS>CORE-27: the web code in its own line


def body_text(body: bytes, encoding: str, errors: str = 'ignore') -> str:
    """ R42 BBS hunt: the text of a mail for the CLI user. It was decoded with the user's encoding (default UTF-8,
        'ignore'): the umlauts of a CP437/latin-1/cp1252 mail from another box were dropped ('Gre' for 'Grüße').
        A text that is valid in the user's encoding stays as it was; else the charset is guessed like the
        subject (bbs_charset.display_text). """
    body = bytes(body or b'')
    try:
        return body.decode(encoding)
    except (UnicodeDecodeError, LookupError):     # not valid in the user's charset (or unknown name): guess below
        pass
    try:
        return display_text(body)
    except (UnicodeDecodeError, LookupError):     # display_text ends in latin-1 (never fails); keep the old way
        return body.decode(encoding, errors)


def _nums_text(nums) -> str:
    """ [1, 2, 3, 5] -> '1-3, 5' (ATFIX ALL may pick hundreds) """
    parts, run = [], []
    for n in sorted(set(nums)):
        if run and n == run[-1] + 1:
            run.append(n)
            continue
        if run:
            parts.append(f'{run[0]}-{run[-1]}' if len(run) > 2 else ', '.join(str(x) for x in run))
        run = [n]
    if run:
        parts.append(f'{run[0]}-{run[-1]}' if len(run) > 2 else ', '.join(str(x) for x in run))
    return ', '.join(parts)


def line_ended(text: str) -> str:
    """ GCV-52: text that the next block follows on a line of its own - a CR at its end unless it has one
        (CR or LF; the C-text is the sysop's, it may end without one); '' stays '' """
    return text if not text or text.endswith(('\r', '\n')) else text + '\r'


class BoxCLI(DefaultCLI):
    cli_name            = CLI_TYP_BOX  # DON'T CHANGE!
    service_cli         = True
    prefix              = b''
    sw_id               = BBS_SW_ID
    # 'B' = BYE as in FBB/BCM (users, scripts, forward partners in user mode); the node takes BY (TNN C12)
    CMD_MIN_LEN = {'BYE': 1}
    can_sidestop        = True
    new_aprs_msg_noty   = True
    # GCV-44 (KOORDINATION>CORE-284): the lines of one frame run one by one in the command state - 'SP <call>',
    # title, text and '/EX' in one frame stored nothing ('Invalid Call' of all lines joined). A line that
    # starts a dialog (SP: state 8) gives it the rest of the frame unchanged. Forward partners: _frame_whole
    split_frame_lines   = True
    split_frame_states  = (1,)

    # Mail box commands (registry, cli/cli_help/registry.py). Names, short forms, handlers and
    # order unchanged; only the declaration moved here (DEV-CLI B6, agreed by DEV-Koordination).
    CMDS_BOX = (
        # B3 (DEV-Koordination 22.12.): 'L' and 'S' like FBB/OpenBCM. Allowed with LL resp. SP/SB
        # (get_allowed_cmds), so the stored right tables need no new entry.
        CliCmd('L',       1, '_cmd_box_l',       short_key='cmd_l',       area='bbs'),
        CliCmd('S',       1, '_cmd_box_s',       short_key='cmd_s',       area='bbs'),
        CliCmd('LB',      2, '_cmd_box_lb',      short_key='cmd_lb',      area='bbs'),
        CliCmd('LT',      2, '_cmd_box_lt',      short_key='cmd_lt',      area='bbs'),     # PRIO 163
        CliCmd('LN',      2, '_cmd_box_ln',      short_key='cmd_ln',      area='bbs'),
        CliCmd('LM',      2, '_cmd_box_lm',      short_key='cmd_lm',      area='bbs'),
        CliCmd('LL',      2, '_cmd_box_ll',      short_key='cmd_ll',      area='bbs'),
        CliCmd('L<',      2, '_cmd_box_l_from',  short_key='cmd_l_from',  area='bbs'),
        CliCmd('L>',      2, '_cmd_box_l_to',    short_key='cmd_l_to',    area='bbs'),
        CliCmd('L@',      2, '_cmd_box_l_at',    short_key='cmd_l_at',    area='bbs'),
        CliCmd('R',       1, '_cmd_box_r',       short_key='cmd_r',       area='bbs'),
        CliCmd('SP',      2, '_cmd_box_sp',      short_key='cmd_sp',      area='bbs'),
        CliCmd('SB',      2, '_cmd_box_sb',      short_key='cmd_sb',      area='bbs'),
        CliCmd('SR',      2, '_cmd_box_sr',      short_key='cmd_sr',      area='bbs'),
        CliCmd('KM',      2, '_cmd_box_km',      short_key='cmd_km',      area='bbs'),
        CliCmd('K',       1, '_cmd_box_k',       short_key='cmd_k',       area='bbs'),
        CliCmd('MR',      2, '_cmd_box_mr',      short_key='cmd_mr',      area='bbs'),
        CliCmd('FWDINFO', 4, '_cmd_box_fwdinfo', short_key='cmd_fwdinfo', area='bbs'),
        # log_args='none': 'A PW <password>' must never reach the command log (review R17b M2)
        CliCmd('ALTER',   1, '_cmd_box_alter',   short_key='cmd_alter',   area='bbs', log_args='none'),
        # BBS-Web W2 (DEV-Web B-0230): confirm a web registration by radio; the code never reaches the log.
        # hidden: the browser names it; from WEBC on only, so WE stays WEB and W stays as before.
        CliCmd('WEBCODE', 4, '_cmd_box_webcode', short_key='cmd_webcode', area='bbs', log_args='none',
               hidden=True),
        # R41 held mails (SKIZZE_HELD_MAILS, agreement DEV-CLI CLI>BBS-31): sysop only, in no default list;
        # every handler checks its rights again (RECHTE>BBS-1)
        CliCmd('HOLD', 2, '_cmd_box_hold', short='Held mails (Sysop) [R|OK|DEL|UNDO] <no>', area='bbs',
               access=ACCESS_SYSOP, deny=(DENY_ALL,), help_key='hold'),
        CliCmd('LH',   2, '_cmd_box_lh', short='List held mails (Sysop)', area='bbs',
               access=ACCESS_SYSOP, deny=(DENY_ALL,), help_key='hold'),
        CliCmd('RH',   2, '_cmd_box_rh', short='Read a held mail (Sysop) <no>', area='bbs',
               access=ACCESS_SYSOP, deny=(DENY_ALL,), help_key='hold'),
        CliCmd('RE',   2, '_cmd_box_re', short='Release held mails (Sysop) <no>', area='bbs',
               access=ACCESS_SYSOP, deny=(DENY_ALL,), help_key='hold'),
        CliCmd('KH',   2, '_cmd_box_kh', short='Discard held mails (Sysop) <no>', area='bbs',
               access=ACCESS_SYSOP, deny=(DENY_ALL,), help_key='hold'),
        # KOORDINATION>BBS-106/111: bulletins stored with an empty @BBS before the fix; SYS login only
        CliCmd('ATFIX', 5, '_cmd_box_atfix', short='Bulletins without @BBS (Sysop) [<@BBS> ALL|<no>]', area='bbs',
               access=ACCESS_SYSOP, deny=(DENY_ALL,)),
        # KOORDINATION>BBS-126/141: POP3 and NNTP server of the box (bbs_pop3.md 9, bbs_nntp.md 9); full names only
        CliCmd('MAILSRV', 7, '_cmd_box_mailsrv',
               short='Mail server (Sysop) [POP3|NNTP ON|OFF|PORT <n>|BIND <addr>]',
               area='bbs', access=ACCESS_SYSOP, deny=(DENY_ALL,)),
        CliCmd('MAILACC', 7, '_cmd_box_mailacc', short='Mail access of a user (Sysop) <call> ON|OFF', area='bbs',
               access=ACCESS_SYSOP, deny=(DENY_ALL,)),
        # the password lines never reach the command log; refused on radio, AXIP, NET/ROM, Telnet without TLS
        CliCmd('MAILPW', 6, '_cmd_box_mailpw', short='Mail password (POP3) [<call>]', area='bbs', log_args='none',
               deny=(DENY_ALL,)),
        # PRIO 175 (SKIZZE_P175_TELPW, SECURITY>USERDB-50): own telnet password, Telnet with TLS only, never logged
        CliCmd('TELPW', 5, '_cmd_box_telpw', short='Own telnet password', area='bbs', log_args='none',
               help_key='telpw', deny=(DENY_ALL,)),
    )

    HOLD_RIGHT_VIEW    = 'bbs_hold_view'
    HOLD_RIGHT_RELEASE = 'bbs_hold_release'
    HOLD_RIGHT_DISCARD = 'bbs_hold_discard'
    HOLD_CONFIRM_S     = 120          # a question (J/N) is valid this long
    HOLD_YES           = ('J', 'JA', 'Y', 'YES')

    def __init__(self, connection):
        DefaultCLI.__init__(self, connection=connection)

        ##################################################
        # Box Stuff
        self._bbs               = self._port_handler.get_bbs()
        if not self._bbs:
            logger.error(self._logTag + f"__init__ no BBS: {self._bbs}")
            raise bbsInitError(f"BoxCLI no BBS: {self._bbs}")
        self._bbs_call          = self._bbs.get_pms_cfg().get('user', '')
        regio                   = self._bbs.get_pms_cfg().get('regio', '')
        if not self._bbs_call:
            logger.error(self._logTag + f"Config Error, no BBS Call set: {self._bbs_call}")
            BBS_LOG.error(self._logTag + f"Config Error, no BBS Call set: {self._bbs_call}")
            self._bbs = None
        if not regio:
            logger.error(self._logTag + f"Config Error, no BBS Regio set: {regio}")
            BBS_LOG.error(self._logTag + f"Config Error, no BBS Regio set: {regio}")
            self._bbs = None
        self._bbs_address       = f"{self._bbs_call}.{regio}"
        self._out_msg           = GET_MSG_STRUC()
        ##################################
        #
        self._send_msg_state    = 0
        self._s9_state          = 0
        self._no_fwd_warned     = False
        # N18/7, BBS-10: new PN count when the user left over a sysop alias (None = not away)
        self._pn_count_at_exit = None
        # BBS login with BayCom/MD5 password (PLAN_BBS_LOGIN S3)
        self._user_login        = None
        self._user_login_done   = False
        self._no_partner_warned = False
        self._partner_as_user = False           # U1: a forward partner answered with text, not a SID
        self.fwd_pw_check       = None      # S&F password check of an incoming forward (bbs_fwd_pw)
        self._user_login_passed = False     # the BBS password login of this connection was answered right
        self._hold_map          = {}        # R41: number of the last LH list -> BID
        self._hold_pending      = None      # R41: (action, bids, numbers, deadline) waiting for J/N
        self._atfix_map         = {}        # BBS-111: number of the last ATFIX preview -> MSGID
        self._atfix_seen        = ()        # the MSGIDs of that preview, in order (a changed list asks again)
        self._atfix_pending     = None      # (at, mids, numbers, deadline) waiting for J/N
        self._mailpw_pending    = None      # BBS-126: (call, first input or None, deadline) of MAILPW
        self._alterpw_pending   = None      # SECURITY-753 (BBS-496): (first input or None, deadline) of 'A PW ?'
        self._alterpw_tip_shown = False     # the tip 'A PW ? asks hidden' once a session
        self._telpw_pending     = None      # PRIO 175: [call, old, new or None, deadline] of TELPW
        self._telpw_wrong       = 0         # wrong old passwords in this session (TELPW_WRONG_MAX: no more TELPW)
        self._fwdneg            = None      # 58e: running FWDNEG negotiation (answerer side B)
        self._fwdneg_buf        = b''

    # KOORDINATION>BBS-274 (user): the guestbook of the node in the box too - the same module, entries and setting
    # (guestbook cfg 'on'); SHO / GU take no BOX short form (S, SB, SP, SR stay; test_bbs_box_guestbook)
    BOX_MODULES = (
        ('_guestbook_cmds', CliCmdGuestbook, 'CLI_CMDS'),  # SHOUT / GUEST, off by default
    )

    # BBS-274: in the box the short form of the guestbook commands is also their minimum - 'G' stays GAME (it was
    # unique here, in the node it is ambiguous), 'S' or 'SH' never reach SHOUT (also without the right for SP/SB)
    BOX_MIN_PREFIX = {'SHOUT': 3, 'GUEST': 2}

    def init(self):
        self._register(self, self.CMDS_BOX)
        self._add_modules(self.BOX_MODULES)

        self._StateManager.add_state(0, self._s0)
        self._StateManager.add_state(1, self._s1)
        self._StateManager.add_state(2, self._s2)
        self._StateManager.add_state(8, self._s8)
        self._StateManager.add_state(9, self._s9)
        self._StateManager.add_state(self._USER_LOGIN_STATE, self._s_user_login)
        self._StateManager.add_state(self._FWDNEG_STATE, self._s_fwdneg)

    def resolve(self, inp: str, cmds) -> list:
        return DefaultCLI.resolve(self, inp, [cmd for cmd in cmds if len(inp) >= self.BOX_MIN_PREFIX.get(cmd, 1)])

    ###########################################################
    # States
    def _s0(self):  # C-Text
        if getattr(self, '_tn_proven', None) is None:
            # freeze it at the FIRST _s0 of this BBS session; _s0 runs again after the BBS login and
            # must not take the entry of now (R19d NIT 1, review P19R S3)
            try:
                self._telnet_call_proven()
            except Exception:
                self._tn_proven = False
        bbs = self._port_handler.get_bbs()
        if self._bbs is None:
            # N21 (NB12.02): the BBS has no call or no region (a box made with --add-station before the BBS
            # settings): __init__ logged it once; the caller gets a short note and the session ends - before, the
            # first new-user step ran into None (send_sysop_msg) and the L4 cron failed on every round
            self.change_cli_state(2)
            self._crone_state_index = 100  # Quit State
            return "\r\r # BBS not set up yet (no BBS call or region), please try later \r\r"
        if any((
                not hasattr(bbs, 'get_new_pn_count_by_call'),
                not hasattr(bbs, 'get_pms_cfg'),
                not hasattr(bbs, 'send_sysop_msg'),
                not hasattr(self._user_db_ent, 'TYP'),
        )):
            logger.error(self._logTag + "_s0: No BBS !!")
            self.change_cli_state(2)
            self._crone_state_index = 100  # Quit State
            return "\r\r # BBS Error !! \r\r"

        pms_cfg: dict = bbs.get_pms_cfg()
        self.change_cli_state(1)
        # BBS login with password (off by default, per user). Before everything else: the station
        # type (TYP) of a UserDB entry can be set from outside and must not skip it (review R17b M1).
        if self._login_gate():
            return ''
        ret = bbs.bbs_id_flag.decode('ASCII', 'ignore') + '\r'
        # B2 (DEV-Koordination 22.12., like FBB/OpenBCM): only a configured forward partner or a link marked as
        # BBS connection is a peer here. The station type in the UserDB (set from mail headers or a first station
        # ID, never overwritten) decides nothing: a human under such a call gets the user BBS and may send a SID.
        if any((
                self._connection.bbs_connection,
                self._is_fwd_partner(),
        )):
            logger.debug(self._logTag + "No CLI-CMD Mode. No C-Text")

            # == Hole Feature Flag's' (no F/B for a partner set to W0RLI, KOORDINATION>BBS-39)
            features_flag = bbs_fwd_w0rli.sid_features(bbs.features_flag, pms_cfg,
                                                       partner_cfg(pms_cfg.get('fwd_bbs_cfg', {}), self._to_call_str))

            # == Baue Station Identy STR
            bbs_id_flag = generate_sid(features=features_flag)
            # Speichere eigenen Station Identy
            self._own_stat_identifier = get_station_id_obj(bbs_id_flag)

            # == Senden (with the S&F password challenge of a forward partner, PRIO 19)
            ret = bbs_id_flag + self._fwd_pw_challenge() + '\r'
            # R83-1 C3 (208-BBS-1): bbs_forward.md 2.1 - the plain prompt "box-call>" CR right after the SID; the
            # user prompt added CR, an empty line and a time stamp "(HH:MM:SS) CALL>" a partner does not expect
            self.send_output(ret + f'{self._my_call_str}>\r', env_vars=True)
            # ====== No Remote Access = Disco ....
            if not self.rights_manager.is_remote_access_allowed(self._connection.to_call_str):
                self._crone_state_index = 100  # Quit State
            return ''

        ret += self._c_text

        # New User
        # U3 / MUSS-1 (DEV-Security): a Telnet guest without login only claims its call; the
        # registration would write name, QTH, locator and home BBS (mail routing!) into its entry.
        # No registration for it, and bbs_newUser stays for the real user.
        if getattr(self._user_db_ent, 'bbs_newUser', False) and self._pn_call() == self.NO_PN_CALL:
            ret += GUEST_NO_USERDB_TEXT             # begins with its own CR
        elif getattr(self._user_db_ent, 'bbs_newUser', False):
            # GCV-52: a C-text without CR at its end ran into the menu ('...greetingPlease choose a language.')
            ret = line_ended(ret) + self._getTabStr_CLI('bbs_new_user_reg0')
            for lang, k in LANG_IND.items():
                if self.cli_lang == k:
                    ret += f"{lang}*> {k}\r"
                else:
                    ret += f"{lang} > {k}\r"
            ret += '>\r'     # prompt line with CR: an FBB caller sends its SID only then (F-R3)
            #ret += self._getTabStr('bbs_new_user_reg1')
            self._user_db_ent.bbs_newUser = False

            self.change_cli_state(9)
            self.can_sidestop = False
            self.send_output(ret, env_vars=True)
            self._bbs.send_sysop_msg(
                topic=self._getTabStr_GUI('bbs_new_user_sysopMsg_top'),
                msg=self._getTabStr_GUI('bbs_new_user_sysopMsg_msg').format(self._to_call,
                                                                            bbs.get_pms_cfg().get('user', ''),
                                                                            datetime.now().strftime('%d.%m.%y %H:%M:%S')
                                                                            )
            )
            # ====== No Remote Access = Disco ....
            #if not self.rights_manager.is_remote_access_allowed(self._connection.to_call_str):
            #    self._crone_state_index = 100  # Quit State
            #    self.change_cli_state(1)

            return ''

        # ====== No Remote Access = Disco ....
        #if not self.rights_manager.is_remote_access_allowed(self._connection.to_call_str):
        #    self.send_output(ret, env_vars=True)
        #    self._crone_state_index = 100  # Quit State
        #    return ''

        # New APRS Msg Noty
        ret += self._aprs_chat_cmds.aprs_cText_noty()
        # New BBS Msg Noty
        new_mail = self._pn_count(bbs)
        if new_mail:
            ret += self._getTabStr_CLI('box_new_mail_ctext').format(new_mail)
        ret += self._hold_login_hint(bbs)

        if not getattr(self._user_db_ent, 'PRmail', ''):
            ret += self._getTabStr_CLI('box_no_hbbs_address')
        ret += '\r'
        self.send_output(ret + self.get_ts_prompt(), env_vars=True)

        return ''

    ###########################################################
    # BBS login with BayCom/MD5 password (PLAN_BBS_LOGIN S3)
    _USER_LOGIN_STATE = 15
    _FWDNEG_STATE = 16

    @staticmethod
    def _is_local_link(conn) -> bool:
        check = getattr(conn, 'is_local_link', None)
        try:
            return bool(callable(check) and check() is True)
        except Exception:
            return False

    def _origin_conn(self):
        """ The connection the user came in on. A local link (NODE -> BBS) proves nothing: any remote
            user opens it, so follow it back to the user's own connection (review R19, L18). """
        conn = self._connection
        for _ in range(8):
            if not self._is_local_link(conn):
                return conn
            wire = getattr(conn, '_wire', None)
            prev = getattr(wire, 'LINK_Connection', None)
            if prev is None or prev is conn:
                return None                     # unknown origin: trust nothing
            conn = prev
        return None

    def _origin_kind(self) -> str:
        conn = self._origin_conn()
        if conn is None:
            return ''
        return getattr(getattr(conn, 'own_port', None), 'port_kind', '') or 'PORT'

    def _origin_ip(self) -> str:
        """ IP of the user's own connection: the Telnet client, or a direct AXIP connection. """
        origin = self._origin_conn()
        if origin is None:
            return ''
        port = getattr(origin, 'own_port', None)
        if getattr(port, 'port_kind', '') == 'TELNET':
            call = str(getattr(origin, 'to_call_str', '') or '')
            try:
                ips = {str(sess.get('ip') or '') for sess in port.get_telnet_sessions() if sess.get('call') == call}
            except Exception:
                return ''
            # review P19 NIT-4: found by the call; two sessions with this call (e.g. guests) and different
            # IPs: report none rather than the IP of the wrong session to the security system
            return ips.pop() if len(ips) == 1 else ''
        return conn_ip(origin)

    def _report_login(self, kind: str, pw_type: str, via: str = ''):
        """ To the security system: base call (an SSID must not start a new count) and the IP of the
            user's own connection, also behind NODE -> BBS (review R19d). Never the answer.
            via 'fwdneg': a failed FWDNEG access, it counts for the BBS login brake (SECURITY>BBS-33 b). """
        port_id = getattr(self._connection, 'port_id', -1)
        try:
            port_id = int(port_id)
        except (TypeError, ValueError):
            port_id = -1
        detail = dict(call=bbs_user_login.base_call(self._to_call), method=pw_type)
        if via:
            detail['via'] = via
        get_security().report('bbs_login', self._origin_ip(), kind, port_id=port_id, **detail)

    @staticmethod
    def _login_guard_on() -> bool:
        """ The security LoginGuard counts BBS logins: security running, switched on, with login_wait.
            False for an older security, NullSecurity or security.enabled False (review R19g SOLL 2). """
        sec = get_security()
        if not getattr(sec, 'active', False) or not callable(getattr(sec, 'login_wait', None)):
            return False
        # SECURITY>BBS-21: 'active' is True also while the system is switched off, and SecurityAPI has no
        # 'engine' attribute; is_active() is the switch. A security without it: call lock.
        is_active = getattr(sec, 'is_active', None)
        if not callable(is_active):
            return False
        try:
            return bool(is_active())
        except Exception as ex:
            # fail closed: Telnet gets the call lock (AP-10 A2)
            log_throttled(logger, logging.ERROR, ('bbs_login_guard_on', type(ex).__name__),
                          f"BBS login: security state not readable ({type(ex).__name__}), using the call lock")
            return False

    def _login_wait(self) -> float:
        """ Seconds before the next BBS login may be checked (security LoginGuard per service and
            call, rising after failures; over every way incl. Telnet guests). 0.0 without it. """
        wait_fnc = getattr(get_security(), 'login_wait', None)
        if not callable(wait_fnc):
            return 0.0
        try:
            return float(wait_fnc('bbs_login', bbs_user_login.base_call(self._to_call)) or 0.0)
        except Exception as ex:
            # AP-10 A2, contract core/security/api.py: never 'no wait' on an error. Not a wait > 0
            # either (with a lasting error nobody would get in): this session uses the call lock.
            self._sec_wait_failed = True
            log_throttled(logger, logging.ERROR, ('bbs_login_wait', type(ex).__name__),
                          f"BBS login: security wait failed ({type(ex).__name__}), using the call lock")
            return 0.0

    def _is_own_station(self) -> bool:
        """ One of our own station calls. Over radio (also behind a local link) it can be faked, so it
            is asked like any other call; it is only never locked (user decision BBS-28). The sysop at
            the device uses the BBS GUI, not a connection. """
        try:
            own = {bbs_user_login.base_call(call) for call in POPT_CFG.get_stat_CFG_keys()}
        except Exception:
            own = set()
        return bbs_user_login.base_call(self._to_call) in own

    # a call no PN is ever addressed to (receivers are checked AX.25 calls): the PN queries find nothing
    NO_PN_CALL = '-'

    def _pn_call(self) -> str:
        """ The call whose private mail this connection may see. A Telnet guest without login only claims
            its call (is_unproven_guest): no PN count, list, read, delete or mark of that call (U4, privacy,
            decision DEV-Koordination); a passed BBS password login proves it. Fail closed on errors. """
        return self.NO_PN_CALL if self._call_unproven() else self._to_call

    def _call_unproven(self) -> bool:
        """ A Telnet guest without a passed BBS login only claims its call (is_unproven_guest). Fail closed.
            R66 hunt: also a call a node's line gave (conn.call_unproven: alias, 'reconnected to', any call taken
            from a node's line, RECHTE-96; over a local link the origin's state) - as cliMain.call_unproven. Only
            a passed BBS password login proves it. """
        if self._user_login_passed:
            return False
        try:
            if self.conn_call_unproven() is not False:
                return True
            return bool(self.is_unproven_guest())
        except Exception as ex:
            logger.error(self._logTag + f"guest check: {ex!r}")
            return True

    # Guest without login (DEV-Koordination 22.12., DEV-Security, like FBB): no mail under a claimed call.
    # Only exception, pms_cfg 'guest_sp_sysop' (off by default): SP to the sysop of this BBS, local, never
    # forwarded, subject marked.
    GUEST_SUBJECT_MARK = '[unverified] '

    def _guest_sysop_calls(self) -> set:
        cfg = self._bbs.get_pms_cfg() if self._bbs else {}
        return {str(c or '').upper().split('-')[0] for c in (cfg.get('sysop'), cfg.get('user')) if c}

    def _guest_send_refused(self, typ: str, res=None) -> str:
        """ '' if this connection may write this mail, else the refusal text (and one BBS log line).
            typ 'P' with the checked address res (check_address) or 'B' / 'R' (reply). """
        if not self._call_unproven():
            return ''
        cfg = self._bbs.get_pms_cfg() if self._bbs else {}
        if typ == 'P' and res and cfg.get('guest_sp_sysop', False):
            receiver = str(res.get('receiver', '')).upper().split('-')[0]
            if res.get('route') == ROUTE_LOCAL and receiver in self._guest_sysop_calls():
                return ''
        BBS_LOG.info(self._logTag + f"{self._to_call}: guest without login, sending refused ({typ})")
        return self._getTabStr_CLI('box_guest_login_first')

    def _pn_count(self, bbs):
        """ New PN of this connection's call; never even asked for a guest without login (U4) """
        call = self._pn_call()
        if call == self.NO_PN_CALL:
            return 0
        return bbs.get_new_pn_count_by_call(call)

    def _note_self_entry(self):
        """ UserDB model v2 (B-0419): what the user typed at the registration is a self entry ('U'), so a
            learned address (R: lines, From:) never overwrites it. Older UserDB without the method: nothing. """
        note = getattr(self._user_db, 'note_local_edit', None)
        if callable(note):
            try:
                note(self._to_call, 'U')
            except Exception as ex:     # the registration must go on; the entry is stored anyway
                logger.warning(self._logTag + f"UserDB note_local_edit: {ex!r}")

    def _guest_store_ok(self) -> bool:
        """ the guest exception only: SP to the sysop of this BBS, local, marked subject, switch still on """
        m = self._out_msg
        cfg = self._bbs.get_pms_cfg() if self._bbs else {}
        own = str(self._bbs_call or '').upper().split('-')[0]
        return bool(cfg.get('guest_sp_sysop', False) and m.get('guest_unverified')
                    and m.get('message_type') == 'P'
                    and str(m.get('receiver', '')).upper().split('-')[0] in self._guest_sysop_calls()
                    and str(m.get('recipient_bbs', '')).upper().split('.')[0] in ('', own)
                    and str(m.get('subject', '')).startswith(self.GUEST_SUBJECT_MARK))

    def _abort_msg(self):
        """ U3: '/ABORT' while writing (like FBB): nothing is sent or stored, one log line """
        receiver = self._out_msg.get('receiver', '')
        BBS_LOG.info(self._logTag + f"{self._to_call}: mail to {receiver} aborted while writing (/ABORT)")
        self._send_msg_state = 0
        self._input = b''
        self._out_msg = GET_MSG_STRUC()
        self.change_cli_state(1)
        self.send_output(self._getTabStr_CLI('box_cmd_sp_abort_msg').format(receiver) + self.get_ts_prompt(),
                         env_vars=False)

    def _subject_refused(self):
        """ KOORDINATION>BBS-282 (SECURITY>BBS-10 MUSS-1): a control character (Ctrl-Z, ESC, TAB ...) in the title is
            refused like on the web; the title prompt stays open - type it again or /ABORT. Never the title in the
            log (the user's input). """
        receiver = self._out_msg.get('receiver', '')
        BBS_LOG.warning(self._logTag + f"{self._to_call}: mail to {receiver}: title with a control character refused")
        self._input = b''
        prompt = self._getTabStr_CLI('box_cmd_sp_local').rstrip('\r').split('\r')[-1]
        self.send_output('\r # ' + self._getTabStr_CLI('bbs_err_subject_ctrl') + '\r' + prompt.format(receiver) + '\r',
                         env_vars=False)

    def _partner_typed_text(self) -> bool:
        """ The first input of a forward partner is text, not a SID: a human calls under the partner's call """
        if self._input_has_bbs_sid():
            return False
        return bool(bytes(self._raw_input or b'').strip())

    def _is_fwd_partner(self) -> bool:
        """ Configured forward partner or running forward: they have no user login here.
            Partner only with the exact call (SSID) and over the configured way (rights review L7).
            Not any more once the partner answered as a human (U1). """
        if self._partner_as_user and not getattr(self._connection, 'bbs_connection', None):
            return False
        if getattr(self._connection, 'bbs_connection', None):
            return True
        try:
            fwd_cfgs = self._bbs.get_pms_cfg().get('fwd_bbs_cfg', {})
        except Exception:
            return False
        if is_partner_conn(fwd_cfgs, self._connection):
            return True
        cfg = partner_cfg(fwd_cfgs, self._to_call)
        if cfg and not self._no_partner_warned:
            # base call of a partner, but another SSID or way: a normal BOX user (login, no forward)
            self._no_partner_warned = True
            reason = why_not_partner(cfg, self._connection)
            hint = sysop_hint(cfg, self._connection, reason)       # what the partner entry lacks (R47)
            text = f"{self._to_call_str}: not accepted as forward partner ({reason})" + (f" - {hint}" if hint else '')
            logger.warning(self._logTag + text)
            BBS_LOG.warning(self._logTag + text)
        return False

    def _init_popt_remote(self):
        # O2 (TestBBS): a BBS SID at the box is a forward, taken or refused - never a PRP handshake
        if getattr(self.stat_identifier, 'typ', '') == 'BBS' and self._input_has_bbs_sid():
            return
        super()._init_popt_remote()

    def _frame_whole(self, data: bytes) -> bool:
        """ the forward stream as before, in one piece: a partner (SID, FA/FB lines), a running forward, the
            FWDNEG negotiation (also its first line 'FWDNEG <n>'); a link the box called (its uplink to the node):
            the frame is the other side's output, no command lines - never a 'Max. lines' answer into it (p116) """
        return bool(self._fwdneg is not None or getattr(self._connection, 'bbs_connection', None)
                    or self._is_outgoing()
                    or bytes(data or b'').lstrip(b'\r\n')[:7].upper() == b'FWDNEG '
                    or self._is_fwd_partner())

    def _input_has_bbs_sid(self) -> bool:
        """ A BBS SID ('[XR-505c-HM$]', also with an S&F password behind it) in this input. """
        text = bytes(self._raw_input or b'').replace(b'\n', b'\r').decode('latin-1')
        for line in text.split('\r'):
            split = bbs_fwd_pw.split_sid_line(line)
            sid = split[0] if split else line
            if getattr(get_station_id_obj(sid.strip()), 'typ', '') == 'BBS':
                return True
        return False

    def _refuse_fwd(self, late: str = '') -> str:
        """ A BBS starts a forward on a connection that is no forward partner here (other SSID or way,
            e.g. NET/ROM L4 without 'fwd_in_l4'). Never go on silently as a BOX user: the partner waited
            for our proposals until its timeout, every 15 min (live bug KOORDINATION>BBS-42).
            '*** <reason>' and disconnect (FBB/W0RLI error), the sysop gets one PN per partner and reason. """
        try:
            cfg = partner_cfg(self._bbs.get_pms_cfg().get('fwd_bbs_cfg', {}), self._to_call)
        except Exception:
            cfg = {}
        reason = why_not_partner(cfg, self._connection) if cfg else 'no partner'
        if not reason:
            # TESTBBS-112 O3: the partner and its way are right, the SID came out of turn (after text, at the login
            # or the new user menu). Before: 'forward refused ()' in the log and an empty sysop PN
            reason = late or 'SID out of turn'
        if reason == 'way L4 not allowed':
            text = '*** Forward over NET/ROM L4 is not enabled here\r'
        else:
            text = '*** No forward partner here\r'
        logger.warning(self._logTag + f"{self._to_call_str}: forward refused ({reason})")
        BBS_LOG.warning(self._logTag + f"{self._to_call_str}: forward refused ({reason})")
        if cfg:
            note = getattr(self._bbs, 'note_refused_fwd', None)
            if callable(note):
                try:
                    note(self._to_call_str, cfg, reason)
                except Exception as ex:
                    logger.error(self._logTag + f"note_refused_fwd: {ex!r}")
        self._user_login = None
        self._user_login_quit(text)
        return ''

    def _fwd_pw_challenge(self) -> str:
        """ Called by a forward partner with S&F password: ' ' + challenge behind our SID (OpenBCM
            '[SID]  7 23 49 87 34' / '[SID] [1234567890]'); the BBS forward session checks the answer
            behind the partner's SID (self.fwd_pw_check). '' when off or no forward partner. """
        self.fwd_pw_check = None
        if getattr(self._connection, 'bbs_connection', None) or not self._is_fwd_partner():
            return ''
        try:
            # the full call: with several entries of one base call the SSID picks the entry (H48F-BBS-2)
            cfg = partner_cfg(self._bbs.get_pms_cfg().get('fwd_bbs_cfg', {}), self._to_call_str) or {}
        except Exception:
            cfg = {}
        pw_type, password = bbs_fwd_pw.sf_pw_cfg(cfg, self._user_db, self._to_call)
        if pw_type == lp.PW_TYPE_OFF:
            return ''
        if password == bbs_fwd_pw.ERR_NO_PW:
            BBS_LOG.error(self._logTag + f"{self._to_call}: S&F password {pw_type} set, but no BBS password "
                                         f"in the UserDB - the forward will be refused")
        self.fwd_pw_check = bbs_fwd_pw.FwdPwCheck(pw_type, password)
        challenge = self.fwd_pw_check.challenge()
        if challenge:
            # SECURITY-753 (KOORDINATION>BBS-223): the partner's answer line (its SID and the BAYCOM characters or
            # the MD5 hash) is '***' in the QSO; the forward session reads the real line
            self._arm_secret_line()
        return ' ' + challenge if challenge else ''

    def _use_call_lock(self) -> bool:
        """ The per call lock is for radio, where the call is all we know. Over Telnet (also behind a
            local link) the security LoginGuard counts per base call and makes the caller wait instead,
            so a faked call cannot lock out the real user there (review S2). Without that guard
            (security off or too old) Telnet gets the call lock as well: fail closed (R19g SOLL 2).
            Own station calls are never locked (user decision BBS-28). """
        if self._is_own_station():
            return False
        if self._origin_kind() != 'TELNET':
            return True
        if getattr(self, '_sec_wait_failed', False):
            return True                         # the guard failed in this session (AP-10 A2)
        return not self._login_guard_on()

    def _login_gate(self) -> bool:
        """ Central lock: True while the BBS login of this connection is not passed (challenge sent
            or connection closing). Every command path calls this first (review R17b M1). """
        if self._user_login_done:
            return False
        if self._user_login is not None:
            return True                         # waiting for the answer
        if self._is_fwd_partner():
            self._user_login_done = True
            return False
        if self._start_user_login():
            return True
        return self._crone_state_index == 100

    def _user_login_quit(self, text: str):
        self.send_output(text, env_vars=False)
        self.change_cli_state(5)                # no more input
        self._crone_state_index = 100           # Quit State

    def _login_blocked_now(self) -> bool:
        """ Call lock or security wait running right now (checked again before an answer counts). """
        if self._use_call_lock() and bbs_user_login.is_locked(self._to_call):
            return True
        return self._login_wait() > 0

    def _start_user_login(self) -> bool:
        """ True: the challenge went out, the answer comes in _s_user_login.
            False: no password (or own station); with _crone_state_index 100 the call is locked. """
        self._user_login_done = True
        pw_type, password = bbs_user_login.user_pw_cfg(self._user_db, self._to_call)
        if pw_type == bbs_user_login.PW_DB_ERROR:
            # fail closed: no login without the check (AP-10 A1); the error is logged there
            BBS_LOG.error(self._logTag + f"BBS login of {self._to_call} refused: UserDB not readable")
            self._user_login_quit(self._getTabStr_CLI('bbs_login_error'))
            self._user_login_done = False
            return False
        if not password:
            return False
        wait = self._login_wait()               # first: a failing guard switches to the call lock
        if self._use_call_lock() and bbs_user_login.is_locked(self._to_call):
            logger.info(self._logTag + f"BBS login of {self._to_call} locked (too many failed logins)")
            BBS_LOG.info(self._logTag + f"BBS login of {self._to_call} locked (too many failed logins)")
            self._user_login_quit(self._getTabStr_CLI('bbs_login_locked'))
            self._user_login_done = False       # stays locked for every later path
            return False
        if wait > 0:
            logger.info(self._logTag + f"BBS login of {self._to_call}: wait {int(wait + 0.999)} s (failed logins)")
            self._user_login_quit(self._getTabStr_CLI('bbs_login_wait').format(int(wait + 0.999)))
            self._user_login_done = False       # stays closed for every later path
            return False
        self._user_login = bbs_user_login.UserLogin(pw_type, password, self._bbs_call or self._my_call_str)
        self._user_login_done = False
        self.can_sidestop = False
        self.change_cli_state(self._USER_LOGIN_STATE)
        challenge = self._user_login.challenge()
        if self._fwdneg_accept_on():
            # R44 (bbs_fwdneg.md 3.1, PLAN-PROTOKOLL>BBS-2 MUSS 1): another PoPT box starts FWDNEG only after our
            # SID. The SID of the normal greeting alone on the first line, the challenge unchanged on its own
            # line: on one line OpenBCM/PoPT would read it as an S&F password challenge.
            challenge = self._bbs.bbs_id_flag.decode('ASCII', 'ignore') + '\r' + challenge
        # SECURITY-753 (KOORDINATION>BBS-223): the answer holds 5 password characters (BAYCOM) or a hash an
        # offline guess can test (MD5) - '***' in the QSO, the remote GUI and the disk; the CLI reads the real line
        self._arm_secret_line()
        self.send_output(challenge, env_vars=False)
        return True

    def _s_user_login(self):
        if self._user_login is None or not self._raw_input:
            return ''
        if self._input_has_bbs_sid():
            # a BBS answers the login challenge with its SID: no login try (no fail count, no lock), also with
            # an S&F answer behind it (PLAN-PROTOKOLL>BBS-2 MUSS 2); counted for the security log (SECURITY>BBS-34)
            self._report_login('fwd_refused', self._user_login.pw_type)
            return self._refuse_fwd('SID at the login challenge')
        if self._fwdneg_at_login():
            return ''
        res = self._user_login.feed(self._raw_input.decode(self._encoding[0], 'ignore'))
        if res is None:
            return ''
        pw_type = self._user_login.pw_type
        if self._login_blocked_now():
            # Another session failed while this challenge was open: a failure, the answer is not
            # checked (no oracle) - parallel sessions cannot get around the wait (review R19g SOLL 1).
            res = (False, '')
        ok, rest = res
        self._user_login = None
        self.can_sidestop = BoxCLI.can_sidestop
        if not ok:
            # Never log the answer. The security system counts the event (IP only over AXIP).
            count = bbs_user_login.note_fail(self._to_call) if self._use_call_lock() else 0
            logger.warning(self._logTag + f"BBS login ({pw_type}) of {self._to_call_str} failed "
                                          f"({count} within 1 h)")
            BBS_LOG.warning(self._logTag + f"BBS login ({pw_type}) of {self._to_call_str} failed")
            if count >= bbs_user_login.LOCK_FAILS:
                BBS_LOG.warning(self._logTag + f"BBS login of {self._to_call} locked for "
                                               f"{bbs_user_login.LOCK_TIME // 60} min")
            self._report_login('login_fail', pw_type)
            self._user_login_quit(self._getTabStr_CLI('bbs_login_failed'))
            return ''
        bbs_user_login.note_ok(self._to_call)
        logger.info(self._logTag + f"BBS login ({pw_type}) of {self._to_call_str} ok")
        self._report_login('login_ok', pw_type)
        self._user_login_done = True
        self._user_login_passed = True
        self.ctext_unpaged(self._s0)
        if rest.strip() and self.state_index == 1:
            self.set_input(rest.encode(self._encoding[0], 'ignore'))
            self.send_output(self.exec_cmd(), self._env_var_cmd)
        return ''

    def _s1(self):
        """ Exec Cmds """
        if self._fwdneg_start():
            return ''
        if self._login_gate():
            return ''
        bbs = self._port_handler.get_bbs()
        if any((
                not hasattr(bbs, 'get_new_pn_count_by_call'),
                not hasattr(bbs, 'get_pms_cfg'),
        )):
            logger.error(self._logTag + "_s1: No BBS !!")
            self.change_cli_state(2)
            self._crone_state_index = 100  # Quit State
            return "******* PoPT-BBS Error !! \r"
        # print("CMD-Handler S1")
        #if not self.stat_identifier:
        ########################
        if getattr(self._connection, 'bbs_connection', None):
            return ''
        pms_cfg: dict = bbs.get_pms_cfg()
        fwd_start = getattr(self._connection, 'bbsFwd_start', None)
        is_partner = self._is_fwd_partner()
        if is_partner and not callable(fwd_start):
            # KOORDINATION>BBS-5: e.g. a NET/ROM L4 circuit without BBS forward support yet.
            # _s1 runs for every input line: warn once per connection.
            if not self._no_fwd_warned:
                self._no_fwd_warned = True
                logger.warning(self._logTag + f"_s1: {self._to_call}: no BBS forward on "
                                              f"{type(self._connection).__name__}, serving as normal BOX user")
        elif is_partner and self._partner_typed_text():
            # U1 (DEV-Koordination 22.12.): a partner who answers with text instead of a SID is a human: user BBS
            logger.info(self._logTag + f"_s1: forward partner {self._to_call} sent no SID, serving as BOX user")
            self._partner_as_user = True
            self._user_login_done = False       # the user login (if set for this call) applies to a human
            return self.ctext_unpaged(self._s0)
        elif is_partner:
            if not self._input_has_bbs_sid() and not bytes(self._raw_input or b'').strip():
                return ''                       # an empty line first: still waiting for the SID
            if fwd_start():
                return ''
            else:
                self._crone_state_index = 100  # Quit State
                return "******* PoPT-BBS Error !! \r"
        self._software_identifier()
        if getattr(self.stat_identifier, 'typ', '') == 'BBS' and self._input_has_bbs_sid():
            return self._refuse_fwd('SID after text, served as BOX user' if self._partner_as_user else '')
        if hasattr(self.stat_identifier, 'typ'):
            if any((
                # Disabling Remote CMDs for non Sysop Stations
                    self.stat_identifier.typ in ['BBS', 'NODE'],     # what the caller sent, not the UserDB (B2)
            )):
                return ''
        ########################
        # Check String Commands
        str_cmd_ret = self._StrCommands.exec_str_cmd(self._last_line + self._raw_input)
        if str_cmd_ret:
            self.send_output(str_cmd_ret, env_vars=False)
            self._last_line     = b''
            self.new_last_line  = b''
            return ''
        if self._check_abort_cmd():
            return ''
        if self._hold_pending is not None:
            answer = self._hold_answer(self._raw_input)
            if answer is not None:
                self.send_output(answer, self._env_var_cmd)
                return ''
        if self._atfix_pending is not None:
            answer = self._atfix_answer(self._raw_input)
            if answer is not None:
                self.send_output(answer, self._env_var_cmd)
                return ''
        if self._mailpw_pending is not None:
            # the password lines: never into the command log, never run as a command
            self.send_output(self._mailpw_answer(self._raw_input), self._env_var_cmd)
            return ''
        if self._alterpw_pending is not None:
            self.send_output(self._alterpw_answer(self._raw_input), self._env_var_cmd)      # as MAILPW
            return ''
        if self._telpw_pending is not None:
            self.send_output(self._telpw_answer(self._raw_input), self._env_var_cmd)       # as MAILPW
            return ''
        self._input = self._raw_input
        self.send_output(self.exec_cmd(), self._env_var_cmd)
        self._last_line = self.new_last_line
        return ''

    def _s2(self):
        """ Quit """
        return self._cmd_q()

    def _s8(self):
        """ Send Message """
        self._input += self._raw_input
        eol = find_eol(self._input)
        if self._send_msg_state == 0:
            # Save Subject Text
            lines = self._input.split(eol)
            raw_subject = lines[0].strip(b'\r\n')
            if raw_subject.strip().upper() == b'/ABORT':
                return self._abort_msg()
            if subject_has_ctrl(raw_subject):
                return self._subject_refused()
            # B0.11 / TESTBBS>BBS-57 U1: the subject is stored byte exact like a received one (subject_from_bytes),
            # sent unchanged and shown by display_text; decoding it in the user's charset here lost UTF-8 and
            # latin-1 titles ('?' at the partner) and rewrote cp437 ones to latin-1
            subject = subject_from_bytes(raw_subject)[:79]
            if not subject:
                # Nachricht fuer {} anulliert.
                self._send_msg_state = 0
                self.change_cli_state(1)
                self.send_output(self._getTabStr_CLI('box_cmd_sp_abort_msg').format(self._out_msg.get('receiver', ) + self.get_ts_prompt()), env_vars=False)
                self._out_msg = GET_MSG_STRUC()
                return
            self._input = eol.join(lines[1:])

            if self._out_msg.get('guest_unverified'):
                subject = (self.GUEST_SUBJECT_MARK + subject)[:79]
            self._out_msg.update(dict(subject=subject))
            # Text eingeben ... (Ende mit /EX oder Ctrl-Z) :
            self.send_output(self._getTabStr_CLI('box_cmd_sp_enter_msg'), env_vars=False)
            self._send_msg_state = 1
            if not self._input:
                return
            # subject, text and '/EX' in one frame (TESTBBS>BBS-32): the text goes on at once, not only
            # with the next input
        if self._send_msg_state == 1:
            # Save Msg Text
            msg_lines = self._input.split(eol)
            msg       = self._out_msg.get('msg', b'')
            """
            if all((not msg_lines[0], not msg)):
                # Nachricht fuer {} anulliert.
                self._send_msg_state = 0
                self.change_cli_state(1)
                self._send_output(self._getTabStr('box_cmd_sp_abort_msg').format(self._out_msg.get('receiver', )))
                self._out_msg = GET_MSG_STRUC()
                return
            """
            eom_found = False
            while msg_lines:
                line: bytes = msg_lines[0]
                msg_lines = msg_lines[1:]
                if msg_lines:
                    line += eol
                elif CNTRL_Z not in line:
                    # B5: a line without its end waits for the rest (the next frame may bring '\r' after '/EX')
                    msg_lines = [line]
                    break

                if is_abort(line):
                    return self._abort_msg()
                # '/EX' in any case and Ctrl-Z end the text like in FBB/OpenBCM; the text before is kept
                eom_found, keep = end_of_text(line)
                msg += keep
                if eom_found:
                    self._send_msg_state = 2
                    break

            self._input = eol.join(msg_lines)
            self._out_msg.update(dict(msg=msg))
            if self._send_msg_state == 1:
                return

        if self._send_msg_state == 2:
            # Send it / Save it
            # print(self._out_msg)
            # Save usw
            # last gate (guest without login): never store a mail the commands above would have refused
            if self._call_unproven() and not self._guest_store_ok():
                BBS_LOG.warning(self._logTag + f"{self._to_call}: guest mail not stored")
                self._out_msg = GET_MSG_STRUC()
                self._send_msg_state = 0
                self.change_cli_state(1)
                self.send_output(self._getTabStr_CLI('box_guest_login_first') + self.get_ts_prompt(),
                                 env_vars=False)
                return
            self._out_msg.pop('guest_unverified', None)
            # one way for prompt and web (webmail N1): text check, store, forward
            # PRIO 90: the charset the user typed in - the mail footer's cs digit (KOORDINATION R64)
            res = self._bbs.submit_prepared(self._out_msg, sync=True, enc=str(self._encoding[0] or ''))
            if not res['ok']:
                # R67 log levels (KOORDINATION go A1): a refused text is the user's input - one WARNING; only a
                # store or forward failure of the box is an ERROR. One line, not one in each log.
                # A3: a bulletin no BL partner takes is logged by the box already (one throttled WARNING)
                own_fault = res['text_key'] in ('bbs_err_store', 'bbs_err_fwd')
                if not res.get('no_route'):
                    BBS_LOG.log(logging.ERROR if own_fault else logging.WARNING,
                                self._logTag + f"_s8: {self._to_call}: {res['text_key']} mid {res['mid']}")
                self._out_msg = GET_MSG_STRUC()
                self._send_msg_state = 0
                self.change_cli_state(1)
                if res['text_key'] in ('bbs_err_store', 'bbs_err_fwd'):
                    text = "\r # Error !! Please contact Sysop !!\r\r"
                else:
                    text = '\r # ' + self._getTabStr_CLI(res['text_key']).format(*res['args']) + '\r\r'
                self.send_output(text + self.get_ts_prompt(), env_vars=False)
                return
            bid, fwd_bbs_list = res['bid'], res['fwd_bbs']
            # Ok. Nachricht an Adresse MD2SAW @ wird geforwardet
            # ueber: MD2BOX MD2SAW  Mid: 24221-MD2BBS  Bytes: 5
            if fwd_bbs_list:
                ret_text = self._getTabStr_CLI('box_cmd_sp_msg_accepted').format(
                    self._out_msg.get('receiver', ''),
                    self._out_msg.get('recipient_bbs', ''),
                    ' '.join(fwd_bbs_list),
                    bid,
                    len(self._out_msg.get('msg', b''))
                )
            else:
                ret_text = self._getTabStr_CLI('box_cmd_sp_msg_accepted_local').format(
                    self._out_msg.get('receiver', ''),
                    bid,
                    len(self._out_msg.get('msg', b''))
                )

            ret_text += self.get_ts_prompt()
            self.send_output(ret_text, env_vars=False)

            self._out_msg = GET_MSG_STRUC()
            self._send_msg_state = 0
            self.change_cli_state(1)
            return

        self._send_msg_state = 0
        self.change_cli_state(1)

    def _s9(self):
        """ New User """
        if self._pn_call() == self.NO_PN_CALL:
            # U3 / MUSS-1: never reached by a guest (see the C text); if it were, nothing is written
            self.change_cli_state(1)
            return ''
        if self._input_has_bbs_sid():
            # F-R3: an unknown BBS calls (first contact) and answers the language menu with its SID:
            # refuse at once, it would wait for our proposals until its timeout (FBB: 5 min, every 15 min)
            return self._refuse_fwd('SID at the new user menu')
        if self._s9_state == 0 and self._fwdneg_start():
            # TESTBBS>BBS-59 N3: a box unknown here negotiates (way b, one-time code) and answers the first
            # contact menu with 'FWDNEG <n>'. bbs_newUser stays cleared: set again, every try of the same box sent
            # the sysop the 'first connection' PN once more (TESTBBS>BBS-63). No paging: see _fwdneg_start (N1).
            return ''
        eol = find_eol(self._raw_input)
        if self._s9_state == 0:
            # Language
            if self._raw_input.endswith(eol):
                inp = self._raw_input.replace(eol, b'')
                if not inp:
                    ret = self._getTabStr_CLI('bbs_new_user_reg1')
                    if getattr(self._user_db_ent, 'Name', ''):
                        ret += f" {self._user_db_ent.Name} ?\r"
                        ret += self._getTabStr_CLI('bbs_new_user_reg_confirm')
                    self.send_output(ret, env_vars=False)
                    self._s9_state = 1
                    return
                try:
                    lang_opt = int(inp.replace(b' ', b''))
                except ValueError:
                    ret = self._getTabStr_CLI('box_parameter_error')
                    ret += '\r'
                    ret += self._getTabStr_CLI('bbs_new_user_reg0')
                    for lang, k in LANG_IND.items():
                        if self.cli_lang == k:
                            ret += f"{lang}*> {k}\r"
                        else:
                            ret += f"{lang} > {k}\r"
                    ret += '>\r'
                    self.send_output(ret)
                    return
                if lang_opt not in LANG_IND.values():
                    ret = self._getTabStr_CLI('box_parameter_error')
                    ret += '\r'
                    ret += self._getTabStr_CLI('bbs_new_user_reg0')
                    for lang, k in LANG_IND.items():
                        if self.cli_lang == k:
                            ret += f"{lang}*> {k}\r"
                        else:
                            ret += f"{lang} > {k}\r"
                    ret += '>\r'
                    self.send_output(ret)
                    return
                self.set_cli_lang(lang_opt)

            ret = self._getTabStr_CLI('bbs_new_user_reg1')
            if getattr(self._user_db_ent, 'Name', ''):
                ret += f" {self._user_db_ent.Name} ?\r"
                ret += self._getTabStr_CLI('bbs_new_user_reg_confirm')
            self.send_output(ret, env_vars=False)

            self._s9_state   = 1
        elif self._s9_state == 1:
            # Name
            if self._raw_input == eol and getattr(self._user_db_ent, 'Name', ''):
                pass
            elif self._raw_input.endswith(eol):
                name = self._raw_input.replace(eol, b'').decode(self._encoding[0], 'ignore')
                self._user_db_ent.Name = str(name)
                self._note_self_entry()
            ret = 'QTH                :'
            if self._user_db_ent.QTH:
                ret += f" {self._user_db_ent.QTH} ?\r"
                ret += self._getTabStr_CLI('bbs_new_user_reg_confirm')
            self.send_output(ret)
            self._s9_state = 2
        elif self._s9_state == 2:
            if self._raw_input == eol and self._user_db_ent.QTH:
                pass
            elif self._raw_input.endswith(eol):
                qth = self._raw_input.replace(eol, b'').decode(self._encoding[0], 'ignore')
                self._user_db_ent.QTH = str(qth)
                self._note_self_entry()
            ret = 'Locator            :'
            if self._user_db_ent.LOC:
                ret += f" {self._user_db_ent.LOC} ?\r"
                ret += self._getTabStr_CLI('bbs_new_user_reg_confirm')
            self.send_output(ret)
            self._s9_state   = 3
        elif self._s9_state == 3:
            if self._raw_input == eol and self._user_db_ent.LOC:
                pass
            elif self._raw_input.endswith(eol):
                loc = self._raw_input.replace(eol, b'').decode(self._encoding[0], 'ignore').upper()
                self._user_db_ent.LOC = str(loc)
                self._note_self_entry()
            if self._user_db_ent.PRmail:
                self.send_output(self._getTabStr_CLI('bbs_new_user_reg2_1').format(self._user_db_ent.PRmail.split('@')[-1]))
                self._s9_state = 41
            else:
                self.send_output(self._getTabStr_CLI('bbs_new_user_reg2_2'), env_vars=False)
                self._s9_state   = 4
        elif self._s9_state == 41:
            if self._raw_input.endswith(eol):
                anw = self._raw_input.replace(eol, b'').upper().replace(b' ', b'')
                if anw in [b'N']:
                    self.send_output(self._getTabStr_CLI('bbs_new_user_reg2_2'), env_vars=False)
                    self._s9_state = 4
                else:
                    ret = self._getTabStr_CLI('bbs_new_user_reg4').format(self._user_db_ent.Name,
                                                                          self._user_db_ent.PRmail,
                                                                          self._user_db_ent.QTH,
                                                                          self._user_db_ent.LOC,
                                                                          )
                    ret += self.get_ts_prompt()
                    self.send_output(ret, env_vars=True)
                    self._s9_state = 10
                    self.can_sidestop = True
                    self.change_cli_state(1)
        elif self._s9_state == 4:
            if self._raw_input.endswith(eol):
                anw = self._raw_input.replace(eol, b'').upper().replace(b' ', b'')
                if anw in [b'N']:
                    self.send_output(self._getTabStr_CLI('bbs_new_user_reg3'), env_vars=False)
                    self._s9_state = 5
                else:
                    pms_cfg  = self._bbs.get_pms_cfg()
                    bbs_call = pms_cfg.get('user', '')
                    regio    = pms_cfg.get('regio', '')
                    if not all((bbs_call, regio)):
                        BBS_LOG.error(self._logTag + f"S9-2: no bbs_call({bbs_call}) or regio({regio})")
                        self.send_output("\r # Error: BBS-Error !\r\r")
                    else:
                        self._user_db_ent.PRmail = f"{self._to_call}@{bbs_call}.{regio}"
                        self._note_self_entry()
                        ret = self._getTabStr_CLI('bbs_new_user_reg4').format(self._user_db_ent.Name,
                                                                              self._user_db_ent.PRmail,
                                                                              self._user_db_ent.QTH,
                                                                              self._user_db_ent.LOC,
                                                                              )
                        new_mail = self._pn_count(self._bbs)
                        if new_mail:
                            ret += self._getTabStr_CLI('box_new_mail_ctext').format(new_mail)
                        ret += self.get_ts_prompt()
                        self.send_output(ret, env_vars=True)
                    self._s9_state = 10
                    self.can_sidestop = True
                    self.change_cli_state(1)
        elif self._s9_state == 5:
            if self._raw_input.endswith(eol):
                PRmail = self._raw_input.replace(eol, b'').decode(self._encoding[0], 'ignore').upper()
                # TODO Mail Address check
                tmp = PRmail.split('.')
                bbs_call = tmp[0]
                db_ent = self._user_db.get_entry(bbs_call, add_new=False)
                if not db_ent:
                    self._user_db_ent.PRmail = str(PRmail)
                elif not db_ent.TYP:
                    # TODO Set ent to BBS and add Mail Address or Noty Sysop
                    self._user_db_ent.PRmail = str(PRmail)
                elif db_ent.TYP != 'BBS':
                    ret = self._getTabStr_CLI('bbs_new_user_error_hbbs_add').format(
                        bbs_call,
                        db_ent.TYP
                    )
                    ret += self._getTabStr_CLI('bbs_new_user_reg2_2')
                    self.send_output(ret)
                    self._s9_state = 4
                    return
                elif not db_ent.PRmail:
                    self._user_db_ent.PRmail = str(PRmail)
                else:
                    bbs_add = str(db_ent.PRmail).split('@')[-1]
                    self._user_db_ent.PRmail = f"{self._to_call}@{bbs_add}"
                self._note_self_entry()


                ret = self._getTabStr_CLI('bbs_new_user_reg4').format(self._user_db_ent.Name,
                                                                      self._user_db_ent.PRmail,
                                                                      self._user_db_ent.QTH,
                                                                      self._user_db_ent.LOC,
                                                                      )
                new_mail = self._pn_count(self._bbs)
                if new_mail:
                    ret += self._getTabStr_CLI('box_new_mail_ctext').format(new_mail)
                ret += self.get_ts_prompt()
                self.send_output(ret, env_vars=True)
                self._s9_state = 10
                self.can_sidestop = True
                self.change_cli_state(1)
        else:
            BBS_LOG.error(self._logTag + f"S9-?: self._s9_state = {self._s9_state}")
            self.send_output("\r # Error: BBS-Error S9 !\r\r")
            self._s9_state = 10
            self.can_sidestop = True
            self.change_cli_state(1)


    ##############################################
    #
    def send_output(self, ret, env_vars=False):
        if ret:
            if self.state_index in [8]:
                # Send Msg
                if type(ret) is str:
                    ret = ret.encode(self._encoding[0], self._encoding[1])
                    ret = ret.replace(b'\n', b'\r')
                send_cli(self._connection, ret, use_prp=True)
                return

            if type(ret) is str:
                if env_vars:
                    ret = replace_StringVARS(ret,
                                             port=self._own_port,
                                             port_handler=self._port_handler,
                                             connection=self._connection,
                                             user_db=self._user_db)
                # ret = zeilenumbruch_lines(ret)
                ret = ret.encode(self._encoding[0], self._encoding[1])
                ret = ret.replace(b'\n', b'\r')
            if all((
                    self.can_sidestop,
                    self.cli_sidestop,
                    not self.no_sidestop(),     # PRIO 115: C-text and forward/script sessions
            )):
                self._send_out_sidestop(ret)
                return
            send_cli(self._connection, ret, use_prp=True)
    ##############################################
    # BOX
    def _cmd_box_l_from(self):
        bbs = self._port_handler.get_bbs()
        if not hasattr(bbs, 'get_bl_msg_tabCLI'):
            logger.error("CLI: _cmd_box_lb: No BBS available")
            return "\r # Error: No Mail-Box available !\r\r"

        self._decode_param(defaults=[''])
        if not self._parameter:
            return self._getTabStr_CLI('box_parameter_error')
        if not self._parameter[0]:
            return self._getTabStr_CLI('box_parameter_error')
        param    = self._parameter[0].upper()
        msg_list = bbs.get_l_from(param)

        if not msg_list:
            return f"{self._getTabStr_CLI('hint_no_mail_for').format(param)}\r"

        self._ss_state = 1
        ret = '\r'
        BOX_MAIL_TAB_HEADER = (self._getTabStr_CLI('box_lm_header') +
                               "===== ==== ====== ====== ====== ====== ====/==== ======\r")
        BOX_MAIL_TAB_DATA = lambda data: (f"{str(data[0]).ljust(5)} "
                                          f"{data[-1].ljust(4)} "
                                          f"{display_addr(data[1]).ljust(6)} "
                                          f"{display_addr(data[2]).ljust(6)}@"
                                          f"{display_addr(data[3].split('.')[0]).ljust(6)} "
                                          f"{display_addr(data[4]).ljust(6)} "
                                          f"{''.join(data[5].split(' ')[0].split('-')[1:])}/{''.join(data[5].split(' ')[1].split(':')[:-1])} "
                                          f"{display_text(data[6])}"
                                          )
        ret += BOX_MAIL_TAB_HEADER
        for el in msg_list:
            try:
                ret += BOX_MAIL_TAB_DATA(el)[:79] + '\r'
            except IndexError:
                BBS_LOG.debug(self._logTag + f"Mail list: incomplete row skipped: {el}")
        return ret + '\r'

    def _cmd_box_l_to(self):
        bbs = self._port_handler.get_bbs()
        if not hasattr(bbs, 'get_bl_msg_tabCLI'):
            logger.error("CLI: _cmd_box_lb: No BBS available")
            return "\r # Error: No Mail-Box available !\r\r"

        self._decode_param(defaults=[''])
        if not self._parameter:
            return self._getTabStr_CLI('box_parameter_error')
        if not self._parameter[0]:
            return self._getTabStr_CLI('box_parameter_error')
        param    = self._parameter[0].upper()
        msg_list = bbs.get_l_to(param, self._pn_call())

        if not msg_list:
            return f"{self._getTabStr_CLI('hint_no_mail_for').format(param)}\r"

        self._ss_state = 1
        ret = '\r'
        BOX_MAIL_TAB_HEADER = (self._getTabStr_CLI('box_lm_header') +
                               "===== ==== ====== ====== ====== ====== ====/==== ======\r")
        BOX_MAIL_TAB_DATA = lambda data: (f"{str(data[0]).ljust(5)} "
                                          f"{data[-1].ljust(4)} "
                                          f"{display_addr(data[1]).ljust(6)} "
                                          f"{display_addr(data[2]).ljust(6)}@"
                                          f"{display_addr(data[3].split('.')[0]).ljust(6)} "
                                          f"{display_addr(data[4]).ljust(6)} "
                                          f"{''.join(data[5].split(' ')[0].split('-')[1:])}/{''.join(data[5].split(' ')[1].split(':')[:-1])} "
                                          f"{display_text(data[6])}"
                                          )
        ret += BOX_MAIL_TAB_HEADER

        for el in msg_list:
            flag = el[-1]
            # if el[7]:
            #     flag += 'N'
            el = list(el)
            el.append(flag)
            try:
                ret += BOX_MAIL_TAB_DATA(el)[:79] + '\r'
            except IndexError:
                BBS_LOG.debug(self._logTag + f"Mail list: incomplete row skipped: {el}")
        return ret + '\r'

    def _cmd_box_l_at(self):
        bbs = self._port_handler.get_bbs()
        if not hasattr(bbs, 'get_bl_msg_tabCLI'):
            logger.error("CLI: _cmd_box_lb: No BBS available")
            return "\r # Error: No Mail-Box available !\r\r"

        self._decode_param(defaults=[''])
        if not self._parameter:
            return self._getTabStr_CLI('box_parameter_error')
        if not self._parameter[0]:
            return self._getTabStr_CLI('box_parameter_error')
        param = self._parameter[0].upper()
        msg_list = bbs.get_l_at(param, self._pn_call())

        if not msg_list:
            return f"{self._getTabStr_CLI('hint_no_mail_for').format(param)}\r"

        self._ss_state = 1
        ret = '\r'
        BOX_MAIL_TAB_HEADER = (self._getTabStr_CLI('box_lm_header') +
                               "===== ==== ====== ====== ====== ====== ====/==== ======\r")
        BOX_MAIL_TAB_DATA = lambda data: (f"{str(data[0]).ljust(5)} "
                                          f"{data[-1].ljust(4)} "
                                          f"{display_addr(data[1]).ljust(6)} "
                                          f"{display_addr(data[2]).ljust(6)}@"
                                          f"{display_addr(data[3].split('.')[0]).ljust(6)} "
                                          f"{display_addr(data[4]).ljust(6)} "
                                          f"{''.join(data[5].split(' ')[0].split('-')[1:])}/{''.join(data[5].split(' ')[1].split(':')[:-1])} "
                                          f"{display_text(data[6])}"
                                          )
        ret += BOX_MAIL_TAB_HEADER

        for el in msg_list:
            flag = el[-1]
            # if el[7]:
            #     flag += 'N'
            el = list(el)
            el.append(flag)
            try:
                ret += BOX_MAIL_TAB_DATA(el)[:79] + '\r'
            except IndexError:
                BBS_LOG.debug(self._logTag + f"Mail list: incomplete row skipped: {el}")
        return ret + '\r'

    def _cmd_box_lb(self):
        bbs = self._port_handler.get_bbs()
        if not hasattr(bbs, 'get_bl_msg_tabCLI'):
            logger.error("CLI: _cmd_box_lb: No BBS available")
            return "\r # Error: No Mail-Box available !\r\r"

        msg_list = list(bbs.get_bl_msg_tabCLI())
        if not msg_list:
            return f"{self._getTabStr_CLI('hint_no_mail')}\r"

        self._ss_state = 1
        ret = '\r'
        BOX_MAIL_TAB_HEADER = (self._getTabStr_CLI('box_lm_header') +
                               "===== ==== ====== ====== ====== ====== ====/==== ======\r")
        BOX_MAIL_TAB_DATA = lambda data: (f"{str(data[0]).ljust(5)} "
                                          f"{data[-1].ljust(4)} "
                                          f"{display_addr(data[1]).ljust(6)} "
                                          f"{display_addr(data[2]).ljust(6)}@{display_addr(data[3]).ljust(6)} "
                                          f"{display_addr(data[4]).ljust(6)} "
                                          f"{''.join(data[5].split(' ')[0].split('-')[1:])}/{''.join(data[5].split(' ')[1].split(':')[:-1])} "
                                          f"{display_text(data[6])}"
                                          )
        ret += BOX_MAIL_TAB_HEADER
        msg_list.reverse()
        for el in msg_list:
            flag = 'B'
            # if el[7]:
            #     flag += 'N'
            el = list(el)
            el.append(flag)
            #print(el)
            try:
                ret += BOX_MAIL_TAB_DATA(el)[:79] + '\r'
            except IndexError:
                BBS_LOG.debug(self._logTag + f"Mail list: incomplete row skipped: {el}")
        return ret + '\r'

    def _cmd_box_lt(self):
        """ PRIO 163: LT [<no>|<id>|ALL] - the bulletins of the box by theme (KOORDINATION>BBS-212), read only """
        bbs = self._port_handler.get_bbs()
        if not hasattr(bbs, 'themes_lt'):
            logger.error("CLI: _cmd_box_lt: No BBS available")
            return "\r # Error: No Mail-Box available !\r\r"
        self._decode_param(defaults=[''])
        params = [str(p) for p in (self._parameter or []) if p]
        arg = params[0] if params else ''
        if len(arg) > 12:
            return self._getTabStr_CLI('box_parameter_error')
        try:
            lines = bbs.themes_lt(arg, text_of=self._getTabStr_CLI)
        except Exception as ex:
            logger.error(self._logTag + f"LT: {ex!r}")
            return "\r # LT: not available\r\r"
        return '\r' + '\r'.join(lines) + '\r\r'

    def _cmd_box_ln(self):
        bbs = self._port_handler.get_bbs()
        if not hasattr(bbs, 'get_pn_msg_tab_by_call'):
            logger.error("CLI: _cmd_box_lm: No BBS available")
            return "\r # Error: No Mail-Box available !\r\r"

        msg_list = list(bbs.get_pn_msg_tab_by_call(self._pn_call()))
        #print(msg_list)
        if not msg_list:
            return f"{self._getTabStr_CLI('hint_no_mail')}\r"
        self._ss_state = 1
        ret = '\r'
        BOX_MAIL_TAB_HEADER = (self._getTabStr_CLI('box_lm_header') +
                               "===== ==== ====== ====== ====== ====== ====/==== ======\r")
        BOX_MAIL_TAB_DATA = lambda data: (f"{str(data[0]).ljust(5)} "
                                          f"{data[-1].ljust(4)} "
                                          f"{display_addr(data[1]).ljust(6)} "
                                          f"{display_addr(data[2]).ljust(6)}@"
                                          f"{display_addr(data[3].split('.')[0]).ljust(6)} "
                                          f"{display_addr(data[4]).ljust(6)} "
                                          f"{''.join(data[5].split(' ')[0].split('-')[1:])}/{''.join(data[5].split(' ')[1].split(':')[:-1])} "
                                          f"{display_text(data[6])}"
                                          )
        ret += BOX_MAIL_TAB_HEADER
        msg_list.reverse()
        tr = False
        for el in msg_list:
            flag = 'P'
            if el[7]:
                flag += 'N'
                el = list(el)
                el.append(flag)
                tr = True
                try:
                    ret += BOX_MAIL_TAB_DATA(el)[:79] + '\r'
                except IndexError:
                    BBS_LOG.debug(self._logTag + f"Mail list: incomplete row skipped: {el}")
        if not tr:
            return f"{self._getTabStr_CLI('hint_no_mail')}\r"
        return ret + '\r'

    def _cmd_box_lm(self):
        bbs = self._port_handler.get_bbs()
        if not hasattr(bbs, 'get_pn_msg_tab_by_call'):
            logger.error("CLI: _cmd_box_lm: No BBS available")
            return "\r # Error: No Mail-Box available !\r\r"

        msg_list = list(bbs.get_pn_msg_tab_by_call(self._pn_call()))
        if not msg_list:
            return f"{self._getTabStr_CLI('hint_no_mail')}\r"
        self._ss_state = 1
        ret = '\r'
        BOX_MAIL_TAB_HEADER = (self._getTabStr_CLI('box_lm_header') +
                               "===== ==== ====== ====== ====== ====== ====/==== ======\r")
        BOX_MAIL_TAB_DATA = lambda data: (f"{str(data[0]).ljust(5)} "
                                          f"{data[-1].ljust(4)} "
                                          f"{display_addr(data[1]).ljust(6)} "
                                          f"{display_addr(data[2]).ljust(6)}@"
                                          f"{display_addr(data[3].split('.')[0]).ljust(6)} "
                                          f"{display_addr(data[4]).ljust(6)} "
                                          f"{''.join(data[5].split(' ')[0].split('-')[1:])}/{''.join(data[5].split(' ')[1].split(':')[:-1])} "
                                          f"{display_text(data[6])}"
                                          )
        ret += BOX_MAIL_TAB_HEADER
        msg_list.reverse()
        for el in msg_list:
            flag = 'P'
            if el[7]:
                flag += 'N'
            el = list(el)
            el.append(flag)
            try:
                ret += BOX_MAIL_TAB_DATA(el)[:79] + '\r'
            except IndexError:
                BBS_LOG.debug(self._logTag + f"Mail list: incomplete row skipped: {el}")
        return ret + '\r'

    def get_allowed_cmds(self):
        """ B3: 'L' comes with the right for LL, 'S' with SP or SB (like GAME with POKER) """
        # no CLI_RIGHTS_MIGRATION entry: L/S follow LL resp. SP/SB only, also if a stored right table lists them
        allowed = [cmd for cmd in DefaultCLI.get_allowed_cmds(self) if cmd not in ('L', 'S')]
        extra = []
        if 'LL' in allowed:
            extra.append('L')
        if 'SP' in allowed or 'SB' in allowed:
            extra.append('S')
        # guestbook (BBS-274): like the node, while off the commands do not exist
        if ('SHOUT' in allowed or 'GUEST' in allowed) and not guestbook_cfg()['on']:
            allowed = [cmd for cmd in allowed if cmd not in ('SHOUT', 'GUEST')]
        # first: the exact one-letter word wins over every other short form ('L' is no LINFO/LOC)
        return extra + [cmd for cmd in allowed if cmd not in extra]

    def _cmd_box_l(self):
        """ B3 'L' like FBB/OpenBCM: own PN and bulletins since the last L """
        bbs = self._port_handler.get_bbs()
        if not hasattr(bbs, 'get_l_since_last'):
            logger.error(self._logTag + "_cmd_box_l: No BBS available")
            return "\r # Error: No Mail-Box available !\r\r"
        msg_list = bbs.get_l_since_last(self._pn_call(), self._to_call)
        if not msg_list:
            return f"{self._getTabStr_CLI('hint_no_mail')}\r"
        return self._ll_table(msg_list)

    def _cmd_box_s(self):
        """ B3 'S <to>[@<bbs>]' like FBB/OpenBCM: a call gets a PN (SP), anything else a bulletin (SB);
            only with the right for that one. R74: the rule of bbs_submit.mail_type (the same as SMTP) - SYSOP and
            a call without a digit (CB net) addressed to a packet BBS are a PN too """
        raw = b''.join(p for p in self._parameter if isinstance(p, bytes))
        to, at = split_address(raw.decode(self._encoding[0], 'ignore').replace('\r', '').strip())
        cmd = 'SP' if mail_type(to, at, *self._s_lists()) == 'P' else 'SB'
        if cmd not in DefaultCLI.get_allowed_cmds(self):
            self._log_cmd(cmd, cmd_log.RES_DENIED)
            return f"\r # {self._getTabStr_CLI('cmd_not_known')}\r"
        return self._cmd_box_sp() if cmd == 'SP' else self._cmd_box_sb()

    def _s_lists(self) -> tuple:
        """ (distributors, known BBS, topics, rubric, is_user) for mail_type: web_bl_dist + local_dist, own call +
            forward partners, local_theme, the box's bulletin rubrics and user DB; empty without a box """
        get_bbs = getattr(getattr(self, '_port_handler', None), 'get_bbs', None)
        bbs = get_bbs() if callable(get_bbs) else None
        cfg = bbs.get_pms_cfg() if callable(getattr(bbs, 'get_pms_cfg', None)) else {}
        cfg = cfg if isinstance(cfg, dict) else {}
        partners = bbs.get_fwd_partner_calls() if callable(getattr(bbs, 'get_fwd_partner_calls', None)) else []
        dists = list(cfg.get('web_bl_dist') or []) + list(cfg.get('local_dist') or [])
        rubric = getattr(bbs, 'is_rubric', None)
        is_user = getattr(bbs, 'is_user_call', None)
        return (dists, [cfg.get('user', '')] + list(partners or []), list(cfg.get('local_theme') or []),
                rubric if callable(rubric) else None, is_user if callable(is_user) else None)

    def _cmd_box_ll(self):
        bbs = self._port_handler.get_bbs()
        if not hasattr(bbs, 'del_pn_in_by_IDs'):
            logger.error(self._logTag + "_cmd_box_km: No BBS available")
            return "\r # Error: No Mail-Box available !\r\r"

        # self._parameter = self._parameter[0]
        self._decode_param(defaults=[0])

        if not self._parameter:
            return self._getTabStr_CLI('box_parameter_error')
        msg_list = bbs.get_ll(self._parameter[0], self._pn_call())
        if not msg_list:
            return f"{self._getTabStr_CLI('hint_no_mail')}\r"
        return self._ll_table(msg_list)

    def _ll_table(self, msg_list) -> str:
        """ the list of LL and L (rows of bbs_get_ll) """
        self._ss_state = 1
        ret = '\r'
        BOX_MAIL_TAB_HEADER = (self._getTabStr_CLI('box_lm_header') +
                               "===== ==== ====== ====== ====== ====== ====/==== ======\r")
        BOX_MAIL_TAB_DATA = lambda data: (f"{str(data[0]).ljust(5)} "
                                          f"{data[-1].ljust(4)} "
                                          f"{display_addr(data[1]).ljust(6)} "
                                          f"{display_addr(data[2]).ljust(6)}@"
                                          f"{display_addr(data[3].split('.')[0]).ljust(6)} "
                                          f"{display_addr(data[4]).ljust(6)} "
                                          f"{''.join(data[5].split(' ')[0].split('-')[1:])}/{''.join(data[5].split(' ')[1].split(':')[:-1])} "
                                          f"{display_text(data[6])}"
                                          )
        ret += BOX_MAIL_TAB_HEADER
        for el in msg_list:
            flag = el[-1]
            if el[7]:
                flag += 'N'
            el = list(el)
            el.append(flag)
            try:
                ret += BOX_MAIL_TAB_DATA(el)[:79] + '\r'
            except IndexError:
                BBS_LOG.debug(self._logTag + f"Mail list: incomplete row skipped: {el}")
        return ret + '\r'


    def _cmd_box_km(self):
        bbs = self._port_handler.get_bbs()
        if not hasattr(bbs, 'del_old_pn_msg_by_call'):
            logger.error(self._logTag + "_cmd_box_km: No BBS available")
            return "\r # Error: No Mail-Box available !\r\r"
        ret = bbs.del_old_pn_msg_by_call(self._pn_call())
        return self._getTabStr_CLI('box_msg_del').format(len(ret))

    def _cmd_box_k(self):
        bbs = self._port_handler.get_bbs()
        if not hasattr(bbs, 'del_pn_in_by_IDs'):
            logger.error(self._logTag + "_cmd_box_km: No BBS available")
            return "\r # Error: No Mail-Box available !\r\r"
        self._parameter = self._parameter[:5]
        default_types = [0 for x in self._parameter]
        self._decode_param(defaults=default_types)

        ret = bbs.del_pn_in_by_IDs(self._parameter, self._pn_call())
        if not ret:
            return self._getTabStr_CLI('box_parameter_error')
        ret = [str(x[0]) for x in ret]
        msg_id_str = ' '.join(ret)
        return self._getTabStr_CLI('box_msg_del_k').format(msg_id_str)

    # ---- R41 held mails (bbs_hold facade, bbs_hold_cli texts) ---------------------------------------------------
    def _hold_right(self, *rights) -> bool:
        """ Every right given (sysop_right: SYS, or the function right; a Telnet guest never). A right without the
            SYS login counts only for a proven call (RECHTE>BBS-1, F-RM1: no unproven way). Fail closed. """
        try:
            if not all(self.sysop_right(right) for right in rights):
                return False
            if getattr(self._BaycomAuth_srv, 'is_auth', False) is True:
                return True
            return self._pn_call() != self.NO_PN_CALL
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('bbs_hold_right', type(ex).__name__),
                          self._logTag + f"held mails: right not readable ({type(ex).__name__}), refused")
            return False

    def _hold_facade(self):
        get_hold = getattr(self._bbs, 'get_hold', None)
        return get_hold() if callable(get_hold) else None

    def _hold_texts(self) -> dict:
        tab = self._getTabStr_CLI
        texts = {k: tab(f'bbs_hold_{k}') for k in ('head', 'cols', 'more', 'view_head', 'view_addr', 'view_subj',
                                                    'view_foot')}
        for key in ('rule', 'passive_pn', 'no_crc', 'by_hand', 'old'):       # by_hand: BBS-295 (b)
            texts[key] = tab(f'bbs_hold_r_{key}')
        return texts

    def _hold_words(self) -> list:
        return [bytes(p).decode(self._encoding[0], 'ignore').replace('\r', '').strip()
                for p in (self._parameter or []) if bytes(p).strip()]

    def _hold_list_rows(self):
        """ the held mails, and the number map of this session; None on a DB error (logged) """
        hold = self._hold_facade()
        if hold is None:
            return None
        try:
            rows = hold.list()
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('bbs_hold_list', type(ex).__name__),
                          self._logTag + f"held mails: list failed ({ex!r})")
            return None
        self._hold_map = {r['nr']: r['bid'] for r in rows}
        return rows

    def _hold_login_hint(self, bbs) -> str:
        """ After the BOX entry, only with bbs_hold_view; '' without held mails (also no '0') """
        summary_fnc = getattr(bbs, 'held_summary', None)
        if not callable(summary_fnc) or not self._hold_right(self.HOLD_RIGHT_VIEW):
            return ''
        try:
            return bbs_hold_cli.login_hint(summary_fnc(), self._getTabStr_CLI('bbs_hold_login_hint'))
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('bbs_hold_hint', type(ex).__name__),
                          self._logTag + f"held mails: hint failed ({ex!r})")
            return ''

    def _cmd_box_hold(self):
        words = self._hold_words()
        sub = words[0].upper() if words else ''
        if not sub or sub.isdigit():
            return self._hold_cmd_list(words)
        rest = words[1:]
        for name, fnc in (('R', self._hold_cmd_read), ('OK', self._hold_cmd_release),
                          ('DEL', self._hold_cmd_discard), ('UNDO', self._hold_cmd_restore)):
            if sub == name:
                return fnc(rest)
        return self._getTabStr_CLI('bbs_hold_usage')

    def _cmd_box_lh(self):
        return self._hold_cmd_list(self._hold_words())

    def _cmd_box_rh(self):
        return self._hold_cmd_read(self._hold_words())

    def _cmd_box_re(self):
        return self._hold_cmd_release(self._hold_words())

    def _cmd_box_kh(self):
        return self._hold_cmd_discard(self._hold_words())

    # ---- ATFIX (KOORDINATION>BBS-106/111): bulletins stored with an empty @BBS before the fix
    def _atfix_texts(self) -> dict:
        return {key: self._getTabStr_CLI('bbs_atfix_' + key) for key in ('head', 'cols', 'more', 'foot')}

    def _atfix_rows(self):
        """ the preview, and the number map of this session; None on an error (logged) """
        fnc = getattr(self._bbs, 'empty_at_preview', None)
        if not callable(fnc):
            return None
        try:
            rows = list(fnc())
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('bbs_atfix_list', type(ex).__name__),
                          self._logTag + f"ATFIX: preview failed ({ex!r})")
            return None
        self._atfix_map = {nr: r['mid'] for nr, r in enumerate(rows, 1)}
        self._atfix_seen = tuple(r['mid'] for r in rows)
        return rows

    def _atfix_list(self, start=1) -> str:
        rows = self._atfix_rows()
        if rows is None:
            return self._getTabStr_CLI('bbs_atfix_error')
        if not rows:
            return self._getTabStr_CLI('bbs_atfix_none')
        return '\r' + bbs_empty_at.format_list(rows, self._atfix_texts(), start=start)

    def _cmd_box_atfix(self):
        """ ATFIX [<from no>]: preview (read only). ATFIX <@BBS> ALL|<no>[,<no>|<from>-<to>]: asks J/N, then sets
            the @BBS; the numbers are those of the last preview of this session, a changed list is shown again """
        if not self.sysop_right():
            return self._getTabStr_CLI('bbs_hold_no_right')
        self._atfix_pending = None
        words = self._hold_words()
        if not words or (len(words) == 1 and words[0].isdigit()):
            return self._atfix_list(int(words[0]) if words and int(words[0]) > 0 else 1)
        if len(words) < 2:
            return self._getTabStr_CLI('bbs_atfix_usage')
        at = bbs_empty_at.clean_at(words[0])
        if not at:
            return self._getTabStr_CLI('bbs_atfix_bad_at').format(display_addr(words[0])[:40])
        seen = self._atfix_seen
        if not seen:
            return self._getTabStr_CLI('bbs_atfix_first')
        rows = self._atfix_rows()
        if rows is None:
            return self._getTabStr_CLI('bbs_atfix_error')
        if self._atfix_seen != seen:
            if not rows:
                return self._getTabStr_CLI('bbs_atfix_changed') + self._getTabStr_CLI('bbs_atfix_none')
            return (self._getTabStr_CLI('bbs_atfix_changed') +
                    '\r' + bbs_empty_at.format_list(rows, self._atfix_texts()))
        if [w.upper() for w in words[1:]] == ['ALL']:
            nums = sorted(self._atfix_map)
        else:
            try:
                nums = bbs_hold_cli.parse_numbers(words[1:])
            except ValueError:
                return self._getTabStr_CLI('bbs_atfix_usage')
            unknown = [str(n) for n in nums if n not in self._atfix_map]
            if unknown:
                return self._getTabStr_CLI('bbs_atfix_bad_nr').format(', '.join(unknown))
        mids = [self._atfix_map[n] for n in nums]
        self._atfix_pending = (at, mids, nums, time.time() + self.HOLD_CONFIRM_S)
        return self._getTabStr_CLI('bbs_atfix_ask').format(at=at, count=len(nums), nums=_nums_text(nums))

    # ---- KOORDINATION>BBS-126: mail server commands (doc/protokolle/bbs_pop3.md 6.9, 9)
    MAILPW_WAIT_S = 120

    def _mail_mgr(self):
        get = getattr(self._bbs, 'mail_servers', None)
        return get() if callable(get) else None

    MAILSRV_WAYS = ('local', 'gui')        # the ways that may change the mail server settings (not Telnet TLS)

    def _cmd_box_mailsrv(self):
        if not self.sysop_right():
            return self._getTabStr_CLI('bbs_hold_no_right')
        mgr = self._mail_mgr()
        if mgr is None:
            return self._getTabStr_CLI('box_mailsrv_none')
        words = [w.upper() for w in self._hold_words()]
        if not words:
            return self._mailsrv_state(mgr)
        form = None
        server = words[0].lower() if words[0] in ('POP3', 'NNTP', 'SMTP') else ''
        if server and len(words) == 2 and words[1] in ('ON', 'OFF'):
            form = {'on': words[1] == 'ON'}
        elif server and len(words) == 3 and words[1] == 'PORT' and words[2].isdigit():
            form = {'port': int(words[2])}
        elif server and len(words) == 3 and words[1] == 'BIND':
            form = {'bind': self._hold_words()[2].strip()}
        if form is None:
            return self._getTabStr_CLI('box_mailsrv_usage')
        if self._mailpw_kind() not in self.MAILSRV_WAYS:
            # spec 6.15 (N51, SECURITY-278 M1): on/port/bind are local fields - only at the device
            return self._getTabStr_CLI('box_mailsrv_not_here')
        from bbs.mail_server.cfg_apply import apply_form
        try:
            res = apply_form(form, mgr, by=bbs_user_login.base_call(self._to_call), server=server)
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('box_mailsrv', type(ex).__name__),
                          self._logTag + f"MAILSRV: not saved ({ex!r})")
            return self._getTabStr_CLI('box_mailpw_failed')
        if not res['ok']:
            fields = ', '.join(sorted({e[0] for e in res['errors']}))
            return self._getTabStr_CLI('box_mailsrv_bad').format(fields=fields)
        return self._mailsrv_state(mgr)

    def _mailsrv_state(self, mgr) -> str:
        state = mgr.state()
        out = []
        for server, name, tls in (('pop3', 'POP3', 'STLS'), ('nntp', 'NNTP', 'STARTTLS'),
                                  ('smtp', 'SMTP', 'STARTTLS')):
            st = state.get(server)
            if st is None:
                continue
            if st.get('running'):
                out.append(self._getTabStr_CLI('box_mailsrv_run').format(
                    name=name, bind=st.get('bind'), port=st.get('port'), n=st.get('clients', 0),
                    tls=tls if st.get('tls') else '-'))
            else:
                out.append(self._getTabStr_CLI('box_mailsrv_off').format(name=name,
                                                                          reason=st.get('problem') or 'off'))
        return ''.join(out)

    def _cmd_box_mailacc(self):
        if not self.sysop_right():
            return self._getTabStr_CLI('bbs_hold_no_right')
        words = self._hold_words()
        mgr = self._mail_mgr()
        if mgr is None:
            return self._getTabStr_CLI('box_mailsrv_none')
        if len(words) != 2 or words[1].upper() not in ('ON', 'OFF'):
            return self._getTabStr_CLI('box_mailacc_usage')
        on = words[1].upper() == 'ON'
        key = mgr.set_access(words[0], on, by=bbs_user_login.base_call(self._to_call))
        if key:
            return self._getTabStr_CLI(key)
        return self._getTabStr_CLI('box_mailacc_on' if on else 'box_mailacc_off').format(
            call=bbs_user_login.base_call(words[0]))

    def _mailpw_kind(self) -> str:
        """ the way of the user's own connection: 'telnet_tls' is the only protected one the box can see today
        (local console and GUI go through the facade). Radio, AXIP, NET/ROM, Telnet without TLS: refused. """
        origin = self._origin_conn()
        if origin is None:
            return ''
        if self._origin_kind() == 'TELNET' and getattr(origin, 'telnet_tls', False) is True:
            return 'telnet_tls'
        return str(self._origin_kind() or '').lower()

    def _cmd_box_mailpw(self):
        self._mailpw_pending = None
        from bbs.mail_server.mail_auth import may_set_here as mail_kind_ok      # here: telnet imports the CLI
        if not mail_kind_ok(self._mailpw_kind()):
            return self._getTabStr_CLI('box_mailpw_not_here')
        words = self._hold_words()
        own = bbs_user_login.base_call(self._to_call)
        call = bbs_user_login.base_call(words[0]) if words else own
        if call != own and not self.sysop_right():
            return self._getTabStr_CLI('bbs_hold_no_right')
        # the own password: SYS proves the call (E12.08: not a sysop right, any level with a SYS password)
        if call == own and not (self._user_login_passed or self.sys_logged_in()):
            return self._getTabStr_CLI('box_mailpw_login_first')
        if self._mail_mgr() is None:
            return self._getTabStr_CLI('box_mailsrv_none')
        self._mailpw_pending = (call, None, time.time() + self.MAILPW_WAIT_S)
        self._arm_secret_line(lines=2)          # both answers may come typed ahead in one frame
        return self._getTabStr_CLI('box_mailpw_ask').format(call=call)

    def _arm_secret_line(self, lines: int = 1):
        """ SECURITY-753: the next RX line(s) of this connection are a password - '***' in the QSO
        (core/qso_secret); a line after them is shown (the command after a login answer, KOORDINATION>CORE-212) """
        conns = [self._connection]
        try:
            origin = self._origin_conn()          # via a node: the user's own leg shows the line too
        except Exception:     # noqa: BLE001  no origin known: the box connection is armed
            origin = None
        if origin is not None and origin is not self._connection:
            conns.append(origin)
        for conn in conns:
            qso_secret.arm(conn, self.MAILPW_WAIT_S, lines=lines)

    def _disarm_secret_line(self):
        """ SECURITY-753: a dialog cancelled - no password line is expected any more """
        from core import qso_secret
        conns = [self._connection]
        try:
            origin = self._origin_conn()
        except Exception:     # noqa: BLE001  no origin known: the box connection only
            origin = None
        if origin is not None and origin is not self._connection:
            conns.append(origin)
        for conn in conns:
            qso_secret.disarm(conn)

    def _mailpw_answer(self, raw) -> str:
        call, first, deadline = self._mailpw_pending
        text = bytes(raw or b'').decode('utf-8', 'ignore').replace('\r', '').replace('\n', '')
        if time.time() > deadline or not text:
            self._mailpw_pending = None
            return self._getTabStr_CLI('bbs_hold_cancel')
        if first is None:
            self._mailpw_pending = (call, text, deadline)
            self._arm_secret_line()
            return self._getTabStr_CLI('box_mailpw_again')
        self._mailpw_pending = None
        if text != first:
            return self._getTabStr_CLI('box_mailpw_mismatch')
        mgr = self._mail_mgr()
        from bbs.mail_server.mail_auth import may_set_here as mail_kind_ok
        if mgr is None or not mail_kind_ok(self._mailpw_kind()):
            return self._getTabStr_CLI('box_mailpw_not_here')
        key = mgr.set_password(call, text, by=bbs_user_login.base_call(self._to_call), kind=self._mailpw_kind(),
                               ip=self._origin_ip())
        return self._getTabStr_CLI(key or 'box_mailpw_set').format(call=call)

    # ---------------------------------------------------------------- PRIO 175: TELPW
    TELPW_WAIT_S = 120
    TELPW_WRONG_MAX = 3

    def _telpw_way_ok(self) -> bool:
        """ Telnet with TLS, logged in there with the telnet password of this very call (never radio, AXIP,
            NET/ROM, Telnet without TLS) """
        return self._mailpw_kind() == 'telnet_tls' and self._telnet_call_proven()

    def _cmd_box_telpw(self):
        self._telpw_pending = None
        if not self._telpw_way_ok():
            return self._getTabStr_CLI('box_telpw_not_here')
        if self._telpw_wrong >= self.TELPW_WRONG_MAX:
            return self._getTabStr_CLI('box_telpw_wrong')
        call = bbs_user_login.base_call(self._to_call)          # the call of the session, never a typed one
        self._telpw_pending = [call, None, None, time.time() + self.TELPW_WAIT_S]
        self._arm_secret_line()                                 # SECURITY-753: the answer is '***' in the QSO
        return self._getTabStr_CLI('box_telpw_old').format(call=call)

    def _telpw_answer(self, raw) -> str:
        call, old, new, deadline = self._telpw_pending
        text = bytes(raw or b'').decode('utf-8', 'ignore').replace('\r', '').replace('\n', '')
        if time.time() > deadline or not text:
            self._telpw_pending = None
            self._disarm_secret_line()
            return self._getTabStr_CLI('bbs_hold_cancel')
        self._telpw_pending[3] = time.time() + self.TELPW_WAIT_S
        if old is None:
            self._telpw_pending[1] = text
            self._arm_secret_line()
            return self._getTabStr_CLI('box_telpw_new')
        if new is None:
            self._telpw_pending[2] = text
            self._arm_secret_line()
            return self._getTabStr_CLI('box_mailpw_again')
        self._telpw_pending = None
        if text != new:
            return self._getTabStr_CLI('box_mailpw_mismatch')
        if not self._telpw_way_ok():                            # checked again before the write
            return self._getTabStr_CLI('box_telpw_not_here')
        from UserDB.rights_manager import set_own_telnet_password
        key = set_own_telnet_password(call, old, new, 'telnet_tls', ip=self._origin_ip(), user_db=self._user_db,
                                      notify=getattr(self._bbs, 'web_notify', None))
        if key == 'box_telpw_wrong':
            self._telpw_wrong += 1
        if not key:
            return self._getTabStr_CLI('box_telpw_set').format(call=call)
        if key.startswith('tn_'):
            from fnc.str_fnc import get_strTab
            return '\r # ' + get_strTab(key, self.cli_lang) + '\r'
        return self._getTabStr_CLI(key)

    def _atfix_answer(self, raw):
        """ the line after the J/N question, as with HOLD: J -> set, N / empty -> cancelled, too late -> cancelled,
            any other line cancels and runs as a command (None) """
        at, mids, nums, deadline = self._atfix_pending
        self._atfix_pending = None
        word = bytes(raw or b'').decode(self._encoding[0], 'ignore').strip().upper()
        if time.time() > deadline:
            return self._getTabStr_CLI('bbs_hold_cancel') if word in self.HOLD_YES else None
        if word in self.HOLD_YES:
            if not self.sysop_right():                                  # SYS may have ended meanwhile
                return self._getTabStr_CLI('bbs_hold_no_right')
            return self._atfix_do(at, mids, nums)
        if word in ('N', 'NO', 'NEIN', ''):
            return self._getTabStr_CLI('bbs_hold_cancel')
        return None

    def _atfix_do(self, at, mids, nums) -> str:
        try:
            changed = set(self._bbs.empty_at_apply(mids, at, by=bbs_user_login.base_call(self._to_call)))
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('bbs_atfix_apply', type(ex).__name__),
                          self._logTag + f"ATFIX: apply failed ({ex!r})")
            return self._getTabStr_CLI('bbs_atfix_error')
        self._atfix_map, self._atfix_seen = {}, ()          # the numbers are used up: ATFIX shows the rest
        done = [n for n, mid in zip(nums, mids) if mid in changed]
        skipped = [n for n, mid in zip(nums, mids) if mid not in changed]
        ret = self._getTabStr_CLI('bbs_atfix_done').format(at=at, nums=_nums_text(done)) if done else ''
        if skipped:
            ret += self._getTabStr_CLI('bbs_atfix_unchanged').format(_nums_text(skipped))
        return ret

    def _hold_cmd_list(self, words) -> str:
        if not self._hold_right(self.HOLD_RIGHT_VIEW):
            return self._getTabStr_CLI('bbs_hold_no_right')
        start = int(words[0]) if words and words[0].isdigit() and int(words[0]) > 0 else 1
        rows = self._hold_list_rows()
        if rows is None:
            return self._getTabStr_CLI('bbs_hold_error')
        if not rows:
            return self._getTabStr_CLI('bbs_hold_none')
        return '\r' + bbs_hold_cli.format_list(rows, self._hold_texts(), start=start)

    def _hold_bids(self, words):
        """ (numbers, bids) of the words over the number map (built if empty); (None, text) on an error """
        try:
            nums = bbs_hold_cli.parse_numbers(words)
        except ValueError:
            return None, self._getTabStr_CLI('bbs_hold_usage')
        if not self._hold_map and self._hold_list_rows() is None:
            return None, self._getTabStr_CLI('bbs_hold_error')
        unknown = [str(n) for n in nums if n not in self._hold_map]
        if unknown:
            return None, self._getTabStr_CLI('bbs_hold_bad_nr').format(', '.join(unknown))
        return nums, [self._hold_map[n] for n in nums]

    def _hold_cmd_read(self, words) -> str:
        if not self._hold_right(self.HOLD_RIGHT_VIEW):
            return self._getTabStr_CLI('bbs_hold_no_right')
        nums, bids = self._hold_bids(words[:1])
        if nums is None:
            return bids
        try:
            mail = self._hold_facade().view(bids[0])
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('bbs_hold_view', type(ex).__name__),
                          self._logTag + f"held mails: read failed ({ex!r})")
            return self._getTabStr_CLI('bbs_hold_error')
        if not mail:
            return self._getTabStr_CLI('bbs_hold_unchanged').format(nums[0])
        return '\r' + bbs_hold_cli.format_view(nums[0], mail, self._hold_texts(), self._encoding[0])

    def _hold_cmd_release(self, words) -> str:
        if not self._hold_right(self.HOLD_RIGHT_VIEW, self.HOLD_RIGHT_RELEASE):
            return self._getTabStr_CLI('bbs_hold_no_right')
        return self._hold_ask_or_do(bbs_hold.ACT_RELEASE, words, ask=lambda nums: len(nums) > bbs_hold.BULK_ASK)

    def _hold_cmd_discard(self, words) -> str:
        if not self._hold_right(self.HOLD_RIGHT_VIEW, self.HOLD_RIGHT_DISCARD):
            return self._getTabStr_CLI('bbs_hold_no_right')
        return self._hold_ask_or_do(bbs_hold.ACT_DISCARD, words, ask=lambda nums: True)

    def _hold_cmd_restore(self, words) -> str:
        if not self._hold_right(self.HOLD_RIGHT_VIEW, self.HOLD_RIGHT_DISCARD):
            return self._getTabStr_CLI('bbs_hold_no_right')
        return self._hold_ask_or_do(bbs_hold.ACT_RESTORE, words, ask=lambda nums: False)

    def _hold_ask_or_do(self, action, words, ask) -> str:
        nums, bids = self._hold_bids(words)
        if nums is None:
            return bids
        if ask(nums):
            self._hold_pending = (action, bids, nums, time.time() + self.HOLD_CONFIRM_S)
            key = 'bbs_hold_ask_discard' if action == bbs_hold.ACT_DISCARD else 'bbs_hold_ask_release'
            return self._getTabStr_CLI(key).format(count=len(nums), nums=', '.join(str(n) for n in nums))
        return self._hold_do(action, bids, nums)

    def _hold_answer(self, raw):
        """ the line after a J/N question: J -> do it, N or an empty line -> cancelled. Any other line cancels the
            question and runs as a command (None). After HOLD_CONFIRM_S a J only says 'cancelled'. """
        action, bids, nums, deadline = self._hold_pending
        self._hold_pending = None
        word = bytes(raw or b'').decode(self._encoding[0], 'ignore').strip().upper()
        if time.time() > deadline:
            # too late: a yes does nothing, it only says so
            return self._getTabStr_CLI('bbs_hold_cancel') if word in self.HOLD_YES else None
        if word in self.HOLD_YES:
            right = self.HOLD_RIGHT_DISCARD if action != bbs_hold.ACT_RELEASE else self.HOLD_RIGHT_RELEASE
            if not self._hold_right(self.HOLD_RIGHT_VIEW, right):          # SYS may have ended meanwhile
                return self._getTabStr_CLI('bbs_hold_no_right')
            return self._hold_do(action, bids, nums)
        if word in ('N', 'NO', 'NEIN', ''):
            return self._getTabStr_CLI('bbs_hold_cancel')
        return None

    def _hold_do(self, action, bids, nums) -> str:
        hold = self._hold_facade()
        try:
            changed = hold.apply(bids, action, bbs_user_login.base_call(self._to_call), bbs_hold.VIA_BOX)
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('bbs_hold_apply', type(ex).__name__),
                          self._logTag + f"held mails: {action} failed ({ex!r})")
            return self._getTabStr_CLI('bbs_hold_error')
        done = [str(n) for n, bid in zip(nums, bids) if bid in changed]
        skipped = [str(n) for n, bid in zip(nums, bids) if bid not in changed]
        key = {bbs_hold.ACT_RELEASE: 'bbs_hold_released', bbs_hold.ACT_DISCARD: 'bbs_hold_discarded',
               bbs_hold.ACT_RESTORE: 'bbs_hold_restored'}[action]
        ret = self._getTabStr_CLI(key).format(', '.join(done)) if done else ''
        if skipped:
            ret += self._getTabStr_CLI('bbs_hold_unchanged').format(', '.join(skipped))
        return ret

    def _cmd_box_mr(self):
        bbs = self._port_handler.get_bbs()
        if any((not hasattr(bbs, 'get_new_pn_count_by_call'),
                not hasattr(bbs, 'set_all_pn_msg_notNew_by_call'))):
            logger.error(self._logTag + "_cmd_box_mr: No BBS available")
            return "\r # Error: No Mail-Box available !\r\r"
        n = self._pn_count(bbs)
        bbs.set_all_pn_msg_notNew_by_call(self._pn_call())
        return self._getTabStr_CLI('box_cmd_mr_msg').format(n)

    def _cmd_box_r(self):
        bbs = self._port_handler.get_bbs()
        if not hasattr(bbs, 'get_pn_msg_by_id') or not hasattr(bbs, 'get_bl_msg_by_id') :
            logger.error(self._logTag + "_cmd_box_r: No BBS available")
            return "\r # Error: No Mail-Box available !\r\r"
        try:
            msg_id = int(self._parameter[0])
        except (ValueError, IndexError):
            return self._getTabStr_CLI('box_parameter_error')
        msg = bbs.get_pn_msg_by_id(msg_id=msg_id, call=self._pn_call())
        if msg:
            return self._fnc_box_r(msg)
        msg = bbs.get_bl_msg_by_id(msg_id=msg_id)
        if msg:
            return self._fnc_box_r(msg)
        return self._getTabStr_CLI('box_r_no_msg_found').format(msg_id)

    def _fnc_box_r(self, raw_msg: list):
        try:
            msg_tpl = raw_msg[0]
        except IndexError as e:
            logger.error(self._logTag + f"_fnc_box_r: raw_msg: {raw_msg}")
            logger.error(self._logTag + f"{e}")
            return self._getTabStr_CLI('box_msg_error')
        try:
            MSGID, \
            BID, \
            from_call, \
            from_bbs, \
            to_call, \
            to_bbs, \
            size, \
            subject, \
            header, \
            msg, \
            path, \
            msg_time, \
            rx_time, \
            new, \
            flag, \
                typ = msg_tpl
        except Exception as e:
            logger.error(self._logTag + f"_fnc_box_r: raw_msg: {raw_msg}")
            logger.error(self._logTag + f"{e}")
            return self._getTabStr_CLI('box_msg_error')
        stat = str(typ)
        if new:
            stat += '/N'
        ret = '\r'
        ret += f"{str(self._getTabStr_CLI('from')).ljust(13)}: {display_addr(from_call)}@{display_addr(from_bbs)}\r"
        ret += f"{str(self._getTabStr_CLI('to')).ljust(13)}: {display_addr(to_call)}@{display_addr(to_bbs)}\r"
        ret += f"{'Typ/Status'.ljust(13)}: {stat}\r"
        ret += f"{str(self._getTabStr_CLI('date_time')).ljust(13)}: {msg_time}\r"
        ret += f"RX {str(self._getTabStr_CLI('date_time')).ljust(10)}: {rx_time[2:]}\r"
        ret += f"{'BID'.ljust(13)}: {display_addr(BID)}\r"
        ret += f"{str(self._getTabStr_CLI('message') + ' #').ljust(13)}: {MSGID}\r"
        ret += zeilenumbruch(f"{str(self._getTabStr_CLI('titel')).ljust(13)}: {display_text(subject)}\r\r")
        # U5 (a): a mail stored before F1 has its text in the header column (display only)
        ret += body_text(display_body(header, msg, subject), self._encoding[0], self._encoding[1])
        ret += self._getTabStr_CLI('box_msg_foter').format(
            MSGID, display_addr(to_call), display_addr(from_call), display_addr(BID)
        )
        if all((new, typ == 'P')):
            bbs = self._port_handler.get_bbs()
            if not hasattr(bbs, 'set_in_msg_notNew'):
                logger.error(self._logTag + "_fnc_box_r: No BBS available")
                return ret
            bbs.set_in_msg_notNew(bid=BID)
        return ret

    def _cmd_box_sp(self):
        self._decode_param()
        if not self._parameter:
            return self._getTabStr_CLI('box_error_no_address')

        # if not hasattr(bbs, 'del_pn_in_by_IDs'):
        if not self._bbs:
            logger.error(self._logTag + "_cmd_box_sp: No BBS available")
            return "\r # Error: No Mail-Box available !\r\r"
        if not self._user_db:
            logger.error(self._logTag + "_cmd_box_sp: User-DB available")
            return "\r # Error: No User-DB available !\r\r"
        # 'SP CALL @ BBS' arrives as several parameters: join them (B7). Check and routing: bbs.check_address,
        # the same way the BBS web sends (webmail N1)
        call, bbs_addr = split_address(''.join(self._parameter))
        res = self._bbs.check_address('P', call, bbs_addr)
        if not res['ok']:
            if self._call_unproven():
                return self._guest_send_refused('P')
            return self._send_addr_error(res)
        refused = self._guest_send_refused('P', res)
        if refused:
            return refused
        self._input   = b''
        self._out_msg = GET_MSG_STRUC()
        self._out_msg.update(dict(
            message_type=   'P',
            sender=         str(self._to_call),
            sender_bbs=     str(self._bbs_address),
            receiver=       str(res['receiver']),
            recipient_bbs=  str(res['recipient_bbs']),
            guest_unverified=self._call_unproven(),
        ))
        self.change_cli_state(8)
        return self._getTabStr_CLI(res['text_key']).format(*res['args'])

    def _send_addr_error(self, res: dict) -> str:
        """ the prompt's old wording for a refused address """
        key, args = res['text_key'], res['args']
        if key == 'bbs_err_invalid_call':
            return f"\r # Error: Invalid Call > {args[0]} !\r\r"
        if key == 'bbs_err_invalid_bbs_call':
            return f"\r # Error: Invalid BBS-Call > {args[0]} !\r\r"
        if key == 'box_error_invalid_dist':
            self._out_msg = GET_MSG_STRUC()
            return self._getTabStr_CLI(key).format(*args)
        return '\r # ' + self._getTabStr_CLI(key).format(*args) + ' !\r\r'

    def _cmd_box_sb(self):
        self._decode_param()
        if not self._parameter:
            return self._getTabStr_CLI('box_error_no_address')

        # if not hasattr(bbs, 'del_pn_in_by_IDs'):
        if not self._bbs:
            logger.error(self._logTag + "_cmd_box_sb: No BBS available")
            return "\r # Error: No Mail-Box available !\r\r"

        refused = self._guest_send_refused('B')
        if refused:
            return refused
        # 'SB TOPIC @ DIST' arrives as several parameters: join them (B7); check: bbs.check_address (webmail N1)
        call, bbs_addr = split_address(''.join(self._parameter))
        res = self._bbs.check_address('B', call, bbs_addr)
        if not res['ok']:
            return self._send_addr_error(res)
        self._input   = b''
        self._out_msg = GET_MSG_STRUC()
        self._out_msg.update(dict(
            message_type=   'B',
            sender=         str(self._to_call),
            sender_bbs=     str(self._bbs_address),
            receiver=       str(res['receiver']),
            recipient_bbs=  str(res['recipient_bbs']),
        ))
        self.change_cli_state(8)
        return self._getTabStr_CLI(res['text_key']).format(*res['args'])

    def _cmd_box_sr(self):
        bbs = self._port_handler.get_bbs()
        if not hasattr(bbs, 'get_pn_msg_by_id') or not hasattr(bbs, 'get_bl_msg_by_id'):
            logger.error(self._logTag + "_cmd_box_r: No BBS available")
            return "\r # Error: No Mail-Box available !\r\r"
        refused = self._guest_send_refused('R')
        if refused:
            return refused
        try:
            msg_id = int(self._parameter[0])
        except (ValueError, IndexError):
            return self._getTabStr_CLI('box_parameter_error')
        # F6: reply to own PN as well as to bulletins (was: PN only displayed)
        msg = bbs.get_pn_msg_by_id(msg_id=msg_id, call=self._pn_call())
        if not msg:
            msg = bbs.get_bl_msg_by_id(msg_id=msg_id)
        if not msg:
            return self._getTabStr_CLI('box_r_no_msg_found').format(msg_id)
        ####################
        #
        try:
            msg_tpl = msg[0]
        except IndexError as e:
            logger.error(self._logTag + f"_fnc_box_r: raw_msg: {msg}")
            logger.error(self._logTag + f"{e}")
            return self._getTabStr_CLI('box_msg_error')
        try:
            MSGID, \
            BID, \
            from_call, \
            from_bbs, \
            to_call, \
            to_bbs, \
            size, \
            subject, \
            header, \
            msg, \
            path, \
            msg_time, \
            rx_time, \
            new, \
            flag, \
                typ = msg_tpl
        except Exception as e:
            logger.error(self._logTag + f"_fnc_box_r: raw_msg: {msg}")
            logger.error(self._logTag + f"{e}")
            return self._getTabStr_CLI('box_msg_error')
        ##############
        self._input   = b''
        self._out_msg = GET_MSG_STRUC()
        self._out_msg.update(dict(
            message_type='P',
            sender=str(self._to_call),
            sender_bbs=str(self._bbs_address),
            receiver=str(from_call),
            recipient_bbs=str(from_bbs),
            subject=reply_subject(subject)
        ))
        self.change_cli_state(8)
        self._send_msg_state = 1
        ret_msg = self._getTabStr_CLI('box_cmd_sr_enter_msg').format(
            f"{display_addr(from_call)}@{display_addr(from_bbs)}") + self._getTabStr_CLI('box_cmd_sp_enter_msg')
        return ret_msg

    ###########################################################
    # ALTER: own BBS login password, OpenBCM compatible (PLAN_BBS_LOGIN S4)
    #   A                       show the setting
    #   A PW <string>           set the password, a second A PW appends (max. 39 characters)
    #   A PW OFF / A PW         delete the password, login without password
    #   A LO BAYCOM|MD5|OFF     login procedure (LO = LOGINPWTYPE)
    def _alter_entry(self):
        try:
            return self._user_db.get_entry(bbs_user_login.base_call(self._to_call), add_new=True)
        except Exception:
            return None

    def _alter_show(self, ent) -> str:
        pw_set = self._getTabStr_CLI('bbs_alter_pw_set') if getattr(ent, 'bbs_pw', '') \
            else self._getTabStr_CLI('bbs_alter_pw_none')
        pw_type = lp.norm_pw_type(getattr(ent, 'bbs_pw_type', lp.PW_TYPE_OFF))
        return f"\r # PW: {pw_set}\r # LOGINPWTYPE: {pw_type}\r"

    def _webcode_channel(self) -> str:
        """ Way of the confirmation for the web audit: 'telnet', 'l4', 'local' or 'port <id>'. """
        kind = self._origin_kind()
        if kind == 'TELNET':
            return 'telnet'
        if self._is_local_link(self._connection):
            return 'local'
        if getattr(self._connection, 'circuit', None) is not None:
            return 'l4'
        return f"port {getattr(self._connection, 'port_id', '?')}"

    def _cmd_box_webcode(self):
        """ WEBCODE <code>: confirm a BBS-Web registration (DEV-Web, web/register.py). Only the source
            call of the connection counts, never a typed call. The confirmation stands for 'the owner of
            this call answered on the air': over Telnet (call not proven unless logged in there with the
            telnet password of this call) it is refused, else a Telnet guest could take a web account. """
        params = [par.decode(self._encoding[0], 'ignore').strip() for par in self._parameter if par]
        code = ' '.join(params)
        lang = {0: 'de', 1: 'en', 2: 'nl'}.get(self.cli_lang, 'en')
        kind = self._origin_kind()
        if code and (not kind or (kind == 'TELNET' and not self._telnet_call_proven())):
            logger.info(self._logTag + f"WEBCODE of {self._to_call} refused: no proven call on this way")
            return self._getTabStr_CLI('bbs_webcode_way')
        try:
            from web.register import confirm_code
        except ImportError:
            return self._getTabStr_CLI('bbs_webcode_off')
        pw_type, _pw = bbs_user_login.user_pw_cfg(self._user_db, self._to_call)
        try:
            ok, text = confirm_code(bbs_user_login.base_call(self._to_call), code,
                                    login_required=pw_type != lp.PW_TYPE_OFF,
                                    logged_in=self._user_login_passed,
                                    channel=self._webcode_channel(), lang=lang)
        except Exception as ex:
            logger.error(self._logTag + f"WEBCODE: {ex!r}")
            return self._getTabStr_CLI('bbs_webcode_off')
        # never log the code
        logger.info(self._logTag + f"WEBCODE of {self._to_call}: {'confirmed' if ok else 'not confirmed'}")
        return f"\r # {text}\r"

    def _cmd_box_alter(self):
        ent = self._alter_entry()
        if not ent:
            return "\r # USER-DB Error !\r"
        params = [par.decode(self._encoding[0], 'ignore').strip() for par in self._parameter if par]
        if not params:
            return self._alter_show(ent)
        sub = params[0].upper()
        is_pw = 'PASSWORD'.startswith(sub) and len(sub) >= 2 or sub == 'PW'
        is_lo = 'LOGINPWTYPE'.startswith(sub) and len(sub) >= 2
        if not (is_pw or is_lo):
            return self._getTabStr_CLI('box_parameter_error')
        if not self._alter_allowed(ent):
            logger.info(self._logTag + f"BBS login password of {self._to_call}: change refused "
                                       f"(no BBS login and no proven call on this way)")
            return self._getTabStr_CLI('bbs_alter_pw_locked')
        if is_pw:
            return self._alter_pw(ent, params[1:])
        return self._alter_lo(ent, params[1:])

    def _alter_allowed(self, ent) -> bool:
        """ Security review P19 MUSS-1: a stored password (also while the login is still OFF) or a login
            type is only changed (set, append, delete, A LO) after the BBS login of this connection or
            with the proven Telnet call. Else a faked call (radio, Telnet guest) could append to a password
            that is set but not yet switched on, switch it on and lock out the owner, or delete it.
            Nothing stored yet: _alter_pw refuses the first password itself (L18). """
        if self._user_login_passed or self._first_pw_allowed():
            return True
        stored = bool(getattr(ent, 'bbs_pw', ''))
        pw_type = lp.norm_pw_type(getattr(ent, 'bbs_pw_type', ''))
        return not stored and pw_type == lp.PW_TYPE_OFF

    def _first_pw_allowed(self) -> bool:
        """ Rights review L18: the FIRST BBS password (none stored yet) is only set where the call is
            proven: the user came in over Telnet with his own telnet password (also when he then went
            NODE -> BBS over the local link). Otherwise the sysop sets it in the UserDB editor. Over
            radio (or Telnet by call only / guest) a faked call could set it first and lock out the
            owner. Changing a stored password needs the BBS login before (login gate). """
        return self._telnet_call_proven()

    def _telnet_call_proven(self) -> bool:
        """ The user came in over Telnet (also behind NODE -> BBS) and logged in there with the telnet
            password of this very call. Review R19d NIT 1: the login mode of THAT login counts, not the
            mode of the UserDB entry today. The Telnet port may note it on the connection
            (telnet_login_mode); without it the answer is frozen at the first question in this session,
            so a later switch of the entry to 'password' proves nothing here. """
        proven = getattr(self, '_tn_proven', None)
        if proven is None:
            proven = self._tn_proven = self._telnet_call_proven_now()
        return proven

    def _telnet_call_proven_now(self) -> bool:
        origin = self._origin_conn()
        if origin is None or self._origin_kind() != 'TELNET':
            return False
        if bbs_user_login.base_call(getattr(origin, 'to_call_str', '')) != bbs_user_login.base_call(self._to_call):
            return False
        from ax25.ax25_ports.telnet import telnet_auth
        login_mode = getattr(origin, 'telnet_login_mode', None)
        if isinstance(login_mode, str) and login_mode:
            if telnet_auth.normalize_access(login_mode) != telnet_auth.TN_ACCESS_PASSWORD:
                return False
        try:
            ent = self._user_db.get_entry(bbs_user_login.base_call(self._to_call), add_new=False)
        except Exception:
            return False
        return bool(ent is not None
                    and not getattr(ent, 'blocked', False)
                    and telnet_auth.access_configured(ent)
                    and telnet_auth.normalize_access(ent.telnet_access) == telnet_auth.TN_ACCESS_PASSWORD
                    and getattr(ent, 'telnet_pw_hash', None))

    def _alter_pw(self, ent, args) -> str:
        if args == ['?']:
            return self._alterpw_ask(ent)
        if not args or (len(args) == 1 and args[0].upper() == 'OFF'):
            ent.bbs_pw, ent.bbs_pw_type = '', lp.PW_TYPE_OFF
            logger.info(self._logTag + f"BBS login password of {self._to_call} deleted by the user")
            return self._getTabStr_CLI('bbs_alter_pw_deleted')
        if not getattr(ent, 'bbs_pw', '') and not self._first_pw_allowed():
            logger.info(self._logTag + f"BBS login password of {self._to_call}: first set refused "
                                       f"(no proven call on this way)")
            return self._getTabStr_CLI('bbs_alter_pw_first_way')
        # OpenBCM: 'A PW' APPENDS (a long password over several lines); a new one needs 'A PW OFF' first
        new_pw = str(getattr(ent, 'bbs_pw', '') or '') + ' '.join(args)
        if len(new_pw) > lp.USER_PW_MAX:
            return self._getTabStr_CLI('bbs_alter_pw_too_long').format(lp.USER_PW_MAX)
        ent.bbs_pw = new_pw
        # Never log the password. Over radio it was readable for everyone: say so.
        logger.info(self._logTag + f"BBS login password of {self._to_call} set by the user")
        ret = self._alter_pw_stored(ent, new_pw)
        if not self._alterpw_tip_shown:         # KOORDINATION>BBS-496: once, the hidden way
            self._alterpw_tip_shown = True
            ret += self._getTabStr_CLI('bbs_alter_pw_tip')
        return ret

    def _alter_pw_stored(self, ent, new_pw: str) -> str:
        ret = self._getTabStr_CLI('bbs_alter_pw_stored').format(len(new_pw))
        if lp.norm_pw_type(getattr(ent, 'bbs_pw_type', '')) == lp.PW_TYPE_OFF:
            ret += self._getTabStr_CLI('bbs_alter_lo_hint')
        if self._origin_kind() != 'TELNET':
            ret += self._getTabStr_CLI('bbs_alter_pw_radio')
        return ret

    def _alterpw_ask(self, ent) -> str:
        """ 'A PW ?' (SECURITY-753, KOORDINATION>BBS-496): the new password twice, each line '***' in the QSO
            (core/qso_secret); it REPLACES the old one (A PW <text> appends). The same gates as A PW <text>. """
        if not getattr(ent, 'bbs_pw', '') and not self._first_pw_allowed():
            logger.info(self._logTag + f"BBS login password of {self._to_call}: first set refused "
                                       f"(no proven call on this way)")
            return self._getTabStr_CLI('bbs_alter_pw_first_way')
        self._alterpw_pending = (None, time.time() + self.MAILPW_WAIT_S)
        self._arm_secret_line(lines=2)          # both answers may come typed ahead in one frame
        return self._getTabStr_CLI('bbs_alter_pw_ask').format(lp.USER_PW_MAX)

    def _alterpw_answer(self, raw) -> str:
        first, deadline = self._alterpw_pending
        text = ' '.join(bytes(raw or b'').decode(self._encoding[0], 'ignore').replace('\r', ' ')
                        .replace('\n', ' ').split())
        if time.time() > deadline or not text:
            self._alterpw_pending = None
            return self._getTabStr_CLI('bbs_hold_cancel')
        if first is None:
            self._alterpw_pending = (text, deadline)
            self._arm_secret_line()
            return self._getTabStr_CLI('box_mailpw_again')
        self._alterpw_pending = None
        if text != first:
            return self._getTabStr_CLI('box_mailpw_mismatch')
        if len(text) > lp.USER_PW_MAX:
            return self._getTabStr_CLI('bbs_alter_pw_too_long').format(lp.USER_PW_MAX)
        if text.upper() == 'OFF':
            return self._getTabStr_CLI('box_parameter_error')       # as A PW: 'OFF' is no password
        ent = self._alter_entry()
        if not ent or not self._alter_allowed(ent):     # the gates again: the login may have changed meanwhile
            return self._getTabStr_CLI('bbs_alter_pw_locked')
        if not getattr(ent, 'bbs_pw', '') and not self._first_pw_allowed():
            return self._getTabStr_CLI('bbs_alter_pw_first_way')
        ent.bbs_pw = text
        logger.info(self._logTag + f"BBS login password of {self._to_call} replaced by the user (hidden dialog)")
        return self._alter_pw_stored(ent, text)

    def _alter_lo(self, ent, args) -> str:
        if not args:
            return self._getTabStr_CLI('bbs_alter_lo_choose')        # review P19 SOLL-1: suggest MD5
        if len(args) != 1 or args[0].upper() not in lp.PW_TYPES:
            return self._getTabStr_CLI('box_parameter_error')
        pw_type = args[0].upper()
        if pw_type != lp.PW_TYPE_OFF:
            if not getattr(ent, 'bbs_pw', ''):
                return self._getTabStr_CLI('bbs_alter_pw_first')
            if pw_type == lp.PW_TYPE_BAYCOM and len(ent.bbs_pw.replace(' ', '')) < lp.BAYCOM_POSITIONS:
                return self._getTabStr_CLI('bbs_alter_pw_short')
        ent.bbs_pw_type = pw_type
        logger.info(self._logTag + f"BBS login type of {self._to_call} set to {pw_type} by the user")
        if pw_type == lp.PW_TYPE_BAYCOM:
            return self._alter_show(ent) + self._getTabStr_CLI('bbs_alter_baycom_weak')
        return self._alter_show(ent)

    def _fwdinfo_status(self, partner: str = '') -> str:
        """ Read only, from the published snapshot of the BBS (no DB, agreement R10/R11) """
        get_snap = getattr(self._bbs, 'get_status_snapshot', None)
        try:
            snap = get_snap() if get_snap else None
        except Exception as ex:
            logger.error(self._logTag + f"FWDINFO STATUS: {ex!r}")
            snap = None
        return '\r' + format_status_cli(snap, sysop=bool(self.is_sysop_auth), partner=partner) + '\r'

    REACH_WAYS = {'': '', 'AXIP': 'a', 'RADIO': 'r', 'NODE': 'n'}

    def _fwdinfo_reach(self, call: str, way: str = '') -> str:
        """ PRIO 158: 'FWDINFO <call> REACH [AXIP|RADIO|NODE]' - the reachability profile of a forward partner and
            the call window suggestion, sysop only (agreed with DEV-Web, WEB>BBS-18); read only """
        if not self.is_sysop_auth:
            return '\r # REACH: sysop only\r\r'
        if way not in self.REACH_WAYS:
            return '\r # REACH: way is AXIP, RADIO or NODE\r\r'
        try:
            prof = self._bbs.reach_profile(call, self.REACH_WAYS[way])
        except Exception as ex:
            logger.error(self._logTag + f"FWDINFO REACH: {ex!r}")
            return '\r # REACH: not available\r\r'
        from bbs.bbs_fwd_reach import format_cli
        return '\r' + '\r'.join(format_cli(prof)) + '\r\r'

    def _cmd_box_fwdinfo(self):
        if not self._bbs:
            logger.error(self._logTag + "_cmd_box_fwdinfo: No BBS available")
            return "\r # Error: No Mail-Box available !\r\r"

        # PRIO 58b: 'FWDINFO STATUS [ALL|<call>]' (agreement DEV-CLI); FWDINFO alone stays as it was
        self._decode_param(defaults=['', ''])
        params = [str(p).upper() for p in (self._parameter or []) if p]
        if params and 'STATUS'.startswith(params[0]) and len(params[0]) >= 2:
            return self._fwdinfo_status(params[1] if len(params) > 1 and params[1] != 'ALL' else '')
        if len(params) >= 2 and 'REACH'.startswith(params[1]) and len(params[1]) >= 2:
            return self._fwdinfo_reach(params[0], params[2] if len(params) > 2 else '')

        bbs_Qvars: dict = self._bbs.get_bbsQ_vars()
        sorted_k = sorted(bbs_Qvars)
        ret = '\r'
        ret += " BBS                        Locator  Dist(km) QTH\r"
        ret += "====== ==================== ======== ======== ========================\r"
        for bbs_call in sorted_k:
            dist = self._user_db.get_PRmail(bbs_call).replace(bbs_call, '')
            loc  = self._user_db.get_locator(bbs_call)
            distance = self._user_db.get_distance(bbs_call)
            qth = self._user_db.get_qth(bbs_call).replace(' ', '')
            ret += (f"{str(bbs_call).ljust(6)} "
                    f"{str(dist).ljust(20)} "
                    f"{str(loc).ljust(8)} "
                    f"{str(distance).ljust(8)} "
                    f"{str(qth).ljust(33)}\r"
                    )

        ret += '\r'
        ret += " BBS   Mail-RX Mail-TX Mail-RX(kB) Mail-TX(kB) DATA-RX(kB) DATA-TX(kB)\r"
        ret += "====== ======= ======= =========== =========== =========== ===========\r"

        for bbs_call in sorted_k:
            bbs_var = bbs_Qvars.get(bbs_call, {})
            # Statistics
            statistics = bbs_var.get('bbs_fwd_statistic', {})
            mail_rx_sum = statistics.get('mail_pn_rx', 0) + statistics.get('mail_bl_rx', 0)
            mail_tx_sum = statistics.get('mail_pn_tx', 0) + statistics.get('mail_bl_tx', 0)
            mail_rx = (statistics.get('mail_bytes_rx', -1)
                if statistics.get('mail_bytes_rx', -1) < 1
                else round((statistics.get('mail_bytes_rx', -1) / 1024), 1))

            mail_tx = (statistics.get('mail_bytes_tx', -1)
                       if statistics.get('mail_bytes_tx', -1) < 1
                       else round((statistics.get('mail_bytes_tx', -1) / 1024), 1))

            data_rx = (statistics.get('bytes_rx', -1)
                       if statistics.get('bytes_rx', -1) < 1
                       else round((statistics.get('bytes_rx', -1) / 1024), 1))

            data_tx = (statistics.get('bytes_tx', -1)
                       if statistics.get('bytes_tx', -1) < 1
                       else round((statistics.get('bytes_tx', -1) / 1024), 1))
            ret += (f"{str(bbs_call).ljust(6)} "
                    f"{str(mail_rx_sum).ljust(7)} "
                    f"{str(mail_tx_sum).ljust(7)} "
                    f"{str(mail_rx).ljust(11)} "
                    f"{str(mail_tx).ljust(11)} "
                    f"{str(data_rx).ljust(11)} "
                    f"{str(data_tx).ljust(11)}\r"
                    )

        return ret
    ########################################################################

    def get_ts_prompt(self):
        return f"\r({datetime.now().strftime('%H:%M:%S')}) {self._my_call_str}>\r"

    ########################################################################
    # Way out to another own station (N18/7, KOORDINATION>BBS-10)
    # quit (2), writing a mail (8), registration (9): no way out in the middle of it
    _NO_EXIT_STATES = (2, 8, 9)

    def _local_exit_refused(self) -> str:
        """ Extra lock on top of DEV-CLI's alias check: in the BOX the way out exists only as a
            sysop alias 'C <station>'. '' = allowed, else a short answer (weak links, PacLen 80). """
        if self.state_index in self._NO_EXIT_STATES:
            return ' # Not possible now\r'
        if getattr(self._connection, 'bbs_connection', None):
            return ' # Not possible now\r'
        bbs = self._port_handler.get_bbs()
        try:
            fwd_partners = bbs.get_pms_cfg().get('fwd_bbs_cfg', {}).keys()
        except Exception:
            fwd_partners = ()
        if self._to_call in fwd_partners:
            return ' # Not for BBS\r'
        if getattr(self.stat_identifier, 'typ', '') in ('BBS', 'NODE'):
            return ' # Not for BBS/NODE\r'
        return ''

    def _connect_local(self):
        refused = self._local_exit_refused()
        if refused:
            logger.info(self._logTag + f"local exit refused for {self._to_call}: {refused.strip()}")
            return '\r' + refused
        pn_count = self._new_pn_count()
        ret = super()._connect_local()
        if ret == '':
            self._pn_count_at_exit = pn_count
        return ret

    def _new_pn_count(self) -> int:
        bbs = self._port_handler.get_bbs()
        try:
            return int(self._pn_count(bbs) or 0)
        except Exception:
            return 0

    def send_prompt(self):
        """ Back from a local station ('*** Reconnected to'): note PN that came in meanwhile """
        if self._pn_count_at_exit is not None:
            new_count = self._new_pn_count()
            if new_count > self._pn_count_at_exit:
                self.send_output(self._getTabStr_CLI('box_new_mail_ctext').format(new_count), env_vars=False)
            self._pn_count_at_exit = None
        super().send_prompt()

    ########################################################################
    # Overrides
    #def _get_own_identy_str(self):
    #    return None

    ###########################################################
    # 58e FWDNEG, side B (doc/protokolle/bbs_fwdneg.md): own MD5 access, no BBS commands, no login gate
    def _fwdneg_accept_on(self) -> bool:
        """ the switch 'Aushandlung annehmen' (fwdneg_accept, off by default) """
        try:
            return bool(self._bbs.get_pms_cfg().get('fwdneg_accept', False))
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('bbs_fwdneg_accept', type(ex).__name__),
                          self._logTag + f"FWDNEG: switch not readable ({type(ex).__name__}), taken as off")
            return False

    def _fwdneg_at_login(self) -> bool:
        """ R44 (KOORDINATION>BBS-66): the answer to the BBS login challenge is exactly 'FWDNEG <digits>' and
            'Aushandlung annehmen' is on: the negotiation takes the connection, no login try, no fail count.
            It is no login either: no login_ok, the login stays closed, after it B disconnects (SECURITY>BBS-33
            d, g). Switch off or any other line ('FWDNEG 1 x', 'FWDNEGX'): a normal login answer. An error on
            this path refuses and disconnects, never 'on to the login' (e). True: the input is taken. """
        # TESTWACHE>BBS-9 FL1: the line, not the frame - over node chains and Telnet it comes in pieces or with
        # further lines in one frame. The login buffers the piece without line end; look at buffer + input.
        held = str(getattr(self._user_login, '_buffer', '') or '').encode('latin-1', 'replace')
        data = to_cr(held + bytes(self._raw_input or b''))
        if b'\r' not in data:
            return False                        # no line end yet: the login keeps buffering it
        line, rest = data.split(b'\r', 1)
        if not _FWDNEG_LINE_RE.fullmatch(line):
            return False                        # any other line: a login answer
        if not self._fwdneg_accept_on():
            return False
        self._user_login = None
        try:
            self._raw_input = line + b'\r'
            started = self._fwdneg_start()
            if started and rest:
                self._raw_input = rest          # further NEG lines of the same frame
                self._s_fwdneg()
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('bbs_fwdneg_login', type(ex).__name__),
                          self._logTag + f"FWDNEG at the login of {self._to_call_str} failed ({type(ex).__name__})")
            started = False
        if not started:
            if self._fwdneg is not None:
                self._fwdneg.close()
            self._fwdneg = None
            self._user_login_quit(self._getTabStr_CLI('bbs_login_error'))
        return True

    def _fwdneg_start(self) -> bool:
        """ 'FWDNEG <n>' as the first line of an incoming connection: the negotiation takes the connection """
        raw = bytes(self._raw_input or b'')
        if self._fwdneg is not None or not raw[:7].upper() == b'FWDNEG ' or self._is_outgoing():
            return False
        bbs = self._port_handler.get_bbs()
        env_fnc = getattr(bbs, 'fwdneg_env', None)
        if not callable(env_fnc) or getattr(self._connection, 'bbs_connection', None):
            return False
        line = raw.split(b'\r')[0].split(b'\n')[0].decode('ASCII', 'replace')
        via_digi = bool(getattr(self._connection, 'via_calls', None))
        env = env_fnc(via_digi=via_digi)
        try:
            # rate per IP only for Telnet, the user's own TCP connection (SECURITY>BBS-35 SOLL 1): behind one AXIP
            # address there are often many stations (a node), 3 a day would lock all partners behind it
            env['ip'] = str(self._origin_ip() or '') if self._origin_kind() == 'TELNET' else ''
        except Exception as ex:
            log_throttled(logger, logging.WARNING, ('bbs_fwdneg_ip', type(ex).__name__),
                          self._logTag + f"FWDNEG: caller IP not known ({type(ex).__name__}), rate per call only")
            env['ip'] = ''
        self._fwdneg = bbs_fwdneg.NegB(self._to_call.split('-')[0], env)
        self._fwdneg.watch_l2(self._connection)                     # R75: the step time from the L2 ack on
        self._fwdneg_bbs('fwdneg_begin', self._fwdneg, 'B')        # PRIO 127 a F2: status of the run
        # TESTBBS>BBS-65 N1: no paging in the negotiation. BoxCLI.send_output pages in every state when the UserDB
        # entry has a side stop, and the pager puts the state back to 1: every line after the first went to _s1.
        self.can_sidestop = False
        self.change_cli_state(self._FWDNEG_STATE)
        self._fwdneg_send(self._fwdneg.start(line))
        return True

    def _s_fwdneg(self):
        neg = self._fwdneg
        if neg is None or neg.done:
            return ''
        self._fwdneg_buf += bytes(self._raw_input or b'')
        if len(self._fwdneg_buf) > 4 * bbs_fwdneg.LINE_MAX * bbs_fwdneg.BLOCK_MAX:
            self._fwdneg_buf = b''
            self._fwdneg_send(neg.feed('\x00', time.time()))      # far too much without line end: proto
            return ''
        data = to_cr(self._fwdneg_buf)
        *lines, self._fwdneg_buf = data.split(b'\r')
        out = []
        for line in lines:
            if not line or neg.done:
                continue
            try:
                text = line.decode('ASCII')
            except UnicodeDecodeError:
                text = '\x00'                  # not ASCII: a broken line (proto)
            out += neg.feed(text, time.time())
        self._fwdneg_send(out)
        return ''

    def _fwdneg_send(self, lines: list):
        neg = self._fwdneg
        if lines:
            self.send_output('\r'.join(lines) + '\r', env_vars=False)
        for text in neg.log_lines:
            BBS_LOG.info(self._logTag + f'FWDNEG {neg.peer}: {text}')
        neg.log_lines.clear()
        if not neg.done:
            return
        if neg.reason == bbs_fwdneg.R_AUTH:
            # a failed access counts for the BBS login brake of this call (and IP), no way around it (SECURITY>BBS-33 b)
            self._report_login('login_fail', 'FWDNEG', via='fwdneg')
        if neg.draft is not None:
            bbs = self._port_handler.get_bbs()
            take = getattr(bbs, 'fwdneg_draft', None)
            if callable(take):
                take(neg.draft)
        self._fwdneg_bbs('fwdneg_end', neg, 'B')                    # F2/F3: the result (one per run)
        self.change_cli_state(5)                # no more input
        self._crone_state_index = 100           # Quit State

    def _fwdneg_bbs(self, name: str, *args, **kwargs):
        """ PRIO 127 a: begin / end of a negotiation to the BBS (status, result); a BBS without them is skipped """
        fnc = getattr(self._port_handler.get_bbs(), name, None)
        if callable(fnc):
            fnc(*args, **kwargs)

    def cli_conn_cleanup(self):
        super().cli_conn_cleanup()
        if self._fwdneg is not None:
            if not self._fwdneg.done:
                self._fwdneg_bbs('fwdneg_end', self._fwdneg, 'B', lost=True)
            self._fwdneg.close()

    def cli_cron(self):
        super().cli_cron()
        neg = self._fwdneg
        if neg is not None and not neg.done:
            now = time.time()
            neg.l2_check(self._connection, now)
            self._fwdneg_send(neg.tick(now))

    def _baycom_auto_login(self):
        return False
