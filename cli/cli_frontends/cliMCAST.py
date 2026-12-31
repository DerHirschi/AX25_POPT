import logging

from cfg.constant import CLI_TYP_MCAST
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from cli.cli_help.registry import CliCmd
from cli.cli_main.cliMain import DefaultCLI
from fnc.socket_fnc import get_ip_by_hostname


class MCastCLI(DefaultCLI):
    cli_name = CLI_TYP_MCAST  # DON'T CHANGE !
    service_cli = True
    prefix = b''
    sw_id = 'PoPTMCast'
    # 'B' = BYE as in FBB/BCM (users, scripts, forward partners in user mode); the node takes BY (TNN C12)
    CMD_MIN_LEN = {'BYE': 1}
    can_sidestop = True
    split_frame_lines = True        # GCV-44 (KOORDINATION>CORE-284): every CLI takes a frame line by line
    split_frame_states = (1,)

    # Extra CMDs for this CLI (registry, cli/cli_help/registry.py). CH replaces the
    # terminal channel CH of DefaultCLI here (own help page mcast_ch).
    CMDS_MCAST = (
        CliCmd('CH',      2, '_cmd_mcast_move_channel',    short_key='cmd_help_mcast_move_ch', help_key='mcast_ch',
               area='mcast'),
        CliCmd('CHLIST',  3, '_cmd_mcast_channels',        short_key='cmd_help_mcast_channels', area='mcast'),
        CliCmd('CHINFO',  3, '_cmd_mcast_channel_info',    short_key='cmd_help_mcast_ch_info', area='mcast'),
        CliCmd('SETAXIP', 5, '_cmd_mcast_set_member_axip', short_key='cmd_help_mcast_set_axip', area='mcast',
               log_args='mask'),
    )

    def init(self):
        # NO USER-DB Ctext
        self._c_text = self.load_station_text('ctx')
        # U2 (DEV-Koordination 21.12.): the same C-text rule as NODE/BOX - reloading the text here used to undo
        # cliMain's check, so a converse host link got the C-text. The rule itself lives in cliMain (DEV-CLI).
        if self._c_text and self._ctext_suppressed():
            self._c_text = ''
        self._c_text = self._c_text.replace('\n', '\r')
        # Standard Commands ( GLOBAL )
        self._register(self, self.CMDS_MCAST)

        state_exec = {
            0: self._s0,  # C-Text
            1: self._s1,  # Cmd Handler
            2: self._state_error,  #
            3: self._state_error,  #
            4: self._state_error,  #
            5: self._state_error,  #
            6: self._state_error,  #
            7: self._s7,  # Box Side Stop / Paging | Wait for input
        }
        self._StateManager.set_state_tab(state_exec)

    def _state_error(self):
        logger.error(f"CLI: McastCLI: State Error: State {self._state_index}")
        self.change_cli_state(1)

    ###############################################
    def _baycom_auto_login(self):
        return False

    ###############################################
    def _s0(self):  # C-Text
        self._state_index = 1
        out =  self._get_own_identy_str() + '\r'
        out += self._c_text
        # ====== No Remote Access = Disco ....
        if not self.rights_manager.is_remote_access_allowed(self._connection.to_call_str):
            self.send_output(out, env_vars=True)
            self._crone_state_index = 100  # Quit State
            return ''
        out += f"\r{self._cmd_mcast_channels()}"
        out += f"\r # {self._register_mcast_member()}\r" # TODO Extra CMD etc.
        out += self.get_ts_prompt()
        self.send_output(out, env_vars=True)
        return ''

    def _s1(self):
        self._software_identifier()
        ########################
        # Check String Commands
        str_cmd_ret = self._StrCommands.exec_str_cmd(self._last_line + self._raw_input)
        if str_cmd_ret:
            self.send_output(str_cmd_ret, env_vars=False)
            self._last_line    = b''
            self.new_last_line = b''
            return ''
        if self._check_abort_cmd():
            return ''
        self._input = self._raw_input
        self.send_output(self.exec_cmd(), self._env_var_cmd)
        self._last_line = self.new_last_line
        return ''

    def _frame_whole(self, data: bytes) -> bool:
        """ a link the server called: the other side's output, no command lines (as BoxCLI) """
        return self._is_outgoing()

    #############################################################
    def _register_mcast_member(self):
        mcast_server = self._port_handler.get_mcast_server()
        if not hasattr(mcast_server, 'register_new_member'):
            logger.error("CLI: Attribute Error Mcast-Server. _register_mcast_member()")
            return 'CLI: Attribute Error Mcast-Server'
        return mcast_server.register_new_member(self._to_call_str, port_id=getattr(self._connection, 'port_id', None))

    def _foreign_way(self, mcast_server) -> str:
        """ '' if this connection comes over the MCast port from the station's own address, else the answer.
            CH, CHINFO and SETAXIP act on the station of the connection: over L4, telnet, radio or another port the
            call proves nothing (bug hunt 22.12.: SETAXIP showed any member's IP) """
        check = getattr(mcast_server, 'is_own_connection', None)
        conn = self._connection
        try:
            own = check is not None and check(self._to_call_str, getattr(conn, 'port_id', None),
                                              getattr(conn, 'axip_add', None))
        except Exception as ex:     # fail closed: a resolver or state error refuses, never raises into the CLI
            log_throttled(logger, logging.WARNING, ('mcast_own_conn',), f"CLI: MCast own-connection check: {ex!r}")
            own = False
        if own:
            return ''
        logger.info(f"CLI: MCast command of {self._to_call_str} not over the MCast port from its address, refused")
        return "\r # MCast: Only over the MCast AXIP port from your own address.\r"

    def _cmd_mcast_move_channel(self):
        mcast_server = self._port_handler.get_mcast_server()
        if not hasattr(mcast_server, 'move_channel'):
            logger.error("CLI: Attribute Error Mcast-Server. _cmd_mcast_move_channel()")
            return '\r # MCast: Attribute Error Mcast-Server\r'
        refused = self._foreign_way(mcast_server)
        if refused:
            return refused

        if not self._parameter:
            return "\r # MCast: Error ! Invalid Channel !\r"
        try:
            ch_id = int(self._parameter[0])
        except (ValueError, IndexError):
            return "\r # MCast: Error ! Invalid Channel !\r"
        return mcast_server.move_channel(member_call=str(self._to_call_str), channel_id=ch_id)

    def _cmd_mcast_channel_info(self):
        mcast_server = self._port_handler.get_mcast_server()
        if not hasattr(mcast_server, 'get_channel_info_fm_member'):
            logger.error("CLI: Attribute Error Mcast-Server. _cmd_mcast_channel_info()")
            return '\r # MCast: Attribute Error Mcast-Server\r'
        refused = self._foreign_way(mcast_server)
        if refused:
            return refused
        return mcast_server.get_channel_info_fm_member(member_call=str(self._to_call_str))

    def _cmd_mcast_channels(self):
        mcast_server = self._port_handler.get_mcast_server()
        if not hasattr(mcast_server, 'get_channels'):
            logger.error("CLI: Attribute Error Mcast-Server. _cmd_mcast_channels()")
            return '\r # MCast: Attribute Error Mcast-Server\r'
        return mcast_server.get_channels()

    def _cmd_mcast_set_member_axip(self):
        mcast_server = self._port_handler.get_mcast_server()
        if not all((
                hasattr(mcast_server, 'get_member_ip'),
                hasattr(mcast_server, 'set_member_ip'),
                        )):
            logger.error("CLI: Attribute Error Mcast-Server. _cmd_mcast_set_member_axip()")
            return '\r # MCast: Attribute Error Mcast-Server\r'
        # first: over a foreign way the answer must not even tell whether an address is stored (DEV-Security NIT)
        refused = self._foreign_way(mcast_server)
        if refused:
            return refused
        if not self._parameter:
            mcast_member_ip = mcast_server.get_member_ip(self._to_call_str)
            if len(mcast_member_ip) < 2:
                logger.error(f"CLI: No Address found for {self._to_call_str} !")
                return f"\r # MCast: No Address found for {self._to_call_str} !\r"
            ret = f"\r # MCast: Current AXIP Address for {self._to_call_str}:\r"
            ret +=  f" # Address: {mcast_member_ip[0]}\r"
            ret +=  f" # Port: {mcast_member_ip[1]}\r\r"
            return ret
        else:
            inv_param_msg = ('\r # MCast: Invalid Parameter / Invalid Address'
                            '\r # SETAXIP xxxx.dyndns.com 8093'
                            '\r # or'
                            '\r # SETAXIP 11.11.11.11 8093\r\r')
            if len(self._parameter) != 2:
                return inv_param_msg
            try:
                address = bytes(self._parameter[0]).decode(self._encoding[0], 'ignore')
                port = int(self._parameter[1])
            except (IndexError, ValueError):
                return inv_param_msg
            mcast_member_ip = mcast_server.get_member_ip(self._to_call_str)
            if len(mcast_member_ip) < 2:
                # e.g. connected via a radio port: no AXIP address known (B11)
                logger.info(f"CLI: MCast SETAXIP: no address known for {self._to_call_str}")
                return f"\r # MCast: No Address found for {self._to_call_str} !\r"
            chk_ret = get_ip_by_hostname(address)
            chk_ret_mcast = get_ip_by_hostname(mcast_member_ip[0])
            if not chk_ret:
                ret = '\r # MCast: Invalid IP-Address or Domain Name\r'
                ret += inv_param_msg
                return ret
            if chk_ret_mcast != chk_ret:
                return f"\r # MCast: The address you entered is not the same one you called from!\r"
            if mcast_member_ip[1] != port:
                return f"\r # MCast: The Port you entered is not the same one you called from!\r"
            user_db = self._user_db
            if not hasattr(user_db, 'set_AXIP'):
                logger.error("CLI: Attribute Error Mcast-Server. _cmd_mcast_set_member_axip() - User-DB")
                return '\r # MCast: Attribute Error Mcast-Server\r'
            if not user_db.set_AXIP(self._to_call_str, (address, port), new_user=True):
                logger.error(f"CLI: Error UserDB set_AXIP: {(address, port)}")
                return f'\r # MCast: Error ! UserDB set_AXIP: {(address, port)}\r'
            if not mcast_server.set_member_ip(self._to_call_str, (address, port)):
                logger.error(f"CLI: Error MCast set_member_ip: {(address, port)}")
                return f'\r # MCast: Error ! MCast set_member_ip: {(address, port)}\r'
            ret = f"\r # MCast: New AXIP Address set successfully\r"

            ret += f"\r # MCast: Current AXIP Address for {self._to_call_str}:\r"
            ret += f" # Address: {address}\r"
            ret += f" # Port: {port}\r\r"
            return ret
