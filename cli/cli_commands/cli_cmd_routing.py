# Contains parts adapted from TheNetNode-CB (licence ALAS, NORD><LINK); see THIRD_PARTY.md.
"""
Routing commands of the PoPT node CLI (NODE CLI only), TheNetNode syntax
(TNN manual: (N)ODES, (R)OUTES, (L)INKS, (P)ARMS, (L3)MHEARD, (MH)EARD; TNN SYSHELP):

    NODES    [*|[-]<qual>|<<nbr>|mask|name:|:name]   N <node|alias> [*]  (route test)
             PoPT, sysop: N <node> VIA <neighbour>  (route test over this first hop)
    DEST     like NODES, FlexNet destinations with SSID ranges
    ROUTES   [*|+]   R <call>   (sysop: R <call> QUAL=n CONSTATUS=0|1 for N- links)
    LINKS    sysop: L +/- <typ> <port> <alias>:<call> [digi1 [digi2]] [INFO=<text>]
    PARMS    sysop: PA <nr|name> <value>; PA ? <nr|name> = help of one parameter
    L4PARMS  sysop: L4 <nr|name> <value>; L4 ? <nr|name> = help of one parameter
    L3MHEARD [<n>|*|<call>|mask]   sysop: L3 = <n>,  L3 - [<call>]
    ROUTING  PoPT extension: status, circuits, change log, sysop: ON/OFF, ENABLE/DISABLE <call> [port], ALIAS

All tables are open to every user who may use the command (user rights decide that);
changes need the node sysop login (PoPT 'SYS' or right 'routing_sysop', TNN issyso()).
A change attempt without it gets a note and the table, nothing is changed. Output is
built by core.routing.cli_view under the routing DB lock; changes go through
core.routing.admin (config + engine reload / worker thread events).
"""
import functools
import time

from ax25.ax25_netrom.codec import is_valid_call, norm_call
from cfg.logger_config import logger
from cli.cli_modulBase import CliModulBase
from cli.cli_help.registry import CliCmd
from core.routing import cli_view, stab_report
from core.routing.admin import AdminError, PARMS_TAB, L4PARMS_TAB, find_param
from core.routing.config import LINK_TYPES
from core.routing.constants import PARAM_LIMITS, THENET
from core.routing.routing_db import CLI_WAIT, RoutingBusy, read_lock, user_port_filter

NRR_WAIT = 120          # s: answer of a route test is still delivered to the user


# a sysop change is saved and applied even if its list is busy afterwards (admin.run_locked)
BUSY_TEXT = '\r # NET/ROM routing busy, list not shown (changes are saved), try again\r'


def busy_safe(cls):
    """Class decorator (NETROM-50): the commands of this class wait at most CLI_WAIT s for the
    routing lock; if it stays busy the user gets BUSY_TEXT instead of a hanging CLI."""
    def wrap(fnc, fallback):
        @functools.wraps(fnc)
        def wrapper(*args, **kwargs):
            try:
                return fnc(*args, **kwargs)
            except RoutingBusy:
                return fallback
        return wrapper
    for name, fnc in list(vars(cls).items()):
        if callable(fnc) and (name.startswith('cmd_') or name == 'connect_routed'):
            setattr(cls, name, wrap(fnc, BUSY_TEXT))
        elif name == 'cron' and callable(fnc):
            setattr(cls, name, wrap(fnc, ''))       # answers wait for the next cron
    return cls


@busy_safe
class CliCmdRouting(CliModulBase):
    # Commands of this module (registry, cli/cli_help/registry.py), NODE CLI only
    CLI_CMDS = (
        CliCmd('NODES',    1, 'cmd_nodes',    short='NET/ROM Nodes  (N [*|qual|mask|<call>])', area='routing'),
        CliCmd('DEST',     1, 'cmd_dest',     short='FlexNet Destinations', area='routing'),
        CliCmd('ROUTES',   1, 'cmd_routes',   short='Routing Links  (R [*|<call>])', area='routing'),
        CliCmd('LINKS',    1, 'cmd_links',    short='Links (Sysop: L +/- TYP PORT ALIAS:CALL [Digis])',
               area='routing'),
        CliCmd('PARMS',    2, 'cmd_parms',    short='Routing Parameters (Sysop: PA <nr> <value>)', area='routing'),
        # TNN B H2 (agreed with DEV-NetRom): TNN's name PARAMETER from PARA on; hidden, PA/PAR stay PARMS
        CliCmd('PARAMETER', 4, 'cmd_parms',  short='Routing Parameters', area='routing', hidden=True,
               help_key='parms'),
        CliCmd('L4PARMS',  2, 'cmd_l4parms',  short='L4 / N- Parameters (Sysop: L4 <nr> <value>)', area='routing'),
        CliCmd('L3MHEARD', 2, 'cmd_l3heard',  short='L3 MHeard (heard NET/ROM nodes)', area='routing'),
        CliCmd('ROUTING',  5, 'cmd_routing',  short='Routing status / circuits / log (PoPT)', area='routing',
               subs=('CHECK', 'AUTO', 'DEBUG', 'FLAP', 'LOCKS')),
        # N107 b (DEV-Rechte): read only; in no default level - sysops of neighbour nodes get it on top
        # (cliMain._stab_reader), everybody once a level has it
        CliCmd('STAB',     4, 'cmd_stab',     short='Network stability report (read only)', area='routing',
               level='sysop'),
    )

    def __init__(self, cli_main):
        super().__init__(cli_main)
        self._pending_traces = {}       # uid -> started
        self._trace_seq = 0
        self._stab_last = None          # time.monotonic() of the last STAB (stab_report.RATE_S)

    # ---- helpers ---------------------------------------------------------
    def _engine(self):
        get_engine = getattr(self._popt_handler, 'get_routing_engine', None)
        engine = get_engine() if callable(get_engine) else None
        if engine is None or not engine.enabled or not engine.node_call:
            return None
        return engine

    def _args(self) -> str:
        enc = self._get_encoding()[0]
        parts = []
        for el in self._parameter:
            if isinstance(el, bytes):
                el = el.decode(enc, 'ignore')
            parts.append(str(el).replace('\r', '').strip())
        return ' '.join(p for p in parts if p)

    def _is_sysop(self) -> bool:
        return bool(getattr(self._cliMain, 'is_sysop_auth', False))

    # Every user who may use the command (user rights) sees all tables; a change attempt
    # without sysop status gets this note and the table, nothing is changed.
    SYSOP_REQUIRED = ' # Sysop login (SYS) required\r'

    @staticmethod
    def _not_active() -> str:
        return '\r # NET/ROM routing is not active\r'

    def _prefix(self, engine) -> str:
        return f'{cli_view.node_id(engine)}> '

    # ---- STAB (N107 b) -------------------------------------------------------
    def cmd_stab(self):
        """STAB [D|N|<call>|?]: stability report for sysops of neighbour nodes - read only, node calls only,
        once per stab_report.RATE_S per connection (core/routing/stab_report.py)"""
        engine = self._engine()
        if engine is None:
            return '\r' + stab_report.NOT_ACTIVE
        words = self._args().split()
        if words and words[0] in ('?',):
            return '\r' + stab_report.SYNTAX
        now = time.monotonic()
        if self._stab_last is not None and now - self._stab_last < stab_report.RATE_S:
            return '\r' + stab_report.RATE_TEXT
        self._stab_last = now
        with read_lock(engine.db, 'cli', CLI_WAIT):
            flaps, _rest = engine.flap_report(stab_report.HOURS, stab_report.ROWS_MAX)
            aliases = {}
            for node, _count, _via in flaps:
                found = engine.db.find_node(node)
                aliases[node] = getattr(found, 'alias', '') if found is not None else ''
        stability = getattr(engine, 'stability', None)
        snapshot = stability.snapshot() if stability is not None else {}
        return '\r' + stab_report.report(cli_view.node_id(engine), words, flaps, snapshot, aliases.get)

    # ---- NODES / DEST ------------------------------------------------------
    def cmd_nodes(self):
        return self._nodes(dest=False)

    def cmd_dest(self):
        return self._nodes(dest=True)

    def _nodes(self, dest: bool):
        engine = self._engine()
        if engine is None:
            return self._not_active()
        args = self._args()
        via = ''
        words = args.split()
        if not dest and len(words) >= 3 and words[-2].upper() == 'VIA':
            # PoPT extension: first hop test (generates traffic on every hop -> sysop only)
            if not self._is_sysop():
                return f'\r{self._prefix(engine)}VIA: sysop only\r'
            via = words[-1].upper()
            args = ' '.join(words[:-2])
        text, test_call = cli_view.show_nodes(engine, args, dest=dest)
        if test_call:
            uid, err = engine.route_trace(test_call, requester=self._to_call_str, via=via,
                                          port_ok=user_port_filter(self._connection))
            if uid:
                self._pending_traces[uid] = time.time()
            elif err:
                text += f'{self._prefix(engine)}{err}\r'
        return '\r' + text

    def cron(self):
        """Node CLI cron: deliver answers of route tests (TNN send_async_response())."""
        if not self._pending_traces:
            return ''
        engine = self._engine()
        if engine is None:
            self._pending_traces.clear()
            return ''
        out = ''
        for result in engine.get_route_traces(self._trace_seq):
            self._trace_seq = max(self._trace_seq, result['seq'])
            if self._pending_traces.pop(result['uid'], None) is not None:
                out += f"\r{self._prefix(engine)}{result['text']}\r"
        now = time.time()
        for uid, started in list(self._pending_traces.items()):
            if now - started > NRR_WAIT:
                del self._pending_traces[uid]
        return out

    # ---- CONNECT (routed) ------------------------------------------------
    def connect_routed(self, parameter: list) -> str:
        """TNN ccpcon() for 'C <dest>' without digis/port: NET/ROM node or alias -> L4
        circuit, FlexNet destination or L/L+ station -> AX.25 connect along the routing
        path. '' = not routed, the normal PoPT connect handles it."""
        engine = self._engine()
        if engine is None or len(parameter) != 1:
            return ''
        dest = parameter[0]
        if isinstance(dest, bytes):
            dest = dest.decode(self._get_encoding()[0], 'ignore')
        dest = dest.replace('\r', '').strip().upper()
        if not dest:
            return ''
        session, err = engine.cli_l4_connect(self._connection, dest)
        if session is not None:
            self._cliMain.cli_conn_cleanup()
            self._cliMain.change_cli_state(4)
            # TNN connect message: NET/ROM class destination
            return f'\r{self._prefix(engine)}Interlink setup ({self._port_name(session.port_id)}) ...\r'
        if err:
            return f'\r # {err}\r'
        with read_lock(engine.db, 'cli', CLI_WAIT):
            target = engine.downlink_route(dest)
            if target is None:
                return ''
            peer = target['peer']
            port_id = peer.port_id
            digis = list(target['digis'])
            axip = engine.links.resolve_axip(peer) if engine.links.is_axip_port(port_id) else ('', 0)
            dest_call = target['call']
        self._cliMain.cli_conn_cleanup()
        conn, msg = self._popt_handler.connection_manager.new_outgoing_connection(
            own_call=self._to_call_str, dest_call=dest_call, via_calls=digis, port_id=port_id,
            axip_add=axip, link_conn=self._connection, exclusive=True)
        if conn:
            self._cliMain.change_cli_state(4)
            return msg
        return f'\r*** Link Busy: {msg}\r'

    def _port_name(self, port_id: int) -> str:
        try:
            port = self._popt_handler.port_manager.ax25_ports.get(int(port_id))
            name = str(getattr(port, 'portname', '') or '')
        except Exception:
            logger.debug(f'Routing CLI: no name for port {port_id}', exc_info=True)
            name = ''
        return name or f'P{port_id}'

    # ---- ROUTES ----------------------------------------------------------
    def cmd_routes(self):
        engine = self._engine()
        if engine is None:
            return self._not_active()
        args = self._args()
        if not args:
            return '\r' + cli_view.show_routes(engine)
        if args[0] in '*+':
            return '\r' + cli_view.show_routes(engine, printver=True, only=args[1:].strip().split(' ')[0])
        words = args.split()
        call = norm_call(words[0])
        if len(words) > 1 and not self._is_sysop():
            return '\r' + self.SYSOP_REQUIRED + cli_view.show_routes_via(engine, call)
        if len(words) > 1:
            with read_lock(engine.db, 'cli', CLI_WAIT):
                peer = engine.db.find_peer(call)
                is_thenet = peer is not None and peer.typ == THENET
                port_id = peer.port_id if peer is not None else 0
            if is_thenet:
                return '\r' + self._routes_l4para(engine, call, port_id, words[1:])
        return '\r' + cli_view.show_routes_via(engine, call)

    def _routes_l4para(self, engine, call: str, port_id: int, words: list) -> str:
        """TNN ROUTES L4 parameters (THENETMOD): QUAL=n CONSTATUS=0|1"""
        quality = constatus = None
        tokens = ' '.join(words).replace('=', ' ').split()
        i = 0
        while i < len(tokens):
            key = tokens[i].upper()
            value = tokens[i + 1] if i + 1 < len(tokens) else ''
            if key.startswith('Q') and value.isdigit():
                quality = int(value)
            elif key.startswith('C') and value.isdigit():
                constatus = int(value)
            i += 2
        try:
            engine.admin.peer_l4para(call, port_id, quality=quality,
                                     constatus=constatus if constatus in (0, 1) else None)
        except AdminError as ex:
            return f'{ex}\r'
        with read_lock(engine.db, 'cli', CLI_WAIT):
            peer = engine.db.find_peer(call)
            show_q = peer.quality if peer is not None else 0
            show_c = int(peer.constatus) if peer is not None else 1
        if quality is not None and 9 < quality < 256:
            show_q = quality                # applied by the worker thread
        if constatus in (0, 1):
            show_c = constatus
        return ('L4-Parameter:\r--Call----Quality---ConStatus--\r'
                f'{call:<9s} {show_q:<3d}       {show_c:<1d}\r')

    # ---- LINKS -----------------------------------------------------------
    def cmd_links(self):
        engine = self._engine()
        if engine is None:
            return self._not_active()
        args = self._args()
        sysop = self._is_sysop()
        note = ''
        if args and args[0] in '+-':
            if not sysop:
                note = self.SYSOP_REQUIRED
            else:
                msg = self._links_change(engine, args)
                if msg:
                    return '\r' + msg
        return '\r' + note + cli_view.show_links(engine, sysop)

    def _links_change(self, engine, args: str) -> str:
        """ccplnk(): + / - TYP [P] PORT ALIAS:CALL [digi1 [digi2]] [INFO=text]"""
        mode, rest = args[0], args[1:].strip()
        info = ''
        if '=' in rest:
            head, info = rest.split('=', 1)
            rest = head.rsplit(' ', 1)[0] if ' ' in head else ''
            info = info.strip()
        words = rest.split()
        if len(words) < 3:
            return 'Syntax: L +/- TYP PORT ALIAS:CALL[-*] [Digi1 [Digi2]] [INFO=<text>]\r'
        typ = words.pop(0).upper()
        if words and words[0].upper() == 'P':
            return 'Proxy links are not supported by PoPT.\r'
        if typ not in LINK_TYPES:
            return 'Invalid link type.\r'
        if not words[0].isdigit():
            return 'Invalid Port!\r'
        port_id = int(words.pop(0))
        ident = words.pop(0) if words else ''
        alias, call = ident.split(':', 1) if ':' in ident else ('', ident)
        if not call and words:
            call = words.pop(0)
        call = norm_call(call)
        if not call or not call.replace('-', '').isalnum():
            return 'Invalid callsign.\r'
        if alias and not all(ch.isalnum() or ch in '#-_' for ch in alias):
            return 'Invalid ident.\r'
        digis = [norm_call(d) for d in words[:2]]
        try:
            if mode == '+':
                msg = engine.admin.link_add(typ, port_id, alias, call, digis, info)
                logger.info(f'{self._logTag}LINKS + {typ} {port_id} {alias}:{call} by {self._to_call_str}')
                return msg + '\r'
            if engine.admin.link_delete(port_id, call):
                logger.info(f'{self._logTag}LINKS - {port_id} {call} by {self._to_call_str}')
                return 'Link is deleted.\r'
        except AdminError as ex:
            return f'{ex}\r'
        return ''

    # ---- PARMS / L4PARMS -------------------------------------------------
    def cmd_parms(self):
        return self._parms('Parms:\r', PARMS_TAB)

    def cmd_l4parms(self):
        return self._parms('L4Parms:\r', L4PARMS_TAB)

    def _parms(self, name: str, table):
        engine = self._engine()
        if engine is None:
            return self._not_active()
        args = self._args().split()
        if args and args[0].startswith('?'):
            return self._parms_help(name, table, (args[0][1:] or ' '.join(args[1:2])).strip(), engine)
        number = 0
        note = ''
        if args:
            row = find_param(table, args[0])
            if row is not None:
                number = row[0]
                if len(args) > 1 and args[1].isdigit():
                    if not self._is_sysop():
                        note = self.SYSOP_REQUIRED
                    else:
                        try:
                            engine.admin.set_param(row[2], int(args[1]))
                            logger.info(f'{self._logTag}{name.strip()} {row[1]}={args[1]} by {self._to_call_str}')
                        except AdminError as ex:
                            return f'\r{ex}\r'
        params = self._current_params(engine)
        return '\r' + note + cli_view.show_parms(self._prefix(engine) + name, table, params, PARAM_LIMITS, number)

    def _parms_help(self, name: str, table, token: str, engine) -> str:
        """'PARMS ? [nr|name]': help from core/routing/param_doc (same texts as the GUI tooltips)."""
        from core.routing import param_doc
        lang = int(getattr(self._cliMain, 'cli_lang', 1) or 0)
        title = name.strip().rstrip(':')
        if not token:
            lines = [f'{title} ? <nr|name>']
            for num, label, key in table:
                line = f'{num:02d}:{label:<12s} {param_doc.cli_short("params." + key, lang)}'
                lines.append(line[:param_doc.CLI_WIDTH])
            return '\r' + '\r'.join(lines) + '\r'
        row = find_param(table, token)
        if row is None:
            return f'\r{title} ? {token[:20]}: ' + param_doc._t(('unbekannt', 'unknown'), lang) + '\r'
        value = self._current_params(engine).get(row[2], 0)
        head = f'{title} {row[0]:02d} {row[1]} = {value}'
        return '\r' + '\r'.join(param_doc.cli_help('params.' + row[2], lang, head)) + '\r'

    @staticmethod
    def _current_params(engine) -> dict:
        """The saved config: a change is visible before the worker thread reloaded it."""
        from cfg.popt_config import POPT_CFG
        from core.routing.config import normalize_routing_cfg
        params = dict(engine.params)
        params.update(normalize_routing_cfg(POPT_CFG.get_routing_cfg())['params'])   # old defaults migrated
        return params

    # ---- L3MHEARD --------------------------------------------------------
    def cmd_l3heard(self):
        engine = self._engine()
        if engine is None:
            return self._not_active()
        args = self._args()
        if args[:1] in ('=', '-') and not self._is_sysop():
            return '\r' + self.SYSOP_REQUIRED + cli_view.show_l3heard(engine, '')
        if self._is_sysop() and args.startswith('='):
            value = args[1:].strip()
            with read_lock(engine.db, 'cli', CLI_WAIT):
                num = engine.l3heard.set_max(int(value) if value.isdigit() else 0)
            return f'\r{self._prefix(engine)}Capacity set to {num} entries.\r'
        if self._is_sysop() and args.startswith('-'):
            with read_lock(engine.db, 'cli', CLI_WAIT):
                engine.l3heard.clear(norm_call(args[1:].strip()) if args[1:].strip() else '')
            args = ''
        return '\r' + cli_view.show_l3heard(engine, args)

    # ---- ROUTING (PoPT extension) ----------------------------------------
    def cmd_routing(self):
        get_engine = getattr(self._popt_handler, 'get_routing_engine', None)
        engine = get_engine() if callable(get_engine) else None
        if engine is None:
            return '\r # Routing engine not available\r'
        words = self._args().split()
        sub = words[0].upper() if words else ''
        if sub in ('ON', 'OFF', 'ENABLE', 'DISABLE', 'ALIAS'):
            if not self._is_sysop():
                return '\r' + self.SYSOP_REQUIRED + self._status(engine)
            try:
                return '\r' + self._routing_change(engine, sub, words[1:])
            except AdminError as ex:
                return f'\r{ex}\r'
        if sub in ('CHECK', 'BLOCK', 'UNBLOCK'):
            try:
                return '\r' + self._check(engine, sub, words[1:])
            except AdminError as ex:
                return f'\r{ex}\r'
        if sub == 'AUTO':
            try:
                return '\r' + self._auto(engine, words[1:])
            except (AdminError, ValueError) as ex:
                return f'\r{ex}\r'
        if sub == 'DEBUG':
            try:
                return '\r' + self._debug(engine, words[1:])
            except AdminError as ex:
                return f'\r{ex}\r'
        if sub == 'UNLOCK':
            # NETROM-107: release a link locked for 'two node programs behind one AXIP address' (sysop)
            if not self._is_sysop():
                return '\r' + self.SYSOP_REQUIRED
            if len(words) < 2:
                return '\rSyntax: ROUTING UNLOCK <call>|<ip:port> [port]\r'
            port_id = int(words[2]) if len(words) > 2 and words[2].isdigit() else None
            what = words[1] if ':' in words[1] else norm_call(words[1])
            engine.post('gui', 'axip_unlock', what, port_id)
            logger.info(f'{self._logTag}ROUTING UNLOCK by {self._to_call_str}')
            return f'\r{what}: release requested (see ROUTING LOG).\r'
        if sub == 'SHARE':
            try:
                return '\r' + self._share(engine, words[1:])
            except AdminError as ex:
                return f'\r{ex}\r'
        if sub == 'FLAP':
            if len(words) > 1 and words[1].upper() == 'DAMP':
                return '\r' + self._flap_damp(engine, words[2:])
            return '\r' + self._flap(engine, words[1:])
        if sub.startswith('LOCK'):
            return '\r' + self._locks(engine, words[1:])
        if sub.startswith('CIR'):
            return '\r' + self._circuits(engine)
        if sub.startswith('LOG'):
            num = int(words[1]) if len(words) > 1 and words[1].isdigit() else 20
            return '\r' + self._change_log(engine, num)
        if sub.startswith('STAT') or not sub:
            return '\r' + self._status(engine)
        return ('\r # ROUTING [STAT | CIRCUITS | LOG [n] | ON | OFF | ENABLE <call> [port] | '
                'DISABLE <call> [port] | ALIAS <alias> | CHECK [ON|OFF|CYCLIC|DEMAND|EFFECT|VERIFY|BACKOFF ON|OFF] | '
                'BLOCK <dest> <neighbour> | UNBLOCK <dest> <neighbour> | AUTO [... | EXPORTLOCK|TRANSITLOCK ON|OFF] | DEBUG ... | '
                'FLAP [hours] | FLAP DAMP [ON|OFF] | LOCKS [call] | UNLOCK <call>|<ip:port> [port] | SHARE [ALLOW|DENY <ip:port>]]\r')

    def _share(self, engine, words: list) -> str:
        """NETROM-107: ROUTING SHARE [ALLOW|DENY <ip:port>] - addresses with several nodes allowed (bridges)"""
        what = words[0].upper() if words else ''
        if what in ('ALLOW', 'DENY'):
            if not self._is_sysop():
                return self.SYSOP_REQUIRED
            if len(words) < 2:
                return f'Syntax: ROUTING SHARE {what} <ip:port>\r'
            addr = engine.admin.share_allow(words[1], what == 'ALLOW')
            logger.info(f'{self._logTag}ROUTING SHARE {what} by {self._to_call_str}')
            return f'{addr}: {"several nodes allowed" if what == "ALLOW" else "allowance taken back"}.\r'
        if what:
            return 'Syntax: ROUTING SHARE [ALLOW|DENY <ip:port>]\r'
        if not self._is_sysop():
            return self.SYSOP_REQUIRED          # addresses: sysop only
        allow = list(engine.axip_share.cfg.get('allow', []))
        return ('Addresses with several nodes allowed: ' + (', '.join(allow) if allow else 'none') + '\r')

    def _locks(self, engine, words: list) -> str:
        """ROUTING LOCKS [call]: export/transit/route locks (PRIO 10), read only, for everybody."""
        call = norm_call(words[0]) if words else ''
        with read_lock(engine.db, 'cli', CLI_WAIT):
            locks = engine.cli_locks()
            is_link = any(getattr(p, 'call', '') == call for p in engine.db.peers) if call else None
        return cli_view.show_locks(locks, call, is_link=is_link)

    def _flap(self, engine, words: list) -> str:
        """ROUTING FLAP [1..24]: nodes that flapped in the last hours (memory, no file I/O), damped links."""
        hours = int(words[0]) if words and words[0].isdigit() else 1
        hours = max(1, min(24, hours))
        with read_lock(engine.db, 'cli', CLI_WAIT):
            rows, rest = engine.flap_report(hours, 20)
        return cli_view.show_flaps(rows, hours, rest) + self._flap_damped(engine)

    @staticmethod
    def _flap_damped(engine) -> str:
        damp = getattr(engine, 'flap_damp', None)
        return cli_view.show_flap_damp(damp.view()) if damp is not None else ''

    def _flap_damp(self, engine, words: list) -> str:
        """NETROM-110: ROUTING FLAP DAMP [ON|OFF] - flap damping of wobbly links (switch: sysop)"""
        what = words[0].upper() if words else ''
        if what in ('ON', 'OFF'):
            if not self._is_sysop():
                return self.SYSOP_REQUIRED
            try:
                engine.admin.flap_damp_set(on=what == 'ON')
            except AdminError as ex:
                return f'{ex}\r'
            logger.info(f'{self._logTag}ROUTING FLAP DAMP {what} by {self._to_call_str}')
            return f'Flap damping {"on" if what == "ON" else "off"}.\r'
        if what:
            return 'Syntax: ROUTING FLAP DAMP [ON|OFF]\r'
        return self._flap_damped(engine)

    DEBUG_SYNTAX = ('Syntax: ROUTING DEBUG [<category>|ALL ON|OFF | FRAMES ON|OFF [call ...] | '
                    'ANON ON|OFF | BUNDLE [note] | MARK <text> | STATUS <0..1440 min>|NOW | '
                    'SIZE <1..100 MB> <1..50 files>]\r')

    def _debug(self, engine, words: list) -> str:
        """ROUTING DEBUG (PoPT): routing debug log and debug bundle for remote debugging."""
        from core.routing.debug_log import LOG, CATEGORIES, get as get_debug_log
        from core.routing.debug_bundle import create_bundle_async
        upper = [w.upper() for w in words]
        admin = engine.admin
        note = ''
        if upper and not self._is_sysop():
            note, upper = self.SYSOP_REQUIRED, []    # display for everyone, changes and bundle: sysop
        if upper and upper[0] == 'MARK':
            if len(words) < 2:
                return self.DEBUG_SYNTAX
            line = LOG.mark(' '.join(words[1:]), by=self._to_call_str)
            return f'Written to routing.log: {line}\r'
        if upper and upper[0] == 'STATUS' and len(upper) == 2 and upper[1] == 'NOW':
            with read_lock(engine.db, 'cli', CLI_WAIT):
                text = engine.status_block()
            get_debug_log('status').info(text)
            return text.replace('\n', '\r') + '\r'
        if upper and upper[0] == 'STATUS' and len(upper) == 2 and upper[1].isdigit():
            admin.debug_set(status_min=int(upper[1]))
            logger.info(f'{self._logTag}ROUTING DEBUG {" ".join(upper)} by {self._to_call_str}')
            upper = []
        if upper and upper[0] == 'SIZE' and len(upper) == 3 and upper[1].isdigit() and upper[2].isdigit():
            admin.debug_set(log_mb=int(upper[1]), log_files=int(upper[2]))
            logger.info(f'{self._logTag}ROUTING DEBUG {" ".join(upper)} by {self._to_call_str}')
            upper = []
        if upper and upper[0] == 'BUNDLE':
            note = ' '.join(words[1:])[:80]
            create_bundle_async(engine, note=f'CLI {self._to_call_str}: {note}'.strip())
            logger.info(f'{self._logTag}ROUTING DEBUG BUNDLE by {self._to_call_str}')
            return ('Debug bundle is being written to data/logs/ (popt_debug_*.zip). '
                    'ROUTING DEBUG shows the file name when it is ready.\r')
        if upper:
            on = upper[-1] == 'ON'
            if upper[-1] not in ('ON', 'OFF') and not (upper[0] == 'FRAMES' and len(upper) > 2):
                return self.DEBUG_SYNTAX
            if upper[0] == 'FRAMES':
                if upper[1] not in ('ON', 'OFF'):
                    return self.DEBUG_SYNTAX
                admin.debug_set(frames=upper[1] == 'ON', frame_calls=upper[2:] if upper[1] == 'ON' else [])
            elif upper[0] in ('ANON', 'ANONYMIZE') and len(upper) == 2:
                admin.debug_set(anonymize=on)
            elif len(upper) == 2 and (upper[0] == 'ALL' or upper[0].lower() in CATEGORIES):
                cats = set(LOG.cfg.get('categories', []))
                chosen = set(CATEGORIES) if upper[0] == 'ALL' else {upper[0].lower()}
                cats = cats | chosen if on else cats - chosen
                admin.debug_set(categories=sorted(cats))
            else:
                return self.DEBUG_SYNTAX
            logger.info(f'{self._logTag}ROUTING DEBUG {" ".join(upper)} by {self._to_call_str}')
        st = LOG.status()
        return note + (f"Debug log : {st['file'] or '(not active)'}  ({st['log_mb']} MB x {st['log_files']})\r"
                f"Status    : {'every ' + str(st['status_min']) + ' min' if st['status_min'] else 'off'}\r"
                f"Debug     : {' '.join(st['categories']) or '-'}"
                f"{'  (env: ' + ' '.join(st['env']) + ')' if st['env'] else ''}\r"
                f"Categories: {' '.join(CATEGORIES)}\r"
                f"Frames    : {'on' if st['frames'] else 'off'}"
                f"{' ' + ' '.join(st['frame_calls']) if st['frame_calls'] else ''}\r"
                f"Anonymize : {'on' if st['anonymize'] else 'off'}\r"
                f"Bundle    : {st['last_bundle'] or '-'}\r")

    CHECK_SWITCH = {'CYCLIC': 'cyclic', 'DEMAND': 'on_demand', 'EFFECT': 'effect', 'PASSIVE': 'passive',
                    'HISTORY': 'history', 'VERIFY': 'verify', 'BACKOFF': 'backoff'}

    AUTO_SYNTAX = ('Syntax: ROUTING AUTO [ON|OFF | PORT <n> <0..4> | KM <0..20000> | UNKNOWN ON|OFF | '
                   'MAX <1..100> | IDLE <min> | EXPORTLOCK ON|OFF | TRANSITLOCK ON|OFF]\r')

    def _auto(self, engine, words: list) -> str:
        """ROUTING AUTO: autorouting (TNN L4AUTO) with distance filter. Changes: sysop only."""
        words = [w.upper() for w in words]
        note = ''
        if words and not self._is_sysop():
            note, words = self.SYSOP_REQUIRED, []
        if words:
            admin = engine.admin
            key = words[0]
            if key in ('ON', 'OFF') and len(words) == 1:
                # global switch (GUI-103): the port modes stay stored
                admin.auto_enable(key == 'ON', self._to_call_str)
            elif key == 'PORT' and len(words) == 3 and words[1].isdigit() and words[2] in '01234':
                admin.auto_set(ports={int(words[1]): int(words[2])})
            elif key == 'KM' and len(words) == 2 and words[1].isdigit():
                admin.auto_set(max_km=int(words[1]))
            elif key == 'UNKNOWN' and len(words) == 2 and words[1] in ('ON', 'OFF'):
                admin.auto_set(unknown=words[1] == 'ON')
            elif key == 'MAX' and len(words) == 2 and words[1].isdigit():
                admin.auto_set(max_links=int(words[1]))
            elif key == 'IDLE' and len(words) == 2 and words[1].isdigit():
                admin.auto_set(idle_min=int(words[1]))
            elif key in ('EXPORTLOCK', 'TRANSITLOCK') and len(words) == 2 and words[1] in ('ON', 'OFF'):
                admin.auto_set(**{'lock_export' if key == 'EXPORTLOCK' else 'lock_transit': words[1] == 'ON'})
            else:
                return self.AUTO_SYNTAX
            logger.info(f'{self._logTag}ROUTING AUTO {" ".join(words)} by {self._to_call_str}')
        with read_lock(engine.db, 'cli', CLI_WAIT):
            snap = engine.auto.snapshot()
        return note + cli_view.show_auto(snap)

    def _check(self, engine, sub: str, words: list) -> str:
        """ROUTING CHECK / BLOCK / UNBLOCK (PoPT, Phase 7). Changes: sysop only."""
        words = [w.upper() for w in words]
        note = ''
        if sub == 'CHECK' and words and words[0] == 'LOCKLOG':        # NETROM-119, read only: everybody
            if len(words) > 2 or (len(words) == 2 and not (words[1].isdigit() and 1 <= int(words[1]) <= 500)):
                return 'Syntax: ROUTING CHECK LOCKLOG [1..500]\r'
            with read_lock(engine.db, 'cli', CLI_WAIT):
                entries = engine.db.lock_log.entries(int(words[1]) if len(words) == 2 else 20)
            return cli_view.show_lock_log(entries)
        if (sub in ('BLOCK', 'UNBLOCK') or words) and not self._is_sysop():
            note, sub, words = self.SYSOP_REQUIRED, 'CHECK', []
        admin = engine.admin
        if sub in ('BLOCK', 'UNBLOCK'):
            if len(words) != 2:
                return f'Syntax: ROUTING {sub} <destination> <neighbour>\r'
            changed = admin.check_block(words[0], words[1], sub == 'BLOCK')
            logger.info(f'{self._logTag}ROUTING {sub} {words[0]} {words[1]} by {self._to_call_str}')
            return f"{words[0]} via {words[1]}: {'blocked' if sub == 'BLOCK' else 'released'}" \
                   f"{'' if changed else ' (unchanged)'}.\r"
        if words:
            if words[0] in ('ON', 'OFF'):
                # ON/OFF: both automatic triggers (on demand and cyclic)
                admin.check_set(on_demand=words[0] == 'ON', cyclic=words[0] == 'ON')
            elif words[0] in self.CHECK_SWITCH and len(words) == 2 and words[1] in ('ON', 'OFF'):
                admin.check_set(**{self.CHECK_SWITCH[words[0]]: words[1] == 'ON'})
            elif words[0] == 'RECHECK' and len(words) == 2 and words[1].isdigit() and int(words[1]) <= 240:
                admin.check_set(recheck_min=int(words[1]))
            elif words[0] == 'CYCLICGAP' and len(words) == 2 and words[1].isdigit() and int(words[1]) <= 86400:
                admin.check_set(cyclic_gap=int(words[1]))     # NETROM-113: own gap of the cyclic checks
            elif words[0] == 'LINKS' and self._check_links(engine, words[1:]):
                pass                                            # R78 audit A8: check.links was file only
            else:
                return ('Syntax: ROUTING CHECK [ON|OFF | CYCLIC|DEMAND|EFFECT|PASSIVE|HISTORY|VERIFY|BACKOFF '
                        'ON|OFF | RECHECK <0..240 min, 0 = automatic> | CYCLICGAP <0..86400 s, 0 = minimum gap> '
                        '| LINKS ALL|+|- <call> ... | LOCKLOG [1..500]]\r')
            logger.info(f'{self._logTag}ROUTING CHECK {" ".join(words)} by {self._to_call_str}')
        with read_lock(engine.db, 'cli', CLI_WAIT):
            snap = engine.check.snapshot()
        return note + cli_view.show_check(snap)

    @staticmethod
    def _check_links(engine, words: list) -> bool:
        """ROUTING CHECK LINKS ALL | + <call> ... | - <call> ...: the links whose ways the check tests (empty: all,
        param_doc check.links). False: syntax (nothing changed)."""
        if words == ['ALL']:
            engine.admin.check_set(links=[])
            return True
        calls = [norm_call(w) for w in words[1:]]
        if not words or words[0] not in ('+', '-') or not calls or not all(map(is_valid_call, calls)):
            return False
        engine.admin.check_links(calls, add=words[0] == '+')
        return True

    def _routing_change(self, engine, sub: str, words: list) -> str:
        admin = engine.admin
        if sub in ('ON', 'OFF'):
            admin.set_enabled(sub == 'ON')
            logger.info(f'{self._logTag}ROUTING {sub} by {self._to_call_str}')
            return f'Routing {"enabled" if sub == "ON" else "disabled"}.\r'
        if sub == 'ALIAS':
            if not words:
                return f'Alias: {engine.alias}\r'
            return f'Alias set to {admin.set_alias(words[0])}.\r'
        if not words:
            return f'Syntax: ROUTING {sub} <call> [port]\r'
        port_id = int(words[1]) if len(words) > 1 and words[1].isdigit() else None
        count = admin.link_set(words[0], port_id, enabled=(sub == 'ENABLE'))
        if not count:
            return 'Call does not stand in the links List!\r'
        logger.info(f'{self._logTag}ROUTING {sub} {words[0]} by {self._to_call_str}')
        return f'{count} link(s) {"enabled" if sub == "ENABLE" else "disabled"}.\r'

    @staticmethod
    def _status(engine) -> str:
        snap = engine.snapshot()
        status = snap['status']
        peers = snap['peers']
        up = sum(1 for p in peers if p['link_state'] == 'up' or p['internal'])
        text = (f"Routing:  {status['status']}\r"
                f"Node:     {cli_view.node_id(engine) or '-'}\r"
                f"Links:    {up}/{len(peers)} up\r"
                f"Nodes:    {len(snap['nodes'])}\r"
                f"Circuits: {len(snap['circuits'])}\r")
        counters = status.get('counters', {})
        if counters:
            text += 'Counters:\r'
            items = sorted(counters.items())
            for i in range(0, len(items), 3):
                text += ''.join(f'  {k:<18s}{v:>7d}' for k, v in items[i:i + 3]) + '\r'
        return text

    @staticmethod
    def _circuits(engine) -> str:
        """L4 circuits (TNN USER/CIRCUIT view, diagnostics)."""
        with read_lock(engine.db, 'cli', CLI_WAIT):
            cirs = [cir.snapshot() for cir in engine.l4.active()]
        text = 'Ci-State------User------Node------Win-Vs-Vr-TxQ-SRTT\r'
        for cir in cirs:
            text += (f"{cir['index']:2d} {cir['state'][:9]:<9s} {cir['user_call']:<9s} {cir['l3node']:<9s}"
                     f"{cir['window']:3d} {cir['vs']:2d} {cir['vr']:2d} {cir['txq']:3d} {cir['srtt']:4d}\r")
        return text if cirs else text + 'No circuits.\r'

    @staticmethod
    def _change_log(engine, num: int) -> str:
        with read_lock(engine.db, 'cli', CLI_WAIT):
            changes = list(engine.db.changes[-max(1, min(num, 200)):])
        return ''.join(f"{time.strftime('%H:%M:%S', time.localtime(ts))} {kind:<6s} {text}\r"
                       for ts, kind, text in changes) or 'No changes.\r'
