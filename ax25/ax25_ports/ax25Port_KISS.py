import errno
import socket
import threading
import time
from collections import deque

from ax25.ax25_ports.serial_opt import (serial, require_serial, tnc_write_timeout, serial_write_timeout,  # noqa: F401
                                        serial_format_kwargs)    # pyserial optional (F5)

from ax25.ax25Error import AX25DeviceFAIL, AX25DeviceERROR, log_device_fail, log_close_error, fmt_addr
from ax25.ax25_l2.ax25Kiss import Kiss, KissDeframer
from .ax25Port import AX25Port, RX_POLL_S, wait_readable
from .ax25Port_Classes import RxBuf
from .device_reopen import DeviceReopenMixin
from .port_limits import (TCP_IO_TIMEOUT_S, tcp_connect_timeout, tcp_send_timeout, kiss_banner_wait_s,
                          kiss_close_wait_s)
from .port_notice import port_sysmsg
from .tnc_probe import TncProbe, serial_io, SILENT
from .carrier_port import CarrierPortMixin
from .tx_confirm_port import TxConfirmPortMixin
from cfg.logger_config import logger
from fnc.os_fnc import is_linux, is_macos



_log_close_error = log_close_error      # kept name (tests, local use)


KISS_SER_INIT_TIMEOUT = 0.4    # R29 review DEV-TNC: read timeout while the TNC answers (banner, KISS start);
                               # each readall() waits it once at the end. Afterwards reads use RX_POLL_S


# R41-1 (DIREWOLF>TNC-11): these settings go to the running TNC without a port restart; the display keys are
# taken over by the port manager (core.port_manager.PORT_DISPLAY_KEYS, same names)
KISS_LIVE_KEYS = frozenset(('parm_kiss_TXD', 'parm_kiss_Pers', 'parm_kiss_Slot', 'parm_kiss_Tail',
                            'parm_kiss_F_Duplex'))
# the frame attributes of Kiss that hold these values (built by Kiss.__init__ from the port config)
_KISS_PARAM_FRAMES = ('_txd_frame', '_pers_frame', '_slot_frame', '_tail_frame', '_duplex_frame')


class _KissLiveParams:
    """ R41-1: changed TXD / persistence / slot time / TX tail / full duplex reach the running TNC at once.
        reconfigure() runs in the Tk thread (PortManager.apply_port_cfg contract): it only builds the new
        parameter frames and swaps them in; the port thread sends them with its next _rx() round over the
        open link. Running AX.25 links stay. A device restart sends the new frames anyway (set_kiss_parm). """
    RECONFIGURE_EXTRA_LIVE = KISS_LIVE_KEYS
    _kiss_params_due = False

    def reconfigure(self, new_cfg: dict) -> str:
        """ PRIO 157: the general part (AX25Port.reconfigure, port_reconfig) plus the TNC parameters. The KISS keys
        are live only on a KISS master port; on a Multi-CH slave or another protocol they restart as before """
        new_cfg = dict(new_cfg or {})
        old_cfg = self._port_cfg or {}
        kiss_changed = {key for key in KISS_LIVE_KEYS if old_cfg.get(key) != new_cfg.get(key)}
        protocol = self.tnc_protocol
        if kiss_changed and (self.is_multi_ch_slave() or getattr(protocol, 'protocol_name', '') != 'KISS'):
            self.last_reconfig = {key: 'restart' for key in kiss_changed}
            return 'reopen'             # the device belongs to the master / no KISS: restart as before
        fresh = Kiss(new_cfg) if kiss_changed else None     # clamps and escapes like at the start (G3), no I/O
        res = super().reconfigure(new_cfg)
        if res != 'live':
            return res
        if fresh is not None:
            for name in _KISS_PARAM_FRAMES:
                setattr(protocol, name, getattr(fresh, name))
            self._kiss_params_due = True
            logger.info(f"Port {self.port_id}: KISS parameters taken over live ({sorted(kiss_changed)})")
        return 'live'

    def _send_due_params(self):
        """ port thread: the parameter frames after a live change (nothing while the device is away; the
            restart sends them with set_kiss_parm) """
        if not self._kiss_params_due or self.device is None or not self.device_is_running:
            return
        self._kiss_params_due = False
        protocol = self.tnc_protocol
        if not protocol.is_enabled:
            return
        data = protocol.set_all_parameter()     # b'' when parm_set_kiss_param is off
        if not data:
            return
        try:
            self._write_params(data)
        except Exception as e:
            raise AX25DeviceERROR(e, self)      # a device loss: the restart sends the values again
        logger.debug(f"Port {self.port_id}: KISS parameters sent to the running TNC")


class _KissStreamRx:
    """ Stream framing for the KISS ports (K1): a read can hold several frames or a part of one.
        Complete frames wait in a queue, _rx() hands out one per call (port loop: one frame per round). """
    def _init_kiss_rx(self):
        self._kiss_deframer = KissDeframer()
        self._kiss_rx_queue = deque()

    def _reset_kiss_rx(self):
        self._kiss_deframer.reset()
        self._kiss_rx_queue.clear()

    def _kiss_feed(self, data: bytes):
        self._kiss_rx_queue.extend(self._kiss_deframer.feed(data))
        text = self._kiss_deframer.pop_text()
        if text:
            before = getattr(self.tnc_protocol, 'no_kiss_frames', 0)
            self.tnc_protocol.unknown_kiss_frame(text)
            if getattr(self.tnc_protocol, 'no_kiss_frames', 0) != before:
                # L14 (gap audit r42 part 2): the port runs, but no frame will come - the sysop sees it
                port_sysmsg(self, 't2e_sysmsg_kiss_no_frame', self.port_id)

    def _kiss_next_rx(self):
        while self._kiss_rx_queue:
            kiss_frame = self._kiss_rx_queue.popleft()
            de_kiss_fr, tnc_channel = self.tnc_protocol.decode_tnc_multi_ch(kiss_frame)
            if de_kiss_fr is not None:
                ret = RxBuf()
                ret.raw_data    = bytes(de_kiss_fr)
                ret.kiss_frame  = bytes(kiss_frame)
                ret.tnc_channel = int(tnc_channel)
                return ret
            self.tnc_protocol.unknown_kiss_frame(kiss_frame)
        return None


# errno of a DTR/RTS ioctl on a device without modem lines (pty: ENOTTY on Linux and macOS, R82 Mac)
MODEM_LINES_MISSING = frozenset(e for e in (errno.ENOTTY, errno.EINVAL, getattr(errno, 'ENOTSUP', None)) if e)


def _flush_quiet(device):
    try:
        device.flush()
    except Exception as e:
        logger.debug(f"serial flush: {e!r}")


def flush_bounded(device, wait_s: float, log_tag: str = '') -> bool:
    """ flush() of a serial device that never hangs the caller. On macOS a pty nobody reads (and a TNC that
        holds CTS) keeps tcdrain blocked for ever, so close_device() hung (R82 Mac). After wait_s (the port's
        close wait or the line time of the rest, KISSSerial._close_flush_wait) the rest of the output is discarded
        (tcflush, never blocks), which also ends the waiting flush. False: rest discarded """
    if not hasattr(device, 'flush'):
        return True
    th = threading.Thread(target=_flush_quiet, args=(device,), name='serial-flush', daemon=True)
    th.start()
    th.join(wait_s)
    if not th.is_alive():
        return True
    logger.warning(log_tag + f"serial output not sent within {wait_s:.1f} s (nobody reads the line?): "
                             f"rest discarded before close")
    try:
        device.reset_output_buffer()
    except Exception as e:
        logger.debug(log_tag + f"serial reset_output_buffer: {e!r}")
    th.join(wait_s)
    return False


class KISSSerial(CarrierPortMixin, TxConfirmPortMixin, DeviceReopenMixin, _KissLiveParams, _KissStreamRx, AX25Port):
    tnc_info = None                 # PRIO 45a: tnc_probe.ProbeResult of the last open (parm_tnc_probe), memory only

    def __init__(self, port_id: int, popt_handler):
        super().__init__(port_id, popt_handler)
        self.tnc_protocol = Kiss(self._port_cfg)
        self._init_kiss_rx()
        if self.is_multi_ch_slave():
            self.init_multi_ch_slave()

        try:
            self.init()
        except AX25DeviceFAIL:
            if not self._start_failed():        # U2c: no ERROR when the port goes on trying
                log_device_fail(self)

    def init(self):
        if self._loop_is_running:
            self._init_log(self._logTag + "KISS Serial INIT")
            require_serial(self._logTag)
            try:

                self.device = serial.Serial(self._port_param[0],
                                            self._port_param[1],
                                            timeout=KISS_SER_INIT_TIMEOUT,
                                            write_timeout=serial_write_timeout(self._port_cfg,
                                                                               self._port_param[1]),
                                            **serial_format_kwargs(self._port_cfg))     # B25
                self._apply_serial_lines()
                self.device_is_running = True
            except Exception as e:
                self._init_failed(self._logTag + f'KISS serial device {self._port_param} open failed: {e}')
                self._close_handle(final=False)
                raise AX25DeviceFAIL
            else:
                time.sleep(kiss_banner_wait_s(self._port_cfg))     # B25: factory 1 s, as before
                try:
                    tnc_banner = self.device.readall().decode('UTF-8', 'ignore')
                except Exception as e:
                    # R30: device lost while the TNC banner is read: a clean open failure (restart), no crash
                    self._init_step_failed('reading the TNC banner', e)
                logger.info(self._logTag + f"TNC-Banner: {tnc_banner}")
                if self._port_cfg.get('parm_tnc_probe', False):
                    self._tnc_probe(tnc_banner)
                kiss_start_cmd = self.tnc_protocol.device_start()
                if self.tnc_protocol.is_enabled:
                    try:
                        if kiss_start_cmd:
                            self.device.write(self.tnc_protocol.device_start())
                            logger.info(self._logTag +  f"TNC-MSG: {self.device.readall().decode('UTF-8', 'ignore')}")
                        if self.tnc_protocol.set_param:
                            self.set_kiss_parm()
                    except Exception as e:
                        self._init_step_failed('setting KISS mode', e)
                # R29: the TNC is in KISS mode, its answers are read: from now on a read blocks at most
                # RX_POLL_S (the port loop sends right after the RX wait). Before the TNC answer a short
                # timeout would let the KISS parameters follow the start command after 20 ms (review DEV-TNC)
                try:
                    self.device.timeout = RX_POLL_S     # pyserial reconfigures the open port: can fail too
                except Exception as e:
                    self._init_step_failed('setting the read timeout', e)
                self._txc_start()                       # R41 TX confirmation (off unless configured)
                self._cg_start()                        # R83 N3 carrier protection (factory 60 s)

    def _tnc_probe(self, banner: str):
        """ PRIO 45a (off by default): which TNC, which mode (tnc_probe.py: never makes the TNC send a frame).
            Result in self.tnc_info (memory only) and one INFO line. """
        probe = TncProbe(*serial_io(self.device))
        try:
            if self._port_cfg.get('parm_tnc_probe_kiss_exit', False):
                result = probe.run_kiss_exit(banner)
            else:
                result = probe.run(banner)
        except Exception as e:
            self._init_step_failed('TNC probe', e)
            return
        if self._port_cfg.get('parm_tnc_auto_kiss', False):
            try:
                result.auto_kiss = probe.auto_kiss(result, bool(self._port_cfg.get('parm_tnc_store_ok', False)))
            except Exception as e:
                self._init_step_failed('TNC auto KISS', e)
                return
        self.tnc_info = result
        logger.info(self._logTag + f"TNC probe: {result.text()}")
        if result.auto_kiss == 'consent':
            logger.warning(self._logTag + "TNC probe: TAPR-like TNC in command mode; KISS ON is stored by the TNC "
                                          "and needs the consent in the port settings: not sent")
            port_sysmsg(self, 't2e_sysmsg_tnc_consent', self.port_id)          # L14
        elif result.auto_kiss == 'failed':
            logger.warning(self._logTag + "TNC probe: auto KISS sent, but the TNC did not go into KISS")
            port_sysmsg(self, 't2e_sysmsg_tnc_no_kiss', self.port_id)          # L14
        if result.back_in_kiss is False:
            logger.warning(self._logTag + "TNC probe: the TNC did not go back into KISS after the version read; "
                                          "the KISS start commands of the port follow")
        if (result.mode != SILENT and result.auto_kiss != 'kiss'
                and not (self.tnc_protocol.is_enabled and self.tnc_protocol.device_start())):
            logger.warning(self._logTag + "TNC probe: the TNC is in command mode and the port sends no KISS start "
                                          "command: no frames will arrive")
            if result.auto_kiss not in ('consent', 'failed'):      # L14: those have their own line
                port_sysmsg(self, 't2e_sysmsg_tnc_cmd_mode', self.port_id)

    def _init_step_failed(self, step: str, e: Exception):
        """ R30: a failed step after the open (device lost meanwhile): one line, handle closed, AX25DeviceFAIL
            (constructor: port not started; device restart: next attempt after the backoff) """
        self._init_failed(self._logTag + f"KISS serial device {self._port_param}: {step} failed: {e}")
        self._close_handle(final=False)
        raise AX25DeviceFAIL

    def _serial_lines_wanted(self) -> bool:
        """ F3: the stored DTR/RTS/XON-XOFF values go to the line on macOS (as before) and on every other
            system only with parm_serial_apply_lines (off by default: pyserial defaults, as before) """
        return is_macos() or bool(self._port_cfg.get('parm_serial_apply_lines', False))

    def _apply_serial_lines(self):
        """ after each open (also after a device restart, X3b): set the stored line values """
        if not self._serial_lines_wanted():
            return
        dtr = bool(self._port_cfg.get('parm_serial_dtr', True))
        rts = bool(self._port_cfg.get('parm_serial_rts', True))
        xonxoff = bool(self._port_cfg.get('parm_serial_xonxoff', False))
        missing = []
        for name, value in (('dtr', dtr), ('rts', rts)):
            try:
                setattr(self.device, name, value)
            except OSError as e:
                # R82 Mac: a pty (Dire Wolf's virtual KISS TNC, socat) has no modem lines and answers ENOTTY /
                # EINVAL. On macOS the lines are always set, so the whole open failed there. A line the
                # device does not have is skipped; any other error (device gone) still fails the open.
                if e.errno not in MODEM_LINES_MISSING:
                    raise
                missing.append(name.upper())
        self.device.xonxoff = xonxoff
        logger.info(self._logTag + f"Serial lines: DTR {int(dtr)}, RTS {int(rts)}, XON/XOFF {int(xonxoff)}")
        if missing:
            logger.warning(self._logTag + f"Serial lines: the device has no {'/'.join(missing)} line "
                                          f"(pty or virtual port?): not set, port opened without")

    def _reset_rx(self):
        self._reset_kiss_rx()

    def _close_handle(self, final=True):
        """ X3b: the handle only (never the loop flag); final: KISS end command to the TNC first.
            After a device loss (final=False) nothing is written to the dead line """
        device, self.device = self.device, None
        if device is None:
            self.device_is_running = False
            return
        try:
            # Deactivate KISS Mode on TNC
            if final and self.tnc_protocol.is_enabled:
                half = kiss_close_wait_s(self._port_cfg) / 2      # B25: factory 2 s = 1 s + 1 s, as before
                if self.tnc_protocol.device_end():
                    device.write(self.tnc_protocol.device_end())
                    time.sleep(half)
                time.sleep(half)
            if is_linux():
                if final and hasattr(device, 'readall'):
                    rest = bytes(device.readall() or b'')
                    # log review R28 H2: length on INFO, the raw bytes (shortened) only on DEBUG
                    logger.info(self._logTag + f"TNC rest after KISS end: {len(rest)} bytes")
                    logger.debug(self._logTag + f"TNC rest: {rest[:80].hex()}")
            else:
                flush_bounded(device, self._close_flush_wait(device), self._logTag)
        except Exception as e:
            _log_close_error(self.port_id, e)
        try:
            if hasattr(device, 'close'):
                device.close()
        except Exception as e:
            _log_close_error(self.port_id, e)
        self.device_is_running = False

    def _close_flush_wait(self, device) -> float:
        """ seconds the flush before close may take (review KOORDINATION, R82): at least the close wait of the port
            (parm_kiss_close_wait, B25), longer when the bytes still queued need more line time (twice their
            time at the baud rate, at most the serial write timeout). Rest unknown: the write timeout """
        low = kiss_close_wait_s(self._port_cfg)
        baud = self._port_param[1]
        most = serial_write_timeout(self._port_cfg, baud)
        try:
            rest = max(0, int(device.out_waiting))
            baud = int(baud)
        except Exception:
            return max(low, most)
        if baud <= 0:
            return max(low, most)
        return max(low, min(2.0 * rest * 10 / baud, most))

    def set_kiss_access(self, pers: int, slot: int) -> bool:
        """ DAMA slave (PLAN_PROTOKOLL P7d): persistence/slot time only; never ends the port (WARNING) """
        if self.tnc_protocol.protocol_name != 'KISS' or not self.tnc_protocol.is_enabled or self.device is None:
            return False
        data = self.tnc_protocol.access_frames(pers, slot)
        if not data:
            return False
        try:
            self.device.write(data)
        except Exception as e:
            logger.warning(f"Port {self.port_id}: setting KISS persistence/slot failed: {e}")
            return False
        return True

    def _write_params(self, data: bytes):
        self.device.write(data)

    def set_kiss_parm(self):
        if self.tnc_protocol.protocol_name != 'KISS':
            return
        self._kiss_params_due = False       # the (new) values go out here
        if self.tnc_protocol.is_enabled and self.device is not None:
            try:
                self.device.write(self.tnc_protocol.set_all_parameter())
            except Exception as e:
                logger.error(f"Port {self.port_id}: setting KISS parameters failed: {e}")
                raise AX25DeviceFAIL

    def _rx(self):
        if self._kiss_rx_queue:
            return self._kiss_next_rx()
        if not (self._loop_is_running and self.device_is_running):
            return None
        device = self.device
        if device is None:
            raise AX25DeviceERROR('no serial device', self)
        self._send_due_params()
        self._txc_deliver()
        self._cg_round()
        try:
            # K6: read what is waiting (at least one byte, blocking up to RX_POLL_S)
            try:
                to_read = max(1, int(device.in_waiting))
            except Exception:
                to_read = 1
            data = device.read(to_read)
        except Exception as e:
            # M3: SerialException (pulled USB adapter, PTY hang-up) is a device loss, not "no data"
            raise AX25DeviceERROR(e, self)
        if not data:
            return None
        self._kiss_feed(data)
        return self._kiss_next_rx()

    def _tx_device(self, frame, tnc_channel=0):
        if self.device is None:
            raise AX25DeviceERROR('no serial device', self)
        if self._cg_hold(frame):                # R83 N3: trip, pause or locked - dropped, T1 repeats it
            return
        self._txc_note(frame, tnc_channel)
        try:
            self.device.write(self.tnc_protocol.encode_tnc(frame.data_bytes, tnc_channel))
        except Exception as e:
            # X3b: no inline reinit any more (M4: it never reopened); the port thread restarts the device
            raise AX25DeviceERROR(e, self)


class KissTCP(CarrierPortMixin, TxConfirmPortMixin, DeviceReopenMixin, _KissLiveParams, _KissStreamRx, AX25Port):
    def __init__(self, port_id: int, port_handler):
        super().__init__(port_id, port_handler)
        self.tnc_protocol = Kiss(self._port_cfg)
        self._init_kiss_rx()

        if self.is_multi_ch_slave():
            if self.multi_ch_tnc.init_multi_channel_tnc():

                return
            log_device_fail(self)

        try:
            self.init()
        except AX25DeviceFAIL:
            if not self._start_failed():        # U2c: no ERROR when the port goes on trying
                log_device_fail(self)

    def init(self):
        if self._loop_is_running:
            self._init_log(f'Port {self.port_id}: KISS TCP INIT')
            self._reset_kiss_rx()       # new connection: no rest of the old stream
            self.device = socket.socket(family=socket.AF_INET, type=socket.SOCK_STREAM)
            try:
                # TNC S2 (R78): the connect waits parm_tcp_connect_timeout (default 3 s), the reads after it
                # TCP_IO_TIMEOUT_S as before
                self.device.settimeout(tcp_connect_timeout(self._port_cfg))
                self.device.connect(self._port_param)
                self.device.settimeout(TCP_IO_TIMEOUT_S)
                self.device_is_running = True

            except Exception as e:
                self._init_failed(f'Port {self.port_id}: KISS TCP connect to {fmt_addr(self._port_param)} failed: {e}')
                self._close_handle(final=False)
                raise AX25DeviceFAIL

            else:
                start_cmd = self.tnc_protocol.device_start()
                if self.tnc_protocol.is_enabled:
                    if start_cmd:
                        try:
                            self._send(self.device, start_cmd)
                        except Exception as e:
                            self._init_failed(f'Port {self.port_id}: KISS TCP start command failed: {e}')
                            self._close_handle(final=False)
                            raise AX25DeviceFAIL
                    if self.tnc_protocol.set_param:
                        try:
                            self.set_kiss_parm()
                        except AX25DeviceFAIL:
                            self._close_handle(final=False)
                            raise
                self._txc_start()                       # R41 TX confirmation (off unless configured)
                self._cg_start()                        # R83 N3 carrier protection (factory 60 s)

    def _send(self, device, data: bytes):
        """ B25: sendall with parm_tcp_send_timeout; the factory value equals the read timeout, then the socket is
            left as it is (as before) """
        wait = tcp_send_timeout(self._port_cfg)
        if wait == TCP_IO_TIMEOUT_S:
            device.sendall(data)
            return
        device.settimeout(wait)
        try:
            device.sendall(data)
        finally:
            try:
                device.settimeout(TCP_IO_TIMEOUT_S)
            except OSError:         # socket gone meanwhile: the caller sees the send error (or the next read)
                pass

    def _reset_rx(self):
        self._reset_kiss_rx()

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
                _log_close_error(self.port_id, e)
        try:
            device.close()
        except Exception as e:
            _log_close_error(self.port_id, e)

    def set_kiss_access(self, pers: int, slot: int) -> bool:
        """ DAMA slave (PLAN_PROTOKOLL P7d): persistence/slot time only; never ends the port (WARNING) """
        if self.tnc_protocol.protocol_name != 'KISS' or not self.tnc_protocol.is_enabled or self.device is None:
            return False
        data = self.tnc_protocol.access_frames(pers, slot)
        if not data:
            return False
        try:
            self._send(self.device, data)
        except Exception as e:
            logger.warning(f"Port {self.port_id}: setting KISS persistence/slot failed: {e}")
            return False
        return True

    def _write_params(self, data: bytes):
        self._send(self.device, data)

    def set_kiss_parm(self):
        if self.tnc_protocol.protocol_name != 'KISS':
            return
        self._kiss_params_due = False       # the (new) values go out here
        if self.tnc_protocol.is_enabled and self.device is not None and self.device_is_running:

            try:
                self._send(self.device, self.tnc_protocol.set_all_parameter())
            except Exception as e:
                self._init_failed(f"Port {self.port_id}: setting KISS parameters failed: {e}")
                raise AX25DeviceFAIL

    def _rx(self):
        if self._kiss_rx_queue:
            return self._kiss_next_rx()
        device = self.device
        if device is None:
            raise AX25DeviceERROR('no KISS TCP connection', self)
        self._send_due_params()
        self._txc_deliver()
        self._cg_round()
        try:
            if not wait_readable(device):
                return None             # nothing within RX_POLL_S: no device error, the loop sends now
            recv_buff = device.recv(4096)
        except socket.timeout:
            return None
        except Exception as e:
            raise AX25DeviceERROR(e, self)
        if not recv_buff:
            # M2: b'' = the TNC/soundmodem closed the connection (before: None for ever, port silent)
            raise AX25DeviceERROR('connection closed by the KISS TCP peer', self)
        self._kiss_feed(recv_buff)
        return self._kiss_next_rx()

    def _tx_device(self, frame, tnc_channel=0):
        device = self.device
        if device is None:
            raise AX25DeviceERROR('no KISS TCP connection', self)
        if self._cg_hold(frame):                # R83 N3: trip, pause or locked - dropped, T1 repeats it
            return
        self._txc_note(frame, tnc_channel)
        try:
            self._send(device, self.tnc_protocol.encode_tnc(frame.data_bytes, tnc_channel))
        except Exception as e:
            # X3b: no inline init() any more (it left the old socket open, M2); the port thread restarts
            raise AX25DeviceERROR(e, self)
