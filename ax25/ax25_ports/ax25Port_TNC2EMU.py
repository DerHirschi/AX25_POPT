"""
PoPT TNC2 emulator port (port type 'TNC2-EMU', PRIO 29, spec doc/specs/tnc_emu_spec.txt).

A virtual port: foreign terminal and node programs use PoPT like a TNC2 with TheFirmware 2.7
(terminal mode, WA8DED hostmode, later KISS). The client comes in over TCP, a PTY or a serial line
(tnc_emu/transport.py). The connections of channels 1..n are AX25Conn service connections on the
bound radio port (tnc_emu/core_adapter.py); channel 0 shows the monitor of that port.

Thread: tasker_port-<id> (AX25Port._port_loop) owns the session; _rx() polls the client, feeds the
session, hands over the queued link events and monitor frames, and writes the answers back.
This port itself carries no AX.25 frames, except in KISS mode 'virtual' (spec §6): then it works
like a KISS radio port with the client as the only station on its channel.
KISS mode 'bridge' (default): client frames go out on the radio port through PoPT's TX path, frames
received there go to the client; frames with a PoPT station call as sender are dropped.
"""
import logging
import threading
import time

from ax25.ax25Error import AX25DeviceFAIL, log_device_fail
from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_ports.ax25Port import AX25Port
from ax25.ax25_ports.ax25Port_Classes import RxBuf
from ax25.ax25_ports.port_notice import port_sysmsg
from ax25.ax25_ports.tnc_emu.config import normalize_tnc2emu_cfg, PORT_TYPE, NOT_RADIO_TYPES
from ax25.ax25_ports.tnc_emu.core_adapter import PoptCoreAdapter
from ax25.ax25_ports.tnc_emu.kissmode import KissHandler, RawFeed
from ax25.ax25_ports.tnc_emu.monitor import MonitorFeed
from ax25.ax25_ports.tnc_emu.hosttap import HostTap, IN as TAP_IN, OUT as TAP_OUT
from ax25.ax25_ports.tnc_emu.session import TncSession, MODE_HOST
from ax25.ax25_ports.tnc_emu.transport import (
    make_transport, probe_expect, TransportError, TcpTransport, LocalTransport,
)
from cfg.constant import VER
from cfg.logger_config import logger, LOG_BOOK
from cfg.log_helpers import log_throttled
from cfg.popt_config import POPT_CFG
from core.statistics.hourly import HourlyCounters

POLL_SEC = 0.02                 # longest wait for client bytes per loop
HOURLY_EVERY_S = 1.0            # counters into emu_hourly at most this often (statistics provider 'tnc_emu')
HOURLY_KEYS = ('bytes_rx', 'bytes_tx', 'frames_in', 'frames_out', 'dropped')


class TNC2EMUPort(AX25Port):
    is_virtual_port = True          # not a radio port (port selection lists filter this)
    port_kind = PORT_TYPE

    def __init__(self, port_id: int, popt_handler, transport_factory=None, adapter_factory=None):
        super().__init__(port_id, popt_handler)
        self.emu_cfg = normalize_tnc2emu_cfg(self._port_cfg.get('parm_tnc2emu', {}))
        self._transport_factory = transport_factory or make_transport
        self._adapter_factory = adapter_factory or PoptCoreAdapter
        self.transport = None
        self.session = None
        self.adapter = None
        self.monitor = None
        self.kiss = None
        self.bridge = None
        self._virtual_rx = []
        self.bridge_dropped = 0         # client frames not sent (PoPT call as sender, X 0, no TX path)
        self._port_thread_ident = None
        self._torn_down = False
        self._local = None              # LocalTransport in use (port thread)
        self._local_req = None          # LocalTransport the window wants (GUI thread sets it)
        self._local_lock = threading.Lock()
        self.local_ignored = 0          # external bytes dropped while the window had the port
        self.host_tap = None            # PRIO 35d: read-only copy of the host mode traffic (window, off by default)
        # hourly counters for core/statistics/tnc_provider (KOORDINATION>TNC-18): fed from the counters the port
        # already keeps (port thread), clients on connect, channels in use seen per hour
        self.emu_hourly = HourlyCounters()
        self._hourly_last = {}
        self._hourly_next = 0.0
        try:
            self.init()
        except AX25DeviceFAIL:
            log_device_fail(self)

    # ------------------------------------------------------------------ device
    def init(self):
        if not self._loop_is_running:
            return
        cfg = self.emu_cfg
        radio = cfg['radio_port']
        if radio < 0 or radio == self.port_id:
            logger.error(f'Port {self.port_id}: TNC2-EMU: no radio port configured')
            raise AX25DeviceFAIL
        radio_typ = (POPT_CFG.get_port_CFG_fm_id(radio) or {}).get('parm_PortTyp', '')
        if radio_typ in NOT_RADIO_TYPES:
            logger.error(f'Port {self.port_id}: TNC2-EMU: port {radio} ({radio_typ}) cannot be the radio port')
            raise AX25DeviceFAIL
        if not cfg['mycalls']:
            logger.warning(f'Port {self.port_id}: TNC2-EMU: no callsigns (mycalls) - the client cannot connect')
        self.adapter = self._adapter_factory(self._popt_handler, radio, cfg['mycalls'])
        self.kiss = KissHandler(self._kiss_frame, self._kiss_param, self._kiss_exit, self.port_id)
        self.session = TncSession(self.adapter, kiss_handler=self.kiss, cfg=dict(
            channels=cfg['channels'], start_mode=cfg['start_mode'], resync_timeout=cfg['resync_timeout'],
            tf_defaults=cfg['tf_defaults'], mycalls=cfg['mycalls'], radio_params=cfg['radio_params'],
            version=f'PoPT TNC2-EMU {VER} (TF2.7 compatible)',
            signon=f'PoPT TNC2-Emulator (TF 2.7 kompatibel) {VER} - {cfg["channels"]} Channel',
        ))
        self.session.on_log = self._log
        try:
            self.transport = self._transport_factory(cfg, self.port_id)
            self.transport.on_client = self._on_ext_client
            self.transport.on_notice = self._on_transport_notice
            if isinstance(self.transport, TcpTransport):
                self.transport.probe = self._probe
            self.transport.open()
        except TransportError as ex:
            logger.error(f'Port {self.port_id}: TNC2-EMU: {ex}')
            self.transport = None
            raise AX25DeviceFAIL
        self.adapter.register()
        self.monitor = MonitorFeed(radio)
        self.bridge = RawFeed(radio)
        add = getattr(self._popt_handler, 'add_monitor_listener', None)
        if add is not None:
            add(self._on_monitor_frame)
        else:
            logger.info(f'Port {self.port_id}: TNC2-EMU: monitor not available (core without listener hook)')
        self._torn_down = False
        self.device_is_running = True
        LOG_BOOK.info(f'TNC2-EMU port {self.port_id}: started ({cfg["transport"]}, radio port {radio}, '
                      f'{cfg["channels"]} channels)')

    def _on_transport_notice(self, key: str, *args):
        """ L15: a transport event as one monitor line (throttled per port and event) """
        port_sysmsg(self, key, self.port_id, *args, event=(key,) + tuple(str(a) for a in args))

    def _probe(self, head: bytes):
        session = self.session
        if session is None:
            return 'any'
        return probe_expect(session.mode, session.channel_count, head)

    def close_device(self):
        """ Port manager (any thread) and again the port thread after its loop ended (as the Telnet port):
        the session is torn down in the port thread only, or here if the loop never ran. """
        self._loop_is_running = False
        if self._port_thread_ident not in (None, threading.get_ident()):
            return
        self._teardown()

    def _teardown(self):
        if self._torn_down:
            return
        self._torn_down = True
        remove = getattr(self._popt_handler, 'remove_monitor_listener', None)
        if remove is not None and self.monitor is not None:
            remove(self._on_monitor_frame)
        if self.adapter is not None:
            try:
                self.adapter.reset()            # the links of the emulator end with the port
            except Exception as ex:
                logger.error(f'Port {self.port_id}: TNC2-EMU: reset: {ex!r}')
            self.adapter.unregister()
        with self._local_lock:
            local, req = self._local, self._local_req
            self._local = self._local_req = None
        for lt in {local, req} - {None}:
            lt.close()
        self.stop_host_tap(self.host_tap)
        if self.transport is not None:
            self.transport.close()
        self.device_is_running = False
        LOG_BOOK.info(f'TNC2-EMU port {self.port_id}: stopped')

    def _on_monitor_frame(self, conf: dict):
        """ Monitor listener (radio port threads): never blocks. """
        self.monitor.on_frame(conf)
        self.bridge.on_frame(conf)

    # ------------------------------------------------------------------ KISS (spec §6)
    def _kiss_mode(self) -> str:
        """ '' outside KISS, else 'bridge' or 'virtual'. """
        session = self.session
        if session is None or session.mode != 'kiss':
            return ''
        return self.emu_cfg['kiss_mode']

    def _kiss_exit(self):
        LOG_BOOK.info(f'TNC2-EMU port {self.port_id}: KISS ended by the client')
        self.session.leave_kiss()
        self.kiss.reset()
        self._virtual_rx = []
        self.bridge.clear()

    def _kiss_param(self, name: str, value: int):
        session = self.session
        if name == 'TAIL':
            return
        session.state.v[name] = int(value)
        callback = session.cmds.on_radio_param
        if self.emu_cfg['radio_params'] == 'port' and callback is not None:
            callback(name, int(value))

    def _kiss_frame(self, raw: bytes):
        if self._kiss_mode() == 'virtual':
            self._virtual_rx.append(raw)
            return
        self._bridge_tx(raw)

    def _bridge_drop(self, why: str):
        self.bridge_dropped += 1
        log_throttled(logger, logging.WARNING, f'tnc2emu-bridge-{self.port_id}-{why}',
                      f'Port {self.port_id}: TNC2-EMU KISS bridge: frame dropped ({why}), '
                      f'{self.bridge_dropped} so far')

    def _bridge_tx(self, raw: bytes):
        if not self.session.state.v['X']:
            self._bridge_drop('X 0')
            return
        frame = AX25Frame()
        try:
            frame.decode_ax25frame(bytes(raw))
        except Exception:
            self._bridge_drop('not decodable')
            return
        if frame.from_call.call_str in POPT_CFG.get_all_stationCalls():
            self._bridge_drop(f'sender {frame.from_call.call_str} is a PoPT station')
            return
        radio = self._popt_handler.port_manager.ax25_ports.get(self.emu_cfg['radio_port'])
        send = getattr(radio, 'send_app_frame', None)
        if send is None or not send(frame):
            self._bridge_drop('no TX path on the radio port')

    def _log(self, text: str):
        LOG_BOOK.info(f'TNC2-EMU port {self.port_id}: {text}')

    def _on_ext_client(self, connected: bool, peer: str):
        if self._local is not None:
            return          # the window has the session; synced again when it lets go (_sync_local)
        self._on_client(connected, peer)

    def _on_client(self, connected: bool, peer: str):
        LOG_BOOK.info(f'TNC2-EMU port {self.port_id}: client {"connected" if connected else "disconnected"} {peer}')
        if connected:
            self.emu_hourly.add('clients')
        if self.session is not None:
            self.session.client_connected(connected)

    # ------------------------------------------------------------------ local terminal window (PRIO 35)
    def attach_local(self):
        """ GUI thread. -> (LocalTransport, '') or (None, who has the port / why not).
        First come, first served: the window never pushes an external client out, and while it has the
        port no external client gets in. """
        transport = self.transport
        if not self.device_is_running or transport is None or self.session is None:
            return None, 'stopped'
        with self._local_lock:
            if self._local_req is not None or self._local is not None:
                return None, LocalTransport.PEER
            transport.suspended = True          # first: a TCP client accepted from now on is refused
            occupant = transport.occupant()
            if occupant:
                transport.suspended = False
                return None, occupant
            local = LocalTransport(self.port_id)
            self._local_req = local
        return local, ''

    def detach_local(self, local):
        """ GUI thread: the window closes or disconnects. The port thread ends the session client. """
        with self._local_lock:
            if self._local_req is local:
                self._local_req = None
                if self._local is None and self.transport is not None:
                    self.transport.suspended = False    # the port thread never took it over

    # ------------------------------------------------------------------ host mode tap (PRIO 35d)
    def start_host_tap(self) -> HostTap:
        """ GUI thread: the window watches the host mode traffic (read only, memory only, see hosttap.py) """
        old = self.host_tap
        if old is not None:
            old.stop()
        self.host_tap = HostTap()
        return self.host_tap

    def stop_host_tap(self, tap):
        """ GUI thread: the window stops watching or closes; the pending copy is forgotten """
        if tap is None:
            return
        if self.host_tap is tap:
            self.host_tap = None
        tap.stop()

    def occupant(self) -> str:
        """ Who has the port now: '' free, 'PoPT terminal', 'tcp 127.0.0.1' ... (any thread). """
        if self._local is not None or self._local_req is not None:
            return LocalTransport.PEER
        transport = self.transport
        return transport.occupant() if transport is not None else ''

    def _sync_local(self):
        """ Port thread: take the window's request over (client change of the session happens here). """
        refused = None
        with self._local_lock:
            req, old = self._local_req, self._local
            if req is old:
                return
            if req is not None and self.transport is not None and self.transport.occupant():
                # a TCP client got in between the window's check and 'suspended' (review R21a NIT-2):
                # first come, first served - the window is told 'in use' instead of sharing the port
                refused, req = req, None
                self._local_req = None
            self._local = req
            if req is None and self.transport is not None:
                self.transport.suspended = False
        if refused is not None:
            refused.busy_with = self.transport.occupant()
            refused.close()                 # not opened: no client change of the session
        if old is not None:
            old.close()
        if req is not None:
            req.on_client = self._on_client
            req.open()
        elif old is not None and self.transport is not None and self.transport.connected:
            self._on_client(True, self.transport.peer)      # e.g. a PTY client that stayed open

    def _client_transport(self):
        return self._local if self._local is not None else self.transport

    # ------------------------------------------------------------------ port thread
    def _rx(self):
        if self._port_thread_ident is None:
            self._port_thread_ident = threading.get_ident()
        if self.transport is None or self.session is None:
            time.sleep(POLL_SEC)
            return None
        self._sync_local()
        transport, session = self._client_transport(), self.session
        if transport is not self.transport:
            ignored = self.transport.poll(0)            # PTY/serial input while the window has the port
            if ignored:
                self.local_ignored += len(ignored)
                log_throttled(logger, logging.WARNING, f'tnc2emu-local-{self.port_id}',
                              f'Port {self.port_id}: TNC2-EMU: {self.local_ignored} bytes of the external '
                              f'client dropped, the PoPT terminal window has the port')
        data = transport.poll(POLL_SEC)
        tap = self.host_tap
        host_before = session.mode == MODE_HOST
        if data:
            session.feed(data)
            if tap is not None and host_before:
                tap.put(TAP_IN, data)
        self.adapter.process_events(session)
        self.monitor.process(session)
        out = session.take_output()
        if out and transport.connected:
            transport.write(out)
            if tap is not None and (host_before or session.mode == MODE_HOST):
                tap.put(TAP_OUT, out)
        kiss_mode = self._kiss_mode()
        bridge_on = kiss_mode == 'bridge' and transport.connected
        if bridge_on != self.bridge.enabled:
            self.bridge.enabled = bridge_on
            LOG_BOOK.info(f'TNC2-EMU port {self.port_id}: KISS bridge to radio port {self.bridge.radio_port} '
                          f'{"started" if bridge_on else "ended"}')
            if not bridge_on:
                self.bridge.clear()
        if self.bridge.enabled:
            frames = self.bridge.take_all()
            if frames:
                transport.write(b''.join(self.kiss.encode(raw) for raw in frames))
        self._feed_hourly()
        if kiss_mode == 'virtual' and self._virtual_rx:
            buf = RxBuf()
            buf.raw_data = self._virtual_rx.pop(0)
            return buf
        return None

    def _feed_hourly(self, force: bool = False):
        """ port thread: what the counters grew since the last call goes into emu_hourly (a counter that got
            smaller started again, e.g. a new transport: taken as the new base) """
        now = time.monotonic()
        if not force and now < self._hourly_next:
            return
        self._hourly_next = now + HOURLY_EVERY_S
        tr, kiss = self.transport, self.kiss
        current = {
            'bytes_rx': getattr(tr, 'rx_bytes', 0),
            'bytes_tx': getattr(tr, 'tx_bytes', 0),
            'frames_in': getattr(kiss, 'frames_in', 0),
            'frames_out': getattr(kiss, 'frames_out', 0),
            'dropped': self.bridge_dropped,
        }
        for key in HOURLY_KEYS:
            value = int(current[key] or 0)
            last = self._hourly_last.get(key, 0)
            if value > last:
                self.emu_hourly.add(key, value - last)
            self._hourly_last[key] = value
        table = getattr(self.session, 'table', None)
        for ch in getattr(table, 'channels', ()):
            if ch.active:
                self.emu_hourly.seen('channels', ch.number)

    def _tx_device(self, frame, tnc_channel=0):
        """ Only in KISS mode 'virtual': PoPT's frames on this port go to the client. """
        transport = self._client_transport()
        if self._kiss_mode() != 'virtual' or transport is None or not transport.connected:
            return
        transport.write(self.kiss.encode(bytes(frame.data_bytes)))

    # ------------------------------------------------------------------ AX25Port overrides
    def _new_connection(self, ax25_frame, stat_cfg_fallback: str = ''):
        if self._kiss_mode() == 'virtual':
            return super()._new_connection(ax25_frame, stat_cfg_fallback)
        logger.warning(f'Port {self.port_id}: TNC2-EMU port: connections go over the radio port')
        return False

    def _update_monitor(self, ax25frame, tx: bool = True):
        if self._kiss_mode() == 'virtual':
            super()._update_monitor(ax25frame, tx)

    def _mh_input(self, ax25frame_conf, tx: bool, copy=False):
        if self._kiss_mode() == 'virtual':
            super()._mh_input(ax25frame_conf, tx, copy=copy)

    def _rx_digi_handler(self, ax25_frame):
        if self._kiss_mode() == 'virtual':
            return super()._rx_digi_handler(ax25_frame)
        return False

    def _rx_UI_handler(self, ax25_frame):
        if self._kiss_mode() == 'virtual':
            return super()._rx_UI_handler(ax25_frame)
        return False

    def _rx_echo(self, ax25_frame):
        if self._kiss_mode() == 'virtual':
            super()._rx_echo(ax25_frame)

    def _rx_new_conn_handler(self, ax25_frame, digi_call: str = ''):
        if self._kiss_mode() == 'virtual':
            return super()._rx_new_conn_handler(ax25_frame, digi_call)
        return True
