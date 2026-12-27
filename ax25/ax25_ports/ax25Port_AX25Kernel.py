import os
import socket
import struct
import sys

from ax25.ax25Error import AX25DeviceFAIL, AX25DeviceERROR, AX25DecodingERROR, log_device_fail
from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_l2.ax25Kiss import Kiss
from .ax25Port import AX25Port, wait_readable
from .ax25Port_Classes import RxBuf
from .device_reopen import DeviceReopenMixin
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from .kernel_const import KERNEL_OUTGOING_MODES, KERNEL_OUTGOING_DEFAULT
try:
    import fcntl                # Linux only: the port exists only there; Windows must import this module
except ImportError:             # (ax25_ports/__init__, KOORDINATION>AX25-49)
    fcntl = None


KERNEL_SEND_TIMEOUT = 0.2      # socket timeout for send (as before R29); reads block at most RX_POLL_S
KERNEL_RX_MAX = 4096           # G5 (N6): one packet; before 999, frames reach 2048+ (EAX, large PacLen)
PACKET_OUTGOING = getattr(socket, 'PACKET_OUTGOING', 4)
SIOCGIFHWADDR = 0x8927


def outgoing_mode(port_cfg: dict) -> str:
    mode = str((port_cfg or {}).get('parm_kernel_outgoing', KERNEL_OUTGOING_DEFAULT))
    return mode if mode in KERNEL_OUTGOING_MODES else KERNEL_OUTGOING_DEFAULT


def ax25_hw_call(hwaddr: bytes) -> str:
    """ 'CALL' or 'CALL-SSID' from the 7 byte AX.25 hardware address of an interface ('' if none) """
    if len(hwaddr) < 7:
        return ''
    call = ''.join(chr(b >> 1) for b in hwaddr[:6]).strip()
    ssid = (hwaddr[6] >> 1) & 0x0F
    if not call:
        return ''
    return f'{call}-{ssid}' if ssid else call


def _base(call: str) -> str:
    """ the call without its SSID (spec foreign_protocols_ax25_kernel §2 L1, finding S4: 'compared without SSID') """
    return str(call or '').upper().strip().split('-')[0]


def raw_right_hint(executable=None, prefix=None, base_prefix=None) -> str:
    """ how to give the right for raw sockets (no root for PoPT). Never to the system Python (KOORDINATION, test of
        the kernel port on a test server): every program run with it would get raw sockets. A venv of its own with
        a copy of the interpreter (--copies) and the right only on that copy; PoPT runs as a normal user """
    exe = os.path.realpath(executable or sys.executable)
    prefix = sys.prefix if prefix is None else prefix
    base = sys.base_prefix if base_prefix is None else base_prefix
    head = ('PoPT needs the right CAP_NET_RAW for the AX.25 kernel port (no root). Never give it to the system '
            'Python: every program started with it would get raw sockets.')
    own_copy = False
    if os.path.realpath(prefix) != os.path.realpath(base):
        try:
            root = os.path.realpath(prefix)
            own_copy = os.path.commonpath([exe, root]) == root
        except ValueError:          # other drive (Windows)
            own_copy = False
    if own_copy:
        return (f'{head} This venv has its own interpreter copy; give the right to it once: '
                f'sudo setcap cap_net_raw=ep {exe} - then start PoPT as a normal user with it.')
    return (f'{head} Make a venv for PoPT with its own copy of the interpreter and give the right only to that '
            f'copy: python3 -m venv --copies DIR; sudo setcap cap_net_raw=ep DIR/bin/python3; then start PoPT as a '
            f'normal user: DIR/bin/python3 PoPT.py (this interpreter is {exe}, not an own copy).')


def read_interface_call(ifname: str) -> str:
    """ CALL-SSID of a kernel AX.25 interface (SIOCGIFHWADDR, no right needed), '' when it is not there or not
        readable (no Linux, no such interface) """
    if fcntl is None:
        return ''
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            ifreq = struct.pack('256s', str(ifname).encode()[:15])
            answer = fcntl.ioctl(sock.fileno(), SIOCGIFHWADDR, ifreq)
    except (OSError, ValueError, TypeError, AttributeError):
        return ''
    return ax25_hw_call(answer[18:25])


def call_clash(if_call: str, station_calls) -> str:
    """ the PoPT station call the interface call equals (compared without SSID), '' when none """
    base = _base(if_call)
    if not base:
        return ''
    for call in station_calls or ():
        if _base(call) == base:
            return str(call)
    return ''


class AX25KernelDEV(DeviceReopenMixin, AX25Port):
    def __init__(self, port_id: int, port_handler):
        super().__init__(port_id, port_handler)
        self.tnc_protocol = Kiss(self._port_cfg)
        try:
            self.init()
        except AX25DeviceFAIL:
            if not self._start_failed():        # U2c: no ERROR when the port goes on trying
                log_device_fail(self)

    def init(self):
        if self._loop_is_running:
            # print("KISS TCP INIT")
            self._init_log(f'Port {self.port_id}: AX25-Kernel INIT')
            ETH_P_ALL = 3
            try:
                self.device = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(ETH_P_ALL))
            except PermissionError as e:
                # G5: say what is missing and how to give it, not only the errno
                self._init_failed(f'Port {self.port_id}: AX25 kernel socket for {self._port_param} failed: {e}. '
                                  f'{raw_right_hint()}')
                self.device = None
                raise AX25DeviceFAIL
            except OSError as e:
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
                self._check_interface_call()
                if all((self.tnc_protocol.is_enabled, self.tnc_protocol.set_param)):
                    self.set_kiss_parm()
                return

    def _interface_call(self) -> str:
        try:
            ifreq = struct.pack('256s', str(self._port_param[0]).encode()[:15])
            answer = fcntl.ioctl(self.device.fileno(), SIOCGIFHWADDR, ifreq)
        except (OSError, ValueError, AttributeError, TypeError) as e:
            logger.debug(f'Port {self.port_id}: interface call of {self._port_param[0]} not read: {e}')
            return ''
        return ax25_hw_call(answer[18:25])           # ifr_hwaddr.sa_data after name (16) and sa_family (2)

    def _check_interface_call(self):
        """ G5 (K12): the kernel AX.25 stack keeps running beside PoPT. If the interface has the call of a PoPT
            station, the kernel answers frames to it too (SABM taken or DM): two answers on the air. """
        call = self._interface_call()
        if not call or getattr(self, '_if_call_warned', '') == call:
            return
        try:
            own = {_base(c) for c in POPT_CFG.get_stat_CFG_keys()}
        except Exception as e:
            logger.debug(f'Port {self.port_id}: station calls not read: {e}')
            return
        if _base(call) in own:
            self._if_call_warned = call
            logger.warning(f'Port {self.port_id}: interface {self._port_param[0]} has the call {call}, the call of '
                           f'a PoPT station (compared without SSID). The kernel AX.25 stack answers frames to its '
                           f'call as well: with the same SSID two answers on the air, with another SSID one '
                           f'station on the air under two programs. Give the interface another call in '
                           f'axports/kissattach.')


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
            recv_buff, addr = device.recvfrom(KERNEL_RX_MAX)
        except socket.timeout:
            return None
        except (OSError, ValueError) as e:      # ValueError: poll()/select() on a closed socket
            raise AX25DeviceERROR(e, self)

        if recv_buff:
            outgoing = len(addr) > 2 and addr[2] == PACKET_OUTGOING     # another program sent it (G5)
            mode = outgoing_mode(self._port_cfg) if outgoing else 'rx'
            if mode == 'ignore':
                return None
            de_kiss_fr = self.tnc_protocol.de_kiss_ax25kernel(recv_buff)
            if de_kiss_fr is not None:
                ret = RxBuf()
                ret.raw_data = bytes(de_kiss_fr)
                ret.kiss_frame = bytes(recv_buff)
                ret.monitor_only = mode == 'monitor'
                return ret
            if self.tnc_protocol.unknown_kiss_frame(recv_buff):
                return None
            return None
        else:
            return None

    def _process_rx_buf(self, buf):
        if not getattr(buf, 'monitor_only', False):
            super()._process_rx_buf(buf)
            return
        # G5: sent by another program on this interface: shown in the monitor (as sent), no reception
        frame = AX25Frame()
        try:
            frame.decode_ax25frame(buf.raw_data)
        except AX25DecodingERROR as ex:
            logger.debug(f'Port {self.port_id}: foreign outgoing frame not decoded: {ex}')
            return
        self._update_monitor(ax25frame=frame, tx=True)

    def _tx_device(self, frame, tnc_channel=0):
        device = self.device
        if device is None:
            raise AX25DeviceERROR('no kernel socket', self)
        try:
            device.sendall(self.tnc_protocol.kiss_ax25kernel(frame.data_bytes))
        except (OSError, socket.timeout) as e:
            # X3b: no inline init() any more; the port thread restarts the device
            raise AX25DeviceERROR(e, self)
