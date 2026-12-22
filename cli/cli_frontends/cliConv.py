from cli.LocalConverse import LocalConverse
from cfg.constant import CLI_TYP_SYSOP, CLI_TYP_CONVERSE
from cli.cli_main.cliMain import DefaultCLI, quit_connection
from fnc.str_fnc import get_time_delta

# Longest input line; a longer line without CR is passed on in parts (TNN: 2000)
CONV_MAX_LINE = 2000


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
        """ Input is resolved by the converse engine (TNN names and abbreviations).
        This table only serves registry, rights and help of the CLI framework until the
        TNN commands are declared there (with DEV-CLI); its entries map to TNN commands. """
        self._command_set = {
            'L': (0, self._cmd_list_channels,   'List available channels',  False),
            'U': (0, self._cmd_list_users,      'List User in channel',     False),
            'H': (0, self._cmd_help,            'Show help',                False),
            'Q': (0, self._cmd_q,               'Quit',                     True),
        }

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

    def _cmd_list_channels(self):
        return self._engine_cmd(b'/list')

    def _cmd_list_users(self):
        return self._engine_cmd(b'/who')

    def _cmd_help(self):
        return self._engine_cmd(b'/help')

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

    def _leave_converse(self, logout=True):
        """ Back to the previous CLI (after /quit, /bye, /leave of the last channel) """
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
        if not self._connection.cli_type == CLI_TYP_SYSOP:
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
            self._engine_cmd(line)
        return ''

    def _get_lines(self, data: bytes):
        """ Complete input lines (CR, LF or CRLF); keeps the rest until the next frame.
        Empty lines are dropped (Enter alone, CRLF split over two frames). """
        data = self._line_buf + bytes(data).replace(b'\r\n', b'\r').replace(b'\n', b'\r')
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

    def _leave_converse(self, logout=True):
        """ /quit, /bye, the last /leave, a refused login: end the connection """
        self._port_handler.connection_manager.update_conn_history(self._connection, disco=True, inter_connect=True)
        if logout:
            self._remove_fm_converse()
        conn_dauer = get_time_delta(self.time_start)
        ret = f"\r*** {self._getTabStr_CLI('time_connected')}: {conn_dauer}\r"
        ret += "*** Converse session terminated.\r\r"
        self.send_output(ret, env_vars=True)
        self._quit()
