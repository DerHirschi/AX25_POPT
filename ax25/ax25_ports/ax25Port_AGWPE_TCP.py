import logging
import socket
from collections import deque

from ax25.ax25Error import AX25DeviceFAIL, AX25DeviceERROR, log_device_fail, log_close_error, fmt_addr
from ax25.ax25_l2.ax25AGWPE import AGWPEHandler, AGWPEDeframer
from .ax25Port import AX25Port, wait_readable
from .ax25Port_Classes import RxBuf
from .device_reopen import DeviceReopenMixin
from .port_limits import TCP_IO_TIMEOUT_S, tcp_connect_timeout
from .port_notice import port_sysmsg
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger


class AGWPE_TCP(DeviceReopenMixin, AX25Port):
    _agw_other_seen = 0           # G4: count of other-port frames already reported

    def __init__(self, port_id: int, port_handler):
        super().__init__(port_id, port_handler)
        self.tnc_protocol = AGWPEHandler(self._port_cfg, log_tag=f'Port {self.port_id}: ')
        # K1: a recv() is no frame boundary - complete frames wait here, _rx() hands out one per call
        self._agw_deframer = AGWPEDeframer()
        self._agw_rx_queue = deque()
        try:
            self.init()
        except (AX25DeviceFAIL, AX25DeviceERROR):
            if not self._start_failed():        # U2c: no ERROR when the port goes on trying
                log_device_fail(self)

    def init(self):
        if self._loop_is_running:
            # print("KISS TCP INIT")
            self._init_log(f'Port {self.port_id}: AGWPE TCP INIT')
            self._agw_deframer.reset()
            self._agw_rx_queue.clear()
            # self.kiss = b'\x00'
            self.device = socket.socket(family=socket.AF_INET, type=socket.SOCK_STREAM)
            try:
                # TNC S2 (R78): the connect waits parm_tcp_connect_timeout (default 3 s), the reads after it
                # TCP_IO_TIMEOUT_S as before
                self.device.settimeout(tcp_connect_timeout(self._port_cfg))
                self.device.connect(self._port_param)
                self.device.settimeout(TCP_IO_TIMEOUT_S)
                self.device_is_running = True

            except Exception as e:
                self._init_failed(f'Port {self.port_id}: AGWPE connect to {fmt_addr(self._port_param)} failed: {e}')
                self._close_handle(final=False)
                raise AX25DeviceFAIL

            start_seq = self.tnc_protocol.device_start()

            for start_cmd in start_seq:
                try:
                    self.device.sendall(start_cmd)
                    # print(self.device.recv(999))
                except Exception as e:
                    self._init_failed(f'Port {self.port_id}: AGWPE start command failed: {e}')
                    self._close_handle(final=False)
                    raise AX25DeviceFAIL
                try:
                    recv_buff = self.device.recv(4096)
                    for agw_frame in self._agw_deframer.feed(recv_buff):
                        self.tnc_protocol.decode_tnc(agw_frame)
                except socket.timeout:
                    pass
                except Exception as e:
                    self._init_failed(f'Port {self.port_id}: AGWPE start answer failed: {e}')
                    self._close_handle(final=False)
                    raise AX25DeviceFAIL
            self._init_log(f'Port {self.port_id}: AGWPE TCP INIT Done...')
            self._agw_port_notice()

    def _agw_port_notice(self):
        """ L9 (gap audit r42 part 2): the server does not offer parm_agw_port - everything sent is lost there,
            and the port still runs: one monitor line (throttled); the port settings show it too """
        missing = getattr(self.tnc_protocol, 'port_missing', None)
        if missing:
            port_sysmsg(self, 't2e_sysmsg_agw_port_missing', self.port_id, missing[0], missing[1],
                        event=('agw_port_missing', missing))


    def _reset_rx(self):
        self._agw_deframer.reset()
        self._agw_rx_queue.clear()

    def _close_handle(self, final=True):
        """ X3b: the socket only (never the loop flag); any number of calls """
        device, self.device = self.device, None
        self.device_is_running = False
        if device is None:
            return
        try:
            device.shutdown(socket.SHUT_RDWR)
        except Exception as e:
            if final:
                log_close_error(self.port_id, e)
        try:
            device.close()
        except Exception as e:
            log_close_error(self.port_id, e)

    def _device_tx_ready(self) -> bool:
        """ G4 (parm_agw_flow): the port loop hands no frame to the server while it holds too many """
        return self.tnc_protocol.tx_ready()

    def _flow_poll(self, device):
        """ G4: flow control blocked - ask the server again how many frames still wait ('y') """
        if not self.tnc_protocol.y_query_due():
            if self.tnc_protocol.server_hung:
                # S6: held too long without an answer - the restart of the device port (no burst, frames kept)
                raise AX25DeviceERROR('AGWPE server silent (flow control held too long)', self)
            return
        try:
            device.sendall(self.tnc_protocol.y_query())
        except Exception as e:
            raise AX25DeviceERROR(e, self)

    def _log_other_ports(self):
        proto = self.tnc_protocol
        if proto.rx_other_port != self._agw_other_seen:
            self._agw_other_seen = proto.rx_other_port
            log_throttled(logger, logging.INFO, ('agw_other_port', self.port_id),
                          f"Port {self.port_id}: AGWPE frames of other AGW ports ignored "
                          f"(parm_agw_port {proto.agw_port}): {proto.rx_other_port} so far")

    def _rx(self):
        if not self._agw_rx_queue:
            device = self.device
            if device is None:
                raise AX25DeviceERROR('no AGWPE connection', self)
            self._flow_poll(device)
            try:
                if not wait_readable(device):
                    return None         # R29: nothing within RX_POLL_S (no device error), the loop sends now
                recv_buff = device.recv(4096)
            except socket.timeout:
                return None
            except Exception as e:
                raise AX25DeviceERROR(e, self)
            if not recv_buff:
                # M2: b'' = the AGWPE server closed the connection (before: None for ever, port silent)
                raise AX25DeviceERROR('connection closed by the AGWPE server', self)
            self._agw_rx_queue.extend(self._agw_deframer.feed(recv_buff))
        while self._agw_rx_queue:
            agw_frame  = self._agw_rx_queue.popleft()
            de_kiss_fr = self.tnc_protocol.decode_tnc(agw_frame)
            if de_kiss_fr is not None:
                ret = RxBuf()
                ret.raw_data   = bytes(de_kiss_fr)
                ret.kiss_frame = bytes(agw_frame)
                return ret
        self._log_other_ports()
        self._agw_port_notice()
        return None

    def _tx_device(self, frame, tnc_channel=0):
        device = self.device
        if device is None:
            raise AX25DeviceERROR('no AGWPE connection', self)
        try:
            device.sendall(self.tnc_protocol.encode_tnc(frame.data_bytes))
        except Exception as e:
            # X3b: no inline init() any more (old socket stayed open); the port thread restarts the device
            raise AX25DeviceERROR(e, self)
