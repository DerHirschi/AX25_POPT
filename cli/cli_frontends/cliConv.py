from cfg.logger_config import logger
from cli.LocalConverse import LocalConverse
from cli import cli_alias
from cli import cli_cmd_log as cmd_log
from cfg.constant import CLI_TYP_SYSOP, CLI_TYP_CONVERSE
from cli.cli_main.cliMain import DefaultCLI, quit_connection
from fnc.str_fnc import get_time_delta
from fnc.line_end import to_cr

# Longest input line; a longer line without CR is passed on in parts (TNN: 2000)
CONV_MAX_LINE = 2000

# '!<command>': a node command from the converse (TNN; R75 converse interop F3, KOORDINATION>TNC-35/36,
# SECURITY>TNC-10). Allowlist of the command names AFTER resolve(): only commands that show something and
# open no dialog or other CLI state; a command without an entry stays closed. The node CLI still checks
# the rights of each command and its arguments as always.
NODE_PREFIX = b'!'
NODE_CMDS_OK = frozenset((
    'PORT', 'LCSTATUS', 'MH', 'LMH', 'AXIP', 'DXLIST', 'CHIST', 'ATR', 'PATH', 'PSTAT', 'BWSTAT', 'CSTAT', 'WX',
    'INFO', 'LINFO', 'NEWS', 'POPT', 'VERSION', 'HELP', '?', 'USER', 'UDB', 'NAME', 'QTH', 'LOC', 'ZIP', 'CITY',
    'LOCATOR', 'WEB', 'EMAIL', 'PRMAIL', 'PERSONAL', 'TEL', 'BIRTHDAY', 'GEB', 'SI', 'LANG', 'UMLAUT', 'ENCODER',
    'ANSI',         # R83-2 D5: like LANG
    'NODES', 'DEST', 'ROUTES', 'LINKS', 'L3MHEARD', 'TIME', 'STAT', 'CH', 'RTT', 'BELL', 'AMSGS', 'FS', 'MESH',
    'IPROUTE', 'ARP', 'IPADDR', 'IPSTAT',
))
# connect: first a clean logout from the converse (like /quit), then the connect in the node CLI
NODE_CMDS_CONNECT = frozenset(('CONNECT', 'C!'))


class ConverseCLI(DefaultCLI):
    cli_name = CLI_TYP_CONVERSE  # Name der CLI
    service_cli = False
    prefix = b'/'  # Kommando-Suffix
    sw_id = 'PoPT-Conv'
    can_sidestop = False
    _kicked = False         # set by converse_kicked() (any thread), handled by cli_cron (tasker)

    def __init__(self, connection, channel=None):
        self._line_buf = b''    # incomplete input line (frames end anywhere)
        self._left     = False  # left the converse (quit, refused login)
        self._login_ch = self._channel_arg(channel)
        super().__init__(connection)
        self._converse: LocalConverse = self._port_handler.get_loConverse()
        self._current_channel_id      = 0  # Standardkanal
        ##########
        self._prev_cli = connection.cli
        # A blocked station (L12) never gets into the converse, not as user and not as host link:
        # _s0 disconnects it; checked before the login (review hint CLI>CONVERSE-10)
        self._blocked = self.is_blocked_incoming()
        # A configured host partner (Ping-Pong link) gets the link CLI instead: no C-text, no login
        if not self._blocked and self._converse.accept_host_link(connection):
            self._left = True
            return
        self._connection.cli_type = str(self.cli_name)
        self._port_handler.connection_manager.update_conn_history(connection, disco=False, inter_connect=True)

        # C-Text
        self._s0()
        if not self._blocked:
            self._add_to_converse()

    def init(self):
        """ No command table: every line goes to the converse engine (_s1), which resolves the TNN
        commands (/help, /list, /who, /quit, ...) and their abbreviations itself; its help pages are
        data/help/<lang>/converse/. The old table L/U/H/Q was never reached by input (gap audit R42,
        KOORDINATION>CONVERSE-39, with DEV-CLI). """
        self._command_set = {}

    @staticmethod
    def _channel_arg(channel) -> int:
        """ CONV <channel>: 0..32767, anything else is the default channel 0 (like TNN nxtlong) """
        if isinstance(channel, bool):
            return 0
        try:
            number = int(channel)
        except (TypeError, ValueError):
            return 0
        return number if 0 <= number <= 32767 else 0

    def has_left(self) -> bool:
        """ True after quit or a refused login: no longer the CLI of the connection """
        return self._left

    def _engine_cmd(self, line: bytes):
        if not self._converse.on_line(self._connection, line):
            self._leave_converse(logout=False)
        return ''

    def _sysop_login(self) -> bool:
        """ Converse operator rights only for a node sysop logged in with SYS (TNN issyso()).
        is_sysop_auth is a property and also covers the routing right (DEV-CLI/DEV-Rechte):
        not for the converse. is_sysop_login (DEV-CLI) when present, else the SYS login itself. """
        try:
            if hasattr(type(self), 'is_sysop_login'):
                return self.is_sysop_login is True
            return getattr(self._BaycomAuth_srv, 'is_auth', False) is True
        except Exception:
            return False

    def _call_proven(self) -> bool:
        """ May the converse admin list apply to this call (SECURITY>CONVERSE-12 MUSS 1)? Not for a telnet
        guest (call only claimed) nor a call taken from an alias, a reconnect or a 'connected to' line
        (call_by_line; SECURITY>CONVERSE-13 NIT: also checked here, should such a way ever lead into the
        converse). Fail closed. """
        try:
            if getattr(self._connection, 'call_by_line', False) is True:
                return False
            return self.is_unproven_guest() is False and self.conn_call_unproven() is False
        except Exception:
            return False        # fail closed: a check that breaks gives no admin rights

    def _lang_index(self) -> int:
        """ Language of the user for the converse /help (User-DB), English if unknown """
        try:
            return int(self.cli_lang)
        except Exception:
            return 1

    def _add_to_converse(self):
        """ Login; refused (e.g. double login) -> back to the previous CLI """
        ok = self._converse.add_participant(self._connection,
                                            channel=self._login_ch,
                                            encoding=self.cli_encoding[0],
                                            sysop=self._sysop_login(),
                                            lang=self._lang_index(),
                                            may_admin=self._call_proven())
        if ok is False:
            self._leave_converse(logout=False)

    def _remove_fm_converse(self):
        self._converse.remove_participant(self._connection)

    def _remove_from_channel(self):
        """Entfernt die Verbindung aus einem Kanal"""
        self._converse.remove_participant(self._connection)

    def _cmd_q(self):
        """Beendet die Verbindung"""
        self._leave_converse()
        return ''

    def _leave_converse(self, logout=True, prompt=True):
        """ Back to the previous CLI (after /quit, /bye, /leave of the last channel; prompt=False: a '!'
            command runs there next) """
        self._left = True
        self._port_handler.connection_manager.update_conn_history(self._connection, disco=True, inter_connect=True)
        if logout:
            self._remove_fm_converse()
        self._connection.cli      = self._prev_cli
        self._connection.cli_type = str(self._prev_cli.cli_name)

        conn_dauer = get_time_delta(self.time_start)
        ret = f"\r*** {self._getTabStr_CLI('time_connected')}: {conn_dauer}\r"
        ret += "*** Converse session terminated.\r\r"
        self.send_output(ret, env_vars=True)
        if prompt and not self._connection.cli_type == CLI_TYP_SYSOP:
            self._connection.cli.send_prompt()

    #######################################################
    def cli_conn_cleanup(self):
        self._remove_fm_converse()

    ######################################
    def _s0(self):  # C-Text
        # ====== Blocked station: out of the converse, state 5 (no input runs), disconnect
        # (L12, review R19 MUSS 2)
        if getattr(self, '_blocked', False) or self.is_blocked_incoming():
            self._blocked = True
            self.change_cli_state(5)
            self._remove_fm_converse()
            self._crone_state_index = 100  # Quit State
            return ''
        #self._state_index = 1
        self.change_cli_state(1)
        #ret = self._send_sw_id()
        ret = "\r*** Looking up Converse-Mode\r"

        self.send_output(ret, env_vars=True)
        return ''

    def _s1(self):
        """Hauptstatus für Eingabeverarbeitung"""
        if self._left:
            # Still set as CLI after leaving (e.g. by an older enter_converse_cli()): hand back
            self._connection.cli      = self._prev_cli
            self._connection.cli_type = str(self._prev_cli.cli_name)
            self._prev_cli.cli_exec(self._line_buf + bytes(self._raw_input))
            self._line_buf = b''
            return ''
        lines = self._get_lines(self._raw_input)
        # Every line on its own, in order; the engine tells commands from text
        for i, line in enumerate(lines):
            if self._connection.cli is not self:
                # /quit switched back to the previous CLI: the rest of the frame belongs to it
                self._connection.cli.cli_exec(b'\r'.join(lines[i:]) + b'\r')
                break
            prev = self._prev_cli
            if prev is not None and prev.ansi_probe_line(line) is True:
                continue            # R83-2 D5: the answer to !ANSI ON - never into the channel, never a command
            if line.startswith(NODE_PREFIX):
                self._node_line(line[len(NODE_PREFIX):])
            else:
                self._engine_cmd(line)
        return ''

    ######################################
    # '!' node commands (R75 converse interop F3)
    def _conv_out(self, text: str):
        self.send_output(text, env_vars=False)

    def _node_line(self, rest: bytes):
        """ '!<command>': one node command with the rights the user has in the node CLI right now
            (self._prev_cli, read live), output only to the user. Never goes to the engine: not into the
            channel, not to the links, not into the converse trace. """
        prev = self._prev_cli
        if prev is None or prev.state_index != 1 or prev._crone_state_index == 100:
            self._conv_out("*** No node here: ! commands are not available.\r")
            return
        # SECURITY>TNC-10 MUSS 1: exactly one command per line, before anything else
        for eol in (b'\r', b'\n'):
            rest = rest.split(eol, 1)[0]
        if any((c < 0x20 and c != 0x09) or c == 0x7f for c in rest):
            self._conv_out("*** Control characters are not allowed in a ! command.\r")
            return
        enc = prev._encoding[0]
        text = rest.decode(enc, 'ignore').replace('\t', ' ').strip()
        if not text:
            self._conv_out("*** Usage: !<node command>, e.g. !MH\r")
            return
        # flood protection before anything that answers or logs (SECURITY>TNC-11 KANN): refused lines too
        if not self._converse.node_cmd_ok(self._connection):
            return                              # the engine told the user
        word = text.split(' ', 1)[0]
        if self._node_is_alias(prev, word):
            self._conv_out("*** An alias works only outside the converse.\r")
            return
        cmd = self._node_resolve(prev, word)
        if not cmd:
            return
        if cmd not in NODE_CMDS_OK and cmd not in NODE_CMDS_CONNECT:
            self._node_log(prev, cmd, text, cmd_log.RES_DENIED)
            self._conv_out(f"*** {cmd} is not possible from the converse.\r")
            return
        line = text.encode(enc, 'ignore') + b'\r'
        if cmd in NODE_CMDS_CONNECT:
            # KOORDINATION>TNC-36 (1): clean logout (channel and links see it), back to the node CLI, then C
            self._leave_converse(logout=True, prompt=False)
            if self._connection.cli is prev:
                self._node_exec(prev, line)
            return
        self._node_run(prev, line)

    @staticmethod
    def _node_is_alias(prev, word: str) -> bool:
        """ A command alias of the sysop or an own station by call/alias (KOORDINATION>TNC-36 (2)). Fail closed. """
        try:
            if prev._alias_word_wins(word):
                return True
            if cli_alias.expand(prev._alias_cfg(), prev.cli_name, cli_alias.norm_alias(word) or word):
                return True
            up = word.upper()
            for st in prev._local_stations():
                if up in (str(st.get('call', '')).upper(), str(st.get('alias', '')).upper()):
                    return True
            return False
        except Exception as ex:
            logger.error(f"Converse: ! alias check: {ex!r}")
            return True

    def _node_resolve(self, prev, word: str) -> str:
        """ The command name as the node CLI resolves it (SECURITY>TNC-10 SOLL 1); '' = answered here
            like the node CLI ('unknown', also for a command without the right, logged DENIED) """
        up = word.upper()
        hits = prev.resolve(up, prev.get_allowed_cmds())
        if len(hits) == 1:
            return hits[0]
        if len(hits) > 1:
            self._node_log(prev, up, '', cmd_log.RES_AMBIGUOUS)
            self._conv_out(f"*** Not unique: {' '.join(hits)}\r")
            return ''
        known = prev.resolve(up, list(prev._command_set))
        if len(known) == 1:
            self._node_log(prev, known[0], '', cmd_log.RES_DENIED)
        else:
            self._node_log(prev, up, '', cmd_log.RES_UNKNOWN)
        self._conv_out(prev._unknown_cmd_text())
        return ''

    @staticmethod
    def _node_log(prev, cmd: str, text: str, res: str):
        prev._parameter = [w.encode(prev._encoding[0], 'ignore') for w in text.split()[1:]]
        prev.log_via = 'converse'
        try:
            prev._log_cmd(cmd, res)
        finally:
            prev.log_via = ''
            prev._parameter = []

    @staticmethod
    def _node_exec(prev, line: bytes):
        """ The line through the normal input path of the node CLI (_find_cmd: rights, command log, audit) """
        prev.log_via = 'converse'
        try:
            prev._exec_input(line)
        finally:
            prev.log_via = ''

    def _node_run(self, prev, line: bytes):
        """ Run in the node CLI and come back; the guard (SECURITY>TNC-10 (c)) logs the user out of the
            converse if the command changed the state after all """
        conn = self._connection
        conn.cli = prev
        prev.skip_prompt = True                 # no node prompt inside the converse
        try:
            self._node_exec(prev, line)
        finally:
            prev.skip_prompt = False
            changed = (conn.cli is not prev or self._prev_cli is not prev
                       or prev.state_index != 1 or prev._crone_state_index == 100)
            if not changed:
                conn.cli = self
        if changed:
            logger.error(f"Converse: ! command changed the CLI state of {getattr(conn, 'to_call_str', '?')}, "
                         f"user logged out of the converse")
            if conn.cli is prev and self._prev_cli is prev:
                self._leave_converse(logout=True, prompt=False)     # clean logout, the node CLI stays
            else:
                self._left = True               # another CLI took over: out of the converse, send nothing
                self._remove_fm_converse()

    def _get_lines(self, data: bytes):
        """ Complete input lines (CR, LF or CRLF); keeps the rest until the next frame.
        Empty lines are dropped (Enter alone, CRLF split over two frames). """
        data = self._line_buf + to_cr(data)
        parts = data.split(b'\r')
        self._line_buf = parts.pop()
        while len(self._line_buf) >= CONV_MAX_LINE:
            parts.append(self._line_buf[:CONV_MAX_LINE])
            self._line_buf = self._line_buf[CONV_MAX_LINE:]
        return [line for line in parts if line]

    def _s2(self):
        """Überschreiben, um Quit zu handhaben"""
        return self._cmd_q()

    def converse_kicked(self):
        """ The sysop removed this user from the converse (LocalConverse.kick_user, maybe the GUI thread):
        only a flag here, cli_cron ends the session like /quit (station: disconnect, node: prompt) """
        self._kicked = True

    def cli_cron(self):
        """Crone-Aufgaben"""
        if self._kicked:
            self._kicked = False
            if not self._left and self._connection.cli is self:
                self._leave_converse(logout=False)      # the engine has logged it out already
        if not self._connection.is_link:
            self.cli_state_crone()

    def _cron_s_quit(self):
        """Ends the connection after its data (quit_connection, cliMain)"""
        quit_connection(self._connection)
        return ''


class ConverseStationCLI(ConverseCLI):
    """ CLI of an own converse station (station type CONV, PRIO 55): a connect to its call goes straight
    into the converse, without the node prompt. Built by the connection when it starts (CLI_OPT), so
    nothing happens here: _s0 runs when the link is up (C-text time) and decides:
    - a blocked station: disconnected (as in the converse at the node);
    - a configured host partner: host link (TNN sends 'convers' and /..HOST at once: the link ignores
      everything before HOST);
    - anyone else: C-text of the station and login into channel 0.
    /quit and a refused login end the connection: there is no node to go back to. Outgoing connections
    from this call (host links get their own CLI, a sysop connect) never feed the converse. """

    def __init__(self, connection, channel=None):
        self._line_buf = b''
        self._left     = False
        self._login_ch = self._channel_arg(channel)
        DefaultCLI.__init__(self, connection)
        self._converse = self._port_handler.get_loConverse()
        self._current_channel_id = 0
        self._prev_cli = None
        self._blocked  = False

    def _s0(self):
        if getattr(self, '_blocked', False) or self.is_blocked_incoming():
            return super()._s0()                    # state 5, out, disconnect
        if self._converse is None:
            self.send_output("\r*** Converse not available.\r", env_vars=False)
            self._quit()
            return ''
        if self._converse.accept_host_link(self._connection):
            self._left = True                       # ConverseLinkCLI took over (or refused: disconnected)
            return ''
        self.change_cli_state(1)
        ret = self._get_own_identy_str() + '\r'
        ret += self._c_text
        self.send_output(ret, env_vars=True)
        self._add_to_converse()
        return ''

    def _s1(self):
        if self._left or not self._converse.is_participant(self._connection):
            return ''                               # leaving, or an outgoing connection of this call
        return super()._s1()

    def _quit(self):
        self._left = True
        self.change_cli_state(5)
        self._crone_state_index = 100               # Quit State: disconnect once everything is sent

    def _leave_converse(self, logout=True, prompt=True):
        """ /quit, /bye, the last /leave, a refused login: end the connection """
        self._port_handler.connection_manager.update_conn_history(self._connection, disco=True, inter_connect=True)
        if logout:
            self._remove_fm_converse()
        conn_dauer = get_time_delta(self.time_start)
        ret = f"\r*** {self._getTabStr_CLI('time_connected')}: {conn_dauer}\r"
        ret += "*** Converse session terminated.\r\r"
        self.send_output(ret, env_vars=True)
        self._quit()
