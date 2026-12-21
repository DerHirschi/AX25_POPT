import logging
import socket
import time
from collections import deque

from ax25.ax25_ports.serial_opt import serial, SerialException, require_serial    # pyserial optional (F5)

from ax25.ax25Error import AX25DeviceFAIL, AX25DeviceERROR, log_device_fail, log_close_error, fmt_addr
from ax25.ax25_l2.ax25Kiss import Kiss, KissDeframer
from .ax25Port import AX25Port
from .ax25Port_Classes import RxBuf
from cfg.logger_config import logger
from cfg.log_helpers import log_throttled
from fnc.os_fnc import is_linux, is_macos



_log_close_error = log_close_error      # kept name (tests, local use)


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
            self.tnc_protocol.unknown_kiss_frame(text)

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


class KISSSerial(_KissStreamRx, AX25Port):
    def __init__(self, port_id: int, popt_handler):
        super().__init__(port_id, popt_handler)
        self.tnc_protocol = Kiss(self._port_cfg)
        self._init_kiss_rx()
        if self.is_multi_ch_slave():
            self.init_multi_ch_slave()

        try:
            self.init()
        except AX25DeviceFAIL:
            # raise AX25DeviceFAIL(self)  # TODO in PortINIT
            log_device_fail(self)


    def init(self):
        if self._loop_is_running:
            logger.info(self._logTag + "KISS Serial INIT")
            require_serial(self._logTag)
            try:

                self.device = serial.Serial(self._port_param[0],
                                            self._port_param[1],
                                            timeout=0.4,
                                            #write_timeout=0.3
                                            #dsrdtr=self._port_cfg.get('parm_serial_dtr',      True),
                                            #rtscts=self._port_cfg.get('parm_serial_rts',      True),
                                            #xonxoff= self._port_cfg.get('parm_serial_xonxoff',False)
                                            )
                if is_macos():
                    self.device.dtr      = self._port_cfg.get('parm_serial_dtr',    True)
                    self.device.rts      = self._port_cfg.get('parm_serial_rts',    True)
                    self.device.xonxoff  = self._port_cfg.get('parm_serial_xonxoff',False)
                #self.device.dtr = True
                #self.device.rts = True
                #self.device.xonxoff = False
                #self.device.parity   = self._port_cfg.get('parm_serial_parity', False)
                #self.device.stopbits = self._port_cfg.get('parm_serial_stopBit', 1)
                """
                True
                True
                False
                N
                1
                """
                #print(self.device.dtr)
                #print(self.device.rts)
                #print(self.device.xonxoff)
                #print(self.device.parity)
                #print(self.device.stopbits)
                """
                PARITY_NONE, PARITY_EVEN, PARITY_ODD, PARITY_MARK, PARITY_SPACE = 'N', 'E', 'O', 'M', 'S'
                STOPBITS_ONE, STOPBITS_ONE_POINT_FIVE, STOPBITS_TWO = (1, 1.5, 2)
                FIVEBITS, SIXBITS, SEVENBITS, EIGHTBITS = (5, 6, 7, 8)
                
                PARITY_NAMES = {
                    PARITY_NONE: 'None',
                    PARITY_EVEN: 'Even',
                    PARITY_ODD: 'Odd',
                    PARITY_MARK: 'Mark',
                    PARITY_SPACE: 'Space',
                }
                """

                self.device_is_running = True
            except Exception as e:
                logger.error(self._logTag + f'KISS serial device {self._port_param} open failed: {e}')
                self.close_device()
                raise AX25DeviceFAIL
            else:
                time.sleep(1)
                tnc_banner = self.device.readall().decode('UTF-8', 'ignore')
                logger.info(self._logTag + f"TNC-Banner: {tnc_banner}")
                kiss_start_cmd = self.tnc_protocol.device_start()
                if self.tnc_protocol.is_enabled:

                    # print(f"TNC-Banner: {tnc_banner}")
                    # self.device.flush()
                    try:
                        if kiss_start_cmd:
                            self.device.write(self.tnc_protocol.device_start())
                            logger.info(self._logTag +  f"TNC-MSG: {self.device.readall().decode('UTF-8', 'ignore')}")
                        if self.tnc_protocol.set_param:
                            self.set_kiss_parm()
                    except Exception as e:
                        logger.error(self._logTag + f"KISS serial device {self._port_param}: "
                                                    f"setting KISS mode failed: {e}")
                        raise e

    def _reinit(self):
        self._close_dev()
        self._reset_kiss_rx()
        try:
            self.init()
        except Exception as e:
            logger.error(f"Port {self.port_id}: serial device reinit failed: {e}")
            raise AX25DeviceFAIL

    def close_device(self):
        self._close_dev()

    def _close_dev(self):
        # self._loop_is_running = False
        self._loop_is_running = False
        if self.device is None:
            self.device_is_running = False
            return
        try:
            # Deactivate KISS Mode on TNC
            if self.tnc_protocol.is_enabled:
                if self.tnc_protocol.device_end():
                    self.device.write(self.tnc_protocol.device_end())
                    time.sleep(1)


            time.sleep(1)
            if is_linux():
                if hasattr(self.device, 'readall'):
                    logger.info(self._logTag + f"TNC - REST: {self.device.readall()}")
            else:
                if hasattr(self.device, 'flush'):
                    self.device.flush()
            if hasattr(self.device, 'close'):
                self.device.close()
            # self.device_is_running = False
        except Exception as e:
            _log_close_error(self.port_id, e)
        self.device_is_running = False
        # self.ende = True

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

    def set_kiss_parm(self):
        if self.tnc_protocol.protocol_name != 'KISS':
            return
        if self.tnc_protocol.is_enabled and self.device is not None:
            try:
                self.device.write(self.tnc_protocol.set_all_parameter())
            # except serial.portNotOpenError:
            except Exception as e:
                logger.error(f"Port {self.port_id}: setting KISS parameters failed: {e}")
                self.device_is_running = False
                self.close_device()
                raise AX25DeviceFAIL

    def _rx(self):
        if self._kiss_rx_queue:
            return self._kiss_next_rx()
        if not (self._loop_is_running and self.device_is_running):
            return None
        try:
            # K6: read what is waiting (at least one byte, blocking up to the 0.4 s timeout like before)
            try:
                to_read = max(1, int(self.device.in_waiting))
            except Exception:
                to_read = 1
            data = self.device.read(to_read)
        except SerialException:
            # There is no new data from serial port
            return None
        except Exception as e:
            logger.warning(f'Port {self.port_id}: Serial Device Error {e}')
            try:
                self._reinit()
                return None
            except Exception as e:
                self.close_device()
                logger.error(f"Port {self.port_id}: serial device reinit failed: {e}")
                logger.debug(f"Port {self.port_id}: device parameter {self._port_param}")
                raise AX25DeviceERROR(e, self)
        if not data:
            return None
        self._kiss_feed(data)
        return self._kiss_next_rx()

    def _tx_device(self, frame, tnc_channel=0):
        if self.device is None:
            try:
                # self.init()
                self._reinit()
            except Exception as e:
                logger.error(f'Port {self.port_id}: serial device reinit failed: {e}')
                self.close_device()
                raise AX25DeviceERROR
        if self.device is None:
            logger.error(f'Port {self.port_id}: serial device reinit failed (no device)')
            self.close_device()
            raise AX25DeviceERROR

        try:
            self.device.write(self.tnc_protocol.encode_tnc(frame.data_bytes, tnc_channel))
        except Exception as e:
            log_throttled(logger, logging.WARNING, ('kiss_ser_tx', self.port_id),
                          f'Port {self.port_id}: sending to serial device failed, reinit: {e}')
            try:
                # self.init()
                self._reinit()
            except Exception as e:
                logger.error(f'Port {self.port_id}: serial device reinit failed: {e}')
                self.close_device()
                raise AX25DeviceERROR


class KissTCP(_KissStreamRx, AX25Port):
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
            # raise AX25DeviceFAIL(self)  # TODO in PortINIT
            log_device_fail(self)

    def init(self):
        if self._loop_is_running:
            # print("KISS TCP INIT")
            logger.info(f'Port {self.port_id}: KISS TCP INIT')
            self._reset_kiss_rx()       # new connection: no rest of the old stream
            sock_timeout = 0.2
            # self.kiss = b'\x00'
            self.device = socket.socket(family=socket.AF_INET, type=socket.SOCK_STREAM)
            try:
                self.device.settimeout(sock_timeout)
                self.device.connect(self._port_param)
                self.device_is_running = True

            except Exception as e:
                logger.error(f'Port {self.port_id}: KISS TCP connect to {fmt_addr(self._port_param)} failed: {e}')
                self.close_device()
                raise AX25DeviceFAIL

            else:
                start_cmd = self.tnc_protocol.device_start()
                if self.tnc_protocol.is_enabled:
                    if start_cmd:
                        try:
                            self.device.sendall(start_cmd)
                            # print(self.device.recv(999))
                        except Exception as e:
                            logger.error(f'Port {self.port_id}: {e}')
                            self.close_device()
                            raise AX25DeviceFAIL
                    if self.tnc_protocol.set_param:
                        try:
                            self.set_kiss_parm()
                        except Exception as e:
                            raise e

    def __del__(self):
        # self.device.shutdown(socket.SHUT_RDWR)
        #self.close_device()
        pass

    def close_device(self):
        self._loop_is_running = False
        if self.device is None:
            self.device_is_running = False
            return
        try:
            # Deactivate KISS Mode on TNC
            """
            if self.kiss.is_enabled:
                self.device.sendall(self.kiss.device_kiss_end())
            """
            self.device.shutdown(socket.SHUT_RDWR)
            self.device.close()
        except Exception as e:
            _log_close_error(self.port_id, e)
            self.device_is_running = False
            if self.device is not None:
                try:
                    self.device.close()
                except Exception as e:
                    _log_close_error(self.port_id, e)

        finally:
            self.device_is_running = False
            if self.device is not None:
                self.device.close()
            # print("KISS TCP FINALLY")
        #self.ende = True

    def set_kiss_access(self, pers: int, slot: int) -> bool:
        """ DAMA slave (PLAN_PROTOKOLL P7d): persistence/slot time only; never ends the port (WARNING) """
        if self.tnc_protocol.protocol_name != 'KISS' or not self.tnc_protocol.is_enabled or self.device is None:
            return False
        data = self.tnc_protocol.access_frames(pers, slot)
        if not data:
            return False
        try:
            self.device.sendall(data)
        except Exception as e:
            logger.warning(f"Port {self.port_id}: setting KISS persistence/slot failed: {e}")
            return False
        return True

    def set_kiss_parm(self):
        if self.tnc_protocol.protocol_name != 'KISS':
            return
        if self.tnc_protocol.is_enabled and self.device is not None and self.device_is_running:

            try:
                self.device.sendall(self.tnc_protocol.set_all_parameter())
            except Exception as e:
                logger.error(f"Port {self.port_id}: setting KISS parameters failed: {e}")
                raise AX25DeviceFAIL

    def _rx(self):
        if self._kiss_rx_queue:
            return self._kiss_next_rx()
        try:
            recv_buff = self.device.recv(4096)
        except socket.timeout:
            return None
        except Exception as e:
            raise AX25DeviceERROR(e, self)
        if not recv_buff:
            return None
        self._kiss_feed(recv_buff)
        return self._kiss_next_rx()

    def _tx_device(self, frame, tnc_channel=0):
        try:
            self.device.sendall(self.tnc_protocol.encode_tnc(frame.data_bytes, tnc_channel))
            # self.device.sendall(b'\xC0' + b'\x00' + frame.bytes + b'\xC0')
        except Exception as e:
            log_throttled(logger, logging.WARNING, ('kiss_tcp_tx', self.port_id),
                          f'Port {self.port_id}: sending to KISS TCP device failed, reinit: {e}')
            try:
                self.init()
            except Exception as e:
                logger.error(f'Port {self.port_id}: KISS TCP reinit ({fmt_addr(self._port_param)}) failed: {e}')
                raise AX25DeviceFAIL
        # else:
        #     self._mh.bw_mon_inp(frame, self.port_id)

        ############################################
