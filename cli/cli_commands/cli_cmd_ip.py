# Contains parts adapted from TheNetNode-CB (licence ALAS, NORD><LINK); see THIRD_PARTY.md.
"""
IP commands of the PoPT node CLI in TheNetNode syntax (TNN manual: TCPIP-Kommandos, IP-Router,
(PI)NG, (S)TAT I; netrom_popt_deviations.md 3.6):

    IPROUTE  [a.b.c.d[/bits]]          sysop: IPR a.b.c.d/bits + [D] [port|K|NETROM] [gateway] [metric]
                                              IPR a.b.c.d/bits -
    ARP      [a.b.c.d]                 sysop: ARP a.b.c.d + [P] port|NETROM [DG|VC] CALL [digi1 [digi2]]
                                              ARP a.b.c.d - [port]
    IPADDR                             sysop: IPA a.b.c.d[/bits]   (PoPT: IPA - removes the address)
    PING     a.b.c.d
    KERNELIF sysop: INIT | SETKIP a.b.c.d[/bits] | UP | DOWN | STATUS | CLEAR | HELP
    IPSTAT   [*]                       TNN 'STAT I' (PoPT: * = PoPT counters, announcements, drops)

Changes need the node sysop (TNN issyso()); they go through core.routing.admin (config
saved, worker reload). Views are built under the routing DB lock.
"""
import time

from ax25.ax25_netrom.codec import norm_call
from cfg.logger_config import logger
from cli.cli_commands.cli_cmd_routing import BUSY_TEXT, CliCmdRouting, busy_safe
from cli.cli_help.registry import CliCmd
from core.routing.admin import AdminError
from core.routing.constants import INP
from core.routing.ip import ip_view
from core.routing.ip.ip_codec import int2ip, netmask
from core.routing.ip.ip_kernel import setup_hint
from core.routing.routing_db import CLI_WAIT, read_lock, user_port_filter

PING_WAIT = 60          # s: a ping answer is still delivered to the user


def parse_ip(text: str):
    """get_ip_addr(): dotted quad, numbers only -> int or None."""
    parts = text.split('.')
    if len(parts) != 4 or not all(p.isdigit() for p in parts):
        return None
    values = [int(p) for p in parts]
    if any(v > 255 for v in values):
        return None
    return (values[0] << 24) | (values[1] << 16) | (values[2] << 8) | values[3]


def parse_ip_bits(text: str, default_bits: int = 32):
    """'a.b.c.d[/bits]' -> (ip, bits) or (None, 0)."""
    address, _, bits = text.partition('/')
    value = parse_ip(address)
    if value is None:
        return None, 0
    if not bits:
        return value, default_bits
    if not bits.isdigit():
        return None, 0
    return value, int(bits)


@busy_safe
class CliCmdIp(CliCmdRouting):
    # Commands of this module (registry, cli/cli_help/registry.py), NODE CLI only
    CLI_CMDS = (
        CliCmd('IPROUTE',  3, 'cmd_iproute',  short='IP Routes (Sysop: IPR a.b.c.d/bits +/- ...)', area='ip',
               log_args='mask'),
        CliCmd('ARP',      3, 'cmd_arp',      short='ARP Table (Sysop: ARP a.b.c.d +/- ...)', area='ip',
               log_args='mask'),
        CliCmd('IPADDR',   3, 'cmd_ipaddr',   short='Own IP address (Sysop: IPA a.b.c.d/bits)', area='ip',
               log_args='mask'),
        CliCmd('PING',     2, 'cmd_ping',     short='PING <ipaddr>', area='ip', log_args='mask'),
        CliCmd('KERNELIF', 4, 'cmd_kernelif', short='Kernel IP interface (Sysop, TUN)', area='ip'),
        CliCmd('IPSTAT',   3, 'cmd_ipstat',   short='IP statistics (TNN STAT I) [*]', area='ip'),
    )

    """Shares the helpers of the routing commands (_engine, _args, _is_sysop, _port_name)."""

    def __init__(self, cli_main):
        super().__init__(cli_main)
        self._pending_pings = {}        # token -> started
        self._ping_seq = 0

    @staticmethod
    def _not_active() -> str:
        return '\r # NET/ROM routing (IP) is not active\r'

    def _port_id(self, word: str):
        """getport(): port number or port name -> id, None if no port."""
        try:
            ports = self._popt_handler.port_manager.ax25_ports
        except Exception:
            logger.debug('IP CLI: port list not available', exc_info=True)
            ports = {}
        # virtual ports (Telnet) have no radio: no IP routes or ARP entries there
        if word.isdigit() and int(word) in ports and not getattr(ports[int(word)], 'is_virtual_port', False):
            return int(word)
        for port_id, port in ports.items():
            if getattr(port, 'is_virtual_port', False):
                continue
            if str(getattr(port, 'portname', '') or '').upper() == word.upper():
                return int(port_id)
        return None

    def _virtual_port_word(self, word: str) -> bool:
        """ KOORDINATION>CLI-69 B1/B2: the word names a virtual port (Telnet) by number or name """
        try:
            ports = self._popt_handler.port_manager.ax25_ports
            for port_id, port in ports.items():
                if not getattr(port, 'is_virtual_port', False):
                    continue
                if word == str(port_id) or str(getattr(port, 'portname', '') or '').upper() == word.upper():
                    return True
        except Exception:   # noqa: BLE001
            logger.debug('IP CLI: port list not available', exc_info=True)
        return False

    # ---- IPROUTE ------------------------------------------------------------
    def cmd_iproute(self):
        engine = self._engine()
        if engine is None:
            return self._not_active()
        words = self._args().split()
        sysop = self._is_sysop()
        only = None
        msg = ''
        if words:
            host, bits = parse_ip_bits(words[0])
            if host is not None:
                bits = min(32, bits)
                host &= netmask(bits)
                only = (host, bits)
                if len(words) > 1 and words[1][0] in '+-':
                    msg = self._iproute_change(engine, host, bits, words[1:]) if sysop \
                        else self.SYSOP_REQUIRED
        with read_lock(engine.db, 'cli', CLI_WAIT):
            text = ip_view.show_routes(engine, self._port_name, sysop and not words, only)
        return '\r' + msg + text

    def _iproute_change(self, engine, host: int, bits: int, words: list) -> str:
        mode = words[0][0]
        rest = ([words[0][1:]] if len(words[0]) > 1 else []) + words[1:]
        try:
            if mode == '-':
                engine.admin.ip_route_drop(int2ip(host), bits)
                logger.info(f'{self._logTag}IPR - {int2ip(host)}/{bits} by {self._to_call_str}')
                return ''
            dynamic = False
            if rest and rest[0].upper() == 'D':
                dynamic = True
                rest.pop(0)
            iface = 'NETROM'
            if rest:
                port_id = self._port_id(rest[0])
                if port_id is not None:
                    iface = port_id
                    rest.pop(0)
                elif rest[0].upper() == 'KERNEL':        # B2: only the exact word, not any word with K
                    iface = 'KERNEL'
                    rest.pop(0)
                elif rest[0].upper() in ('NETROM', 'NET/ROM'):
                    rest.pop(0)
                elif parse_ip(rest[0]) is None:          # B2: an unknown or virtual port word is no longer dropped
                    return '\rERROR : Port invalid !\r'
            gateway = ''
            if rest and parse_ip(rest[0]) is not None:
                gateway = int2ip(parse_ip(rest.pop(0)))
            metric = int(rest[0]) if rest and rest[0].isdigit() else 0
            engine.admin.ip_route_add(int2ip(host), bits, iface, gateway, metric, dynamic)
            logger.info(f'{self._logTag}IPR + {int2ip(host)}/{bits} {iface} {gateway} by {self._to_call_str}')
        except AdminError as ex:
            return f'{ex}\r'
        return ''

    # ---- ARP --------------------------------------------------------------------
    def cmd_arp(self):
        engine = self._engine()
        if engine is None:
            return self._not_active()
        words = self._args().split()
        sysop = self._is_sysop()
        host = 0
        msg = ''
        if sysop and words:
            value = parse_ip(words[0])
            if value is None or value == 0:
                return '\r\rERROR : Invalid IP-Adresse !\r'
            host = value
            if len(words) > 1 and words[1][0] in '+-':
                msg = self._arp_change(engine, host, words[1:])
        elif words:
            host = parse_ip(words[0]) or 0
            if len(words) > 1 and words[1][0] in '+-':
                msg = self.SYSOP_REQUIRED
        with read_lock(engine.db, 'cli', CLI_WAIT):
            text = ip_view.show_arp(engine, self._port_name, sysop and not words, host)
        return '\r' + msg + text

    def _arp_change(self, engine, host: int, words: list) -> str:
        mode = words[0][0]
        rest = ([words[0][1:]] if len(words[0]) > 1 else []) + words[1:]
        try:
            if mode == '-':
                iface = 'NETROM'
                if rest:
                    if self._virtual_port_word(rest[0]):
                        return '\rERROR : Port or Call invalid !\r'
                    port_id = self._port_id(rest[0])
                    iface = port_id if port_id is not None else 'NETROM'
                engine.admin.arp_drop(int2ip(host), iface)
                logger.info(f'{self._logTag}ARP - {int2ip(host)} {iface} by {self._to_call_str}')
                return ''
            publish = False
            if rest and len(rest[0]) == 1 and rest[0].upper() == 'P':
                publish = True
                rest.pop(0)
            iface, dgmode = 'NETROM', 0
            if rest:
                if self._virtual_port_word(rest[0]):    # B1: a Telnet port word never becomes a NETROM call
                    return '\rERROR : Port or Call invalid !\r'
                port_id = self._port_id(rest[0])
                if port_id is not None:
                    iface = port_id
                    rest.pop(0)
                    if rest and rest[0].upper() in ('DG', 'VC'):
                        dgmode = 1 if rest.pop(0).upper() == 'DG' else 2
                elif rest[0].upper() in ('NETROM', 'NET/ROM', 'N'):
                    rest.pop(0)
            if not rest:
                return '\rERROR : Port or Call invalid !\r'
            call = norm_call(rest.pop(0))
            if not call or not call.replace('-', '').isalnum():
                return '\rERROR : Port or Call invalid !\r'
            digis = [norm_call(d) for d in rest[:2]]
            engine.admin.arp_add(int2ip(host), iface, call, digis, dgmode, publish)
            logger.info(f'{self._logTag}ARP + {int2ip(host)} {iface} {call} by {self._to_call_str}')
        except AdminError as ex:
            return f'{ex}\r'
        return ''

    # ---- IPADDR -----------------------------------------------------------------
    def cmd_ipaddr(self):
        engine = self._engine()
        if engine is None:
            return self._not_active()
        args = self._args()
        notified = None
        if args and not self._is_sysop():
            return '\r' + self.SYSOP_REQUIRED + self._show_ipa(engine).lstrip('\r')
        if self._is_sysop() and args:
            word = args.split()[0]
            if word in ('-', '0.0.0.0'):
                address, bits = 0, 0          # PoPT: TNN cannot remove its address
            else:
                address, bits = parse_ip_bits(word)
                if address is None:
                    return self._show_ipa(engine)
                if (address & 0xFF) in (0, 0xFF):
                    return f'\r{self._prefix(engine)}Invalid IP address!\r'
                if bits > 32 or bits < 1:
                    bits = 32
            try:
                engine.admin.set_my_ip(int2ip(address) if address else '', bits)
            except AdminError as ex:
                return f'\r{ex}\r'
            logger.info(f'{self._logTag}IPA {int2ip(address)}/{bits} by {self._to_call_str}')
            with read_lock(engine.db, 'cli', CLI_WAIT):
                notified = [p.call for p in engine.db.peers if p.typ == INP and p.is_up]
        return self._show_ipa(engine, notified)

    def _show_ipa(self, engine, notified=None) -> str:
        with read_lock(engine.db, 'cli', CLI_WAIT):
            return '\r' + ip_view.show_my_ip(engine, notified)

    # ---- PING -------------------------------------------------------------------
    def cmd_ping(self):
        engine = self._engine()
        if engine is None:
            return self._not_active()
        words = self._args().split()
        address = parse_ip(words[0]) if words else None
        prefix = self._prefix(engine)
        if address is None:
            return f'\r{prefix}Syntax: PING <ipaddr>\r'
        if user_port_filter(self._connection) is not None:
            # port filter of the user's port (Telnet link_ports): the IP route may lead over any
            # port, so no PING (user decision 2026-12-19: never send on locked ports)
            return f'\r{prefix}PING: not allowed on this port\r'
        with read_lock(engine.db, 'cli', CLI_WAIT):
            have_ip = bool(engine.ip.my_ip)
        if not have_ip:
            return f'\r{prefix}No own IP address (IPA)\r'
        token = engine.ip_ping(address, requester=self._to_call_str)
        if token is None:
            return BUSY_TEXT
        if not token:
            return f'\r{prefix}No route to {int2ip(address)}\r'
        self._pending_pings[token] = time.time()
        return f'\r{prefix}ping {int2ip(address)} ...\r'

    def cron(self):
        """Ping answers (TNN: asynchronous 'Ping response from ...')."""
        if not self._pending_pings:
            return ''
        engine = self._engine()
        if engine is None:
            self._pending_pings.clear()
            return ''
        out = ''
        for result in engine.get_ping_results(self._ping_seq):
            self._ping_seq = max(self._ping_seq, result['seq'])
            if self._pending_pings.pop(result['token'], None) is not None:
                out += f"\r{self._prefix(engine)}{result['text']}\r"
        now = time.time()
        for token, started in list(self._pending_pings.items()):
            if now - started > PING_WAIT:
                del self._pending_pings[token]
        return out

    # ---- KERNELIF ---------------------------------------------------------------
    def cmd_kernelif(self):
        engine = self._engine()
        if engine is None:
            return self._not_active()
        prefix = self._prefix(engine)
        words = self._args().split()
        sub = words[0].upper() if words else ''
        if not self._is_sysop() and not (sub.startswith('STAT') or sub == 'HELP'):
            # TNN: KERNELIF is sysop only. PoPT: status and help (display) for everyone
            return f'\r{prefix}{self.SYSOP_REQUIRED.strip()}  (KERNELIF STATUS | HELP)\r'
        with read_lock(engine.db, 'cli', CLI_WAIT):
            kcfg = dict(engine.ip.cfg['kernel'])
            kernel = engine.ip.kernel
            active = kernel is not None and kernel.active
            my_ip = engine.ip.my_ip
        try:
            if sub.startswith('STAT'):
                with read_lock(engine.db, 'cli', CLI_WAIT):
                    return '\r' + prefix + ip_view.show_kernel_status(engine)
            if sub.startswith('CLEAR'):
                with read_lock(engine.db, 'cli', CLI_WAIT):
                    if engine.ip.kernel is not None:
                        k = engine.ip.kernel
                        k.bytes_rx = k.bytes_tx = k.frames_rx = k.frames_tx = k.dropped_tx = 0
                return f'\r{prefix}Interface statistics cleared.\r'
            if sub == 'DOWN':
                if not active and not kcfg['enabled']:
                    return f'\r{prefix}Interface is DOWN.\r'
                engine.admin.kernel_set(enabled=False)
                return f'\r{prefix}Interface put to DOWN-state.\r'
            if sub == 'UP':
                if not kcfg['ip']:
                    return f'\r{prefix}Interface is not properly configured yet, set Kernel-IP with SETKIP !!!\r'
                if not my_ip:
                    return f'\r{prefix}Interface is not properly configured yet, set Node-IP with IPA !!!\r'
                if active:
                    return f'\r{prefix}Interface is already UP !\r'
                engine.admin.kernel_set(enabled=True)
                with read_lock(engine.db, 'cli', CLI_WAIT):
                    kernel = engine.ip.kernel
                    ok = kernel is not None and kernel.active
                    error = kernel.error if kernel is not None else ''
                if ok:
                    return f'\r{prefix}Interface setup successfully\r'
                return f'\r{prefix}Interface setup failed !!! {error}\r'
            if sub == 'INIT':
                if active:
                    return f'\r{prefix}Interface is UP, put it to DOWN-state before initializing !!!\r'
                from core.routing.ip.ip_kernel import interface_state
                state = interface_state(kcfg['dev'])
                text = f'\r{prefix}Kernel-Interface initialization '
                text += 'successful\r' if state['exists'] else 'FAILED, feature not available !!!\r'
                if not state['exists']:
                    text += f'Setup (root): {setup_hint(kcfg["dev"])}\r'
                if not my_ip:
                    text += 'WARNING: Node IP-Adress not yet set, set with IPA-Command !!!\r'
                return text
            if sub == 'SETKIP':
                if active:
                    return f'\r{prefix}Interface is UP, put it DOWN before changing settings !!! \r'
                if len(words) < 2:
                    return f'\r{prefix}Usage KERN SETKIP <IP[/Bitmask]>\r'
                address, bits = parse_ip_bits(words[1])
                if address is None:
                    return f"\r{prefix}Kernel-IP could not be read ! Don't use hostnames, numbers only !\r"
                if (address & 0xFF) in (0, 0xFF):
                    return f'\r{prefix}Kernel-IP is invalid !\r'
                if bits > 32 or bits < 1:
                    bits = 32
                engine.admin.kernel_set(address=int2ip(address), bits=bits)
                return f'\r{prefix}Kernel-IP set to {int2ip(address)}/{bits}\r'
            if sub == 'HELP':
                return (f'\r{prefix}Kernel interface = Linux TUN device {kcfg["dev"]} (no root needed by PoPT).\r'
                        f'Setup once as root: {setup_hint(kcfg["dev"])}\r')
        except AdminError as ex:
            return f'\r{prefix}{ex}\r'
        return f'\r{prefix}Usage: KERNELIF [INIT, CLEAR, SETKIP, UP, DOWN, STATUS, HELP]\r'

    # ---- IPSTAT (TNN STAT I) ----------------------------------------------------
    def cmd_ipstat(self):
        engine = self._engine()
        if engine is None:
            return self._not_active()
        args = self._args()
        with read_lock(engine.db, 'cli', CLI_WAIT):
            text = '\r' + ip_view.show_ip_stat(engine)
            if args.startswith('*'):
                text += ip_view.show_ip_details(engine)
        return text
