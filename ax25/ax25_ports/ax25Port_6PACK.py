"""
6PACK serial port (PLAN_PROTOKOLL P10, DEV-AX25 X9): TNC2 and compatibles with 6PACK firmware on a serial line.
Unlike KISS the TNC reports DCD and the end of every transmission; the channel access (p-persistence) is done
here with the DCD of the TNC. Codec and link state: ax25/ax25_l2/ax25_6pack.py.

Parameters: the KISS ones of the port (parm_kiss_TXD, _Pers, _Slot, _F_Duplex, parm_kiss_channel),
parm_PortParm = (serial device, baud). Line 8N1, the baud rate at least twice the radio bit rate (spec).
Not here yet: a ring of several TNCs as one PoPT port per channel (multi channel slaves).
"""
import logging
import threading
from collections import deque

from ax25.ax25_ports.serial_opt import serial, SerialException, require_serial, tnc_write_timeout  # F5

from ax25.ax25Error import AX25DeviceFAIL, AX25DeviceERROR, log_device_fail, log_close_error
from ax25.ax25_l2.ax25_6pack import SixPackLink, led_cmd
from .ax25Port import AX25Port, RX_POLL_S
from .ax25Port_Classes import RxBuf
from cfg.logger_config import logger
from cfg.log_helpers import log_throttled

SIXPACK_READ_TIMEOUT = RX_POLL_S    # short: the channel access runs in the read loop (slot time 10 ms units);
                                    # R29: the common driver read limit (was 0.05 s)


class SixPackSerial(AX25Port):
    DAMA_TX_FEEDBACK = True     # the TX counter gives the real end of our transmission (DAMA master, P11)

    def __init__(self, port_id: int, popt_handler):
        super().__init__(port_id, popt_handler)
        self._init_sixpack()
        try:
            self.init()
        except AX25DeviceFAIL:
            log_device_fail(self)

    def _init_sixpack(self):
        cfg = self._port_cfg
        self.sixpack = SixPackLink(txd=cfg.get('parm_kiss_TXD', 30), persist=cfg.get('parm_kiss_Pers', 80),
                                   slot=cfg.get('parm_kiss_Slot', 40),
                                   full_duplex=bool(cfg.get('parm_kiss_F_Duplex', 0)),
                                   on_tx_done=self._sixpack_tx_done)
        self._sixpack_rx = deque()
        self._sixpack_lock = threading.RLock()

    # ------------------------------------------------------------------ device
    def _open_serial(self):
        return serial.Serial(self._port_param[0], self._port_param[1], timeout=SIXPACK_READ_TIMEOUT,
                             write_timeout=tnc_write_timeout(self._port_param[1]),
                             bytesize=serial.EIGHTBITS, parity=serial.PARITY_NONE, stopbits=serial.STOPBITS_ONE)

    def init(self):
        if not self._loop_is_running:
            return
        logger.info(self._logTag + "6PACK serial INIT")
        require_serial(self._logTag)
        try:
            self.device = self._open_serial()
            self.device_is_running = True
            with self._sixpack_lock:
                self._sixpack_rx.clear()
                # written directly: a failing device must not loop through _write -> _reinit -> init
                self.device.write(self.sixpack.start())
        except Exception as e:
            logger.error(self._logTag + f'6PACK serial device open failed: {e}')
            self.close_device()
            raise AX25DeviceFAIL

    def set_kiss_parm(self):
        cfg = self._port_cfg
        with self._sixpack_lock:
            self.sixpack.set_params(txd=cfg.get('parm_kiss_TXD', 30), persist=cfg.get('parm_kiss_Pers', 80),
                                    slot=cfg.get('parm_kiss_Slot', 40),
                                    full_duplex=bool(cfg.get('parm_kiss_F_Duplex', 0)))

    def _reinit(self):
        self._close_dev(keep_loop=True)
        try:
            self.init()
        except Exception as e:
            logger.error(f"Port {self.port_id}: 6PACK device reinit failed: {e}")
            raise AX25DeviceFAIL

    def close_device(self):
        self._close_dev()

    def _close_dev(self, keep_loop=False):
        if not keep_loop:
            self._loop_is_running = False
        if self.device is None:
            self.device_is_running = False
            return
        try:
            self.device.write(led_cmd(0))           # LEDs off
            if hasattr(self.device, 'close'):
                self.device.close()
        except Exception as e:
            log_close_error(self.port_id, e)
        self.device = None
        self.device_is_running = False

    def _write(self, data: bytes):
        if not data or self.device is None:
            return
        try:
            self.device.write(data)
        except Exception as e:
            log_throttled(logger, logging.WARNING, ('6pack_tx', self.port_id),
                          f'Port {self.port_id}: writing to the 6PACK device failed, reinit: {e}')
            try:
                self._reinit()
            except Exception as ex:
                self.close_device()
                raise AX25DeviceERROR(ex, self)

    # ------------------------------------------------------------------ RX
    def _rx(self):
        if self._sixpack_rx:
            return self._sixpack_rx.popleft()
        if not (self._loop_is_running and self.device_is_running and self.device is not None):
            return None
        with self._sixpack_lock:
            self._write(self.sixpack.poll())
        try:
            try:
                to_read = max(1, int(self.device.in_waiting))
            except Exception:
                to_read = 1
            data = self.device.read(to_read)
        except SerialException:
            return None
        except Exception as e:
            logger.warning(f'Port {self.port_id}: 6PACK device error {e}')
            try:
                self._reinit()
                return None
            except Exception as ex:
                self.close_device()
                raise AX25DeviceERROR(ex, self)
        if not data:
            return None
        with self._sixpack_lock:
            for ch, payload in self.sixpack.rx_bytes(data):
                buf = RxBuf()
                buf.raw_data = payload
                buf.tnc_channel = int(ch)
                self._sixpack_rx.append(buf)
            # the DCD may have dropped right now: channel access at once, not after the next read
            self._write(self.sixpack.poll())
        return self._sixpack_rx.popleft() if self._sixpack_rx else None

    # ------------------------------------------------------------------ TX
    def _tx_device(self, frame, tnc_channel=0):
        if self.device is None:
            try:
                self._reinit()
            except Exception as e:
                logger.error(f'Port {self.port_id}: 6PACK device reinit failed: {e}')
                self.close_device()
                raise AX25DeviceERROR
        if self.device is None:
            self.close_device()
            raise AX25DeviceERROR
        with self._sixpack_lock:
            dropped = self.sixpack.queue_tx(frame.data_bytes, tnc_channel)
            self._write(self.sixpack.poll())
        if dropped:
            log_throttled(logger, logging.WARNING, ('6pack_tx_full', self.port_id),
                          f'Port {self.port_id}: 6PACK channel {tnc_channel} blocked (DCD), TX queue full: '
                          f'oldest frame dropped ({self.sixpack.stats["tx_dropped"]} so far)')

    # ------------------------------------------------------------------ state (DAMA, GUI)
    def _sixpack_tx_done(self, channel, _t=None):
        """ TX counter of the TNC (port thread, from _rx): nothing of ours left on our channel = the real end of
            our transmission for the DAMA master (no-op when the master is off) """
        if int(channel) != int(getattr(self, 'tnc_channel', 0) or 0):
            return
        state = self.sixpack.snapshot(channel)
        if state['tx_pending'] or state['queued']:
            return
        self._dama_m_tx_done()

    def channel_busy(self, tnc_channel=None) -> bool:
        """ DCD of the TNC or our own transmission on air (real, not estimated like on KISS) """
        return self.sixpack.busy(self.tnc_channel if tnc_channel is None else tnc_channel)

    def sixpack_snapshot(self) -> dict:
        with self._sixpack_lock:
            return self.sixpack.snapshot(self.tnc_channel)
