from cfg.constant import CLI_TYP_NODE
from cli.cli_commands.cli_cmd_ip import CliCmdIp
from cli.cli_commands.cli_cmd_routing import CliCmdRouting
from cli.cli_commands.cli_cmd_telnet import CliCmdTelnet
from cli.cli_commands.cli_cmd_mesh import CliCmdMesh
from cli.cli_commands.cli_cmd_webuser import CliCmdWebUser
from cli.cli_commands.cli_cmd_extproc import CliCmdExtProc
from cli.cli_commands.cli_cmd_guestbook import CliCmdGuestbook, guestbook_cfg
from cli.cli_commands.cli_cmd_text import CliCmdText
from cli.cli_commands.cli_cmd_tnn import CliCmdTnn
from cli.cli_commands.cli_cmd_dama import CliCmdDama
from cli.cli_main.cliMain import DefaultCLI, GUEST_NO_RADIO_TEXT


class NodeCLI(DefaultCLI):
    cli_name = CLI_TYP_NODE  # DON'T CHANGE !
    service_cli = True
    prefix = b''
    split_frame_lines = True      # PRIO 25: several lines in one frame, line by line (TNN)
    sw_id = 'PoPTNode'
    can_sidestop = True
    new_aprs_msg_noty = True
    # TNN abbreviations: N = NODES, PA = PARMS (applied by DefaultCLI._register)
    # 'B' = BYE like TNN (TEST03 capture 22.12.: 'B' -> '73 de TEST03'), FBB and BPQ (AX25>CLI-10)
    CMD_MIN_LEN = {'NAME': 2, 'PATH': 3, 'BYE': 1}

    # Extra command modules of this CLI, registered after DefaultCLI.CLI_MODULES (same format)
    NODE_MODULES = (
        ('_routing_cmds', CliCmdRouting, 'CLI_CMDS'),   # TheNetNode syntax (NODES, ROUTES, LINKS, ...)
        ('_ip_cmds',      CliCmdIp,      'CLI_CMDS'),   # IP over NET/ROM / AX.25 (IPROUTE, ARP, ... STAT I)
        ('_telnet_cmds',  CliCmdTelnet,  'CLI_CMDS'),   # telnet access log (sysop only, see get_allowed_cmds)
        ('_mesh_cmds',    CliCmdMesh,    'CLI_CMDS'),   # mesh chat (SYS or right mesh_console)
        ('_webuser_cmds', CliCmdWebUser, 'CLI_CMDS'),   # BBS web accounts (SYS only)
        ('_extproc_cmds', CliCmdExtProc, 'CLI_CMDS'),   # external programs, e.g. Direwolf (SYS only)
        ('_guestbook_cmds', CliCmdGuestbook, 'CLI_CMDS'),  # SHOUT / GUEST, off by default
        ('_text_cmds',    CliCmdText,    'CLI_CMDS'),   # TEXT: station text variants (SYS or right)
        ('_tnn_cmds',     CliCmdTnn,     'CLI_CMDS'),   # TIME, TALK (TNN user commands, U1)
        ('_dama_cmds',    CliCmdDama,    'CLI_CMDS'),   # DAMA diagnosis (SYS only, PRIO 46)
    )

    def init(self):
        self._add_modules(self.NODE_MODULES)

    def get_allowed_cmds(self):
        allowed = super().get_allowed_cmds()
        # TNLOG: sysop only, in no right list (deny ALL): only after the SYS login
        # (EXTPROC, MESH, WEBUSER come from CLI_SYSOP_ONLY_CMDS in DefaultCLI)
        if allowed and 'TNLOG' in self._command_set and 'TNLOG' not in allowed and self.is_sysop_login:
            allowed.append('TNLOG')
        # guestbook: off by default (setting of the sysop); while off the commands do not exist
        if allowed and ('SHOUT' in allowed or 'GUEST' in allowed) and not guestbook_cfg()['on']:
            allowed = [cmd for cmd in allowed if cmd not in ('SHOUT', 'GUEST')]
        return allowed

    def _cmd_connect(self, exclusive=False):
        """TNN ccpcon(): 'C <node|alias>' to a NET/ROM node opens an L4 circuit;
        an own PoPT station is linked inside the host (user decision N18);
        everything else is the normal PoPT (AX.25) connect. BPQ forms ('C 1 <call> S') first, so that every
        way sees the PoPT form (cliMain._bpq_connect_form)"""
        bad_port = self._bpq_connect_form()
        if bad_port:
            return bad_port
        if not exclusive:
            ret = self._connect_local()
            if ret is not None:
                return ret
            if self.is_unproven_guest():
                return GUEST_NO_RADIO_TEXT      # no L4 circuit / routed connect either (CLI-55 (A))
            ret = self._routing_cmds.connect_routed(self._parameter)
            if ret:
                return ret
        return super()._cmd_connect(exclusive=exclusive)

    def cli_state_crone(self):
        super().cli_state_crone()
        ret = self._routing_cmds.cron() + self._ip_cmds.cron()
        if ret:
            self.send_output(ret, env_vars=False)

    def _s2(self):
        return self._cmd_q()

    def _baycom_auto_login(self):
        return False
