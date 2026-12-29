""" Facade of the converse for the rest of PoPT (popt_core, cliConv).

The work is done by the Tk-free engine in converse/; this module keeps the old class
names and methods. Users are keyed by their connection object, not by ch_index (F8:
L4 sessions and Telnet share ch_index values with AX.25 connections).

Host links (V2b): configured partners (POPT_CFG converse 'host_links', master switch
'host_enabled', off by default) are dialed over AX.25 (L2 with digis) and accepted when they
type 'convers'. Transport only; the protocol is in converse/hostcmds.py.
"""
import logging
import os
import threading
import time
import weakref

from cli.cli_send import send_cli
from cfg.constant import CFG_data_path, LO_CONV_DEF_CH_NAME, VER, CLI_TYP_NODE, CLI_TYP_CONVERSE, SERVICE_CH_START
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from cfg.converse_const import HOST_LIMITS
from converse.engine import ConverseEngine
from converse.pers_store import FILE_NAME as PERS_FILE_NAME
from cfg.converse_cfg import normalize_host_link, normalize_hostname, normalize_station_call, base_call, \
    MAX_HOST_LINKS, converse_local_entry
from converse.permlinks import PermLinks, LOOP_REASON
from converse.hostproto import PREFIX as _HOST_PREFIX, STALE_REASON
from core.shutdown_steps import ShutdownStep

# Settings of converse_cfg that go into the engine limits
_HOST_PREFIX_BYTES = _HOST_PREFIX.encode('latin-1')
_ENGINE_KEYS = ('rate_lines', 'rate_window', 'trace')
NO_L4_REASON = 'NET/ROM not available'
TCP_LOGIN    = 15.0     # s an incoming TCP link has for its /..HOST exchange (DEV-Security, S2)
DOWN_GRACE   = 300.0    # s an active partner may be down before it is a condition (warning)
LEARNED_SHOW = 600.0    # s a taken over partner name stays an 'info' condition
# every key of cfg/converse_cfg.HOST_LIMIT_RANGES (R73 gap audit L2: links_max, host_timeout, link_fwd_lines and
# link_fwd_len were allowed by the config but never taken over); a lower links_max refuses new links only
_HOST_LIMIT_KEYS = ('link_rate_lines', 'link_rate_window', 'link_queue', 'remote_users_max', 'dests_max',
                    'dump_max', 'chan_per_remote', 'remote_members_link',
                    'links_max', 'host_timeout', 'link_fwd_lines', 'link_fwd_len')


class ConverseChannel:
    """ Read-only view of one engine channel (compatibility) """

    def __init__(self, engine: ConverseEngine, number: int):
        self._engine = engine
        self._channel_numb = int(number)

    def get_channel_members(self):
        """ {connection: connection} of the local members (copy) """
        return {handle: handle for handle in self._engine.channel_members(self._channel_numb)}

    def get_channel_name(self):
        if self._channel_numb == 0:
            return str(LO_CONV_DEF_CH_NAME)
        return f"Channel {self._channel_numb}"

    def get_participant_count(self):
        return len(self._engine.channel_members(self._channel_numb))


class ConverseShutdownStep(ShutdownStep):
    """ PoPT exit: users and links end; port reinit: only the host links on that port """
    name = 'converse'

    def __init__(self, converse):
        self._converse = converse

    def begin(self, port_id=None):
        self._converse.shutdown_links(port_id)

    def pending(self, port_id=None):
        return [f"Converse link {name}" for name in self._converse.open_links(port_id)]


AUDIT_TEXT_MAX = 80     # SECURITY>CORE-116: nick / personal text in the audit of user_store_set


class LocalConverse:
    PERS_FILE = os.path.join(CFG_data_path, PERS_FILE_NAME)

    def __init__(self, port_handler=None, hostname: str = '', limits: dict = None, clock=time.time):
        logger.info("Local-Converse: Init")
        self._port_handler = port_handler
        self._fixed_host   = hostname
        self._engine = ConverseEngine(hostname=hostname, limits=limits, version=VER, clock=clock)
        self._permlinks    = PermLinks(clock)
        self._engine.partner_rows = self.link_rows
        self._engine.help_provider = self._help_text
        self._engine.hostname_hook = self.set_hostname
        self._engine.guard_hook = self._store_guard
        self._engine.audit_hook = self._ban_audit
        self._engine.restart_hook = self.restart_links
        self._engine.host_learned = self._host_learned
        if port_handler is not None:
            # R73 user bug: nick and personal text over a restart (a facade without PoPT: memory only)
            self._engine.set_pers_path(self.PERS_FILE)
        # Guards _permlinks, _conn_peer, _opened, _host_wait, _close_reason (port threads and core clock).
        # Never held while the engine or a connection is called.
        self._plock        = threading.RLock()
        self._conn_peer    = {}     # transport connection -> PermLink (outgoing and incoming)
        self._bridges      = {}     # handle of a text bridge (e.g. Meshtastic) -> name of the bridge
        self._langs        = {}     # handle of a local user -> language index (for /help)
        self._help         = None   # ConverseHelp, made at the first /help
        self._opened       = set()  # outgoing connections whose link is open in the engine
        self._host_wait    = {}     # outgoing connection -> time 'convers' was sent (HOST not yet)
        self._close_reason = {}     # connection -> reason of an engine-side disconnect
        self._host_enabled = False
        self._host_ssid    = 0
        self._station_call = ''     # own converse station (PRIO 55); '' = node call with host_ssid
        self._nodes_entry = None    # the station's NODES alias as routing 'local' entry (U2), None = off
        self._nodes_seen = False    # settings read once (the routing engine reads them itself at start)
        self._web_hostnet  = False  # web users visible in the host network (PRIO 42, default off)
        self._admin_needs_sys = False   # N118: the admin list only with a SYS login (default off)
        self._l4_warned    = set()
        self._logged       = {}     # (topic, key) -> (text, time): repeated log lines throttled
        self._unproven_logged = weakref.WeakSet()   # links whose unproven call is logged: once per link (CORE-113)
        self._learned      = {}     # partner name -> host name announced, not yet stored
        self._learned_at   = {}     # partner name -> (host name, time) stored (info condition)
        self._down_since   = {}     # partner name -> time since an active partner is not up
        self._log_pending  = False  # state line waits for the routing engine (core start)
        self._tcp_server   = None   # cli.converse_tcp.TcpServer, made when the server is switched on
        self._tcp_login    = {}     # incoming TCP link -> time it came (login deadline)
        self._tcp_pending  = {}     # incoming TCP link -> PermLink, while the partner's running link stays
        self._tcp_up       = {}     # TCP link -> partner name, audited 'link_up' (link_down follows)
        self.reload_cfg(limits)
        get_coord = getattr(port_handler, 'get_shutdown_coordinator', None)
        if callable(get_coord):
            try:
                get_coord().register(ConverseShutdownStep(self))
            except Exception as ex:
                logger.warning(f"Converse: no shutdown step: {ex}")

    @property
    def engine(self) -> ConverseEngine:
        return self._engine

    ##########################################
    def add_participant(self, connection, channel: int = 0, encoding: str = 'UTF-8', sysop: bool = False,
                        lang: int = 1, may_admin: bool = False) -> bool:
        """ Login of a connection. False: refused (e.g. the call is already logged in).
        lang: language index of the user (LANG_IND), for /help; may_admin: the frontend proved the
        call (no telnet guest, no call taken from text of the other side) - only then the converse
        admin list applies (SECURITY>CONVERSE-12) """
        self._langs[connection] = lang
        def sink(data: bytes, _conn=connection):
            send_cli(_conn, data, use_prp=True)
        self._ensure_hostname()
        ok = self._engine.login(connection,
                                str(connection.to_call_str),
                                sink,
                                encoding=encoding,
                                channel=channel,
                                sysop=sysop,
                                host=str(getattr(connection, 'my_call_str', '') or ''),
                                on_air=self._on_air(connection),
                                may_admin=self._may_admin(connection, may_admin, sysop))
        if not ok:
            # set before the login (its greeting may already use /help), dropped again (review R21c)
            self._langs.pop(connection, None)
        return ok

    _VIRTUAL_PORT_TYPES = ('TELNET', 'TNC2-EMU', 'INTERN')     # as gui radio_ports (no gui import here)
    try:
        from cfg.port_kind import RADIO_PORT_TYPES as _RADIO
    except Exception:       # noqa: BLE001 - an older cfg: the known AX.25 radio types
        _RADIO = frozenset(('KISSSER', 'KISSTCP', '6PACK', 'AX25KERNEL', 'AGWPE-TCP'))
    _ADMIN_PORT_TYPES = frozenset(_RADIO) - {'MESHTASTIC', 'MESHCORE'}
    del _RADIO

    def _may_admin(self, connection, proven, sysop) -> bool:
        """ May the converse admin list apply to this login (KOORDINATION 22.12., SECURITY>CONVERSE-12)?
        - the frontend proved the call (no telnet guest, no call from an alias/reconnect line)
        - by call alone only over AX.25 / NET/ROM; over a virtual port (Telnet, TNC2 emulation, intern)
          only with the verified SYS login; web, mesh and other bridges never (bridge_login)
        - admin_needs_sys on: always only with the SYS login
        Fail closed. """
        try:
            if proven is not True:
                return False
            if self._admin_needs_sys or not self._ax25_for_sure(connection):
                return sysop is True
            return True
        except Exception as ex:
            log_throttled(logger, logging.WARNING, ('converse-may-admin', type(ex).__name__),
                          f"Converse: admin check failed ({ex!r}), no admin rights")
            return False

    def _ax25_for_sure(self, connection) -> bool:
        """ The strict twin of _on_air for the admin question (SECURITY>CONVERSE-14 NIT): _on_air takes an
        unclear way as 'on the air' (the safe side of the radio boundary); here unclear means 'not AX.25',
        so only the SYS login gives admin rights. Allowed: the AX.25 radio port types of
        cfg.port_kind.RADIO_PORT_TYPES without the meshes (MESHTASTIC, MESHCORE: a text bridge, coordinator
        22.12.); AXIP is AX.25 over the internet, its call as claimed as over Telnet.
        NET/ROM: the user call is what the origin node wrote into the CONREQ, it is only as good as the
        neighbour that brought it - by call alone only when that neighbour is linked on such a radio port
        (bug hunt 22.12.: a NET/ROM neighbour over AXIP, or one the routing engine does not know and files
        under port 0, made any claimed call a converse admin). """
        if getattr(connection, 'net_label', '') == 'NET/ROM':
            return self._admin_port(self._netrom_neighbour_port(connection))
        return self._admin_port(getattr(connection, 'port_id', None))

    @staticmethod
    def _netrom_neighbour_port(connection):
        """ Port of the neighbour the frames of this incoming NET/ROM circuit came from (circuit.rx_peer,
        set by the L4 at the CONREQ and on every frame); None when unclear.
        Not the route back to circuit.l3node: l3node is the origin node the CONREQ claims, and its best
        route may well be on a radio port while the CONREQ came over an AXIP neighbour (review of
        d0b7b405: the origin node is as claimed as the user call). """
        try:
            cir = getattr(connection, 'circuit', None)
            if cir is None or getattr(cir, 'outgoing', True) is not False:
                return None         # no circuit, or our own outgoing one: no user call to trust
            return getattr(getattr(cir, 'rx_peer', None), 'port_id', None)
        except Exception:
            return None             # unclear

    def _admin_port(self, port_id) -> bool:
        """ port_id is a running AX.25 radio port (see _ax25_for_sure); unclear = False """
        if port_id is None or isinstance(port_id, bool) or not isinstance(port_id, int):
            return False
        try:
            port = self._port_handler.get_port_by_index(port_id) if self._port_handler is not None else None
        except Exception:
            return False            # no running port: unclear
        if port is None or getattr(port, 'is_virtual_port', False) is True:
            return False
        try:
            from cfg.popt_config import POPT_CFG
            typ = str((POPT_CFG.get_port_CFG_fm_id(port_id) or {}).get('parm_PortTyp', '')).upper()
        except Exception:
            return False            # config not readable: unclear
        return typ in self._ADMIN_PORT_TYPES

    def admin_needs_sys(self) -> bool:
        return self._admin_needs_sys

    def set_admin_needs_sys(self, on: bool, who: str = '') -> tuple:
        """ Sysop only (converse window, Rights): stored, applies to the next login; audited """
        def change(cfg):
            cfg['admin_needs_sys'] = on is True
            return True, ''
        ok, text = self._store(change)
        if ok:
            self._role_audit('admin_needs_sys_on' if on is True else 'admin_needs_sys_off', who)
        return ok, text

    def _on_air(self, connection) -> bool:
        """ Is the user on the air (radio boundary, PRIO 56)? NET/ROM always (the way is not known),
        AX.25 unless the port is virtual (Telnet, TNC2 emulation, intern). Unknown: on the air. """
        if getattr(connection, 'net_label', '') == 'NET/ROM':
            return True
        port_id = getattr(connection, 'port_id', None)
        if port_id is None:
            return True
        try:
            port = self._port_handler.get_port_by_index(port_id) if self._port_handler is not None else None
        except Exception:
            port = None             # no running port (port reinit, tests): decided by its config below
        if port is not None and getattr(port, 'is_virtual_port', False):
            return False
        try:
            from cfg.popt_config import POPT_CFG
            typ = str((POPT_CFG.get_port_CFG_fm_id(port_id) or {}).get('parm_PortTyp', '')).upper()
        except Exception:
            typ = ''                # config not readable: on the air (the safe side of the boundary)
        return typ not in self._VIRTUAL_PORT_TYPES

    # Text bridges (DEV-Meshtastic and others): a user that is no AX.25 connection.
    def bridge_login(self, handle, call: str, sink, channel: int = 0, encoding: str = 'UTF-8',
                     bridge: str = 'bridge', lang: int = 1) -> bool:
        """ Logs a bridge user in as a local user, never as sysop. handle: any hashable object of
        the bridge, unique per user. sink(bytes) gets the output in the given encoding; it is called
        outside the converse locks, from the thread that caused the output. False: refused
        (double login in the network, closed, blocked station). """
        self._ensure_hostname()
        if handle is None or not callable(sink):
            return False
        if self._bridge_blocked(call, bridge):
            return False
        web = str(bridge) == 'web'
        # web users (PRIO 42): '(web)' in /who on this host; in the host network only if the sysop
        # allows it (web_hostnet, default off). Read at login: a change applies to the next login
        ok = self._engine.login(handle, str(call), sink, encoding=encoding,
                                channel=self._bridge_channel(channel), sysop=False,
                                tag='web' if web else '', local_only=web and not self._web_hostnet)
        if ok:
            self._bridges[handle] = str(bridge or 'bridge')[:16]
            self._langs[handle] = lang
        return ok

    def _bridge_blocked(self, call, bridge) -> bool:
        """ L12 for every bridge, in one place (the AX.25 way checks in ConverseCLI): a blocked
            station never gets in. Fail-closed: an error of the check refuses the login. """
        try:
            from UserDB.rights_manager import is_blocked
            blocked = bool(is_blocked(str(call or '')))
        except Exception as ex:
            self._log_once('bridge_block', str(bridge), logging.ERROR,
                           f"Converse: block check for a {bridge} login failed, refused: {ex}")
            return True
        if blocked:
            self._log_once('bridge_block', str(call).upper(), logging.WARNING,
                           f"Converse: blocked station {str(call).upper()} refused ({bridge})")
        return blocked

    @staticmethod
    def _bridge_channel(channel) -> int:
        if isinstance(channel, bool) or not isinstance(channel, int) or not 0 <= channel <= 32767:
            return 0
        return channel

    def bridge_input(self, handle, line: bytes) -> bool:
        """ One line of a bridge user (without CR). False: not logged in (any more) """
        if handle not in self._bridges:
            return False
        if not self._engine.on_line(handle, bytes(line)):
            self._bridges.pop(handle, None)
            return False
        return True

    def bridge_logout(self, handle, reason: str = '/quit'):
        """ Safe to call more than once """
        self._bridges.pop(handle, None)
        self._langs.pop(handle, None)
        self._engine.logout(handle, reason)

    def online_text(self, sysop: bool = False, encoding: str = 'UTF-8') -> bytes:
        """ CONV O at the node prompt (DEV-CLI): who is in which channel, without logging in """
        text = self._engine.online_text(sysop=sysop)
        return text.encode(encoding or 'UTF-8', 'replace')

    def remove_participant(self, connection, reason: str = '/quit'):
        """ Safe to call more than once (conn_cleanup runs on every cron tick in L3 state 0) """
        self._langs.pop(connection, None)
        with self._plock:
            self._unproven_logged.discard(connection)
        self._engine.logout(connection, reason)

    def _help_text(self, arg: str, user) -> str:
        """ help_provider of the engine: /help from data/help/<lang>/converse/ ('' = built-in) """
        try:
            if self._help is None:
                from cli.converse_help import ConverseHelp
                self._help = ConverseHelp()
            return self._help.text(arg, user, self._langs.get(user.handle, 1))
        except Exception as ex:
            logger.warning(f"Converse: help not available: {ex}")
            return ''

    def node_cmd_ok(self, connection) -> bool:
        """ Flood protection for a '!' node command from the converse (R75 F3) """
        return self._engine.node_cmd_ok(connection)

    def is_participant(self, connection) -> bool:
        return self._engine.is_logged_in(connection)

    def on_line(self, connection, line: bytes) -> bool:
        """ One input line without CR. False: the user has left the converse """
        return self._engine.on_line(connection, line)

    def broadcast_to_channel(self, message: bytes, connection):
        """ Text of a participant to its channel (old API) """
        for line in bytes(message).replace(b'\n', b'\r').split(b'\r'):
            if line and not line.startswith(b'/'):
                self._engine.on_line(connection, line)

    def broadcast_sysMsg_to_converse(self, message: bytes, connection=None):
        self._engine.system_message(bytes(message).decode('UTF-8', 'replace').strip('\r'),
                                    exclude=connection)

    def _routing_ready(self) -> bool:
        """ False while the core is still being built: LocalConverse comes before the routing engine
        (PoPTCore.__init__), get_routing_engine() then raises (live 2.127.41) """
        if self._port_handler is None:
            return True
        try:
            self._port_handler.get_routing_engine()
        except AttributeError:
            return False
        return True

    def _nodes_alias_changed(self, entry):
        """ NODES alias or converse station changed: the routing engine reads the config again (its
        hook adds the station as local station, cfg.converse_cfg.with_converse_alias). The first read
        at start needs no reload: the engine reads it itself when it starts. """
        old, self._nodes_entry = self._nodes_entry, entry
        if old == entry or (old is None and not getattr(self, '_nodes_seen', False)):
            self._nodes_seen = True
            return
        self._nodes_seen = True
        if self._port_handler is None or not self._routing_ready():
            return
        try:
            engine = self._port_handler.get_routing_engine()
            reload = getattr(engine, 'reload_config', None)
            if callable(reload):
                reload()
                logger.info(f"Converse: NODES alias {'%s:%s' % (entry['alias'], entry['call']) if entry else 'off'}"
                            f" -> routing config reloaded")
        except Exception as ex:
            logger.warning(f"Converse: routing not told about the NODES alias: {ex}")

    def _node_call(self) -> str:
        """ Converse host name: the node call of the routing, else the first NODE station
        (sorted), else '' (then the engine takes the own call of the first login) """
        try:
            engine = self._port_handler.get_routing_engine() \
                if self._port_handler is not None and self._routing_ready() else None
            call = str(getattr(engine, 'node_call', '') or '')
            if call:
                return call
            from cfg.popt_config import POPT_CFG
            nodes = sorted(POPT_CFG.get_stat_CFGs_by_typ(CLI_TYP_NODE))
            return nodes[0] if nodes else ''
        except Exception as ex:
            self._log_once('node_call', '', logging.WARNING, f"Converse: no node call for the host name: {ex}")
            return ''

    ##########################################
    # Settings
    def reload_cfg(self, limits: dict = None):
        """ (Re)reads POPT_CFG['converse']. Host links only with host_enabled (off by default). """
        try:
            from cfg.popt_config import POPT_CFG
            cfg = POPT_CFG.get_converse_cfg()
        except Exception as ex:
            logger.warning(f"Converse: no settings, defaults used: {ex}")
            cfg = {}
        new = {k: cfg[k] for k in _ENGINE_KEYS if k in cfg}
        # the built-in value first: a setting taken away from host_limits counts again at once (R73), not only
        # after a restart
        new.update({k: HOST_LIMITS[k] for k in _HOST_LIMIT_KEYS})
        host_limits = cfg.get('host_limits', {})
        if isinstance(host_limits, dict):
            new.update({k: host_limits[k] for k in _HOST_LIMIT_KEYS if isinstance(host_limits.get(k), int)})
        new.update(limits or {})
        self._engine.limits.update(new)
        self._host_enabled = cfg.get('host_enabled') is True
        self._web_hostnet = cfg.get('web_hostnet') is True
        self._admin_needs_sys = cfg.get('admin_needs_sys') is True
        try:
            self._host_ssid = min(max(int(cfg.get('host_ssid', 0)), 0), 15)
        except (TypeError, ValueError):
            self._host_ssid = 0
        self._station_call = normalize_station_call(cfg.get('station_call', ''))
        self._nodes_alias_changed(converse_local_entry(cfg))
        hostname = normalize_hostname(cfg.get('hostname', ''))
        if not self._fixed_host and hostname != self._engine.hostname:
            node_name = ConverseEngine.name_of(self._node_call())
            if (hostname or node_name) == (self._engine.hostname or node_name):
                pass                                    # same effective name
            elif self._engine.link_items() or self.open_links():
                # the name is the identity of the open host links: changed with the next start
                logger.warning("Converse: new converse name not used while host links are open")
            elif hostname or self._routing_ready():
                # '' = node call; without a node call yet it is taken at the first login/link
                self._engine.hostname = hostname or node_name
            # else: core start, routing engine not built yet: the node call is taken later
            # (clock, first login or link; _ensure_hostname), never a provisional name
        # partners are kept with the master switch off too (shown as 'off', never dialed or accepted)
        entries = cfg.get('host_links', [])
        with self._plock:
            dropped = self._permlinks.configure(entries if isinstance(entries, list) else [])
        if dropped:
            logger.warning(f"Converse: {len(dropped)} host link entries are invalid and not used")
        self._engine.guard.configure(cfg.get('guard'))
        self._engine.set_roles(cfg.get('admins') or [],
                               [(c.get('call'), c.get('channel')) for c in cfg.get('chanops') or []
                                if isinstance(c, dict)],
                               needs_sys=cfg.get('admin_needs_sys') is True)
        self._close_orphans()
        self._tcp_server_cfg(cfg)
        if self._routing_ready():
            self._log_state()
        else:
            self._log_pending = True        # core start: logged at the first clock tick

    def _tcp_server_cfg(self, cfg: dict):
        """ TCP server (PRIO 56 S2): only with the master switch and tcp_listen (both off by default) """
        run = self._host_enabled and cfg.get('tcp_listen') is True
        if not run and self._tcp_server is None:
            return
        if self._tcp_server is None:
            from cli.converse_tcp import TcpServer
            self._tcp_server = TcpServer(self._tcp_incoming, clock=self._engine._clock)
        with self._plock:
            peers = [(p.name, p.cfg.get('addr', '')) for p in self._permlinks.items()
                     if p.cfg['enabled'] and p.mode in ('tcp', 'accept') and p.cfg.get('addr')]
        from cfg.converse_cfg import TCP_PORT_DEFAULT, normalize_bind
        try:
            port = int(cfg.get('tcp_listen_port', TCP_PORT_DEFAULT))
        except (TypeError, ValueError):
            port = TCP_PORT_DEFAULT
        self._tcp_server.configure(run, normalize_bind(cfg.get('tcp_bind', '127.0.0.1')), port, peers)

    def tcp_server_state(self) -> dict:
        """ GUI/CLI: {'on': listening, 'bind', 'port', 'error'} of the TCP server """
        srv = self._tcp_server
        if srv is None:
            return {'on': False, 'bind': '', 'port': 0, 'error': ''}
        return {'on': srv.listening, 'bind': srv.bind, 'port': srv.port, 'error': srv.error}

    def _tcp_incoming(self, name: str, sock, ip: str, port: int) -> bool:
        """ Network thread: a connection from the address of partner `name` (security checked).
        False = the server closes the socket. """
        if not self._host_enabled or self._engine.closed:
            return False
        with self._plock:
            p = self._permlinks.get(name)
        if p is None or not p.cfg['enabled'] or p.mode not in ('tcp', 'accept'):
            return False
        if p.held:
            logger.info(f"Converse: incoming host link from {p.name} over TCP refused: held by the sysop")
            return False
        if p.locked and p.retrytime > self._engine._clock():
            # locked after 'loop detect' (TNN: one hour): not again at once over TCP (R40 SOLL-5)
            log_throttled(logger, logging.INFO, ('converse-tcp-locked', p.name),
                          f"Converse: incoming host link from {p.name} over TCP refused: locked")
            return False
        from cli.converse_tcp import TcpHostLink
        link = TcpHostLink.accepted(self, p.name, sock, ip, port, to_radio=p.cfg.get('to_radio', False))
        self._ensure_hostname()
        if not self._engine.link_open(link, self._sink(link), self._closer(link), peer=p.name, outgoing=False,
                                      expect=p.cfg.get('host', ''), on_air=False, net=not link.radio,
                                      pending=self._pending(link)):
            logger.warning(f"Converse: host link from {p.name} over TCP refused (table full or closed)")
            return False
        with self._plock:
            running = p.handle is not None and p.handle in self._conn_peer
            self._tcp_login[link] = self._engine._clock()
            older = []
            if running:
                # the running link stays until the new one passed the HOST exchange (DEV-Security S2
                # SOLL-1: an empty connection from a shared address must not drop it); at most one
                # waiting link per partner (NIT-2: the link table must not fill up)
                older = [c for c, q in self._tcp_pending.items() if q is p]
                self._tcp_pending[link] = p
            else:
                self._conn_peer[link] = p
                self._permlinks.connecting(p, link)
        for conn in older:
            self._closer(conn)('replaced by a newer connection')
        link.start()
        from cfg.log_helpers import mask_host
        logger.info(f"Converse: incoming host link from {p.name} over TCP ({mask_host(ip)})")     # log rule 7
        return True

    def _tcp_audit(self, action: str, conn, name: str):
        if getattr(conn, 'net_label', '') != 'TCP':
            return
        try:
            from core.security import get_security
            get_security().audit('converse_tcp', action, ip=getattr(conn, 'ip', ''), partner=name,
                                 way='in' if getattr(conn, 'incoming', False) else 'out')
        except Exception as ex:
            self._log_once('tcp-audit', name, logging.WARNING, f"Converse: audit of TCP link {name} failed: {ex!r}")

    def _log_once(self, topic: str, key: str, level: int, text: str, every: float = 600.0):
        """ A log line, repeated for the same topic/key only after `every` s or with a new text """
        now = self._engine._clock()
        with self._plock:
            last = self._logged.get((topic, key))
            if last is not None and last[0] == text and now - last[1] < every:
                return
            self._logged[(topic, key)] = (text, now)
        logger.log(level, text)

    def _log_state(self):
        """ Start and every save: the state of the host links in one line (never silent, review R23) """
        with self._plock:
            items = self._permlinks.items()
        active = sum(1 for p in items if p.cfg['enabled'])
        name = self._engine.hostname or ConverseEngine.name_of(self._node_call()) or '-'
        own = self._own_call() or '-'
        switch = 'on' if self._host_enabled else 'off'
        logger.info(f"Converse: host links {switch}, "
                    f"{active} of {len(items)} partners active, converse name {name}, "
                    f"{'converse station' if self._station_call else 'node call'} {own}")
        if active and not self._host_enabled:
            logger.warning(f"Converse: {active} host link partner(s) active, but the master switch "
                           f"(host links on) is off: nothing is dialed or accepted")
        elif active and self._host_enabled and own == '-' and self._station_call:
            logger.warning(f"Converse: host links on, but the converse station {self._station_call} is "
                           f"{'not on any port' if self.station_problem() == 'no_port' else 'no station of type CONV'}"
                           f": nothing is dialed")
        elif active and self._host_enabled and own == '-':
            logger.warning("Converse: host links on, but there is no node call: nothing is dialed")

    def _close_orphans(self):
        """ Connections of partners that were removed, switched off or changed (or all, with the
        master switch off) are closed; a changed partner is dialed again with its new settings """
        with self._plock:
            conns = [c for c, p in self._conn_peer.items()
                     if not self._host_enabled or self._permlinks.get(p.name) is not p
                     or not p.cfg['enabled']]
        for conn in conns:
            self._closer(conn)('link removed')

    ##########################################
    # Host links: transport
    def _ensure_hostname(self):
        if not self._engine.hostname and self._routing_ready():
            self._engine.hostname = ConverseEngine.name_of(self._node_call())

    def _own_call(self) -> str:
        """ Call our host links dial from: the converse station (PRIO 55) when one is set, else the
        node call with host_ssid. A station that is not usable gives '' (nothing is dialed, the
        condition says why): never quietly the node call instead. """
        if self._station_call:
            return '' if self.station_problem() else self._station_call
        base = str(self._node_call()).split('-')[0].upper()
        return f"{base}-{self._host_ssid}" if base and self._host_ssid else base

    def station_problem(self) -> str:
        """ '' | 'missing' (no PoPT station of type CONV with station_call) | 'no_port' (the station is
        on no port). Any thread, from the settings only. """
        call = self._station_call
        if not call:
            return ''
        try:
            from cfg.popt_config import POPT_CFG
            stat = POPT_CFG.get_stat_CFG_fm_call(call)
            if not stat or stat.get('stat_parm_cli') != CLI_TYP_CONVERSE:
                return 'missing'
            if not any(call in POPT_CFG.get_stationCalls_fm_port(pid) for pid in POPT_CFG.get_port_CFGs()):
                return 'no_port'
        except Exception as ex:
            logger.debug(f"Converse: converse station not checked: {ex}")
        return ''

    def _call_unproven(self, connection) -> bool:
        """ KOORDINATION>CORE-113 (Security-382/383): the call is a node's word only (a 'connected/reconnected to'
        line, a local link of a claimed call): never a host partner in the name of another station.
        Fail closed (B-0318, as core.routing.local_link.call_unproven, which also asks the CLI - telnet guest):
        a flag that is set but no bool, or a proof that raises, is unproven; no flag at all is proven (a
        connection type without it). One log line per link for its whole life, dropped at its end. """
        try:
            flag = getattr(connection, 'call_unproven', False)
            unproven = flag is not False and flag is not None
            if not unproven:
                from core.routing.local_link import call_unproven
                unproven = call_unproven(connection) is not False
        except Exception as ex:     # noqa: BLE001 - unclear means unproven
            log_throttled(logger, logging.WARNING, ('converse-unproven', type(ex).__name__),
                          f"Converse: call proof not readable ({type(ex).__name__}), taken as unproven")
            unproven = True
        if not unproven:
            return False
        with self._plock:
            try:
                first = connection not in self._unproven_logged
                self._unproven_logged.add(connection)
            except TypeError:       # not weak-referable: log it anyway
                first = True
        if first:
            call = str(getattr(connection, 'to_call_str', '') or '')
            logger.warning(f"Converse: {call} is a host partner, but the call is unproven (a node's line): "
                           f"handled as a user")
        return True

    def is_host_partner(self, connection) -> bool:
        from UserDB.rights_manager import fixed_rights_level
        if fixed_rights_level(connection):
            return False        # L3: never for a telnet guest
        return self._host_enabled and self._match_incoming(connection) is not None \
            and not self._call_unproven(connection)

    def _match_incoming(self, connection):
        """ The partner of an incoming connection, only over its configured way (review R21):
        a NET/ROM circuit must start at the partner node, an AX.25 link come in on its port """
        call = str(getattr(connection, 'to_call_str', ''))
        if getattr(connection, 'net_label', '') == 'NET/ROM':
            circuit = getattr(connection, 'circuit', None)
            kind, origin = 'l4', str(getattr(circuit, 'origin_node', '') or '')
        else:
            kind, origin = 'l2', ''
        port_id = getattr(connection, 'port_id', None)
        with self._plock:
            p = self._permlinks.match_incoming(call, kind, port_id, origin)
            named = p is None and self._permlinks.match_incoming(call, 'call') is not None
        if named:
            where = f"NET/ROM from node {origin or '?'}" if kind == 'l4' else f"AX.25 on port {port_id}"
            self._log_once('wrong-way', f"{call} {where}", logging.WARNING,
                           f"Converse: {call} is a host partner but came another way ({where}): "
                           f"handled as a user")
        return p

    def accept_host_link(self, connection) -> bool:
        """ An incoming connection typed 'convers': a configured partner becomes a host link
        (waits for /..HOST), anyone else is a user (False) """
        if not self._host_enabled:
            return False
        from UserDB.rights_manager import fixed_rights_level
        if fixed_rights_level(connection):
            return False        # L3: a telnet guest claiming a partner's call is a user
        p = self._match_incoming(connection)
        if p is None:
            return False
        if self._call_unproven(connection):
            return False        # a user, never the partner's host link (CORE-113)
        if p.held:
            # held by the sysop (converse window): neither a host link nor a user with its call
            logger.info(f"Converse: incoming host link from {p.name} refused: held by the sysop")
            self._closer(connection)('held')
            return True
        from cli.cli_frontends.cliConvLink import ConverseLinkCLI, CLI_TYP_CONV_LINK
        self._ensure_hostname()
        if not self._engine.link_open(connection, self._sink(connection), self._closer(connection),
                                      peer=p.name, outgoing=False, expect=p.cfg.get('host', ''),
                                      pending=self._pending(connection)):
            logger.warning(f"Converse: host link from {p.name} refused (table full or closed)")
            return False
        with self._plock:
            old = p.handle if p.handle is not None and p.handle in self._conn_peer else None
            self._conn_peer[connection] = p
            self._permlinks.connecting(p, connection)
        if old is not None and old is not connection:
            self._closer(old)('link reorg')
        connection.cli      = ConverseLinkCLI(connection, self)
        connection.cli_type = CLI_TYP_CONV_LINK
        logger.info(f"Converse: incoming host link from {p.name}")
        return True

    @staticmethod
    def _pending(connection):
        """ Bytes the transport of a host link still has to send (AX.25 tx buffer and unACK frames,
        NET/ROM, TCP): the engine passes the state dump on in pieces while it is small """
        def pending(_conn=connection):
            return int(getattr(_conn, 'get_tx_buff_len', 0) or 0) + int(getattr(_conn, 'get_unACK_buff_len', 0) or 0)
        return pending

    @staticmethod
    def _sink(connection):
        def sink(data: bytes, _conn=connection):
            send_cli(_conn, data, use_prp=False)
        return sink

    def _closer(self, connection):
        def closer(reason: str, _conn=connection):
            with self._plock:
                self._close_reason[_conn] = reason
            try:
                _conn.conn_disco()
            except Exception as ex:
                logger.warning(f"Converse: disconnect of a host link failed: {ex}")
        return closer

    def link_line(self, connection, line: bytes) -> bool:
        """ One line from a host link connection (ConverseLinkCLI) """
        with self._plock:
            waiting = connection in self._host_wait
        if waiting:
            # before our /..HOST: node texts of the partner are ignored, TNN refuses a locked link
            if line.strip().endswith(b'Locked!'):
                self._closer(connection)('locked by partner')
                return False
            return True
        cut = line.find(_HOST_PREFIX_BYTES)
        if cut > 0 and self._engine.link_state(connection) == 'unknown':
            # before the handshake: a node prompt of the partner (no CR) in front of /..HOST
            line = line[cut:]
        return self._engine.link_input(connection, line)

    def note_close_reason(self, connection, reason: str):
        """ Reason for the end of a host link that its transport closes itself (L4HostLink) """
        with self._plock:
            self._close_reason.setdefault(connection, str(reason))

    def link_lost(self, connection):
        """ The connection of a host link ended (called by the CLI cleanup, maybe more than once) """
        with self._plock:
            reason = self._close_reason.pop(connection, '')
        self._engine.link_close(connection, reason)
        with self._plock:
            sent_host = connection in self._opened      # outgoing, our /..HOST was sent
            self._opened.discard(connection)
            self._host_wait.pop(connection, None)
            self._tcp_login.pop(connection, None)
            was_pending = self._tcp_pending.pop(connection, None)
            audited = self._tcp_up.pop(connection, None)
            p = self._conn_peer.pop(connection, None)
        if audited is not None:
            self._tcp_audit('link_down', connection, audited)       # also a link replaced by a new one
        if was_pending is not None:
            logger.info(f"Converse: second host link {was_pending.name} over TCP ended ({reason or 'closed'})")
            return
        with self._plock:
            if p is None or p.handle is not connection:
                return
            was_up = p.state == 'up'
            if was_up or reason == LOOP_REASON:
                self._permlinks.down(p, reason or 'link failure')
            else:
                self._permlinks.failed(p, reason or 'no link')
                if reason == STALE_REASON:
                    self._permlinks.retry_soon(p)
                elif sent_host and reason == 'timeout' and self._host_timeouts(p) == 1:
                    # Converse hunt R42 round 2: after a quick restart TNN takes our SABM as a reset of
                    # its old session and may stay silent (no PING, so no STALE_REASON): our DISC at
                    # the timeout ends that session, the next dial works at once - after 5 s, not 90 s
                    self._permlinks.retry_soon(p, 'no HOST answer')
            replaced = reason == 'link reorg' and p in self._tcp_pending.values()
            if reason != LOOP_REASON and not p.held and not replaced:
                # (a link replaced by a new TCP link of the partner: no fallback way)
                self._permlinks.switch_way(p, bool(getattr(connection, 'direct_host', False)))
        logger.info(f"Converse: host link {p.name} ended ({reason or 'link failure'})")
        if reason.startswith('wrong host: '):
            said = reason[len('wrong host: '):]
            self._log_once('wrong-host', f"{p.name} {said}", logging.WARNING,
                           f"Converse: host link {p.name}: the partner calls itself '{said}', set is "
                           f"'{p.cfg.get('host', '')}'. Take '{said}' over (settings: converse name of the "
                           f"partner, or empty = automatic) if it is the right partner.")
        elif reason.startswith('host in use: '):
            self._log_once('wrong-host', p.name, logging.WARNING,
                           f"Converse: host link {p.name}: the partner calls itself "
                           f"'{reason[len('host in use: '):]}', which another host link already uses")
        if sent_host and not was_up and reason == 'timeout' and self._host_timeouts(p) < 2:
            # the first timeout alone is no sign of a wrong setup (a partner that is just starting,
            # TestBBS r39): the hint below only from the second timeout in a row
            self._log_once('no-host-first', p.name, logging.INFO,
                           f"Converse: host link {p.name}: no HOST answer yet, trying again")
        elif sent_host and not was_up and reason == 'timeout' and getattr(connection, 'direct_host', False):
            self._log_once('no-host', p.name, logging.WARNING,
                           f"Converse: host link {p.name}: no HOST answer over TCP from {connection.to_call_str}. "
                           f"Is this host ({self._engine.hostname}) set up as a partner there?")
        elif sent_host and not was_up and reason == 'timeout':
            # TNN takes a caller that is not in its own partner list (/l) for a user and ignores
            # the HOST line (TEST01 21.12.): say where to look. Port 254 = trusted host: TNN only
            # accepts and never dials itself (interop test TEST02 21.12.)
            host, call = self._engine.hostname, self._own_call() or '<call>'
            self._log_once('no-host', p.name, logging.WARNING,
                           f"Converse: host link {p.name}: no HOST answer from the partner. Is this host "
                           f"({host}) set up as a partner there? TNN: in its convers as sysop "
                           f"'/l + {host} {call} 254' (trusted host, only accepts; TNN without IP links: "
                           f"'/l {call} 254')")

    @staticmethod
    def _host_timeouts(p) -> int:
        """ Dial attempts in a row (newest first) that ended without a HOST answer """
        count = 0
        for _when, event, why in reversed(p.history):
            if event in ('connecting', 'retry soon'):
                continue
            if event != 'failed' or why != 'timeout':
                break
            count += 1
        return count

    def _l4_service(self):
        """ engine.l4_service_connect of DEV-NetRom, or None while it does not exist """
        try:
            engine = self._port_handler.get_routing_engine()
        except Exception:
            return None
        svc = getattr(engine, 'l4_service_connect', None)
        return svc if callable(svc) else None

    def _dial_l4(self, p, own: str):
        """ NET/ROM: a service circuit to the partner node, then the same handshake as over AX.25 """
        svc = self._l4_service()
        if svc is None:
            if p.name not in self._l4_warned:
                logger.warning(f"Converse: host link {p.name} over NET/ROM is not available yet")
                self._l4_warned.add(p.name)
            with self._plock:
                self._permlinks.failed(p, NO_L4_REASON)
            return
        from cli.converse_l4 import L4HostLink
        link = L4HostLink(self, p.call)
        with self._plock:
            # registered first: the circuit may report its end before l4_service_connect returns
            self._conn_peer[link] = p
            self._permlinks.connecting(p, link)
        try:
            res = svc(own, p.call, link.on_data, link.on_state)
        except Exception as ex:
            logger.error(f"Converse: dialing host link {p.name} over NET/ROM failed: {ex}", exc_info=True)
            res = None
        handle = res[0] if isinstance(res, tuple) else res
        if handle is None:
            text = str(res[1]) if isinstance(res, tuple) and len(res) > 1 and res[1] else 'no route'
            with self._plock:
                self._close_reason[link] = text
            link.conn_disco()               # -> link_lost: partner failed, dialed again later
            logger.info(f"Converse: host link {p.name} not dialed over NET/ROM: {text}")
            return
        link.attach(handle)
        logger.info(f"Converse: dialing host link {p.name} over NET/ROM")

    def _dial_tcp(self, p):
        """ TCP (PRIO 56 S1): connect in a short thread, then /..HOST at once (_links_tick) """
        from cli.converse_tcp import TcpHostLink
        link = TcpHostLink(self, p.name, p.cfg['addr'], p.cfg['tcp_port'], to_radio=p.cfg.get('to_radio', False))
        with self._plock:
            # registered first: a failed connect reports its end from the dial thread
            self._conn_peer[link] = p
            self._permlinks.connecting(p, link)
        from cfg.log_helpers import mask_host
        logger.info(f"Converse: dialing host link {p.name} over TCP ({mask_host(p.cfg['addr'])}, port "
                    f"{p.cfg['tcp_port']})")       # log rule 7: no address on INFO
        link.dial()

    def _dial(self, p):
        mode = p.cfg.get('fallback') if p.mode == 'tcp' and p.way == 'fallback' else p.mode
        if mode == 'tcp':
            self._dial_tcp(p)
            return
        own = self._own_call()
        if mode == 'l4' and own:
            self._dial_l4(p, own)
            return
        cm = getattr(self._port_handler, 'connection_manager', None)
        if not own or cm is None:
            reason = ('no converse station' if self._station_call else 'no node call') if not own \
                else 'no connection manager'
            with self._plock:
                self._permlinks.failed(p, reason)
            self._log_once('dial', p.name, logging.WARNING, f"Converse: host link {p.name} not dialed: {reason}")
            return
        try:
            res = cm.new_outgoing_connection(dest_call=p.call, own_call=own, via_calls=list(p.cfg['via']),
                                             port_id=p.cfg['port_id'], exclusive=True,
                                             channel=SERVICE_CH_START)
        except Exception as ex:
            logger.error(f"Converse: dialing host link {p.name} failed: {ex}", exc_info=True)
            res = (None, str(ex))
        conn = res[0] if isinstance(res, tuple) and res else None
        if not conn:
            with self._plock:
                self._permlinks.failed(p, str(res[1]) if isinstance(res, tuple) and len(res) > 1 else 'no link')
            logger.info(f"Converse: host link {p.name} not dialed: {p.reason}")
            return
        from cli.cli_frontends.cliConvLink import ConverseLinkCLI, CLI_TYP_CONV_LINK
        conn.cli      = ConverseLinkCLI(conn, self)
        conn.cli_type = CLI_TYP_CONV_LINK
        with self._plock:
            self._conn_peer[conn] = p
            self._permlinks.connecting(p, conn)
        logger.info(f"Converse: dialing host link {p.name}")

    def _tcp_pending_tick(self, states: dict, now: float):
        """ Incoming TCP links of a partner whose link was running: replaced only after the HOST
        exchange (the engine drops the old one then, 'link reorg'); else closed at the login time """
        with self._plock:
            pending = list(self._tcp_pending.items())
        for link, p in pending:
            if states.get(link) == 'host':
                with self._plock:
                    self._tcp_pending.pop(link, None)
                    old = p.handle if p.handle is not link and p.handle in self._conn_peer else None
                    self._conn_peer[link] = p
                    self._permlinks.connecting(p, link)
                if old is not None:
                    self._closer(old)('link reorg')
                continue
            with self._plock:
                came = self._tcp_login.get(link)
            if came is not None and now - came > TCP_LOGIN:
                logger.info(f"Converse: second host link {p.name} over TCP: no HOST exchange in time, "
                            f"the running link stays")
                self._closer(link)('login timeout')

    def _links_tick(self):
        states = {l['id']: l['state'] for l in self._engine.link_items()}
        self._tcp_pending_tick(states, self._engine._clock())
        with self._plock:
            items = [(c, p) for c, p in self._conn_peer.items() if p.handle is c]
        now = self._engine._clock()
        for conn, p in items:
            with self._plock:
                to_open = conn not in states and conn not in self._opened and p.state == 'connecting'
                sent_at = self._host_wait.get(conn)
            if to_open:
                # outgoing: L2 up -> enter the convers of the partner; /..HOST only once 'convers'
                # is acknowledged, so both never share one I-frame (the node prompt reads one command)
                if getattr(conn, 'l3_state_id', 0) != 5:
                    continue
                if getattr(conn, 'direct_host', False):
                    # TCP: no node prompt, no 'convers': /..HOST at once; an internet link
                    # (radio boundary) unless the sysop lets its lines on the air
                    self._ensure_hostname()
                    with self._plock:
                        self._opened.add(conn)
                    if not self._engine.link_open(conn, self._sink(conn), self._closer(conn), peer=p.name,
                                                  outgoing=True, expect=p.cfg.get('host', ''),
                                                  on_air=False, net=not getattr(conn, 'radio', False),
                                                  pending=self._pending(conn)):
                        self._closer(conn)('refused')
                    continue
                if sent_at is None:
                    with self._plock:
                        self._host_wait[conn] = now
                    send_cli(conn, b'convers\r', use_prp=False)
                elif self._tx_idle(conn) and now > sent_at:
                    self._ensure_hostname()
                    # what came before our /..HOST is node text; its last line has no CR (prompt)
                    reset = getattr(getattr(conn, 'cli', None), 'reset_input', None)
                    if callable(reset):
                        reset()
                    with self._plock:
                        self._host_wait.pop(conn, None)
                        self._opened.add(conn)
                    if not self._engine.link_open(conn, self._sink(conn), self._closer(conn),
                                                  peer=p.name, outgoing=True, expect=p.cfg.get('host', ''),
                                                  pending=self._pending(conn)):
                        self._closer(conn)('refused')
                elif now - sent_at > float(self._engine.limits['host_timeout']):
                    logger.info(f"Converse: host link {p.name}: 'convers' not acknowledged")
                    self._closer(conn)('no link')
                continue
            if states.get(conn) == 'host' and p.state != 'up':
                with self._plock:
                    is_up = p.handle is conn
                    if is_up:
                        self._permlinks.up(p, conn)
                if is_up:
                    logger.info(f"Converse: host link {p.name} is up")
                    with self._plock:
                        self._tcp_login.pop(conn, None)
                        if getattr(conn, 'net_label', '') == 'TCP':
                            self._tcp_up[conn] = p.name
                    self._tcp_audit('link_up', conn, p.name)
                continue
            with self._plock:
                came = self._tcp_login.get(conn)
            if came is not None and now - came > TCP_LOGIN:
                # incoming TCP: no /..HOST exchange within the login time (DEV-Security S2)
                logger.info(f"Converse: incoming host link {p.name} over TCP: no HOST exchange in time")
                self._closer(conn)('login timeout')
        if self._host_enabled and not self._engine.closed:
            with self._plock:
                due = self._permlinks.due()
            for p in due:
                self._dial(p)

    @staticmethod
    def _tx_idle(conn) -> bool:
        """ Everything sent so far is acknowledged (AX.25 tx buffer and unACK frames empty) """
        try:
            return not getattr(conn, 'get_tx_buff_len', 0) and not getattr(conn, 'get_unACK_buff_len', 0)
        except Exception:
            return True

    def _host_learned(self, peer: str, host: str):
        """ Engine hook (under the engine lock): a partner without a fixed name announced `host` """
        with self._plock:
            self._learned[peer] = host

    def _store_learned(self):
        """ Clock: names learned at /..HOST go into the settings (then fixed: a later other name
        is refused with a warning, never taken over silently) """
        with self._plock:
            learned, self._learned = self._learned, {}
        for peer, cv_name in learned.items():
            if normalize_host_link({'call': 'MD1AAA', 'mode': 'accept', 'host': cv_name}) is None:
                # a name the settings cannot keep (characters): the link runs, nothing is stored
                self._log_once('learn', peer, logging.WARNING,
                               f"Converse: host link {peer}: partner name '{cv_name}' cannot be stored "
                               f"(only a-z 0-9 . -), taken for this link only")
                continue

            def change(cfg, _peer=peer, _host=cv_name):
                for entry in cfg.get('host_links', []):
                    if entry.get('name') == _peer and not entry.get('host'):
                        entry['host'] = _host
                        return True, _host
                return False, ''
            ok, _text = self._store(change)
            if ok:
                with self._plock:
                    self._learned_at[peer] = (cv_name, self._engine._clock())
                logger.info(f"Converse: host link {peer}: partner calls itself '{cv_name}', taken over")

    def l4_available(self) -> bool:
        """ Can host links be dialed over NET/ROM (engine.l4_service_connect of DEV-NetRom)? """
        return self._l4_service() is not None

    def link_rows(self) -> list:
        """ Configured partners (GUI, DEV-CLI CONV C). state: idle | connecting | up | off (partner or
        master switch off) | held (by the sysop, converse window, not stored); 'enabled' is the
        stored switch of the partner; 'no_l4': an 'l4' partner
        while this PoPT has no NET/ROM service (never silent, KOORDINATION>CONVERSE-16) """
        now = self._engine._clock()
        with self._plock:
            items = self._permlinks.items()
        uses_l4 = lambda p: p.mode == 'l4' or (p.mode == 'tcp' and p.cfg.get('fallback') == 'l4')
        pong = {id(item['id']): item.get('pong_time', 0.0) for item in self._engine.link_items()}
        no_l4 = any(uses_l4(p) for p in items) and not self.l4_available()
        rows = []
        for p in items:
            on = self._host_enabled and p.cfg['enabled']
            state = p.state if on or p.state != 'idle' else 'off'
            if state == 'idle' and p.held:
                state = 'held'
            rows.append({'name': p.name, 'call': p.call, 'mode': p.mode, 'port_id': p.cfg['port_id'],
                         'via': list(p.cfg['via']), 'enabled': p.cfg['enabled'], 'state': state,
                         'locked': p.locked, 'tries': p.tries,
                         'next_try': max(0.0, p.retrytime - now) if on and p.state == 'idle' and p.dials
                         else None,
                         'loops': p.nlcks, 'reason': p.reason, 'since': p.statetime,
                         'no_l4': no_l4 and uses_l4(p), 'host': p.cfg.get('host', ''),
                         'addr': p.cfg.get('addr', ''), 'tcp_port': p.cfg.get('tcp_port', 0),
                         'fallback': p.cfg.get('fallback', ''), 'to_radio': p.cfg.get('to_radio', False),
                         'way': p.way,
                         'ups_24h': sum(1 for t, e, _r in p.history if e == 'up' and now - t < 86400),
                         'pong_time': pong.get(id(p.handle), 0.0) if p.handle is not None else 0.0})
            if rows[-1]['no_l4'] and not p.reason:
                rows[-1]['reason'] = NO_L4_REASON       # CONV C shows it in 'Note'
        return rows

    def open_links(self, port_id=None) -> list:
        with self._plock:
            return [p.name for conn, p in self._conn_peer.items()
                    if p.handle is conn and (port_id is None or getattr(conn, 'port_id', None) == port_id)]

    def link_connections(self) -> list:
        """ GUI-2-115 (system schema): the transport connections of the open host links - their path in the
        schema ends at CONVERSE, not at the host. Read only, a copy """
        with self._plock:
            return [conn for conn, p in self._conn_peer.items() if p.handle is conn]

    def shutdown_links(self, port_id=None):
        """ Shutdown step: PoPT exit (port_id None: everything) or reinit of one port """
        if port_id is None:
            in_engine = {l['id'] for l in self._engine.link_items()}
            self._engine.shutdown('shutdown')
            # links still in L2 setup or before /..HOST are not in the engine yet
            with self._plock:
                conns = [c for c in self._conn_peer if c not in in_engine]
            for conn in conns:
                self._closer(conn)('shutdown')
            return
        with self._plock:
            conns = [c for c in self._conn_peer if getattr(c, 'port_id', None) == port_id]
        for conn in conns:
            self._closer(conn)('port reinit')

    def link_history(self, name: str) -> list:
        """ Converse window: the last state changes of a partner, oldest first:
        {'time', 'event' (connecting | up | failed | down | held | released | changed), 'reason'} """
        with self._plock:
            p = self._permlinks.get(str(name or '').lower())
            items = list(p.history) if p is not None else []
        return [{'time': t, 'event': e, 'reason': r} for t, e, r in items]

    def disconnect_link(self, name: str) -> tuple:
        """ Converse window 'Disconnect': close the link of a partner and hold it (no dialing, no
        incoming link) until reconnect_link() or /restart. Not stored; off for good = enable_link. """
        with self._plock:
            p = self._permlinks.get(str(name or '').lower())
            if p is None:
                return False, 'no such partner'
            self._permlinks.hold(p)
            conns = [c for c, q in self._conn_peer.items() if q is p]
        for conn in conns:
            self._closer(conn)('held')
        logger.info(f"Converse: host link {p.name} held by the sysop")
        return True, 'held'

    def reconnect_link(self, name: str) -> tuple:
        """ Converse window 'Reconnect': hold and loop lock off; a link that is up or being set up
        is closed and dialed anew, an idle partner is dialed at the next tick """
        with self._plock:
            p = self._permlinks.get(str(name or '').lower())
            if p is None:
                return False, 'no such partner'
            if not (self._host_enabled and p.cfg['enabled']):
                return False, 'partner off'
            conns = [c for c, q in self._conn_peer.items() if q is p]
            self._permlinks.release(p)
        for conn in conns:
            self._closer(conn)('reconnect')
        logger.info(f"Converse: host link {p.name}: reconnect by the sysop")
        return True, 'reconnect' if p.dials else 'accepting'

    def restart_links(self):
        """ TNN /restart: unlock the partners, dial again """
        with self._plock:
            self._permlinks.unlock_all()
        return True, 'restarted'

    ##########################################
    # Host links: sysop interface (DEV-CLI CONV C/H/R/S, GUI later). Any thread.
    # Every change returns (ok, text): text is a short English reason when ok is False.
    # On ok the setting is stored (POPT_CFG, saved soon) and active at once.
    def _store(self, change) -> tuple:
        """ change(cfg) -> (ok, text) edits a copy of the converse settings """
        try:
            from cfg.popt_config import POPT_CFG
            cfg = POPT_CFG.get_converse_cfg()
            ok, text = change(cfg)
            if not ok:
                return ok, text
            POPT_CFG.set_converse_cfg(cfg)
            POPT_CFG.request_save()
        except Exception as ex:
            logger.error(f"Converse: storing the host link settings failed: {ex}", exc_info=True)
            return False, 'not stored'
        self.reload_cfg()
        return True, text

    def _store_guard(self, guard: dict) -> tuple:
        """ Engine hook: stores the changed protection settings (S3: /ban, later the GUI) """
        def change(cfg, _guard=guard):
            cfg['guard'] = _guard
            return True, ''
        return self._store(change)

    def ban_set(self, kind: str, value, reason: str = '', minutes: int = 0, on: bool = True,
                who: str = '') -> tuple:
        """ Sets or lifts a ban of the host network (S3); stored at once, into the security audit """
        return self._engine.ban_set(kind, value, reason, minutes, on, who=who)

    @staticmethod
    def _ban_audit(action: str, who: str, **detail):
        """ Engine hook: /ban, /unban into the security audit (SECURITY>CONVERSE-8 SOLL-3, C5) """
        from core.security import get_security
        # only printable characters, as kick_user: /ban may come from a converse admin over the air (SECURITY>GUI-2-16 SOLL 2)
        detail['reason'] = ''.join(c for c in str(detail.get('reason', '') or '') if c.isprintable())[:80]
        get_security().audit('converse', action, call=str(who or ''), **detail)

    ##########################################
    # Converse window (N118): roles, kick, PING now, sysop commands. Any thread.
    def roles(self) -> dict:
        """ Admins and fixed channel operators as stored """
        try:
            from cfg.popt_config import POPT_CFG
            cfg = POPT_CFG.get_converse_cfg()
        except Exception as ex:
            logger.warning(f"Converse: reading the roles failed: {ex!r}")
            return {'admins': [], 'chanops': []}
        return {'admins': list(cfg.get('admins') or []), 'chanops': [dict(c) for c in cfg.get('chanops') or []],
                'admin_needs_sys': cfg.get('admin_needs_sys') is True}

    def set_roles(self, admins=None, chanops=None, who: str = '') -> tuple:
        """ Sysop only (the window asks the node sysop): stores the lists, active at once, audited """
        from cfg.converse_cfg import normalize_admins, normalize_chanops
        old = self.roles()
        new_admins = normalize_admins(old['admins'] if admins is None else list(admins))
        new_ops = normalize_chanops(old['chanops'] if chanops is None else list(chanops))

        def change(cfg):
            cfg['admins'] = new_admins
            cfg['chanops'] = new_ops
            return True, ''
        ok, text = self._store(change)
        if ok:
            for call in sorted(set(new_admins) ^ set(old['admins'])):
                self._role_audit('admin_add' if call in new_admins else 'admin_del', who, target=call)
            olds = {(c['call'], c['channel']) for c in old['chanops']}
            news = {(c['call'], c['channel']) for c in new_ops}
            for call, channel in sorted(olds ^ news):
                self._role_audit('chanop_add' if (call, channel) in news else 'chanop_del', who,
                                 target=call, channel=channel)
        return ok, text

    @staticmethod
    def _role_audit(action: str, who: str, **detail):
        try:
            from core.security import get_security
            get_security().audit('converse', action, call=str(who or ''), **detail)
        except Exception as ex:
            logger.warning(f"Converse: audit of {action} failed: {ex!r}")

    # stored nick / personal text for the sysop (KOORDINATION>CORE-152): audited, texts cut (SECURITY>CORE-116)
    def user_store_rows(self, kind: str, offset: int = 0, limit: int = 200, match: str = '') -> dict:
        return self._engine.pers_rows(kind, offset, limit, match)

    # by (R78 F1): a remote GUI's origin and address ({'ip': ..., 'by': ...}); who is then its account
    def user_store_set(self, name: str, host: str = '', nick=None, pers=None, who: str = '', by=None) -> tuple:
        from converse.pers_store import clean
        ok, text = self._engine.pers_set(name, host, nick=nick, pers=pers)
        detail = {k: clean(v, AUDIT_TEXT_MAX) for k, v in (('nick', nick), ('pers', pers)) if v is not None}
        self._role_audit('user_store_set', who, target=self._engine.name_of(name), book='net' if host else 'local',
                         host=str(host or '')[:15], result='ok' if ok else 'refused', **detail, **dict(by or {}))
        return ok, text

    def user_store_del(self, name: str, host: str = '', who: str = '', by=None) -> tuple:
        ok, text = self._engine.pers_delete(name, host)
        self._role_audit('user_store_del', who, target=self._engine.name_of(name), book='net' if host else 'local',
                         host=str(host or '')[:15], result='ok' if ok else 'refused', **dict(by or {}))
        return ok, text

    def user_store_clear_net(self, who: str = '', by=None) -> tuple:
        count = self._engine.pers_store.clear_net()
        self._role_audit('user_store_del', who, target='*', book='net', count=count, result='ok', **dict(by or {}))
        return True, f'{count} deleted'

    def kick_user(self, call: str, reason: str = '', who: str = '') -> tuple:
        """ Removes a local user from the converse. Its CLI ends the session on its next cron tick, as
        /quit does: a converse station disconnects, the converse at the node goes back to the prompt
        (before, a user of a converse station hung: every line was swallowed, no disconnect) """
        handle = self._engine.kick(call, reason, by=who or 'sysop')
        if handle is None:
            return False, 'no such local user'
        notify = getattr(getattr(handle, 'cli', None), 'converse_kicked', None)    # bridges: no CLI
        if callable(notify):
            try:
                notify()
            except Exception as ex:     # noqa: BLE001 - the kick itself is done
                log_throttled(logger, logging.WARNING, ('converse-kick', 'notify'),
                              f"Converse: kick, CLI not told ({ex!r})")
        why = ''.join(c for c in str(reason or '') if c.isprintable())[:80]     # no control chars into logs
        self._role_audit('kick', who, target=self._engine.name_of(call), reason=why)
        return True, 'kicked'

    def ping_link(self, name: str) -> tuple:
        with self._plock:
            p = self._permlinks.get(str(name or '').lower())
            handle = p.handle if p is not None else None
        if p is None:
            return False, 'no such partner'
        if handle is None or not self._engine.link_ping(handle):
            return False, 'link not up'
        return True, 'ping sent'

    def console_call(self) -> str:
        """ The sysop at the converse window: node call without SSID (as at /who), else 'SYSOP' """
        return base_call(self._node_call()) or 'SYSOP'

    def console(self, who: str, line: str) -> tuple:
        """ A sysop command of the window (topic, mode, invite, wall, ban, unban, say) as `who` """
        return self._engine.console(who, line)

    def set_guard_rules(self, rates: dict = None, filters: list = None, who: str = '') -> tuple:
        """ Converse window 'Protection' (Testwache A24): rate limits (rate_host, rate_user, rate_channel,
        rate_window) and/or the text filters; bans stay as they are (/ban, ban_set). An invalid filter
        refuses the whole change ('invalid filter <n>'); stored, active at once, audited """
        from cfg.converse_cfg import normalize_guard, GUARD_RANGES, GUARD_FILTERS_MAX
        cur = self._engine.guard_state()['cfg']
        new = dict(cur)
        changed = []
        for key, value in (rates or {}).items():
            if key not in GUARD_RANGES:
                return False, f'unknown {key}'
            low, high = GUARD_RANGES[key]
            if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
                return False, f'{key} {low}..{high}'
            if new.get(key) != value:
                new[key] = value
                changed.append(f'{key}={value}')
        if filters is not None:
            filters = list(filters)
            if len(filters) > GUARD_FILTERS_MAX:
                return False, f'max {GUARD_FILTERS_MAX} filters'
            for i, rule in enumerate(filters, 1):
                if len(normalize_guard({'filters': [rule]})['filters']) != 1:
                    return False, f'invalid filter {i}'
            new['filters'] = normalize_guard({'filters': filters})['filters']
            if new['filters'] != cur.get('filters'):
                changed.append(f"filters={len(new['filters'])}")
        if not changed:
            return True, 'unchanged'
        new = normalize_guard(new)
        ok, text = self._store_guard(new)
        if ok:
            # the filter patterns are no user texts, but the audit keeps only what changed and the count
            self._role_audit('conv_guard', who, change=' '.join(changed)[:200])
        return ok, text or 'stored'

    def guard_state(self) -> dict:
        """ Protection: settings, bans in force, counters and the drop record (no texts) """
        return self._engine.guard_state()

    def set_link(self, entry: dict) -> tuple:
        """ Add or change a partner (a host_links entry; 'enabled' kept if not given) """
        link = normalize_host_link(entry)
        if link is None:
            return False, 'bad entry'

        def change(cfg):
            links = cfg['host_links']
            for i, old in enumerate(links):
                if old['name'] == link['name']:
                    if 'enabled' not in entry:
                        link['enabled'] = old['enabled']
                    if 'host' not in entry:
                        link['host'] = old.get('host', '')
                    links[i] = link
                    return True, link['name']
            if len(links) >= MAX_HOST_LINKS:
                return False, f'max {MAX_HOST_LINKS} links'
            links.append(link)
            return True, link['name']
        ok, text = self._store(change)
        if ok:
            logger.info(f"Converse: host link {link['name']} set ({link['mode']})")
        return ok, text

    def remove_link(self, name: str) -> tuple:
        """ By name, or like TNN '/link - <call>' by call (SSID ignored) """
        name = str(name or '').strip().lower()

        def change(cfg):
            links = [l for l in cfg['host_links'] if l['name'] != name]
            if len(links) == len(cfg['host_links']):
                links = [l for l in cfg['host_links'] if base_call(l['call']) != base_call(name)]
            if len(links) != len(cfg['host_links']) - 1:
                return False, 'unknown name'
            removed = [l['name'] for l in cfg['host_links'] if l not in links][0]
            cfg['host_links'] = links
            return True, removed
        ok, text = self._store(change)
        if ok:
            logger.info(f"Converse: host link {text} removed")
        return ok, text

    def enable_link(self, name: str, on: bool) -> tuple:
        name = str(name or '').strip().lower()

        def change(cfg):
            for l in cfg['host_links']:
                if l['name'] == name:
                    l['enabled'] = bool(on)
                    return True, name
            return False, 'unknown name'
        ok, text = self._store(change)
        if ok:
            logger.info(f"Converse: host link {name} {'on' if on else 'off'}")
        return ok, text

    def set_hostname(self, name: str) -> tuple:
        """ '' or '-' = node call; only while no host link is open (the name is the link identity) """
        raw = str(name or '').strip().lower()
        raw = '' if raw == '-' else raw
        new = normalize_hostname(raw)
        if raw and not new:
            return False, 'bad name'
        if self._fixed_host:
            return False, 'fixed name'
        if self._engine.link_items() or self.open_links():
            return False, 'links open'

        def change(cfg):
            cfg['hostname'] = new
            return True, new
        ok, text = self._store(change)
        if ok:
            name_now = new or ConverseEngine.name_of(self._node_call())
            self._engine.hostname = name_now
            logger.info(f"Converse: converse name is now {name_now}")
            text = name_now
        return ok, text

    def set_host_enabled(self, on: bool) -> tuple:
        """ Master switch: off closes every host link and nothing is dialed or accepted """
        def change(cfg):
            cfg['host_enabled'] = bool(on)
            return True, 'on' if on else 'off'
        ok, text = self._store(change)
        if ok:
            logger.info(f"Converse: host links switched {text}")
        return ok, text

    def link_queue(self) -> int:
        """ Bytes per link and delivery the engine may send at most (TCP send queue sizing) """
        return int(self._engine.limits.get('link_queue') or 0)

    def host_status(self) -> dict:
        rows = self.link_rows()
        return {'state': self._summary_state(rows),
                'active': sum(1 for r in rows if r['enabled']),
                'reason': next((r['reason'] for r in rows if r['enabled'] and r['state'] != 'up'
                                and r['reason']), ''),
                'enabled': self._host_enabled,
                'hostname': self._engine.hostname or ConverseEngine.name_of(self._node_call()),
                'ssid': self._host_ssid,
                'station': self._station_call,
                'own_call': self._own_call(),
                'links': len(rows),
                'up': sum(1 for r in rows if r['state'] == 'up'),
                'locked': sum(1 for r in rows if r['locked']),
                # since when the longest waiting active partner is not up (None: all up), GUI>CONVERSE-1 C2
                'since': self._oldest_down(rows),
                'trace': bool(self._engine.limits.get('trace'))}

    def _oldest_down(self, rows: list):
        with self._plock:
            times = [self._down_since[r['name']] for r in rows
                     if r['name'] in self._down_since and r['enabled'] and r['state'] != 'up']
        return min(times) if times and self._host_enabled else None

    def _summary_state(self, rows: list) -> str:
        """ One word for all host links (settings tab, system schema):
        off: master switch off | none: no active partner | up: every active partner up |
        connecting: one is being dialed or waits for its HOST | error: an active partner is down """
        if not self._host_enabled:
            return 'off'
        active = [r for r in rows if r['enabled'] and r['state'] != 'held']
        if not active:
            return 'none'
        if all(r['state'] == 'up' for r in active):
            return 'up'
        if any(r['state'] == 'connecting' for r in active):
            return 'connecting'
        if any(r['reason'] or r['locked'] for r in active if r['state'] != 'up'):
            return 'error'
        return 'connecting'         # waiting for the first try / an 'accept' partner not yet in

    def _track_down(self, rows=None):
        """ Clock: since when each active partner is not up (conditions 'down', host_status 'since') """
        now = self._engine._clock()
        rows = self.link_rows() if rows is None else rows
        down = {r['name'] for r in rows
                if self._host_enabled and r['enabled'] and r['state'] not in ('up', 'held')}
        with self._plock:
            for name in list(self._down_since):
                if name not in down:
                    del self._down_since[name]
            for name in down:
                self._down_since.setdefault(name, now)

    def conditions(self) -> list:
        """ Current host link problems: the data source of the status hub (provider 'converse' of
        DEV-Statistik, SKIZZE_AUDIT_FENSTER §4; system warning icon, KOORDINATION>CONVERSE-27).
        From memory only, cheap, any thread. One dict per problem, its key stays the same while the
        problem lasts: key, title_key (cfg/string_tab_converse), params (format args), severity
        (info | warn | alarm), entity_id (partner name or ''), since (epoch s), view (jump target). """
        now = self._engine._clock()
        rows = self.link_rows()
        with self._plock:
            down = dict(self._down_since)
            learned = {n: v for n, v in self._learned_at.items() if now - v[1] < LEARNED_SHOW}
            self._learned_at = learned

        def cond(key, title_key, params, severity='warn', entity='', since=None):
            return {'key': key, 'title_key': title_key, 'params': tuple(params), 'severity': severity,
                    'entity_id': entity, 'since': now if since is None else since,
                    'view': ('converse_settings', entity)}
        out = []
        active = [r for r in rows if r['enabled']]
        if not self._host_enabled:
            if active:
                out.append(cond('master_off', 'cv_master_off_warn', (len(active),)))
            return out
        problem = self.station_problem()
        if problem:
            out.append(cond('station_' + problem, 'cv_cond_station_' + problem, (self._station_call,)))
        elif active and not self._own_call():
            out.append(cond('no_call', 'cv_cond_no_call', ()))
        for r in active:
            name, reason = r['name'], str(r['reason'] or '')
            if r['state'] == 'up':
                continue
            if r['state'] == 'held':
                # on purpose, but never silent: shown until reconnect or /restart
                out.append(cond('held:' + name, 'cv_cond_held', (name,), 'info', name, r['since']))
                continue
            if reason.startswith('wrong host: '):
                out.append(cond('wrong_host:' + name, 'cv_cond_wrong_host', (name, reason[12:]),
                                entity=name, since=r['since']))
            elif reason.startswith('host in use: '):
                out.append(cond('host_in_use:' + name, 'cv_cond_host_in_use', (name, reason[13:]),
                                entity=name, since=r['since']))
            elif r['no_l4']:
                out.append(cond('no_l4:' + name, 'cv_cond_no_l4', (name,), entity=name,
                                since=down.get(name)))
            elif r['locked']:
                out.append(cond('locked:' + name, 'cv_cond_locked', (name,), entity=name, since=r['since']))
            elif name in down and now - down[name] >= DOWN_GRACE:
                out.append(cond('down:' + name, 'cv_cond_down', (name, reason or '-'), entity=name,
                                since=down[name]))
        for name, (host, when) in sorted(learned.items()):
            out.append(cond('learned:' + name, 'cv_cond_learned', (name, host), 'info', name, when))
        return out

    ##########################################
    def user_rows(self) -> list:
        """ Read only (USER command, DEV-CLI): one row per local participant """
        rows = []
        bridges = dict(self._bridges)
        for handle, user in self._engine.user_items():
            if handle in bridges:
                rows.append({'call': user['call'], 'channel': user['channel'], 'conn': None,
                             'since': user['since'], 'via': bridges[handle]})
                continue
            rows.append({'call': user['call'], 'channel': user['channel'], 'conn': handle,
                         'since': user['since'], 'via': 'local'})
        return rows

    def channel_rows(self, handle=None) -> list:
        """ Read only, for the web side panel (PRIO 42): channel, topic, flags, users (local and
        remote). Hidden channels only for their members: handle = the bridge handle of the viewer """
        return self._engine.channel_rows(handle)

    def get_participant_count(self):
        return self._engine.user_count()

    def get_channels(self):
        return {n: ConverseChannel(self._engine, n) for n in self._engine.channel_numbers()}

    def get_channel(self, ch_id: int):
        if ch_id not in self._engine.channel_numbers():
            return None
        return ConverseChannel(self._engine, ch_id)

    def get_channel_name(self, ch_id):
        ch = self.get_channel(ch_id)
        return ch.get_channel_name() if ch is not None else ''

    def snapshot(self) -> dict:
        return self._engine.snapshot()

    ##########################################
    def tick(self):
        """ 1-s clock (core tasker) """
        self._engine.tick()
        try:
            self._ensure_hostname()
            if self._log_pending and self._routing_ready():
                self._log_pending = False
                self._log_state()
            self._store_learned()
            self._links_tick()
            self._track_down()
            if self._tcp_server is not None:
                self._tcp_server.tick()
        except Exception as ex:
            logger.error(f"Converse: host link clock failed: {ex}", exc_info=True)

    def shutdown(self, reason: str = 'shutdown'):
        if self._tcp_server is not None:
            self._tcp_server.stop()
        self._engine.shutdown(reason)

    def close_converse(self):
        self._engine.shutdown()
