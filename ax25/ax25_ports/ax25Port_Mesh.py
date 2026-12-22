"""
Common base of the mesh ports (LoRa mesh networks: Meshtastic and MeshCore). A backend subclass sets
the driver, the config key, the packet size and the port numbers; everything else lives here once.

Phase 1 (user decision N46): UI/unproto only.
    TX  beacons, UI chat, APRS-like UI frames -> one mesh broadcast packet each (codec envelope)
    RX  mesh packets with our envelope -> RxBuf -> monitor, MH, UI handlers like any other port
    Connected AX.25 (SABM, I, RR ...), digipeating, NET/ROM NODES and IP over the mesh are refused: the
    airtime of a shared community mesh is far too small (planung/MESHTASTIC/ANALYSE_MESHTASTIC_DEV.md §3.2).

Threads:
    tasker_port-<id>   AX25Port._port_loop: _rx() / _tx_device(); only touches the link queues
    mesh_link-<id>     MeshLink: connect/reconnect, every library call (mesh/link.py)
    library threads    reader + pubsub callbacks -> MeshLink.on_receive (queue)
Nothing in the port thread blocks on the device.
"""
import logging
import threading
import time
from collections import OrderedDict

from ax25.ax25Error import AX25DeviceFAIL, log_device_fail
from ax25.ax25_ports.ax25Port import AX25Port
from ax25.ax25_ports.ax25Port_Classes import RxBuf
from ax25.ax25_ports.mesh import codec, node_store
from ax25.ax25_ports.mesh.config import BROADCAST_ID, MODE_UI, UNKNOWN_NODE
from ax25.ax25_ports.mesh.link import MeshLink
from ax25.ax25_ports.mesh.text_bridge import CHUNK as BRIDGE_CHUNK, TextBridge
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from core.statistics.hourly import HourlyCounters

MAX_PACKETS_PER_RX = 20         # mesh packets handled per _rx() call (the rest waits in the link queue)
NODE_TABLE_MAX = 512            # learned call -> mesh node entries (kept on disk: mesh/node_store.py)
BLOCKED_PIDS = {0xCF: 'NET/ROM', 0xCC: 'IP', 0xCD: 'ARP', 0xCE: 'FlexNet', 0x08: 'segmented'}
BRIDGE_TICK_SEC = 1.0
RX_WAIT_SEC = 0.02


def ax25_source_call(raw: bytes) -> str:
    """ 'MD1ABC-7' from a raw AX.25 frame, '' if malformed. """
    raw = bytes(raw or b'')
    if len(raw) < 14:
        return ''
    try:
        call = bytes(b >> 1 for b in raw[7:13]).decode('ascii').strip()
    except UnicodeDecodeError:
        return ''
    if not call.isalnum():
        return ''
    ssid = (raw[13] >> 1) & 0x0F
    return f'{call}-{ssid}' if ssid else call


class MeshPortBase(AX25Port):
    """ Backend independent part of a mesh port. Subclasses set the class attributes and _make_driver(). """
    is_virtual_port = False         # a real radio, but never a routing/digi port (see BLOCKED_PIDS)
    is_mesh_port = True
    port_kind = 'MESH'
    backend_name = 'Mesh'
    driver_kind = ''                # Meshtastic: 'library' | 'builtin' (property of the subclass)
    cfg_key = ''                    # port config key of the backend dict (e.g. 'parm_meshtastic')
    max_payload = codec.MESHTASTIC_MAX_PAYLOAD
    text_chunk = BRIDGE_CHUNK       # bytes per chat text packet
    fixed_port_params = {}

    def __init__(self, port_id: int, port_handler, driver=None):
        self.enforce_fixed_params(port_id)
        super().__init__(port_id, port_handler)
        self.mesh_cfg = self._normalize_cfg(self._port_cfg.get(self.cfg_key, {}))
        self._warn_clamped_gap()
        self._driver = driver
        self.link = None
        self.bridge = None
        self._next_bridge_tick = 0.0
        self._fail_reason = ''
        self._tx_cache = None                   # (frame, payload) between tx() and _tx_device() (port thread)
        self._nodes = OrderedDict()             # call -> {'node': '!..', 'hops': n, 'seen': t}
        self._nodes_lock = threading.Lock()     # port thread writes, GUI/CLI read
        self._nodes_dirty = False
        self._nodes_next_save = time.monotonic() + node_store.SAVE_INTERVAL_SEC
        self._nodes_path = node_store.nodes_path(port_id)
        self._nodes_fp = node_store.port_fingerprint(self.port_typ, self._link_target() or {})
        self._nodes.update(node_store.load_nodes(self._nodes_path, self._nodes_fp, NODE_TABLE_MAX,
                                                 label=f'Port {self.port_id}: {self.backend_name}'))
        self.mesh_stats = dict(rx_ax25=0, rx_text=0, rx_foreign=0, rx_unknown=0, rx_other_channel=0,
                               tx_ax25=0, tx_dropped=0, tx_refused_conn=0, tx_too_long=0, tx_blocked_pid=0,
                               tx_refused_digi=0)
        self.mesh_hourly = HourlyCounters()     # per hour for the statistics window (core/statistics/mesh_provider)
        try:
            self.init()
        except AX25DeviceFAIL:
            log_device_fail(self, self._fail_reason)

    # ------------------------------------------------------------------ backend hooks
    def _normalize_cfg(self, cfg) -> dict:
        raise NotImplementedError

    def _library_available(self) -> tuple:
        return True, ''

    def _make_driver(self):
        raise NotImplementedError

    def _install_hint(self) -> str:
        """ How to get the missing optional package (one line, for the start error). """
        return ''

    def _link_target(self) -> dict:
        raise NotImplementedError

    def _ax25_portnums(self) -> tuple:
        """ (rx portnums carrying AX.25, tx portnum) """
        raise NotImplementedError

    def _is_text_portnum(self, portnum: int) -> bool:
        return False

    def _want_portnums(self) -> tuple:
        raise NotImplementedError

    def _text_portnum(self) -> int:
        """ Port number of chat text (text bridge) """
        raise NotImplementedError

    # ------------------------------------------------------------------ config
    def _warn_clamped_gap(self):
        """ A stored tx_gap below the floor (old config, hand edit) is raised: say so once (R18 S3). """
        raw = (self._port_cfg.get(self.cfg_key) or {}).get('tx_gap')
        try:
            raw = float(raw)
        except (TypeError, ValueError):
            return
        if raw < self.mesh_cfg['tx_gap']:
            logger.warning(f'Port {self.port_id}: {self.backend_name}: tx_gap {raw:g} s is below the minimum, '
                           f"using {self.mesh_cfg['tx_gap']:g} s (protects the shared mesh)")

    @classmethod
    def enforce_fixed_params(cls, port_id: int) -> dict:
        """ Fixed AX.25 parameters of a mesh port in POPT_CFG (AX25Conn and the GUI read them from there). """
        port_cfg = dict(POPT_CFG.get_port_CFG_fm_id(port_id) or {})
        if not port_cfg or not cls.fixed_port_params:
            return port_cfg
        changed = {key: value for key, value in cls.fixed_port_params.items() if port_cfg.get(key) != value}
        if changed:
            port_cfg.update(changed)
            POPT_CFG.set_port_CFG_fm_id(port_id, port_cfg)
            logger.info(f'Port {port_id}: {cls.backend_name}: fixed port parameters set {sorted(changed)}')
        return port_cfg

    def _port_profile(self) -> str:
        cfg = self._normalize_cfg(self._port_cfg.get(self.cfg_key, {}))
        return (f"type={self.port_typ}, conn={cfg.get('conn')}, mode={cfg.get('mode')}, "
                f"channel={cfg.get('channel_index')}, hops={cfg.get('hop_limit')}")

    # ------------------------------------------------------------------ device
    def init(self):
        if not self._loop_is_running:
            return
        if self._driver is None:
            ok, reason = self._library_available()
            if not ok:
                self._fail_reason = f'{self.backend_name}: {reason}. {self._install_hint()}'
                raise AX25DeviceFAIL
            self._driver = self._make_driver()
        target = self._link_target()
        if not target:
            self._fail_reason = f'{self.backend_name}: no device configured (host or serial device)'
            raise AX25DeviceFAIL
        self.link = MeshLink(self.port_id, target, self.mesh_cfg, driver=self._driver,
                             want_portnums=self._want_portnums(), label=self.backend_name)
        self.link.start()               # connects in the background, never blocks the port start
        if self.mesh_cfg.get('bridge_console') or self.mesh_cfg.get('bridge_converse'):
            self.bridge = self._make_bridge()
        self.device_is_running = True

    def _make_bridge(self) -> TextBridge:
        from core.security import get_security
        handler = self._popt_handler
        return TextBridge(
            self.port_id, self.mesh_cfg, self._send_text_packet,
            user_db=getattr(handler, 'userDB', None),
            converse_getter=lambda: handler.get_loConverse(),
            security_getter=get_security,
            block_getter=lambda: POPT_CFG.get_block_list_by_id(self.port_id),     # exact entries (R41 S6 SOLL)
            chunk=self.text_chunk,
        )

    def _send_text_packet(self, payload: bytes, dest: str) -> bool:
        link = self.link
        return link is not None and link.send(payload, self._text_portnum(), dest=dest,
                                              channel=self.mesh_cfg.get('channel_index', 0),
                                              hop_limit=self.mesh_cfg.get('hop_limit', 3))

    def mesh_send_text(self, text: str, dest: str = BROADCAST_ID) -> bool:
        """ Sysop console -> mesh chat (any thread). False: bridge off, limit or device not connected. """
        bridge = self.bridge
        return bridge is not None and bridge.send_text(text, dest)

    def close_device(self):
        self._loop_is_running = False
        bridge = self.bridge
        if bridge is not None:
            bridge.shutdown()           # converse logouts first, while the link may still send
        link = self.link
        if link is not None:
            link.stop()
        self.device_is_running = False
        self._save_nodes()

    def _save_nodes(self):
        """ Learned nodes -> data/mesh/ if something changed (port thread or close, never per packet). """
        with self._nodes_lock:
            if not self._nodes_dirty:
                return
            self._nodes_dirty = False
            nodes = dict(self._nodes)
        if not node_store.save_nodes(self._nodes_path, self._nodes_fp, self.port_typ, nodes,
                                     label=f'Port {self.port_id}: {self.backend_name}'):
            with self._nodes_lock:
                self._nodes_dirty = True        # next interval tries again

    def _task_Port(self):
        super()._task_Port()
        now = time.monotonic()
        if now >= self._nodes_next_save:
            self._nodes_next_save = now + node_store.SAVE_INTERVAL_SEC
            self._save_nodes()

    # ------------------------------------------------------------------ status (any thread)
    def mesh_status(self) -> dict:
        link = self.link
        result = dict(link.status()) if link is not None else dict(state='stopped')
        result.update(self.mesh_stats)
        result['backend'] = self.backend_name
        result['driver'] = self.driver_kind
        device_status = getattr(self._driver, 'device_status', None)
        if callable(device_status):
            try:
                result.update({f'dev_{key}': value for key, value in device_status().items()})
            except Exception as ex:
                logger.debug(f'Port {self.port_id}: {self.backend_name}: device status: {ex!r}')
        result['nodes'] = len(self._nodes)
        bridge = self.bridge
        if bridge is not None:
            result.update({f'bridge_{key}': value for key, value in bridge.stats.items()})
        return result

    def mesh_nodes(self) -> list:
        """ [{'call', 'node', 'hops', 'seen'}] newest first (learned from received frames; kept over a
        restart, a hint for display only, never an identity: mesh/node_store.py). """
        with self._nodes_lock:
            rows = [dict(call=call, **entry) for call, entry in self._nodes.items()]
        rows.reverse()
        return rows

    def node_of_call(self, call: str) -> str:
        with self._nodes_lock:
            entry = self._nodes.get(str(call or '').upper())
        return entry['node'] if entry else ''

    # ------------------------------------------------------------------ port thread
    def _rx(self):
        link = self.link
        if link is None:
            time.sleep(0.05)
            return None
        bridge = self.bridge
        if bridge is not None:
            now = time.monotonic()
            if now >= self._next_bridge_tick:
                self._next_bridge_tick = now + BRIDGE_TICK_SEC
                bridge.tick()
        rx_portnums, _tx_portnum = self._ax25_portnums()
        for number in range(MAX_PACKETS_PER_RX):
            # the first call waits a little: an idle mesh port must not spin the port loop (review R18 N7)
            pkt = link.receive(RX_WAIT_SEC if number == 0 else 0.0)
            if pkt is None:
                return None
            if not self._for_us(pkt):
                self.mesh_stats['rx_other_channel'] += 1
                continue
            if pkt.from_id != UNKNOWN_NODE:     # MeshCore datagrams carry no sender: not one node for all
                self.mesh_hourly.seen('nodes', pkt.from_id)
            if pkt.portnum in rx_portnums:
                kind, ptype, body = codec.classify(pkt.payload)
                if kind == codec.KIND_POPT and ptype == codec.TYPE_AX25:
                    self.mesh_stats['rx_ax25'] += 1
                    self.mesh_hourly.add('rx_ax25')
                    self._learn_node(body, pkt)
                    buf = RxBuf()
                    buf.raw_data = body
                    return buf
                if kind == codec.KIND_POPT_UNKNOWN:
                    self.mesh_stats['rx_unknown'] += 1
                    continue
                if kind == codec.KIND_TEXT and self._is_text_portnum(pkt.portnum):
                    self._rx_mesh_text(pkt)
                    continue
                self.mesh_stats['rx_foreign'] += 1
                logger.debug(f'Port {self.port_id}: {self.backend_name}: foreign data from {pkt.from_id}, '
                             f'{len(pkt.payload)} bytes')
                continue
            if self._is_text_portnum(pkt.portnum):
                self._rx_mesh_text(pkt)
        return None

    def _for_us(self, pkt) -> bool:
        if pkt.broadcast:
            return pkt.channel == self.mesh_cfg.get('channel_index', 0)
        link = self.link
        return link is not None and pkt.to_id == link.my_node_id

    def _learn_node(self, raw: bytes, pkt):
        call = ax25_source_call(raw)
        if not call or pkt.from_id == UNKNOWN_NODE:
            return          # no sender id (MeshCore datagram): a node <-> call pair would be a guess
        with self._nodes_lock:
            self._nodes.pop(call, None)
            self._nodes[call] = dict(node=pkt.from_id, hops=pkt.hops, seen=time.time())
            self._nodes_dirty = True
            while len(self._nodes) > NODE_TABLE_MAX:
                self._nodes.popitem(last=False)

    def _rx_mesh_text(self, pkt):
        """ Chat text from the mesh (phone apps) -> text bridge (if on). The text itself is never logged. """
        self.mesh_stats['rx_text'] += 1
        self.mesh_hourly.add('rx_text')
        logger.debug(f'Port {self.port_id}: {self.backend_name}: text from {pkt.from_id}, {len(pkt.payload)} bytes')
        bridge = self.bridge
        if bridge is not None:
            try:
                bridge.on_text(pkt)
            except Exception as ex:
                log_throttled(logger, logging.ERROR, ('mesh_bridge_fail', self.port_id),
                              f'Port {self.port_id}: {self.backend_name}: text bridge failed: {type(ex).__name__}',
                              exc_info=True)

    def tx(self, frame):
        """ Checked before tx_out(): a refused frame never shows up as sent in the monitor or the MH. """
        payload = self._tx_payload(frame)
        if payload is None:
            return
        self._tx_cache = (frame, payload)       # _tx_device() of the same frame does not encode again (N6)
        super().tx(frame)

    def _tx_payload(self, frame):
        """ Mesh payload of a frame, None (counted, logged) if it must not or cannot go over the mesh. """
        flag = getattr(getattr(frame, 'ctl_byte', None), 'flag', '')
        if self.mesh_cfg.get('mode', MODE_UI) == MODE_UI and flag != 'UI':
            self.mesh_stats['tx_refused_conn'] += 1
            log_throttled(logger, logging.INFO, ('mesh_tx_conn', self.port_id),
                          f'Port {self.port_id}: {self.backend_name}: only UI frames in mode UI, {flag} not sent')
            return None
        if any(getattr(via, 'c_bit', False) for via in getattr(frame, 'via_calls', None) or ()):
            # digipeated frame (H bit set, e.g. from the APRS digi): never repeat into a flooding mesh (R18 S6)
            self.mesh_stats['tx_refused_digi'] += 1
            log_throttled(logger, logging.INFO, ('mesh_tx_digi', self.port_id),
                          f'Port {self.port_id}: {self.backend_name}: digipeated frames are not sent over the mesh')
            return None
        pid = self._pid_of(frame)
        if pid in BLOCKED_PIDS:
            self.mesh_stats['tx_blocked_pid'] += 1
            log_throttled(logger, logging.INFO, ('mesh_tx_pid', self.port_id),
                          f'Port {self.port_id}: {self.backend_name}: {BLOCKED_PIDS[pid]} frames are not sent '
                          f'over the mesh')
            return None
        try:
            return codec.encode_ax25(bytes(frame.data_bytes), self.max_payload)
        except (codec.MeshCodecError, AttributeError, TypeError) as ex:
            self.mesh_stats['tx_too_long'] += 1
            log_throttled(logger, logging.WARNING, ('mesh_tx_long', self.port_id),
                          f'Port {self.port_id}: {self.backend_name}: frame not sent: {ex}')
            return None

    def _tx_device(self, frame, tnc_channel=0):
        cached, self._tx_cache = self._tx_cache, None
        payload = cached[1] if cached is not None and cached[0] is frame else self._tx_payload(frame)
        if payload is None:
            return
        _rx_portnums, tx_portnum = self._ax25_portnums()
        link = self.link
        if link is not None and link.send(payload, tx_portnum, dest=BROADCAST_ID,
                                          channel=self.mesh_cfg.get('channel_index', 0),
                                          hop_limit=self.mesh_cfg.get('hop_limit', 3)):
            self.mesh_stats['tx_ax25'] += 1
            self.mesh_hourly.add('tx_ax25')
        else:
            self.mesh_stats['tx_dropped'] += 1
            self.mesh_hourly.add('tx_dropped')
            log_throttled(logger, logging.WARNING, ('mesh_tx_drop', self.port_id),
                          f'Port {self.port_id}: {self.backend_name}: frame dropped '
                          f'(device {getattr(link, "state", "missing")})')

    @staticmethod
    def _pid_of(frame) -> int:
        try:
            return int(frame.pid_byte.hex)
        except (AttributeError, TypeError, ValueError):
            return -1

    # ------------------------------------------------------------------ AX25Port overrides (phase 1: UI only)
    def _new_connection(self, ax25_frame, stat_cfg_fallback: str = ''):
        log_throttled(logger, logging.WARNING, ('mesh_no_conn', self.port_id),        # per attempt (LOGS M3)
                      f'Port {self.port_id}: {self.backend_name}: connections are not possible in mode UI')
        return False

    def _rx_new_conn_handler(self, ax25_frame, digi_call: str = ''):
        log_throttled(logger, logging.INFO, ('mesh_rx_conn', self.port_id),
                      f'Port {self.port_id}: {self.backend_name}: connect request of '
                      f'{getattr(ax25_frame.from_call, "call_str", "?")} ignored (mode UI)')
        return True         # handled: no DM, nothing is sent

    def _rx_digi_handler(self, ax25_frame):
        return False        # never digipeat into a flooding mesh

    def _rx_UI_handler(self, ax25_frame):
        if self._pid_of(ax25_frame) in BLOCKED_PIDS:
            return False    # no NET/ROM or IP over the mesh
        return super()._rx_UI_handler(ax25_frame)

    def _update_monitor(self, ax25frame, tx: bool = True):
        if self.mesh_cfg.get('show_monitor', True):
            super()._update_monitor(ax25frame, tx)
