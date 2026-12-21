"""
ShutdownStep 'disconnect_all' (PRIO 34): end all connections cleanly at PoPT exit and port reinit.

User decisions (KOORDINATION, PRIO 34): own time limit, factory 10 s, 0 = hard at once;
data still in the TX buffer goes out within the limit; no goodbye text.

begin(port_id)   port_id None = PoPT exit (all ports), else only that port (reinit)
  1. incoming connections rejected (DM): port.set_block_incoming_conn(BLOCK_REJECT)
  2. NET/ROM circuits first (DISREQ): engine.l4_shutdown_begin(port_id)
  3. every other L2 connection soft: port.request_disco(conn) (TX buffer, DISC, wait for UA);
     an L2 link that still carries L4 circuits (engine.l4_carrier_busy) waits for them
pending(port_id) open circuits/connections as short texts; carriers whose circuits are gone
                 get their soft disconnect here
force(port_id)   after the limit: engine.l4_shutdown_force(), every remaining L2 connection
                 port.request_disco(conn, hard=True) (one DISC, no waiting)

L2 disconnects go through port.request_disco (DEV-AX25): it runs them in the port thread, so
they do not race the port loop. A port without it (other drivers, older ports) gets
conn.conn_disco() directly: once = soft, a second time = hard.
At PoPT exit (port_id None) every connection gets conn.cleanup_force before its disconnect: the
GUI no longer empties the QSO window buffer, and conn_cleanup would otherwise keep a link that
got its UA until the time limit. Not at port reinit: there the GUI still shows the last lines.

A connection is done when it is no longer in port.connections. The engine methods are optional
(DEV-NetRom); without them L4 is skipped and no link counts as carrier.
Runs in the shutdown worker / reinit thread while the ports still run. No Tk (Python >= 3.8).
"""
from cfg.logger_config import logger
from core.shutdown_steps import ShutdownStep

SHUTDOWN_CFG_KEY        = 'shutdown_cfg'
DISCONNECT_TIMEOUT_KEY  = 'disconnect_timeout'
DISCONNECT_TIMEOUT_DEF  = 10        # s, user decision PRIO 34
DISCONNECT_TIMEOUT_MAX  = 120
BLOCK_REJECT            = 2         # port_manager.block_all_ports: 2 = reject incoming (DM)


def disconnect_timeout(cfg) -> int:
    """ Seconds from the setting, clamped to 0..120; missing/invalid -> 10 """
    value = cfg.get(DISCONNECT_TIMEOUT_KEY, DISCONNECT_TIMEOUT_DEF) if isinstance(cfg, dict) else None
    if isinstance(value, bool):
        return DISCONNECT_TIMEOUT_DEF
    try:
        value = int(value)
    except (TypeError, ValueError):
        return DISCONNECT_TIMEOUT_DEF
    return min(max(value, 0), DISCONNECT_TIMEOUT_MAX)


def _cfg_from_popt():
    from cfg.popt_config import POPT_CFG
    return POPT_CFG.get_CFG_by_key(SHUTDOWN_CFG_KEY)


class DisconnectAllStep(ShutdownStep):
    name = 'disconnect_all'

    def __init__(self, get_ports, get_engine=None, get_cfg=None):
        """
        get_ports:  callable -> {port_id: port} (port_manager.ax25_ports)
        get_engine: callable -> RoutingEngine or None
        get_cfg:    callable -> dict with 'disconnect_timeout' (default: POPT_CFG 'shutdown_cfg')
        """
        self._get_ports  = get_ports
        self._get_engine = get_engine or (lambda: None)
        self._get_cfg    = get_cfg or _cfg_from_popt
        self._soft       = set()    # id() of connections that got their soft conn_disco()
        self._exit       = False    # True while the run is the PoPT exit (port_id None)

    # == Time limit (read by the coordinator once per run)
    @property
    def deadline(self) -> int:
        try:
            return disconnect_timeout(self._get_cfg())
        except Exception as ex:
            logger.error(f"Shutdown disconnect_all: setting: {ex!r}")
            return DISCONNECT_TIMEOUT_DEF

    # == ShutdownStep
    def begin(self, port_id=None):
        self._soft = set()
        self._exit = port_id is None
        ports = self._ports(port_id)
        for pid, port in ports.items():
            self._try(f"block port {pid}", getattr(port, 'set_block_incoming_conn', None), BLOCK_REJECT)
        if not self.deadline:
            self.force(port_id)                 # 0 = hard at once (as before PRIO 34)
            return
        self._engine_call('l4_shutdown_begin', port_id)
        self._soft_disconnect(port_id)
        n = len(self._connections(port_id))
        if n:
            logger.info(f"Shutdown disconnect_all: {n} connection(s) on port {self._scope(port_id)}")

    def pending(self, port_id=None):
        texts = list(self._engine_call('l4_shutdown_pending', port_id) or [])
        self._soft_disconnect(port_id)          # carriers whose circuits are gone now
        for pid, _port, conn in self._connections(port_id):
            texts.append(f"L2 {self._call_of(conn)} (Port {pid})")
        return texts

    def force(self, port_id=None):
        self._engine_call('l4_shutdown_force', port_id)
        for pid, port, conn in self._connections(port_id):
            self._disco(pid, port, conn, hard=True)
        self._soft = set()

    # == Internal
    @staticmethod
    def _scope(port_id):
        return 'all' if port_id is None else port_id

    def _ports(self, port_id) -> dict:
        try:
            ports = dict(self._get_ports() or {})
        except Exception as ex:
            logger.error(f"Shutdown disconnect_all: ports: {ex!r}")
            return {}
        if port_id is None:
            return {pid: p for pid, p in ports.items() if p}
        port = ports.get(port_id)
        return {port_id: port} if port else {}

    def _connections(self, port_id) -> list:
        """ [(port_id, port, conn)] still open """
        out = []
        for pid, port in self._ports(port_id).items():
            conns = getattr(port, 'connections', None) or {}
            out.extend((pid, port, conn) for conn in list(conns.values()) if conn)
        return out

    def _soft_disconnect(self, port_id):
        engine = self._get_engine()
        busy = getattr(engine, 'l4_carrier_busy', None) if engine is not None else None
        for pid, port, conn in self._connections(port_id):
            if id(conn) in self._soft:
                continue
            if callable(busy):
                try:
                    if busy(conn):
                        continue
                except Exception as ex:
                    logger.error(f"Shutdown disconnect_all: l4_carrier_busy: {ex!r}")
            self._soft.add(id(conn))
            self._disco(pid, port, conn)

    def _disco(self, pid, port, conn, hard=False):
        what = f"{'hard ' if hard else ''}disconnect {self._call_of(conn)} on port {pid}"
        if self._exit:
            try:
                conn.cleanup_force = True       # nobody empties the QSO window buffer any more
            except Exception as ex:
                logger.error(f"Shutdown disconnect_all: cleanup_force: {ex!r}")
        request = getattr(port, 'request_disco', None)
        if callable(request):
            # port thread does it (soft: once; hard: DISC without waiting, also without soft before)
            self._try(what, request, conn, hard)
            return
        disco = getattr(conn, 'conn_disco', None)
        if not hard or id(conn) not in self._soft:
            self._try(what, disco)              # first call: soft
        if hard:
            self._try(what, disco)              # second call: hard

    def _engine_call(self, method, port_id):
        engine = self._get_engine()
        fnc = getattr(engine, method, None) if engine is not None else None
        if not callable(fnc):
            return None
        return self._try(f"{method}", fnc, port_id)

    @staticmethod
    def _call_of(conn) -> str:
        return str(getattr(conn, 'to_call_str', '') or '?')

    @staticmethod
    def _try(what, fnc, *args):
        if not callable(fnc):
            return None
        try:
            return fnc(*args)
        except Exception as ex:
            logger.error(f"Shutdown disconnect_all: {what}: {ex!r}", exc_info=True)
            return None
