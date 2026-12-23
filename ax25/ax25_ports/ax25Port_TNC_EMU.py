import socket
import time
from collections import deque

import logging

from ax25.ax25Error import AX25DeviceFAIL, AX25DeviceERROR, log_device_fail, log_close_error, fmt_addr
from ax25.ax25_l2.ax25Kiss import Kiss, KissDeframer
from .ax25Port import AX25Port
from .ax25Port_Classes import RxBuf
from cfg.logger_config import logger
from cfg.log_helpers import log_throttled, mask_host
from core.security import get_security

SEC_SERVICE = 'tnc_emu'
SEC_HEAD_LEN = 8          # first bytes of a client session checked for foreign protocols
# SECURITY Härte R40 MUSS-1: KISS from a client goes on air. A bind outside loopback needs an active security
# whitelist 'tnc_emu' (same rule as the TNC2 emulator, tnc_emu/transport.py); no 'localhost' (may resolve elsewhere)
LOCAL_BINDS = ('127.0.0.1', '::1')
RECV_MAX = KissDeframer.MAX_FRAME   # bytes of one KISS frame at most (escaped 2 x N1 + header fits): more is dropped
RECV_CHUNK = 2 * RECV_MAX  # bytes taken from the socket per read (more than one frame may hold)


class _EmuKissRx:
    """ Fehlerjagd R42 B6/B7: one KISS stream per connection. Before, each _rx() read byte by byte into a
        local buffer: a pause in a frame (socket timeout) lost it, a shared FEND (C0 f1 C0 f2 C0) lost f2, and
        EOF after half a frame was never seen (the port thread spun at 100 % CPU). Ports built with __new__ in
        tests have no stream yet: it is made on first use. """
    _emu_deframer = None
    _emu_queue = None

    def _emu_rx_reset(self):
        self._emu_deframer = KissDeframer()
        self._emu_queue = deque()

    def _emu_feed(self, data: bytes):
        if self._emu_deframer is None:
            self._emu_rx_reset()
        if not self.tnc_protocol.is_enabled:
            # KISS off (S6): no framing, each read is handed on as it came
            self._emu_queue.append(bytes(data))
            return
        dropped = self._emu_deframer.dropped
        self._emu_queue.extend(self._emu_deframer.feed(data))
        if self._emu_deframer.dropped != dropped:
            # no frame end in sight (MUSS-1): dropped, the next FEND starts again
            log_throttled(logger, logging.WARNING, ('tnc_emu_recv_max', self.port_id),
                          f'Port {self.port_id}: TNC-EMU peer sent more than {RECV_MAX} bytes without a '
                          f'KISS frame, dropped')
        text = self._emu_deframer.pop_text()
        if text:
            self.tnc_protocol.unknown_kiss_frame(text)

    def _emu_next(self):
        """ the next complete frame of the stream as RxBuf, or None """
        while self._emu_queue:
            kiss_frame = self._emu_queue.popleft()
            de_kiss_fr, tnc_channel = self.tnc_protocol.decode_tnc_multi_ch(kiss_frame)
            if de_kiss_fr is not None:
                ret = RxBuf()
                ret.raw_data = bytes(de_kiss_fr)
                ret.kiss_frame = bytes(kiss_frame)
                ret.tnc_channel = int(tnc_channel)
                return ret
            self.tnc_protocol.unknown_kiss_frame(kiss_frame)
        return None


def whitelist_active(security) -> bool:
    """ the security system is on (is_active(), not 'active': that is True also when it is switched off,
        SECURITY Härte R40) and has an enabled whitelist with networks for 'tnc_emu'. Never raises (False). """
    try:
        is_active = getattr(security, 'is_active', None)
        if not callable(is_active) or not is_active() or getattr(security, 'admin', None) is None:
            return False
        ent = security.admin.get_cfg().get('whitelist', {}).get(SEC_SERVICE) or {}
        return bool(ent.get('enabled')) and bool(ent.get('nets'))
    except Exception as ex:
        log_throttled(logger, logging.ERROR, ('tnc_emu_wl', SEC_SERVICE), f'TNC-EMU: whitelist query failed: {ex!r}')
        return False


def bind_is_local(addr) -> bool:
    return bool(addr) and str(addr[0]) in LOCAL_BINDS


class TNC_EMU_TCP_SRV(_EmuKissRx, AX25Port):
    _sec_head = None        # first bytes of the client session (security probe), None = checked

    def __init__(self, port_id: int, port_handler):
        super().__init__(port_id, port_handler)
        self.tnc_protocol = Kiss(self._port_cfg)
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
            logger.info(f'Port {self.port_id}: TNC-EMU server init')
            if not bind_is_local(self._port_param) and not whitelist_active(get_security()):
                logger.error(f'Port {self.port_id}: TNC-EMU server not opened: bind {fmt_addr(self._port_param)} is '
                             f'not 127.0.0.1/::1 and the security whitelist "{SEC_SERVICE}" is not active '
                             f'(KISS from the network would go on air)')
                self._loop_is_running = False
                self.device = None
                raise AX25DeviceFAIL
            sock_timeout = 1
            self.tnc_protocol.is_enabled = True
            self.tnc_protocol.set_param = False

            try:
                self.device = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            except PermissionError as e:
                logger.error(f'Port {self.port_id}: TNC-EMU socket not created ({fmt_addr(self._port_param)}): {e}')
                self._loop_is_running = False
                self.device = None
                raise AX25DeviceFAIL
            try:
                self.device.settimeout(sock_timeout)
                self.device.bind(self._port_param)
                self.device.listen(1)
                self.device_is_running = True
                get_security().register_service(SEC_SERVICE, proto='tcp', port_id=self.port_id,
                                                local=self._port_param)

            except (OSError, ConnectionRefusedError, ConnectionError) as e:
                logger.error(f'Port {self.port_id}: TNC-EMU device cannot open {fmt_addr(self._port_param)}: {e}')
                # self.device.shutdown(socket.SHUT_RDWR)
                # self.device.close()
                self.close_device()
                raise AX25DeviceFAIL


    def __del__(self):
        # self.device.shutdown(socket.SHUT_RDWR)
        self.close_device()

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
            # self.device.shutdown(socket.SHUT_RDWR)
            if self._tnc_emu_connection is not None:
                self._tnc_emu_connection.close()
            self.device.close()
        except (OSError, ConnectionRefusedError, ConnectionError, AttributeError) as e:
            log_close_error(self.port_id, e)
            self.device_is_running = False
            if self.device is not None:
                try:
                    self.device.close()
                except (OSError, ConnectionRefusedError, ConnectionError, AttributeError) as e:
                    log_close_error(self.port_id, e)
                    return
        finally:
            self.device_is_running = False
            if self.device is not None:
                self.device.close()
            # print("KISS TCP FINALLY")

    def set_kiss_parm(self):
        """ nothing to set: this port is the TNC, the client (host program) sets the KISS parameters (B-0458) """
        return

    def _rx(self):
        #self.port_w_dog = time.time()
        if self._tnc_emu_connection is None:
            try:
                conn, address = self.device.accept()
            except OSError:
                # Timeout
                return None
            # the client counts only once it passed (MUSS-2, SECURITY Härte R40: before, it was set first, and an
            # exception in the check left it accepted for the next _rx)
            why = self._client_refused(address)
            if why:
                log_throttled(logger, logging.WARNING, ('tnc_emu_refused', self.port_id),
                              f'Port {self.port_id}: TNC-EMU client {fmt_addr(address)} refused ({why})')
                try:
                    conn.close()
                except OSError:
                    pass                # refused anyway: a socket that fails to close changes nothing
                return None
            self._tnc_emu_connection, self._tnc_emu_client_address = conn, address
            self._sec_head = bytearray()
            self._emu_rx_reset()
            logger.info(f'Port {self.port_id}: TNC-EMU client connected')
            logger.debug(f'Port {self.port_id}: TNC-EMU client {fmt_addr(self._tnc_emu_client_address)}')
            self._tnc_emu_connection.settimeout(0.2)
            # no KISS start / parameters to the client (B-0458): this port is the TNC, the host program sends them
            # to us. The old block sent them to self.device, the listening socket (OSError out of _rx).
            return None
        else:
            security = get_security()
            client_ip = self._tnc_emu_client_address[0] if self._tnc_emu_client_address else ''
            if not security.allow(SEC_SERVICE, client_ip):
                log_throttled(logger, logging.WARNING, ('tnc_emu_banned', self.port_id),
                              f'Port {self.port_id}: TNC-EMU client {mask_host(client_ip)} banned, closing')
                self._sec_close_client()
                return None
            if not (self._loop_is_running and self.device_is_running):
                return None
            ret = self._emu_next()
            if ret is not None:
                security.count(SEC_SERVICE, client_ip, rx=len(ret.kiss_frame), port_id=self.port_id)
                return ret
            try:
                data = self._tnc_emu_connection.recv(RECV_CHUNK)
            except socket.timeout:
                return None
            except OSError as e:
                self._tnc_emu_connection, self._tnc_emu_client_address = None, None
                self._emu_rx_reset()
                raise AX25DeviceERROR(e, self)
            if not data:
                # EOF, also with half a frame waiting (B6): the client is gone, its rest is dropped
                logger.info(f'Port {self.port_id}: TNC-EMU Device: Closing Client connection')
                self._sec_close_client()
                return None
            if self._sec_head is not None:
                self._sec_head += data
                if len(self._sec_head) >= SEC_HEAD_LEN:
                    head, self._sec_head = bytes(self._sec_head[:SEC_HEAD_LEN]), None
                    if not security.check_data(SEC_SERVICE, client_ip, head, 'kiss', self.port_id):
                        log_throttled(logger, logging.WARNING, ('tnc_emu_foreign', self.port_id),
                                      f'Port {self.port_id}: TNC-EMU client {mask_host(client_ip)}: '
                                      f'foreign protocol, closing')
                        self._sec_close_client()
                        return None
            self._emu_feed(data)
            ret = self._emu_next()
            if ret is not None:
                security.count(SEC_SERVICE, client_ip, rx=len(ret.kiss_frame), port_id=self.port_id)
            return ret

    def _client_refused(self, address) -> str:
        """ '' = take the client; else why not. Fail closed: an error in the check refuses. On a bind outside
            loopback every client must be on the whitelist, checked at each accept (it may have been switched off
            since the port opened) """
        try:
            ip = address[0]
            security = get_security()
            if not bind_is_local(self._port_param):
                if not whitelist_active(security):
                    return 'whitelist off'
                if not security.is_whitelisted(SEC_SERVICE, ip):
                    return 'not on the whitelist'
            if not security.accept(SEC_SERVICE, ip, port_id=self.port_id):
                return 'security'
            return ''
        except Exception as ex:
            logger.error(f'Port {self.port_id}: TNC-EMU client check failed, refused: {ex!r}')
            return 'check failed'

    def _sec_close_client(self):
        """ Security: drop the current client connection (the server socket stays open). """
        conn = self._tnc_emu_connection
        self._tnc_emu_connection, self._tnc_emu_client_address, self._sec_head = None, None, None
        self._emu_rx_reset()
        if conn is None:
            return
        try:
            conn.close()
        except OSError:
            pass

    def _tx_device(self, frame, tnc_channel=0):
        if self._tnc_emu_connection is None:
            return
        security = get_security()
        client_ip = self._tnc_emu_client_address[0] if self._tnc_emu_client_address else ''
        if not security.allow_tx(SEC_SERVICE, client_ip):
            self._sec_close_client()
            return
        ###################################
        try:
            data = self.tnc_protocol.encode_tnc(frame.data_bytes, tnc_channel)
            self._tnc_emu_connection.sendall(data)
            security.count(SEC_SERVICE, client_ip, tx=len(data), port_id=self.port_id)
        except (ConnectionRefusedError, ConnectionError, BrokenPipeError) as e:
            # peer gone (client closed): not our error, throttled per port
            log_throttled(logger, logging.WARNING, ('tnc_emu_tx', self.port_id),
                          f'Port {self.port_id}: TNC-EMU TX failed, peer gone, reconnecting: {e}')
            self._tnc_emu_connection, self._tnc_emu_client_address = None, None

        except (OSError, socket.timeout) as e:
            log_throttled(logger, logging.ERROR, ('tnc_emu_tx_err', self.port_id),
                          f'Port {self.port_id}: TNC-EMU TX failed, reinit device: {e}')
            try:
                self.init()
            except AX25DeviceFAIL:
                logger.error(f'Port {self.port_id}: TNC-EMU reinit failed ({fmt_addr(self._port_param)})')
                raise AX25DeviceFAIL


class TNC_EMU_TCP_CL(_EmuKissRx, AX25Port):
    def __init__(self, port_id: int, port_handler):
        super().__init__(port_id, port_handler)
        self.tnc_protocol = Kiss(self._port_cfg)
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
            logger.info(f'Port {self.port_id}: TNC-EMU client init')
            self.tnc_protocol.is_enabled = True
            self.tnc_protocol.set_param = False

            try:
                self.device = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            except PermissionError as e:
                logger.error(f'Port {self.port_id}: TNC-EMU socket not created ({fmt_addr(self._port_param)}): {e}')
                self._loop_is_running = False
                self.device = None
                raise AX25DeviceFAIL

            except (OSError, ConnectionError) as e:
                logger.error(f'Port {self.port_id}: TNC-EMU device cannot open {fmt_addr(self._port_param)}: {e}')
                self.close_device()
                raise AX25DeviceFAIL
            else:
                self.device_is_running = True
            """
               try:
                   self.device.settimeout(sock_timeout)
                   self.device.connect(self._port_param)
                   self.device_is_running = True
            """
            """
            except ConnectionRefusedError as e:
                logger.error(f'Port {self.port_id}: TNC-EMU device cannot open {fmt_addr(self._port_param)}: {e}')
                raise AX25DeviceFAIL
            """


    def __del__(self):
        self.close_device()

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
            # self.device.shutdown(socket.SHUT_RDWR)
            # if self._tnc_emu_connection is not None:
            #     self._tnc_emu_connection.close()
            self.device.close()
        except (OSError, ConnectionRefusedError, ConnectionError, AttributeError) as e:
            log_close_error(self.port_id, e)
            self.device_is_running = False
            if self.device is not None:
                try:
                    self.device.close()
                except (OSError, ConnectionRefusedError, ConnectionError, AttributeError) as e:
                    log_close_error(self.port_id, e)
                    return
        finally:
            self.device_is_running = False
            if self.device is not None:
                self.device.close()

    def set_kiss_parm(self):
        if self.tnc_protocol.protocol_name != 'KISS':
            return
        if self.tnc_protocol.is_enabled and self.device is not None and self.device_is_running and self.tnc_protocol.set_param:
            kiss_cmd = self.tnc_protocol.set_all_parameter()
            if not kiss_cmd:
                return
            try:
                self.device.sendall(self.tnc_protocol.set_all_parameter())
            except (OSError, ConnectionRefusedError, ConnectionError, socket.timeout) as e:
                logger.error(f"Port {self.port_id}: setting KISS parameters failed: {e}")
                raise AX25DeviceFAIL

    def _rx(self):
        #self.port_w_dog = time.time()
        if self._tnc_emu_connection is None:
            try:
                self.device.connect(self._port_param)
            except ConnectionRefusedError:
                time.sleep(2)
                return None
            except OSError:
                logger.info(f'Port {self.port_id}: TNC-EMU Device: Closing Server connection')
                self.device.close()
                time.sleep(1)
                try:
                    self.init()
                except AX25DeviceFAIL:
                    self.device_is_running = False
                    logger.error(f'Port {self.port_id}: TNC-EMU reinit failed ({fmt_addr(self._port_param)})')
                    raise AX25DeviceFAIL
                return None

            self._tnc_emu_connection, self._tnc_emu_client_address = self.device, tuple(self._port_param)
            self._emu_rx_reset()
            logger.info(f'Port {self.port_id}: TNC-EMU connected to server')
            logger.debug(f'Port {self.port_id}: TNC-EMU server {fmt_addr(self._tnc_emu_client_address)}')
            self.device.settimeout(0.4)
            kiss_start_cmd = self.tnc_protocol.device_start()
            if all((self.tnc_protocol.is_enabled, kiss_start_cmd, self.tnc_protocol.set_param)):
                try:
                    self.device.sendall(kiss_start_cmd)
                except BrokenPipeError as e:
                    logger.error(f'Port {self.port_id}: TNC-EMU sending KISS start failed: {e}')
                    self.close_device()
                    raise AX25DeviceFAIL
                else:
                    try:
                        self.set_kiss_parm()
                    except AX25DeviceFAIL as e:
                        raise e

        if not (self._loop_is_running and self.device_is_running):
            return None
        ret = self._emu_next()
        if ret is not None:
            return ret
        try:
            data = self.device.recv(RECV_CHUNK)
        except socket.timeout:
            return None
        except ConnectionError as e:
            log_throttled(logger, logging.WARNING, ('tnc_emu_rx', self.port_id),
                          f"Port {self.port_id}: TNC-EMU server connection error: {e}")
            return None
        except OSError:
            try:
                self.device.connect(self._port_param)
            except OSError as e:
                self._tnc_emu_connection = None
                raise AX25DeviceERROR(e, self)
            return None
        if not data:
            # EOF, also with half a frame waiting (B6): the next _rx connects again
            if self._tnc_emu_connection is not None:
                logger.info(f'Port {self.port_id}: TNC-EMU Device: Closing Server connection')
                self._tnc_emu_connection = None
            self._emu_rx_reset()
            return None
        self._emu_feed(data)
        return self._emu_next()

    def _tx_device(self, frame, tnc_channel=0):
        try:
            self.device.sendall(self.tnc_protocol.encode_tnc(frame.data_bytes, tnc_channel))
        except (ConnectionRefusedError, ConnectionError, BrokenPipeError) as e:
            # peer gone (client closed): not our error, throttled per port
            log_throttled(logger, logging.WARNING, ('tnc_emu_tx', self.port_id),
                          f'Port {self.port_id}: TNC-EMU TX failed, peer gone, reconnecting: {e}')
            try:
                self.device.connect(self._port_param)
            except (ConnectionAbortedError, ConnectionRefusedError):
                self.init()
            except AX25DeviceFAIL:
                logger.error(f'Port {self.port_id}: TNC-EMU reinit failed ({fmt_addr(self._port_param)})')
                raise AX25DeviceFAIL
        except (OSError, socket.timeout) as e:
            log_throttled(logger, logging.ERROR, ('tnc_emu_tx_err', self.port_id),
                          f'Port {self.port_id}: TNC-EMU TX failed, reinit device: {e}')
            try:
                self.init()
            except AX25DeviceFAIL:
                logger.error(f'Port {self.port_id}: TNC-EMU reinit failed ({fmt_addr(self._port_param)})')
                raise AX25DeviceFAIL
