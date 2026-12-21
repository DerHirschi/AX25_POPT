import socket

from ax25.ax25Error import AX25DeviceFAIL, AX25DeviceERROR, log_device_fail
from ax25.ax25_l2.ax25Kiss import Kiss
from .ax25Port import AX25Port, wait_readable
from .ax25Port_Classes import RxBuf
from .device_reopen import DeviceReopenMixin
from cfg.logger_config import logger


KERNEL_SEND_TIMEOUT = 0.2      # socket timeout for send (as before R29); reads block at most RX_POLL_S

class AX25KernelDEV(DeviceReopenMixin, AX25Port):
    def __init__(self, port_id: int, port_handler):
        super().__init__(port_id, port_handler)
        self.tnc_protocol = Kiss(self._port_cfg)
        try:
            self.init()
        except AX25DeviceFAIL:
            self._start_failed()
            log_device_fail(self)

    def init(self):
        if self._loop_is_running:
            # print("KISS TCP INIT")
            logger.info(f'Port {self.port_id}: AX25-Kernel INIT')
            ETH_P_ALL = 3
            try:
                self.device = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(ETH_P_ALL))
            except (PermissionError, OSError) as e:
                self._init_failed(f'Port {self.port_id}: AX25 kernel socket for {self._port_param} failed: {e}')
                self.device = None
                raise AX25DeviceFAIL
            try:
                self.device.bind((self._port_param[0], 0))
                self.device.settimeout(KERNEL_SEND_TIMEOUT)     # send; reads wait with wait_readable (R29)
                self.device_is_running = True

            except (OSError, ConnectionRefusedError, ConnectionError) as e:
                self._init_failed(f'Port {self.port_id}: AX25 kernel interface {self._port_param} failed: {e}')
                self._close_handle(final=False)
                raise AX25DeviceFAIL

            else:
                if all((self.tnc_protocol.is_enabled, self.tnc_protocol.set_param)):
                    self.set_kiss_parm()
                return


    def _close_handle(self, final=True):
        """ X3b: the socket only (never the loop flag); any number of calls """
        device, self.device = self.device, None
        self.device_is_running = False
        if device is None:
            return
        try:
            device.close()
        except (OSError, AttributeError) as e:
            logger.error(f"Port {self.port_id}: closing the kernel socket failed: {e}")

    def set_kiss_parm(self):
        if self.tnc_protocol.protocol_name != 'KISS':
            return
        if self.tnc_protocol.is_enabled and self.device is not None and self.device_is_running:
            try:
                frame = self.tnc_protocol.set_all_parameter_ax25kernel()
                for el in frame:
                    self.device.sendall(el)
            except (OSError, ConnectionRefusedError, ConnectionError, socket.timeout) as e:
                logger.error(f"Port {self.port_id}: SetKiss Failed !! {e}")
                logger.error('{}'.format(e))
                raise AX25DeviceFAIL

    def _rx(self):
        #self.port_w_dog = time.time()
        device = self.device
        if device is None:
            raise AX25DeviceERROR('no kernel socket', self)
        try:
            if not wait_readable(device):
                return None             # R29: nothing within RX_POLL_S (no device error), the loop sends now
            recv_buff = device.recv(999)
        except socket.timeout:
            return None
        except (OSError, ValueError) as e:      # ValueError: poll()/select() on a closed socket
            raise AX25DeviceERROR(e, self)

        if recv_buff:
            de_kiss_fr = self.tnc_protocol.de_kiss_ax25kernel(recv_buff)
            if de_kiss_fr is not None:
                ret = RxBuf()
                ret.raw_data = bytes(de_kiss_fr)
                ret.kiss_frame = bytes(recv_buff)
                return ret
            if self.tnc_protocol.unknown_kiss_frame(recv_buff):
                return None
            return None
        else:
            return None

    def _tx_device(self, frame, tnc_channel=0):
        device = self.device
        if device is None:
            raise AX25DeviceERROR('no kernel socket', self)
        try:
            device.sendall(self.tnc_protocol.kiss_ax25kernel(frame.data_bytes))
        except (OSError, socket.timeout) as e:
            # X3b: no inline init() any more; the port thread restarts the device
            raise AX25DeviceERROR(e, self)
