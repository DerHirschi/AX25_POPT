import socket
from collections import deque

from ax25.ax25Error import AX25DeviceFAIL, AX25DeviceERROR, log_device_fail, log_close_error, fmt_addr
from ax25.ax25_l2.ax25AGWPE import AGWPEHandler, AGWPEDeframer
from .ax25Port import AX25Port, wait_readable
from .ax25Port_Classes import RxBuf
from .device_reopen import DeviceReopenMixin
from cfg.logger_config import logger


class AGWPE_TCP(DeviceReopenMixin, AX25Port):
    def __init__(self, port_id: int, port_handler):
        super().__init__(port_id, port_handler)
        self.tnc_protocol = AGWPEHandler(self._port_cfg)
        # K1: a recv() is no frame boundary - complete frames wait here, _rx() hands out one per call
        self._agw_deframer = AGWPEDeframer()
        self._agw_rx_queue = deque()
        try:
            self.init()
        except (AX25DeviceFAIL, AX25DeviceERROR):
            self._start_failed()
            log_device_fail(self)

    def init(self):
        if self._loop_is_running:
            # print("KISS TCP INIT")
            logger.info(f'Port {self.port_id}: AGWPE TCP INIT')
            self._agw_deframer.reset()
            self._agw_rx_queue.clear()
            sock_timeout = 0.2
            # self.kiss = b'\x00'
            self.device = socket.socket(family=socket.AF_INET, type=socket.SOCK_STREAM)
            try:
                self.device.settimeout(sock_timeout)
                self.device.connect(self._port_param)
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
            logger.info(f'Port {self.port_id}: AGWPE TCP INIT Done...')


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

    def _rx(self):
        if not self._agw_rx_queue:
            device = self.device
            if device is None:
                raise AX25DeviceERROR('no AGWPE connection', self)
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
