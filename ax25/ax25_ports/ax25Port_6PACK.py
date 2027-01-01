"""
6PACK serial port (PLAN_PROTOKOLL P10, DEV-AX25 X9): TNC2 and compatibles with 6PACK firmware on a serial line.
Unlike KISS the TNC reports DCD and the end of every transmission; the channel access (p-persistence) is done
here with the DCD of the TNC. Codec and link state: ax25/ax25_l2/ax25_6pack.py.

Parameters: the KISS ones of the port (parm_kiss_TXD, _Pers, _Slot, _F_Duplex, parm_kiss_channel),
parm_PortParm = (serial device, baud). Line 8N1, the baud rate at least twice the radio bit rate (spec).
Not here yet: a ring of several TNCs as one PoPT port per channel (multi channel slaves).
Device restart (X3b, DeviceReopenMixin, U7-1): a lost line (pulled USB adapter, read/write error) raises
AX25DeviceERROR, the port thread reopens the device with backoff (parm_dev_reconnect) and sets the ring up again.
"""
import logging
import threading
import time
from collections import deque

from ax25.ax25_ports.serial_opt import (serial, require_serial, tnc_write_timeout, serial_write_timeout,  # noqa: F401
                                        serial_format_kwargs)  # F5

from ax25.ax25Error import AX25DeviceFAIL, AX25DeviceERROR, log_device_fail, log_close_error
from ax25.ax25_l2.ax25_6pack import SixPackLink, TX_STUCK_S, led_cmd
from .ax25Port import AX25Port, RX_POLL_S
from . import carrier_guard as cg
from .carrier_port import CarrierPortMixin, SRC_6PACK
from .device_reopen import DeviceReopenMixin
from .ax25Port_Classes import RxBuf
from cfg.logger_config import logger
from cfg.log_helpers import log_throttled

SIXPACK_READ_TIMEOUT = RX_POLL_S    # short: the channel access runs in the read loop (slot time 10 ms units);
                                    # R29: the common driver read limit (was 0.05 s)


class SixPackSerial(CarrierPortMixin, DeviceReopenMixin, AX25Port):
    DAMA_TX_FEEDBACK = True     # the TX counter gives the real end of our transmission (DAMA master, P11)

    def __init__(self, port_id: int, popt_handler):
        super().__init__(port_id, popt_handler)
        self._init_sixpack()
        try:
            self.init()
        except AX25DeviceFAIL:
            if not self._start_failed():        # U2c: no ERROR when the port goes on trying
                log_device_fail(self)

    def _init_sixpack(self):
        cfg = self._port_cfg
        self.sixpack = SixPackLink(txd=cfg.get('parm_kiss_TXD', 30), persist=cfg.get('parm_kiss_Pers', 80),
                                   slot=cfg.get('parm_kiss_Slot', 40),
                                   full_duplex=bool(cfg.get('parm_kiss_F_Duplex', 0)),
                                   on_tx_done=self._sixpack_tx_done, tx_stuck_s=self._sixpack_stuck_s())
        self._sixpack_rx = deque()
        self._sixpack_lock = threading.RLock()
        self._cg_silent_until = None        # R83 N3 stage 2: nothing is written to the TNC before this (monotonic)
        self._cg_stuck_n = 0
        self._cg_done_n = 0
        self._cg_resync = False

    def _sixpack_stuck_s(self) -> float:
        """ R83 N3: TX_STUCK_S follows parm_carrier_max_s; 0 (protection off) keeps TX_STUCK_S as bookkeeping """
        return float(cg.carrier_max_s(self._port_cfg) or TX_STUCK_S)

    # ------------------------------------------------------------------ device
    def _open_serial(self):
        line = dict(bytesize=serial.EIGHTBITS, parity=serial.PARITY_NONE, stopbits=serial.STOPBITS_ONE)
        line.update(serial_format_kwargs(self._port_cfg))       # B25: only values other than 8 N 1
        return serial.Serial(self._port_param[0], self._port_param[1], timeout=SIXPACK_READ_TIMEOUT,
                             write_timeout=serial_write_timeout(self._port_cfg, self._port_param[1]), **line)

    def init(self):
        if not self._loop_is_running:
            return
        self._init_log(self._logTag + "6PACK serial INIT")
        require_serial(self._logTag)
        try:
            self.device = self._open_serial()
            self.device_is_running = True
            with self._sixpack_lock:
                self._sixpack_rx.clear()
                self.device.write(self.sixpack.start())     # LEDs, ring setup: also after a restart
            self._cg_silent_until = None
            self._cg_start()                                # R83 N3 carrier protection (factory 60 s)
        except Exception as e:
            self._init_failed(self._logTag + f'6PACK serial device {self._port_param[0]} open failed: {e}')
            self._close_handle(final=False)
            raise AX25DeviceFAIL

    def set_kiss_parm(self):
        cfg = self._port_cfg
        with self._sixpack_lock:
            self.sixpack.set_params(txd=cfg.get('parm_kiss_TXD', 30), persist=cfg.get('parm_kiss_Pers', 80),
                                    slot=cfg.get('parm_kiss_Slot', 40),
                                    full_duplex=bool(cfg.get('parm_kiss_F_Duplex', 0)))
            self.sixpack.tx_stuck_s = self._sixpack_stuck_s()

    def _reset_rx(self):
        with self._sixpack_lock:
            self._sixpack_rx.clear()

    def _close_handle(self, final=True):
        """ X3b: the handle only (never the loop flag); final: LEDs off first. After a device loss
            (final=False) nothing is written to the dead line """
        device, self.device = self.device, None
        self.device_is_running = False
        if device is None:
            return
        if final:
            try:
                device.write(led_cmd(0))            # LEDs off
            except Exception as e:
                log_close_error(self.port_id, e)
        try:
            if hasattr(device, 'close'):
                device.close()
        except Exception as e:
            log_close_error(self.port_id, e)

    def _write(self, data: bytes):
        """ a write error is a device loss (X3b): no inline reinit, the port thread restarts the device """
        if not data:
            return
        device = self.device
        if device is None:
            raise AX25DeviceERROR('no serial device', self)
        try:
            device.write(data)
        except Exception as e:
            log_throttled(logger, logging.WARNING, ('6pack_tx', self.port_id),
                          f'Port {self.port_id}: writing to the 6PACK device failed: {e}')
            raise AX25DeviceERROR(e, self)

    # ------------------------------------------------------------------ RX
    def _rx(self):
        if self._sixpack_rx:
            return self._sixpack_rx.popleft()
        if not (self._loop_is_running and self.device_is_running):
            return None
        device = self.device
        if device is None:
            raise AX25DeviceERROR('no serial device', self)
        self._cg_round()
        with self._sixpack_lock:
            if not self._cg_silent():
                self._write(self.sixpack.poll())
        try:
            try:
                to_read = max(1, int(device.in_waiting))
            except Exception:
                to_read = 1
            data = device.read(to_read)
        except Exception as e:
            # like KISS serial (M3): SerialException (pulled USB adapter, PTY hang-up) is a device loss, not
            # "no data" - before, the port read the dead line forever
            raise AX25DeviceERROR(e, self)
        if not data:
            return None
        with self._sixpack_lock:
            for ch, payload in self.sixpack.rx_bytes(data):
                buf = RxBuf()
                buf.raw_data = payload
                buf.tnc_channel = int(ch)
                self._sixpack_rx.append(buf)
            # the DCD may have dropped right now: channel access at once, not after the next read
            if not self._cg_silent():
                self._write(self.sixpack.poll())
        return self._sixpack_rx.popleft() if self._sixpack_rx else None

    # ------------------------------------------------------------------ TX
    def _tx_device(self, frame, tnc_channel=0):
        if self.device is None:
            raise AX25DeviceERROR('no serial device', self)
        if self._cg_hold(frame):                # R83 N3: trip, pause or locked - dropped, T1 repeats it
            return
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

    # ------------------------------------------------------------------ carrier protection (R83 N3)
    def _cg_source(self) -> str:
        return SRC_6PACK            # the TX counter of the link: always there

    def _cg_silent(self) -> bool:
        until = self._cg_silent_until
        return until is not None and time.monotonic() < until

    def _cg_poll_source(self, guard):
        """ the trip comes from the link's own TX_STUCK_S (= parm_carrier_max_s): no TX counter back for so long.
            Its reset of tx_pending is bookkeeping, no PTT off: the carrier counts as ended only when the TNC
            reports a finished packet (TX counter + 1) or answers the resync after stage 2 """
        ch = int(getattr(self, 'tnc_channel', 0) or 0)
        with self._sixpack_lock:
            if self._cg_silent_until is not None and not self._cg_silent():
                self._cg_silent_until = None
                self._write(self.sixpack.start())      # stage 2: resync after the silence, the port stays open
                self._cg_resync = True
                logger.warning(f"Port {self.port_id}: carrier protection: 6PACK resync after the silence")
            snap = self.sixpack.snapshot(ch)
            stuck = int(self.sixpack.stats.get('tx_stuck', 0))
        if stuck > self._cg_stuck_n:
            self._cg_stuck_n = stuck
            if guard.stuck(self.sixpack.tx_stuck_s):
                self._cg_done_n = snap['tx_done']
                self._cg_resync = False
            return
        if guard.state()['state'] == cg.ST_CHECK and (snap['tx_done'] > self._cg_done_n
                                                      or (self._cg_resync and snap['synced'])):
            guard.ptt(False)

    def _cg_drop_waiting(self):
        """ stage 1: the frames still in the link's queue of our channel are dropped (count in the log) """
        ch = int(getattr(self, 'tnc_channel', 0) or 0)
        with self._sixpack_lock:
            queue = self.sixpack.ch[ch].queue
            dropped = len(queue)
            queue.clear()
        if self._cg is not None:
            self._cg.dropped += dropped

    def _cg_device_release(self):
        """ stage 2: PoPT says nothing on the line for half the check time (no LED watchdog either) - the TNC ends
            the transmission by itself (spec) -, then a resync (_cg_poll_source); the port stays open.
            Not tried on hardware (R83) """
        self._cg_silent_until = time.monotonic() + cg.CHECK_S / 2
        logger.warning(f"Port {self.port_id}: carrier protection stage 2: 6PACK silent for {cg.CHECK_S / 2:g} s, "
                       f"then resync")
