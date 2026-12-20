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
from ax25.ax25_ports.tnc_emu.config import normalize_tnc2emu_cfg, PORT_TYPE, NOT_RADIO_TYPES
from ax25.ax25_ports.tnc_emu.core_adapter import PoptCoreAdapter
from ax25.ax25_ports.tnc_emu.kissmode import KissHandler, RawFeed
from ax25.ax25_ports.tnc_emu.monitor import MonitorFeed
from ax25.ax25_ports.tnc_emu.session import TncSession
from ax25.ax25_ports.tnc_emu.transport import make_transport, probe_expect, TransportError, TcpTransport
from cfg.constant import VER
from cfg.logger_config import logger, LOG_BOOK
from cfg.log_helpers import log_throttled
from cfg.popt_config import POPT_CFG

POLL_SEC = 0.02                 # longest wait for client bytes per loop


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
        self._port_thread = None
        self._torn_down = False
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
            self.transport.on_client = self._on_client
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

    def _probe(self, head: bytes):
        session = self.session
        if session is None:
            return 'any'
        return probe_expect(session.mode, session.channel_count, head)

    def close_device(self):
        """ Port manager (any thread) and again the port thread after its loop ended (as the Telnet port):
        the session is torn down in the port thread only, or here if the loop never ran. """
        self._loop_is_running = False
        if self._port_thread not in (None, threading.get_ident()):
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

    def _on_client(self, connected: bool, peer: str):
        LOG_BOOK.info(f'TNC2-EMU port {self.port_id}: client {"connected" if connected else "disconnected"} {peer}')
        if self.session is not None:
            self.session.client_connected(connected)

    # ------------------------------------------------------------------ port thread
    def _rx(self):
        if self._port_thread is None:
            self._port_thread = threading.get_ident()
        transport, session = self.transport, self.session
        if transport is None or session is None:
            time.sleep(POLL_SEC)
            return None
        data = transport.poll(POLL_SEC)
        if data:
            session.feed(data)
        self.adapter.process_events(session)
        self.monitor.process(session)
        out = session.take_output()
        if out and transport.connected:
            transport.write(out)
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
        if kiss_mode == 'virtual' and self._virtual_rx:
            buf = RxBuf()
            buf.raw_data = self._virtual_rx.pop(0)
            return buf
        return None

    def _tx_device(self, frame, tnc_channel=0):
        """ Only in KISS mode 'virtual': PoPT's frames on this port go to the client. """
        if self._kiss_mode() != 'virtual' or self.transport is None or not self.transport.connected:
            return
        self.transport.write(self.kiss.encode(bytes(frame.data_bytes)))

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
