from cfg.constant import CLI_TYP_NODE
from cli.cli_commands.cli_cmd_ip import CliCmdIp
from cli.cli_commands.cli_cmd_routing import CliCmdRouting
from cli.cli_commands.cli_cmd_telnet import CliCmdTelnet
from cli.cli_main.cliMain import DefaultCLI


class NodeCLI(DefaultCLI):
    cli_name = CLI_TYP_NODE  # DON'T CHANGE !
    service_cli = True
    prefix = b''
    sw_id = 'PoPTNode'
    can_sidestop = True
    new_aprs_msg_noty = True
    # TNN abbreviations: N = NODES, PA = PARMS (applied by DefaultCLI._register)
    CMD_MIN_LEN = {'NAME': 2, 'PATH': 3}

    # Extra CMDs for this CLI

    def init(self):
        # Routing commands in TheNetNode syntax (NODES, ROUTES, LINKS, ...)
        self._routing_cmds = CliCmdRouting(self)
        self._register(self._routing_cmds, CliCmdRouting.CLI_CMDS)
        # IP over NET/ROM / AX.25 (TNN IPROUTE, ARP, IPADDR, PING, KERNELIF, STAT I)
        self._ip_cmds = CliCmdIp(self)
        self._register(self._ip_cmds, CliCmdIp.CLI_CMDS)
        # Telnet access log (sysop only, not in the right levels: see get_allowed_cmds)
        self._telnet_cmds = CliCmdTelnet(self)
        self._register(self._telnet_cmds, CliCmdTelnet.CLI_CMDS)

    def get_allowed_cmds(self):
        allowed = super().get_allowed_cmds()
        if allowed and 'TNLOG' in self._command_set and 'TNLOG' not in allowed and self.is_sysop_auth:
            allowed.append('TNLOG')
        return allowed

    def _cmd_connect(self, exclusive=False):
        """TNN ccpcon(): 'C <node|alias>' to a NET/ROM node opens an L4 circuit;
        an own PoPT station is linked inside the host (user decision N18);
        everything else is the normal PoPT (AX.25) connect."""
        if not exclusive:
            ret = self._connect_local()
            if ret is not None:
                return ret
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
