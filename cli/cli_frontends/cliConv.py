from cli.LocalConverse import LocalConverse
from cfg.constant import CLI_TYP_SYSOP, CLI_TYP_CONVERSE
from cli.cli_main.cliMain import DefaultCLI
from fnc.str_fnc import get_time_delta

# Longest input line; a longer line without CR is passed on in parts (TNN: 2000)
CONV_MAX_LINE = 2000


class ConverseCLI(DefaultCLI):
    cli_name = CLI_TYP_CONVERSE  # Name der CLI
    service_cli = False
    prefix = b'/'  # Kommando-Suffix
    sw_id = 'PoPT-Conv'
    can_sidestop = False

    def __init__(self, connection):
        self._line_buf = b''    # incomplete input line (frames end anywhere)
        super().__init__(connection)
        self._converse: LocalConverse = self._port_handler.get_loConverse()
        self._current_channel_id      = 0  # Standardkanal
        ##########
        self._prev_cli = connection.cli
        self._connection.cli_type = str(self.cli_name)
        self._port_handler.connection_manager.update_conn_history(connection, disco=False, inter_connect=True)

        # C-Text
        self._s0()
        self._add_to_converse()

    def init(self):
        """Initialisiert die verfügbaren Kommandos"""

        self._command_set = {
            'L': (0, self._cmd_list_channels,   'List available channels',  False),
            'U': (0, self._cmd_list_users,      'List User in channel',     False),
            'H': (0, self._cmd_help,            'Show help',                False),
            'Q': (0, self._cmd_q,               'Quit',                     True),
        }

    def _add_to_converse(self):
        """Fügt die Verbindung einem Kanal hinzu"""
        self._converse.add_participant(self._connection)

    def _remove_fm_converse(self):
        self._converse.remove_participant(self._connection)

    def _remove_from_channel(self):
        """Entfernt die Verbindung aus einem Kanal"""
        self._converse.remove_participant(self._connection)

    def _cmd_list_users(self):
        ret = '\r--- User in this Channel ---\r'
        my_channel = self._converse.get_channel(self._current_channel_id)

        if hasattr(my_channel, 'get_channel_members'):
            members = my_channel.get_channel_members()
            for gui_ch, connection in members.items():
                db_ent = self._user_db.get_entry(connection.to_call_str ,add_new=False)
                name = getattr(db_ent, 'Name', '') if db_ent else ''
                if name:
                    ret += f" {connection.to_call_str} ({name})\r"
                else:
                    ret += f" {connection.to_call_str}\r"
            return ret

        return ' # Error. Channel not Found\r'

    def _cmd_list_channels(self):
        """Listet alle verfügbaren Kanäle und deren Teilnehmerzahlen auf"""
        ret = '\r--- Available Channels ---\r'
        for channel_id, channel in self._converse.get_channels().items():
            ch_name = channel.get_channel_name()
            ret += f'Channel {channel_id} ({ch_name}): {channel.get_participant_count()} Member(s)\r'
        return ret

    def _cmd_help(self):
        """Zeigt die Hilfe für verfügbare Kommandos an"""
        ret = '\r--- Converse CLI Commands ---\r'
        for cmd, (min_len, _, help_text, _) in self._command_set.items():
            ret += f'/{cmd}: {help_text}\r'
        return ret

    def _cmd_q(self):
        """Beendet die Verbindung"""
        self._port_handler.connection_manager.update_conn_history(self._connection, disco=True, inter_connect=True)
        self._remove_fm_converse()
        self._connection.cli      = self._prev_cli
        self._connection.cli_type = str(self._prev_cli.cli_name)

        conn_dauer = get_time_delta(self.time_start)
        ret = f"\r*** {self._getTabStr_CLI('time_connected')}: {conn_dauer}\r"
        ret += "*** Converse session terminated.\r\r"
        self.send_output(ret, env_vars=True)
        if not self._connection.cli_type == CLI_TYP_SYSOP:
            self._connection.cli.send_prompt()
        # self._crone_state_index = 100  # Quit State
        return ''

    #######################################################
    def cli_conn_cleanup(self):
        self._remove_fm_converse()

    ######################################
    def _s0(self):  # C-Text
        #self._state_index = 1
        self.change_cli_state(1)
        #ret = self._send_sw_id()
        ret = "\r*** Looking up Converse-Mode\r"

        self.send_output(ret, env_vars=True)
        # ====== No Remote Access = Disco ....
        #if not self.rights_manager.is_remote_access_allowed(self._connection.to_call_str):
        #    self._crone_state_index = 100  # Quit State
        return ''

    def _s1(self):
        """Hauptstatus für Eingabeverarbeitung"""
        #self._software_identifier()
        lines = self._get_lines(self._raw_input)
        # Every line on its own, in order: text to the channel, commands executed
        for i, line in enumerate(lines):
            if self._connection.cli is not self:
                # /Q switched back to the previous CLI: the rest of the frame belongs to it
                self._connection.cli.cli_exec(b'\r'.join(lines[i:]) + b'\r')
                break
            self._input = line + b'\r'
            if self._is_prefix():
                # Kommando erkannt
                ret = self._find_cmd()
                self.send_output(ret, self._env_var_cmd)
            else:
                # Kein Kommando, Nachricht an Kanal weiterleiten
                self._converse.broadcast_to_channel(line + b'\r', self._connection)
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

    def cli_cron(self):
        """Crone-Aufgaben"""
        if not self._connection.is_link:
            self.cli_state_crone()

    def _cron_s_quit(self):
        """Beendet die Verbindung, wenn keine Daten mehr zu senden sind"""
        if self._connection.is_tx_buff_empty:
            if self._connection.l3_state_id not in [0, 1, 4]:
                self._connection.change_l3_state(4)
        return ''
