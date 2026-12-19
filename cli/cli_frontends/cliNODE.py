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

    # Extra CMDs for this CLI

    def init(self):
        # Routing commands in TheNetNode syntax (NODES, ROUTES, LINKS, ...)
        self._routing_cmds = CliCmdRouting(self)
        rt = self._routing_cmds
        self._command_set.update({
            # CMD: (needed lookup len(cmd), cmd_fnc, Help-Str, Str-Vars allowed)
            'NODES':    (1, rt.cmd_nodes,    'NET/ROM Nodes  (N [*|qual|mask|<call>])',        False),
            'DEST':     (1, rt.cmd_dest,     'FlexNet Destinations',                           False),
            'ROUTES':   (1, rt.cmd_routes,   'Routing Links  (R [*|<call>])',                  False),
            'LINKS':    (1, rt.cmd_links,    'Links (Sysop: L +/- TYP PORT ALIAS:CALL [Digis])', False),
            'PARMS':    (2, rt.cmd_parms,    'Routing Parameters (Sysop: PA <nr> <value>)',    False),
            'L4PARMS':  (2, rt.cmd_l4parms,  'L4 / N- Parameters (Sysop: L4 <nr> <value>)',    False),
            'L3MHEARD': (2, rt.cmd_l3heard,  'L3 MHeard (heard NET/ROM nodes)',                False),
            'ROUTING':  (5, rt.cmd_routing,  'Routing status / circuits / log (PoPT)',         False),
        })
        # IP over NET/ROM / AX.25 (TNN IPROUTE, ARP, IPADDR, PING, KERNELIF, STAT I)
        self._ip_cmds = CliCmdIp(self)
        ip = self._ip_cmds
        self._command_set.update({
            'IPROUTE':  (3, ip.cmd_iproute,  'IP Routes (Sysop: IPR a.b.c.d/bits +/- ...)',    False),
            'ARP':      (3, ip.cmd_arp,      'ARP Table (Sysop: ARP a.b.c.d +/- ...)',         False),
            'IPADDR':   (3, ip.cmd_ipaddr,   'Own IP address (Sysop: IPA a.b.c.d/bits)',       False),
            'PING':     (2, ip.cmd_ping,     'PING <ipaddr>',                                  False),
            'KERNELIF': (4, ip.cmd_kernelif, 'Kernel IP interface (Sysop, TUN)',               False),
            'IPSTAT':   (3, ip.cmd_ipstat,   'IP statistics (TNN STAT I) [*]',                 False),
        })
        # Telnet access log (sysop only, not in the right levels: see get_allowed_cmds)
        self._telnet_cmds = CliCmdTelnet(self)
        self._command_set['TNLOG'] = (5, self._telnet_cmds.cmd_tnlog, 'Telnet access log (Sysop) [n|S|F] [call]',
                                      False)
        # TNN abbreviations: N = NODES, PA = PARMS
        for cmd, look_len in (('NAME', 2), ('PATH', 3)):
            if cmd in self._command_set:
                self._command_set[cmd] = (look_len,) + tuple(self._command_set[cmd][1:])

    def get_allowed_cmds(self):
        allowed = super().get_allowed_cmds()
        if allowed and 'TNLOG' in self._command_set and 'TNLOG' not in allowed and self.is_sysop_auth:
            allowed.append('TNLOG')
        return allowed

    def _cmd_connect(self, exclusive=False):
        """TNN ccpcon(): 'C <node|alias>' to a NET/ROM node opens an L4 circuit;
        everything else is the normal PoPT (AX.25) connect."""
        if not exclusive:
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
