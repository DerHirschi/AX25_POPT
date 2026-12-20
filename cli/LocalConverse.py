""" Facade of the converse for the rest of PoPT (popt_core, cliConv).

The work is done by the Tk-free engine in converse/; this module keeps the old class
names and methods. Users are keyed by their connection object, not by ch_index (F8:
L4 sessions and Telnet share ch_index values with AX.25 connections).

Host links (V2b): configured partners (POPT_CFG converse 'host_links', master switch
'host_enabled', off by default) are dialed over AX.25 (L2 with digis) and accepted when they
type 'convers'. Transport only; the protocol is in converse/hostcmds.py.
"""
import threading
import time

from cfg.constant import LO_CONV_DEF_CH_NAME, VER, CLI_TYP_NODE, SERVICE_CH_START
from cfg.logger_config import logger
from converse.engine import ConverseEngine
from converse.permlinks import PermLinks, LOOP_REASON
from core.shutdown_steps import ShutdownStep

# Settings of converse_cfg that go into the engine limits
_ENGINE_KEYS = ('rate_lines', 'rate_window', 'trace')
_HOST_LIMIT_KEYS = ('link_rate_lines', 'link_rate_window', 'link_queue', 'remote_users_max', 'dests_max')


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


class LocalConverse:
    def __init__(self, port_handler=None, hostname: str = '', limits: dict = None, clock=time.time):
        logger.info("Local-Converse: Init")
        self._port_handler = port_handler
        self._fixed_host   = hostname
        self._engine = ConverseEngine(hostname=hostname, limits=limits, version=VER, clock=clock)
        self._permlinks    = PermLinks(clock)
        # Guards _permlinks, _conn_peer, _opened, _host_wait, _close_reason (port threads and core clock).
        # Never held while the engine or a connection is called.
        self._plock        = threading.RLock()
        self._conn_peer    = {}     # transport connection -> PermLink (outgoing and incoming)
        self._opened       = set()  # outgoing connections whose link is open in the engine
        self._host_wait    = {}     # outgoing connection -> time 'convers' was sent (HOST not yet)
        self._close_reason = {}     # connection -> reason of an engine-side disconnect
        self._host_enabled = False
        self._host_ssid    = 0
        self._l4_warned    = set()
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
    def add_participant(self, connection, channel: int = 0, encoding: str = 'UTF-8', sysop: bool = False) -> bool:
        """ Login of a connection. False: refused (e.g. the call is already logged in) """
        def sink(data: bytes, _conn=connection):
            _conn.send_data(data, use_prp=True)
        if not self._engine.hostname:
            self._engine.hostname = ConverseEngine.name_of(self._node_call())
        return self._engine.login(connection,
                                  str(connection.to_call_str),
                                  sink,
                                  encoding=encoding,
                                  channel=channel,
                                  sysop=sysop,
                                  host=str(getattr(connection, 'my_call_str', '') or ''))

    def remove_participant(self, connection, reason: str = '/quit'):
        """ Safe to call more than once (conn_cleanup runs on every cron tick in L3 state 0) """
        self._engine.logout(connection, reason)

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

    def _node_call(self) -> str:
        """ Converse host name: the node call of the routing, else the first NODE station
        (sorted), else '' (then the engine takes the own call of the first login) """
        try:
            engine = self._port_handler.get_routing_engine() if self._port_handler is not None else None
            call = str(getattr(engine, 'node_call', '') or '')
            if call:
                return call
            from cfg.popt_config import POPT_CFG
            nodes = sorted(POPT_CFG.get_stat_CFGs_by_typ(CLI_TYP_NODE))
            return nodes[0] if nodes else ''
        except Exception as ex:
            logger.warning(f"Converse: no node call for the host name: {ex}")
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
        host_limits = cfg.get('host_limits', {})
        if isinstance(host_limits, dict):
            new.update({k: host_limits[k] for k in _HOST_LIMIT_KEYS if isinstance(host_limits.get(k), int)})
        new.update(limits or {})
        self._engine.limits.update(new)
        self._host_enabled = cfg.get('host_enabled') is True
        try:
            self._host_ssid = min(max(int(cfg.get('host_ssid', 0)), 0), 15)
        except (TypeError, ValueError):
            self._host_ssid = 0
        hostname = str(cfg.get('hostname', '') or '').lower()
        if hostname and len(hostname) <= 9 and not self._fixed_host:
            self._engine.hostname = hostname
        entries = cfg.get('host_links', []) if self._host_enabled else []
        with self._plock:
            dropped = self._permlinks.configure(entries if isinstance(entries, list) else [])
        if dropped:
            logger.warning(f"Converse: {len(dropped)} host link entries are invalid and not used")

    ##########################################
    # Host links: transport
    def _ensure_hostname(self):
        if not self._engine.hostname:
            self._engine.hostname = ConverseEngine.name_of(self._node_call())

    def _own_call(self) -> str:
        base = str(self._node_call()).split('-')[0].upper()
        return f"{base}-{self._host_ssid}" if base and self._host_ssid else base

    def is_host_partner(self, connection) -> bool:
        return self._host_enabled and \
            self._permlinks.match_incoming(str(getattr(connection, 'to_call_str', ''))) is not None

    def accept_host_link(self, connection) -> bool:
        """ An incoming connection typed 'convers': a configured partner becomes a host link
        (waits for /..HOST), anyone else is a user (False) """
        if not self._host_enabled:
            return False
        with self._plock:
            p = self._permlinks.match_incoming(str(getattr(connection, 'to_call_str', '')))
        if p is None:
            return False
        from cli.cli_frontends.cliConvLink import ConverseLinkCLI, CLI_TYP_CONV_LINK
        self._ensure_hostname()
        if not self._engine.link_open(connection, self._sink(connection), self._closer(connection),
                                      peer=p.name, outgoing=False):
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
    def _sink(connection):
        def sink(data: bytes, _conn=connection):
            _conn.send_data(data, use_prp=False)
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
            if line.strip() == b'Locked!':
                self._closer(connection)('locked by partner')
                return False
            return True
        return self._engine.link_input(connection, line)

    def link_lost(self, connection):
        """ The connection of a host link ended (called by the CLI cleanup, maybe more than once) """
        with self._plock:
            reason = self._close_reason.pop(connection, '')
        self._engine.link_close(connection, reason)
        with self._plock:
            self._opened.discard(connection)
            self._host_wait.pop(connection, None)
            p = self._conn_peer.pop(connection, None)
            if p is None or p.handle is not connection:
                return
            if p.state == 'up' or reason == LOOP_REASON:
                self._permlinks.down(p, reason or 'link failure')
            else:
                self._permlinks.failed(p, reason or 'no link')
        logger.info(f"Converse: host link {p.name} ended ({reason or 'link failure'})")

    def _dial(self, p):
        if p.mode == 'l4':
            # NET/ROM service circuits follow with DEV-NetRom (l4_service_connect)
            if p.name not in self._l4_warned:
                logger.warning(f"Converse: host link {p.name} over NET/ROM is not available yet")
                self._l4_warned.add(p.name)
            with self._plock:
                self._permlinks.failed(p, 'NET/ROM not available')
            return
        own = self._own_call()
        cm = getattr(self._port_handler, 'connection_manager', None)
        if not own or cm is None:
            with self._plock:
                self._permlinks.failed(p, 'no node call')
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

    def _links_tick(self):
        states = {l['id']: l['state'] for l in self._engine.link_items()}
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
                if sent_at is None:
                    with self._plock:
                        self._host_wait[conn] = now
                    conn.send_data(b'convers\r', use_prp=False)
                elif self._tx_idle(conn) and now > sent_at:
                    self._ensure_hostname()
                    with self._plock:
                        self._host_wait.pop(conn, None)
                        self._opened.add(conn)
                    if not self._engine.link_open(conn, self._sink(conn), self._closer(conn),
                                                  peer=p.name, outgoing=True):
                        self._closer(conn)('refused')
                elif now - sent_at > float(self._engine.limits['host_timeout']):
                    self._closer(conn)('no link')
                continue
            if states.get(conn) == 'host' and p.state != 'up':
                with self._plock:
                    if p.handle is conn:
                        self._permlinks.up(p, conn)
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

    def link_rows(self) -> list:
        """ Configured partners with their state (GUI, /links for the sysop in V2c) """
        now = self._engine._clock()
        with self._plock:
            items = self._permlinks.items()
        return [{'name': p.name, 'call': p.call, 'mode': p.mode, 'port_id': p.cfg['port_id'],
                 'via': list(p.cfg['via']), 'state': p.state, 'locked': p.locked, 'tries': p.tries,
                 'next_try': max(0.0, p.retrytime - now) if p.state == 'idle' and p.dials else None,
                 'loops': p.nlcks, 'reason': p.reason} for p in items]

    def open_links(self, port_id=None) -> list:
        with self._plock:
            return [p.name for conn, p in self._conn_peer.items()
                    if p.handle is conn and (port_id is None or getattr(conn, 'port_id', None) == port_id)]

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

    def restart_links(self):
        """ TNN /restart: unlock the partners, dial again """
        with self._plock:
            self._permlinks.unlock_all()

    ##########################################
    def user_rows(self) -> list:
        """ Read only (USER command, DEV-CLI): one row per local participant """
        rows = []
        for handle, user in self._engine.user_items():
            rows.append({'call': user['call'], 'channel': user['channel'], 'conn': handle,
                         'since': user['since'], 'via': 'local'})
        return rows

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
            self._links_tick()
        except Exception as ex:
            logger.error(f"Converse: host link clock failed: {ex}", exc_info=True)

    def shutdown(self, reason: str = 'shutdown'):
        self._engine.shutdown(reason)

    def close_converse(self):
        self._engine.shutdown()
