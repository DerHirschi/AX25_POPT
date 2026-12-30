import errno
import ipaddress
import logging
import socket
import struct
import sys
import threading
import time

from ax25 import crc_x25
from ax25.ax25Error import AX25DeviceFAIL, MCastInitError, AX25DeviceERROR, log_device_fail, log_close_error, fmt_addr
from ax25.ax25Error import fmt_bind   # KOORDINATION>CORE-244: own bind address, loopback plain
from ax25.ax25_l2.ax25Kiss import Kiss
from .ax25Port import AX25Port
from .ax25Port_Classes import RxBuf
from .device_reopen import DeviceReopenMixin
from .mcast.hosts import HostCache
from .axip_watch import AxipWatch
from .axip_dupe import AxipIDupeFilter, AXIP_I_DUPE_DEFAULT_S, i_frame_poll, sabm_frame
from .port_limits import PORT_LIMITS
from cfg.logger_config import logger
from cfg.log_helpers import log_throttled
from fnc.socket_fnc import get_ip_by_hostname
from core.security import get_security

AXIP_RX_SIZE = 800      # recvfrom() buffer; a datagram of this size was probably truncated
# PRIO 44: ICMP errors of the UDP socket (Linux ip(7): IP_RECVERR, read with recvmsg(MSG_ERRQUEUE))
IP_RECVERR = getattr(socket, 'IP_RECVERR', 11)
MSG_ERRQUEUE = getattr(socket, 'MSG_ERRQUEUE', 0x2000)
SO_EE_ORIGIN_ICMP = 2
ICMP_DEST_UNREACH, ICMP_PORT_UNREACH = 3, 3
ERRQUEUE_MAX = 256      # entries read per error: until empty, they take room in the receive buffer (SECURITY>AX25-4)
RX_ERR_ROUNDS = 4       # recvfrom tries per _rx call when ICMP errors come first (SECURITY>AX25-4 SOLL-1)
# H1 (CLEANUP>AX25-4, KOORDINATION 21.12.; SECURITY>AX25-6): socket errors in three kinds.
# 1. AXIP_SOCKET_ERRNOS: our socket is broken (closed handle, device or bound address gone) -> device loss, the
#    port thread opens a new socket with backoff. The only kind that reopens at once.
# 2. AXIP_PATH_ERRNOS: about the path to one peer. With IP_RECVERR (Linux) every ICMP error of an earlier datagram
#    comes back like this in recvfrom and sendto (icmp_err_convert / icmpv6_err_convert: all codes are here), and
#    anyone who knows our port can forge one: never a reason to reopen (SECURITY>AX25-4/-6 MUSS-1). Also a network
#    gone for a while (ISP reconnect), a full send buffer, a firewall rule, a peer address unfit for this socket
#    (EINVAL, EAFNOSUPPORT, EDESTADDRREQ: a wrong DNS answer). The frame is dropped, L2 repeats it.
# 3. any other errno: dropped and counted like 2; only when no socket call has worked for AXIP_ERR_REOPEN_S while
#    such errors come, the socket counts as broken (safety net for errors not foreseen here, SECURITY>AX25-6 SOLL-1)
AXIP_SOCKET_ERRNOS = frozenset(getattr(errno, name) for name in (
    'EBADF', 'ENOTSOCK', 'ENODEV', 'ENXIO', 'ENOTCONN', 'EADDRNOTAVAIL', 'EFAULT')
    if hasattr(errno, name))
AXIP_PATH_ERRNOS = frozenset(getattr(errno, name) for name in (
    'ECONNREFUSED', 'ECONNRESET', 'EHOSTUNREACH', 'ENETUNREACH', 'EHOSTDOWN', 'ENETDOWN', 'ENONET', 'EPROTO',
    'EMSGSIZE', 'EPERM', 'EACCES', 'ENOBUFS', 'EAGAIN', 'EWOULDBLOCK', 'EINTR', 'ETIMEDOUT',
    'ENOPROTOOPT', 'EOPNOTSUPP', 'EINVAL', 'EAFNOSUPPORT', 'EDESTADDRREQ')
    if hasattr(errno, name))
AXIP_ERR_REOPEN_S = 60.0    # kind 3 only, with no working socket call in between: reopen after this
AXIP_BIND_CHECK_S = 30.0    # NIT-1 b: this often the port checks that its bound address is still one of this host
AXIP_DNS_PENDING_MAX = 8    # H1: host name lookups running in the background at a time (per port)


def axip_unwrap(datagram: bytes):
    """ One AXIP datagram (AX.25 frame + CRC-16/X.25, low byte first) -> (frame bytes, '') or (None, reason).
    reason: 'oversize' (>= AXIP_RX_SIZE, probably truncated), 'short' (no room for a CRC), 'crc_error'.
    Pure and Tk-free: the port (_rx_datagram) and the replay test (tests/axip_replay.py) use the same check """
    datagram = bytes(datagram or b'')
    if len(datagram) >= AXIP_RX_SIZE:
        return None, 'oversize'
    if len(datagram) < 3:
        return None, 'short'
    pack = datagram[:-2]
    crc = datagram[-2] | (datagram[-1] << 8)
    if crc_x25(pack) != crc:
        return None, 'crc_error'
    return pack, ''


def _err_kind(ex: OSError) -> str:
    """ H1: 'socket' (ours is broken), 'path' (about one peer) or 'other' (see AXIP_SOCKET_ERRNOS) """
    # the classes first: Windows reports WSA codes, and stand-ins raise them without errno
    if isinstance(ex, (BlockingIOError, InterruptedError, socket.timeout, ConnectionRefusedError,
                       ConnectionResetError)) or ex.errno in AXIP_PATH_ERRNOS:
        return 'path'
    if ex.errno in AXIP_SOCKET_ERRNOS:
        return 'socket'
    return 'other'


class AXIP(DeviceReopenMixin, AX25Port):
    """ H1 (CLEANUP>AX25-4): device restart like KISS TCP (device_reopen.py). Before: a send error ran init()
    inline; a failing bind there closed the port for good (close_device -> loop flag off, AXIP had no restart) -
    after the nightly ISP reconnect the port stayed off until a manual reinit. And _rx swallowed every OSError: a
    broken socket left the port deaf while it seemed to run. Now: a broken socket (AXIP_SOCKET_ERRNOS) in RX or
    TX is a device loss -> backoff 1-2-5-10-30 s, reopen, links stay; errors about the path to a peer
    (AXIP_PATH_ERRNOS, every ICMP) never reopen (SECURITY>AX25-4/-6 MUSS-1); others only after AXIP_ERR_REOPEN_S
    without a working socket call. A first open at start that fails restarts the same way (_start_failed). """

    def __init__(self, port_id: int, port_handler):
        super().__init__(port_id, port_handler)
        self.tnc_protocol = Kiss(self._port_cfg)
        self._axip_watch = AxipWatch(self.port_id, logger,
                                     block=lambda: bool((self._port_cfg or {}).get('parm_axip_watch_block', False)),
                                     params=lambda: self._port_cfg, on_block=self._axip_block_event)
        try:
            self.init()
        except AX25DeviceFAIL:
            self._start_failed()
            log_device_fail(self)

    def init(self):

        if self._loop_is_running:
            # the configured host ('' = this host's address): resolved again on every open, the address may
            # have changed since (H1; before, the first result was kept and a later bind failed for ever)
            if not hasattr(self, '_axip_bind_host'):
                self._axip_bind_host = self._port_param[0]
            try:
                if not self._axip_bind_host:
                    self._port_param = socket.gethostbyname(socket.gethostname()), self._port_param[1]
            except OSError as e:
                self._init_failed(f"Port {self.port_id}: AXIP own address not found: {e}")
                raise AX25DeviceFAIL
            own_ipAddr = self._port_param[0]
            logger.info(f"Port {self.port_id}: AXIP init, UDP port {self._port_param[1]}")
            logger.debug(f"Port {self.port_id}: AXIP bind {fmt_bind((own_ipAddr, self._port_param[1]))}")
            # sock_timeout = 0.1

            self.device = socket.socket(family=socket.AF_INET, type=socket.SOCK_DGRAM)
            # self.device.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self.device.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1024 * 1024)
            self.device.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 1024 * 1024)
            # self.device.settimeout(1)
            self.device.setblocking(False)  # Nicht-blockierend
            if self._axip_watch_on and sys.platform.startswith('linux'):
                try:
                    # PRIO 44: ICMP port unreachable of peers, also on this unconnected socket
                    self.device.setsockopt(socket.IPPROTO_IP, IP_RECVERR, 1)
                except OSError as e:
                    logger.debug(f"Port {self.port_id}: AXIP IP_RECVERR not set: {e}")
            try:
                self.device.bind(self._port_param)
            except Exception as e:
                # the socket only, never the loop flag: the port thread tries again with backoff (H1)
                self._init_failed(f"Port {self.port_id}: AXIP bind failed ({fmt_bind(self._port_param)}): {e}")
                self._close_handle(final=False)
                raise AX25DeviceFAIL

            self.device_is_running = True
            self._axip_bind_check_t = time.monotonic() + AXIP_BIND_CHECK_S     # the bind just worked
            self._axip_err_since = {}
            get_security().register_service('axip', proto='udp', port_id=self.port_id, local=self._port_param)
            # MCast (reopen: the server still has this port, set_mcast_port would refuse a second time)
            if self._port_cfg.get('parm_axip_Multicast', False) and not (
                    self._reopening and getattr(self, '_mcast_server', None) is not None):
                logger.info(f"Port {self.port_id}: AXIP port serves multicast")
                self._mcast_server = self._popt_handler.get_mcast_server()
                if hasattr(self._mcast_server, 'set_mcast_port'):
                    try:
                        self._mcast_server.set_mcast_port(self)
                        # line of the system schema even without events; port -1 like the mcast reports
                        get_security().register_service('mcast', proto='udp', port_id=-1, local=self._port_param)
                    except MCastInitError:
                        # e.g. a second AXIP port with the multicast flag: its frames must not reach the server
                        # (RX in ax25Port._process_rx_buf, TX in _tx_device -> mcast_tx)
                        self._mcast_server = None
                        logger.error(f"Port {self.port_id}: multicast server not set (already set or no port)")

    def close_device(self):
        """ the port is closed for good: loop flag off, socket closed """
        self._loop_is_running = False
        self._close_handle(final=True)

    def _close_handle(self, final=True):
        """ X3b/H1: the socket only (never the loop flag); any number of calls. close_popt and the port thread
        both close the port at shutdown: only the close of a running device logs at INFO (DEV-LOGS) """
        was_running = bool(getattr(self, 'device_is_running', False))
        device, self.device = getattr(self, 'device', None), None
        self.device_is_running = False
        if device is None:
            return
        try:
            device.close()
        except Exception as e:
            log_close_error(self.port_id, e)
        if not final:
            logger.debug(f"Port {self.port_id}: AXIP socket closed for a new one")
        elif was_running:
            logger.info(f"Port {self.port_id}: AXIP closed")
        else:
            logger.debug(f"Port {self.port_id}: AXIP closed again")

    @property
    def _axip_watch_on(self) -> bool:
        """ PRIO 44 switch; False also for a port object without its watch (stand-ins built with __new__) """
        if getattr(self, '_axip_watch', None) is None:
            return False
        return bool((getattr(self, '_port_cfg', None) or {}).get('parm_axip_watch', True))

    def _axip_rx_seen(self, ax25frame):
        if self._axip_watch_on and ax25frame.axip_add and ax25frame.axip_add[0]:
            self._axip_watch.rx(ax25frame.from_call.call_str, tuple(ax25frame.axip_add),
                                linked=self._axip_linked(ax25frame))

    def _axip_linked(self, ax25frame) -> bool:
        """ R46 SECURITY>AX25-41 MUSS-2a: the frame belongs to a running L2 link of this port (before L2 sees it):
        an I, RR, RNR or REJ on an established link whose N(R) acknowledges only frames we sent (V(S) or one not
        acknowledged yet). Makes a forged block harder, not impossible (N(R) modulo 8: at most 8 tries for who knows
        the calls of the link; residual risk see axip_watch). SABM(E), UI and frames of no link never count.
        Never raises """
        try:
            ctl = ax25frame.ctl_byte
            if ctl.flag not in ('I', 'RR', 'RNR', 'REJ'):
                return False
            conn = (getattr(self, 'connections', None) or {}).get(str(ax25frame.addr_uid))
            if conn is None or getattr(conn, 'l3_state_id', 0) < 5:
                return False
            nr = int(ctl.nr)
            return nr == int(conn.vs) or nr in conn.tx_buf_unACK
        except Exception:           # a stand-in conn or frame without these fields: not linked, never break RX
            return False

    @staticmethod
    def _axip_wants_answer(frame) -> bool:
        """ MUSS-1: only a frame that wants an answer starts an attempt of axip_watch: SABM(E), or an I, S, XID or
        TEST command with P. Never UI, UA, DM, DISC, FRMR or a response """
        ctl = getattr(frame, 'ctl_byte', None)
        flag = getattr(ctl, 'flag', '')
        if flag in ('SABM', 'SABME'):
            return True
        return bool(flag in ('I', 'RR', 'RNR', 'REJ', 'SREJ', 'XID', 'TEST') and getattr(ctl, 'pf', False)
                    and getattr(ctl, 'cmd', False))

    def _axip_block_event(self, ip, calls, what, dropped):
        """ SOLL-1: security event 'axip_block' (recorded only), address masked by the security system """
        get_security().report('axip', ip, 'axip_block', self.port_id, call=','.join(calls), what=what,
                              dropped=int(dropped))

    def _axip_i_copy(self, ax25frame, buf) -> bool:
        """ R43 AX25-52 (foreign_protocols_axip_agwpe.md 'I-frame duplicate filter'): True - the first copy of an
        I frame (no P) from the same address within parm_axip_i_dupe_s after a connection took it, dropped and
        counted. Otherwise an I frame without P gets the callback axip_i_taken for ax25Connection """
        try:
            low, high = PORT_LIMITS['parm_axip_i_dupe_s']
            window = min(high, max(low, float((self._port_cfg or {}).get('parm_axip_i_dupe_s',
                                                                        AXIP_I_DUPE_DEFAULT_S))))
        except (TypeError, ValueError):
            window = float(AXIP_I_DUPE_DEFAULT_S)
        dupes = self.__dict__.get('_axip_i_dupes')
        if dupes is None:
            dupes = self._axip_i_dupes = AxipIDupeFilter()
        raw = bytes(buf.raw_data or b'')
        address = getattr(buf, 'axip_add', None)
        is_i, poll = i_frame_poll(raw)      # the decoder reads every frame modulo 8: P from the raw octets
        if not is_i and sabm_frame(raw):
            is_i, poll = True, False        # AX-DUPE2: a SABM(E) that set up a running link counts like an I frame
        if not dupes.is_copy(address, raw, is_i, poll, window, time.monotonic(), frame=ax25frame):
            if is_i and window > 0:
                # PP AX25-58 MUSS 1: remembered only when a connection takes it as new (ax25Connection, V(R) moves);
                # a frame with P only for rule 3c (a repeat after T1 carries P)
                ax25frame.axip_i_taken = lambda on_copy=None: dupes.remember(address, raw, window, time.monotonic(),
                                                                             on_copy, store=not poll)
            return False
        log_throttled(logger, logging.DEBUG, ('axip_i_dupe', self.port_id),
                      f"Port {self.port_id}: AXIP copy of an I frame from {fmt_addr(getattr(buf, 'axip_add', None))} "
                      f"dropped ({dupes.dropped} so far)")
        return True

    def axip_rx_counters(self) -> dict:
        """ AXIP receive counters of the port (R43 AX25-52): i_dupes = I-frame copies dropped, repeating = times
        the filter went off for a peer that sends the same bytes as new data """
        dupes = self.__dict__.get('_axip_i_dupes')
        if dupes is None:
            return dict(i_dupes=0, repeating=0)
        return dict(i_dupes=dupes.dropped, repeating=dupes.repeating)

    def axip_unreachable(self, ip: str = '', call: str = '') -> bool:
        """ PRIO 44 block query for the router (DEV-NetRom, not used yet: NETROM>AX25-19): True only with the port
        key parm_axip_watch_block (off by default) and a peer reachable only after its own transmission for a while
        (axip_watch finding C). The block itself works in _tx_device (tx_allowed, R46 AX25-71) """
        return self._axip_watch_on and self._axip_watch.unreachable(ip=ip, call=call)

    def axip_watch_snapshot(self) -> list:
        return self._axip_watch.snapshot() if self._axip_watch_on else []

    def _axip_icmp_error(self):
        """ the socket reported an ICMP error (ECONNREFUSED on Linux with IP_RECVERR, WSAECONNRESET on Windows):
        find the address it belongs to and tell axip_watch; never raises """
        if not self._axip_watch_on:
            return
        if not sys.platform.startswith('linux'):
            self._axip_watch.count_icmp()       # Windows: no address, only counted (SECURITY>AX25-3 KANN-2)
            return
        for _n in range(ERRQUEUE_MAX):
            try:
                _data, ancdata, _flags, addr = self.device.recvmsg(1, 512, MSG_ERRQUEUE)
            except (BlockingIOError, InterruptedError):
                return
            except OSError as e:
                logger.debug(f"Port {self.port_id}: AXIP error queue: {e!r}")
                return
            for level, typ, cdata in ancdata:
                if level != socket.IPPROTO_IP or typ != IP_RECVERR or len(cdata) < 16:
                    continue
                ee_errno, origin, icmp_type, icmp_code = struct.unpack('=IBBB', cdata[:7])
                if ee_errno == errno.ECONNREFUSED or (origin, icmp_type, icmp_code) == \
                        (SO_EE_ORIGIN_ICMP, ICMP_DEST_UNREACH, ICMP_PORT_UNREACH):
                    self._axip_watch.unreachable_icmp(addr)

    def _rx(self):
        """ one datagram. ICMP errors reported first (ECONNREFUSED / WSAECONNRESET) are noted and the read goes on,
        up to RX_ERR_ROUNDS times in this call: a stream of (forged) ICMP does not starve the receive
        (SECURITY>AX25-4 SOLL-1; before: empty result, the datagram waited for the next call) """
        #self.port_w_dog = time.time()
        if self._axip_watch_on:
            self._axip_watch.cron()
        device = getattr(self, 'device', None)
        if device is None:
            raise AX25DeviceERROR('AXIP socket gone', self)
        if time.monotonic() >= getattr(self, '_axip_bind_check_t', 0.0):
            self._axip_bind_check()
        for _round in range(RX_ERR_ROUNDS):
            try:
                udp_recv = device.recvfrom(AXIP_RX_SIZE)
            except (BlockingIOError, InterruptedError):
                self._axip_sock_ok('RX')
                return RxBuf()  # Keine Daten verfügbar
            except OSError as e:
                # H1: a broken socket is a device loss, the port thread opens a new one. Before: logged and
                # swallowed, the port was deaf for good
                self._axip_sock_error(e, 'RX')
                # an earlier datagram of ours was refused (ICMP port unreachable etc.): not an error of this port
                self._axip_icmp_error()
                continue
            except Exception as e:
                log_throttled(logger, logging.ERROR, ('axip_rx', self.port_id),
                              f"Port {self.port_id}: AXIP RX failed: {e!r}")
                return RxBuf()
            self._axip_sock_ok('RX')
            return self._rx_datagram(udp_recv)
        return RxBuf()

    def _axip_sock_ok(self, where: str):
        """ a socket call worked: the safety net of this side starts again. RX and TX apart (SECURITY>AX25-7
        NIT-1 a): an empty receive buffer at every idle poll must not hide a send side that only fails """
        since = self.__dict__.get('_axip_err_since')
        if since:
            since.pop(where, None)

    def _axip_bind_check(self):
        """ SECURITY>AX25-7 NIT-1 b: the bound address is gone (fixed address after an ISP reconnect, a new
        DHCP lease): sendto then reports ENETUNREACH, a path error that never reopens - the port stayed on a dead
        address for good. A test bind to port 0 of the same address tells; gone -> device loss, the reopen
        (backoff) binds again and resolves an empty host again. Every AXIP_BIND_CHECK_S, never for the
        wildcard address """
        self._axip_bind_check_t = time.monotonic() + AXIP_BIND_CHECK_S
        host = str((getattr(self, '_port_param', None) or ('',))[0] or '')
        if not host or host == '0.0.0.0':
            return
        try:
            ipaddress.ip_address(host)
        except ValueError:
            return      # a host name: bind() would ask DNS here, in the port thread (SECURITY>AX25-12 NIT)
        probe = None
        try:
            probe = socket.socket(family=socket.AF_INET, type=socket.SOCK_DGRAM)
            probe.bind((host, 0))
        except OSError as e:
            if e.errno == errno.EADDRNOTAVAIL:
                raise AX25DeviceERROR(f'AXIP bound address {host} is no longer one of this host', self)
            logger.debug(f"Port {self.port_id}: AXIP bind check {host}: {e!r}")
        finally:
            if probe is not None:
                probe.close()

    def _axip_sock_error(self, ex: OSError, where: str):
        """ H1: raises AX25DeviceERROR for a broken socket (kind 'socket', or kind 'other' for AXIP_ERR_REOPEN_S
        without a working socket call); returns for errors about a peer (the caller drops the frame) """
        kind = _err_kind(ex)
        if kind == 'socket':
            raise AX25DeviceERROR(f'AXIP {where}: {ex!r}', self)
        if kind == 'other':
            now = time.monotonic()
            side = 'RX' if where == 'RX' else 'TX'
            sides = self.__dict__.setdefault('_axip_err_since', {})
            since = sides.setdefault(side, now)
            self.axip_other_errors = getattr(self, 'axip_other_errors', 0) + 1
            if now - since >= AXIP_ERR_REOPEN_S:
                sides.pop(side, None)
                raise AX25DeviceERROR(f'AXIP {where}: only errors for {now - since:.0f} s, last {ex!r}', self)
            log_throttled(logger, logging.WARNING, ('axip_other_err', self.port_id),
                          f"Port {self.port_id}: AXIP {where} error {ex!r}, frame dropped "
                          f"({self.axip_other_errors} so far)")

    def _rx_datagram(self, udp_recv):
        try:
            recv_buff = udp_recv[0]
            to_call_ip_addr = udp_recv[1]
            # Security: banned IPs are dropped before decoding (core/security)
            security = get_security()
            src_ip = to_call_ip_addr[0] if to_call_ip_addr else ''
            if not security.allow('axip', src_ip):
                return RxBuf()
            security.count('axip', src_ip, rx=len(recv_buff), port_id=self.port_id)
            pack, reason = axip_unwrap(recv_buff)
            if reason == 'oversize':
                security.report('axip', src_ip, 'oversize', port_id=self.port_id, size=len(recv_buff))
                return RxBuf()
            ret = RxBuf()
            ret.axip_add = to_call_ip_addr
            if pack is not None:
                ret.raw_data = pack
                ret.kiss_frame = b''
            else:
                # 'short' counted as a CRC error, as before (no room for a CRC)
                security.report('axip', src_ip, 'crc_error', port_id=self.port_id, size=len(recv_buff))
            return ret
        except Exception as e:
            log_throttled(logger, logging.ERROR, ('axip_rx', self.port_id),
                          f"Port {self.port_id}: AXIP RX failed: {e!r}")
            return RxBuf()

    def _tx_device(self, frame, tnc_channel=0, multicast=True):
        mcast_server = getattr(self, '_mcast_server', None)
        if multicast and mcast_server is not None and hasattr(mcast_server, 'mcast_tx'):
            # MCast channels with 'own station/RX echo' get a copy (DEV-Multicast, question 6); never raises,
            # returns at once if no channel has the option. Forwarded member frames come with multicast=False.
            mcast_server.mcast_tx(ax25frame=frame)
        if not hasattr(frame, 'axip_add'):
            return
        if not frame.axip_add:
            return
        if frame.axip_add == ('', 0):
            return
        axip_add = self._axip_resolve(frame.axip_add[0])
        if not axip_add:
            return
        frame.axip_add = (axip_add, int(frame.axip_add[1]))
        # Security: never send to a banned IP (user decision 5)
        security = get_security()
        if not security.allow_tx('axip', axip_add):
            return
        # R46 AX25-71: optional block of a peer reachable only after its own transmission (off by default)
        if self._axip_watch_on and not self._axip_watch.tx_allowed(frame.axip_add):
            return
        ###################################
        # CRC
        calc_crc = crc_x25(frame.data_bytes)
        calc_crc = bytes.fromhex(hex(calc_crc)[2:].zfill(4))[::-1]
        ###################################
        device = getattr(self, 'device', None)
        if device is None:
            return      # H1: the port thread opens a new socket (backoff); the frame is dropped, L2 repeats it
        try:
            try:
                device.sendto(frame.data_bytes + calc_crc, frame.axip_add)
            except OSError as e:
                self._axip_sock_error(e, f'TX to {fmt_addr(frame.axip_add)}')
                # PRIO 44: the pending ICMP error of an earlier datagram, not of this one: note it, send again
                self._axip_icmp_error()
                try:
                    device.sendto(frame.data_bytes + calc_crc, frame.axip_add)
                except OSError as e2:
                    self._axip_sock_error(e2, f'TX to {fmt_addr(frame.axip_add)}')
                    # refused again (more ICMP came in between, network gone for a while): never a fault of this
                    # socket, so no reopen - anyone who knows our port can forge ICMP (SECURITY>AX25-4 MUSS-1).
                    # The frame is dropped, L2 sends it again
                    self._axip_icmp_error()
                    self.axip_tx_refused = getattr(self, 'axip_tx_refused', 0) + 1
                    log_throttled(logger, logging.INFO, ('axip_tx_refused', self.port_id),
                                  f"Port {self.port_id}: AXIP TX to {fmt_addr(frame.axip_add)} dropped "
                                  f"({errno.errorcode.get(e2.errno, e2.errno)}, {self.axip_tx_refused} so far)")
                    return
            self._axip_sock_ok('TX')
            security.count('axip', axip_add, tx=len(frame.data_bytes) + 2, port_id=self.port_id)
            if self._axip_watch_on:
                self._axip_watch.tx(tuple(frame.axip_add), wants_answer=self._axip_wants_answer(frame))
        except TypeError as e:
            logger.error(f"Port {self.port_id}: AXIP TX to {fmt_addr(frame.axip_add)} failed: {e!r}")
            logger.debug(f"Port {self.port_id}: AXIP TX frame {frame.data_bytes + calc_crc!r}")

    def _axip_resolve(self, host) -> str:
        """ H1 (KOORDINATION 21.12.): IP for a peer host name without blocking the port thread. Before: a DNS
        lookup per frame in _tx_device (the port thread also reads RX), with a slow or dead resolver every frame
        stopped the port for seconds. Now cached (HostCache: 300 s, failures 60 s; IP literals as they are). Not
        cached yet: the lookup runs in a background thread and this frame is dropped ('' ), L2 repeats it """
        hosts = self.__dict__.get('_axip_hosts')
        if hosts is None:
            # the module name at call time: tests patch get_ip_by_hostname
            hosts = self._axip_hosts = HostCache(lambda name: get_ip_by_hostname(name))
            self._axip_dns_pending = set()
            self._axip_dns_lock = threading.Lock()
        ip = hosts.peek(host)
        if ip is not None:
            return ip
        host = str(host)
        with self._axip_dns_lock:
            if host in self._axip_dns_pending or len(self._axip_dns_pending) >= AXIP_DNS_PENDING_MAX:
                return ''
            self._axip_dns_pending.add(host)

        def lookup():
            try:
                ip_found = hosts.resolve(host)
                if not ip_found:
                    log_throttled(logger, logging.INFO, ('axip_dns', self.port_id, host),
                                  f"Port {self.port_id}: AXIP host {host} not found, frames to it are dropped")
            finally:
                with self._axip_dns_lock:
                    self._axip_dns_pending.discard(host)
        logger.debug(f"Port {self.port_id}: AXIP host {host}: lookup started, frame dropped until known")
        threading.Thread(target=lookup, name=f'axip-dns-{self.port_id}', daemon=True).start()
        return ''

    def tx_multicast(self, frame):
        try:
            self._tx_device(frame, multicast=False)
        except AX25DeviceERROR as e:
            if self._reconnect_enabled():
                # H1: the port thread opens a new socket; the multicast server keeps this port (before: port
                # closed for good, multicast stopped)
                self._note_device_lost(e, 'TX')
                return
            logger.error(f"Port {self.port_id}: multicast TX failed: {e}")
            self.close()
            raise e
    """
    def clean_anti_spam(self):
        for k in list(self.axip_anti_spam.keys()):
            if self.axip_anti_spam[k][1] < time.time():
                del self.axip_anti_spam[k]
    """
