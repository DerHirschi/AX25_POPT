"""
PoPT TNC2 emulator port (port type 'TNC2-EMU', PRIO 29, spec doc/specs/tnc_emu_spec.txt).

A virtual port: foreign terminal and node programs use PoPT like a TNC2 with TheFirmware 2.7
(terminal mode, WA8DED hostmode, later KISS). The client comes in over TCP, a PTY or a serial line
(tnc_emu/transport.py). The connections of channels 1..n are AX25Conn service connections on the
bound radio port (tnc_emu/core_adapter.py); channel 0 shows the monitor of that port.

Thread: tasker_port-<id> (AX25Port._port_loop) owns the session; _rx() polls the client, feeds the
session, hands over the queued link events and monitor frames, and writes the answers back.
This port itself carries no AX.25 frames (KISS bridge: step T7).
"""
import threading
import time

from ax25.ax25Error import AX25DeviceFAIL, log_device_fail
from ax25.ax25_ports.ax25Port import AX25Port
from ax25.ax25_ports.tnc_emu.config import normalize_tnc2emu_cfg, PORT_TYPE
from ax25.ax25_ports.tnc_emu.core_adapter import PoptCoreAdapter
from ax25.ax25_ports.tnc_emu.monitor import MonitorFeed
from ax25.ax25_ports.tnc_emu.session import TncSession
from ax25.ax25_ports.tnc_emu.transport import make_transport, probe_expect, TransportError, TcpTransport
from cfg.constant import VER
from cfg.logger_config import logger, LOG_BOOK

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
        if not cfg['mycalls']:
            logger.warning(f'Port {self.port_id}: TNC2-EMU: no callsigns (mycalls) - the client cannot connect')
        self.adapter = self._adapter_factory(self._popt_handler, radio, cfg['mycalls'])
        self.session = TncSession(self.adapter, dict(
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
        add = getattr(self._popt_handler, 'add_monitor_listener', None)
        if add is not None:
            add(self.monitor.on_frame)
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
            remove(self.monitor.on_frame)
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
        return None

    def _tx_device(self, frame, tnc_channel=0):
        return      # no frames on this port (KISS bridge: T7)

    # ------------------------------------------------------------------ AX25Port overrides
    def _new_connection(self, ax25_frame, stat_cfg_fallback: str = ''):
        logger.warning(f'Port {self.port_id}: TNC2-EMU port: connections go over the radio port')
        return False

    def _update_monitor(self, ax25frame, tx: bool = True):
        return

    def _mh_input(self, ax25frame_conf, tx: bool, copy=False):
        return

    def _rx_digi_handler(self, ax25_frame):
        return False

    def _rx_UI_handler(self, ax25_frame):
        return False

    def _rx_echo(self, ax25_frame):
        return

    def _rx_new_conn_handler(self, ax25_frame, digi_call: str = ''):
        return True
