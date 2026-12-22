import ipaddress
import logging
import os
import socket
import threading
import time


from cfg.default_config import getNew_pipe_cfg, PIPE_TCP_DEFAULT_ADDR
from cfg.logger_config import logger
from cfg.log_helpers import log_throttled
from ax25.ax25Error import fmt_addr
from core.security import get_security
from classes.CLbuffers import ListBuffer
from fnc.file_fnc import check_file
from fnc.ax25_fnc import validate_ax25Call, build_ax25uid

from ax25.ax25_l2.ax25dec_enc import AX25Frame, via_calls_fm_str
from fnc.socket_fnc import get_ip_by_hostname, check_ip_add_format


def _close_quiet(dev, shut=False):
    """ Close a socket or serial device, never raises. shut: socket shutdown first (ignored where unsupported) """
    if dev is None:
        return
    if shut and isinstance(dev, socket.socket):
        try:
            dev.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass                                 # not connected (listening socket) / already closed
    close = getattr(dev, 'close', None)
    if not callable(close):
        return
    try:
        close()
    except Exception as ex:
        logger.warning(f"Pipe: error at close: {ex!r}")


def is_loopback(host) -> bool:
    """ True for 127.0.0.0/8 and ::1; anything else (0.0.0.0, LAN, names) counts as reachable from outside """
    try:
        return ipaddress.ip_address(str(host).strip()).is_loopback
    except ValueError:
        return str(host).strip().lower() == 'localhost'


def warn_pipe_server_not_loopback(host, port, port_id=-1) -> bool:
    """ SECURITY-57: a pipe TCP server that does not listen on loopback only is an open way to send on air
    (no login). Warning in the log and a security notice for the sysop; the address is masked, the
    wildcard is named as such. Returns True when it warned. Never raises. """
    if is_loopback(host):
        return False
    try:
        unspecified = ipaddress.ip_address(str(host).strip()).is_unspecified
    except ValueError:
        unspecified = False
    where = f'all addresses ({host}):{port}' if unspecified else fmt_addr((host, port))
    text = (f"Pipe TCP server on port {port_id} listens on {where}, not only on loopback: whoever reaches it "
            f"can send on air with this station's call (no login). Use 127.0.0.1 or a whitelist.")
    logger.warning(text)
    try:
        get_security().notice('pipe', 'open_service', text=text, severity='warn', ref=f'port:{port_id}',
                              key=f'pipe|open_service|{port_id}|{where}')
    except Exception as ex:
        logger.error(f"Pipe: security notice failed: {ex!r}")
    return True


class AX25Pipe(object):
    _sec_checked = True     # security: first client data checked for foreign protocols

    def __init__(self,
                 connection=None,
                 pipe_cfg: dict=None,
                 ):
        if not connection and not pipe_cfg:
            raise AttributeError

        self._connection = connection
        if not pipe_cfg and connection:
            pipe_cfg = getNew_pipe_cfg()
        if connection:
            pipe_cfg['pipe_parm_own_call']      = str(connection.my_call_str)
            pipe_cfg['pipe_parm_address_str']   = f'{connection.to_call_str} ' + ' '.join(connection.via_calls)
            pipe_cfg['pipe_parm_port']          = int(connection.own_port.port_id)
            pipe_cfg['pipe_parm_Proto']         = True
            pipe_cfg['pipe_parm_permanent']     = False
            pipe_cfg['pipe_parm_PacLen']        = 0
            pipe_cfg['pipe_parm_MaxFrame']      = 0
        logger.info(f"Pipe: new pipe {pipe_cfg.get('pipe_parm_own_call', '')}>{pipe_cfg.get('pipe_parm_address_str', '')} "
                    f"port {pipe_cfg.get('pipe_parm_port', '')}" + (' (connection)' if connection else ''))
        logger.debug("Pipe: config " + ', '.join(f"{key}={val}" for key, val in pipe_cfg.items()
                                                  if key != 'pipe_be_address'))
        if not all((
                pipe_cfg.get('pipe_parm_own_call', ''),
                pipe_cfg.get('pipe_parm_address_str', ''),
        )):
            logger.error(f"Pipe: own call or address missing (own_call={pipe_cfg.get('pipe_parm_own_call', '')!r}, "
                         f"address={pipe_cfg.get('pipe_parm_address_str', '')!r})")
            raise AttributeError

        if not validate_ax25Call(pipe_cfg.get('pipe_parm_own_call', '')):
            logger.error(f"No valid ax25-Call> {pipe_cfg.get('pipe_parm_own_call', '')}")
            raise AttributeError
        self._add_str   = pipe_cfg.get('pipe_parm_address_str', '')
        self._own_call  = pipe_cfg.get('pipe_parm_own_call', '')
        self._dest_call = self._add_str.split(' ')[0]
        self._via_calls = self._add_str.split(' ')[1:]
        for call in self._via_calls:
            if call:
                if not validate_ax25Call(call):
                    logger.error(f"No valid ax25-Call> {call}")
                    raise AttributeError

        self._pipe_cfg                  = pipe_cfg
        # self._port_id = int(pipe_cfg.get('pipe_parm_port', -1))
        self._parm_pac_len              = pipe_cfg.get('pipe_parm_PacLen', 128)
        self._parm_max_pac              = pipe_cfg.get('pipe_parm_MaxFrame', 3)
        self._parm_max_pac_timer        = pipe_cfg.get('pipe_parm_MaxPacDelay', 30)
        # self._parm_txt_encoder          = pipe_cfg.get('pipe_parm_txt_encoder', 'UTF-8')
        self._parm_txt_encoder          = 'UTF-8'   # For Status Text send frm CLI to User

        if self._connection:
            self._uid = str(self._connection.uid)
        else:
            self._uid = build_ax25uid(
                from_call_str=self._own_call,
                to_call_str=self._dest_call,
                via_calls=self._via_calls,
                dec = False
            )

        """ Ctl """
        self.e_count                                 = 0
        self._max_pac_timer                          = time.time()
        self._work_thread_name  = f"AX25Pipe-{pipe_cfg['pipe_parm_port']}-{self._uid}"
        self._work_thread: None | threading.Thread   = None
        self._is_running                             = False
        self._is_error_limit = lambda : self.e_count > 3
        """ I/O buffers. """
        self._tx_data       = bytearray()   # TX to AX25
        self._rx_data       = bytearray()   # RX fm AX25
        self.tx_frame_buf   = ListBuffer()
        """ Backend: 'serial', 'tcp-server', 'tcp-client', 'file' """
        #self._backend_typ        = 'tcp-server' # FIXME: DeleteME
        self._backend_typ        = pipe_cfg.get('pipe_parm_backend', 'file')
        self._backend_loop_timer = time.time()
        self._param_loop_timer   = pipe_cfg.get('pipe_parm_pipe_loop_timer', 10)
        self._device             = None        # Socket/Serial Device
        self._tcp_connection: None | socket.socket  = None  # Client Connection to TCP-Server
        self._tcp_address                           = None  # Client Connection to TCP-Server
        """ Backend init """
        self._init_backend()

    ################################################
    # Backend Init
    def _init_backend(self):
        if self._backend_typ == 'file':
            if not any((
                    self._pipe_cfg.get('pipe_parm_pipe_tx', ''),
                    self._pipe_cfg.get('pipe_parm_pipe_rx', '')
            )):
                logger.error(f"Pipe ({self._backend_typ}): config error, no TX or RX file configured")
                raise AttributeError
            self._is_running = True
            if self._pipe_cfg.get('pipe_parm_c_text', ''):
                self._tx_data += self._pipe_cfg.get('pipe_parm_c_text', '').encode(self._parm_txt_encoder, 'ignore')

            logger.info(f"Pipe Tool Backend ({self._backend_typ}) Init done..")
        # Serial
        elif self._backend_typ == 'serial':
            self._be_serial_init()
            logger.info(f"Pipe Tool Backend ({self._backend_typ}) Init done..")
        # TCP-Client
        elif self._backend_typ == 'tcp-client':
            self._be_tcp_client_init()
            logger.info(f"Pipe Tool Backend ({self._backend_typ}) Init done..")
        # TCP-Server
        elif self._backend_typ == 'tcp-server':
            self._be_tcp_server_init()
            logger.info(f"Pipe Tool Backend ({self._backend_typ}) Init done..")
        else:
            logger.error(f"Pipe Tool Backend Typ ({self._backend_typ}) not implemented !!")
            raise AttributeError

    ################################################
    # Crone
    def cron_exec(self):
        """ Called fm Port Handler """
        if not self._is_running:
            return
        if self._backend_loop_timer > time.time():
            return
        if self._backend_typ == 'file':
            self._file_cron()
        elif self._backend_typ == 'serial':
            self._be_serial_cron()
        elif self._backend_typ == 'tcp-client':
            self._be_tcp_client_cron()
        elif self._backend_typ == 'tcp-server':
            self._be_tcp_server_cron()
        else:
            logger.warning(f"Pipe Tool Backend Typ ({self._backend_typ}) not implemented !!")
            return
        self._tx_cron()

    ################################################
    # Backend RX > AX25 TX
    def _tx_cron(self):
        """ TX > AX25 """
        #if not self._is_running:
        #    return
        if not self._tx_data:
            return
        if not self._check_parm_max_pac_timer():
            return
        if self._connection:
            self._tx_Proto()
            return
        self._tx_unProto()

    def _tx_Proto(self):
        if not self._tx_data:
            return
        data = bytearray(self._tx_data)
        self._tx_data = bytearray()
        self._connection.send_data(data)

    def _tx_unProto(self):
        while self.tx_frame_buf.length < self._parm_max_pac and self._tx_data:
            new_frame = AX25Frame()
            new_frame.from_call.call_str = self._own_call
            new_frame.to_call.call_str   = self._dest_call
            new_frame.via_calls = via_calls_fm_str(' '.join(self._via_calls))
            new_frame.ctl_byte.UIcByte()
            new_frame.pid_byte.pac_types[int(self._pipe_cfg.get('pipe_parm_pid', 0xf0))]()
            new_frame.ctl_byte.cmd  = self._pipe_cfg.get('pipe_parm_cmd_pf', (False, False))[0]
            new_frame.ctl_byte.pf   = self._pipe_cfg.get('pipe_parm_cmd_pf', (False, False))[1]
            new_frame.payload       = self._tx_data[:min(len(self._tx_data), self._parm_pac_len)]
            self._tx_data           = self._tx_data[min(len(self._tx_data), self._parm_pac_len):]
            new_frame.encode_ax25frame()
            self.tx_frame_buf.buffer_write(new_frame)

    ################################################
    # TX - Helper
    def _set_parm_max_pac_timer(self):
        self._max_pac_timer = self._parm_max_pac_timer + time.time()

    def _check_parm_max_pac_timer(self):
        if self._max_pac_timer > time.time():
            return False
        self._set_parm_max_pac_timer()
        return True

    ################################################
    # AX25 RX > Backend TX
    def handle_rx(self, ax25_frame):
        """ ax25Port """
        return self.handle_rx_rawdata(ax25_frame.payload)

    def handle_rx_rawdata(self, raw_data: b''):
        """ ax25Connection """
        if not self._is_running or self._is_error_limit():
            return False
        self._rx_data += raw_data
        if self._backend_typ == 'file':
            return self._save_rx_buff_to_file()
        elif self._backend_typ == 'serial':
            return self._be_serial_tx()
        elif self._backend_typ == 'tcp-client':
            return self._be_tcp_client_tx()
        elif self._backend_typ == 'tcp-server':
            return self._be_tcp_server_tx()
        else:
            logger.warning(f"Pipe Tool Backend Typ ({self._backend_typ}) not implemented !!")
            return False


    # ====================================================================
    # Pipe <> File
    def _file_cron(self):
        if not self._pipe_cfg.get('pipe_parm_pipe_tx', ''):
            return
        if self._is_error_limit():
            self.close_pipe(disco_ax25=True)
            self._backend_loop_timer = time.time() + 5
            return
        if hasattr(self._work_thread, 'is_alive'):
            if self._work_thread.is_alive():
                return
        if hasattr(self._work_thread, 'join'):
            self._work_thread.join()

        self._backend_loop_timer = time.time() + self._param_loop_timer
        """"""
        self._work_thread = threading.Thread(target=self._load_tx_buff_fm_file, name=self._work_thread_name)
        self._work_thread.start()

    def _load_tx_buff_fm_file(self):
        path = self._pipe_cfg.get('pipe_parm_pipe_tx', '')
        if not path:
            return False
        if not check_file(path):
            # M2: no TX file (yet) = nothing to send, not an error: the other program may create it later
            log_throttled(logger, logging.INFO, ('pipe_tx_missing', self._uid),
                          f"Pipe ({self._backend_typ}): TX file {os.path.basename(path)!r} not there, nothing to send")
            return True
        try:
            with open(path, 'rb') as f:
                self._tx_data += f.read()
        except OSError as ex:
            logger.warning(f"Pipe ({self._backend_typ}): TX file not readable: {ex!r}")
            self.e_count += 1
            return False
        try:
            with open(path, 'wb') as f:
                f.write(b'')
        except OSError as ex:
            logger.warning(f"Pipe ({self._backend_typ}): TX file not emptied: {ex!r}")
            self.e_count += 1
            return False
        self.e_count = 0
        return True

    def _save_rx_buff_to_file(self):
        if not self._pipe_cfg.get('pipe_parm_pipe_rx', ''):
            return False
        if not self._rx_data:
            return True
        path = self._pipe_cfg.get('pipe_parm_pipe_rx', '')
        # S4: a missing RX file is created (append), but only in a folder that exists: no folders made here
        if os.path.isdir(path) or not os.path.isdir(os.path.dirname(os.path.abspath(path))):
            log_throttled(logger, logging.WARNING, ('pipe_rx_path', self._uid),
                          f"Pipe ({self._backend_typ}): RX file {os.path.basename(path)!r}: folder missing or a folder")
            self.e_count += 1
            return False
        try:
            with open(path, 'ab') as f:
                f.write(self._rx_data)
                self._rx_data = bytearray()
        except OSError as ex:       # also IsADirectoryError & co.: never out of the port thread
            logger.warning(f"Pipe ({self._backend_typ}): RX file not written: {ex!r}")
            self.e_count += 1
            return False
        self.e_count = 0
        return True

    # ====================================================================
    # Pipe <> TCP Server
    def _be_tcp_server_init(self):
        server_ip, server_port = self._pipe_cfg.get('pipe_be_address', PIPE_TCP_DEFAULT_ADDR)

        if not all((check_ip_add_format(server_ip), server_port)):
            logger.error(f"Pipe ({self._backend_typ}): no valid server address/port configured "
                         f"({fmt_addr((server_ip, server_port))})")
            raise AttributeError
        try:
            self._device = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self._device.settimeout(0.5)
            self._device.bind((server_ip, server_port))
            self._device.listen(1)
        except Exception as ex:
            logger.error(f"Pipe ({self._backend_typ}): device init failed: {ex}")
            raise ex
        get_security().register_service('pipe', proto='tcp', port_id=self._sec_port_id(),
                                        local=(server_ip, server_port))
        warn_pipe_server_not_loopback(server_ip, server_port, self._sec_port_id())
        self._is_running = True

    def _be_tcp_server_cron(self):
        if self._is_error_limit():
            self.close_pipe(disco_ax25=True)
            self._backend_loop_timer = time.time() + 5
            return

        if hasattr(self._work_thread, 'is_alive'):
            if self._work_thread.is_alive():
                return
        if hasattr(self._work_thread, 'join'):
            self._work_thread.join()
        self._backend_loop_timer = time.time() + 0.5

        if self._tcp_connection is None:
            target = self._be_tcp_server_wait_f_client
        else:
            target = self._be_tcp_server_rx

        self._work_thread = threading.Thread(target=target, name=self._work_thread_name)
        self._work_thread.start()

    def _be_tcp_server_wait_f_client(self):
        try:
            self._tcp_connection, self._tcp_address = self._device.accept()
        except OSError:
            # Timeout
            return
        except Exception as ex:
            logger.error(f"Pipe ({self._backend_typ}): accept failed: {ex!r}")
            self.e_count += 1
            self._tx_data += ' # Pipe Error: Connection Error\r'.encode(self._parm_txt_encoder, 'ignore')
            self.close_pipe(disco_ax25=True)
            return
        # Security: banned / not whitelisted / connection flood (core/security)
        if not get_security().accept('pipe', self._tcp_address[0], port_id=self._sec_port_id()):
            logger.warning(f"Pipe ({self._backend_typ}): {self._tcp_address} refused (security)")
            self._sec_close_client()
            return
        self.e_count = 0
        self._sec_checked = False
        logger.info(f"Pipe ({self._backend_typ}): client connected")
        logger.debug(f"Pipe ({self._backend_typ}): client {fmt_addr(self._tcp_address)}")
        send_at_init     = self._pipe_cfg.get('pipe_be_send_at_init', '')
        c_text           = self._pipe_cfg.get('pipe_parm_c_text', '')
        if send_at_init:
            self._rx_data += send_at_init.encode(self._parm_txt_encoder, 'ignore')
            self._be_tcp_server_tx()

        if c_text:
            self._tx_data += c_text.encode(self._parm_txt_encoder, 'ignore')

    def _be_tcp_server_rx(self):
        """ TCP-Server RX > AX25 TX """
        if not self._is_running or self._is_error_limit():
            return
        conn = self._tcp_connection
        if conn is None:
            return
        security = get_security()
        client_ip = self._tcp_address[0] if self._tcp_address else ''
        if not security.allow('pipe', client_ip):
            logger.warning(f"Pipe ({self._backend_typ}): {self._tcp_address} banned, closing")
            self._sec_close_client()
            return
        try:
            data = conn.recv(4096)
            if not data:
                logger.info(f"Pipe ({self._backend_typ}): Connection closed by Client !!")
                self.close_pipe(disco_ax25=True)
                return
            if not self._sec_checked:
                self._sec_checked = True
                if not security.check_data('pipe', client_ip, data, 'text', self._sec_port_id()):
                    logger.warning(f"Pipe ({self._backend_typ}): foreign protocol from {self._tcp_address}, closing")
                    self._sec_close_client()
                    return
            security.count('pipe', client_ip, rx=len(data), port_id=self._sec_port_id())
            self._tx_data += data
            return
        except socket.timeout:
            return
        except Exception as ex:
            if self._tcp_connection is not conn:
                # client was closed by security meanwhile - the server keeps listening (review S5)
                return
            logger.error(f"Pipe ({self._backend_typ}): receiving from client {fmt_addr(self._tcp_address)} failed: {ex}")
            self._is_running = False
            self.e_count = 10
            self._tx_data += ' # Pipe Error: Server Error !!\r'.encode(self._parm_txt_encoder, 'ignore')
            self.close_pipe(disco_ax25=True)
            return

    def _be_tcp_server_tx(self):
        """ AX25 RX > TCP-Server TX """
        if not self._is_running or self._is_error_limit():
            return False
        conn = self._tcp_connection
        if conn is None:
            # no client (not yet connected, or closed by security): drop the data, the server keeps
            # listening. Before, None.sendall() switched the whole pipe off (review S5).
            self._rx_data = bytearray()
            return False
        security = get_security()
        client_ip = self._tcp_address[0] if self._tcp_address else ''
        if not security.allow_tx('pipe', client_ip):
            self._rx_data = bytearray()
            self._sec_close_client()
            return False
        data = self._rx_data
        self._rx_data = bytearray()
        try:
            conn.sendall(data)
            security.count('pipe', client_ip, tx=len(data), port_id=self._sec_port_id())
            return True

        except Exception as ex:
            if self._tcp_connection is not conn:
                return False
            logger.error(f"Pipe ({self._backend_typ}): sending to client {fmt_addr(self._tcp_address)} failed: {ex}")
            self._is_running = False
            self.e_count = 10
            self._tx_data += ' # Pipe Error: Server Error\r'.encode(self._parm_txt_encoder, 'ignore')
            self.close_pipe(disco_ax25=True)
            return False

    def _sec_port_id(self) -> int:
        try:
            return int(self._pipe_cfg.get('pipe_parm_port', -1))
        except (TypeError, ValueError):
            return -1

    def _sec_close_client(self):
        """ Security: drop the current TCP client, keep the server socket listening. """
        conn = self._tcp_connection
        self._tcp_connection, self._tcp_address = None, None
        if conn is None:
            return
        try:
            conn.close()
        except OSError:
            pass

    # ====================================================================
    # Pipe <> TCP Client
    def _be_tcp_client_init(self):
        client_address, client_port = self._pipe_cfg.get('pipe_be_address',           ('', 0))
        send_at_init                = self._pipe_cfg.get('pipe_be_send_at_init',      '')
        flush_rx_at_init            = self._pipe_cfg.get('pipe_be_flush_rx_at_init',  False)
        c_text                      = self._pipe_cfg.get('pipe_parm_c_text',          '')
        # Resolve Domain name
        client_ip = get_ip_by_hostname(client_address)

        if not all((check_ip_add_format(client_ip), client_port)):
            logger.error(f"Pipe ({self._backend_typ}): no valid server address/port configured "
                         f"({fmt_addr((client_address, client_port))})")
            raise AttributeError
        try:
            self._device = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        except Exception as ex:
            logger.error(f"Pipe ({self._backend_typ}): device init failed: {ex}")
            raise ex
        try:
            self._device.connect((client_ip, client_port))
            # <<< HIER KEEPALIVE AKTIVIEREN >>>
            #self._device.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)

            # Optional: Keepalive-Parameter feiner einstellen (Linux/macOS/Windows)
            #if hasattr(socket, 'TCP_KEEPIDLE'):
            #    self._device.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPIDLE, 10)  # nach 10s Inaktivität starten
            #if hasattr(socket, 'TCP_KEEPCNT'):
            #    self._device.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPCNT, 3)  # max. 3 Probes
            #if hasattr(socket, 'TCP_KEEPINTVL'):
            #    self._device.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPINTVL, 5)  # alle 5s eine Probe
            self._device.settimeout(0.4)
        except Exception as ex:
            logger.error(f"Pipe ({self._backend_typ}): connect to {fmt_addr((client_address, client_port))} failed: {ex}")
            self.e_count = 10
            self.close_pipe()
            raise ex

        if flush_rx_at_init:
            try:
                rx_data = self._device.recv(4096)
                logger.debug(f"Pipe ({self._backend_typ}): flushed connection init data: {rx_data!r}")
            except socket.timeout:
                pass

        self._device.settimeout(0.4)
        self._is_running = True

        if send_at_init:
            self._rx_data += send_at_init.encode(self._parm_txt_encoder, 'ignore')
            self._be_tcp_client_tx()

        if c_text:
            self._tx_data += c_text.encode(self._parm_txt_encoder, 'ignore')

    """
    def _be_tcp_client_reinit(self):
        if self._is_error_limit():
            if self._is_running or self._connection:
                self.close_pipe(disco_ax25=True)
            return False
        logger.info(f"Pipe ({self._backend_typ}): reconnecting to TCP server")
        self.close_pipe(wait=True)
        try:
            self._be_tcp_client_init()
            self.e_count = 0
            return True
        except Exception as ex:
            logger.error(f"Pipe ({self._backend_typ}): connect to {fmt_addr(self._pipe_cfg.get('pipe_be_address', ('', 0)))} failed: {ex}")
            self._tx_data += ' # Pipe Error: Connection Error\r'.encode(self._parm_txt_encoder, 'ignore')
            self.e_count = 10
            self.close_pipe(disco_ax25=True)
            return False
    """

    def _be_tcp_client_cron(self):
        if self._is_error_limit():
            self.close_pipe(disco_ax25=True)
            self._backend_loop_timer = time.time() + 5
            return

        if hasattr(self._work_thread, 'is_alive'):
            if self._work_thread.is_alive():
                return
        if hasattr(self._work_thread, 'join'):
            self._work_thread.join()
        self._backend_loop_timer = time.time() + 0.5

        self._work_thread = threading.Thread(target=self._be_tcp_client_rx, name=self._work_thread_name)
        self._work_thread.start()

    def _be_tcp_client_tx(self):
        """ AX25 RX > TCP-Client TX """
        if not self._is_running or self._is_error_limit():
            return False
        data = self._rx_data
        self._rx_data = bytearray()
        try:
            self._device.sendall(data)
            return True

        except Exception as ex:
            logger.error(f"Pipe ({self._backend_typ}): connect to {fmt_addr(self._pipe_cfg.get('pipe_be_address', ('', 0)))} failed: {ex}")
            self.e_count = 10
            self._tx_data += ' # Pipe Error: Connection Error\r'.encode(self._parm_txt_encoder, 'ignore')
            self.close_pipe(disco_ax25=True)
            return False

    def _be_tcp_client_rx(self):
        """ TCP-Client RX > AX25 TX """
        if not self._is_running or self._is_error_limit():
            return
        try:
            data = self._device.recv(4096)
            if not data:
                logger.info(f"Pipe ({self._backend_typ}): Connection closed by Server !!")
                self.e_count = 10
                self.close_pipe(disco_ax25=True)
                return
            self._tx_data += data
            return
        except socket.timeout:
            return
        except Exception as ex:
            logger.error(f"Pipe ({self._backend_typ}): connect to {fmt_addr(self._pipe_cfg.get('pipe_be_address', ('', 0)))} failed: {ex}")
            self._is_running = False
            self.e_count = 10
            self._tx_data += ' # Pipe Error: Connection Error to Server\r'.encode(self._parm_txt_encoder, 'ignore')
            self.close_pipe(disco_ax25=True)
            return

    # ====================================================================
    # Pipe <> Serial
    def _be_serial_init(self):
        ser_port, ser_baud = self._pipe_cfg.get('pipe_be_address', ('', 0))
        send_at_init       = self._pipe_cfg.get('pipe_be_send_at_init', '')
        flush_rx_at_init   = self._pipe_cfg.get('pipe_be_flush_rx_at_init', False)

        if not all((ser_port, ser_baud)):
            logger.error(f"Pipe ({self._backend_typ}): no serial port or baud rate configured "
                         f"(port={ser_port!r}, baud={ser_baud!r})")
            raise AttributeError
        try:
            # pyserial is optional (PRIO 26 F5): only the serial backend needs it, the core starts without
            import serial
        except ImportError:
            logger.error(f"Pipe ({self._backend_typ}): pyserial not installed, serial backend not available "
                         f"(pip install pyserial)")
            raise
        try:
            self._device = serial.Serial(
                ser_port,
                ser_baud,
                timeout=0.4
            )
        except Exception as ex:
            logger.error(f"Pipe ({self._backend_typ}): serial init failed (port={ser_port!r}, baud={ser_baud!r}): {ex}")
            raise ex

        if flush_rx_at_init:
            self._device.flush()

        self._is_running = True
        if send_at_init:
            self._rx_data += send_at_init.encode(self._parm_txt_encoder, 'ignore')
            self._be_serial_tx()

    """
    def _be_serial_reinit(self):
        if self._is_error_limit():
            if self._is_running or self._connection:
                self.close_pipe(disco_ax25=True)
            return False
        logger.info(f"Pipe ({self._backend_typ}): reconnecting to serial device")
        self.close_pipe(wait=True)
        try:
            self._be_serial_init()
            self.e_count = 0
            return True
        except Exception as ex:
            logger.error(f"Pipe ({self._backend_typ}): serial device connect failed ({self._pipe_cfg.get('pipe_be_address', ('', 0))}): {ex}")
            self._tx_data += ' # Pipe Error: Connection Error\r'.encode(self._parm_txt_encoder, 'ignore')
            self.e_count = 10
            self.close_pipe(disco_ax25=True)
            return False
    """

    def _be_serial_cron(self):
        if self._is_error_limit():
            self.close_pipe(disco_ax25=True)
            self._backend_loop_timer = time.time() + 5
            return

        if hasattr(self._work_thread, 'is_alive'):
            if self._work_thread.is_alive():
                return
        if hasattr(self._work_thread, 'join'):
            self._work_thread.join()
        self._backend_loop_timer = time.time() + 0.5

        self._work_thread = threading.Thread(target=self._be_serial_rx, name=self._work_thread_name)
        self._work_thread.start()

    def _be_serial_tx(self):
        """ AX25 RX > Serial TX """
        run_timer = time.time()
        if not self._is_running or self._is_error_limit():
            return False
        data = self._rx_data
        self._rx_data = bytearray()
        try:
            self._device.write(data)
            logger.debug(f"Pipe ({self._backend_typ}) Runtime TX: {round((time.time() - run_timer), 2)} Sec.")
            return True

        except Exception as ex:
            logger.error(f"Pipe ({self._backend_typ}): serial device write failed: {ex}")
            self.e_count = 10
            self._tx_data += ' # Pipe Error: Connection Error\r'.encode(self._parm_txt_encoder, 'ignore')
            self.close_pipe(disco_ax25=True)
            return False

    def _be_serial_rx(self):
        """ Serial Device RX > AX25 TX """
        if not self._is_running or self._is_error_limit():
            return
        while self._is_running and not self._is_error_limit():
            try:
                data = self._device.read()
                if not data:
                    return
                self._tx_data += data
            except Exception as ex:
                logger.error(f"Pipe ({self._backend_typ}): serial device read failed: {ex}")
                self._is_running = False
                self.e_count = 10
                self._tx_data += ' # Pipe Error: Connection Error to Server\r'.encode(self._parm_txt_encoder, 'ignore')
                self.close_pipe(disco_ax25=True)
                return

    ################################################
    # End
    def close_pipe(self, wait=False, disco_ax25=False):
        logger.info("Closing Pipe")
        if self._connection:
            self._tx_Proto()
        try:
            self._device.settimeout(0.1)
        except AttributeError:
            pass
        except Exception as ex:
            logger.warning(f"Pipe: error while closing: {ex!r}")
        self._is_running = False
        # each resource on its own: a missing TCP client must not leave the server socket or
        # the serial device open ("Address in use" / port busy at the next init)
        _close_quiet(self._tcp_connection, shut=True)
        _close_quiet(self._device, shut=True)
        if disco_ax25:
            if hasattr(self._connection, 'conn_disco'):
                self._connection.conn_disco()
        if not wait:
            return
        if not hasattr(self._work_thread, 'is_alive'):
            return
        while self._work_thread.is_alive():
            logger.info("Waiting for Pipe Thread to be closed")
            self._work_thread.join(timeout=0.3)

    ################################################
    # Geta
    def get_cfg_fm_pipe(self):
        return self._pipe_cfg

    def get_pipe_connection(self):
        return self._connection

    def get_pipe_uid(self):
        return self._uid

    def get_tx_data(self, del_buffer=True):
        if del_buffer:
            data = bytes(self._tx_data)
            self._tx_data = bytearray()
            return data
        return bytes(self._tx_data)

    def get_thread(self):
        return self._work_thread

    @property
    def is_running(self) -> bool:
        """ backend open and working (PipeManager.status) """
        return bool(self._is_running)

    def is_error(self):
        return self._is_error_limit()