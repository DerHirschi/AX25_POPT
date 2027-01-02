import logging
import threading
import time
from cfg.station_text_cfg import ansi_text_key, ansi_texts
from fnc.ansi_notation import ansi_notation_to_esc
from fnc.ansi_strip import ANSI_SESSION_KEY
from fnc.conn_charset import is_manual
from fnc.charset_detect import CharsetDetect, decide, sid_may_set, SRC_SID, norm as charset_norm, \
    may_change as charset_may_change
from core.ui_port.actor import running
from cli.cli_send import send_cli, FRESH_LINE
from cli.cli_commands.cli_cmd_tnn import TALK_MAX
from collections import deque
from datetime import datetime

from UserDB import rights_manager
from UserDB.rights_manager import PRPRightsManager, fixed_rights_level
from cfg.popt_config import POPT_CFG
from classes.CLbuffers import ByteArrayBuffer
from cli.cli_commands.cli_cmd_aprsChat import CliCmdAprsChat
from cli.cli_commands.cli_cmd_aprsBln import CliCmdAprsBln
from cli.cli_commands.cli_cmd_map import CliCmdMap
from cli.cli_commands.cli_cmd_conv import CliCmdConv
from cli.cli_commands.cli_cmd_cliCfg import CliCmdCliCFG
from cli.cli_commands.cli_cmd_help import CliCmdHelp
from cli.cli_commands.cli_cmd_monitor import CliCmdMonitor
from cli.cli_commands.cli_cmd_path import CliCmdPath
from cli.cli_commands.cli_cmd_security import CliCmdSecurity
from cli.cli_commands.cli_cmd_game import CliCmdGame
from cli.cli_commands.cli_cmd_share import CliCmdShare
from cli.cli_commands.cli_cmd_comp import CliCmdComp
from cli.cli_commands.cli_cmd_ft import CliCmdFt
from cli.cli_commands.cli_cmd_diag import CliCmdDiag
from cli.cli_commands.cli_cmd_sched import CliCmdSched
from cli.cli_commands.cli_cmd_beacon import CliCmdBeacon
from cli.cli_commands.cli_cmd_gpio import CliCmdGpio
from cli.cli_commands.cli_cmd_dxmode import CliCmdDxPipe
from cli.cli_commands.cli_cmd_rule import CliCmdRule
from cli.cli_main.BaycomLogin import BaycomLogin
from cli.cli_main import login_pw as lp
from cli.cli_main.login_pw import is_login_ok
from cli.cli_main.login_profile import login_values
from cli.StringVARS import replace_StringVARS
from cli.cliStationIdent import get_station_id_obj
from cfg.constant import STATION_ID_ENCODING_REV, VER, CFG_data_path, CFG_usertxt_path, CLI_TYP_SYSOP, CLI_TYP_BOX, \
    CLI_TYP_NODE, COMP_OFFER_SW_IDS
from core.link_probe_proto import LINK_REQ_SW_IDS
from cli.cli_commands.cli_cmd_infos import CliCmdInfos
from cli.cli_commands.cli_cmd_myHeard import CliCmdMyHeard
from cli.cli_commands.cli_cmd_statistics import CliCmdStatistics
from cli.cli_commands.cli_cmd_status import CliCmdStatus
from cli.cli_commands.cli_cmd_userDB import CliCmdUserDB
from cli.cli_const import CLI_DEF_CMD_BASIC, CLI_RIGHT_ROUTING_SYSOP, CLI_MAX_FRAME_LINES, CLI_MAX_LINE_LEN, \
    CLI_RIGHT_MESH_CONSOLE, CLI_SYSOP_ONLY_CMDS, STAB_CMD, CLI_RIGHT_SECURITY_SYSOP
from cli import cli_cmd_log as cmd_log
from cli import cli_alias
from cli import cli_prompt
from cli import cli_winstop
from cli.cli_commands.cli_cmd_alias import CliCmdAlias
from cli.cli_help.registry import CliCmd, resolve_cmd
from cli.cli_help.help_render import transliterate_count
from cli.cli_main.BaycomLoginServer import BaycomLoginServer
from cli.cli_main.cliMain_StateManager import CliStateManager
from cli.cli_main.cliMain_StrCmds import CliStrCommands
from cli import station_texts
from fnc.ansi_strip import announce_peer_ansi
from fnc.file_fnc import get_str_fm_file
from fnc.str_fnc import get_time_delta, zeilenumbruch_lines, get_strTab, find_eol
from fnc.ax25_fnc import validate_ax25Call
from fnc.line_end import eol_border
from cli.cli_call_ok import call_ok
from cfg.logger_config import logger
from cfg.log_helpers import Throttle, log_throttled
from core.security.remote_lock import is_remote_locked, refused as remote_lock_refused
from prp.prp_const import PRP_OPT_ESC_CLI


def split_cmd_line(data: bytes):
    """ (first non-empty line, rest): the line ends at CR, LF or CRLF; the rest stays byte by byte """
    data = bytes(data).lstrip(b'\r\n')
    for i, ch in enumerate(data):
        if ch in (13, 10):
            end = i + 1
            if data[end:end + 1] == (b'\n' if ch == 13 else b'\r'):
                end += 1                # CR LF and LF CR: one line end (doc/protokolle/zeilenende.md)
            return data[:i], data[end:]
    return data, b''


def split_frame_lines(data: bytes, keep_empty: bool = False) -> list:
    """ Lines of one frame, in order, each with its end of line (CR, LF or CRLF); empty lines left out unless
        keep_empty (the command state: an empty line is an input, zeilenende.md rule 3, TN83-4).
        A last piece without end of line is a line too (as before). [(line, rest after it), ...] """
    data = bytes(data)
    out, start, i, n = [], 0, 0, len(data)
    while i < n:
        ch = data[i]
        if ch in (13, 10):
            end = i + 1
            if data[end:end + 1] == (b'\n' if ch == 13 else b'\r'):
                end += 1                # CR LF and LF CR: one line end (doc/protokolle/zeilenende.md)
            if keep_empty or data[start:i].strip():
                out.append((data[start:end], data[end:]))
            start = i = end
            continue
        i += 1
    if data[start:].strip():
        out.append((data[start:], b''))
    return out


def edit_line_bytes(data: bytes) -> bytes:
    """ Backspace (BS 0x08, DEL 0x7f) deletes the char before it, like TNN (TEST02/03 22.12.: 'Ux<BS><BS>' is an
        empty line, 'MHxyz' + 3 BS is MH). Never across an end of line; a BS at the start of a line is dropped. """
    if b'\x08' not in data and b'\x7f' not in data:
        return data
    out = bytearray()
    for ch in data:
        if ch in (8, 127):
            if out and out[-1] not in (13, 10):
                del out[-1]
            continue
        out.append(ch)
    return bytes(out)


def _norm_call(call) -> str:
    """ 'md2xyz-0 ' -> 'MD2XYZ' (SSID 0 is the same station in AX.25) """
    call = str(call or '').strip().upper()
    return call[:-2] if call.endswith('-0') else call


BLOCKED_TEXT = '\r # No access\r'
SEC_CMD = 'SEC'                              # security system (cli_cmd_security), E12.08
SYSOP_RIGHT_LOG_THROTTLE = Throttle()      # R6: failed sysop right checks, per right and error type
# U-2 (SECURITY>CLI-25/26): auto login to an old PoPT 2.127.11 ('Enter password chars>' without call)
LEGACY_AUTO_SEND_S = 60         # our own SYS only this soon after the connect and before any user text
LEGACY_AUTO_WINDOW_S = 30       # the one old prompt must come this soon after our SYS
LEGACY_AUTO_WAIT_BLOCKS = 20    # input blocks (C-text of the partner) before the prompt, within the window
LEGACY_AUTO_NOTE_THROTTLE = Throttle(interval=600)  # monitor note on failure, per partner


def _port_word(word: str) -> bool:
    """ a port number of C: 1-2 ASCII digits (BPQ 'C 1 <call>', PoPT 'C <call> 1') """
    return len(word) <= 2 and word.isascii() and word.isdigit()


VIA_WORDS = ('V', 'VI', 'VIA')     # C <call> [via] <digi> ...: the word is optional and abbreviable (TNN)
MAX_PATH_DIGIS = 8                 # AX.25: at most 8 digis, our own station in front of a link included



GUEST_NO_RADIO_TEXT = '\r # Guest: only local stations\r'   # CLI-55 (A): telnet guest, no C over a port     # L12: blocked station, before the disconnect

# offer_notice(): a line from another user (TALK, CH, game lobby) for this CLI (PRIO 79 C1)
NOTICE_CLI_TYPES = (CLI_TYP_NODE, CLI_TYP_BOX, CLI_TYP_SYSOP)   # never CONV, MCAST, NO-CLI, ...
NOTICE_QUEUE_MAX = 5        # lines kept while the user is busy; older ones are dropped
NOTICE_MAX_LEN   = 250      # characters of one line


def clean_notice(text) -> str:
    """ One printable line: CR/LF and tabs become spaces, other control characters go, cut """
    if isinstance(text, bytes):
        text = text.decode('UTF-8', 'ignore')
    text = ''.join(' ' if ch in '\r\n\t' else ch for ch in str(text or '') if ch >= ' ' or ch in '\r\n\t')
    return ' '.join(text.split())[:NOTICE_MAX_LEN]


# R41 3a: connection_manager.new_outgoing_connection answers (False, 'Error: Duplicate digi <call>') for a path with
# a digi twice (DEV-Core 301281e1, CORE>CLI-4); the constant from there once it is in the base
try:
    from core.connection_manager import ERR_DUP_DIGI
except ImportError:
    ERR_DUP_DIGI = 'Error: Duplicate digi'


def quit_connection(conn):
    """ QUIT: DISC after the data still queued. One way with every other disconnect (DEV-AX25, COMP):
    request_conn_disco -> conn_disco also sends text COMP holds back (TOP waits for #HUF:1#) and the off line
    (//COMP 0, #HUF:NO#) before the DISC; it waits for the TX buffer itself and runs only once (_await_disco).
    The direct S4 change of before stays for a connection without request_conn_disco. """
    request = getattr(conn, 'request_conn_disco', None)
    if callable(request):
        request('quit')
        return
    if conn.is_tx_buff_empty and conn.l3_state_id not in [0, 1, 4]:
        conn.change_l3_state(4)


def _cmd_words(line: bytes) -> list:
    """ TNN A C6: words of a command line - any run of blanks or tabs is one separator (TNN), so
        'C  MD3XYZ' and 'C<TAB>MD3XYZ' are 'C MD3XYZ'. Free text is read from raw_input, never from here. """
    return [w for w in line.replace(b'\t', b' ').split(b' ') if w]

# commands never reached by a shorter input than this (Audit T1: 'S' never opens the SYS login)
MIN_PREFIX = {'SYS': 2}
# TNN names that are longer than the PoPT command (handbook 1.79mh05: (SY)SOP, (MH)EARD, (AX)IPR).
# Input longer than the PoPT name but still a prefix of the TNN name is that command (Audit T8):
# SYSOP, MHEARD, AXIPR from login macros of terminal programs. The rights are those of the command.
TNN_LONG_NAMES = {'SYSOP': 'SYS', 'MHEARD': 'MH', 'AXIPR': 'AXIP'}


def script_session(conn) -> bool:
    """ PRIO 115: a connection that no person reads - a forward or connect script task (AutoConnTask: cli_type
        'Task: ..'), a running BBS forward, or the node side of a local link whose other end is the box's forward
        over the own node (core/routing/local_link.connect_outgoing, onward_detect). Object flags only; an error:
        False (the side stop stays) """
    try:
        if str(getattr(conn, 'cli_type', '') or '').startswith('Task:'):
            return True
        if getattr(conn, 'bbs_connection', None) not in (None, False):
            return True
        check = getattr(conn, 'is_local_link', None)
        if callable(check) and check() is True:
            return getattr(getattr(conn, '_wire', None), 'onward_detect', False) is True
        return False
    except Exception:       # noqa: BLE001  half built connection: no special case, the side stop stays
        return False


def _base_call(call) -> str:
    return str(call or '').strip().upper().split('-')[0]


def known_station_why(call: str, user_entries=(), popt_cfg=None, node_call: str = '') -> str:
    """ PRIO 116 (user 28.12.): why the side stop is off for this station whatever its cli_sidestop says, '' for
        none. Base call, any SSID: one of our own stations (station configs, the node call - also a local
        link), a partner in the BBS forward config, or an entry in the user DB with TYP 'BBS'. user_entries: the
        session's entry and the one of the base call. An error: '' (the side stop stays) """
    base = _base_call(call)
    if not base:
        return ''
    cfg = POPT_CFG if popt_cfg is None else popt_cfg
    try:
        own = {_base_call(c) for c in list(cfg.get_stat_CFG_keys() or ())}
        if base in own or (node_call and base == _base_call(node_call)):
            return 'own station'
        if cfg.get_BBS_FWD_cfg(str(call).strip().upper()) or cfg.get_BBS_FWD_cfg(base):
            return 'forward partner'
        for ent in user_entries:
            if ent is not None and str(getattr(ent, 'TYP', '') or '').strip().upper() == 'BBS':
                return 'BBS in the user DB'
    except Exception as ex:     # noqa: BLE001  config not readable: no special case, the side stop stays
        logger.debug(f'side stop check {base}: {type(ex).__name__}')
    return ''


ANSI_PROBE_S = 120         # R83-2 D5: the ANSI probe without an answer: the value before comes back

class DefaultCLI(object):
    cli_name      = ''  # DON'T CHANGE!
    service_cli   = True
    prefix        = b'//'
    # PRIO 25: several command lines in one frame run line by line (TNN). Only CLI types that
    # switch it on (NODE; BOX and MCAST since GCV-44, KOORDINATION>CORE-284: every CLI takes a frame line by line)
    split_frame_lines = False
    split_frame_states = (1, 4)      # the states that split (4: an onward connect is set up, NODE)
    max_frame_lines   = CLI_MAX_FRAME_LINES
    sw_id         = ''
    can_sidestop  = True
    new_aprs_msg_noty = False
    # Priority short form per frontend, overrides CliCmd.min_len in the command table
    # (e.g. NODE: TNN 'N' = NODES, 'PA' = PARMS). name -> min_len
    CMD_MIN_LEN   = {}

    # Commands of DefaultCLI itself (registry, cli/cli_help/registry.py)
    CMDS_SESSION = (
        CliCmd('QUIT',    1, '_cmd_q',                 short='Quit', area='general', str_vars=True),
        # TNN B C12: BYE from 3 letters - a lone B (typo of BE...) no longer disconnects at once
        CliCmd('BYE',     3, '_cmd_q',                 short='Bye', area='general', str_vars=True),
        CliCmd('ECHO',    1, '_cmd_echo',              short='Echo', area='general', log_args='none',
               deny=('BOX', 'MCAST')),
        CliCmd('CONNECT', 1, '_cmd_connect',           short='Connect', area='node', subs=('VIA',),
               deny=('BOX', 'MCAST')),
        CliCmd('C!',      2, '_cmd_connect_exclusive', short='Connect Exclusive (No MH-Path-Lookup)', area='node',
               deny=('BOX', 'MCAST')),
        # TNN B C7: CONV from 4 letters - CON is CONNECT like TNN
        CliCmd('CONV',    4, '_cmd_conv',              short='Converse', area='node', deny=('MCAST',),
               subs=('O', 'C', 'H', 'R', 'S')),
        # TNN sends 'convers' on a converse host link (DEV-Converse V2b): hidden, only from CONVE on
        CliCmd('CONVERS', 5, '_cmd_conv',              short='Converse (TNN host link)', area='conv',
               hidden=True, help_key='conv', deny=('MCAST',)),
    )
    CMDS_CHANNEL = (
        CliCmd('CH',  2, '_cmd_ch',  short_key='cmd_help_ch', area='node', log_args='none'),
        CliCmd('RTT', 2, '_cmd_rtt', short_key='cmd_help_rtt', area='stat', deny=('MCAST',)),
    )
    CMDS_BELL = (
        CliCmd('BELL', 3, '_cmd_bell', short_key='cmd_help_bell', area='general', log_args='none'),
    )
    # Sysop login (handlers in BaycomLoginServer, see self._BaycomAuth_srv)
    CMDS_AUTH = (
        CliCmd('SYS',    3, 'cmd_baycomSrv_login',  short='Sys Login (BaycomAuth)', area='sysop', log_args='none',
               deny=('MCAST',)),
        CliCmd('LOGOUT', 4, 'cmd_baycomSrv_logout', short='Sys Logout', area='sysop', deny=('MCAST',)),
    )
    # Command modules of every CLI type: (attribute, class, name of the CliCmd tuple).
    # The module object is stored as self.<attribute> ('' = DefaultCLI itself, no object); its
    # commands come from <module>.<tuple> or, if the module has none, from self.<tuple>
    # (CMDS_AUTH: declared here, handled by BaycomLoginServer).
    # Order = order of the command table = candidate order of ambiguous input: append new modules.
    # A frontend adds its own commands in init() (e.g. NodeCLI: routing, IP, telnet).
    CLI_MODULES = (
        ('',                 None,               'CMDS_SESSION'),   # QUIT BYE ECHO CONNECT C! CONV
        ('_statistics_cmds', CliCmdStatistics,   'CLI_CMDS'),
        ('_my_heard_cmds',   CliCmdMyHeard,      'CLI_CMDS'),
        ('_path_cmds',       CliCmdPath,         'CLI_CMDS'),
        ('_status_cmds',     CliCmdStatus,       'CLI_CMDS'),
        ('',                 None,               'CMDS_CHANNEL'),   # CH RTT
        ('_aprs_chat_cmds',  CliCmdAprsChat,     'CLI_CMDS'),
        ('',                 None,               'CMDS_BELL'),
        ('_infos_cmds',      CliCmdInfos,        'CLI_CMDS'),
        ('_share_cmds',      CliCmdShare,        'CLI_CMDS'),       # FS (file area, DEV-FileTransfer)
        ('_comp_cmds',       CliCmdComp,         'CLI_CMDS'),       # COMP (online compression, DEV-FileTransfer)
        ('_user_db_cmds',    CliCmdUserDB,       'CLI_CMDS'),
        ('_cli_cfg_cmds',    CliCmdCliCFG,       'CLI_CMDS'),
        ('_help_cmds',       CliCmdHelp,         'CLI_CMDS'),
        ('_game_cmds',       CliCmdGame,         'CLI_CMDS'),
        ('_alias_cmds',      CliCmdAlias,        'CLI_CMDS'),
        ('_BaycomAuth_srv',  BaycomLoginServer,  'CMDS_AUTH'),      # SYS LOGOUT
        ('_security_cmds',   CliCmdSecurity,     'CLI_CMDS'),
        ('_CliMonitor',      CliCmdMonitor,      'CLI_CMDS'),
        ('_ft_cmds',         CliCmdFt,           'CLI_CMDS'),       # FT (file transfers, sysop, DEV-FileTransfer)
        ('_diag_cmds',       CliCmdDiag,         'CLI_CMDS'),       # DEBUG DUMP AUDIT (sysop, PRIO 65 D3c/D2a, U8)
        ('_sched_cmds',      CliCmdSched,        'CLI_CMDS'),       # SCHED planner (sysop, SKIZZE_SCHEDULER 5.2)
        ('_beacon_cmds',     CliCmdBeacon,       'CLI_CMDS'),       # BEACON like TNN (PRIO 9 E3)
        ('_dxpipe_cmds',     CliCmdDxPipe,       'CLI_CMDS'),       # DXMODE (X-G1), PIPE (D2), sysop
        ('_rule_cmds',       CliCmdRule,         'CLI_CMDS'),       # RULE FIRE (B2/A19, automation), sysop
        ('_gpio_cmds',       CliCmdGpio,         'CLI_CMDS'),       # GPIO remote GPIO (PRIO 106), sysop
        ('_aprs_bln_cmds',   CliCmdAprsBln,      'CLI_CMDS'),       # ABLN ABTX (APRS bulletins, N128)
        ('_map_cmds',        CliCmdMap,          'CLI_CMDS'),       # MAP station map (P159, DEV-Web)
    )

    def __init__(self, connection):
        self._logTag = f"CLI-{self.cli_name}: "
        logger.debug(self._logTag + "Init")
        stat_cfg: dict              = connection.get_stat_cfg
        self._stat_cfg_index_call   = stat_cfg.get('stat_parm_Call', 'NOCALL')
        self._ansi_texts            = ansi_texts(stat_cfg)      # R83-2 D4: texts whose \033[ ... go out as ESC [
        self._prompt_tpl            = cli_prompt.normalize_prompt(stat_cfg.get(cli_prompt.PROMPT_KEY, ''))

        self._connection            = connection
        self._own_port              = connection.own_port
        self._c_text                = self.load_station_text('ctx')
        self._port_handler          = connection.own_port.popt_handler
        # self.channel_index = self._connection.ch_index

        self._my_call_str           = self._connection.my_call_str
        self._to_call_str           = self._connection.to_call_str
        self._to_call               = self._connection.to_call_str.split('-')[0]
        self._user_db               = self._port_handler.userDB
        self._user_db_ent           = self._connection.user_db_ent
        #self._cli_lang              = self._connection.cli_language
        self._encoding              = 'UTF-8', 'ignore'
        self._stat_identifier_str   = ''
        self._charset_detect        = CharsetDetect()       # GCV-55: the first umlauts of the station decide
        if self._user_db_ent:
            self._encoding            = self._user_db_ent.Encoding, 'ignore'
            self._stat_identifier_str = self._user_db_ent.software_str
            if self._user_db_ent.CText:
                self._c_text          = str(self._user_db_ent.CText)
        # PRIO 52 (TNN send_ctext): no C-text on a port switched off for it ('-'), and none on a
        # converse host link; the station ident still goes out (PRP handshake)
        if self._c_text and self._ctext_suppressed():
            self._c_text = ''

        # U3: settings of a Telnet guest without login hold for this session only (call_unproven)
        self._session_lang          = None
        self._session_sidestop      = None
        # ==== Set Default CLI Language
        if self._user_db_ent is None:
            # no user DB entry (a call the DB does not take, e.g. one character - CORE-114 passes it on):
            # the default language for this session (TESTBBS>KOORDINATION-133 F1: the managed digi failed here)
            self._session_lang = int(POPT_CFG.get_guiCFG_language())
        elif self._user_db_ent.Language == -1:
            if self.call_unproven():
                self._session_lang = int(POPT_CFG.get_guiCFG_language())
            else:
                self._user_db_ent.Language = int(POPT_CFG.get_guiCFG_language())

        # ==== Station Identy
        # == Gegenstation
        self.stat_identifier        = get_station_id_obj(self._stat_identifier_str)
        self._stat_identifier_found = False
        # == Eigener Identy
        # self._own_stat_identifier   = get_station_id_obj(self._get_own_identy_str())
        self.get_own_stat_identy    = lambda : get_station_id_obj(self._get_own_identy_str())

        # ====================
        self._c_text            = self._c_text.replace('\n', '\r')

        self.time_start         = datetime.now()

        #self._state_index       = 0
        self._crone_state_index = 0
        self._notices           = deque(maxlen=NOTICE_QUEUE_MAX)     # offer_notice(), PRIO 79 C1
        self.notice_states      = {1}       # states that take lines at once (+ TALK mode, cli_cmd_tnn)
        self._notice_lock       = threading.Lock()
        self._ss_state          = 0

        self._input             = b''
        self._raw_input         = b''
        self._banner            = None      # B6/Z2: first text of the remote station (own connections)
        self._banner_noted      = False
        self._node_line_buf     = b''       # NODE: line start without CR yet (TNN); not ConverseCLI._line_buf
        self._node_line_drop    = False     # NODE: an over-long line is dropped up to its end of line
        self._quiet_unknown     = False     # NODE: line that cancelled a connect setup - unknown word: no text
        self._cmd_rest          = b''       # input after the command line (split_cmd_line)
        self._cmd               = b''
        self.last_cmd           = ''        # name of the last command run (routing core task log, PRP-120)
        self._last_line         = b''
        self.new_last_line      = b''   # TODO ???????????????????????
        self._parameter         = []
        self._env_var_cmd       = False
        self.skip_prompt        = False
        self.log_via            = ''        # command log 'via' (the converse sets 'converse' for '!' commands)
        self._alias_running     = False     # command alias is being run (no alias chains)

        self._sys_login         = None
        self._legacy_auto_until = None     # U-2: end of the window for the one old PoPT prompt
        self.sysop_priv         = False     # Priv an Gegenstation

        self.rtt_active         = False

        self._tx_buffer         = ByteArrayBuffer()
        self._getTabStr_CLI = lambda str_k: get_strTab(str_k, self.cli_lang)
        self._getTabStr_GUI = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        # ============================================
        # Rights Manager
        self.rights_manager  = PRPRightsManager(self._port_handler)

        # ============================================
        # Crone
        self._cron_state_exec = {
            0:   self._cron_s0,     # No CMDs / Do nothing
            100: self._cron_s_quit  # QUIT
        }

        # ============================================
        # Command sets Init
        # Command registry (cli/cli_help/registry.py): name -> CliCmd, filled by _register()
        self._cmd_meta = {}
        # Standard Commands ( GLOBAL )
        # Built from the CliCmd declarations of the modules (cli/cli_help/registry.py).
        # Keep this order: it is the order of the old table (candidate list of ambiguous input).
        self._command_set = {}
        self._add_modules(self.CLI_MODULES)

        # ============================================
        self._StrCommands  = CliStrCommands(self)

        # ============================================
        state_exec = {
            0:  self._s0,  # C-Text
            1:  self._s1,  # Cmd Handler
            2:  self._s2,  # Nothing / no remote !!! Override in NODECLI / cmd_q...
            3:  self._s3,  # Baycom Login Shit
            4:  self._s4,  # Try to connect other Station ( C CMD )
            5:  self._s5,  # Nothing / no remote
            6:  self._s6,  # Auto Baycom Login Shit
            7:  self._s7,  # Box Side Stop / Paging | Wait for input
        }
        self._StateManager = CliStateManager(self)
        self._StateManager.set_state_tab(state_exec)
        # ============================================
        # Add APRS Chat State 10
        self._StateManager.add_state(self._aprs_chat_cmds.own_state_id,
                                     self._aprs_chat_cmds.aprs_chat_state)
        # ============================================
        # Add Game State 20
        self._StateManager.add_state(self._game_cmds.own_state_id,
                                     self._game_cmds.game_state)
        # Add game lobby State 21 (PRIO 79)
        self._StateManager.add_state(self._game_cmds.LOBBY_STATE_ID,
                                     self._game_cmds.lobby_state)
        # ============================================
        # Add file area State 30 (FS)
        self._StateManager.add_state(self._share_cmds.own_state_id,
                                     self._share_cmds.share_state)
        # ============================================
        # Add BayCom Auth State 50
        self._StateManager.add_state(self._BaycomAuth_srv.own_state_id,
                                     self._BaycomAuth_srv.cli_state_baycom_auth_response)

        # ============================================
        # ============================================
        self.init()

        if not self.can_sidestop:
            if 'OP' in self._command_set:
                del self._command_set['OP']
        self._baycom_auto_login()

    def init(self):
        pass

    ########################################################
    # CMD Classes
    @property
    def user_db_cmds(self):
        return self._user_db_cmds

    @property
    def AprsChat(self):
        return self._aprs_chat_cmds

    @property
    def CliMonitor(self):
        return self._CliMonitor

    def help_page(self, name: str, sub: str = '', fallback_en: bool = True) -> str:
        """ Help page of a command for the sub help of a module ('SEC ?', 'GAME ?', '//H').
            '' if there is none: the module keeps its own text. """
        return self._help_cmds.page_text(name, sub, fallback_en)

    ########################################################
    @property
    def connection(self):
        return self._connection

    @property
    def popt_handler(self):
        return self._port_handler

    #@property
    #def own_port(self):
    #    return self._own_port

    @property
    def userDB(self):
        return self._user_db

    @property
    def userDB_ent(self):
        return self._connection.user_db_ent

    @property
    def stat_cfg_index_call(self):
        return self._stat_cfg_index_call

    @property
    def command_set(self):
        return self._command_set

    CONV_CMDS = ('CONV', 'CONVERS')

    def _is_conv_line(self, line: bytes) -> bool:
        """ True if the first word of the line is an allowed CONV/CONVERS (split_cmd_line case) """
        word = line.split(b' ')[0].replace(b'//', b'').upper().decode('ASCII', 'ignore')
        if not word:
            return False
        try:
            hits = self.resolve(word, self.get_allowed_cmds())
        except Exception:
            return False
        return len(hits) == 1 and hits[0] in self.CONV_CMDS

    def resolve(self, inp: str, cmds) -> list:
        """ Commands matching the input (registry.resolve_cmd, hidden commands only in full).
            The login (SYS) is never reached by one letter: 'S' is STAT in TNN, and where STAT is not
            allowed (guest, removed by the sysop) 'S' must not open a login prompt (Audit T1). """
        hits = resolve_cmd(inp, cmds, lambda c: self._command_set[c][0],
                           lambda c: bool(getattr(self._cmd_meta.get(c), 'hidden', False)))
        kept = [c for c in hits if len(inp) >= MIN_PREFIX.get(c, 1)]
        if len(kept) == 1 and len(hits) > 1:
            return []           # 'S' was SYS or SEC: dropping SYS must not make SEC unique
        if not hits:
            return self._tnn_long_name(inp, cmds)
        return kept

    @staticmethod
    def _tnn_long_name(inp: str, cmds) -> list:
        """ TNN_LONG_NAMES: 'SYSO', 'SYSOP' -> SYS, 'MHE' ... 'MHEARD' -> MH (only if allowed) """
        for long_name, cmd in TNN_LONG_NAMES.items():
            if len(cmd) < len(inp) <= len(long_name) and long_name.startswith(inp) and cmd in cmds:
                return [cmd]
        return []

    @property
    def cmd_meta(self):
        """ name -> CliCmd of the registered commands (help system) """
        return self._cmd_meta

    def _add_modules(self, modules):
        """ Creates and registers command modules, see CLI_MODULES: (attribute, class, tuple name). """
        for attr, cls, cmds in modules:
            module = self
            if attr:
                module = cls(self)
                setattr(self, attr, module)
            self._register(module, getattr(module, cmds, None) or getattr(self, cmds))

    def _register(self, module, cmds):
        """ Register commands declared as CliCmd (cli/cli_help/registry.py). Fills the old
            command table (min_len, function, help_str, str_vars) in declaration order;
            an existing name is replaced in place (keeps its position, like dict.update). """
        for cmd in cmds:
            fnc = getattr(module, cmd.handler)
            short = self._getTabStr_CLI(cmd.short_key) if cmd.short_key else cmd.short
            min_len = self.CMD_MIN_LEN.get(cmd.name, cmd.min_len)
            self._command_set[cmd.name] = (min_len, fnc, short, cmd.str_vars)
            self._cmd_meta[cmd.name] = cmd

    #######################
    # Input Parameter
    @property
    def parameter(self):
        return self._parameter

    def set_parameter(self, new_parameter: list):
        self._parameter = list(new_parameter)

    #######################
    # Input
    @property
    def raw_input(self):
        return self._raw_input

    def set_input(self, val: bytearray):
        self._input = val

    ########################################################
    # State Tab/Index
    @property
    def state_index(self):
        return self._StateManager.state_index

    def change_cli_state(self, state: int):
        if state == self.state_index:
            return
        # ===== Remove APRS Chat Callback
        if self.state_index == self._aprs_chat_cmds.own_state_id:
            self._aprs_chat_cmds.aprs_chat_cleanup()

        if not self._StateManager.set_state_index(state):
            logger.warning(self._logTag + f"Can't change CLI State to {state}")

    ########################################################
    @property
    def _prp(self):
        if hasattr(self._connection, 'prp'):
            return self._connection.prp
        return None

    ########################################################
    # CLI Cfg
    ################
    # CLI Encoding
    @property
    def cli_encoding(self):
        return self._encoding

    def set_cli_encoding(self, encoding_cfg: tuple):
        self._encoding = tuple(encoding_cfg)

    ################
    # CLI Lang
    @property
    def cli_lang(self):
        if self._session_lang is not None:
            return self._session_lang
        return self._user_db_ent.Language

    def set_cli_lang(self, lang_id: int):
        if self.call_unproven():
            self._session_lang = int(lang_id)       # U3: not into the entry of the claimed call
            return
        if self._user_db_ent is None:
            self._session_lang = int(lang_id)       # no entry: this session only
            return
        self._user_db_ent.Language    = int(lang_id)

    ################
    # ANSI colours to this station (command ANSI, R83-2 D5): user DB 'ansi' auto / yes / no
    @property
    def cli_ansi(self) -> str:
        session = self._connection.__dict__.get(ANSI_SESSION_KEY)
        if session is not None:
            return session
        return str(getattr(self._user_db_ent, 'ansi', 'auto') or 'auto')

    def set_cli_ansi(self, mode: str) -> bool:
        """ True: stored in the user DB entry; False: for this connection only (U3: a guest's claimed call, or
        no entry) - the send filter (fnc/ansi_strip) reads that value first """
        if self.call_unproven() or self._user_db_ent is None:
            self._connection.__dict__[ANSI_SESSION_KEY] = str(mode)
            return False
        self._user_db_ent.ansi = str(mode)
        self._connection.__dict__.pop(ANSI_SESSION_KEY, None)
        return True

    # R83-2 D5 (user 02.01., KOORDINATION>CORE-379/380): ANSI ON only for a try - the value holds at once for this
    # connection only (the session value, read first by the send filter), then a line in colour and the question
    # without ANSI; the next input decides: J / Y stores it (set_cli_ansi), any other input (never run as a command),
    # ANSI_PROBE_S without an answer or the disconnect brings the value before back, nothing stored
    def start_ansi_probe(self):
        conn = self._connection.__dict__
        if '_ansi_probe' not in conn:
            conn['_ansi_probe'] = (conn.get(ANSI_SESSION_KEY), time.monotonic())
        else:
            conn['_ansi_probe'] = (conn['_ansi_probe'][0], time.monotonic())
        conn[ANSI_SESSION_KEY] = 'yes'

    def ansi_probe_open(self) -> bool:
        return '_ansi_probe' in self._connection.__dict__

    def _ansi_probe_back(self):
        before, _t0 = self._connection.__dict__.pop('_ansi_probe')
        if before is None:
            self._connection.__dict__.pop(ANSI_SESSION_KEY, None)
        else:
            self._connection.__dict__[ANSI_SESSION_KEY] = before

    def ansi_probe_line(self, line: bytes) -> bool:
        """ True: the line was the answer to the ANSI probe (handled, never a command) """
        if not self.ansi_probe_open():
            return False
        word = bytes(line or b'').strip().decode('ascii', 'ignore').upper()
        if word in ('J', 'Y'):
            self._connection.__dict__.pop('_ansi_probe')
            self._connection.__dict__.pop(ANSI_SESSION_KEY, None)
            stored = self.set_cli_ansi('yes')
            text = self._getTabStr_CLI('cli_ansi_kept')
            if not stored:
                text += f' ({self._getTabStr_CLI("cli_ansi_session")})'
        else:
            self._ansi_probe_back()
            text = self._getTabStr_CLI('cli_ansi_back')
        self.send_output(f'\r # {text}\r' + self.get_ts_prompt(), env_vars=False)
        return True

    def _ansi_probe_cron(self):
        probe = self._connection.__dict__.get('_ansi_probe')
        if probe is not None and time.monotonic() - probe[1] > ANSI_PROBE_S:
            self._ansi_probe_back()
            self.send_output(f'\r # {self._getTabStr_CLI("cli_ansi_back")}\r' + self.get_ts_prompt(),
                             env_vars=False)

    ################
    # Paging (OP): lines per page, 0 = off
    @property
    def cli_sidestop(self) -> int:
        if self._session_sidestop is not None:
            return self._session_sidestop
        return self._user_db_ent.cli_sidestop if self._user_db_ent else 0

    def set_cli_sidestop(self, lines: int):
        if self.call_unproven():
            self._session_sidestop = int(lines)     # U3: not into the entry of the claimed call
            return
        if self._user_db_ent is None:
            self._session_sidestop = int(lines)     # no entry: this session only
            return
        self._user_db_ent.cli_sidestop = int(lines)

    @property
    def is_sysop_login(self) -> bool:
        """ The station sysop: logged in with SYS on the level admin or with custom 'all' rights (E12.08).
            Needed for every sysop function outside the
            routing (alias, converse host links, TNLOG, User-DB sysop view, DX alarm): the right
            'routing_sysop' does not give them (L13, DEV-Rechte). """
        return self.sysop_right()

    @property
    def is_sysop_auth(self) -> bool:
        """ Node sysop of the ROUTING (TNN issyso()): logged in with SYS, or the user has the right
        'routing_sysop' (User-DB custom rights / right level, 'all' included). Only for the routing
        and IP commands (DEV-NetRom); everything else uses is_sysop_login (L13). """
        return self.sysop_right(CLI_RIGHT_ROUTING_SYSOP)

    def sysop_right(self, right: str = '', login_too: bool = False) -> bool:
        """ The one check for sysop things of the CLI (R6, DEV-Rechte / DEV-CLI):
            - SYS login on the level admin or with custom rights holding 'all' (rights_manager.sys_login_sysop):
              True; with login_too the right is needed as well (FS: SYS and file_sysop). SYS on any other level
              (guest, basic, extended ...) gives only that level's rights (E12.08)
            - no right given: SYS login with such a level only
            - telnet guest (call only claimed, is_unproven_guest): never through a right, also not
              through a right ticked in the level 'telnet_guest' (security fix R6, B-0318)
            - else rights_manager.is_cli_right(call, right, sys_login[, level]) is True and, below the
              sysop, the right is named in the level or custom rights (cli_right_named: never through 'all')
            - remote lock on (core/security/remote_lock, KOORDINATION>SECURITY-43 point 5): never, also SYS
            Errors: False (fail closed), logged once per connection. """
        if is_remote_locked():
            remote_lock_refused(f'CLI sysop right {right or "SYS"}', getattr(self._connection, 'to_call_str', ''))
            return False
        # Rights hunt R42 (DEV-Rechte): a call blocked while connected (user DB flag, rights block list) has no
        # remote access any more - also not through an earlier SYS login (it kept FT, PIPE, RULE, EXTPROC ...)
        try:
            blocked = getattr(self.rights_manager, 'is_blocked', None)
            if callable(blocked) and blocked(self._connection.to_call_str) is True:
                return False
        except Exception as ex:
            self._sysop_right_error('blocked', ex)
            return False
        try:
            sys_login = getattr(self._BaycomAuth_srv, 'is_auth', False) is True
        except Exception as ex:
            self._sysop_right_error('SYS', ex)
            return False
        sysop = sys_login and self._sys_login_sysop()
        if sysop and not login_too:
            return True
        # E12.08: SYS below admin (guest, basic, extended) gives only that level's rights - a named right still
        # comes through the level or custom rights below, with the login counting for its 'with login' list
        if not right or (login_too and not sys_login):
            return False
        try:
            if self.is_unproven_guest() or self.conn_call_unproven():
                return False
        except Exception as ex:
            self._sysop_right_error(right, ex)
            return False
        check = getattr(self.rights_manager, 'is_cli_right', None)
        if not callable(check):
            self._sysop_right_error(right, 'no rights manager')
            return False
        try:
            level = self._fixed_rights_level
            call = self._connection.to_call_str
            if level:
                ok = check(call, right, sys_login, level=level) is True
            else:
                ok = check(call, right, sys_login) is True
            if not ok or sysop:
                return ok
            # E12.08: below the sysop a function right counts only when named, never through 'all' (extended)
            named = getattr(self.rights_manager, 'cli_right_named', None)
            if not callable(named):
                self._sysop_right_error(right, 'no named right check')
                return False
            return named(call, right, sys_login, level=level) is True
        except Exception as ex:
            self._sysop_right_error(right, ex)
            return False

    def _sys_login_sysop(self) -> bool:
        """ E12.08: the SYS login makes the station sysop only on the level admin or with custom 'all' rights
            (rights_manager.sys_login_sysop; the fixed level of a telnet guest never). The level of the call
            itself, also for a call taken over by an alias or a 'reconnected to' line (conn_call_unproven): a
            correct SYS answer proves it as before - not the default level of _fixed_rights_level (KOORDINATION,
            user question N-SYS-ALIAS open). No such check or an error: False (fail closed). """
        check = getattr(self.rights_manager, 'sys_login_sysop', None)
        if not callable(check):
            self._sysop_right_error('SYS', 'no sysop level check')
            return False
        try:
            return check(self._connection.to_call_str, level=fixed_rights_level(self._connection)) is True
        except Exception as ex:
            self._sysop_right_error('SYS', ex)
            return False

    def sec_allowed(self) -> bool:
        """ E12.08/E12.09/E12.57 (manual: SEC, H sec): the security system shows IP addresses of other users -
            SYS login AND (level admin OR the right security_sysop named in the level or custom rights). A
            command list never gives it (SEC under 'no login' or 'with login', 'all' of extended), the right
            never works without SYS, a level lowered while connected takes it away (rights read live). The
            remote lock, a blocked call, a Telnet guest or a claimed call: no (sysop_right). Errors: False. """
        try:
            return self.sys_logged_in() and self.sysop_right(CLI_RIGHT_SECURITY_SYSOP) is True
        except Exception as ex:     # noqa: BLE001  fail closed
            self._sysop_right_error(CLI_RIGHT_SECURITY_SYSOP, ex)
            return False

    def sys_logged_in(self) -> bool:
        """ The SYS login of this connection as proof of the call only (e.g. setting the own mail password),
            never sysop rights: those come from sysop_right (E12.08). Remote lock or a changed password end
            the login (BaycomLoginServer.is_auth). Errors: False. """
        try:
            return getattr(self._BaycomAuth_srv, 'is_auth', False) is True
        except Exception:   # noqa: BLE001  fail closed
            return False

    @staticmethod
    def _sysop_right_error(right: str, reason):
        """ Right name and reason, nothing more (RECHTE>CLI-1); throttled per right and error type, so a
            lasting fault stays visible across connections without flooding (SECURITY>CLI-6, B-0318). """
        kind = type(reason).__name__ if isinstance(reason, Exception) else str(reason)
        log_throttled(logger, logging.ERROR, ('cli_sysop_right', right, kind),
                      f'CLI: sysop right check failed ({right}): {reason}', throttle=SYSOP_RIGHT_LOG_THROTTLE)

    @property
    def _fixed_rights_level(self) -> str:
        """ L3: a telnet guest gets the fixed level 'telnet_guest' (R-M2: not the N54 'guest' with
        CONNECT), never the rights of the call it claims - also behind a local link or a sysop alias
        (the level is bound to the connection, UserDB.rights_manager.fixed_rights_level).
        R43: a call taken over by an alias or a 'reconnected to' line (conn_call_unproven) gets the
        default level of an unknown station, never the level of that call. """
        level = fixed_rights_level(self._connection)
        if level or not self.conn_call_unproven():
            return level
        try:
            return str(POPT_CFG.global_rights.get('default_level', 'basic') or 'basic')
        except Exception:   # noqa: BLE001
            return 'basic'

    ##################################
    # Rechte / CMD Update
    def get_allowed_cmds(self):
        if hasattr(self.rights_manager, 'get_allowed_cli_commands'):
            kwargs = dict(is_auth=self._BaycomAuth_srv.is_auth)
            level = self._fixed_rights_level
            if level:
                kwargs['level'] = level
            allowed = self.rights_manager.get_allowed_cli_commands(
                self._connection.to_call_str,
                self.cli_name,
                **kwargs
            )
            # GAME came after POKER: stored right tables only know POKER
            if 'POKER' in allowed and 'GAME' not in allowed:
                allowed = list(allowed) + ['GAME']
            # sysop commands (MESH, EXTPROC): never from a right level, only SYS login / own right
            allowed = [cmd for cmd in allowed if cmd not in CLI_SYSOP_ONLY_CMDS]
            allowed += [cmd for cmd, right in CLI_SYSOP_ONLY_CMDS.items()
                        if cmd in self._command_set and self._sysop_cmd_ok(right)]
            # E12.08/E12.09: a command list never gives SEC (basic 'with login' cli_rights 1, 'all' of extended,
            # SEC under 'no login'): only sec_allowed - HELP shows only what goes
            if SEC_CMD in allowed and not self.sec_allowed():
                allowed = [cmd for cmd in allowed if cmd != SEC_CMD]
            if STAB_CMD in self._command_set and STAB_CMD not in allowed and self._stab_reader():
                allowed.append(STAB_CMD)        # N107 b: sysops of neighbour nodes read STAB
            return [cmd for cmd in self._command_set if cmd in allowed]

        logger.error("CLI: PRP-Rechte Manager nicht gefunden. AttributeError")
        return [cmd for cmd in self._command_set if cmd in CLI_DEF_CMD_BASIC]

    def _stab_reader(self) -> bool:
        """ N107 b: a neighbour node (any way) or the user DB sysop of one may read STAB without a level that has
        it (rights_manager.stab_reader); never a telnet guest or a call taken over by an alias. Errors: False """
        try:
            if self.is_unproven_guest() or self.conn_call_unproven():
                return False
            get_engine = getattr(self._port_handler, 'get_routing_engine', None)
            engine = get_engine() if callable(get_engine) else None
            if engine is None or not getattr(engine, 'enabled', False):
                return False
            neighbours = [getattr(peer, 'call', '') for peer in list(getattr(engine.db, 'peers', ()) or ())]
            return rights_manager.stab_reader(self._connection.to_call_str, neighbours) != ''
        except Exception as ex:     # noqa: BLE001  fail-closed: the normal rights stay
            self._sysop_right_error('stab_reader', ex)
            return False

    ##################################
    # Helper
    # TX-Stuff
    def get_ts_prompt(self):
        """ The prompt: template of the station (cli/cli_prompt.py), '' = '<own call> (HH:MM:SS)>' """
        return cli_prompt.render_prompt(self._prompt_tpl, self._my_call_str, self._to_call_str)

    def send_prompt(self):
        self.send_output(self.get_ts_prompt(), env_vars=False)

    def send_output(self, ret, env_vars=True):
        if not ret:
            return
        if type(ret) is str:
            if env_vars:
                ret = replace_StringVARS(ret,
                                         port=self._own_port,
                                         port_handler=self._port_handler,
                                         connection=self._connection,
                                         user_db=self._user_db)
            # ret = zeilenumbruch_lines(ret)
            # characters the user encoding cannot show are spelled out (ä -> ae, chart block -> #)
            # instead of being dropped by 'ignore'; UTF-8 and CP437 stay unchanged
            ret, unshown = transliterate_count(ret, self._encoding[0])
            if unshown and not getattr(self, '_unshown_logged', False):
                # GCV-91: once per connection, so a sysop sees why a station gets '?' (e.g. RU/UA texts in CP437)
                self._unshown_logged = True
                logger.info(f"CLI {self._to_call}: {unshown} character(s) not in its encoding "
                            f"{self._encoding[0]} sent as '?' (ENC sets another one)")
            ret = ret.encode(self._encoding[0], self._encoding[1])
            ret = ret.replace(b'\n', b'\r')
        if all((
                self.can_sidestop,
                self.cli_sidestop,
                self.state_index == 1,
                not self.no_sidestop(),
        )):
            self._send_out_sidestop(ret)
            return
        send_cli(self._connection, ret, use_prp=True)

    def no_sidestop(self) -> bool:
        """ PRIO 115 (live 2.127.91): no side stop for the C-text of a connect, and none on a forward or connect
            script session. A long C-text stopped after cli_sidestop lines; the box's 'C <partner>' of its forward
            over the own node landed in that stop and was swallowed. The stop of command output stays. """
        if self.__dict__.get('_ctext_sending', False):
            return True
        if script_session(self._connection):
            return True
        return self._known_station_off() != ''

    def _known_station_off(self) -> str:
        """ PRIO 116: the reason the side stop is off for the other station (known_station_why), '' for none;
            one log line per session for a reason. A known reason holds for the session; none is looked up
            again (the user DB may learn TYP BBS from the station ID during the session) """
        why = self.__dict__.get('_sidestop_off_why', '')
        if why:
            return why
        call = str(getattr(self._connection, 'to_call_str', '') or '')
        entries = [self._user_db_ent]
        get_entry = getattr(self._user_db, 'get_entry', None)
        if callable(get_entry) and _base_call(call) != call.strip().upper():
            try:
                entries.append(get_entry(_base_call(call), add_new=False))
            except Exception:       # noqa: BLE001  user DB not readable: the session's entry only
                pass
        node_call = ''
        try:
            engine = self._port_handler.get_routing_engine()
            node_call = str(getattr(engine, 'node_call', '') or '') if engine is not None else ''
        except Exception:           # noqa: BLE001  no routing engine (early start, tests): station configs only
            node_call = ''
        why = known_station_why(call, entries, node_call=node_call)
        if why:
            self._sidestop_off_why = why
            logger.info(self._logTag + f'{call}: side stop off: {why}')
        return why

    def ctext_unpaged(self, fnc):
        """ runs fnc (a C-text state, _s0) with the side stop off for all it sends """
        self._ctext_sending = True
        try:
            return fnc()
        finally:
            self._ctext_sending = False

    def _send_out_sidestop(self, cli_out: bytes):
        if not self.cli_sidestop:
            send_cli(self._connection, cli_out, use_prp=True)
            self.change_cli_state(1)
            return
        tmp = cli_out.split(b'\r')
        out_lines = b'\r'.join(tmp[:self.cli_sidestop])
        self._tx_buffer.buffer_set(b'\r'.join(tmp[self.cli_sidestop:]))
        if self._tx_buffer.is_empty:
            send_cli(self._connection, cli_out, use_prp=True)
            self.change_cli_state(1)
            return
        if self._ss_state == 0:
            out_lines += self._getTabStr_CLI('op_prompt_0').encode(self._encoding[0], self._encoding[1])
        elif self._ss_state == 1:
            out_lines += self._getTabStr_CLI('op_prompt_1').encode(self._encoding[0], self._encoding[1])
        send_cli(self._connection, out_lines, use_prp=True)
        self.change_cli_state(7)

    # TX-Abort-Stuff
    def clear_tx_buffer(self):
        prp = self._prp
        if hasattr(prp, 'cli_abort'):
            prp.cli_abort()

        self._connection.clear_tx_buff()
        self._tx_buffer.buffer_clear()

    def _abort_send_out(self):
        self.clear_tx_buffer()
        send_cli(self._connection, (f"\r\r # {self._getTabStr_CLI('aborted')} !\r"
                                    + self.get_ts_prompt()).encode(self._encoding[0], 'ignore'), use_prp=True)

    def _check_abort_cmd(self):
        eol = find_eol(self._raw_input)
        if (self._raw_input.upper() == b'A' + eol and
                (self._connection.get_tx_buff_len or
                 not self._tx_buffer.is_empty or
                 self._connection.is_prp_opt_id_in_tx_buff(PRP_OPT_ESC_CLI)
                )
        ):
            self._abort_send_out()
            self._last_line = b''
            return True
        return False

    #
    def _is_prefix(self):
        # Optimized by GROK (x.com) TODO Again
        if not self.prefix:
            # Handle case where there is no prefix
            self._parameter = []
            # CONV/CONVERS: the command is the first line only; the rest of the frame (the /..HOST line
            # a TNN partner sends right after 'convers') is kept unchanged for the converse CLI.
            # Every other command: input as before (split at blanks only), nothing changes.
            line, self._cmd_rest = split_cmd_line(self._input)
            if not self._is_conv_line(line):
                line, self._cmd_rest = self._input, b''
            # TNN (TEST02 22.12.): blanks before the command are ignored. The CR of the last line in front
            # made '\r TI' a first word '\r' - an empty command, silently dropped
            line = line.lstrip(b' \t\r\n')
            cmd_parts = _cmd_words(line)
            self._input = cmd_parts[1:] if len(cmd_parts) > 1 else b''
            self._parameter = [x for x in (x.strip() for x in cmd_parts[1:]) if x]
            self._cmd = cmd_parts[0].upper().replace(b'\r', b'').replace(b'//', b'') if cmd_parts else b''
            return False

        self._cmd_rest = b''
        # Remove newlines and split by '\r'
        lines = self._input.replace(b'\n', b'\r').split(b'\r')

        # Find the first non-empty line
        line_w_cmd = b''
        for line in lines:
            if line.startswith(self.prefix):
                line_w_cmd = line
                break
        else:
            # If no non-empty lines found
            return False

        # Check if the input starts with the prefix
        if line_w_cmd.startswith(self.prefix):
            cmd_part = _cmd_words(line_w_cmd[len(self.prefix):])
            self._cmd = cmd_part[0].upper().replace(b'\r', b'') if cmd_part else b''
            self._parameter = [x for x in (x.strip() for x in cmd_part[1:]) if x]
            self._input = self._parameter
            return True

        # If the prefix does not match, treat as user message
        self._parameter = []
        self._cmd = b''
        return False

    def _station_text_cfg(self) -> dict:
        getter = getattr(POPT_CFG, 'get_station_text_cfg', None)
        return getter(self._stat_cfg_index_call) if callable(getter) else {}

    def _ctext_suppressed(self) -> bool:
        """ True: this connection gets no C-text (port switch '-', converse host link) """
        try:
            port_id = getattr(self._own_port, 'port_id', None)
            if station_texts.ctext_off(self._station_text_cfg(), port_id):
                return True
            # converse host links only; a routing interlink never gets a CLI (l3_link), the
            # neighbour's call as a user always gets the C-text (live fix R39, U7)
            return station_texts.is_link_partner(self._to_call_str,
                                                 POPT_CFG.get_converse_cfg().get('host_links', []),
                                                 l4=self._is_l4_conn(), port_id=port_id)
        except Exception as ex:      # never break a connect because of this check
            logger.error(self._logTag + f"C-text check failed: {ex!r}")
            return False

    def _is_l4_conn(self) -> bool:
        """ NET/ROM L4 session or local link (uid 'NR-..'/'LL..', like cli_user_collect) """
        return str(getattr(self._connection, 'uid', '')).startswith(('NR-', 'LL'))

    def load_station_text(self, kind: str) -> str:
        """ C-/bye-/info-text of the own station ('ctx', 'btx', 'itx', 'litx', 'atx') with its
            variants (cli/station_texts.py: state, schedule, port); without a variant configuration
            exactly load_fm_file('<Call>.<kind>') as before. """
        call = self._stat_cfg_index_call
        try:
            cfg = self._station_text_cfg()
            port_id = getattr(getattr(self, '_own_port', None), 'port_id', None)
            return station_texts.pick_text(cfg, call, kind, self.load_fm_file, port_id=port_id)
        except Exception as ex:      # never lose the text because of a variant configuration
            logger.error(self._logTag + f"station text variant failed ({kind}): {ex!r}")
            return self.load_fm_file(station_texts.file_name(call, kind))

    def _unknown_cmd_text(self) -> str:
        """ Answer to an unknown (or not allowed) command: the station's text <Call>.utx if there is
            one (U1 decision 3, like TNN; a text, never a program), else the PoPT line. The sysop's
            text gets the C-text variables; the typed word is never echoed. """
        text = (self.load_fm_file(self._stat_cfg_index_call + '.utx') or '').strip('\r\n')
        if not text.strip():
            if self.cli_name == 'NODE':         # TNN B C10: the node answers like TNN
                return f"\r # {self._getTabStr_CLI('cli_invalid_cmd')}\r"
            return f"\r # {self._getTabStr_CLI('cmd_not_known')}\r"
        text = replace_StringVARS(text, port=self._own_port, port_handler=self._port_handler,
                                  connection=self._connection, user_db=self._user_db)
        return '\r' + text.replace('\n', '\r') + '\r'

    def load_fm_file(self, filename: str):
        file_n = CFG_data_path + \
                 CFG_usertxt_path + \
                 self._stat_cfg_index_call + '/' + \
                 filename
        out = get_str_fm_file(file_n)
        if out:
            # R83-2 D4: "\033[" / "\x1b[" / "\e[" written in the file go out as ESC [ (the file stays as it is) -
            # only for a text with the switch 'ANSI' on; else byte for byte as before (ASCII art)
            if ansi_text_key(self._stat_cfg_index_call, filename) in getattr(self, '_ansi_texts', ()):
                out = ansi_notation_to_esc(out)
            return zeilenumbruch_lines(out)
        return ''

    # B6/Z2 (gap audit R42): system profile of the remote station decides the login forms
    def _detect_input(self):
        """ What this connection knows about the remote station: first text (banner) and station ident """
        from UserDB.sysprofile_detect import DetectInput
        banner = getattr(self, '_banner', None)
        ident = getattr(self.stat_identifier, 'id_str', '') if self.stat_identifier else ''
        return DetectInput(banner_lines=tuple(banner.lines) if banner is not None else (), ident=str(ident or ''))

    def _profile_login_values(self) -> dict:
        """ login_values of the profile for this connection: the sysop's choice (UserDB 'system profile'),
            else detection over this connection, else bpq as before. Only login forms (command word, answer
            form, success word), never password type or rights (DEV-Security). Never raises. """
        try:
            from UserDB.UserDBmain import USER_DB
            return login_values(USER_DB.login_profile_id(self._to_call_str, self._detect_input()))
        except Exception as ex:
            logger.error(self._logTag + f"system profile not resolved, bpq: {type(ex).__name__}")
            return login_values()

    def _login_ok_text(self) -> str:
        values = getattr(self._sys_login, 'login_vals', None)
        return (values if isinstance(values, dict) else self._profile_login_values())['ok_text']

    def _feed_banner(self, data: bytes):
        """ Own outgoing connections only: collect the first text of the remote station (bounded), and once
            it is complete note the detection in the UserDB (display 'seen' and network inventory) """
        if getattr(self, '_banner_noted', False) or not self._is_outgoing():
            return
        try:
            from UserDB import sysprofile_detect as sd
            if getattr(self, '_banner', None) is None:
                self._banner = sd.BannerCollector()
            if self._banner.feed(data.decode(self._encoding[0], 'ignore')):
                return
            self._banner_noted = True
            if not self._seen_call_proven():
                return              # SECURITY>CLI-29: the text may be of another station - never note it
            from core.sysprofile import load_profiles
            from UserDB.UserDBmain import USER_DB
            USER_DB.note_profile_seen(self._to_call_str, sd.detect(load_profiles(), self._detect_input()),
                                      own_conn=True)
        except Exception as ex:
            self._banner_noted = True
            log_throttled(logger, logging.WARNING, ('cli_banner', type(ex).__name__),
                          self._logTag + f"system profile detection: {type(ex).__name__}")

    def _seen_call_proven(self) -> bool:
        """ SECURITY>CLI-29: a detection belongs to to_call_str only without a call switch (node line,
            reconnect, alias) and without a hop (connect on over a node); fail closed """
        try:
            conn = self._connection
            if self.conn_call_unproven():
                return False
            for attr in ('call_by_line', 'call_by_reconnect', 'call_by_alias'):
                if getattr(conn, attr, False) is not False:
                    return False
            fwd = getattr(conn, '_fwd_connect', None)        # never fwd_state(conn): that creates it
            return not (fwd is not None and getattr(fwd, 'hops', None))
        except Exception:       # noqa: BLE001 - fail closed
            return False

    # Auto Baycom Login
    def start_baycom_login(self):
        if self._sys_login is None:
            if self._user_db_ent:
                if self._user_db_ent.sys_pw:
                    login_cmd = self._user_db_ent.sys_pw_parm[-1]
                    self._sys_login = BaycomLogin(
                        sys_pw_parm=self._user_db_ent.sys_pw_parm,
                        sys_pw=self._user_db_ent.sys_pw,
                        login_cmd=login_cmd,
                        pw_type=getattr(self._user_db_ent, 'sys_pw_type', 'BAYCOM'),
                        expected_call=self._to_call_str,
                        legacy_prompt=True,         # manual SYS login: old PoPT prompt without call ok
                        login_vals=self._profile_login_values,
                    )
                    self.send_output(self._sys_login.start(), env_vars=False)
                    self.change_cli_state(3)

    def _baycom_auto_login(self):
        if self._sys_login:
            return False
        if self._auto_login_gate_closed():
            return False
        if not self._user_db_ent:
            return False
        # Only on our own outgoing connections (review R17b M3): a station with a faked call must
        # never get an answer to a challenge it chose (relay login / MD5 oracle).
        if not self._auto_login_allowed():
            return False
        if not getattr(self._user_db_ent, 'sys_pw_autologin', False):
            return self._bbs_sf_auto_login()
        self._sys_login = BaycomLogin(
            sys_pw_parm=self._user_db_ent.sys_pw_parm,
            sys_pw=self._user_db_ent.sys_pw,
            pw_type=getattr(self._user_db_ent, 'sys_pw_type', 'BAYCOM'),
            expected_call=self._to_call_str,
            login_vals=self._profile_login_values,
        )
        self._sys_login.attempts = 1
        self._legacy_auto_until = None
        if self._legacy_auto_login_ok():
            # U-2: our own login command once, then exactly one old PoPT prompt within the window
            self._sys_login = BaycomLogin(
                sys_pw_parm=self._user_db_ent.sys_pw_parm,
                sys_pw=self._user_db_ent.sys_pw,
                login_cmd=str(self._user_db_ent.sys_pw_parm[-1] or '').strip() or 'SYS',
                pw_type=lp.PW_TYPE_BAYCOM,
                expected_call=self._to_call_str,
                legacy_prompt=True,
                login_vals=self._profile_login_values,
            )
            self._sys_login.attempts = 1
            self._legacy_auto_until = time.monotonic() + LEGACY_AUTO_WINDOW_S
            cmd = self._sys_login.start().encode('ASCII', 'ignore')
            self._legacy_auto_tx = len(cmd)
            send_cli(self._connection, cmd)
            logger.info(f'{self._logTag}Auto login: own login command sent (old PoPT prompt allowed)')
        self.change_cli_state(6)
        return True

    def _bbs_sf_auto_login(self) -> bool:
        """ R83-1 C5 (KOORDINATION>CORE-346, decision of the coordination): the login question of a BBS (BayCom
            positions or MD5, OpenBCM) on our own outgoing terminal connection is answered by itself ONLY if the
            station is a forward partner with an S&F password type set (sf_pw_type, no new setting) and its BBS
            password is in the UserDB - with that type and password, once, as the SYS auto login (state 6, own
            prompt line of the called call only). No sysop right comes of it. The answer is never logged.
            Called after the checks of _baycom_auto_login (own outgoing link to the chosen call, gate). """
        try:
            from bbs import bbs_fwd_pw
            from bbs.bbs_fwd_partner import partner_cfg
            bbs = self._port_handler.get_bbs()
            if bbs is None or getattr(self._connection, 'bbs_connection', None):
                return False        # a running forward answers in its SID line (bbs_fwd_connection)
            cfg = partner_cfg(bbs.get_pms_cfg().get('fwd_bbs_cfg', {}), self._to_call_str) or {}
            if not cfg:
                return False
            pw_type, password = bbs_fwd_pw.sf_pw_cfg(cfg, self._user_db, self._to_call)
        except Exception as ex:     # noqa: BLE001  fail closed: no password goes out on an error
            logger.warning(f'{self._logTag}BBS auto login: {type(ex).__name__}, no auto login')
            return False
        if pw_type == lp.PW_TYPE_OFF or not password or password == bbs_fwd_pw.ERR_NO_PW:
            return False
        self._sys_login = BaycomLogin(sys_pw=password, sys_pw_parm=[1, 0], pw_type=pw_type,
                                      expected_call=self._to_call_str, login_vals=self._profile_login_values)
        self._sys_login.attempts = 1
        self._legacy_auto_until = None
        self._bbs_pw_login = True
        logger.info(f'{self._logTag}BBS auto login armed ({pw_type}): S&F password of the forward partner')
        self.change_cli_state(6)
        return True

    def _auto_login_done(self):
        """ state 6 succeeded: the SYS login gives the sysop right, the BBS login (C5) none """
        if self.__dict__.pop('_bbs_pw_login', False) is not True:
            self.sysop_priv = True

    def _legacy_auto_login_ok(self) -> bool:
        """ U-2 (SECURITY>CLI-25/26): the old PoPT prompt only with the switch of this entry (SSID exact),
            on our own direct connection to exactly that call, no call change by a node line, no hop,
            within LEGACY_AUTO_SEND_S after the connect and before any user text. Fail closed. """
        try:
            ent = self._user_db_ent
            if getattr(ent, 'sys_pw_legacy_popt', False) is not True:
                return False
            if lp.norm_pw_type(getattr(ent, 'sys_pw_type', 'BAYCOM'), lp.PW_TYPE_BAYCOM) != lp.PW_TYPE_BAYCOM:
                return False
            if not getattr(ent, 'sys_pw', ''):
                return False
            conn = self._connection
            if not self._auto_login_allowed():
                return False
            for attr in ('call_by_line', 'call_by_reconnect', 'call_by_alias'):
                if getattr(conn, attr, False) is not False:
                    return False
            fwd = getattr(conn, '_fwd_connect', None)        # never fwd_state(conn): that creates it
            if fwd is not None and getattr(fwd, 'hops', None):
                return False
            wanted = getattr(conn, 'requested_call', None)
            if not isinstance(wanted, str) or _norm_call(wanted) != _norm_call(self._to_call_str):
                return False
            if _norm_call(getattr(ent, 'call_str', '')) != _norm_call(self._to_call_str):
                return False
            if int(getattr(conn, 'tx_byte_count', 0) or 0) != 0:
                return False
            started = getattr(conn, 'time_start', None)
            if not isinstance(started, datetime):
                return False
            return 0 <= (datetime.now() - started).total_seconds() <= LEGACY_AUTO_SEND_S
        except Exception as ex:
            logger.debug(f'{self._logTag}Auto login (old prompt): check failed ({type(ex).__name__})')
            return False

    def _legacy_user_sent(self) -> bool:
        """ U-2: more sent on this connection than our own login command = user text (fail closed) """
        try:
            return int(getattr(self._connection, 'tx_byte_count', 0) or 0) > getattr(self, '_legacy_auto_tx', 0)
        except Exception:               # noqa: BLE001 - unreadable counter: treat as user text
            return True

    def _legacy_auto_failed(self):
        """ U-2: throttled monitor note with partner and switch name; never the password or characters """
        call = str(self._to_call_str or '?')
        if not LEGACY_AUTO_NOTE_THROTTLE.allow(call):
            return
        try:
            api = getattr(self._port_handler, 'api', None)
            fnc = getattr(api, 'sysmsg_to_gui', None)
            if callable(fnc):
                from fnc.str_fnc import get_strTab      # monitor: GUI language (SECURITY NIT)
                fnc(get_strTab('cli_autologin_legacy_failed', POPT_CFG.get_guiCFG_language()).format(call))
        except Exception as ex:
            logger.debug(f'{self._logTag}Auto login note: {type(ex).__name__}')

    def _auto_login_gate_closed(self) -> bool:
        """ KOORDINATION R71 (SECURITY>CORE-84): this connection was built by a GUI client that is not admin
            (core/auto_login_gate): it is marked auto_login_off for good. An error: closed (fail closed). """
        try:
            from core.auto_login_gate import is_blocked
            if is_blocked():
                self._connection.auto_login_off = True
                return True
            return False
        except Exception as ex:     # noqa: BLE001  fail closed: no stored password goes out on an error
            logger.warning(f'{self._logTag}Auto login gate: {type(ex).__name__}, no auto login')
            return True

    def _auto_login_allowed(self) -> bool:
        """ Auto login only on our own outgoing connection (r18 _is_outgoing) to the call the user
            chose. A node on the way can fake '*** connected to <call>' and switch to_call_str:
            conn.requested_call (DEV-AX25) must then be that call (SECURITY>CLI-5, KOORDINATION>CLI-52 d).
            A connection without requested_call (e.g. NET/ROM L4 until DEV-NetRom has it) keeps the
            r18 rule (review R19 MUSS 1). """
        if not self._is_outgoing():
            return False
        if getattr(self._connection, 'auto_login_off', False) is True:
            return False                # N191: local connect of a GUI operator (not admin): login by hand only
        if self.conn_call_unproven():   # R43: call taken over by an alias or a 'reconnected to' line
            return False
        try:                            # WEITER_CONNECT 3.4 step 5: after any switch by a node line, never
            if getattr(self._connection, 'call_by_line', False) is True:
                return False
        except Exception:               # noqa: BLE001 - fail closed
            return False
        wanted = getattr(self._connection, 'requested_call', None)
        if not isinstance(wanted, str):
            return True
        return _norm_call(wanted) == _norm_call(self._to_call_str) != ''

    # Software ID
    def _get_own_identy_str(self):
        """ Normalen Station Identy STR bauen (SYSOP/NODE) """
        if not self.sw_id:
            # Kein CLI TYP
            return ""
        unknown = '?'
        didadit = 'D' if self._didadit_rx_ok() else ''   # 'D': we receive DIDADIT (only in {..} IDs, not BBS SIDs)
        txt_enc = '4'  # UTF-8
        if self._user_db_ent:
            if self._user_db_ent.Name:
                unknown = ''
            if self._user_db_ent.Encoding:
                try:
                    txt_enc = str(STATION_ID_ENCODING_REV[self._user_db_ent.Encoding])
                except KeyError:
                    logger.error(f"KeyERROR STATION_ID_ENCODING_REV (constant.py): {self._user_db_ent.Encoding}")
        comp = 'C' if self._comp_offer_ok() else ''     # 'C': we take //COMP from this station (comp.md 7)
        # 'L': we understand //POPT-LP-REQ (PRIO 112, linkprobe_lmin.md 2.4); only user/sysop and node CLI
        req = 'L' if self.sw_id in LINK_REQ_SW_IDS else ''
        ansi = 'A' if self.sw_id in COMP_OFFER_SW_IDS else ''   # 'A': this PoPT can show ANSI (R82, user 30.12.)
        flag = txt_enc + didadit + comp + req + ansi + unknown  # order D, C, L, A, ? (cli_station_ident_login.md 2.1)
        return '{' + f"{self.sw_id}-{VER}-{flag}" + '}'

    def _comp_offer_ok(self) -> bool:
        """ 'C' only if this station may switch COMP on (UserDB comp_peer, else ft_cfg comp_allow_peer:
            conn_comp.station_allows); import here, fail closed: no 'C' on any error """
        if self.sw_id not in COMP_OFFER_SW_IDS:         # one source with the reading side (cfg.constant)
            return False
        try:
            from ax25.ax25_comp import conn_comp     # offers_comp: DEV-FileTransfer 2f9ed1fc, else station_allows
            offers = getattr(conn_comp, 'offers_comp', None)
            if callable(offers):
                return offers(self._user_db_ent) is True
            policy = conn_comp.station_allows(self._user_db_ent)     # r42: 'on'/'off'/'offer'/'person'
            if isinstance(policy, bool):
                return policy
            return isinstance(policy, str) and policy != '' and policy != getattr(conn_comp, 'PEER_OFF', 'off')
        except Exception as e:
            logger.debug(f'{self._logTag}COMP offer not readable: {type(e).__name__}')
            return False

    @staticmethod
    def _didadit_rx_ok() -> bool:
        """ DIDADIT reception possible (ft_cfg rx_enabled); import here: the CLI must not need the FT core """
        try:
            from ax25.ax25_ft.ft_rx_guard import load_ft_cfg
            return bool(load_ft_cfg().get('rx_enabled', True))
        except Exception as e:      # never break the station ID for the FT configuration
            logger.debug(f"station ID: DIDADIT flag not set ({e})")
            return False

    def _set_user_db_software_id(self):
        # U3: the station ID of a Telnet guest without login holds for this session only
        # (self.stat_identifier); TYP 'BBS' in the entry of the claimed call would change its mail
        if self._user_db_ent and not self.call_unproven():
            self._user_db_ent.software_str = str(self.stat_identifier.id_str)
            self._user_db_ent.Software = str(self.stat_identifier.software) + '-' + str(self.stat_identifier.version)
            if not self._user_db_ent.TYP:
                self._user_db_ent.TYP = str(self.stat_identifier.typ)

    def _software_identifier(self):
        if self._stat_identifier_found:
            return True

        res = self._find_sw_identifier()
        if res and self.stat_identifier:
            self._stat_identifier_found = True

            quiet = not self._may_send_on_its_own()
            if not quiet:
                if self.stat_identifier.knows_me is not None:
                    if not self.stat_identifier.knows_me:
                        self._send_name_cmd_back()
                self._ask_winstop_si()

            # R82 (2.5): a peer with A switches the channel's ANSI display on (event peer_ansi, local and remote GUI)
            announce_peer_ansi(self._connection, getattr(self._port_handler, 'ui_events', None))
            if self.stat_identifier.txt_encoding is not None and not is_manual(getattr(self, '_connection', None)):
                # GCV-55: the digit is a hint - never over a hand value (R83-1 B6: also the channel's), and a
                # finding of the text wins
                src = str(getattr(self._user_db_ent, 'encoding_src', '') or '')
                if self._user_db_ent is None or sid_may_set(src):
                    self._encoding = self.stat_identifier.txt_encoding, 'ignore'
                    if self._user_db_ent and not self.call_unproven():
                        self._user_db_ent.Encoding = self.stat_identifier.txt_encoding
                        self._user_db_ent.encoding_src = SRC_SID

            # PRP-Remote
            if not quiet:
                self._init_popt_remote()
            return True

        return False

    def _may_send_on_its_own(self) -> bool:
        """ F3 (TestBBS R48b, KOORDINATION): what the CLI sends by itself on a station ID (name 'N ..', '//SI', PRP
            handshake) only on a connection the CLI serves. Never on
            - a forward task connection (AutoConnTask: cli_type 'Task: FWD'), also while its connect script or the
              onward connect over the own node still runs: the partner read 'N <name>' as its first line, no SID,
              and refused the forward (the node's '{PoPTNode-..?}' came before the onward connect was taken);
            - a connection with a running BBS forward;
            - a connection linked through to another station (node onward link, the user's side while linked): the
              user at the other end talks there.
            The station ID itself is still taken (encoding, user DB). Object flags of the connection only. """
        conn = self._connection
        try:
            if str(getattr(conn, 'cli_type', '') or '').startswith('Task:'):
                return False
            if getattr(conn, 'bbs_connection', None) not in (None, False):     # init_*_fwd: False = refused
                return False
            if getattr(conn, 'is_link', False) is True:
                return False
        except Exception:       # noqa: unreadable -> send nothing
            return False
        return True

    def _find_sw_identifier(self):
        # print(f"find_stat_identifier self.stat_identifier: {self.stat_identifier}")
        if self.stat_identifier is None:
            # print(self._last_line + self._raw_input)
            inp_lines = self._last_line + self._raw_input
            inp_lines = inp_lines.replace(b'\n', b'\r')
            inp_lines = inp_lines.decode(self._encoding[0], 'ignore')
            inp_lines = inp_lines.split('\r')
            # print(f"find_stat_identifier inp_lines: {inp_lines}")
            for li in inp_lines:
                temp_stat_identifier = get_station_id_obj(li)
                if temp_stat_identifier is not None:
                    self.stat_identifier = temp_stat_identifier
                    self._set_user_db_software_id()
                    #logger.debug(f"stat_identifier found!: {temp_stat_identifier}")
                    return True
            return False
        elif not self._last_line and self.stat_identifier:
            inp_lines = self._raw_input
            inp_lines = inp_lines.replace(b'\n', b'\r')
            inp_lines = inp_lines.decode(self._encoding[0], 'ignore')
            inp_lines = inp_lines.split('\r')
            # print(f"find_stat_identifier inp_lines: {inp_lines}")
            for li in inp_lines:
                temp_stat_identifier = get_station_id_obj(li)
                if temp_stat_identifier is not None:
                    if self.stat_identifier.id_str != temp_stat_identifier.id_str:
                        self.stat_identifier = temp_stat_identifier
                        self._set_user_db_software_id()
                        #logger.debug(f"stat_identifier found!: {temp_stat_identifier}")
                        return True
                    return True
        return False
    # Auto Name sharing ('?' in the peer's station ID; WinSTOP: cli/cli_winstop.py)
    def _send_name_cmd_back(self):
        if getattr(self._connection, 'stat_cfg_borrowed', False):
            return      # remote user linked through: not our station, don't send our name
        if not self.stat_identifier:
            return
        stat_cfg: dict = self._connection.get_stat_cfg
        out = cli_winstop.name_lines(self.stat_identifier, stat_cfg.get('stat_parm_Name', ''),
                                     POPT_CFG.get_guiCFG_qth(), POPT_CFG.get_guiCFG_locator(),
                                     cli_winstop.winstop_cfg(stat_cfg))
        if out:
            self.send_output(out, env_vars=False)

    def _ask_winstop_si(self):
        """ A WinSTOP peer whose name, QTH or locator we lack: '//SI' once (it answers with //NAME ..).
            Instead of #REQUESTNAME:, which WinSTOP does not know. """
        if getattr(self._connection, 'stat_cfg_borrowed', False):
            return
        cfg = cli_winstop.winstop_cfg(self._connection.get_stat_cfg)
        if cli_winstop.needs_si(self.stat_identifier, self._user_db_ent, cfg):
            self.send_output('\r//SI\r', env_vars=False)

    def winstop_si_answer(self) -> str:
        """ Answer to an incoming //SI (cli_cmd_userDB): own name, QTH, locator as //-lines """
        if getattr(self._connection, 'stat_cfg_borrowed', False):
            return ''
        if getattr(self.stat_identifier, 'typ', '') in ('CONVERS', 'BBS'):
            return ''
        stat_cfg: dict = self._connection.get_stat_cfg
        return cli_winstop.si_answer(self.stat_identifier, stat_cfg.get('stat_parm_Name', ''),
                                     POPT_CFG.get_guiCFG_qth(), POPT_CFG.get_guiCFG_locator(),
                                     cli_winstop.winstop_cfg(stat_cfg))
    ###################################
    # Init PoPT Remote (Monitor)
    def _init_popt_remote(self):
        """ Wenn Station Identy empfangen wurde """
        prp = self._prp
        if prp is None:
            # a session without PRP (local link, NET/ROM L4): nothing to start (H48-BBS-6, O2)
            logger.debug("CLI: no PRP on this session, no handshake")
            return
        if not hasattr(prp, 'init_prp_handshake'):
            logger.error("CLI: Attribute Error. Can't get PRP")
            return

        prp.init_prp_handshake(self.stat_identifier)

    # GUI
    def _gui_channel_status_change(self):
        """ S1 U5: the core never calls the GUI; the user interface hears 'channel_changed' (core/ui_port) """
        events = getattr(self._port_handler, 'ui_events', None)
        if events is not None:
            events.publish('channel_changed', what='channel')

    #########################################################
    # CMD exec
    def _find_cmd(self):
        if self._cmd:
            self._env_var_cmd = False
            inp_cmd = str(self._cmd.decode(self._encoding[0], 'ignore'))
            inp_cmd = inp_cmd.replace(' ', '')
            cmds    = self.get_allowed_cmds()
            self._cmd = b''
            # N99: a sysop alias typed as its exact word (any case) wins over a command abbreviation,
            # never over a full command name (TNN 'M' for the mailbox)
            if self._alias_word_wins(inp_cmd):
                ret = self._try_alias(inp_cmd)
                if ret is not None:
                    return ret
            treffer = self.resolve(inp_cmd, cmds)

            # == Keine Treffer
            if not treffer:
                # command alias of the sysop or own PoPT station (user decision N18)
                ret = self._try_alias(inp_cmd)
                if ret is not None:
                    return ret
                # command log: 'denied' = exists but not allowed (the user still sees 'unknown')
                known = self.resolve(inp_cmd, list(self._command_set))
                if len(known) == 1:
                    self._log_cmd(known[0], cmd_log.RES_DENIED)
                else:
                    self._log_cmd(inp_cmd, cmd_log.RES_UNKNOWN)
                return '' if self._quiet_unknown else self._unknown_cmd_text()

            # == Mehrere Treffer
            if len(treffer) > 1:
                self._log_cmd(inp_cmd, cmd_log.RES_AMBIGUOUS)
                return (f"\r # {self._getTabStr_CLI('cmd_not_known')}"
                        f"\r # {(' '.join(treffer))} ?\r")

            cmd = treffer[0]
            self._log_cmd(cmd, cmd_log.RES_OK)
            self.last_cmd = cmd

            # == Ist ausführbar?
            if not callable(self._command_set[cmd][1]):
                return ''

            # == Ausführen!  (actor 'console': audit of settings changed by a CLI command, PRIO 96 9.4)
            with running('console'):
                ret = tuple(self._command_set[cmd])[1]()

            # == Cleanup
            self.new_last_line = b''

            # == Return
            if ret:
                # == Env Vars
                self._env_var_cmd = self._command_set[cmd][3]
                return ret
            return ''

        return ""

    def _log_cmd(self, cmd: str, res: str):
        """ Command log (cli/cli_cmd_log.py). Never stops the command. """
        try:
            meta = self._cmd_meta.get(cmd)
            words = [w.decode(self._encoding[0], 'ignore') if isinstance(w, bytes) else str(w)
                     for w in self._parameter]
            event = cmd_log.make_event(self._connection, self.cli_name, cmd, words, res,
                                       self.is_sysop_auth, meta.log_args if meta else '')
            if self.log_via:
                event['via'] = self.log_via         # e.g. 'converse': a '!' command from the converse (R75 F3)
            cmd_log.emit(event)
        except Exception as ex:
            logger.debug(self._logTag + f"CLI: command log failed: {ex!r}")

    def exec_cmd(self):
        if not self._last_line.endswith(b'\r'):
            self._last_line += b'\r'
        self._input = self._last_line + self._input
        if self._is_prefix():
            return self._find_cmd()
        # Message is for User ( Text , Chat )
        if self.prefix:
            return ''
        self._ss_state = 0  # Reset Side Stop State to default
        # CMD Input for No User Terminals ( Node ... )
        ret = self._find_cmd()
        if self._crone_state_index not in [100] and \
                self.state_index not in [2, 4, 8, 10, 20, 30]:  # Not Quit| 8 = BBS send msg, 10 = APRS Chat, 20 = Game, 30 = FS
            if self.skip_prompt:
                self.skip_prompt = False
            else:
                ret += self.get_ts_prompt()
        return ret

    def _decode_param(self, defaults=None):
        if defaults is None:
            defaults = []
        if type(defaults) is not list:
            defaults = []
        tmp = []
        if not defaults:
            for el in self._parameter:
                tmp.append(el.decode(self._encoding[0], 'ignore').replace('\r', ''))
        else:
            for el in defaults:
                if len(self._parameter) > len(tmp):
                    tmp_parm = self._parameter[len(tmp)].decode(self._encoding[0], 'ignore').replace('\r', '')
                    try:
                        tmp_parm = type(el)(tmp_parm)
                    except ValueError:
                        tmp_parm = el
                else:
                    tmp_parm = el
                tmp.append(tmp_parm)
        self._parameter = list(tmp)
    #########################################################
    # CMD
    def _cmd_connect(self, exclusive=False):
        if self.cli_name in self.ALIAS_ONLY_LINK_TYPES:
            # no C/C! here, even with a right level that allows it (user decision N18/7)
            return '\r # Only local stations\r'
        bad_port = self._bpq_connect_form()
        if bad_port:
            return bad_port
        self._digicall_ssid()
        if not exclusive:
            ret = self._connect_local()
            if ret is not None:
                return ret
        if self.is_unproven_guest():
            return GUEST_NO_RADIO_TEXT
        self._decode_param()
        if not self._parameter:
            return f"\r {self._getTabStr_CLI('cmd_c_noCall')}\r"

        dest_call = str(self._parameter[0]).upper()
        if not call_ok(dest_call) or dest_call in VIA_WORDS:      # 'C VIA ...': no destination (R66 hunt)
            return f"\r {self._getTabStr_CLI('cmd_c_badCall')}\r"

        port_id = -1
        vias = []
        port_tr = False
        if len(self._parameter) > 1:
            if self._parameter[-1].isdigit():
                port_tr = True
                try:
                    port_id = int(self._parameter[-1])
                    if port_id not in self._port_handler.get_all_ports().keys():
                        return f"\r {self._getTabStr_CLI('cmd_c_noPort')}\r"
                except ValueError:
                    return f"\r {self._getTabStr_CLI('cmd_c_badPort')}\r"
            else:
                by_name = self._port_by_name(str(self._parameter[-1]))     # C <call> <port name> (TNN)
                if by_name is not None:
                    port_tr, port_id = True, by_name

            via_params = self._parameter[1:-1] if port_tr else self._parameter[1:]
            words = [part for word in via_params for part in str(word).upper().split(',') if part]
            if words and words[0] in VIA_WORDS:
                words = words[1:]
            # a word that is no call is never dropped: that would connect straight instead of over the digi
            # one VIA only (WEITER_CONNECT.md 2): a second one is no digi call, it is refused like a bad digi
            bad = next((word for word in words if not call_ok(word) or word in VIA_WORDS), None)
            if bad is not None:
                return f"\r *** {self._getTabStr_CLI('cli_c_bad_digi').format(bad[:12])}\r"
            vias = words
        if self._path_len(vias) > MAX_PATH_DIGIS:
            return f"\r *** {self._getTabStr_CLI('cli_c_many_digis').format(MAX_PATH_DIGIS)}\r"

        # R41 3a: a path with a digi twice is refused by the port (DEV-AX25); say so instead of 'Busy'
        dup = self._duplicate_digi(vias)
        if dup:
            return f"\r *** {self._getTabStr_CLI('cli_dup_digi').format(dup)}\r"

        self.cli_conn_cleanup()

        conn = self._port_handler.connection_manager.new_outgoing_connection(
                own_call=self._to_call_str,
                dest_call=dest_call,
                via_calls=vias,
                port_id=port_id,
                link_conn=self._connection,
                exclusive=exclusive
                # link_call=str(self._connection.my_call_str)
            )
        if conn[0]:
            self.change_cli_state(4)
            return conn[1]
        reason = str(conn[1] or '')
        if reason.startswith(ERR_DUP_DIGI):     # the check of the connection manager (DEV-Core), same refusal
            call = reason[len(ERR_DUP_DIGI):].strip()
            if validate_ax25Call(call.upper()):
                return f"\r *** {self._getTabStr_CLI('cli_dup_digi').format(call.upper())}\r"
            return f"\r *** {self._getTabStr_CLI('cli_dup_digi_any')}\r"
        return f'\r*** Link Busy: {conn[1]}\r'

    def _port_by_name(self, word: str):
        """ port id whose name is word (any case), None if none; errors: None (then it is a digi word) """
        try:
            for port_id, port in self._port_handler.get_all_ports().items():
                name = str(getattr(port, 'portname', '') or '')
                if name and name.upper() == word.upper():
                    return port_id
        except Exception as ex:     # noqa: BLE001
            logger.debug(self._logTag + f"C: port names not readable ({type(ex).__name__})")
        return None

    def _path_len(self, vias) -> int:
        """ digis the port would send (our own station in front of a link, AX25Port.outgoing_path) """
        try:
            from ax25.ax25_ports.ax25Port import AX25Port
            return len(AX25Port.outgoing_path(self._connection, list(vias)))
        except Exception:   # noqa: BLE001 - count our own station anyway
            return len(vias) + 1

    def _duplicate_digi(self, vias) -> str:
        """ R41 3a: the first digi twice in the path the port would send (our own station in front for a
            connect on from this connection, AX25Port.outgoing_path), '' if none. Without the check of
            DEV-AX25 (ax25/ax25_l2/ax25_path.py, older base) or on an error: '' (the port refuses itself). """
        try:
            from ax25.ax25_l2.ax25_path import duplicate_digi
            from ax25.ax25_ports.ax25Port import AX25Port
            return str(duplicate_digi(AX25Port.outgoing_path(self._connection, list(vias))) or '')
        except Exception as ex:     # noqa: BLE001 - only the message is lost, the port still refuses
            logger.debug(self._logTag + f"C: digi path check not possible ({type(ex).__name__})")
            return ''

    # ---- local stations and command aliases (user decision N18, KOORDINATION>CLI-22)
    def _local_engine(self):
        """ Routing engine with the host-internal links (DEV-NetRom engine.local_connect /
            local_stations, also without active NET/ROM). None if it has none. """
        getter = getattr(self._port_handler, 'get_routing_engine', None)
        engine = getter() if callable(getter) else None
        if engine is None or not callable(getattr(engine, 'local_connect', None)):
            return None
        return engine

    def _local_stations(self) -> list:
        """ dict(call, alias, cli, hidden, enabled) of the own PoPT stations """
        engine = self._local_engine()
        fnc = getattr(engine, 'local_stations', None)
        if not callable(fnc):
            return []
        try:
            return list(fnc() or [])
        except Exception as ex:
            logger.error(self._logTag + f"local stations: {ex!r}")
            return []

    def _bpq_connect_form(self):
        """ BPQ32 forms of C (user decision 26.12., WEITER_CONNECT 2.4): a last word exactly 'S' is the stay
            flag - taken and dropped (the way back to this node on the target's DISC is how PoPT works anyway);
            a first word of 1-2 digits is the port ('C 1 <call> [digis] [S]') and goes to the end, the PoPT form -
            not when a port ends the line already, and not for a port that is not there but a call (CB '12'); a
            single digit without its port: the answer 'invalid port'. Only exactly 'S' ('S1', 'SS' stay digis /
            calls). Once per command line (the node CLI calls it before its own ways, then the base C). None, or
            the answer for a port that is not there """
        params = self._parameter
        if not params or getattr(self, '_bpq_form_of', None) is params:
            return None
        words = [(p.decode(self._encoding[0], 'ignore') if isinstance(p, bytes) else str(p)).strip()
                 for p in params]
        new = list(params)
        if len(words) >= 2 and words[-1].upper() == 'S':
            new, words = new[:-1], words[:-1]
        if len(words) >= 2 and _port_word(words[0]) and not _port_word(words[-1]):
            # a port at the end too: the PoPT form, the first word is the destination (a CB call '12')
            if int(words[0]) in self._port_handler.get_all_ports().keys():
                new = new[1:] + new[:1]
            elif not call_ok(words[0].upper()):
                return f"\r {self._getTabStr_CLI('cmd_c_noPort')}\r"
            # else: no such port, but a call (CB '12'): the destination as before
        self._parameter = new
        self._bpq_form_of = new
        return None

    def _digicall_ssid(self):
        """ TNN (handbook 1.79mh05, like Flexnet): 'C -12' is 'C <own call>-12' (Audit T10) """
        if not self._parameter:
            return
        first = self._parameter[0]
        word = (first.decode(self._encoding[0], 'ignore') if isinstance(first, bytes) else str(first)).strip()
        if len(word) < 2 or word[0] != '-' or not word[1:].isdigit() or len(word) > 3 or int(word[1:]) > 15:
            return
        ssid = int(word[1:])
        call = str(self._my_call_str).split('-')[0] + (f'-{ssid}' if ssid else '')
        params = list(self._parameter)
        params[0] = call.encode() if isinstance(first, bytes) else call
        self._parameter = params

    def _connect_local(self):
        """ 'C <call|alias>' to an own PoPT station: link inside the host, nothing on the air.
            None = no local target (the normal connect goes on), else the output ('' when linked).
            Frontends (BOX) may override it to refuse the way out. """
        if len(self._parameter) != 1:
            return None
        engine = self._local_engine()
        if engine is None:
            return None
        dest = self._parameter[0]
        if isinstance(dest, bytes):
            dest = dest.decode(self._encoding[0], 'ignore')
        dest = str(dest).replace('\r', '').strip().upper()
        if not dest:
            return None
        try:
            session, err = engine.local_connect(self._connection, dest)
        except Exception as ex:
            logger.error(self._logTag + f"local connect to {dest}: {ex!r}", exc_info=True)
            return None
        if session is None:
            return f'\r{err}\r' if err else None
        # like cli_l4_connect: '*** Connected to ALIAS:CALL' follows from the core
        self.cli_conn_cleanup()
        self.change_cli_state(4)
        return ''

    def _alias_cfg(self) -> dict:
        getter = getattr(POPT_CFG, 'get_cli_alias_cfg', None)
        if not callable(getter):
            return {}
        try:
            return cli_alias.normalize_alias_cfg(getter())
        except Exception as ex:
            logger.error(self._logTag + f"alias config: {ex!r}")
            return {}

    # CLI types without C/C!: the only way to another own station is a sysop alias
    # 'C <station>' (user decision N18/7, KOORDINATION>CLI-25). Factory default: no way out.
    ALIAS_ONLY_LINK_TYPES = (CLI_TYP_BOX,)

    def _alias_word_wins(self, word: str) -> bool:
        """ The word is a command alias of the sysop for this CLI type and no full command name """
        alias = cli_alias.norm_alias(word)
        if not alias or self._alias_running:
            return False
        if cli_alias.check_alias(alias, {k: v[0] for k, v in self._command_set.items()}, self.hidden_cmds()):
            return False
        return bool(cli_alias.expand(self._alias_cfg(), self.cli_name, alias))

    def hidden_cmds(self) -> list:
        """ registered hidden commands (CliCmd.hidden, e.g. CONVERS) """
        return [name for name, meta in self._cmd_meta.items() if getattr(meta, 'hidden', False)]

    def _try_alias(self, word: str):
        """ No command matched the word: 1. command alias of the sysop for this CLI type,
            2. own PoPT station by call or alias (= C <word>, not in ALIAS_ONLY_LINK_TYPES).
            Exact word only. An alias 'C <station>' to an own station is released by the sysop
            and needs no CONNECT right; any other alias line runs with the rights of the user.
            An alias is never expanded again. None = no alias. """
        if self._alias_running:
            return None
        alias_only = self.cli_name in self.ALIAS_ONLY_LINK_TYPES
        expansion = cli_alias.expand(self._alias_cfg(), self.cli_name, word)
        if expansion:
            words = expansion.split(' ')
            enc = self._encoding[0]
            if len(words) == 2 and 'CONNECT'.startswith(words[0].upper()) and self.is_blocked_incoming():
                return '\r # No access\r'       # L12: never a way out for a blocked station
            if len(words) == 2 and 'CONNECT'.startswith(words[0].upper()):
                params = self._parameter
                self._parameter = [words[1].upper().encode(enc, 'ignore')]
                ret = self._connect_local()
                if ret is not None:
                    self._log_cmd('CONNECT', cmd_log.RES_OK)
                    return ret
                self._parameter = params
                if alias_only:
                    return '\r # Only local stations\r'
            elif alias_only and (words[0].upper() == 'C!' or 'CONNECT'.startswith(words[0].upper())):
                # no AX.25 connect (C, C!, CONNECT) from these CLIs, not even through an alias
                return '\r # Only local stations\r'
            self._cmd = words[0].upper().encode(enc, 'ignore')
            self._parameter = [w.encode(enc, 'ignore') for w in words[1:]] + list(self._parameter)
            self._alias_running = True
            try:
                return self._find_cmd()
            finally:
                self._alias_running = False
        if not alias_only and 'CONNECT' in self.get_allowed_cmds():
            params = self._parameter
            self._parameter = [str(word).upper().encode('ASCII', 'ignore')]
            ret = self._connect_local()      # the core decides what a local station is
            if ret is not None:
                self._log_cmd('CONNECT', cmd_log.RES_OK)
                return ret
            self._parameter = params
        return None

    def _mesh_console_ok(self) -> bool:
        """ MESH (sysop mesh chat): SYS login, or the right 'mesh_console' (checked by cli_cmd_mesh) """
        return self._sysop_cmd_ok(CLI_RIGHT_MESH_CONSOLE)

    def _sysop_cmd_ok(self, right: str = '') -> bool:
        """ Sysop command (CLI_SYSOP_ONLY_CMDS): SYS login, or - if the command has one - its own right
            of the call; never for a telnet guest (the call is only claimed). Errors: no access. """
        return self.sysop_right(right)

    def is_unproven_guest(self) -> bool:
        """ Telnet guest (call not proven, KOORDINATION>CLI-55 (A)): never a connect over a port, it
            would send on air under the claimed call. Local stations (local_link) stay allowed.
            TelnetPort sets conn.fixed_rights_level; a port that knows guests (is_guest_user) but
            cannot answer counts as guest. Radio guests (N54) are not affected. """
        conn = self._connection
        level = getattr(conn, 'fixed_rights_level', '')
        if isinstance(level, str) and level:
            return True
        check = getattr(getattr(conn, 'own_port', None), 'is_guest_user', None)
        if not callable(check):
            return False
        try:
            return check(conn) is True
        except Exception as ex:
            logger.error(f'{self._logTag}guest check failed: {ex}')
            return True

    def conn_call_unproven(self) -> bool:
        """ R43 (DEV-AX25 conn.call_unproven = call_by_alias or call_by_reconnect, Security NIT to
            7dd85bd2, MUSS AX25-36): the remote call of this connection was taken over from an alias
            resolution or a '*** reconnected to' line, both text of the other side. Such a call counts
            like a claimed one: no SYS auto login, no CLI right through its right level, no UserDB
            writes (TYP etc.). A connect over a port stays allowed (we called it ourselves).
            Fail closed: an error counts as unproven. """
        try:
            return getattr(self._connection, 'call_unproven', False) is True
        except Exception as ex:     # noqa: BLE001 - a property of the core
            logger.error(f'{self._logTag}call_unproven of the connection: {type(ex).__name__}')
            return True

    def call_unproven(self) -> bool:
        """ U3 / R-M1: the remote call is only claimed (Telnet guest without login, is_unproven_guest):
            nothing of this session goes into the user DB entry of that call (language, paging,
            encoding, station ID; the setters refuse), and no private data of it is shown (APRS
            messages; BBS PN: cliBOX._pn_call). A passed BBS password login of this connection
            proves the call (like cliBOX._pn_call; SECURITY>CLI-8 NIT-1). Fail closed: an error
            counts as unproven. """
        if getattr(self, '_user_login_passed', False) is True:
            return False
        if self.conn_call_unproven():
            return True
        try:
            return self.is_unproven_guest()
        except Exception as ex:
            logger.error(f'{self._logTag}guest check failed: {ex!r}')
            return True

    def is_blocked_incoming(self) -> bool:
        """ L12 (DEV-Rechte): an incoming connection of a blocked station (global block list or
            User-DB 'blocked', base call and SSID) gets no CLI. Own outgoing connections are never
            checked. rights_manager.is_blocked (DEV-UserDB 48044140) if there, else the same two
            sources directly. Errors count as not blocked (logged): access as before. """
        conn = self._connection
        if getattr(conn, 'is_incoming_conn', False) is not True:
            return False
        call = str(getattr(conn, 'to_call_str', '') or '')
        rights = self.rights_manager
        try:
            fnc = getattr(rights, 'is_blocked', None)
            if callable(fnc):
                return bool(fnc(call))
            block_list = [str(c).upper() for c in (rights._global_rights.get('block_list', []) or [])]
            if call.upper() in block_list or call.upper().split('-')[0] in block_list:
                return True
            return bool(rights._get_user_prop(call, 'blocked', False))
        except Exception as ex:
            logger.error(self._logTag + f"block check of {call} failed: {ex!r}")
            return False

    def _cmd_connect_exclusive(self):
        return self._cmd_connect(exclusive=True)

    def _cmd_echo(self):  # Echo
        ret = ''
        for el in self._parameter:
            ret += el.decode(self._encoding[0], self._encoding[1]) + ' '
        self.skip_prompt = True
        return ret[:-1] + '\r'

    def _cmd_q(self):  # Quit
        self.cli_conn_cleanup()
        conn_dauer = get_time_delta(self.time_start)
        ret = f"\r # {self._getTabStr_CLI('time_connected')}: {conn_dauer}\r\r"
        ret += self.load_station_text('btx') + '\r'
        self.send_output(ret, env_vars=True)
        self._crone_state_index = 100  # Quit State
        return ''

    def _cmd_ch(self):
        if not self._parameter:
            return self._getTabStr_CLI('ch_cmd_param_error') + '\r'

        if len(self._parameter) > 1:
            param = [self._parameter[0], b' '.join(self._parameter[1:])]
        else:
            param: b'' = self._parameter[0]
            param = param.split(b' ', maxsplit=1)
        if len(param) < 2:
            return self._getTabStr_CLI('ch_cmd_param_error') + '\r'
        if len(param[1]) > TALK_MAX:        # like TALK (help talk: one line at most 200 characters)
            return f'\r # Too long (max. {TALK_MAX} characters)\r'
        try:
            ch_id = int(param[0].strip())
        except ValueError:
            return self._getTabStr_CLI('ch_cmd_param_error') + '\r'

        all_conn = self._port_handler.get_all_connections()
        if ch_id not in all_conn:
            return self._getTabStr_CLI('ch_cmd_empty_ch') + '\r'
        if ch_id == self._connection.ch_index:
            return self._getTabStr_CLI('ch_cmd_own_ch') + '\r'

        to_conn = all_conn[ch_id]
        head = f'CH {self._connection.ch_index} ({self._connection.to_call_str}): '
        offer = getattr(getattr(to_conn, 'cli', None), 'offer_notice', None)
        if callable(offer):
            # a user CLI: only in its command state, never in the middle of an input (PRIO 79 C1)
            if not offer(head + param[1].decode(self._encoding[0], 'ignore')):
                return f'\r # {to_conn.to_call_str} can not get messages now\r'
        else:
            # no CLI on that channel (e.g. a terminal connection of the operator): as before
            send_cli(to_conn, b'\r' + head.encode('UTF-8', 'ignore') + param[1] + b'\r', use_prp=True)
        return self._getTabStr_CLI('ch_cmd_send').format(ch_id, to_conn.to_call_str)

    def _cmd_bell(self):
        if not self._connection.noty_bell:
            self._connection.noty_bell = True
            msg = b' '.join(self._parameter)
            msg = msg.decode(self._encoding[0], self._encoding[1])
            self._port_handler.api.set_noty_bell_PH(self._connection.ch_index, msg)
            return f'\r # {self._getTabStr_CLI("cmd_bell")}\r'
        return f'\r # {self._getTabStr_CLI("cmd_bell_again")}\r'

    def _cmd_conv(self):
        # CONV C/H/R/S: sysop commands of the converse host links (cli_cmd_conv.py)
        conv_cmds = getattr(self, '_conv_cmds', None)
        if conv_cmds is None:
            conv_cmds = self._conv_cmds = CliCmdConv(self)
        args = conv_cmds._args()
        sub = conv_cmds.sub_of(args)
        if sub:
            return conv_cmds.cmd_sub(sub, args)
        if conv_cmds.is_online(args):
            return conv_cmds.online()
        channel = conv_cmds.channel_of(args)
        self.cli_conn_cleanup()
        self.skip_prompt = True
        rest, self._cmd_rest = self._cmd_rest, b''
        # channel None = default; LocalConverse checks 0..32767, else 0 like TNN (DEV-Converse 3f20d614)
        entered = self._connection.enter_converse_cli() if channel is None else \
            self._connection.enter_converse_cli(channel=channel)
        if entered is False:
            # e.g. NET/ROM L4 sessions: no converse there (yet) - say so instead of silence
            self.skip_prompt = False
            return '\r # Converse is not available on this connection\r'
        # rest of the frame (TNN host link: '/\xff\x80HOST ...' right after 'convers'): unchanged to
        # the new CLI (ConverseLinkCLI / ConverseCLI), nothing lost, no echo
        new_cli = getattr(self._connection, 'cli', None)
        if rest and new_cli is not None and new_cli is not self:
            new_cli.cli_exec(rest)
        return ''

    # RTT CMD
    def _cmd_rtt(self):
        """ Response executed in self._StrCommands """
        rtt_timer = str(datetime.now().strftime('%H:%M:%S.%f'))
        self.skip_prompt = True
        self.rtt_active  = True

        return f"//E #RTT#{rtt_timer[:-3]}\r"

    # PoPT Remote Monitor
    """
    def _cmd_set_gui_remote_mon(self):
        remote_monitor_conf = getNew_remote_mon_cfg()
        remote_monitor_conf['gui_mon']  = True
        remote_monitor_conf['mon_port'] = 0
        self._connection.set_remote_mon(remote_monitor_conf)
    """

    ##############################################
    def cli_exec(self, inp=b''):
        """ Exec on RX """
        # GCV-67 (zeilenende.md rule 4): a CR LF / LF CR cut by the frame border is ONE line end in every state -
        # the line ran at its CR, the LF starting the next frame is dropped (before: an empty line, e.g. one more
        # Return at the side stop, an empty title or line in a mail)
        data, self._rx_eol_open = eol_border(self.__dict__.get('_rx_eol_open'), inp)
        self._telnet_line_mark(inp)
        if inp and not data:
            return
        self._charset_feed(data)
        self._feed_banner(data)
        self._exec_frame(data)

    def _telnet_line_mark(self, inp):
        """ R83-1 C10: on a Telnet port an input that ended with CR / LF - the client has moved to a new line
            itself (cli_send.FRESH_LINE); AX.25 unchanged. Never raises """
        try:
            port = getattr(self._connection, 'own_port', None)
            if str(getattr(port, 'port_kind', '') or '').upper() != 'TELNET' or not inp:
                return
            setattr(self._connection, FRESH_LINE, bytes(inp[-1:]) in (b'\r', b'\n'))
        except (AttributeError, TypeError) as ex:     # a connection without the attributes: nothing changes
            logger.debug(f'CLI: telnet line mark: {ex!r}')

    def _exec_frame(self, data: bytes):
        """ one frame (or the rest of one, GCV-78) to the CLI in its state now """
        if self._prefix_lines(data):
            return
        if self._line_state_lines(data):
            return
        if not self._splits_frame(data):
            # a dialog started by a line before (SYS, connect ...) gets a held start of a line too
            data, self._node_line_buf, self._node_line_drop = self._node_line_buf + data, b'', False
            self._exec_input(data)
            return
        data = self._complete_lines(data)
        if not data:
            return
        # TN83-4 (Telnet hunt R83): an empty line in a frame is an input like an empty line in a frame of its own
        # (the prompt; in state 4 the cancel of the connect) - before it was skipped, and whether a relayed empty
        # line got its prompt depended on where the link cut the frames
        lines = split_frame_lines(data, keep_empty=True)
        if not lines:
            self._exec_input(data)
            return
        # PRIO 25 (TNN): several lines in one frame run line by line, in order
        for nr, (line, rest) in enumerate(lines):
            if nr >= self.max_frame_lines:
                logger.debug(self._logTag + f"CLI: more than {self.max_frame_lines} lines in a frame, rest dropped")
                self.send_output(f'\r # Max. {self.max_frame_lines} lines per frame\r', env_vars=False)
                return
            # CR, LF and CRLF alike: the command sees one CR (a CRLF client was 'unknown command')
            line = line.rstrip(b'\r\n') + b'\r' if line[-1:] in (b'\r', b'\n') else line
            if self.state_index == 4 and line.strip():
                self._cancel_setup_and_run(line)
            else:
                self._exec_input(line)      # an empty line in state 4: the plain cancel of _s4, as if alone
            new_cli = getattr(self._connection, 'cli', self)
            if self.state_index == 4 and self._crone_state_index != 100 and new_cli is self:
                continue            # 'C ...' set up: the next line of the frame cancels it (TNN)
            if new_cli is not self or self._crone_state_index == 100 or self.state_index != 1:
                rest, self._node_line_buf = rest + self._node_line_buf, b''     # a held start of a line goes along
            if new_cli is not self and new_cli is not None:
                # e.g. CONV: the rest of the frame belongs to the new CLI, unchanged
                if rest:
                    new_cli.cli_exec(rest)
                return
            if self._crone_state_index == 100 or self.state_index != 1:
                # quit, blocked, or a dialog started (SYS login, connect ...): the rest unchanged to
                # the dialog in one piece, as before; never more commands
                if rest and self._crone_state_index != 100 and self.state_index not in (4, 5):
                    self._exec_input(rest)
                return
            if rest and self._frame_whole(rest):
                self._exec_input(rest)      # e.g. BOX: the line started a forward - the rest in one piece
                return

    def _complete_lines(self, data: bytes) -> bytes:
        """ NODE like TNN (TEST03 22.12.): a line runs only with its end of line; a piece without one waits
            for the rest (before: every frame of a line longer than the paclen ran on its own - 'TI' plus
            3000 chars gave the time and 11 times 'Invalid command'). BS/DEL edit the line. A line longer
            than CLI_MAX_LINE_LEN is refused once and dropped up to its end of line. Returns the complete
            lines, b'' if none yet. """
        if self._node_line_drop:
            eol = min([i for i in (data.find(b'\r'), data.find(b'\n')) if i >= 0] or [-1])
            if eol < 0:
                return b''
            self._node_line_drop = False
            data = data[eol + 1:]
        data = self._node_line_buf + data
        self._node_line_buf = b''
        cut = max(data.rfind(b'\r'), data.rfind(b'\n')) + 1
        complete, tail = edit_line_bytes(data[:cut]), data[cut:]
        too_long = len(tail) > CLI_MAX_LINE_LEN or any(len(line) > CLI_MAX_LINE_LEN
                                                        for line in complete.replace(b'\n', b'\r').split(b'\r'))
        if too_long:
            # the whole input of this call goes; a tail without end of line is dropped up to its end
            self._node_line_drop = len(tail) > CLI_MAX_LINE_LEN
            self.send_output(f'\r # {self._getTabStr_CLI("cli_line_too_long")}\r' + self.get_ts_prompt(),
                             env_vars=False)
            return b''
        self._node_line_buf = tail
        return complete

    def _splits_frame(self, data: bytes = b'') -> bool:
        """ Line by line only for a CLI without prefix that allows it, in the command state (1) and while an
            onward connect is set up (4): TNN waits for the end of line there too """
        return (self.split_frame_lines and not self.prefix and self.state_index in self.split_frame_states
                and not self._frame_whole(data))

    def _frame_whole(self, data: bytes) -> bool:
        """ True: this input goes to the state in one piece, never line by line (BOX: forward partner, FWDNEG);
            asked again before each further line of a frame with the rest """
        return False

    def _line_states(self) -> tuple:
        """ GCV-78: the states in which every line of a frame is one input of its own: ACHAT (every typed line is one
            APRS message, achat.txt; '//Q' ends the chat) """
        chat = getattr(self, '_aprs_chat_cmds', None)
        return (chat.own_state_id,) if chat is not None else ()

    def _line_state_lines(self, data: bytes) -> bool:
        """ GCV-78 (TESTWACHE>CORE-19, rest of GCV-44/48): in a line state (_line_states) the lines of one frame run
            one by one - 'hallo' CR '//Q' CR was one message 'hallo //Q', the chat went on. Rule of 6c7094bdb: a
            half line waits for its end (over the frame border), at most max_frame_lines lines per frame, empty
            lines left out. A line that leaves the state (//Q) gives the rest of the frame to the state then (the
            command state takes it line by line again). False: no line state, as before """
        if self.state_index not in self._line_states():
            return False
        state = self.state_index
        data = self._complete_lines(data)
        if not data:
            return True
        for nr, (line, rest) in enumerate(split_frame_lines(data)):
            if nr >= self.max_frame_lines:
                logger.debug(self._logTag + f"CLI: more than {self.max_frame_lines} lines in a frame, rest dropped")
                self.send_output(f'\r # Max. {self.max_frame_lines} lines per frame\r', env_vars=False)
                return True
            self._exec_input(line)
            new_cli = getattr(self._connection, 'cli', self)
            if new_cli is not self:
                if rest and new_cli is not None:
                    new_cli.cli_exec(rest)
                return True
            if self._crone_state_index == 100:
                return True
            if self.state_index != state:
                if rest:
                    self._exec_frame(rest)
                return True
        return True

    def _prefix_lines(self, data: bytes) -> bool:
        """ GCV-48 (KOORDINATION>CORE-284): a '//' CLI (user, sysop) in the command state runs every line of a
            frame - '//NAME x' '//QTH y' '//LOC z' in one frame (PoPT's own //SI answer is such a frame) stored
            the name only. Lines without the prefix are QSO text as before. A line that starts a dialog or
            another CLI gets the rest of the frame unchanged, as the NODE does. False: one line only, as before """
        if self.prefix != b'//' or self.state_index != 1:
            return False
        lines = split_frame_lines(data)
        if len(lines) < 2 or not any(line.startswith(self.prefix) for line, _rest in lines):
            return False
        for line, rest in lines:
            self._exec_input(line)
            new_cli = getattr(self._connection, 'cli', self)
            if new_cli is not self:
                if rest and new_cli is not None:
                    new_cli.cli_exec(rest)
                return True
            if self._crone_state_index == 100 or self.state_index != 1:
                if rest and self._crone_state_index != 100:
                    self._exec_input(rest)
                return True
        return True

    def _cancel_setup_and_run(self, line: bytes):
        """ NODE like TNN (TEST03 22.12., mitschnitte/tnn03_connect_pending*): a line while the onward connect
            is set up cancels it without a word and then runs as a command line - TI, MH, a new C, B logs out;
            an unknown word gives only the prompt. An empty line is the plain cancel of _s4. """
        if self._connection.LINK_Connection:
            self._connection.link_disco()
        self.change_cli_state(1)
        self._quiet_unknown = True
        try:
            self._exec_input(line)
        finally:
            self._quiet_unknown = False

    def _charset_feed(self, data: bytes):
        """ GCV-55 / GCV-64: the first umlauts of the station show its charset (fnc/charset_detect: UTF-8, CP437 or
            Latin-1, only on a clear finding). The session takes it at once (this frame is read with it already);
            the user DB entry too, unless the value was set by hand, is an old own value (src '' and not the
            class default) or the call is only claimed. Unclear: nothing changes. A change goes as a short note to
            the main window. Never raises: the command runs anyway. """
        try:
            if self._charset_detect.done or is_manual(getattr(self, '_connection', None)):
                return                  # R83-1 B6: a hand choice of the channel: no automatic change
            found = self._charset_detect.feed(data)
            if found is None:
                return
            ent = self._user_db_ent
            if ent is not None:
                src = str(getattr(ent, 'encoding_src', '') or '')
                if not charset_may_change(src, ent.Encoding):
                    return
            if charset_norm(self._encoding[0]) != charset_norm(found):
                self._encoding = found, self._encoding[1]
            if ent is None or self.call_unproven():
                return
            res = decide(src, ent.Encoding, found)
            if res is None:
                return
            changed = charset_norm(ent.Encoding) != charset_norm(res[0])
            ent.Encoding, ent.encoding_src = res
            if changed:
                events = getattr(self._port_handler, 'ui_events', None)
                if events is not None:
                    events.publish('charset_auto', call=str(self._to_call_str), enc=str(res[0]))
        except Exception as ex:     # noqa: BLE001  only the charset: the input is handled anyway
            logger.error(f'{self._logTag}charset detection: {ex!r}')

    def _exec_input(self, data: bytes):
        self._raw_input = bytes(data)
        ret = self._StateManager.state_exec()
        if ret:
            self.send_output(ret, env_vars=False)

    def cli_cron(self):
        """ Global Crone Tasks """
        self._ansi_probe_cron()
        if not self._connection.is_link:
            self.cli_state_crone()
        self._game_cmds.cron()
        tnn = getattr(self, '_tnn_cmds', None)          # NODE: TALK mode timeout
        if tnn is not None:
            tnn.cron()
        self._diag_cmds.cron()                          # DUMP: the table when it is ready
        self._user_db_cmds.cron()                       # UDB GET: start the transfer of a built file (S3f)
        self._flush_notices()

    ########################################################
    # == Lines from other users (TALK, CH, game lobby)
    def offer_notice(self, text) -> bool:
        """ Safe delivery of one line from another user into this CLI connection (PRIO 79 C1).
            Sent at once in the command state, else kept (at most NOTICE_QUEUE_MAX lines, older
            ones dropped) and sent by the cron before the next prompt in the command state; never
            in the middle of an input (mail, file transfer, login, converse, game table ...).
            False: not deliverable (no user CLI, outgoing connection, quitting, empty line). """
        line = clean_notice(text)
        if not line or not self._notice_target_ok():
            return False
        with self._notice_lock:
            self._notices.append(line)
        self._flush_notices()
        return True

    def _notice_target_ok(self) -> bool:
        """ A user CLI that is active on its connection and serves an incoming user """
        return (self.cli_name in NOTICE_CLI_TYPES
                and self._crone_state_index != 100
                and getattr(self._connection, 'cli', self) is self
                and not self._is_outgoing())

    def _notice_free(self) -> bool:
        """ Command state, no prefix (operator chat), not linked through to another station """
        return (self.state_index in self.notice_states and not self.prefix
                and not getattr(self._connection, 'is_link', False)
                and not getattr(self._connection, 'LINK_Connection', None))

    def _flush_notices(self):
        if not self._notices:
            return
        if not self._notice_target_ok():
            with self._notice_lock:
                self._notices.clear()
            return
        if not self._notice_free():
            return
        with self._notice_lock:
            lines = list(self._notices)
            self._notices.clear()
        out = '\r' + '\r'.join(lines)
        # a prompt only in the command state (not in a talk: the user is typing lines, no commands)
        out += self.get_ts_prompt() if self.cli_name != CLI_TYP_SYSOP and self.state_index == 1 else '\r'
        self.send_output(out, env_vars=False)       # never expand $variables of another user

    def cli_state_crone(self):
        """ State Crone Tasks """
        ret = self._cron_state_exec[self._crone_state_index]()
        if ret:
            self.send_output(ret, env_vars=False)

    ########################################################
    # == Helper
    def cli_conn_cleanup(self):
        # ====== APRS Chat
        self._aprs_chat_cmds.aprs_chat_cleanup()
        # ====== CLI Monitor
        self._CliMonitor.cleanup()
        # ====== Games (seat is kept for a while, see GameManager.GRACE)
        self._game_cmds.cleanup()
        # ====== File area (FS)
        self._share_cmds.cleanup()
        # ====== DUMP still running: not sent
        self._diag_cmds.cleanup()

    ########################################################
    # States
    def _s0(self):  # C-Text
        # An auto login prepared while the connection still looked outgoing (direction set late)
        # must not stay: it would block a manual SYS and could answer later (review R19).
        if self._sys_login is not None and not self._auto_login_allowed():
            self._sys_login = None
        ret = self._get_own_identy_str() + '\r'
        ret += self._c_text

        # ====== Blocked station (global block list or User-DB): no C-text, disconnect (L12).
        # State 5 (nothing) first: until the send buffer is empty and the link is down, no input
        # of the station runs (review R19 MUSS 2).
        if self.is_blocked_incoming():
            self.change_cli_state(5)
            self.send_output(BLOCKED_TEXT, env_vars=False)
            self._crone_state_index = 100  # Quit State
            return ''
        self.change_cli_state(1)

        ret += self._aprs_chat_cmds.aprs_cText_noty()
        if self.cli_name != CLI_TYP_SYSOP:
            ret += '\r'
            ret += self.get_ts_prompt()
        self.send_output(ret, env_vars=True)
        return ''

    def _s1(self):
        # print("CMD-Handler S1")
        # if not self.stat_identifier:
        self._software_identifier()
        if self.ansi_probe_line(self._raw_input):          # R83-2 D5: the answer to ANSI ON, never a command
            self._last_line = b''
            return ''
        if not self.prefix and self._is_outgoing():
            # B-0564 (KOORDINATION>CORE-127): on a link we called, a CLI without prefix (NODE, BOX ...) takes the
            # other side's lines as text, like TNN or a terminal: its prompt, C-text or 'Invalid command' are no
            # commands here. Before, two NODE CLIs answered each other without end (link full). The station ID is
            # still read above; our own operator types on the TX side, not through this handler
            self._last_line = b''
            return ''
        """
        BBS / evtl. NODE, MCAST
        if any((
                self.stat_identifier.typ in ['BBS', 'NODE'],
                self._user_db_ent.TYP in NO_REMOTE_STATION_TYPE,
                self._connection.bbs_connection,
        )):
            return 
        """
        ########################
        # Check String Commands
        str_cmd_ret = self._StrCommands.exec_str_cmd(self._last_line + self._raw_input)
        if str_cmd_ret:
            self.send_output(str_cmd_ret, env_vars=False)
            self._last_line    = b''
            self.new_last_line = b''
            return ''
        ########################
        # Check Abort Cmd
        if self._check_abort_cmd():
            return ''
        self._input = self._raw_input               # TODO Cleanup this VAR mess
        self.send_output(self.exec_cmd(), self._env_var_cmd)
        self._last_line = self.new_last_line        # TODO Cleanup this VAR mess
        return ''

    def _s2(self):
        """ Do nothing / No Remote"""
        """ !!! Override in NODECLI"""
        return ""

    def _s3(self):
        """ Sys Login """
        if self._sys_login is None:
            self.change_cli_state(1)
            return ""

        inp = self._raw_input.decode(self._encoding[0], 'ignore')
        if 'OK\r' in inp or is_login_ok(inp, self._to_call_str, self._login_ok_text()):  # BPQ
            del self._sys_login
            self._sys_login = None
            # print("END")
            self.sysop_priv = True
            self._gui_channel_status_change()

            self.change_cli_state(1)
            return ''
        res = self._sys_login.step(inp)
        if not res:
            if self._sys_login.fail_counter > 1:
                del self._sys_login
                self._sys_login = None
                # print("Priv: Failed !")
                logger.warning("Priv: Failed !")
                self._gui_channel_status_change()

                self.change_cli_state(1)
            return ""
        if self._sys_login.attempt_count == self._sys_login.attempts and not self._sys_login.wait_ok:
            del self._sys_login
            self._sys_login = None
            # print("END")
            self.sysop_priv = True
            self._gui_channel_status_change()

            self.change_cli_state(1)
        return res

    def _s4(self):
        """ try to connect other Station ( C CMD ) """
        if self._connection.LINK_Connection:
            # print(f'CLI LinkDisco : {self._connection.uid}')
            self._connection.link_disco()
        self.change_cli_state(1)
        return self.get_ts_prompt()

    @staticmethod
    def _s5():
        """ Do nothing / No Remote"""
        return ""

    def _is_outgoing(self) -> bool:
        """ Read at run time: NET/ROM L4 sessions get their direction only after the CLI was built. """
        return getattr(self._connection, 'is_incoming_conn', True) is False

    def _s6(self):
        """ Auto Sys Login """
        if self._sys_login is not None and not self._auto_login_allowed():
            # Incoming connection (review R18 M3b): never answer, no MD5 oracle / relay login.
            # Normal start with C-text instead (state 0).
            self._sys_login = None
            self.change_cli_state(0)
            return self._StateManager.state_exec()
        if self._sys_login is None:
            # print(1)
            self.change_cli_state(1)
            return ""
        legacy_until = getattr(self, '_legacy_auto_until', None)
        if legacy_until is not None and (time.monotonic() > legacy_until or self._legacy_user_sent()):
            # U-2: the old prompt came too late (or never), or the user sent text meanwhile (the partner may
            # be another station now): no answer, no new try on this connection
            self._sys_login = None
            self._legacy_auto_until = None
            logger.warning(self._logTag + "Priv: Failed ! (old PoPT prompt: none in time)")
            self._legacy_auto_failed()
            self._gui_channel_status_change()
            self.change_cli_state(1)
            return ''

        inp = self._raw_input.decode(self._encoding[0], 'ignore')
        if 'OK\r' in inp or is_login_ok(inp, self._to_call_str, self._login_ok_text()):  # BPQ
            del self._sys_login
            self._sys_login = None
            # print("END")
            self._auto_login_done()
            self._gui_channel_status_change()

            self.change_cli_state(1)
            return ''
        res = self._sys_login.step(inp)
        if not res:

            limit = BaycomLogin.MAX_WAIT_BLOCKS if legacy_until is None else LEGACY_AUTO_WAIT_BLOCKS
            if self._sys_login.fail_counter >= limit:
                del self._sys_login
                self._sys_login = None
                # print("Priv: Failed !")
                logger.warning(self._logTag + "Priv: Failed !")
                if legacy_until is not None:
                    self._legacy_auto_until = None
                    self._legacy_auto_failed()
                self._gui_channel_status_change()

                self.change_cli_state(1)

            # print("----")
            # self._sys_login.attempts += 1
            return ""
        if self._sys_login.attempt_count == self._sys_login.attempts and not self._sys_login.wait_ok:
            del self._sys_login
            self._sys_login = None
            # print("END")
            self._auto_login_done()
            self._gui_channel_status_change()

            self.change_cli_state(1)
        return res

    def _s7(self):
        """ Side Stop / Paging"""
        if not self._raw_input:
            return
        if self._check_abort_cmd():
            self.change_cli_state(1)
            return
        if self._tx_buffer.is_empty:
            logger.warning(self._logTag + f"CLI: _s7: No tx_buffer but in S7 !!")
            self.change_cli_state(1)
            return
        if not self.cli_sidestop:
            logger.warning(self._logTag + f"CLI: _s7: No UserOpt but in S7 !!")
            self.change_cli_state(1)
            return
        eol = find_eol(self._raw_input)
        if self._raw_input in eol:
            self._send_out_sidestop(self._tx_buffer.buffer_get)
            return
        if not self._raw_input.replace(eol, b''):
            # GCV-43: Returns only, several in one frame (a terminal that joins the lines): one page each
            # (op.txt "Return = nächste Seite") - they ran as an empty command before, the rest was dropped
            for _ret in range(self._raw_input.count(eol)):
                if self.state_index != 7 or self._tx_buffer.is_empty:
                    break
                self._send_out_sidestop(self._tx_buffer.buffer_get)
            return
        if self._ss_state == 0:
            if self._raw_input.upper() == b'A' + eol:
                self._tx_buffer.buffer_clear()
                self.send_prompt()
                self.change_cli_state(1)
                return
            if self._raw_input.upper() == b'O' + eol:
                send_cli(self._connection, self._tx_buffer.buffer_get, use_prp=True)
                self._tx_buffer.buffer_clear()
                self.change_cli_state(1)
                return
        if self._ss_state == 1:
            if self._raw_input.upper() == b'A' + eol:
                self._tx_buffer.buffer_clear()
                self.send_prompt()
                self.change_cli_state(1)
                return

            if self._raw_input.upper().startswith(b'R'):
                self._run_at_the_stop()
                return
        # NB12.01: any other input (MH, SYS ...) was swallowed - it ends the page stop (the rest is dropped) and
        # runs as a command, as R <nr> does
        self._run_at_the_stop()

    def _run_at_the_stop(self):
        """ the page stop ends (the rest of the output dropped), the input runs as a command """
        self._tx_buffer.buffer_clear()
        self.change_cli_state(1)
        self._last_line = b''
        self._input = self._raw_input
        self.send_output(self.exec_cmd(), env_vars=False)
        self._last_line = self.new_last_line

    ########################################################
    # Crone States (called fm tasker)
    @staticmethod
    def _cron_s0():
        """ Dummy for doing nothing """
        return ''

    def _cron_s_quit(self):
        quit_connection(self._connection)

