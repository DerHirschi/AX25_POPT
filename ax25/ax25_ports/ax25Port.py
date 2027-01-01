import datetime
import logging
import select
import threading
import time
from types import SimpleNamespace
from typing import Optional
from collections import deque

from ax25.ax25_ports.ax25Port_Classes import (RxBuf, DEVICE_RUNNING, DEVICE_RECONNECTING, DEVICE_FAILED,
                                             DEVICE_CLOSED)
from ax25.ax25_ports.ax25Port_MultiCH_TNC import MultiChannelTNC
from ax25.ax25_ports import port_events

from ax25.ax25_l3.ax25Digi import AX25DigiConnection, tx_port_rule, digi_ssids
from ax25.ax25_l3.ax25Connection import AX25Conn
from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_l2.ax25_path import collapse_adjacent, duplicate_digi, repeated_by_us
from ax25.ax25_l3.rnr_courtesy import NO_COURTESY_PORT_TYPES, STATES as COURTESY_STATES, counts_for, frame_is_ours
from cfg.popt_config import POPT_CFG
from cfg.logger_config import logger, LOG_BOOK
from cfg.log_helpers import Throttle, log_ctx, log_throttled, fmt_hex
from classes.CLbuffers import ListBuffer
from fnc.ax25_fnc import reverse_uid, is_digipeated_pre_digi
from ax25.ax25Error import AX25EncodingERROR, AX25DecodingERROR, AX25DeviceERROR, AX25DeviceFAIL, log_device_fail
from ax25.ax25_ports.port_limits import RX_WAIT_BYPASS_MODES, KISS_DEFAULTS
from core.security import get_security
from core.ext_process import tx_lock
from ax25.ax25_ports.dama_master import DamaMasterPortMixin
from ax25.ax25_ports.dama_slave import DamaSlavePortMixin
from ax25.ax25_ports import port_reconfig
from ax25.ax25_ports.port_group import (PortGroup, estimate_airtime, port_tx_fec, RX_NEW, RX_COPY, GROUP_CHANGE_LOCK,
                                        HAND_BACK_CHECK_S)

GROUP_RX_QUEUE_MAX = 2000   # frames from other members waiting for the primary's thread
TXLOCK_HOLD_MAX = 200       # P182 A: frames the TX lock holds back per port at most (the oldest goes first)
UI_GATEWAY_DUPE_S = 30.0       # UI gateway (PRIO 9 L3 (2)): the same frame to the same port once in this time
UI_GATEWAY_DUPE_MAX = 512
_ui_gateway_seen = {}
_ui_gateway_lock = threading.Lock()


def _ui_gateway_first(from_call: str, to_call: str, payload: bytes, port_id: int) -> bool:
    """ True: not sent to that port in the last UI_GATEWAY_DUPE_S (all ports share it: a beacon heard on two
    ports goes out once); bounded table """
    now = time.monotonic()
    key = (from_call, to_call, hash(payload), port_id)
    with _ui_gateway_lock:
        if len(_ui_gateway_seen) >= UI_GATEWAY_DUPE_MAX:
            for old_key in [k for k, t in _ui_gateway_seen.items() if now - t > UI_GATEWAY_DUPE_S]:
                del _ui_gateway_seen[old_key]
            if len(_ui_gateway_seen) >= UI_GATEWAY_DUPE_MAX:
                _ui_gateway_seen.clear()
        last = _ui_gateway_seen.get(key)
        if last is not None and now - last < UI_GATEWAY_DUPE_S:
            return False
        _ui_gateway_seen[key] = now
        return True


LOOP_SLEEP_S = 0.001       # port loop pause while frames come and go
LOOP_IDLE_ROUNDS = 50      # after this many rounds without RX/TX ...
LOOP_IDLE_SLEEP_S = 0.01   # ... the pause grows: idle CPU of a port 6 % -> ~1 % (CLEANUP>AX25-2)
RX_POLL_S = 0.02          # R29: a driver read blocks at most this long; before 0.2 s (TCP) / 0.4 s (serial)
                          # held back every TX that became due meanwhile (answers 200 ms late, TESTBBS R28)
LOOP_ERROR_MAX = 100         # unexpected errors in a row: the port loop gives up and closes the port (D1) ...
LOOP_ERROR_WINDOW_S = 10.0   # ... once the row also lasts this long (R24a: 100 rounds took only 0.1-1 s)
DIGI_BLOCK_LOG_S = 60.0      # log book line for a blocked UI caller at most once per port, call and minute
DIGI_TXD_FACTOR = 4          # digi wait after RX = parm_TXD x factor (port key parm_digi_TXD_factor, D4)
DIGI_MAX_VIAS = 8            # AX.25: at most 8 repeaters in the address field (digi_cfg 'max_vias', D3)
LOOP_FAIL_RESET_S = 300.0     # M2: a loop failure within this time after the last one starts the backoff further on
RECONNECT_LOG_S = 3600.0      # M2 (CORE>TNC-8, Koordination): long restarts log a line per state change, then once an hour
LOOP_FAIL_LOG_S = RECONNECT_LOG_S   # ... also for a loop that keeps failing (one WARNING per port and hour)
_LOOP_FAIL_LOG = Throttle(LOOP_FAIL_LOG_S)
_RECONNECT_LOG = Throttle(RECONNECT_LOG_S)
RECONNECT_BACKOFF_S = (1, 2, 5, 10, 30)   # X3b: wait before restart attempt 1, 2, ... (capped: parm_dev_backoff_max)
RECONNECT_TICK_S    = 0.5                 # X3b: in the backoff, D6 jobs and the watchdog at least this often
GROUP_MON_MAX      = 10000  # port group monitor entries kept until a window takes them
GROUP_MON_SLACK    = 500    # trimmed in steps (no copy of the whole list per frame, B10)
# PRIO 76 U0 (channel quiet): ports without a shared radio channel are always quiet
QUIET_FREE_PORT_TYPES = ('AXIP', 'TELNET', 'INTERN')
# never quiet (AX25>PRP-1): these ports do not see the radio channel they stand for (TNC2-EMU bridge carries no
# AX.25 frames of its own, mesh ports are not AX.25 radio) - the timestamp would say "quiet" on a busy channel
NEVER_QUIET_PORT_TYPES = ('TNC2-EMU', 'MESHTASTIC', 'MESHCORE')
QUIET_OWN_CALLS_S     = 10.0   # own station calls re-read at most this often (port thread, per frame)

# TNN link state names (as in the TNN link list); PoPT state S<n> = TNN state n-1 (same order, DL/TNN state table)
_TNN_STATE_NAMES = {
    1: 'DSC', 2: 'SET', 3: 'FMR', 4: 'DRQ', 5: 'IXF', 6: 'REJ', 7: 'WAK', 8: 'DBS',
    9: 'RBS', 10: 'BBS', 11: 'WDB', 12: 'WRB', 13: 'WBB', 14: 'RDB', 15: 'RRB', 16: 'RBB',
}


def digi_txd_ms(port_cfg: dict) -> float:
    """ Wait of the digi after each reception: parm_TXD x parm_digi_TXD_factor (before: always x 4) """
    from ax25.ax25_ports.port_limits import PORT_LIMITS
    low, high = PORT_LIMITS['parm_digi_TXD_factor']
    try:
        factor = min(high, max(low, float(port_cfg.get('parm_digi_TXD_factor', DIGI_TXD_FACTOR))))
    except (TypeError, ValueError):
        factor = DIGI_TXD_FACTOR
    try:
        txd = float(port_cfg.get('parm_TXD', 400))
    except (TypeError, ValueError):
        txd = 400.0
    return txd * factor


_POLL_MASK = getattr(select, 'POLLIN', 1) | getattr(select, 'POLLPRI', 2) | getattr(select, 'POLLERR', 8) \
             | getattr(select, 'POLLHUP', 16)


def wait_readable(sock, timeout: float = RX_POLL_S) -> bool:
    """ R29: True when the socket has something to read (data, EOF or an error, recv tells). Waits at most
        `timeout`; the socket's own timeout stays for connect and send. Raises on a closed socket.
        poll() where there is one (Linux, macOS): select() fails for a descriptor >= FD_SETSIZE (1024), with
        many open sockets (Telnet, web, MCast) every read would count as a device error. Windows: select()
        (there the limit is the number of sockets per call, not their value) """
    if hasattr(select, 'poll'):
        poller = select.poll()
        poller.register(sock, _POLL_MASK)
        return bool(poller.poll(max(0, int(timeout * 1000))))
    return bool(select.select([sock], [], [], timeout)[0])



# N174 R1: keys of the port config a monitor frame carries as 'port_conf' (readers: gui/guiMain/mon_format.py,
# gui/station_monitor/model.py, bbs/bbs_passive_fwd.py listen_port)
MON_PORT_KEYS = ('parm_PortNr', 'parm_PortName', 'parm_PortTyp', 'parm_axip_Multicast')

class AX25Port(DamaSlavePortMixin, DamaMasterPortMixin):
    # P182 A (core/ext_process/tx_lock): frames the TX lock between ports holds back, None until the first one -
    # without a rule the TX path reads only tx_lock.ACTIVE and this name (no lock, no queue; DIREWOLF>CORE-17)
    _txlock_hold = None
    _txlock_ids = None              # ('txlock', n) of the held frames (frame.tx_frame_id): is_frame_pending
    _txlock_seq = None
    supports_reconnect = False      # X3b: the driver can reopen its device after a loss (_device_reopen)

    def __init__(self, port_id: int, popt_handler):
        self._logTag = f"Port {port_id}: "
        #self.port_w_dog = time.time()   # Debuging
        self._popt_handler              = popt_handler
        self._loop_watchdog             = time.time()
        self._loop_is_running           = bool(self._popt_handler.is_running)
        self.ende                       = False
        self.device                     = None
        self.device_is_running          = False
        # X3b: device loss and restart (device_state, device_status())
        self._device_state              = ''        # '' = from device_is_running; DEVICE_RECONNECTING/_FAILED
        self._device_lost               = False
        self._device_down_t             = 0.0
        self._close_req                 = threading.Event()
        self._reconnect_asap            = False     # reconnect_now(): next attempt without waiting
        self.device_error               = ''
        self.device_retries             = 0
        self.device_next_try            = 0.0       # time.monotonic() of the next attempt, 0: none
        ############
        self._tnc_emu_connection        = None
        self._tnc_emu_client_address    = None
        ############
        # CONFIG
        self._port_cfg = dict(POPT_CFG.get_port_CFG_fm_id(port_id))
        if not self._port_cfg:
            logger.error(f"{self._logTag}No Config !!!")
            raise AX25DeviceFAIL(self)

        self._port_param     = self._port_cfg.get('parm_PortParm', ('', 0))
        self.portname        = self._port_cfg.get('parm_PortName', '')
        self.port_typ        = self._port_cfg.get('parm_PortTyp', '')
        self.port_id         = self._port_cfg.get('parm_PortNr', -1)
        self.tnc_channel     = self._port_cfg.get('parm_kiss_channel', 0)
        # =============================================================
        self._TXD = time.monotonic()      # internal TXD on the monotonic clock: a wall clock step can not mute the port
        # PRIO 76 U0: last frame heard on the channel that is not one of ours (monotonic). Starts at "now":
        # before the port ran nothing is known, so the channel counts as busy until the quiet time passed
        self._heard_foreign   = time.monotonic()
        self._quiet_own_calls = (0.0, frozenset())     # (read at, own station calls)
        # CONFIG ENDE
        #############
        """ KISS / AGWPE - TNC Protocol """
        self.tnc_protocol = None
        """ DIGI """
        # self.digi_calls = self._port_cfg.parm_Digi_calls
        self._parm_digi_TXD = digi_txd_ms(self._port_cfg)
        self._digi_TXD      = time.monotonic()
        self._digi_buf      = ListBuffer()     # RX/TX
        self._digi_frames   = {'rx': 0, 'tx': 0, 'ui': 0,      # digi_snapshot(): frames into / out of the digi buffer
                               'blocked': 0, 'vias': 0, 'dupe': 0, 'no_port': 0,    # not repeated (D5)
                               'ui_mh_drop': 0, 'foreign_ssid': 0,                  # R46 S1
                               'other_port': 0, 'busy': 0}                          # R46 S2, S5, L3
        self._digi_ui_seen  = {}                                # UI duplicate window (D5): key -> time
        """ """
        self._digi_connections  = {}
        self._unProto_buf       = ListBuffer() # TX
        self._ui_endpoints      = ()            # UI pipe endpoints (S3): a tuple, replaced under the lock
        self._ui_ep_lock        = threading.Lock()
        self.connections        = {}
        #############
        # VARS
        self._mh                = self._popt_handler.get_MH
        #############
        """ Multi Channel TNC/KISS """
        self.multi_ch_tnc = MultiChannelTNC(self, self._popt_handler)
        # API
        self.is_multi_ch_tnc    = lambda : self.multi_ch_tnc.is_multi_ch_tnc
        self.is_multi_ch_master = lambda : not self.multi_ch_tnc.is_multi_ch_slave
        self.is_multi_ch_slave  = lambda : self.multi_ch_tnc.is_multi_ch_slave
        """ Dual Port """
        self.dualPort_primaryPort   = None
        self.dualPort_secondaryPort = None
        self.dualPort_cfg           = {}   # group cfg + old keys primary_port_id/secondary_port_id (monitor, MH)
        # Port group (N members, ax25/ax25_ports/port_group.py): filters and fixed TX lock
        self.port_group             = None
        self.portGroup_ports        = {}   # {port_id: port} of all members, shared by the members
        self._group_hold            = deque()   # frames this member may not send yet (TX lock)
        # sending through this member and its hold queue: one thread at a time (review R16 S2/S3)
        self._group_tx_lock         = threading.RLock()
        # Primary: new frames received by other members; L2 work only in the primary's thread (B4)
        self._group_rx_queue        = deque(maxlen=GROUP_RX_QUEUE_MAX)
        self._disco_requests        = deque()   # (conn, hard) from other threads, done in the port loop
        # D6 (S7): jobs for links of this port from other threads (digi on another port, NET/ROM, shutdown)
        self._conn_tasks            = deque()   # (conn, fn, args, key), done in the port loop
        self._conn_task_keys        = set()     # (id(conn), key) of pending jobs: one per kind and link
        self._conn_task_lock        = threading.Lock()
        self._loop_thread           = None      # thread of _port_loop (slaves: the master's)
        self.dualPort_monitor_buf   = []   # Prim: [[prim entry, other entry], ...]; under dualPort_monitor_lock
        self.dualPort_monitor_lock  = threading.Lock()
        """ MCast Server """
        self._mcast_server          = None
        """ Block incoming Connections """
        # Blocking incoming connection until PoPT Init is Done...
        self._block_incoming_conn   = 1     # 0 = no_blocking, 1 = ignore, 2 = reject, 3 = reject w msg.
        # DAMA slave (PLAN_PROTOKOLL P7, ax25/ax25_ports/dama_slave.py): off unless parm_dama_slave_mode is set
        self._dama_init(own_calls=lambda: POPT_CFG.get_stationCalls_fm_port(self.port_id))
        # DAMA master (PLAN_PROTOKOLL P11b, ax25/ax25_ports/dama_master.py): off unless parm_dama_master
        self._dama_master_init()
        ##############
        # AXIP VARs
        # self.axip_anti_spam = {}
        # Port profile: one INFO line; the device parameter (may hold a host/IP) only at DEBUG
        logger.info(f"{log_ctx(self.port_id, self.portname)} init, {self._port_profile()}")
        logger.debug(f"{log_ctx(self.port_id, self.portname)} parameter {self._port_cfg.get('parm_PortParm', None)}")

    def _port_profile(self) -> str:
        """ 'type=KISSSER, kiss txd=30 pers=80 slot=40 tail=15 duplex=0, tnc_ch=1 master' """
        cfg = self._port_cfg
        text = f"type={self.port_typ}"
        if cfg.get('parm_kiss_is_on', True):
            val = {key: cfg.get(key, default) for key, default in KISS_DEFAULTS.items()}
            text += (f", kiss txd={val['parm_kiss_TXD']} pers={val['parm_kiss_Pers']}"
                     f" slot={val['parm_kiss_Slot']} tail={val['parm_kiss_Tail']}"
                     f" duplex={val['parm_kiss_F_Duplex']}")
        else:
            text += ", kiss off"
        if self.is_multi_ch_tnc():
            text += f", tnc_ch={self.tnc_channel}"
            if self.is_multi_ch_master():
                text += " master"
            elif self.is_multi_ch_slave():
                text += f" slave of port {cfg.get('parm_kiss_multi_master', 0)}"
        return text

    # ====================================
    @property
    def popt_handler(self):
        return self._popt_handler

    # ====================================
    def init(self):
        pass

    def set_kiss_parm(self):
        pass

    def close_device(self):
        pass

    # ------------------------------------------------------------------ settings (PRIO 157)
    RECONFIGURE_EXTRA_LIVE = frozenset()    # keys a port type takes over live beyond port_reconfig.LIVE_KEYS
    last_reconfig = None                    # {key: class} of the last reconfigure() (port_reconfig)

    def busy_calls(self) -> set:
        """ own calls (with and without SSID, upper case) running links of this port use """
        ret = set()
        for conn in list((getattr(self, 'connections', None) or {}).values()):
            call = str(getattr(conn, 'my_call_str', '') or '').upper()
            if call:
                ret.update((call, call.split('-')[0]))
        return ret

    def reconfigure(self, new_cfg: dict) -> str:
        """ PRIO 157: saved settings -> the running port without a restart where the keys allow it
        (ax25/ax25_ports/port_reconfig.py). PortManager.apply_port_cfg contract: Tk thread, never blocks, no I/O.
        'new_object': other port type. 'reopen': a key needs a restart - nothing is changed then.
        'live': the port runs on new_cfg (dict swap: keys read at use time follow), cached values are refreshed;
        running links keep their own copy (NEW_CONN keys reach only new links). last_reconfig holds the classes. """
        new_cfg = dict(new_cfg or {})
        old_cfg = dict(self._port_cfg or {})
        if new_cfg.get('parm_PortTyp') != old_cfg.get('parm_PortTyp'):
            self.last_reconfig = {'parm_PortTyp': port_reconfig.RESTART}
            return 'new_object'
        classes = port_reconfig.classify(old_cfg, new_cfg, busy_calls=self.busy_calls(),
                                         extra_live=self.RECONFIGURE_EXTRA_LIVE)
        self.last_reconfig = classes
        if port_reconfig.RESTART in classes.values():
            return 'reopen'
        self._port_cfg = new_cfg
        self.portname = new_cfg.get('parm_PortName', self.portname)
        self._parm_digi_TXD = digi_txd_ms(new_cfg)
        if port_reconfig.STATION_CALLS in classes:
            self._own_calls_refresh(new_cfg)
        return 'live'

    def _own_calls_refresh(self, new_cfg: dict):
        """ the own calls changed: caches that hold them follow (quiet check, DAMA slave) """
        self._quiet_own_calls = (0.0, frozenset())        # re-read on the next frame
        dama = getattr(self, '_dama', None)
        if dama is not None:
            try:
                dama.set_cfg(dama.cfg, own_calls=list(new_cfg.get(port_reconfig.STATION_CALLS) or []))
            except Exception as ex:     # noqa: BLE001 - the DAMA slave keeps its old calls
                log_throttled(logger, logging.WARNING, ('reconf_dama_calls', self.port_id),
                              f"{self._logTag}DAMA slave own calls not refreshed: {ex!r}")

    def close(self):
        close_req = getattr(self, '_close_req', None)
        if close_req is not None:
            close_req.set()
        if (getattr(self, '_device_state', '') == DEVICE_RECONNECTING
                and getattr(self, '_loop_thread', None) is not threading.current_thread()):
            # X3b: in the backoff only flag and event; the port thread ends the wait at once and closes
            # the port itself (finally in port_tasker), never close_device() beside a running reopen
            self._loop_is_running = False
            return
        # first: the other members must see this port as not running (review R17 S-A)
        self._loop_is_running = False
        # a closing member leaves its port group; the others stay one group (review R16 M1)
        self._group_member_lost()
        self._txlock_drop('port closed', gone=True)     # P182 A: no lock survives a dead port
        # self.disco_all_conns()
        # if self._port_cfg.get('parm_axip_Multicast', False):
        if self._mcast_server:
            self._mcast_server.del_mcast_port()
            self._mcast_server = None
        self._loop_is_running = False
        """ Multi Channel / multiport TNC """
        if self.multi_ch_tnc.multi_ch_close_slaves():
            """ Master """
            self.close_device()
        else:
            """ Slave """
            self.multi_ch_tnc.multi_ch_close_master()
            self.device_is_running = False
            self.ende = True
        # if self.device is not None:
        # self.device.close()

    def _rx(self):
        return RxBuf()

    def tx(self, frame):
        if self._tx_dualPort_handler(frame):
            """ Dual Port """
            return
        if self._txlock_hold or not self._radio_out(frame):
            """ P182 A: the TX lock holds it back (or frames wait before it: order kept) """
            self._txlock_keep(frame)

    def _radio_out(self, frame) -> bool:
        """ The one way of a frame to this port's radio channel (tx() after the port group, _group_tx_now):
            a multi channel slave through its master's tx_out on its tnc_channel, else the own tx_out.
            P182 A: the TX lock between ports is asked here first; False = held back, nothing sent (the caller
            keeps the frame). Without a rule (factory) nothing is asked """
        if not self._txlock_claim(frame):
            return False
        self._radio_send(frame)
        return True

    def _radio_send(self, frame):
        if self.is_multi_ch_slave():
            """ TNC Multi Channel/ Multi Port TNC - Slave Port: through the master on this port's channel """
            master = self.multi_ch_tnc.multi_ch_master_port
            if hasattr(master, 'tx_out'):
                master.tx_out(frame, self.tnc_channel)
            else:
                logger.error(self._logTag + f"Master Port (TNC-Ch: {self.tnc_channel}) not available")
            return
        self.tx_out(frame, self.tnc_channel)

    # ------------------------------------------------------------------ P182 A: TX lock between ports
    def _txlock_claim(self, frame) -> bool:
        lock = tx_lock.ACTIVE
        if lock is None:
            return True
        try:
            airtime = float(self._group_airtime(frame))
        except Exception:       # noqa: BLE001  no estimate: the claim covers GUARD_S, the PTT-off ends it
            airtime = 0.0
        return lock.claim(self.port_id, airtime)

    def _txlock_keep(self, frame):
        """ any thread: the frame waits in this port's hold (order kept, at most TXLOCK_HOLD_MAX: the oldest
            goes); frame.tx_frame_id marks it held for is_frame_pending (T1 waits, R41 rule 6) """
        with self._group_guard():
            if self._txlock_hold is None:
                self._txlock_hold, self._txlock_ids, self._txlock_seq = deque(), set(), 0
            hold = self._txlock_hold
            if len(hold) >= TXLOCK_HOLD_MAX:
                self._txlock_ids.discard(getattr(hold.popleft(), 'tx_frame_id', None))
                log_throttled(logger, logging.WARNING, ('txlock_hold_full', self.port_id),
                              f"Port {self.port_id}: TX lock holds {TXLOCK_HOLD_MAX} frames, the oldest dropped")
            self._txlock_seq += 1
            mark = ('txlock', self._txlock_seq)
            setattr(frame, 'tx_frame_id', mark)
            self._txlock_ids.add(mark)
            hold.append(frame)

    def _txlock_drain(self):
        """ port loop: send held frames while the lock lets this port transmit. The device write runs under
            _group_guard (as _group_drain_hold): a device that blocks in its write also blocks the group paths
            of other threads to this port (CORE>DIREWOLF-16 KANN 1) """
        with self._group_guard():
            hold = self._txlock_hold
            while hold:
                frame = hold[0]
                if not self._txlock_claim(frame):
                    return
                hold.popleft()
                self._txlock_ids.discard(getattr(frame, 'tx_frame_id', None))
                setattr(frame, 'tx_frame_id', None)      # the write gives it its own id (TX confirmation)
                self._radio_send(frame)

    def _txlock_drop(self, why: str, gone: bool = False):
        """ close / device restart: held frames dropped (L2 repeats after T1; is_frame_pending False for them)
            and the port's claims released (gone: the port stopped, nothing locks through it) """
        lock = tx_lock.ACTIVE
        if lock is not None and gone:
            lock.gone(self.port_id)
        elif lock is not None:
            lock.release(self.port_id)
        hold = self._txlock_hold
        if not hold:
            return
        with self._group_guard():
            n = len(hold)
            hold.clear()
            self._txlock_ids.clear()
        if n:
            logger.info(f"Port {self.port_id}: {why}, {n} frames held by the TX lock dropped")

    def txlock_pending(self, frame_id) -> Optional[bool]:
        """ is_frame_pending for a frame the TX lock holds: True while held, False once dropped; None: not
            such a frame """
        if not (isinstance(frame_id, tuple) and frame_id[:1] == ('txlock',)):
            return None
        ids = self._txlock_ids
        return bool(ids) and frame_id in ids

    def tx_out(self, frame, tnc_channel=0):
        if self.device_state == DEVICE_RECONNECTING:
            # X3b: no device (also a multi channel slave in its master's backoff, the property mirrors
            # the master): the frame is lost like on air, L2 repeats it after the restart
            log_throttled(logger, logging.DEBUG, ('dev_reconnect_tx', self.port_id),
                          f"Port {self.port_id}: device restarting, TX frame dropped")
            return
        setattr(frame, 'rx_time', datetime.datetime.now())
        # frame.rx_time = datetime.datetime.now()
        self._update_monitor(ax25frame=frame, tx=True)
        own_calls = get_security().own_calls        # O1: own calls heard back are echoes (DEV-Security)
        if own_calls.on:
            own_calls.tx(frame, self.port_id)
        self._dualPort_monitor_input(ax25frame=frame, tx=True)
        try:
            # own TX bytes for the port load (routing traffic monitor)
            self._mh.count_port_bytes(self.port_id, len(getattr(frame, 'data_bytes', b'') or b''), tx=True)
        except Exception as ex:
            logger.debug(f'Port {self.port_id}: TX byte count: {ex}')
        try:
            self._tx_device(frame, tnc_channel)
        except (AX25DeviceERROR, AX25DeviceFAIL) as ex:
            if self._reconnect_enabled():
                # X3b: the port thread restarts the device (_port_loop sees _device_lost)
                self._note_device_lost(ex, 'TX')
                return
            logger.error(f"Port {self.port_id}: TX device error, closing port: {ex}")
            self.close()

    def _tx_device(self, frame, tnc_channel=0):
        pass

    def _device_tx_ready(self) -> bool:
        """ G4: False while the device cannot take more frames (driver hook; the base device always can) """
        return True

    def tx_multicast(self, frame):
        pass

    def _set_TXD(self):
        """ Internal TXD. Not Kiss TXD """
        self._TXD = time.monotonic() + self._port_cfg.get('parm_TXD', 400) / 1000

    def _set_rx_TXD(self):
        """ After RX: TX and digi TX wait. In a port group on ALL members, it is one channel (B7):
        before, RX on the secondary did not delay the primary, which sends for the whole group """
        self._set_TXD()
        self._set_digi_TXD()
        if getattr(self, 'port_group', None) is None:
            return
        for port in list(getattr(self, 'portGroup_ports', {}).values()):
            if port is not self:
                port._set_TXD()
                port._set_digi_TXD()

    # ---- PRIO 76 U0: channel quiet (PRP over UI sends only after this much silence, bursts)
    def _own_calls_for_quiet(self) -> frozenset:
        read_at, calls = getattr(self, '_quiet_own_calls', (0.0, frozenset()))
        now = time.monotonic()
        if now - read_at >= QUIET_OWN_CALLS_S:
            from ax25.ax25_ports.telnet.own_calls import own_station_calls
            calls = frozenset(own_station_calls())
            self._quiet_own_calls = (now, calls)
        return calls

    def _note_heard(self, ax25frame):
        """ A frame (None: undecodable) was heard on this port. Our own frames heard back (echo, digi copy of
        our frame) do not count. Any error counts as foreign: the channel is then busy (the safe side). """
        try:
            if ax25frame is not None:
                call = str(ax25frame.from_call.call_str or '').upper()
                if call and call in self._own_calls_for_quiet():
                    return
        except Exception as ex:
            log_throttled(logger, logging.WARNING, ('port_quiet', getattr(self, 'port_id', None)),
                          f"Port {getattr(self, 'port_id', '?')}: channel quiet: own calls not readable "
                          f"({type(ex).__name__}), frame counts as foreign")
        self._heard_foreign = time.monotonic()
        # peer parameters (AX25_GEGENSTATION_PARAMETER.md 3): frames heard that are not ours - the peer's and third
        # stations'; own frames heard back (TX echo, our digipeated copy) never count (PLAN-PROTOKOLL>AX25-66)
        self.heard_seq = getattr(self, 'heard_seq', 0) + 1

    def _courtesy_notice(self, ax25frame):
        """ RNR channel courtesy (doc/protokolle/AX25_RNR_HOEFLICHKEIT.md 3.2, R43): a frame heard on this port
        restarts the hold of every courteous link of the port it counts for. Not our own frames, our digi repeats
        and their echo, the peer of the link, our other links (option rnr_courtesy_own) """
        if str(getattr(self, 'port_typ', '') or '').upper() in NO_COURTESY_PORT_TYPES:
            return
        conns = [conn for conn in list(getattr(self, 'connections', {}).values())
                 if getattr(conn, 'l3_state_id', 0) in COURTESY_STATES and hasattr(conn, 'courtesy_heard')]
        if not conns:
            return
        try:
            conns = [conn for conn in conns if conn.courtesy_active()]
            if not conns:
                return
            own = self._own_calls_for_quiet()
            if frame_is_ours(ax25frame, own, AX25Port._courtesy_own_digi(self)):
                return
            now = time.time()
            for conn in conns:
                if counts_for(ax25frame, conn, own, conn.courtesy_cfg()):
                    conn.courtesy_heard(now)
        except Exception as ex:
            log_throttled(logger, logging.WARNING, ('port_courtesy', getattr(self, 'port_id', None)),
                          f"Port {getattr(self, 'port_id', '?')}: RNR courtesy check failed: {ex!r}")

    def _courtesy_own_digi(self):
        """ R52-RNR-3 (spec 3.2 rules 1/4): via call -> True when our digi answers to it here: a digi SSID (R46 S1)
            or alias (D5, R47 L6) of an enabled digi station, decided as in _rx_managed_digi """
        digi_conf = dict(POPT_CFG.get_digi_CFG() or {})
        if not digi_conf:
            return None
        alias_of = AX25Port._digi_alias_map(digi_conf)
        alias_base_of = AX25Port._digi_alias_base_map(digi_conf)

        def own_digi(call_str: str) -> bool:
            base, _, ssid = str(call_str).upper().partition('-')
            call = SimpleNamespace(call_str=str(call_str).upper(), call=base, ssid=int(ssid) if ssid.isdigit() else 0)
            station = AX25Port._digi_station_of(digi_conf, alias_of, call, alias_base_of)
            cfg = digi_conf.get(station) if station else None
            if not isinstance(cfg, dict) or not cfg.get('digi_enabled', False):
                return False
            by_base = call.call_str not in digi_conf and not alias_of.get(call.call_str) and \
                station == call.call and call.call_str != call.call
            return not by_base or AX25Port._digi_ssid_ours(self, cfg, call)
        return own_digi

    def connected_waiting(self) -> bool:
        """ A connection of this port has data or frames waiting to be sent (PACSAT_BROADCAST 3.5.4/3.6.3:
            connected traffic first). Unacknowledged I frames went out already and do not count. Reads only;
            a connection that cannot be read counts as waiting (fail closed). """
        for conn in list(getattr(self, 'connections', {}).values()):
            try:
                if conn.tx_buf_2send or conn._is_tx_buffer():
                    return True
            except Exception:
                return True
        return False

    def quiet_for(self) -> float:
        """ Seconds since a foreign frame was heard on this channel (a port group is one channel: the latest of
        all members). Ports without a shared radio channel (AXIP, Telnet, intern) are always quiet: inf; ports that
        do not see their channel (TNC2-EMU, mesh) never: 0.0. """
        if self.port_typ in QUIET_FREE_PORT_TYPES:
            return float('inf')
        if self.port_typ in NEVER_QUIET_PORT_TYPES:
            return 0.0
        heard = getattr(self, '_heard_foreign', time.monotonic())
        if getattr(self, 'port_group', None) is not None:
            for port in list(getattr(self, 'portGroup_ports', {}).values()):
                heard = max(heard, getattr(port, '_heard_foreign', heard))
        return max(0.0, time.monotonic() - heard)

    def _set_rx_digi_TXD(self):
        """ After a frame that waits for our answer (_rx_wants_answer): only the digi waits, on all members """
        self._set_digi_TXD()
        for port in list(getattr(self, 'portGroup_ports', {}).values()):
            if port is not self and getattr(self, 'port_group', None) is not None:
                port._set_digi_TXD()

    def _rx_wants_answer(self, ax25_frame) -> bool:
        """ TESTBBS N1: a poll (command with P) or a repeated SABM for one of our established links, or a SABM
        for a new link to one of our station calls (R28), or an IP/ARP datagram to our node call (R75,
        _rx_ip_for_node), through all its digis. The peer stopped sending and waits for us; its repeats must not
        hold our answer back.
        Before, each repeat restarted the wait after RX (parm_TXD): with a peer T1 near parm_TXD (TNN on
        KISS-TCP, 0.4 s) PoPT answered only once the peer paused - UA after 1.2 s, acks after ~3.5 s. """
        try:
            if not ax25_frame.is_digipeated:
                return False
            ctl = ax25_frame.ctl_byte
            if ctl.flag == 'UI':
                return self._rx_ip_for_node(ax25_frame)
            conn = self.connections.get(str(ax25_frame.addr_uid))
            if conn is None:
                # R28 (TESTBBS>AX25-4): the first SABM of a new link to one of our calls waits for the UA as
                # well. Before, it waited parm_TXD (0.4 s) = the T1 of TNN: every connect came twice
                return bool(ctl.flag in ('SABM', 'SABME')
                            and AX25Port._own_station_for(self, ax25_frame.to_call))     # R83-1 B1: SSIDs too
            if conn.l3_state_id < 5:
                return False
            if ctl.flag == 'I' and self._rx_netrom_ip_for_node(ax25_frame):
                return True
            return bool(ctl.flag in ('SABM', 'SABME') or (ctl.pf and ctl.cmd))
        except Exception as ex:
            # only a slower answer (the usual wait after RX), but a programming error must show (AP-10 B6)
            log_throttled(logger, logging.WARNING, ('rx_wants_answer', getattr(self, 'port_id', None)),
                          f"Port {getattr(self, 'port_id', '?')}: RX answer check failed, normal wait: {ex!r}")
            return False

    def _rx_ip_for_node(self, ax25_frame) -> bool:
        """ R75 (TESTBBS PRIO 146): an IP or ARP datagram (UI, PID 0xCC/0xCD) to the node call of the running
        routing engine. Its answer (echo reply, TCP ack, ARP reply, the routed datagram) goes out without the wait
        after RX: before, every datagram waited parm_TXD (0.4 s) - ping RTT ~410 ms, TCP ~1.3 KB/s on a fast link.
        TNN and Linux know no wait after RX; the TNC keeps TXDELAY/PERSIST/SLOTTIME and its own carrier sense.
        The digi still waits. ARP to QST and IP to other calls keep the wait. """
        if int(ax25_frame.pid_byte.hex) not in (0xCC, 0xCD):
            return False
        node_call = self._ip_node_call()
        return bool(node_call) and str(ax25_frame.to_call.call_str).upper() == node_call

    def _rx_netrom_ip_for_node(self, ax25_frame) -> bool:
        """ R75 follow-up (KOORDINATION): the same for IP over NET/ROM - an I frame of an established link with PID
        0xCF whose L3 destination is our node call and whose transport header is the IP one (0x0C 0x0C,
        ip_codec.NR_IP_HEADER). Before, such a frame (no poll: 'part of a burst') restarted parm_TXD as well.
        NET/ROM through us to another node and NET/ROM circuits (L4 info) keep the wait. """
        if int(ax25_frame.pid_byte.hex) != 0xCF:
            return False
        payload = bytes(ax25_frame.payload or b'')
        if len(payload) < 17 or payload[15:17] != b'\x0c\x0c':
            return False
        node_call = self._ip_node_call()
        if not node_call:
            return False
        from ax25.ax25_netrom.codec import parse_l3
        l3 = parse_l3(payload)
        return l3 is not None and str(l3['destination']).upper() == node_call

    def _ip_node_call(self) -> str:
        """ the node call of the running routing engine, upper case; '' when there is none or it is off """
        get_engine = getattr(getattr(self, '_popt_handler', None), 'get_routing_engine', None)
        engine = get_engine() if callable(get_engine) else None
        if getattr(engine, 'enabled', False) is not True:
            return ''
        return str(getattr(engine, 'node_call', '') or '').upper()

    def _set_digi_TXD(self):
        """ Internal TXD. Not Kiss TXD """
        self._digi_TXD = time.monotonic() + self._parm_digi_TXD / 1000

    ###################################################
    # RX Stuff
    def rx_handler(self, ax25_frame):
        """ Main RX-Handler """
        # print(ax25_frame.get_frame_conf())
        self._reset_ft_wait_timer(ax25_frame)
        self._dama_rx(ax25_frame)
        self._dama_m_rx(ax25_frame)
        # Monitor / MH / Port-Statistic
        # self._gui_monitor(ax25frame=ax25_frame, tx=False)
        isUI = aprs_sent = False
        if ax25_frame.ctl_byte.flag == 'UI':
            aprs_sent = self._rx_UI_handler(ax25_frame=ax25_frame)  # just APRS-IGATE
            isUI = True
        elif ax25_frame.via_calls and AX25Port._own_echo(self, ax25_frame):
            # DG83-1/2 (KOORDINATION>CORE-337, digipeater.md 3): our own repeat heard back - never a new link, a
            # connect of an own station, a second digi link or a frame of a link (an echo of the L3 digi's frames
            # to A was taken by A's link: REJ, the data hung)
            AX25Port.digi_count(self, 'echo')
            return True
        if not ax25_frame.is_digipeated and ax25_frame.via_calls:
            if not isUI and self._rx_routing_digi(ax25_frame):
                # FlexNet / local routing: frame via our node call (TNN istomev())
                return True
            if not isUI:
                if self._rx_link_handler(ax25_frame=ax25_frame):
                    # Link Connection Handler
                    return True
            if isUI and self._rx_ui_gateway(ax25_frame):
                # UI gateway ALIAS-n (TNN gateway_ui, PRIO 9 L3 (2))
                return True
            if aprs_sent:
                # DG83-7 (KOORDINATION>CORE-337): the APRS digi repeated this UI already (e.g. our call as the next
                # element) - the L2 digi of the same call does not send it a second time
                return True
            if self._rx_digi_handler(ax25_frame=ax25_frame):
                # DIGI
                return True
        elif ax25_frame.is_digipeated:
            if not isUI:
                if self._rx_conn_handler(ax25_frame=ax25_frame):
                    # Connections
                    return True
                if self._rx_new_conn_handler(ax25_frame=ax25_frame):
                    # New Connections
                    return True
            if isUI and self._rx_ui_endpoints(ax25_frame):
                return True
        return False

    def _rx_link_handler(self, ax25_frame):
        ax25_frame_conf = dict(ax25_frame.get_frame_conf())
        uid = str(ax25_frame_conf.get('uid', ''))
        """
        if reverse_uid(str(uid)) in self._port_handler.link_connections.keys():
            logger.debug(f"Port rx_link_handler reverse_uid: UID: {uid}")
            logger.debug(f"Port rx_link_handler reverse_uid: FRAME ctl: {ax25_frame.ctl_byte.flag}")
            return False
        """
        if uid in self._popt_handler.connection_manager.link_connections.keys():
            # logger.debug(self._logTag + f"Link-Conn RX: {uid}")
            conn = self._popt_handler.connection_manager.link_connections[uid][0]
            link_call = str(self._popt_handler.connection_manager.link_connections[uid][1])
            """
            logger.debug(self._logTag + f"Link-Conn RX link_call: {link_call}")
            logger.debug(self._logTag + f"Link-Conn RX is_link_remote: {conn.is_link_remote}")
            logger.debug(self._logTag + f"Link-Conn RX digi_call: {conn.digi_call}")
            logger.debug(self._logTag + f"Link-Conn RX my_call_str: {conn.my_call_str}")
            logger.debug(self._logTag + f"Link-Conn RX self._port_handler.link_connections: {self._port_handler.link_connections}")
            logger.debug(self._logTag + f"Link-Conn RX ++: {ax25_frame_conf}")
            """
            if link_call:
                # if link_call != ax25_frame.via_calls[-1].call_str:
                #     return False

                # for call in ax25_frame.via_calls:
                # if not ax25_frame.digi_check_and_encode(call=link_call, h_bit_enc=False):
                if not is_digipeated_pre_digi(ax25_frame_conf, link_call):
                    logger.debug(self._logTag + f"Link-Conn RX No DIGI chk --: {ax25_frame_conf}")
                    return False
                # if call.call_str == link_call:
                # logger.debug(self._logTag + f"Link-Conn RX --: {ax25_frame_conf}")
                conn.handle_rx(ax25_frame=ax25_frame)
                return True
                # if ax25_frame.digi_check_and_encode(call=link_call, h_bit_enc=True):
            # conn.handle_rx(ax25_frame=ax25_frame)
            # return True
        return False

    ##########################################################
    # UI pipe endpoints (pipe tool S3, ax25_util/pipe_endpoint.UiPipeEndpoint; DEV-Core's PipeManager adds them)
    def add_ui_endpoint(self, ep) -> bool:
        """ any thread; one endpoint per address (uid) """
        with self._ui_ep_lock:
            if any(old.uid == ep.uid for old in self._ui_endpoints):
                return False
            self._ui_endpoints = self._ui_endpoints + (ep,)
        return True

    def remove_ui_endpoint(self, ep) -> bool:
        with self._ui_ep_lock:
            left = tuple(old for old in self._ui_endpoints if old is not ep)
            done, self._ui_endpoints = len(left) != len(self._ui_endpoints), left
        close = getattr(ep, 'close', None)
        if done and close is not None:
            close()                         # a port round still walking the old tuple leaves it alone
        return done

    def _rx_ui_endpoints(self, ax25_frame) -> bool:
        for ep in getattr(self, '_ui_endpoints', ()):
            try:
                if ep.matches(ax25_frame):
                    ep.rx(ax25_frame.payload)
                    return True
            except Exception as ex:
                log_throttled(logger, logging.ERROR, ('ui_ep_rx', self.port_id, getattr(ep, 'uid', '?')),
                              f"Port {self.port_id}: UI pipe endpoint RX failed: {ex!r}")
        return False

    def _tx_ui_endpoints(self) -> bool:
        sent = False
        for ep in getattr(self, '_ui_endpoints', ()):
            try:
                sent = ep.tick(self) or sent
            except Exception as ex:
                log_throttled(logger, logging.ERROR, ('ui_ep_tx', self.port_id, getattr(ep, 'uid', '?')),
                              f"Port {self.port_id}: UI pipe endpoint TX failed: {ex!r}")
        return sent

    def _rx_mail_beacon(self, ax25_frame_conf: dict):
        """ FBB (to MAIL) / OpenBCM (to MAILS) mail beacon: to the BBS (DEV-BBS PRIO 9). on_ui_frame only queues
        the frame for the BBS cron, it is cheap in the port thread. Without SSID on purpose, the boxes send none.
        An error of the BBS side is logged once a minute per port, the port goes on. """
        get_bbs = getattr(self._popt_handler, 'get_bbs', None)
        bbs = get_bbs() if get_bbs else None
        on_ui_frame = getattr(bbs, 'on_ui_frame', None)
        if on_ui_frame is None:
            return
        try:
            on_ui_frame(int(self.port_id), ax25_frame_conf)
        except Exception as error:
            log_throttled(logger, logging.ERROR, ('bbs_ui', self.port_id),
                          self._logTag + f'BBS MAIL beacon handler error: {error!r}', exc_info=True)

    def _rx_UI_handler(self, ax25_frame):
        # print(f"Port RX UI Handler - aprs_ais: {self.aprs_stat.aprs_ais}")
        ax25_frame_conf = ax25_frame.get_frame_conf()
        # PRIO 76: PRP datagram over UI (off from the factory: returns at once, no hub is created)
        from prp.prp_ui.service import ui_rx
        if ui_rx(self._popt_handler, self.port_id, ax25_frame_conf):
            return False
        if int(ax25_frame.pid_byte.hex) in (0xBB, 0xBD):   # PACSAT broadcast (B-0558; off from the factory)
            try:
                from ax25.ax25_ft.pacsat.pb_rx import ui_rx as pacsat_ui_rx
                pacsat_ui_rx(self._popt_handler, self.port_id, ax25_frame_conf)
            except Exception as error:
                log_throttled(logger, logging.ERROR, ('pacsat_ui_rx', self.port_id),
                              self._logTag + f'PACSAT UI handler error: {error!r}')
        if int(ax25_frame.pid_byte.hex) in (0xCC, 0xCD):   # IP / ARP (PID 0xCC / 0xCD)
            get_engine = getattr(self._popt_handler, 'get_routing_engine', None)
            engine = get_engine() if get_engine else None
            if engine is not None:
                try:
                    engine.on_ip_ui(int(self.port_id), int(ax25_frame.pid_byte.hex), ax25_frame_conf)
                except Exception as error:
                    logger.error(self._logTag + f'Routing IP UI handler error: {error}', exc_info=True)
        if int(ax25_frame.pid_byte.hex) == 0xCF:   # NET/ROM NODES broadcast
            get_engine = getattr(self._popt_handler, 'get_routing_engine', None)
            engine = get_engine() if get_engine else None
            if engine is not None:
                try:
                    engine.on_ui_frame(int(self.port_id), ax25_frame_conf)
                except Exception as error:
                    logger.error(self._logTag + f'Routing UI handler error: {error}', exc_info=True)
        """
        netrom_cfg = ax25_frame_conf.get('netrom_cfg', {})
        if netrom_cfg:     # Net-Rom
            rTable = self._popt_handler.get_RoutingTable()
            if rTable is None:
                return True
            ax25_frame_conf['port_id'] = int(self.port_id)
            # rTable.NetRom_UI_rx(ax25_frame_conf)
            # NetRom_decode_UI(ax25_frame_conf)
            return True
        """
        if ax25_frame_conf.get('to_call', '') in ('MAIL', 'MAILS'):
            self._rx_mail_beacon(ax25_frame_conf)
        aprs_ais = self._popt_handler.get_aprs_ais()
        if hasattr(aprs_ais, 'aprs_ax25frame_rx'):
            # True: the APRS digi repeated the frame (DG83-7)
            return aprs_ais.aprs_ax25frame_rx(
                port_id=self.port_id,
                ax25frame_conf=ax25_frame_conf
            ) is True
        return False

    def _rx_conn_handler(self, ax25_frame):
        uid = str(ax25_frame.addr_uid)
        conn = self.connections.get(uid)
        if conn is None:
            return False
        if AX25Port._allow_late_check(self, conn, ax25_frame):     # unbound: stand-in ports of tests
            return True
        if AX25Port._ended_link_gone(self, conn, ax25_frame):
            return False        # GCV-81: a new connection (_rx_new_conn_handler), never the ended link's object
        conn.handle_rx(ax25_frame=ax25_frame)
        return True

    def _ended_link_gone(self, conn, ax25_frame) -> bool:
        """ GCV-81 (TESTWACHE bisect, test_cli_states_newuser_tw): a SABM / SABME of the peer right after its DISC -
        the ended link's object waits for its cleanup in state 1/0 (tx and GUI buffers), the SABM was taken on it:
        UA, state 5, but the old CLI in its old state - no C text, no prompt, the session hung. Now the old object is
        cleaned up at once and the SABM builds a new connection, as any later one. True: the object is gone. Its
        control frames still waiting (the UA of the DISC): kept, the frame goes to the object as before.
        GCV-102 (Jagd R83 J83-4): a DM still waiting answers a copy of the DISC (AXIP, AX-DUPE) - sent after the
        new SABM the peer reads it as the refusal of its connect: it is dropped, the SABM builds the new link. """
        if getattr(getattr(ax25_frame, 'ctl_byte', None), 'flag', '') not in ('SABM', 'SABME'):
            return False
        if conn.__dict__.get('_link_ended') is not True or getattr(conn, 'l3_state_id', None) not in (0, 1):
            return False
        waiting = getattr(conn, 'tx_buf_ctl', None)
        if waiting:
            if any(getattr(getattr(f, 'ctl_byte', None), 'flag', '') != 'DM' for f in waiting):
                return False
            logger.debug(f"Conn {ax25_frame.addr_uid}: SABM after the end - the DM to a copy of the DISC dropped")
            conn.tx_buf_ctl = []
        conn.cleanup_force = True
        conn.conn_cleanup()
        uid = str(ax25_frame.addr_uid)
        if self.connections.get(uid) is conn:
            return False
        logger.info(f"Conn {uid}: SABM after the end of the link - the old link cleaned up, a new connection")
        return True

    def _allow_late_check(self, conn, ax25_frame) -> bool:
        """ SECURITY>AX25-15: a link object made by another first frame (XID, RR, I of no link) was not asked
        for; its first SABM/SABME asks the allowlist now, as a new connection would. Refused: DM ('reject') or
        nothing ('ignore'), the object ends (state 0, cleaned up by its cron). True: the frame is handled. """
        station = getattr(conn, '_allow_station', None)
        if not isinstance(station, str):
            return False
        if getattr(getattr(ax25_frame, 'ctl_byte', None), 'flag', '') not in ('SABM', 'SABME'):
            return False
        conn._allow_station = None
        verdict = AX25Port._call_allowed(self, ax25_frame, 'sabm', station)
        if not verdict:
            return False
        AX25Port._ui_block_hit(self)
        if verdict == 'reject':
            self.send_DM_frame(ax25_frame_cfg=ax25_frame.get_frame_conf())
        conn.set_T1(stop=True)
        conn.change_l3_state(0)
        return True

    def _own_station_for(self, to_call) -> str:
        """ R83-1 B1: the own station that takes a frame addressed to to_call on this port, '' = none. Exact first (a
            station call with this SSID). A station without SSID takes every SSID of its base call, except an SSID
            another own entity names explicitly: an own station on any port, the node call, a digi SSID or alias of
            an enabled digi. Before: only the exact call - a SABM to MD2STA-1 at station MD2STA went unanswered. """
        call_str = str(getattr(to_call, 'call_str', '') or '').upper()
        base = str(getattr(to_call, 'call', '') or '').upper()
        stations = [str(c).upper() for c in (POPT_CFG.get_stationCalls_fm_port(self.port_id) or [])]
        if call_str in stations:
            return call_str
        if not base or call_str == base or base not in stations:
            return ''
        if call_str in [str(c).upper() for c in (POPT_CFG.get_all_stationCalls() or [])]:
            return ''
        get_engine = getattr(getattr(self, '_popt_handler', None), 'get_routing_engine', None)
        engine = get_engine() if callable(get_engine) else None
        if engine is not None and str(getattr(engine, 'node_call', '') or '').upper() == call_str:
            return ''
        try:
            own_digi = AX25Port._courtesy_own_digi(self)
            if own_digi is not None and own_digi(call_str):
                return ''
        except Exception as ex:                  # fail closed: no wildcard when the digi claim cannot be read
            log_throttled(logger, logging.WARNING, ('port_ssid_claim', getattr(self, 'port_id', None)),
                          f"Port {getattr(self, 'port_id', '?')}: digi claim of {call_str} not readable: {ex!r}")
            return ''
        return base

    def _routing_alias_target(self, ax25_frame) -> str:
        """ Node call if the frame is addressed to the routing alias (any SSID, TNN istome()).
        TNN connects L-type locals by their LINKS alias. """
        get_engine = getattr(self._popt_handler, 'get_routing_engine', None)
        engine = get_engine() if get_engine else None
        if engine is None or not getattr(engine, 'enabled', False):
            return ''
        alias     = str(getattr(engine, 'alias', '') or '').upper()
        node_call = str(getattr(engine, 'node_call', '') or '')
        if not alias or not node_call or str(ax25_frame.to_call.call).upper() != alias:
            return ''
        if node_call not in POPT_CFG.get_stationCalls_fm_port(self.port_id):
            return ''
        return node_call

    @staticmethod
    def _routing_digi_via(engine, node_call: str, via) -> str:
        """ Our call as the next open digi stands in the path: the node call, or the routing alias with any SSID
        (like TNN, where the node takes connects via its call or its alias). '' = not us. An alias that is also a
        PoPT digi call, a managed digi alias (D5) or an own PoPT station stays with it. """
        via_call = str(via.call_str)
        if via_call == node_call:
            return via_call
        alias = str(getattr(engine, 'alias', '') or '').upper()
        if not alias or str(via.call).upper() != alias:
            return ''
        if POPT_CFG.get_digi_is_enabled(via_call) or POPT_CFG.get_digi_is_enabled(alias):
            return ''
        if via_call.upper() in AX25Port._digi_alias_map(dict(POPT_CFG.get_digi_CFG() or {})):
            return ''
        if any(call != node_call and POPT_CFG.get_stat_CFG_fm_call(call) for call in (via_call, alias)):
            return ''      # an own PoPT station of that call keeps it (review AX25>NETROM-14)
        return via_call

    ########################################################
    # UI gateway ALIAS-n (PRIO 9 L3 (2), like TNN)
    def _rx_ui_gateway(self, ax25_frame) -> bool:
        """ UI frame with PID F0 whose next open digi is the routing alias with SSID n: sent again on port n
        (e.g. the MAIL beacon of a BBS on one port reaches the users of the other ports). Like TNN: n is not the
        receiving port, the alias in the path gets the receiving port as SSID and the H bit (the answer of an
        F6FBB box finds the way back), further digis stay. PoPT: off by default, parm_ui_gateway must be on at the
        receiving and at the sending port (it lets anyone send on port n); the routing engine must run (it owns
        the alias, compared like _routing_digi_via); an alias that is also a PoPT digi call or an own PoPT station
        stays with it. True = taken (sent or refused). """
        if not self._port_cfg.get('parm_ui_gateway', False):
            return False
        get_engine = getattr(self._popt_handler, 'get_routing_engine', None)
        engine = get_engine() if get_engine else None
        if engine is None or not getattr(engine, 'enabled', False):
            return False
        alias = str(getattr(engine, 'alias', '') or '').strip().upper()
        vias = list(ax25_frame.via_calls)
        index = next((i for i, ca in enumerate(vias) if not ca.c_bit), None)
        if not alias or index is None or str(vias[index].call).upper() != alias:
            return False
        via_call = str(vias[index].call_str)
        if POPT_CFG.get_digi_is_enabled(via_call) or POPT_CFG.get_digi_is_enabled(alias):
            return False                # a PoPT digi of that call keeps it
        if via_call.upper() in AX25Port._digi_alias_map(dict(POPT_CFG.get_digi_CFG() or {})):
            return False
        node_call = str(getattr(engine, 'node_call', '') or '')
        if any(call != node_call and POPT_CFG.get_stat_CFG_fm_call(call) for call in (via_call, alias)):
            return False                # an own PoPT station of that call keeps it (as _routing_digi_via, 5214f0f6)
        caller = ax25_frame.from_call.call_str
        target_id = int(vias[index].ssid)
        refused = self._ui_gateway_refused(ax25_frame, target_id)
        if refused:
            log_throttled(logger, logging.INFO, ('ui_gateway_refused', self.port_id, caller, target_id),
                          self._logTag + f"UI gateway: {caller} > {ax25_frame.to_call.call_str} via {via_call} "
                                         f"not sent on port {target_id}: {refused}")
            return True
        target = self._popt_handler.port_manager.get_port_by_id(target_id)
        payload = bytes(ax25_frame.payload)
        if not _ui_gateway_first(caller, ax25_frame.to_call.call_str, payload, target_id):
            return True                 # the same beacon again within UI_GATEWAY_DUPE_S (also from another port)
        new_vias = [ca.call_str for ca in vias]
        new_vias[index] = f'{alias}-{int(self.port_id)}' if int(self.port_id) else alias
        addresses = [('', 0)]
        if getattr(target, 'port_typ', '') == 'AXIP' and getattr(target, '_mcast_server', None) is None:
            # no address in a UI frame: to the AXIP addresses of the routing links of that port (B1, 3d0260aa)
            addresses = AX25Port._ui_routing_targets(target, ax25_frame.to_call.call_str)
        sent = 0
        for address in addresses:
            frame = AX25Frame(dict(from_call_str=caller, to_call_str=ax25_frame.to_call.call_str,
                                   via_calls=list(new_vias), axip_add=tuple(address)))
            frame.ctl_byte.UIcByte()
            frame.pid_byte.text()
            frame.ctl_byte.cmd, frame.ctl_byte.pf = bool(ax25_frame.ctl_byte.cmd), bool(ax25_frame.ctl_byte.pf)
            frame.payload = payload
            try:
                if not frame.digi_check_and_encode(call=new_vias[index], h_bit_enc=True):
                    continue
            except AX25EncodingERROR as ex:
                # a heard foreign frame: throttled per port and cause (CORE-114, no line per frame)
                reason = getattr(ex, 'reason', '') or 'encoding'      # fixed text only, never the payload
                log_throttled(logger, logging.WARNING, ('ui_gw_enc', self.port_id, reason),
                              self._logTag + f"UI gateway: not passed on: {reason}")
                return True
            target.add_frame_to_digiBuff(frame)     # repeated for others: digi traffic of port n
            sent += 1
        if sent:
            self._ui_gateway_sent = getattr(self, '_ui_gateway_sent', 0) + sent
            log_throttled(logger, logging.INFO, ('ui_gateway', self.port_id, caller, target_id),
                          self._logTag + f"UI gateway: {caller} > {ax25_frame.to_call.call_str} via {via_call} "
                                         f"-> port {target_id} ({sent} frame{'s' if sent > 1 else ''})")
        return True

    def _ui_gateway_refused(self, ax25_frame, target_id: int) -> str:
        """ reason the UI gateway does not send the frame, '' = may go """
        if int(getattr(ax25_frame.pid_byte, 'hex', 0) or 0) != 0xF0:
            return 'PID is not F0'
        if target_id == int(self.port_id):
            return 'port n is the receiving port'
        manager = getattr(self._popt_handler, 'port_manager', None)
        get_port = getattr(manager, 'get_port_by_id', None)
        target = get_port(target_id) if get_port else None
        if target is None:
            return 'no such port'
        if not (getattr(target, '_port_cfg', None) or {}).get('parm_ui_gateway', False):
            return 'UI gateway off on that port'
        return ''

    ########################################################
    # Routing digi: connects 'USER > DEST via ... NODECALL [...]' (FlexNet path passing)
    def _rx_routing_digi(self, ax25_frame) -> bool:
        get_engine = getattr(self._popt_handler, 'get_routing_engine', None)
        engine = get_engine() if get_engine else None
        if engine is None or not getattr(engine, 'enabled', False):
            return False
        node_call = str(getattr(engine, 'node_call', '') or '')
        if not node_call or POPT_CFG.get_digi_is_enabled(node_call):
            return False        # a configured PoPT digi of that call keeps working as before
        vias = list(ax25_frame.via_calls)
        index = next((i for i, ca in enumerate(vias) if not ca.c_bit), None)
        if index is None:
            return False
        via_call = AX25Port._routing_digi_via(engine, node_call, vias[index])   # class: tests use stand-in ports
        if not via_call:
            return False
        uid = str(ax25_frame.addr_uid)
        if uid in self._digi_connections:
            if ax25_frame.digi_check_and_encode(call=via_call, h_bit_enc=True):
                self._digi_connections[uid].digi_rx_handle(ax25_frame)
            return True
        cm = getattr(self._popt_handler, 'connection_manager', None)
        link = (getattr(cm, 'link_connections', None) or {}).get(uid)
        if link and str(link[1]) in (node_call, via_call):
            # running link of the node call (routing digi; node connect of that station): _rx_link_handler gives it
            # to its own side, it checks the same call (other entries stay with the branches below, as before).
            # Both sides of a digi on one port have mirrored uids, the branch below gave the target's frames to
            # the caller's side and the link stood still after the first I frame (R36 R1)
            return False
        last = index == len(vias) - 1
        next_call = ax25_frame.to_call.call_str if last else vias[index + 1].call_str
        if last and reverse_uid(uid) in self.connections:
            # running connection that ends here (own station or L2 -> NET/ROM bridge); connections
            # are keyed by the uid of the encoded (TX direction) frame, see _rx_conn_handler()
            if ax25_frame.digi_check_and_encode(call=via_call, h_bit_enc=True):
                return self._rx_conn_handler(ax25_frame=ax25_frame)
            return False
        if last and next_call in POPT_CFG.get_stationCalls_fm_port(self.port_id):
            # own PoPT station: we are its digi, the connection ends here
            if not ax25_frame.digi_check_and_encode(call=via_call, h_bit_enc=True):
                return False
            if self._rx_conn_handler(ax25_frame=ax25_frame):
                return True
            return self._rx_new_conn_handler(ax25_frame=ax25_frame, digi_call=via_call)
        if ax25_frame.ctl_byte.flag not in ('SABM', 'SABME'):
            return False                # SABME (EAX.25) opens a routed link like SABM (PLAN_PROTOKOLL P3f)
        try:
            route = engine.digi_route(next_call)
        except Exception as ex:
            logger.error(self._logTag + f'Routing digi lookup error: {ex}', exc_info=True)
            return False
        if route is None:
            if last:
                return self._rx_routing_l4(ax25_frame, engine, node_call, vias[:index], via_call)
            return False
        if self._block_incoming_conn:
            LOG_BOOK.info(f"*** DIGI ignored (Global)! Port: {self.port_id}, Call: {ax25_frame.from_call.call}")
            return True
        if self._routing_call_blocked(ax25_frame, 'DIGI', reject=False):
            return True
        rest = [ca.call_str for ca in vias[index + 1:]]
        # the path keeps the digi call as the caller wrote it (node call or alias): one digi call encodes both sides
        onward = [via_call] + list(route['digis'])
        if not last:
            # further digis after the routed one stay in the path (behind the route)
            onward = [via_call] + list(route['digis']) + rest
        if len(onward) > 8:
            return False
        digi_cfg = dict(
            rx_port=self, digi_call=via_call, digi_ssid=0, digi_station=node_call,
            ax25_conf=dict(ax25_frame.get_frame_conf()),
            max_buff=10, max_n2=5,
            route=dict(port_id=int(route['port_id']), via_calls=onward, axip=tuple(route['axip']),
                       dest_call=ax25_frame.to_call.call_str),
        )
        if self._routing_node_unconfigured(ax25_frame, node_call, 'digi', via_call):
            return True
        if not ax25_frame.digi_check_and_encode(call=via_call, h_bit_enc=True):
            return False
        try:
            digi_conn = AX25DigiConnection(digi_cfg)
            digi_conn.digi_rx_handle(ax25_frame)
        except Exception as ex:
            # never let a failed setup take the port thread down
            logger.error(self._logTag + f' Routing digi setup failed: {type(ex).__name__} {ex}', exc_info=True)
            return True
        self._digi_connections[uid] = digi_conn
        LOG_BOOK.info(f"*** Routing digi: {ax25_frame.from_call.call_str} > {ax25_frame.to_call.call_str} "
                      f"via {via_call} -> Port {route['port_id']} via {' '.join(onward[1:]) or '-'}")
        return True

    def _rx_routing_l4(self, ax25_frame, engine, node_call: str, uplink_via: list, via_call: str = '') -> bool:
        """SABM 'USER > NODE via ... NODECALL' where DEST is a NET/ROM node: accept the L2
        connection and carry it on as L4 circuit (TNN conprm2() CP_L4CON). via_call: our call as it
        stands in the path (node call or routing alias), default the node call."""
        via_call = via_call or node_call
        try:
            dest = engine.l4_target(ax25_frame.to_call.call_str)
        except Exception as ex:
            logger.error(self._logTag + f'Routing L4 lookup error: {ex}', exc_info=True)
            return False
        if not dest:
            return False
        if self._block_incoming_conn:
            LOG_BOOK.info(f"*** Connection ignored (Global)! Port: {self.port_id}, Call: {ax25_frame.from_call.call}")
            return True
        if self._routing_node_unconfigured(ax25_frame, node_call, 'L4 uplink', via_call):
            return True
        if not ax25_frame.digi_check_and_encode(call=via_call, h_bit_enc=True):
            return False
        if self._routing_call_blocked(ax25_frame, 'Connection', reject=True, station=node_call):
            return True
        uid = str(ax25_frame.addr_uid)
        try:
            conn = AX25Conn(ax25_frame, port=self, stat_cfg_fallback=node_call)
        except Exception as ex:
            logger.error(self._logTag + f' Routing L4 uplink failed: {type(ex).__name__} {ex}', exc_info=True)
            return True
        conn.digi_call = via_call
        self.connections[uid] = conn
        try:
            engine.l2_uplink_to_l4(conn, dest, [ca.call_str for ca in uplink_via])
        except Exception as ex:
            logger.error(self._logTag + f' Routing L4 uplink failed: {type(ex).__name__} {ex}', exc_info=True)
            conn.conn_disco()
            return True
        LOG_BOOK.info(f"*** Routing L2 -> NET/ROM: {ax25_frame.from_call.call_str} > {dest} via {via_call}")
        return True

    def _routing_node_unconfigured(self, ax25_frame, node_call: str, what: str, via_call: str = '') -> bool:
        """ R37 R3: the links of a routing digi / L2 -> NET/ROM uplink borrow the config of the node station. The
        node call is always a NODE station (DEV-NetRom resolve_node_call); after that station was deleted or changed
        the engine stops routing within 30 s (626ddaab). In that window: the SABM gets a DM (AX.25: a connect we
        cannot take is answered, not ignored) and a WARNING once a minute per caller, instead of an ERROR
        'No Station Config' on every try. True = handled (refused). """
        if POPT_CFG.get_stat_CFG_fm_call(node_call) or POPT_CFG.get_stat_CFG_fm_call(node_call.split('-')[0]):
            return False
        caller = ax25_frame.from_call.call_str
        log_throttled(logger, logging.WARNING, ('routing_no_node_station', node_call, caller),
                      self._logTag + f"Routing {what}: node call {node_call} has no station config, "
                                     f"DM to {caller}")
        vias = [ca.call_str for ca in ax25_frame.via_calls]
        vias.reverse()
        frame = AX25Frame(dict(from_call_str=ax25_frame.to_call.call_str, to_call_str=caller, via_calls=vias,
                               axip_add=tuple(ax25_frame.axip_add)))
        frame.ctl_byte.DMcByte()
        try:
            if not frame.digi_check_and_encode(call=via_call or node_call, h_bit_enc=True):
                frame.encode_ax25frame()
        except AX25EncodingERROR:
            return True
        self.send_digi_frame(frame)
        return True

    def _routing_call_blocked(self, ax25_frame, what: str, reject: bool, station: str = '') -> bool:
        """ Routing digi and L2 -> NET/ROM bridge (review L9): no station CLI checks the caller there,
        so the port block list (base call) and blocked stations (global block list, user DB) count
        here. True = handled: ignored, or a DM when reject (block state 2 or a blocked station). """
        call = ax25_frame.from_call.call
        state, entry = AX25Port._block_match(self, ax25_frame)
        if state in (1, 2):
            AX25Port._report_block_hit(self, ax25_frame, state, entry)
        else:
            try:
                from UserDB.rights_manager import is_blocked
                blocked = is_blocked(ax25_frame.from_call.call_str)
            except Exception as ex:
                log_throttled(logger, logging.ERROR, ('block_check', self.port_id),
                              self._logTag + f' Routing block check failed: {type(ex).__name__} {ex}', exc_info=True)
                blocked = True          # fail closed: no routing for an unchecked caller
            if not blocked:
                # allowlist per port: digi (routing and L2, SABM/SABME only) and the L2 -> NET/ROM bridge
                # (a connect on this port, kind 'sabm', station = the node call: a list kept to other
                # stations does not refuse it, SECURITY>AX25-12 SOLL-1). Digi: dropped either way, no DM
                kind = 'digi' if what == 'DIGI' else 'sabm'
                verdict = AX25Port._call_allowed(self, ax25_frame, kind, '' if kind == 'digi' else station)
                if not verdict:
                    return False
                if reject and verdict == 'reject':
                    self.send_DM_frame(ax25_frame_cfg=ax25_frame.get_frame_conf())
                AX25Port._ui_block_hit(self)
                return True
            state = 2
        if reject and state == 2:
            LOG_BOOK.info(f"*** {what} rejected (Block List)! Port: {self.port_id}, Call: {call}")
            self.send_DM_frame(ax25_frame_cfg=ax25_frame.get_frame_conf())
        else:
            LOG_BOOK.info(f"*** {what} ignored (Block List)! Port: {self.port_id}, Call: {call}")
        AX25Port._ui_block_hit(self)
        return True

    def _call_allowed(self, ax25_frame, kind: str, station: str = '') -> str:
        """ Allowlist per port (DEV-Security, SKIZZE_PORT_ALLOWLIST.md; off by default): '' = take it,
        'reject' = DM, 'ignore' = send nothing (digi: both drop). call_allowed writes the log book line and the
        security event itself. A security without the API (older core, stand-ins): ''. It must not raise; if it
        does anyway, or answers something unknown: 'reject' (fail closed, B-0318) with a throttled ERROR """
        try:
            check = getattr(get_security(), 'call_allowed', None)
            if check is None:
                return ''
            verdict = check(int(self.port_id), ax25_frame.from_call.call_str, kind=kind, station=station)
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('call_allowed', self.port_id, kind),
                          f"Port {self.port_id}: allowlist check ({kind}) failed, refused: {ex!r}")
            return 'reject'
        if not verdict:
            return ''
        if verdict not in ('reject', 'ignore'):
            log_throttled(logger, logging.ERROR, ('call_allowed_value', self.port_id),
                          f"Port {self.port_id}: allowlist check gave {verdict!r}, refused")
            return 'reject'
        return verdict

    def _digi_blocked(self, ax25_frame) -> bool:
        """ Block list for the L2 digi, simple and managed (PRIO 38 D3, the check of the routing digi): a
        blocked caller is not digipeated. Connect and UI frames are logged (log book, GUI warning), other
        frames of a blocked caller are dropped quietly. """
        flag = ax25_frame.ctl_byte.flag
        if flag in ('SABM', 'SABME'):
            blocked = AX25Port._routing_call_blocked(self, ax25_frame, 'DIGI', reject=False)
        else:
            if AX25Port._block_match(self, ax25_frame)[0] in (1, 2):
                blocked = True
            else:
                try:
                    from UserDB.rights_manager import is_blocked
                    blocked = bool(is_blocked(ax25_frame.from_call.call_str))
                except Exception as ex:
                    log_throttled(logger, logging.ERROR, ('block_check', self.port_id),
                                  self._logTag + f' Digi block check failed: {type(ex).__name__} {ex}', exc_info=True)
                    blocked = True      # fail closed, like the routing digi
            if blocked and flag == 'UI':
                # log book and GUI warning once per caller and minute (R24a: before one line per UI frame)
                now = time.monotonic()
                logged = self.__dict__.setdefault('_digi_block_logged', {})
                call = ax25_frame.from_call.call_str
                if now - logged.get(call, -DIGI_BLOCK_LOG_S) >= DIGI_BLOCK_LOG_S:
                    if len(logged) > 256:
                        logged.clear()
                    logged[call] = now
                    AX25Port._routing_call_blocked(self, ax25_frame, 'DIGI', reject=False)
        if blocked:
            AX25Port.digi_count(self, 'blocked')
        return blocked

    @staticmethod
    def _digi_station_of(digi_conf: dict, alias_of: dict, call, alias_base_of=None) -> str:
        """ digi_cfg key for a via call: the station call as it is (the station settings save digi_cfg under the
            full call, with SSID: R35 B1, before never found), else an alias (D5, exact), else the call without SSID
            (its SSID picks the port with the rule 'ssid'). '' if none. The exact alias before the base call
            (NETROM>AX25-37): digi_alias MD2DIG-5 of the station MD2DIG was never found as alias """
        if call.call_str in digi_conf:
            return str(call.call_str)
        if alias_of.get(call.call_str):
            return str(alias_of[call.call_str])
        if call.call in digi_conf:
            return str(call.call)
        if alias_base_of and alias_base_of.get(str(call.call)):
            return str(alias_base_of[str(call.call)])      # R47 L6: alias with any SSID
        return ''

    def _digi_station_on_port(self, station: str) -> bool:
        """ R46 S2: the digi station is one of the stations of this port (POPT_CFG.get_stationCalls_fm_port): the
        call as entered, or for a station without SSID any SSID of it. Error: False (the option is on: restrictive) """
        try:
            calls = [str(c).upper() for c in (POPT_CFG.get_stationCalls_fm_port(self.port_id) or [])]
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('digi_station_port', self.port_id),
                          self._logTag + f" Digi station ports failed: {type(ex).__name__} {ex}")
            return False
        station = str(station).upper()
        if '-' in station:
            return station in calls
        return any(c == station or c.split('-')[0] == station for c in calls)

    def _digi_links_full(self) -> bool:
        """ R46 S5: port key parm_digi_max_links > 0 and that many managed digi links on this port. R47 F3
        (NETROM-103): routing digis (FlexNet path passing, their own setup without this limit) and ended digis
        waiting for the cleanup do not count """
        from ax25.ax25_ports.port_limits import PORT_LIMITS
        low, high = PORT_LIMITS['parm_digi_max_links']
        try:
            limit = int((getattr(self, '_port_cfg', None) or {}).get('parm_digi_max_links', 0) or 0)
        except (TypeError, ValueError):
            limit = 0
        limit = min(high, max(low, limit))
        if limit <= 0:
            return False
        busy = 0
        for digi in AX25Port._unique_digis(self):
            if getattr(digi, '_route', None):
                continue
            done = getattr(digi, 'is_done', None)
            if done is not None and done():
                continue
            busy += 1
        return busy >= limit

    def _digi_dm_to_caller(self, ax25_frame, digi_call: str):
        """ DM to the caller of a SABM through our digi call: return path reversed, H bit up to our entry """
        try:
            frame = AX25Frame(dict(from_call_str=ax25_frame.to_call.call_str, to_call_str=ax25_frame.from_call.call_str,
                                   via_calls=[c.call_str for c in reversed(ax25_frame.via_calls)],
                                   axip_add=tuple(getattr(ax25_frame, 'axip_add', None) or ('', 0))))
            frame.ctl_byte.DMcByte()
            frame.ctl_byte.pf = bool(ax25_frame.ctl_byte.pf)
            if not frame.digi_check_and_encode(call=digi_call, h_bit_enc=True):
                frame.encode_ax25frame()
            self.send_digi_frame(frame)
        except Exception as ex:             # never break RX for an answer
            log_throttled(logger, logging.ERROR, ('digi_dm', self.port_id),
                          self._logTag + f" Digi DM to caller failed: {type(ex).__name__} {ex}")

    def _digi_ssid_ours(self, digi_cfg: dict, call) -> bool:
        """ R46 S1: a via call with SSID that matched only the station call without SSID is ours if its SSID is in
        digi_cfg 'digi_ssids' (list of SSIDs, e.g. [1, 2]), or - with an empty list (default) - if a port with that
        number exists (the rule 'SSID = port'). Without a port table (stand-in port) as before: ours """
        try:
            ssid = int(call.ssid)
        except (TypeError, ValueError):
            return False
        listed = digi_ssids(digi_cfg)
        if listed:
            return ssid in listed
        handler = getattr(self, '_popt_handler', None)
        get_port = getattr(getattr(handler, 'port_manager', None), 'get_port_by_id', None)
        if get_port is None:
            return True
        return get_port(ssid) is not None

    @staticmethod
    def _digi_alias_map(digi_conf: dict) -> dict:
        """ D5: digi_cfg 'digi_alias' -> {alias call_str: station call}; an alias matches exactly (with SSID) """
        res = {}
        for station, cfg in digi_conf.items():
            alias = str((cfg or {}).get('digi_alias', '') or '').strip().upper() if isinstance(cfg, dict) else ''
            if alias:
                res.setdefault(alias, station)
        return res

    @staticmethod
    def _digi_alias_base_map(digi_conf: dict) -> dict:
        """ R47 L6 digi_cfg 'alias_any_ssid' (off by default): {alias without SSID: station call}, the alias
        matches with every SSID (TNN). Not when the alias has the base call of its station: S1 decides those """
        res = {}
        for station, cfg in digi_conf.items():
            if not isinstance(cfg, dict) or not cfg.get('alias_any_ssid', False):
                continue
            alias = str(cfg.get('digi_alias', '') or '').strip().upper().split('-')[0]
            if alias and alias != str(station).upper().split('-')[0]:
                res.setdefault(alias, station)
        return res

    def _digi_ui_dupe(self, ax25_frame, digi_cfg: dict) -> bool:
        """ D5: digi_cfg 'ui_dupe_sec' > 0 - the same UI (calls, path, PID, payload) is repeated once within
        that time, e.g. when it comes in again from another digi. Default 0: off. """
        if ax25_frame.ctl_byte.flag != 'UI':
            return False
        try:
            window = float(digi_cfg.get('ui_dupe_sec', 0) or 0)
        except (TypeError, ValueError):
            window = 0.0
        if window <= 0:
            return False
        now = time.monotonic()
        seen = self.__dict__.setdefault('_digi_ui_seen', {})
        if len(seen) > 256:
            for key in [k for k, t in seen.items() if now - t > window]:
                del seen[key]
        key = (ax25_frame.from_call.call_str, ax25_frame.to_call.call_str,
               tuple(c.call_str for c in ax25_frame.via_calls),
               str(getattr(ax25_frame.pid_byte, 'hex', '')), bytes(ax25_frame.payload or b''))
        last = seen.get(key)
        if last is not None and now - last <= window:
            AX25Port.digi_count(self, 'dupe')
            return True
        seen[key] = now
        return False

    def _digi_too_many_vias(self, ax25_frame, digi_cfg: dict) -> bool:
        """ AX.25: at most 8 repeaters in the address field. More: not digipeated, logged once per station
        and minute (PRIO 38 D3). digi_cfg 'max_vias' (default DIGI_MAX_VIAS) """
        try:
            limit = max(1, int(digi_cfg.get('max_vias', DIGI_MAX_VIAS)))
        except (TypeError, ValueError):
            limit = DIGI_MAX_VIAS
        n = len(ax25_frame.via_calls)
        if n <= limit:
            return False
        AX25Port.digi_count(self, 'vias')
        call = ax25_frame.from_call.call_str
        log_throttled(logger, logging.WARNING, ('digi_max_vias', self.port_id, call),
                      self._logTag + f"DIGI: {call} with {n} digis (max {limit}) not digipeated")
        return True

    def _refuse_new_conn(self, ax25_frame, digi_call: str = ''):
        """ DM to a refused SABM. Through our digi call (local delivery, routing digi) the DM needs the H bit of
        our entry, else nobody repeats it and the caller tries until N2 (Testwache H48-CORE-2) """
        if digi_call:
            AX25Port._digi_dm_to_caller(self, ax25_frame, digi_call)
        else:
            self.send_DM_frame(ax25_frame_cfg=ax25_frame.get_frame_conf())

    # first frames of no link that open one (XID: its answer comes from the state 1 of a connection, B5)
    OPENING_FLAGS = ('SABM', 'SABME', 'XID')

    def _no_link_frame(self, ax25_frame, digi_call: str = '') -> bool:
        """ GCV-54: a frame of no link (a late I, RR, DISC after the end ...) never builds a connection. AX.25 2.0/2.2
            disconnected state (as S1Frei): DISC, and I/RR/RNR/REJ/SREJ with P set, get DM F=1; everything else is
            dropped. Before, the port built an AX25Conn for it: its state 1 sent the DM and ended it - a second
            '*** Disconnected fm' 100 ms after the real end, and a connect right after it to the same pair got
            'Same UID' and went out with SSID -1. True: handled here. """
        ctl = getattr(ax25_frame, 'ctl_byte', None)
        flag = getattr(ctl, 'flag', 'SABM')
        if flag in AX25Port.OPENING_FLAGS:
            return False
        if flag == 'DISC' or (flag in ('I', 'RR', 'RNR', 'REJ', 'SREJ') and getattr(ctl, 'pf', False)):
            logger.debug(f"{getattr(self, '_logTag', '')}{ax25_frame.from_call.call_str} > "
                         f"{ax25_frame.to_call.call_str}: {flag} of no link, DM")
            self._refuse_new_conn(ax25_frame, digi_call)
        return True

    def _rx_new_conn_handler(self, ax25_frame, digi_call: str = ''):
        # New Incoming Connection
        alias_of = ''
        if ax25_frame.to_call.call_str not in POPT_CFG.get_stationCalls_fm_port(self.port_id):
            # routing alias first, then (R83-1 B1) the own station without SSID for another SSID of its call
            alias_of = self._routing_alias_target(ax25_frame) or AX25Port._own_station_for(self, ax25_frame.to_call)
        if ax25_frame.to_call.call_str in POPT_CFG.get_stationCalls_fm_port(self.port_id) or alias_of:
            block_state, entry = AX25Port._block_match(self, ax25_frame)
            if block_state in (1, 2):
                AX25Port._report_block_hit(self, ax25_frame, block_state, entry)
            if block_state == 1:
                LOG_BOOK.info(f"*** Connection ignored (Block List)! Port: {self.port_id}, Call: {ax25_frame.from_call.call}")
                AX25Port._ui_block_hit(self)
                return True
            elif block_state == 2:
                LOG_BOOK.info(f"*** Connection rejected (Block List)! Port: {self.port_id}, Call: {ax25_frame.from_call.call}")
                AX25Port._ui_block_hit(self)
                self._refuse_new_conn(ax25_frame, digi_call)
                return True
            uid = str(ax25_frame.addr_uid)
            if uid not in self.connections.keys():
                # allowlist per port (DEV-Security, SKIZZE_PORT_ALLOWLIST.md): after the block list, connects
                # (SABM/SABME) of new links only (a running link stays when the list is switched on); log book and
                # event by call_allowed. Other first frames (XID, RR, I of no link) are not connects: an XID gets
                # its answer from S1 (KOORDINATION B2/B5, no event each), the rest _no_link_frame (GCV-54)
                verdict = (AX25Port._call_allowed(self, ax25_frame, 'sabm', alias_of or ax25_frame.to_call.call_str)
                           if getattr(getattr(ax25_frame, 'ctl_byte', None), 'flag', 'SABM') in ('SABM', 'SABME')
                           else '')
                if verdict:
                    AX25Port._ui_block_hit(self)
                    if verdict == 'reject':
                        self._refuse_new_conn(ax25_frame, digi_call)
                    return True
                if AX25Port._no_link_frame(self, ax25_frame, digi_call):
                    return True
                if not self._block_incoming_conn:
                    app_binder = None
                    if alias_of and self._is_tnc_station(alias_of):
                        # routing alias onto a TNC2-EMU station: no unbound link without CLI (review R21a NIT-3)
                        LOG_BOOK.info(f"*** Connection rejected (alias {ax25_frame.to_call.call_str} -> TNC2-EMU "
                                      f"station {alias_of})! Port: {self.port_id}, Call: {ax25_frame.from_call.call}")
                        self._refuse_new_conn(ax25_frame, digi_call)
                        return True
                    if not alias_of and self._is_tnc_station(ax25_frame.to_call.call_str):
                        # TNC2-EMU (DEV-TNC): the emulator takes the link or it is refused at once
                        from ax25.ax25_ports.tnc_emu.core_adapter import claim_incoming
                        app_binder = claim_incoming(self.port_id, ax25_frame.to_call.call_str,
                                                    ax25_frame.from_call.call_str,
                                                    [c.call_str for c in ax25_frame.via_calls])
                        if app_binder is None:
                            LOG_BOOK.info(f"*** Connection rejected (TNC2-EMU busy)! Port: {self.port_id}, "
                                          f"Call: {ax25_frame.from_call.call}")
                            self._refuse_new_conn(ax25_frame, digi_call)
                            return True
                    if not AX25Port._conn_reserve(self, uid, both_ways=False):
                        # CORE-339: an outgoing link to this address was set up meanwhile (routing link, core
                        # thread) - never a second link object. It is in the table: the SABM is its answer (AX.25
                        # SABM collision); it is still being built: the SABM is dropped, the peer repeats it after
                        # T1 and then reaches it. Outside the table lock (KOORDINATION>CORE-340)
                        if app_binder is not None:
                            app_binder.attach_failed()
                        other = self.connections.get(uid)      # R83-1 B3: never the reverse (self-connect)
                        if other is not None:
                            other.handle_rx(ax25_frame=ax25_frame)
                        else:
                            logger.info(f"Port {self.port_id}: SABM of {uid} while our link to it is being built: "
                                        f"dropped, the peer repeats it")
                        return True
                    try:
                        conn = AX25Conn(ax25_frame, port=self, stat_cfg_alias_of=alias_of)
                    except ConnectionError:
                        AX25Port._conn_unreserve(self, uid)
                        if app_binder is not None:
                            app_binder.attach_failed()      # slot and channel back (review R19f TNC-S2)
                        return False
                    except BaseException:
                        AX25Port._conn_unreserve(self, uid)
                        raise
                    AX25Port._conn_enter(self, uid, conn)
                    dup = duplicate_digi(ax25_frame.via_calls)
                    if dup:
                        # R41 3d: accepted (the peer chose the path, we answer on it), said once per link. The
                        # same digi right after itself is how TNN builds the path of its onward link (capture
                        # 22.12., no frame goes twice): DEBUG. A digi again later in the path ('A,B,A'): WARNING
                        loop = duplicate_digi(collapse_adjacent(ax25_frame.via_calls))
                        if loop:
                            logger.warning(f"Port {self.port_id}: link {ax25_frame.from_call.call_str} > "
                                           f"{ax25_frame.to_call.call_str}: the path repeats digi {loop} "
                                           f"(every frame goes over it twice)")
                        else:
                            logger.debug(f"Port {self.port_id}: link {ax25_frame.from_call.call_str} > "
                                         f"{ax25_frame.to_call.call_str}: same digi {dup} twice in a row, "
                                         f"as TNN builds its paths")
                    if app_binder is not None and not app_binder.attach(self.connections[uid]):
                        # not bound (e.g. the constructor took an L3 link): the emulator gives the channel
                        # back, the link ends - it must not run unbound under the CLI type TNC
                        logger.warning(f"Port {self.port_id}: TNC2-EMU: link {ax25_frame.from_call.call_str} "
                                       f"could not be bound, disconnecting")
                        app_binder.attach_failed()
                        self.connections[uid].conn_disco()
                    if digi_call:
                        # connect arrived via our node call (FlexNet): replies carry it as repeated
                        self.connections[uid].digi_call = digi_call
                    if getattr(getattr(ax25_frame, 'ctl_byte', None), 'flag', 'SABM') not in ('SABM', 'SABME'):
                        # not asked yet: its first SABM asks (_allow_late_check, SECURITY>AX25-15)
                        self.connections[uid]._allow_station = alias_of or ax25_frame.to_call.call_str
                    return True
                elif self._block_incoming_conn == 1:    # Ignore incoming Conn
                    LOG_BOOK.info(
                        f"*** Connection ignored (Global)! Port: {self.port_id}, Call: {ax25_frame.from_call.call}")
                    AX25Port._ui_block_hit(self)
                    return True
                elif self._block_incoming_conn == 2:    # Reject incoming Conn
                    LOG_BOOK.info(
                        f"*** Connection rejected (Global)! Port: {self.port_id}, Call: {ax25_frame.from_call.call}")
                    AX25Port._ui_block_hit(self)
                    self._refuse_new_conn(ax25_frame, digi_call)
                    return True
        return False

    @staticmethod
    def _is_tnc_station(call_str: str) -> bool:
        from cfg.constant import CLI_TYP_TNC
        stat_cfg = POPT_CFG.get_stat_CFG_fm_call(call_str) or {}
        return stat_cfg.get('stat_parm_cli', '') == CLI_TYP_TNC

    def _block_match(self, ax25_frame) -> tuple:
        """ (state, entry) of the port's call block list: 0 = not blocked, 1 = ignore, 2 = reject; entry = the
        exact base call or the pattern that blocks ('MD2*', '*-15'; R41 S6, sec.call_match). The exact entry is
        read here first, as before, so it counts also without a running security system; patterns come from
        the security (never an own call). A security without call_match or one that fails: exact entries only. """
        call = ax25_frame.from_call.call
        state = (POPT_CFG.get_block_list_by_id(self.port_id) or {}).get(call, 0)
        if state in (1, 2):
            return state, call
        try:
            match = getattr(get_security(), 'call_match', None)
            if match is None:
                return 0, ''
            state, entry = match(int(self.port_id), ax25_frame.from_call.call_str)
            state = int(state or 0)
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('call_match', self.port_id),
                          f"Port {self.port_id}: call block patterns not checked: {ex!r}")
            return 0, ''
        return (state, str(entry or '')) if state in (1, 2) else (0, '')

    def _ui_block_hit(self):
        """ S1 U4 (CORE>AX25-35): the block warning of the window as a UI event; publish never blocks and never
            raises, so it may come from the RX thread (before: the Tk window was called from here) """
        events = getattr(getattr(self, '_popt_handler', None), 'ui_events', None)
        if events is not None:
            events.publish('port_block_hit', port_id=self.port_id)

    def _report_block_hit(self, ax25_frame, state: int, entry: str):
        """ a pattern hit counts at its pattern entry (detail pattern=..., SECURITY>AX25-26) """
        if '*' in entry or '?' in entry:
            self._report_call_blocked(ax25_frame, state, pattern=entry)
        else:
            self._report_call_blocked(ax25_frame, state)

    def _report_call_blocked(self, ax25_frame, block_state: int, pattern: str = ''):
        """ Call block list hit -> security statistics (core/security, PLAN_SECURITY 2.8) """
        axip_add = getattr(ax25_frame, 'axip_add', None) or ('', 0)
        detail = dict(port_id=self.port_id, call=ax25_frame.from_call.call,
                      action='ignore' if block_state == 1 else 'reject')
        if pattern:
            detail['pattern'] = pattern
        get_security().report('ax25', axip_add[0] if axip_add else '', 'call_blocked', **detail)

    ########################################################
    # DIGI
    def _own_echo(self, ax25_frame) -> bool:
        """ digipeater.md 3.1: a path entry with the H bit set that is one of our digi calls (station, alias, digi
            SSID; the same rules as the choice of the digi in _rx_managed_digi): we repeated this frame, it is heard
            back (another port of the channel, a foreign digi, full duplex, an AXIP loop). Never raises """
        try:
            digi_conf = dict(POPT_CFG.get_digi_CFG() or {})
            if not digi_conf:
                return False
            alias_of = AX25Port._digi_alias_map(digi_conf)
            alias_base_of = AX25Port._digi_alias_base_map(digi_conf)
            for call in ax25_frame.via_calls:
                if not getattr(call, 'c_bit', False):
                    continue
                station = AX25Port._digi_station_of(digi_conf, alias_of, call, alias_base_of)
                cfg = digi_conf.get(station) if station else None
                if not isinstance(cfg, dict) or not cfg.get('digi_enabled', False):
                    continue
                by_base = call.call_str not in digi_conf and not alias_of.get(call.call_str) and \
                    station == call.call and call.call_str != call.call
                if by_base and not AX25Port._digi_ssid_ours(self, cfg, call):
                    continue
                return True
        except Exception as ex:     # noqa: BLE001  the frame goes its normal way
            log_throttled(logger, logging.ERROR, ('digi_echo', self.port_id),
                          self._logTag + f"DIGI echo check failed: {type(ex).__name__} {ex}")
        return False

    def _rx_digi_handler(self, ax25_frame):
        if not POPT_CFG.get_digi_CFG():
            return False
        return self._rx_managed_digi(ax25_frame)

    def _digi_local_delivery(self, ax25_frame, call, ax25_conf: dict):
        """ NETROM-106 (operation 2.127.63, node and box in one instance): 'C BOX via NODE' - we are the last digi
        and the target is a station of this instance on this port. Sending it on reached nobody (our own
        transmission is not heard) and the L3 digi found the caller's link on its own port ('already on the sending
        port', both sides disconnected, again every few seconds). Now delivered here, like the routing digi does for
        its node call: H bit set, the connection ends at the station; its frames go out via our call with H set
        (conn.digi_call). Returns None when the frame is not for a local station. """
        vias = list(getattr(ax25_frame, 'via_calls', None) or [])
        index = next((i for i, via in enumerate(vias) if not getattr(via, 'c_bit', False)), None)
        if index is None or any(getattr(via, 'call_str', None) != call.call_str for via in vias[index:]):
            # more digis behind us: not the end of the path. Every via from the first one not repeated yet must be
            # our call ('NODE,NODE' as TNN writes it); 'NODE,OTHER,NODE' goes on to OTHER (Testwache H48-CORE-1)
            return None
        target = str(ax25_conf.get('to_call_str', '') or '')
        if not target:
            return None
        stations = POPT_CFG.get_stationCalls_fm_port(self.port_id)
        own = AX25Port._own_station_for(self, ax25_frame.to_call) if hasattr(ax25_frame, 'to_call') else ''
        if target not in stations and not own and not (hasattr(ax25_frame, 'to_call') and
                                           getattr(self, '_popt_handler', None) is not None and
                                           AX25Port._routing_alias_target(self, ax25_frame)):
            return None
        if not ax25_frame.digi_check_and_encode(call=call.call_str, h_bit_enc=True):
            return None
        AX25Port.digi_count(self, 'local')
        if self._rx_conn_handler(ax25_frame=ax25_frame):
            return True
        if ax25_frame.ctl_byte.flag == 'UI':
            return self._rx_ui_endpoints(ax25_frame) or True
        return bool(self._rx_new_conn_handler(ax25_frame=ax25_frame, digi_call=call.call_str))

    def _rx_managed_digi(self, ax25_frame):
        self._cleanup_digi_conn()
        # get_digi_CFG
        digi_conf = dict(POPT_CFG.get_digi_CFG())
        ax25_conf = dict(ax25_frame.get_frame_conf())
        uid = ax25_conf.get('uid', '')
        if not uid:
            return False


        alias_of = AX25Port._digi_alias_map(digi_conf)
        alias_base_of = AX25Port._digi_alias_base_map(digi_conf)
        for call in ax25_frame.via_calls:
            station = AX25Port._digi_station_of(digi_conf, alias_of, call, alias_base_of)
            if not station:
                continue
            tmp_cfg = dict(digi_conf.get(station, {}))
            if not tmp_cfg.get('digi_enabled', False):
                continue
            # matched by the base call only (station without SSID, via with SSID): not exact, not the alias
            by_base = call.call_str not in digi_conf and not alias_of.get(call.call_str) and \
                station == call.call and call.call_str != call.call
            if by_base and tmp_cfg.get('ssid_port_ui_only', False) and ax25_frame.ctl_byte.flag != 'UI':
                # R47 S1b (L4, off by default): SSID = port only for UI, as TNN - a connect via another SSID of the
                # station call is not ours (TNN T5: silence)
                AX25Port.digi_count(self, 'foreign_ssid')
                logger.debug(self._logTag + f"DIGI {call.call_str}: SSID = port only for UI, ignored")
                continue
            if by_base and not AX25Port._digi_ssid_ours(self, tmp_cfg, call):
                # R46 S1 (BEFUND_DIGI_L2_R46 B1): a station without SSID matched only by the base call, and the SSID
                # is neither listed nor a port: another device of that call (TNN T5: silence). Before: DM or a
                # second digipeat next to the real device
                AX25Port.digi_count(self, 'foreign_ssid')
                logger.debug(self._logTag + f"DIGI {call.call_str}: SSID not ours (digi_ssids / no port), ignored")
                continue
            if tmp_cfg.get('station_ports_only', False) and not AX25Port._digi_station_on_port(self, station):
                # R46 S2 (B2, off by default): the station (or the station of the alias) is not entered on this
                # port - the digi does not work here
                AX25Port.digi_count(self, 'other_port')
                logger.debug(self._logTag + f"DIGI {call.call_str}: station {station} not on this port, ignored")
                continue
            # the links of the digi borrow the config of this station (R25A SOLL-1, R35 b)
            tmp_cfg['digi_station'] = station
            if station != call.call or alias_of.get(call.call_str):
                # alias (D5, also one with the base call of its station, NETROM>AX25-37) or a station call with SSID
                # (R35 B1): that SSID is no port number - the rule 'ssid' sends on the receiving port
                if tx_port_rule(tmp_cfg) == 'ssid':
                    tmp_cfg['tx_port_rule'] = 'rx'
            elif tmp_cfg.get('ssid_port_ui_only', False) and ax25_frame.ctl_byte.flag != 'UI' and \
                    tx_port_rule(tmp_cfg) == 'ssid':
                # R47 S1b: a connect via the station call itself takes the port from the MH list (TNN), the SSID
                # switch is for UI only
                tmp_cfg['tx_port_rule'] = 'mh'
            # if ax25_frame.digi_check_and_encode(call=call.call_str, h_bit_enc=True):
            if is_digipeated_pre_digi(ax25_conf=dict(ax25_conf), call=str(call.call_str)):
                if repeated_by_us(ax25_conf.get('via_calls_str_c_bit', []), call.call_str):
                    # 'MD2DIG*,MD2DIG': our own transmission heard back (we set H on both at once), not again
                    logger.debug(self._logTag + f"DIGI {call.call_str}: {uid} repeated by us already, dropped")
                    return True
                local = AX25Port._digi_local_delivery(self, ax25_frame, call, ax25_conf)
                if local is not None:
                    return local
                # helpers called on the class: tests run this method on stand-in ports
                if AX25Port._digi_too_many_vias(self, ax25_frame, tmp_cfg):
                    return True
                if AX25Port._digi_ui_dupe(self, ax25_frame, tmp_cfg):
                    return True
                if tmp_cfg.get('managed_digi', False) and (
                        uid in self._digi_connections or ax25_frame.ctl_byte.flag in ('SABM', 'SABME', 'UI')):
                    # R35 (a): a frame of a link the L3 digi did not set up (no SABM through us: running since
                    # before a switch L2 -> L3 or a restart) is repeated like the L2 digi does, not dropped
                    if uid not in self._digi_connections.keys():
                        if AX25Port._digi_blocked(self, ax25_frame):
                            return True
                        if self._block_incoming_conn:
                            LOG_BOOK.info(
                                f"*** DIGI ignored (Global)! Port: {self.port_id}, Call: {ax25_frame.from_call.call}")
                            AX25Port._ui_block_hit(self)
                            return True
                        tmp_cfg.update(dict(
                            rx_port=self,
                            digi_call=str(call.call_str),
                            digi_ssid=int(call.ssid),       # As Port-ID
                            ax25_conf=dict(ax25_conf)
                        ))
                        if ax25_frame.ctl_byte.flag == 'UI':
                            logger.debug(self._logTag + "_rx_managed_digi NewUI")
                            try:
                                AX25DigiConnection(tmp_cfg).digi_rx_handle(ax25_frame)
                            except ConnectionError:
                                logger.error(self._logTag + " NewUI: ConnectionError")
                                return False

                            return True
                        # New Digi Conn
                        if AX25Port._digi_links_full(self):
                            # R46 S5 (B5): parm_digi_max_links reached - the caller gets a DM, counted as busy
                            AX25Port.digi_count(self, 'busy')
                            if tmp_cfg.get('digi_dm_on_fail', True):        # like S10 and L3 (NETROM>AX25-39)
                                AX25Port._digi_dm_to_caller(self, ax25_frame, str(call.call_str))
                            log_throttled(logger, logging.INFO, ('digi_busy', self.port_id),
                                          self._logTag + f"DIGI {call.call_str}: {len(self._digi_connections)} "
                                                         f"digi links (parm_digi_max_links), SABM refused")
                            return True
                        if ax25_frame.digi_check_and_encode(call=call.call_str, h_bit_enc=True):
                            logger.debug(self._logTag + f"DIGI {call.call_str}: new {uid}")
                            try:
                                digi_conn = AX25DigiConnection(dict(tmp_cfg))
                                digi_conn.digi_rx_handle(ax25_frame)
                            except Exception as ex:
                                # never let a failed setup take the port thread down (like the routing digi)
                                logger.error(self._logTag + f" NewDigiConn failed: {ex!r}", exc_info=True)
                                return True
                            self._digi_connections[uid] = digi_conn
                            return True
                        logger.error(self._logTag + f"DIGI {call.call_str}: {uid} not encoded for digipeating")
                        return True

                    if ax25_frame.digi_check_and_encode(call=call.call_str, h_bit_enc=True):
                        self._digi_connections[uid].digi_rx_handle(ax25_frame)
                        return True
                    return True

                if ax25_conf.get('uid', '') not in self._digi_connections.keys():
                    if AX25Port._digi_blocked(self, ax25_frame):
                        return True
                    if ax25_frame.digi_check_and_encode(call=call.call_str, h_bit_enc=True):
                        if self._block_incoming_conn:
                            LOG_BOOK.info(
                                f"*** DIGI ignored (Global)! Port: {self.port_id}, Call: {ax25_frame.from_call.call}")
                            AX25Port._ui_block_hit(self)
                            return True
                        logger.debug(self._logTag + f" S-Digi: tmp_cfg {tmp_cfg}")
                        logger.debug(self._logTag + f" S-Digi: digi_conn {self._digi_connections.keys()}")
                        logger.debug(self._logTag + f" S-Digi: conn {self.connections.keys()}")
                        logger.debug(self._logTag + f" S-Digi: ax25_conf {ax25_conf}")
                        self.add_frame_to_digiBuff(ax25_frame)
                        return True
                    #logger.debug(self._logTag + f" S-Digi: not ax25_frame.digi_check_and_encode")
                    #logger.debug(self._logTag + f" S-Digi: tmp_cfg {tmp_cfg}")
                    #logger.debug(self._logTag + f" S-Digi: digi_conn {self._digi_connections.keys()}")
                    #logger.debug(self._logTag + f" S-Digi: conn {self.connections.keys()}")
                    #logger.debug(self._logTag + f" S-Digi: ax25_conf {ax25_conf}")
                    return True
            return False
        return False

    def digi_rows(self) -> list:
        """
        Read only (CLI USER, tables U L / U +): one dict per digipeater L2 connection of this port.
        Called from the CLI thread: works on a copy, never raises, values may be one loop old.
        src = station that connected via us, dst = target, st = TNN link state name (see _TNN_STATE_NAMES),
        byte counters of the incoming side, time = seconds since the incoming connection began.
        """
        rows = []
        for digi in self._unique_digis():
            try:
                rx_conn = digi.get_rx_conn()
                if rx_conn is None:
                    continue
                tx_conn = digi.get_tx_conn()
                start = getattr(rx_conn, 'time_start', None)
                rows.append(dict(
                    src=str(getattr(rx_conn, 'to_call_str', '')),
                    dst=str(getattr(tx_conn, 'to_call_str', '')) if tx_conn is not None else '',
                    port=int(self.port_id),
                    st=_TNN_STATE_NAMES.get(getattr(rx_conn, 'l3_state_id', None), ''),
                    rx_bytes=getattr(rx_conn, 'rx_byte_count', None),
                    tx_bytes=getattr(rx_conn, 'tx_byte_count', None),
                    time=int((datetime.datetime.now() - start).total_seconds()) if start else None,
                ))
            except Exception as e:
                logger.debug(self._logTag + f"digi_rows: {e}")
        return rows

    def buffer_stats(self) -> dict:
        """
        Read only (DEV-Logs PRIO 65 hourly port dump, TESTBBS>AX25-14 U3): lengths of the port's buffers, summed
        over its connections. Tk-free, no lock is waited for (len() of the lists as they are), never raises,
        any thread; no calls or addresses.
          connections  AX.25 connections of the port
          tx_raw_bytes data not yet packed into frames   tx_l3_frames  packed, waiting for the window
          tx_2send     frames for the next send cycle      unack / unack_max  I frames without ack (sum / most
                                                            on one connection)
          digi_buf     frames in the digi buffer           digi_links  digi connections (caller + onward)
          unproto_buf  UI frames waiting to be sent
        """
        stats = dict(port_id=getattr(self, 'port_id', None), connections=0, tx_raw_bytes=0, tx_l3_frames=0,
                     tx_2send=0, unack=0, unack_max=0, digi_buf=0, digi_links=0, unproto_buf=0)

        def _len(obj):
            try:
                return len(getattr(obj, '_buffer', obj) or ())
            except TypeError:
                return 0
        try:
            conns = []
            for _try in range(3):               # the dict may change under us (other thread): read again
                try:
                    conns = list(getattr(self, 'connections', {}).values())
                    break
                except RuntimeError:
                    continue
            stats['connections'] = len(conns)
            for conn in conns:
                unack = _len(getattr(conn, 'tx_buf_unACK', None))
                stats['unack'] += unack
                stats['unack_max'] = max(stats['unack_max'], unack)
                stats['tx_raw_bytes'] += _len(getattr(conn, 'tx_buf_rawData', None))
                stats['tx_l3_frames'] += _len(getattr(conn, '_tx_buf_l3', None))
                stats['tx_2send'] += _len(getattr(conn, 'tx_buf_2send', None))
            stats['digi_buf'] = _len(getattr(self, '_digi_buf', None))
            stats['digi_links'] = _len(getattr(self, '_digi_connections', None))
            stats['unproto_buf'] = _len(getattr(self, '_unProto_buf', None))
        except Exception as e:
            logger.debug(f"{getattr(self, '_logTag', '')}buffer_stats: {e!r}")
        return stats

    def digi_snapshot(self) -> dict:
        """
        Read only (DEV-GUI system schema, GUI>AX25-1): Tk-free, cheap, never raises, any thread.
        {'active': n, 'routes': [(from_port, to_port, src, dst)], 'frames': {'rx', 'tx', 'ui'}}
        to_port is None while the onward connection is not up. frames = digipeated frames since start
        (rx: into the digi buffer, tx: sent from it, ui: of those UI frames).
        """
        routes = []
        try:
            for digi in self._unique_digis():
                rx_conn = digi.get_rx_conn()
                if rx_conn is None:
                    continue
                tx_conn = digi.get_tx_conn()
                tx_port = getattr(getattr(tx_conn, 'own_port', None), 'port_id', None) if tx_conn is not None else None
                routes.append((int(self.port_id), tx_port,
                               str(getattr(rx_conn, 'to_call_str', '')),
                               str(getattr(tx_conn, 'to_call_str', '')) if tx_conn is not None else ''))
        except Exception as e:
            logger.debug(self._logTag + f"digi_snapshot: {e}")
        frames = dict(getattr(self, '_digi_frames', {'rx': 0, 'tx': 0, 'ui': 0}))
        return {'active': len(routes), 'routes': routes, 'frames': frames}

    def _unique_digis(self):
        """ digi connection objects of this port, each once (stored under rx and tx uid) """
        res, seen = [], set()
        for digi in list(dict(self._digi_connections).values()):
            if id(digi) not in seen:
                seen.add(id(digi))
                res.append(digi)
        return res

    def accept_digi_conn(self, uid: str):
        """ The onward link (uid) got UA: join the caller's side. Digis are stored under the uid of the
        caller's first frame, the reverse of the onward link's uid. """
        uid = reverse_uid(uid)
        if uid in self._digi_connections.keys():
            logger.debug(self._logTag + f"DIGI accept {uid}")
            return self._digi_connections[uid].add_rx_conn_cron()
        logger.error(self._logTag + f"DIGI accept: no digi for {uid} (known: {list(self._digi_connections)})")
        return False

    def delete_digi_conn(self, uid: str):
        if uid in self._digi_connections.keys():
            del self._digi_connections[uid]

    def _cleanup_digi_conn(self):
        for uid, digi_conn in list(self._digi_connections.items()):
            if digi_conn.is_done():
                try:
                    getattr(digi_conn, 'on_cleanup', lambda: None)()     # S10: DM if the setup failed
                except Exception as ex:
                    logger.error(self._logTag + f"DIGI cleanup failed: {ex!r}", exc_info=True)
                self.delete_digi_conn(uid)

    def _digi_task(self):
        self._cleanup_digi_conn()
        for uid, digi_conn in list(self._digi_connections.items()):
            if digi_conn:
                digi_conn.digi_crone()

    def get_digi_conn(self):
        return self._digi_connections

    def digi_count(self, key: str):
        """ D5 counters of frames the digi does not repeat: blocked, vias (too many), dupe (UI duplicate), sabm_copy
        (SABM served by the digi of another port, NETROM-103 F1),
        no_port (no sending port), ui_mh_drop (UI with the rule 'mh', ui_mh_rx_port off), busy (onward
        address in use, R46 L3); collision_ssid (onward link under another SSID of ours, R47); answer (own DM
        answers sent via send_digi_frame, GUI>AX25-11); local (delivered to a station of this instance, NETROM-106);
        echo (our own repeat heard back, not taken, DG83-1/2).
        In digi_snapshot()['frames']. """
        frames = self.__dict__.setdefault('_digi_frames', {})
        frames[key] = frames.get(key, 0) + 1

    def send_digi_frame(self, ax25frame):
        """ An encoded frame the managed digi answers itself (DM to the caller, S10): goes out with the
        digi wait like digipeated frames, not counted as a digipeated frame: _tx_digi_buf counts it as
        'answer', not as 'tx'/'ui' (GUI>AX25-11: the digi box showed traffic with all digis off). """
        ax25frame.digi_answer = True
        self._digi_buf.buffer_write(ax25frame)

    def add_frame_to_digiBuff(self, ax25frame):
        # print(f"Add DIGI-BUFF: {ax25frame}")
        self._digi_frames['rx'] += 1
        self._digi_buf.buffer_write(ax25frame)

    #################################################
    # Multi Channel TNC/KISS
    # Slave
    def init_multi_ch_slave(self):
        if self.multi_ch_tnc.init_multi_channel_tnc():

            return
        log_device_fail(self, 'multi channel TNC slave')

    def task_multi_ch_slave(self):
        """ Multi Channel Slave Port Task """
        self._loop_watchdog = time.time()
        self._task_Port()
        if time.monotonic() > self._TXD:
            self._tx_handler()
        elif self._rx_wait_bypass != 'off':
            self._tx_bypass_rx_wait()

    def multi_ch_process_rx_buf(self, rx_buffer: RxBuf):
        if self.tnc_channel != rx_buffer.tnc_channel:
            logger.error(self._logTag + "multi_ch_process_rx_buf: TNC Channel Error !!")
            logger.error(self._logTag + f"  Own TNC-CH: {self.multi_ch_tnc}")
            logger.error(self._logTag + f"  Buf TNC-CH: {rx_buffer.tnc_channel}")
            return
        self._process_rx_buf(rx_buffer)

    #################################################
    # Routing Tab
    """
    def _update_routingTab(self, ax25_conf: dict):
        if not ax25_conf.get('netrom_cfg', {}):
            return
        if not hasattr(self._port_handler, 'get_RoutingTable'):
            logger.error(f'Port {self.port_id}: port_handler AttributeError (get_RoutingTable)')
            return
        rTab = self._port_handler.get_RoutingTable()
        if hasattr(rTab, 'update'):
            rTab.update(ax25_conf)
        # rTab.debug_out()
        return
    """
    #################################################
    def _process_rx_buf(self, buf):
        if buf.tnc_channel != self.tnc_channel:
            """ Multi Channel TNC """
            self.multi_ch_tnc.multi_ch_rx(buf)
            return

        ax25frame = AX25Frame()
        try:
            ax25frame.decode_ax25frame(buf.raw_data)
        except AX25DecodingERROR as ex:
            self._set_rx_TXD()
            self._note_heard(None)          # garbage on the channel: it is busy
            # received garbage is not our error: one throttled WARNING per port, full frame at DEBUG
            raw = buf.raw_data or b''
            log_throttled(logger, logging.WARNING, ('ax25_decode', self.port_id),
                          f"{log_ctx(self.port_id, self.portname)} {ex}, len {len(raw)}, hex {fmt_hex(raw, 32)}")
            logger.debug(f"{log_ctx(self.port_id, self.portname)} {ex}, hex {fmt_hex(raw, 400)}, "
                         f"kiss {fmt_hex(buf.kiss_frame or b'', 400)}")
            if buf.axip_add and buf.axip_add[0]:
                get_security().report('axip', buf.axip_add[0], 'decode_error', port_id=self.port_id)
            return
        if self._axip_i_copy(ax25frame, buf):
            return                          # R43 AX25-52: a late IP copy of an I frame, before L2 sees it
        if self._rx_wants_answer(ax25frame):
            self._set_rx_digi_TXD()
        else:
            self._set_rx_TXD()
        self._note_heard(ax25frame)
        self._courtesy_notice(ax25frame)
        ax25frame.axip_add          = buf.axip_add
        self._axip_rx_seen(ax25frame)
        ax25frame_conf              = ax25frame.get_frame_conf()
        ax25frame_conf['port_id']   = int(self.port_id)
        # self._update_routingTab(ax25frame_conf)
        ax25frame.group_rx = RX_NEW
        if not self._rx_dualPort_handler(ax25_frame=ax25frame, frame_conf=ax25frame_conf):
            self._update_monitor(ax25frame=ax25frame, tx=False)
            self._mh_input(ax25frame_conf, tx=False)
            if hasattr(self._mcast_server, 'mcast_update_member_ip'):
                self._mcast_server.mcast_update_member_ip(ax25frame=ax25frame)
            self._rx_guarded(self.rx_handler, ax25frame, 'rx')
            if hasattr(self._mcast_server, 'mcast_rx'):
                self._mcast_server.mcast_rx(ax25frame=ax25frame)
        if getattr(ax25frame, 'group_rx', RX_NEW) == RX_NEW:
            # port group: a copy or our own echo is no new frame for RX-Echo (§2.7, review R16 S8)
            own_calls = get_security().own_calls    # O1: own call from a foreign path? (DEV-Security)
            if own_calls.on:
                own_calls.rx(ax25frame, self.port_id, self.port_typ)
            self._rx_guarded(lambda f: self._rx_echo(ax25_frame=f), ax25frame, 'echo')

    def _rx_guarded(self, handler, ax25frame, where: str):
        """ CORE-114 MUSS: a heard frame that cannot be encoded again (digi, RX echo, gateway: a call we never
        send, e.g. an empty sender) is dropped there - one throttled WARNING per port, place and cause with a
        count; never a port loop error. Before, a stream of such frames could close the port (LOOP_ERROR_MAX). """
        try:
            handler(ax25frame)
        except AX25EncodingERROR as ex:
            self.rx_enc_drops = getattr(self, 'rx_enc_drops', 0) + 1
            reason = getattr(ex, 'reason', '') or 'encoding'
            log_throttled(logger, logging.WARNING, ('rx_enc_drop', self.port_id, where, reason),
                          f"{log_ctx(self.port_id, self.portname)} heard frame {where} not passed on, "
                          f"{reason} ({self.rx_enc_drops} dropped so far)")

    def _axip_rx_seen(self, ax25frame):
        """ PRIO 44: AXIP port notes sender call and UDP source address (axip_watch); other ports: nothing """
        return

    def _axip_i_copy(self, ax25frame, buf) -> bool:
        """ R43 AX25-52: AXIP port drops a copy of an I frame (axip_dupe); other ports: nothing """
        return False

    def _rx_dualPort_handler(self, ax25_frame, frame_conf=None):
        """ Port group member received a frame: copy/echo filter of the group (N members), then the
        primary processes it. True: handled here (also when dropped).
        frame_conf: get_frame_conf() of the frame if the caller has it already (built once per frame) """
        group = getattr(self, 'port_group', None)
        if group is None or self.dualPort_primaryPort is None:
            return False
        result = group.rx_in(bytes(ax25_frame.data_bytes), self.port_id, call=self._group_heard_call(ax25_frame),
                             airtime_s=self._group_airtime(ax25_frame))
        ax25_frame.group_rx = result
        if result not in (RX_NEW, RX_COPY):
            # own TX heard back (echo) or not a member
            return True
        if result == RX_COPY:
            # DualPort Monitor
            self._dualPort_monitor_input(ax25frame=ax25_frame, tx=False, double=True)
            # Port statistic only: the copy was on this channel, but it is not a new frame for the
            # MH list (before: packets/bytes counted twice, ent.port = port of the LATER copy, B5)
            ax25frame_conf = frame_conf if frame_conf is not None else ax25_frame.get_frame_conf()
            self._mh_input(ax25frame_conf, tx=False, copy=True)
            return True
        # Monitor
        self._update_monitor(ax25frame=ax25_frame, tx=False)
        # DualPort Monitor
        self._dualPort_monitor_input(ax25frame=ax25_frame, tx=False)
        # MH / Port-Statistic
        ax25frame_conf = frame_conf if frame_conf is not None else ax25_frame.get_frame_conf()
        self._mh_input(ax25frame_conf, tx=False)
        primary = self.dualPort_primaryPort
        if primary is self:
            # behind the frames other members heard before (their queue): L2 must see the order of the
            # air, else a later frame heard here first overtakes an earlier one from a member -> REJ
            primary._group_rx_queue.append(ax25_frame)
            primary._group_rx_drain()
        else:
            # B4: connections, digi and pipes of the group live on the primary: no L2 work from
            # this member's thread, the primary takes the frame in its own loop (_task_Port)
            queue = primary._group_rx_queue
            maxlen = getattr(queue, 'maxlen', None)
            if isinstance(maxlen, int) and len(queue) >= maxlen:
                log_throttled(logger, logging.WARNING, ('group_rx_full', primary.port_id),
                              f"Port {primary.port_id}: port group RX queue full, oldest frame dropped")
            queue.append(ax25_frame)
        return True

    def _group_rx_drain(self):
        """ Primary: L2 processing of the frames other members received """
        queue = self._group_rx_queue
        while queue:
            self._rx_guarded(self.rx_handler, queue.popleft(), 'group')     # CORE-114 as the RX path

    ###################################################
    # TX Stuff
    def _tx_dualPort_handler(self, frame):
        """ Port group: choose the member, then send only through the group's TX lock (N35 F9):
        never two members on air at once. A frame the lock holds back waits in that member's hold
        queue (order kept) and goes out from its own loop (_group_drain_hold). """
        if not self.check_dualPort():
            return False
        tx_port = self.get_dualPort_txPort(self._group_next_hop(frame))
        with tx_port._group_guard():
            if tx_port._group_hold or not tx_port._group_tx_now(frame):
                tx_port._group_hold.append(frame)
        return True

    def _group_guard(self):
        lock = getattr(self, '_group_tx_lock', None)
        if lock is None:
            # port objects built without __init__ (tests)
            lock = self._group_tx_lock = threading.RLock()
        return lock

    def _group_port_running(self) -> bool:
        # X3b: a member restarting its device is no group route (frames would go into a dead device)
        return (bool(getattr(self, '_loop_is_running', True)) and not getattr(self, 'ende', False)
                and self.device_state != DEVICE_RECONNECTING)     # property: a slave mirrors its master

    @staticmethod
    def _group_heard_call(frame) -> str:
        """ Station heard on air: the last digi that repeated the frame, else the sender """
        for via in reversed(list(getattr(frame, 'via_calls', []) or [])):
            if via.c_bit:
                return via.call_str
        return frame.from_call.call_str

    @staticmethod
    def _group_next_hop(frame) -> str:
        """ Station that must hear our frame: first digi not yet repeated, else the destination (B8) """
        for via in list(getattr(frame, 'via_calls', []) or []):
            if not via.c_bit:
                return via.call_str
        return frame.to_call.call_str

    def _group_link_busy(self, call: str) -> bool:
        """ A link of the group's primary to call has unacked or queued frames: keep its TX member """
        primary = self.dualPort_primaryPort or self
        for conn in list(getattr(primary, 'connections', {}).values()):
            # next hop of the link, as for the frames (B8): first digi of its path, else the partner
            path = [str(v).rstrip('*') for v in (getattr(conn, 'via_calls', None) or [])]
            if (path[0] if path else getattr(conn, 'to_call_str', None)) != call:
                continue
            if getattr(conn, 'tx_buf_unACK', None) or getattr(conn, 'tx_buf_2send', None):
                return True
        return False

    def _group_airtime(self, frame) -> float:
        cfg = self._port_cfg
        return estimate_airtime(len(getattr(frame, 'data_bytes', b'') or b''), cfg.get('parm_baud', 1200),
                                txd_ms=cfg.get('parm_kiss_TXD', 30) * 10, tail_ms=cfg.get('parm_kiss_Tail', 15) * 10,
                                fec=port_tx_fec(self))

    def _group_tx_now(self, frame) -> bool:
        """ Member: ask the group for the channel and send. False: the lock holds it back """
        group = self.port_group
        if group is None or not group.tx_claim(self.port_id, bytes(frame.data_bytes), self._group_airtime(frame)):
            return False
        if self._txlock_hold or not self._radio_out(frame):
            self._txlock_keep(frame)            # P182 A: group first, then the TX lock between ports
        return True

    def _group_drain_hold(self):
        """ Member loop: send held frames while the group lets this member transmit """
        hold = self._group_hold
        with self._group_guard():
            while hold:
                if self.port_group is None:
                    # group changed while frames waited for the TX lock: L2 repeats I frames after T1
                    logger.info(f"Port {self.port_id}: port group dissolved, {len(hold)} waiting frames dropped")
                    hold.clear()
                    return
                if not self._group_tx_now(hold[0]):
                    return
                hold.popleft()

    def _tx_handler(self):
        """ Main TX-Handler """
        if not self._device_tx_ready():
            """ G4: the device asks to wait (AGWPE flow control: too many frames outstanding at the server).
                The frames stay in the L2 buffers instead of piling up unbounded at the server """
            return False
        if self._txlock_hold:
            """ P182 A: frames the TX lock between ports held back go first (they passed the port group) """
            self._txlock_drain()
            if self._txlock_hold:
                return True
        if self._group_hold:
            """ Port group hold: frames the group's TX lock held back go first """
            self._group_drain_hold()
            if self._group_hold:
                return True
        """All Connections"""
        self._dama_m_step()     # DAMA master: whose turn (no-op when off)
        if self._tx_connection_buf():
            return True
        if not self._dama_others_may_send() or not self._dama_m_others_may_send():
            """ DAMA slave: pipe, UI/beacons, digi, RX echo wait for a poll of our master; master: for a pause """
            return False
        self._tx_ui_endpoints()             # queues UI frames; they go out with the UI buffer below
        """UI Frame Buffer Like Beacons"""
        if self._tx_UI_buf():
            return True
        """DIGI"""
        if self._tx_digi_buf():
            return True
        """RX-Echo"""
        if self._tx_rxecho_buf():
            return True
        return False

    @staticmethod
    def _nr_at_tx(conn, frame):
        """ N(R) = V(R) now (AX25Conn.nr_at_tx); stand-in conns of tests without it send as built """
        nr_at_tx = getattr(type(conn), 'nr_at_tx', None)
        if nr_at_tx is not None and isinstance(getattr(conn, 'vr', None), int):
            nr_at_tx(conn, frame)

    def _tx_connection_buf(self):
        for conn_id, conn in self.connections.items():
            if time.time() < conn.t2:
                continue
            snd_buf = list(conn.tx_buf_ctl) + list(conn.tx_buf_2send)
            if not snd_buf:
                continue
            if not self._dama_may_send(conn, snd_buf) or not self._dama_m_may_send(conn, snd_buf):
                continue
            # TODO Buffer handling in ax25Conn
            conn.tx_buf_ctl = []
            conn.tx_buf_2send = []
            conn.REJ_is_set = False
            note_tx = getattr(type(conn), 't2_note_tx', None)     # R50 T2 gap check: our answer is handed
            if note_tx is not None:
                note_tx(conn)
            for el in snd_buf:
                # if el.digi_call and conn.is_link:
                try:
                    AX25Port._nr_at_tx(conn, el)
                    if conn.digi_call:
                        # TODO Just check for digi_call while encoding
                        # print(conn.digi_call)
                        el.digi_check_and_encode(call=conn.digi_call, h_bit_enc=True)
                    else:
                        el.encode_ax25frame()
                except Exception as ex:
                    logger.error(f"Port {self.port_id}: encoding frame failed: {ex!r}", exc_info=True)
                    continue
                el.tx_conn = conn       # R41 TX confirmation: the driver maps its frame_id to this link
                try:
                    self.tx(frame=el)
                except AX25DeviceFAIL as e:
                    raise e
            return True # CHECKME !!! Just one connection at fnc-call ??
        return False

    @property
    def _rx_wait_bypass(self) -> str:
        """ PRIO 50, port switch parm_rx_wait_bypass (off by default): which answers may go before the wait
        after RX (parm_TXD) ran out. Read each time: a change in the port window applies at once. """
        mode = str((getattr(self, '_port_cfg', None) or {}).get('parm_rx_wait_bypass', 'off')).strip().lower()
        return mode if mode in RX_WAIT_BYPASS_MODES else 'off'

    def _bypass_frames(self, conn, mode: str) -> list:
        """ frames of tx_buf_ctl that may go before the wait after RX: responses with F to a poll of the peer
        (RR/RNR/REJ F; 'poll' and 'ack'), and with 'ack' a due ack RR/RNR. Never I frames, commands (our own
        poll), U frames or frames of a link that is not up. """
        if getattr(conn, 'l3_state_id', 0) < 5 or time.time() < conn.t2:
            return []
        frames = []
        for frame in list(conn.tx_buf_ctl):
            ctl = frame.ctl_byte
            if ctl.cmd or ctl.flag not in ('RR', 'RNR', 'REJ'):
                continue
            if ctl.pf or (mode == 'ack' and ctl.flag in ('RR', 'RNR')):
                frames.append(frame)
        return frames

    def _tx_bypass_rx_wait(self) -> bool:
        """ PRIO 50 (Teil 2/3): during the wait after RX (parm_TXD, PoPT's own channel guard, in no standard)
        an answer the peer waits for goes out at once: AX.25 2.2 answers a poll at the earliest opportunity;
        TNN and Linux know no wait after RX. Only that answer: I frames of the link, UI, pipe, digi and RX echo
        keep waiting, and _TXD stays. Not with DAMA (it rules the channel), held port group frames or a device
        that asks to wait. Risk (why it is off by default): on a simplex channel a third station whose burst is
        still running is not guarded. """
        mode = self._rx_wait_bypass
        if mode == 'off' or getattr(self, '_dama', None) is not None or getattr(self, '_dama_m', None) is not None:
            return False
        if getattr(self, '_group_hold', None) or self._txlock_hold or not self._device_tx_ready():
            return False
        for conn in list(self.connections.values()):
            frames = self._bypass_frames(conn, mode)
            if not frames:
                continue
            conn.tx_buf_ctl = [frame for frame in conn.tx_buf_ctl if frame not in frames]
            conn.REJ_is_set = conn.REJ_is_set and not any(f.ctl_byte.flag == 'REJ' for f in frames)
            for frame in frames:
                try:
                    AX25Port._nr_at_tx(conn, frame)
                    if conn.digi_call:
                        frame.digi_check_and_encode(call=conn.digi_call, h_bit_enc=True)
                    else:
                        frame.encode_ax25frame()
                except Exception as ex:
                    logger.error(f"Port {self.port_id}: encoding frame failed: {ex!r}", exc_info=True)
                    continue
                frame.tx_conn = conn    # R41 TX confirmation (as in _tx_connection_buf)
                self.tx(frame=frame)
            return True
        return False

    def _tx_UI_buf(self):
        if self._unProto_buf.is_empty:
            return False

        n = 0
        max_frame = self._port_cfg.get('parm_MaxFrame', 2)
        while not self._unProto_buf.is_empty and n < max_frame:
            fr = self._unProto_buf.buffer_read
            try:
                self.tx(frame=fr)
            except AX25DeviceFAIL as e:
                raise e
            # MaxFrame per TX round, as in _tx_digi_buf (before: n stayed 0, all UI frames in one round)
            n += 1
        return True

    def _tx_digi_buf(self):
        if self._digi_buf.is_empty or time.monotonic() < self._digi_TXD:
            return False

        n = 0
        max_frame = self._port_cfg.get('parm_MaxFrame', 2)
        while not self._digi_buf.is_empty and n < max_frame:
            fr = self._digi_buf.buffer_read
            try:
                self.tx(frame=fr)
            except AX25DeviceFAIL as e:
                raise e
            if getattr(fr, 'digi_answer', False):
                self.digi_count('answer')       # own answer (DM), no digi traffic
            else:
                self._digi_frames['tx'] += 1
                if getattr(getattr(fr, 'ctl_byte', None), 'flag', '') == 'UI':
                    self._digi_frames['ui'] += 1
            n += 1
        return True

    def _tx_rxecho_buf(self):
        tr = False
        # RX-Echo
        if self.port_id in self._popt_handler.port_manager.rx_echo.keys():
            for fr in self._popt_handler.port_manager.rx_echo[self.port_id].tx_buff:
                try:
                    self.tx(frame=fr)
                    tr = True
                except AX25DeviceFAIL as e:
                    raise e
                except AX25EncodingERROR:
                    logger.error('Encoding Error: ! MSG to short !')
                # Monitor
                # self._gui_monitor(ax25frame=fr, tx=True)
            self._popt_handler.port_manager.rx_echo[self.port_id].tx_buff = []
        return tr

    def _rx_echo(self, ax25_frame):
        if self._popt_handler.port_manager.rx_echo_on:
            self._popt_handler.port_manager.rx_echo_input(ax_frame=ax25_frame, receiving_port_id=self.port_id)

    ##########################################################
    # Device state
    @property
    def device_is_running(self) -> bool:
        return getattr(self, '_device_is_running', False)

    @device_is_running.setter
    def device_is_running(self, running):
        """ All drivers set this when the TNC link (serial device, KISS-TCP socket ...) goes up or
        down. A port group is told on every change (PortGroup.set_member_up, warning 'down'). """
        running = bool(running)
        changed = running != getattr(self, '_device_is_running', None)
        self._device_is_running = running
        if changed:
            self._group_report_up()

    @property
    def device_state(self) -> str:
        """ X3b: DEVICE_RUNNING / _RECONNECTING / _FAILED / _CLOSED. A multi channel slave mirrors its master """
        master = self._multi_ch_master()
        if master is not None:
            return master.device_state
        state = getattr(self, '_device_state', '')
        if state:
            return state
        if self.device_is_running and getattr(self, '_loop_is_running', False) and not getattr(self, 'ende', False):
            return DEVICE_RUNNING
        return DEVICE_CLOSED

    def device_up(self) -> bool:
        return self.device_state == DEVICE_RUNNING

    def device_status(self) -> dict:
        """ X3b: for the port overview / GUI (G6): state, last error, attempts, next attempt (monotonic, 0) """
        master = self._multi_ch_master()
        if master is not None:
            return master.device_status()
        return dict(state=self.device_state, error=getattr(self, 'device_error', ''),
                    retries=getattr(self, 'device_retries', 0), next_try=getattr(self, 'device_next_try', 0.0))

    def _multi_ch_master(self):
        mc = getattr(self, 'multi_ch_tnc', None)
        if mc is None or not getattr(mc, 'is_multi_ch_slave', False):
            return None
        master = getattr(mc, 'multi_ch_master_port', None)
        return master if master is not None and master is not self else None

    def _group_report_up(self, up=None):
        """ Tell the port group whether our device runs (up None: device_is_running). Never raises
            (called from every driver). """
        group = getattr(self, 'port_group', None)
        hook = getattr(group, 'set_member_up', None)
        if not callable(hook):
            return
        try:
            hook(self.port_id, self.device_is_running if up is None else bool(up))
        except Exception as ex:
            logger.debug(f"Port {getattr(self, 'port_id', '?')}: port group set_member_up: {ex!r}")

    ##########################################################
    # DualPort
    def reset_dualPort(self):
        """ Called fm PortHandler: leave the port group (all members) """
        for port in list(getattr(self, 'portGroup_ports', {}).values()) or [self]:
            port._leave_group()
        self._leave_group()

    def _leave_group(self):
        """ May run in any thread (settings window, port manager, closing port) and takes NO lock: a
        member never waits for another member's TX lock (review R17 S-A deadlock, S-C GUI freeze).
        No L2 work here: frames in _group_rx_queue stay for this port's own loop (B4); held frames are
        dropped by this port's own loop (_group_drain_hold sees port_group None). """
        self.port_group = None
        self.dualPort_cfg = {}
        self.dualPort_primaryPort = None
        self.dualPort_secondaryPort = None
        self.portGroup_ports = {}

    def _group_member_lost(self):
        """ This member closes (also after a device error): it leaves; the running members stay ONE
        group with the same PortGroup (TX lock state kept). Primary gone: the first remaining member
        able to send stands in. Fewer than 2 left: the group ends (review R16 M1). """
        with GROUP_CHANGE_LOCK:
            self._group_member_lost_locked()

    def _group_member_lost_locked(self):
        group = getattr(self, 'port_group', None)
        if group is None:
            return
        ports = {p: port for p, port in dict(self.portGroup_ports).items()
                 if port is not self and port._group_port_running()}
        self._leave_group()
        members = [p for p in group.members if p in ports]
        senders = [p for p in members if p not in group.rx_only]
        if len(members) < 2 or not senders:
            for port in ports.values():
                if port.port_group is group:
                    port._leave_group()
            logger.warning(f"Port group {group.cfg_primary}: port {self.port_id} closed, group ends")
            return
        prim = group.primary if group.primary in senders else senders[0]
        group.update_cfg(dict(group.cfg, primary=prim, members=[prim] + [p for p in members if p != prim],
                              cfg_primary=group.cfg_primary))
        if not ports[prim].set_portGroup(group, ports):
            for port in ports.values():
                port._leave_group()
            return
        logger.warning(f"Port group {group.cfg_primary}: port {self.port_id} closed, "
                       f"group goes on with ports {group.members}, primary {prim}")

    def set_portGroup(self, group: PortGroup, ports: dict) -> bool:
        """ Called fm PortHandler on the primary: ports {port_id: port} of all members """
        members = [p for p in group.members if p in ports]
        if group.primary not in members or len(members) < 2 or ports[group.primary] is not self:
            return False
        ports = {p: ports[p] for p in members}
        secondary = ports[[p for p in members if p != group.primary][0]]
        compat = dict(group.cfg, primary_port_id=group.primary, secondary_port_id=secondary.port_id)
        for port in ports.values():
            port.port_group = group
            port.portGroup_ports = ports
            port.dualPort_cfg = compat
            port.dualPort_primaryPort = self
            port.dualPort_secondaryPort = secondary
        for port in ports.values():
            port._group_report_up()     # the group learns the current device state of each member
        return True

    def set_dualPort(self, conf: dict, secondary_port):
        """ Old 2-port call: builds a port group of self + secondary_port """
        if not all((conf, secondary_port)):
            return False
        from ax25.ax25_ports.port_group import portgroup_cfg_from_dualport
        conf = dict(conf, primary_port_id=self.port_id, secondary_port_id=secondary_port.port_id)
        group_cfg = portgroup_cfg_from_dualport({self.port_id: conf}).get(self.port_id)
        if not group_cfg:
            return False
        return self.set_portGroup(PortGroup(group_cfg), {self.port_id: self, secondary_port.port_id: secondary_port})

    def is_dualPort(self):
        """ Called fm PortHandler """
        return self.check_dualPort()

    def is_dualPort_primary(self):
        """ Called fm PortHandler """
        if self.check_dualPort():
            return bool(self.dualPort_primaryPort == self)
        return False

    def get_dualPort_primary(self):
        """ Called fm PortHandler """
        if self.check_dualPort():
            return self.dualPort_primaryPort
        return None

    def check_dualPort(self):
        return bool(getattr(self, 'port_group', None) is not None and self.dualPort_primaryPort is not None)

    def get_dualPort_txPort(self, call=''):
        """ Member that sends to call (next hop): PortGroup.choose_tx (§2.5, D2) """
        # read once: a member closing in another thread sets these to None/{} (review R17b TOCTOU)
        group, ports, primary = self.port_group, self.portGroup_ports, self.dualPort_primaryPort
        if group is None or primary is None:
            return self
        port_id, _reason = group.choose_tx(call, busy=self._group_link_busy(call))
        port = ports.get(port_id)
        if port is None or not port._group_port_running():
            # a closing primary is no target either: its hold queue would never be sent (R17 nit)
            return primary if primary is not None and primary._group_port_running() else self
        return port

    def _group_hand_back(self):
        """ Stand-in primary (the configured one did not run): hand the group back to the configured
        primary once it runs again and this port has no links left; links on the stand-in would
        otherwise get a DM from the new primary (review R17 S-B). Own loop, every HAND_BACK_CHECK_S. """
        group = self.port_group
        if group is None or group.primary != self.port_id or group.cfg_primary == self.port_id:
            return
        now = time.monotonic()
        if now < getattr(self, '_group_hand_back_t', 0.0):
            return
        self._group_hand_back_t = now + HAND_BACK_CHECK_S
        if self.connections or getattr(self, '_digi_connections', None):
            return
        back = self.portGroup_ports.get(group.cfg_primary)
        if back is None or not back._group_port_running():
            return
        with GROUP_CHANGE_LOCK:
            if self.port_group is not group:
                return
            members = [back.port_id] + [p for p in group.members if p != back.port_id]
            group.update_cfg(dict(group.cfg, primary=back.port_id, members=members, cfg_primary=group.cfg_primary))
            if not back.set_portGroup(group, dict(self.portGroup_ports)):
                return
        logger.info(f"Port group {group.cfg_primary}: port {self.port_id} hands the group back to port {back.port_id}")

    def _dualPort_monitor_input(self, ax25frame, tx: bool, double=False):
        if not self.check_dualPort():
            return
        data = dict(
            tx=bool(tx),
            ax25frame=dict(ax25frame.get_frame_conf()),
            frame_rawData=bytes(ax25frame.data_bytes)
        )
        if not double:
            self._dualPort_monitor_insert(data)
            return
        self._dualPort_monitor_update(data)

    def _dualPort_monitor_update(self, data: dict):
        primary = self.dualPort_primaryPort
        with primary.dualPort_monitor_lock:
            buf = primary.dualPort_monitor_buf
            is_prim = self.is_dualPort_primary()
            self_port_index = int(not is_prim)
            sec_port_index = int(is_prim)
            if buf:
                temp_data = buf[-1]
                if (not temp_data[self_port_index] and temp_data[sec_port_index]
                        and temp_data[sec_port_index]['frame_rawData'] == data['frame_rawData']):
                    temp_data[self_port_index] = data
                    return
            self._dualPort_monitor_append(primary, data)

    def _dualPort_monitor_insert(self, data: dict):
        primary = self.dualPort_primaryPort
        with primary.dualPort_monitor_lock:
            self._dualPort_monitor_append(primary, data)

    def _dualPort_monitor_append(self, primary, data: dict):
        """ under primary.dualPort_monitor_lock """
        buf = primary.dualPort_monitor_buf
        buf.append([data, {}] if self.is_dualPort_primary() else [{}, data])
        if len(buf) > GROUP_MON_MAX + GROUP_MON_SLACK:
            # in place and only every GROUP_MON_SLACK frames (before: a new list of 10000 per frame)
            del buf[:-GROUP_MON_MAX]

    def dualPort_monitor_take(self) -> list:
        """ Primary, for the port group monitor window: all entries since the last call (thread-safe) """
        with self.dualPort_monitor_lock:
            entries = list(self.dualPort_monitor_buf)
            del self.dualPort_monitor_buf[:]
            return entries

    def dualPort_monitor_clear(self):
        with self.dualPort_monitor_lock:
            del self.dualPort_monitor_buf[:]

    ############################################################
    # L3 Connection
    @staticmethod
    def outgoing_path(link_conn, via_calls) -> list:
        """ the digi path build_new_connection uses: a link (connect on from a connection) goes out via our own
            station first ('<my_call>-<port_id>', or my_call_str on port 0). For a check before the connect
            (R41 3a, duplicate_digi in ax25/ax25_l2/ax25_path.py) """
        via_calls = list(via_calls or [])
        if link_conn:
            if link_conn.port_id:
                digi_call = f'{link_conn.my_call}-{link_conn.port_id}'
            else:
                digi_call = link_conn.my_call_str
            via_calls = [digi_call] + via_calls
        return via_calls

    def build_new_connection(self,
                             own_call: str,
                             dest_call: str,
                             via_calls: list,
                             axip_add: (str, int) = ('', 0),
                             link_conn=None,
                             stat_cfg_fallback: str = '',
                             # digi_conn=None
                             ):

        via_calls = AX25Port.outgoing_path(link_conn, via_calls)
        if link_conn and not via_calls:
            return False
        dup = duplicate_digi(via_calls)
        if dup:
            # R41 3a (live capture 22.12.): every frame would go twice over the same digi
            logger.warning(f"Port {self.port_id}: connect {own_call} > {dest_call} refused, "
                           f"digi {dup} twice in the path {','.join(str(v) for v in via_calls)}")
            return False
        ax_frame = AX25Frame(dict(
            from_call_str=str(own_call),
            to_call_str=str(dest_call),
            via_calls=list(via_calls),
            axip_add=tuple(axip_add),
        ))

        # a remote user connects on with his own call: use the config of the station he came in on
        stat_fallback = str(getattr(link_conn, 'my_call_str', '') or '') if link_conn else str(stat_cfg_fallback or '')
        conn = self._new_connection(ax25_frame=ax_frame, stat_cfg_fallback=stat_fallback)
        if not conn:
            return False
        if link_conn:
            conn.is_link_remote = True
            if conn.new_link_connection(link_conn):
                if link_conn.new_link_connection(conn):
                    return conn
            return False
        return conn

    @staticmethod
    def _is_own_station_call(call: str) -> bool:
        """ R46 L1: base call of one of our stations (station configs). Only then may an outgoing link take the
        next free SSID when its address is in use. Without the config (stand-in): as before """
        try:
            keys = list(POPT_CFG.get_stat_CFG_keys())
        except Exception:      # stand-in config without station table (tests, early start): behave as before
            return True
        base = str(call or '').split('-')[0]
        return any(str(key).split('-')[0] == base for key in keys)

    def _new_connection(self, ax25_frame, stat_cfg_fallback: str = ''):
        """ New Outgoing Connection """
        ax25_frame.ctl_byte.SABMcByte()
        try:
            ax25_frame.encode_ax25frame()  # TODO Not using full encoding to get UID
        except AX25EncodingERROR as e:
            logger.warning(f"Port {self.port_id}: new_connection ERROR {e}")
            logger.warning(f"Port {self.port_id}: new_connection destCall {ax25_frame.to_call}")
            logger.warning(f"Port {self.port_id}: new_connection via_calls {ax25_frame.via_calls}")
            return False

        own_call = AX25Port._is_own_station_call(ax25_frame.from_call.call)
        while True:
            if ax25_frame.from_call.call_str != ax25_frame.to_call.call_str and \
                    AX25Port._conn_reserve(self, ax25_frame.addr_uid):
                break
            if not own_call:
                # R46 L1 (BEFUND_DIGI_L2_R46 B6): the call is not ours but the caller's (digi, connect on from
                # the node, L4 downlink). Another SSID would log him in at the target as another station
                logger.warning(f"Port {self.port_id}: link {ax25_frame.addr_uid} exists, "
                               f"{ax25_frame.from_call.call_str} is no own call: refused, SSID kept")
                return False

            logger.warning(f"Port {self.port_id}: Same UID !! {ax25_frame.addr_uid}")
            ax25_frame.from_call.call_str = ''
            ax25_frame.from_call.ssid += 1
            try:
                ax25_frame.from_call.enc_call()
            except AX25EncodingERROR:
                return False
            if ax25_frame.from_call.ssid > 15:
                logger.warning("Port {}: Same UID - No free SSID !! uid: {} - SSID: {}".format(self.port_id, ax25_frame.addr_uid, ax25_frame.from_call.ssid))
                return False
            try:
                ax25_frame.encode_ax25frame()  # TODO Not using full encoding to get UID
            except AX25EncodingERROR:
                logger.error("AX25EncodingError: AX25Port Nr:({}): new_connection()".format(self.port_id))
                raise AX25EncodingERROR(self)
        # try:
        #     conn = AX25Conn(ax25_frame, rx=False, port=self)
        # except AX25ConnectionERROR:
        #     return False
        uid = ax25_frame.addr_uid
        try:
            conn = AX25Conn(ax25_frame, rx=False, port=self, stat_cfg_fallback=stat_cfg_fallback)
        except ConnectionError:
            AX25Port._conn_unreserve(self, uid)
            logger.error(f"Port {self.port_id}: new_connection no station config for {ax25_frame.from_call.call_str}")
            return False
        except BaseException:
            AX25Port._conn_unreserve(self, uid)
            raise
        # conn.digi_call = digi_call
        # conn.cli.change_cli_state(1)
        AX25Port._conn_enter(self, uid, conn)
        return conn

    # CORE-339 (flake core328, ws2): a new link's address is reserved before its AX25Conn is built and entered
    # after it. Before, the check 'address free' came before the build (0.5 s under load) and the entry after it:
    # the routing link of B to A (core thread) overwrote the link A had just set up to B (port thread) - two L2
    # links for one address, B's routing on the dead one. The lock guards only these dict / set steps, nothing
    # is built, sent or called under it (KOORDINATION>CORE-340: no deadlock with the connection manager's
    # channel lock or the routing engine). Stand-in ports of tests get lock and set on first use.
    def _conn_tab(self):
        lock = self.__dict__.get('_conn_tab_lock')
        if lock is None:
            lock = self.__dict__.setdefault('_conn_tab_lock', threading.Lock())
        return lock, self.__dict__.setdefault('_conn_building', set())

    def _conn_reserve(self, uid, both_ways=True) -> bool:
        """ True: the address has no link and none is being built - it is reserved now. both_ways: the reverse
            address counts as well (an outgoing link; its SSID loop as before). An incoming SABM checks its own
            address only (R83-1 B3): an outgoing link and the peer's incoming one of the same pair share the uid
            (CORE-339 race); the reverse uid is the other end of a self-connect (MD2AAA-2 > MD2AAA in one port),
            which is a link of its own on its own channel """
        lock, building = AX25Port._conn_tab(self)
        back = reverse_uid(uid) if both_ways else None
        with lock:
            if uid in building or uid in self.connections or (
                    back is not None and (back in building or back in self.connections)):
                return False
            building.add(uid)
            return True

    def _conn_unreserve(self, uid):
        lock, building = AX25Port._conn_tab(self)
        with lock:
            building.discard(uid)

    def _conn_enter(self, uid, conn):
        lock, building = AX25Port._conn_tab(self)
        with lock:
            self.connections[uid] = conn
            building.discard(uid)

    def del_connections(self, conn):
        self._popt_handler.connection_manager.del_link(conn.uid)
        for conn_uid in list(self.connections.keys()):
            if conn == self.connections[conn_uid]:
                del self.connections[conn_uid]
                self._courtesy_keep(conn)
                return

    # RNR courtesy counters per port (AX25_RNR_HOEFLICHKEIT 7): the sum of the links that left plus the live ones
    def _courtesy_keep(self, conn):
        stats = _courtesy_of(conn)
        if not stats:
            return
        totals = self.__dict__.setdefault('_courtesy_ended', dict(time_s=0.0, starts=0, max_ends=0, links=0))
        totals['time_s'] = round(totals['time_s'] + float(stats.get('time_s', 0.0)), 1)
        totals['starts'] += int(stats.get('starts', 0))
        totals['max_ends'] += int(stats.get('max_ends', 0))
        totals['links'] += 1

    def courtesy_totals(self) -> dict:
        """ since the port started: time_s in courtesy RNR, starts, max_ends (upper limit), links (that ever held a
            peer), holding (links holding now) """
        ended = dict(self.__dict__.get('_courtesy_ended') or dict(time_s=0.0, starts=0, max_ends=0, links=0))
        out = dict(ended, holding=0)
        for conn in list(self.connections.values()):
            stats = _courtesy_of(conn)
            if not stats:
                continue
            out['time_s'] = round(out['time_s'] + float(stats.get('time_s', 0.0)), 1)
            out['starts'] += int(stats.get('starts', 0))
            out['max_ends'] += int(stats.get('max_ends', 0))
            out['links'] += 1
            out['holding'] += 1 if stats.get('holding') else 0
        return out

    def request_disco(self, conn, hard=False):
        """ Disconnect conn from another thread (shutdown/reinit step, PRIO 34): done in the port loop.
        soft: conn_disco() once - send what is queued, then DISC (T1/N2), the link leaves port.connections
        with UA/DM or after N2. hard: DISC once without waiting; the link leaves at once, also with lines
        not yet shown in the QSO window. Without a running port loop it is done here. """
        if not getattr(self, '_loop_is_running', False):
            self._disco_now(conn, hard)
            return
        self._disco_requests.append((conn, bool(hard)))
        if not getattr(self, '_loop_is_running', False):
            # the loop ended between the check and the append: nobody else takes it (review R22a)
            self._disco_drain()

    def _port_thread(self):
        """ The thread that works on the links of this port: the port loop, for a multi channel slave the
        loop of its master. None: no loop was started (tests, simulations). """
        thread = getattr(self, '_loop_thread', None)
        if thread is None:
            mc = getattr(self, 'multi_ch_tnc', None)
            master = getattr(mc, 'multi_ch_master_port', None) if getattr(mc, 'is_multi_ch_slave', False) else None
            if master is not None and master is not self:
                thread = getattr(master, '_loop_thread', None)
        return thread

    def request_conn_task(self, conn, fn, args=(), key=None) -> bool:
        """ D6 (S7): a job for a link of this port (fn(*args), e.g. RNR, end of the linked side, CLI state)
        from any thread - the digi on another port, the NET/ROM core or routing worker, the shutdown.
        Done in the port loop like request_disco; at once when called in the port thread already, when no
        loop runs (closed, shutdown) or none was started (tests, simulations).
        key: at most one pending job of this kind per link. False: dropped, the same job is pending. """
        thread = self._port_thread()
        if thread is None or thread is threading.current_thread() or not getattr(self, '_loop_is_running', False):
            self._conn_task_run(conn, fn, args)
            return True
        with self._conn_task_lock:
            if key is not None:
                if (id(conn), key) in self._conn_task_keys:
                    return False
                self._conn_task_keys.add((id(conn), key))
            self._conn_tasks.append((conn, fn, tuple(args), key))
        if not getattr(self, '_loop_is_running', False):
            # the loop ended between the check and the append: nobody else takes it (as request_disco)
            self._conn_task_drain()
        return True

    def _conn_task_drain(self):
        while True:
            with self._conn_task_lock:
                if not self._conn_tasks:
                    return
                conn, fn, args, key = self._conn_tasks.popleft()
                if key is not None:
                    self._conn_task_keys.discard((id(conn), key))
            self._conn_task_run(conn, fn, args)

    def _conn_task_run(self, conn, fn, args):
        try:
            fn(*args)
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('conn_task', self.port_id),
                          f"Port {self.port_id}: job {getattr(fn, '__name__', fn)} for "
                          f"{getattr(conn, 'uid', '?')} failed: {ex!r}", exc_info=True)

    def _disco_drain(self):
        queue = self._disco_requests
        while queue:
            conn, hard = queue.popleft()
            try:
                self._disco_now(conn, hard)
            except Exception as ex:
                logger.error(f"Port {self.port_id}: disconnect of {getattr(conn, 'uid', '?')} failed: {ex!r}",
                             exc_info=True)

    def _disco_now(self, conn, hard):
        # by object, not by conn.uid: an incoming link is kept under the reversed uid (CORE>AX25-37: the soft
        # disconnect of the shutdown never found it, every link waited for disconnect_timeout, then forced)
        if not any(link is conn for link in list(self.connections.values())):
            return
        if not hard:
            if not getattr(conn, '_await_disco', False) and conn.l3_state_id != 4:
                conn.conn_disco()       # once only: a second call would be the hard one
            return
        conn.cleanup_force = True
        if conn.l3_state_id not in (2, 4) and not getattr(conn, '_await_disco', False):
            conn.conn_disco()
        conn.conn_disco()               # DISC once, state 1 -> conn_cleanup
        if not getattr(self, '_loop_is_running', False):
            # nobody sends the DISC any more: do not keep the link for it
            conn.tx_buf_ctl = []
            conn.conn_cleanup()

    def disco_all_conns(self):
        # called from the reinit/close thread: while the port loop runs, the hard disconnect is done there
        # (request_disco), not here beside it (two threads on one link's state and buffers)
        in_loop = getattr(self, '_loop_is_running', False) is True and callable(getattr(self, 'request_disco', None)) \
            and threading.current_thread() is not self._port_thread()
        for uid, conn in dict(self.connections).items():
            conn: AX25Conn
            if in_loop:
                self.request_disco(conn, hard=True)
                continue
            conn.conn_disco()
            conn.conn_disco()   # Force Disco
        n = 0
        while self.connections and n < 10:
            time.sleep(0.5)
            n += 1
            if n > 9:
                # Make sure that loop is ending in any case
                logger.warning(f"Port {self.port_id}: Station Disco while Port closing failed.")
                break

    ####################################################################
    # L2 AX25 Frame
    def send_UI_frame(self,
                      own_call,
                      add_str: str,
                      text: bytes,
                      cmd_poll=(False, False),
                      pid=0xF0,
                      axip_add=None,
                      digi=False
                      ):
        if not own_call:
            logger.error("send_UI_frame: No own_call!")
            return False
        if not add_str:
            logger.error("send_UI_frame: No add_str!")
            return False
        if not text:
            logger.error("send_UI_frame: No text/payload!")
            return False
        raw_pid = pid
        try:
            # a saved beacon may hold the PID as text ('0xF0'): taken as a number, as before
            pid = int(pid, 0) if isinstance(pid, str) else (None if isinstance(pid, bool) else int(pid))
        except (TypeError, ValueError):
            pid = None
        if pid is None or not 0x01 <= pid <= 0xFF:
            logger.error(f"Port {self.port_id}: UI frame not sent: bad PID {raw_pid!r}")
            return False
        tmp = add_str.upper().split(' ')
        dest_call = tmp[0].replace(' ', '')
        via_calls = []
        if len(tmp) > 1:
            via_calls = tmp[1:]
        if not axip_add:
            if via_calls:
                axip_add = self._mh.get_AXIP_fm_DB_MH(call_str=via_calls[0])
            else:
                axip_add = self._mh.get_AXIP_fm_DB_MH(call_str=dest_call)
        targets = [tuple(axip_add)]
        if (self.port_typ == 'AXIP' and not (axip_add and axip_add[0])
                and getattr(self, '_mcast_server', None) is None):
            # no address (beacon to STATUS/MAIL/ID ...): to the AXIP addresses of the routing links of this port,
            # like TNN sends broadcasts over AXIP to its routes (B1, R37); a multicast port stays as before
            targets = AX25Port._ui_routing_targets(self, via_calls[0] if via_calls else dest_call)
            if not targets:
                return False
        sent = False
        for target in targets:
            frame = AX25Frame(
                dict(
                    from_call_str=str(own_call),
                    to_call_str=str(dest_call),
                    via_calls=list(via_calls),
                    axip_add=tuple(target),
                )
            )
            frame.ctl_byte.UIcByte()
            if pid in frame.pid_byte.pac_types.keys():
                frame.pid_byte.pac_types[pid]()
            else:
                # B-0566 (PACSAT 0xBB/0xBD, PACSAT_BROADCAST 3.5/3.6): the PID as given, the decoder names it.
                # Before: every PID outside pac_types went out as F0 without a word
                frame.pid_byte.decode(pid)
            frame.ctl_byte.cmd, frame.ctl_byte.pf = cmd_poll
            frame.payload = text
            frame.from_call.call_str = own_call
            frame.to_call.call_str = dest_call
            try:
                frame.encode_ax25frame(digi=digi)
            except AX25EncodingERROR as ex:
                # our own UI frame (beacon, CLI, script): an error of ours, not of the channel (CORE-114)
                # key: port and fixed reason (a typed destination must not grow the throttle, Security KANN 1)
                reason = getattr(ex, 'reason', '') or 'encoding'
                log_throttled(logger, logging.ERROR, ('ui_tx_enc', self.port_id, reason),
                              f"Port {self.port_id}: UI frame {own_call}>{dest_call} not sent: {reason}")
                return False
            except (UnicodeEncodeError, ValueError) as e:
                # a call with non ASCII characters or a broken SSID (Security SOLL to validate_ax25Call): no frame,
                # no exception into the beacon or CLI caller
                logger.warning(f"Port {self.port_id}: UI frame to {dest_call!r} not sent, bad address: {e}")
                return False
            self._unProto_buf.buffer_write(frame)
            sent = True
        return sent

    def _ui_routing_targets(self, dest_call: str) -> list:
        """ AXIP port, UI frame without address: AXIP addresses of the routing links of this port (DEV-NetRom,
        engine.ui_axip_targets). None: one WARNING per port and destination, the frame is not sent (before: dropped
        without a word). Never an address of the user DB that is no routing link. """
        get_engine = getattr(self._popt_handler, 'get_routing_engine', None)
        engine = get_engine() if get_engine else None
        targets = []
        if engine is not None and getattr(engine, 'enabled', False):
            try:
                targets = [tuple(t) for t in engine.ui_axip_targets(self.port_id)]
            except Exception as ex:
                logger.error(self._logTag + f'AXIP: routing link addresses for UI failed: {ex!r}', exc_info=True)
                targets = []
        if not targets:
            warned = self.__dict__.setdefault('_ui_no_axip_warned', set())
            if dest_call not in warned:
                warned.add(dest_call)
                logger.warning(self._logTag + f'AXIP: UI to {dest_call} not sent, no AXIP address and no routing '
                                              f'link on port {self.port_id}')
        return targets

    def send_app_frame(self, frame) -> bool:
        """ Ready frame of an application for this port (TNC2-EMU KISS bridge, DEV-TNC PRIO 29):
        goes out on the TX path of the UI frames (port loop: CSMA, DAMA, port group, monitor).
        frame: decoded AX25Frame with data_bytes; the caller has checked the sender.
        Thread: any (ListBuffer is locked). False: port not running. """
        if not self._loop_is_running or not self.device_is_running or not getattr(frame, 'data_bytes', b''):
            return False
        self._unProto_buf.buffer_write(frame)
        return True

    def send_DM_frame(self, ax25_frame_cfg: dict):
        vias = list(ax25_frame_cfg.get('via_calls_str', []))
        vias.reverse()
        frame = AX25Frame(
            dict(
                from_call_str=str(ax25_frame_cfg.get('to_call_str', '')),
                to_call_str=str(ax25_frame_cfg.get('from_call_str', '')),
                via_calls=vias,
                axip_add=tuple(ax25_frame_cfg.get('axip_add', ('', 0))),
            )
        )
        frame.ctl_byte.DMcByte()

        #frame.ctl_byte.cmd, frame.ctl_byte.pf = False, False
        #frame.from_call.call_str = own_call
        #frame.to_call.call_str = dest_call
        try:
            frame.encode_ax25frame()
        except AX25EncodingERROR:
            return False
        else:
            self._unProto_buf.buffer_write(frame)
            return True

    #################################################
    #
    def _reset_ft_wait_timer(self, ax25_frame):
        if ax25_frame.ctl_byte.flag in ['I', 'SABM', 'DM', 'DISC', 'REJ', 'UA', 'UI']:
            for uid, conn in self.connections.items():
                conn.ft_reset_timer(ax25_frame.addr_uid)

    def _update_monitor(self, ax25frame, tx: bool = True):
        self._popt_handler.update_monitor(ax25frame_conf=self._monitor_conf(ax25frame, tx))

    def _monitor_conf(self, ax25frame, tx: bool) -> dict:
        """ the monitor's dict of a frame """
        axframe_conf = ax25frame.get_frame_conf()
        axframe_conf['tx']        = bool(tx)
        axframe_conf['port']      = int(self.port_id)
        # N174 R1: only the keys the monitor readers use (GUI/station monitor name + number, passive BBS forward
        # type + multicast) - a copy of the whole port config cost ~1.6 kB per frame in every monitor buffer
        port_cfg = self._port_cfg
        axframe_conf['port_conf'] = {key: port_cfg[key] for key in MON_PORT_KEYS if key in port_cfg}
        return axframe_conf

    def _mh_input(self, ax25frame_conf, tx: bool, copy=False):
        # MH / Port-Statistic; copy: port group copy of a frame, port statistic only (DEV-Statistik)
        primary_port_id = self.dualPort_cfg.get('primary_port_id', -1)
        self._mh.mh_input(ax25frame_conf, self.port_id, tx=tx, primary_port_id=primary_port_id, copy=copy)
        if not tx and not copy:
            self._rx_gate_heard(ax25frame_conf, primary_port_id)

    def _rx_gate_heard(self, ax25frame_conf, primary_port_id):
        """ PRIO 112 3.5: a heard frame may open the next measurement of an L+ / L- link (only a time stamp in the
            routing engine); P181: an answer of an N- or autorouting link to us is its reach proof. Never slows or
            breaks the receive path: nothing to do without such links """
        try:
            get_engine = getattr(self._popt_handler, 'get_routing_engine', None)
            engine = get_engine() if get_engine else None
            if engine is None or not (engine.rx_gate_index or getattr(getattr(engine, 'reach', None), 'index', None)):
                return
            port_ids = (int(self.port_id),) if primary_port_id in (-1, None, self.port_id) \
                else (int(self.port_id), int(primary_port_id))
            engine.heard_peer(port_ids, ax25frame_conf)
        except Exception as ex:     # noqa: BLE001 - the frame goes on; one throttled line per port
            log_throttled(logger, logging.ERROR, ('rx_gate_heard', self.port_id, type(ex).__name__),
                          f"{log_ctx(self.port_id, self.portname)} heard check for routing failed: {ex!r}")

    ###################################################
    # Tasker
    def port_tasker(self):
        """ Main Loop """
        try:
            while True:
                self._port_loop()
                # X3b: device lost and a restart wanted: backoff, reopen, loop again
                if not self._want_reconnect() or not self._reconnect():
                    break
        except Exception as ex:
            logger.error(f"Port {self.port_id}: port loop failed: {ex!r}", exc_info=True)
        finally:
            # always: the port is closed and reports its end, never a silent death (D1)
            lost = getattr(self, '_device_lost', False) and not self._close_requested()
            self._device_state = DEVICE_FAILED if lost else ''
            if lost:
                port_events.record(self.port_id, port_events.PORT_FAILED, getattr(self, 'device_error', ''))
            logger.info(f"Port {self.port_id}: Loop End")
            try:
                self.close()
            except Exception as ex:
                logger.error(f"Port {self.port_id}: close after loop end failed: {ex!r}", exc_info=True)
            self.device = None
            self.ende = True

    def _port_loop(self):
        self._loop_thread = threading.current_thread()
        idle = 0
        errors_in_row = 0
        first_error = 0.0
        while self._loop_is_running:
            self._loop_watchdog = time.time()
            if getattr(self, '_device_lost', False):
                # X3b: TX (tx_out, also from another thread) lost the device
                break
            active = False
            failed = False
            try:
                buf: RxBuf = self._rx()
                if buf and buf.raw_data:
                    active = True
                    self._process_rx_buf(buf)
            except (AX25DeviceERROR, AX25DeviceFAIL) as ex:
                # the exceptions do not log themselves any more: one line here; when the port is
                # being closed (loop flag already off) the device error is expected -> DEBUG
                if self._loop_is_running:
                    self._note_device_lost(ex, 'RX')
                else:
                    logger.debug(f"Port {self.port_id}: port loop ended while closing: {ex}")
                break
            except Exception as ex:
                # before: any other error (e.g. in the digi) ended the port thread silently, without close()
                failed = self._loop_error('RX', ex)
            # Port Tasker
            try:
                self._task_Port()
            except Exception as ex:
                failed = self._loop_error('task', ex)
            if failed:
                if not errors_in_row:
                    first_error = time.monotonic()
                errors_in_row += 1
            else:
                errors_in_row = 0
            if errors_in_row >= LOOP_ERROR_MAX and time.monotonic() - first_error >= LOOP_ERROR_WINDOW_S:
                self._note_loop_failed(errors_in_row)
                break
            if time.monotonic() > self._TXD:
                try:
                    active = bool(self._tx_handler()) or active
                except (AX25DeviceERROR, AX25DeviceFAIL) as ex:
                    if self._loop_is_running:
                        self._note_device_lost(ex, 'TX')
                    break
                except Exception as ex:
                    # before: the port thread ended without close() (review R16 S2)
                    logger.error(f"Port {self.port_id}: TX handler failed: {ex!r}", exc_info=True)
            elif self._rx_wait_bypass != 'off':
                try:
                    active = bool(self._tx_bypass_rx_wait()) or active
                except (AX25DeviceERROR, AX25DeviceFAIL) as ex:
                    if self._loop_is_running:
                        self._note_device_lost(ex, 'TX')
                    break
                except Exception as ex:
                    logger.error(f"Port {self.port_id}: TX bypass failed: {ex!r}", exc_info=True)
            # idle: a longer pause (TX from other threads waits at most LOOP_IDLE_SLEEP_S, << TXD)
            idle = 0 if active else idle + 1
            time.sleep(LOOP_SLEEP_S if idle < LOOP_IDLE_ROUNDS else LOOP_IDLE_SLEEP_S)
        if getattr(self, '_disco_requests', None):
            # requests queued while the loop ended: done here, not left behind (review R22a)
            self._disco_drain()
        if getattr(self, '_conn_tasks', None):
            self._conn_task_drain()

    ##########################################################
    # X3b: device restart (port thread only)
    def _close_requested(self) -> bool:
        req = getattr(self, '_close_req', None)
        return bool(req is not None and req.is_set()) or not getattr(self, '_loop_is_running', False)

    def _note_device_lost(self, ex, where: str):
        """ device error in RX or TX: the port loop ends; a restart follows when wanted (not after
            LOOP_ERROR_MAX unexpected errors: that is no device loss) """
        # R40 (DIREWOLF>TNC-8 SOLL): with a device restart the loss is no error of its own - the restart logs
        # 'device lost' (WARNING) and 'device back' (INFO); ERROR only when the port stays off
        level = logging.DEBUG if self._reconnect_enabled() and not self._close_requested() else logging.ERROR
        suffix = '' if where == 'RX' else f' ({where})'
        logger.log(level, f"Port {self.port_id}: port loop stopped{suffix}: {ex}")
        detail = getattr(ex, 'error', None) if isinstance(ex, AX25DeviceERROR) else None
        detail = detail if detail is not None else (str(ex) or repr(ex))
        self.device_error = f"{where}: {detail}"
        self._device_lost = True

    def _note_loop_failed(self, errors: int):
        """ LOOP_ERROR_MAX unexpected errors in a row (D1; review DEV-Cleanup M2): before, the port stayed off
            without a state and without a restart. Now it counts as a device loss: device restart with backoff
            (U2c) when the port has one, else DEVICE_FAILED (port_tasker finally) - never silent """
        last = getattr(self, 'loop_last_error', '')
        self.device_error = f"loop: {errors} errors in a row: {last}"
        self._device_lost = True
        now = time.monotonic()
        # failing again soon after a restart: the next backoff starts further on (1-2-5-10-30 s), no fast loop
        if now - getattr(self, '_loop_fail_t', -LOOP_FAIL_RESET_S) < LOOP_FAIL_RESET_S:
            self._loop_fail_streak = getattr(self, '_loop_fail_streak', 0) + 1
        else:
            self._loop_fail_streak = 0
        self._loop_fail_t = now
        self._backoff_start = self._loop_fail_streak
        if self._reconnect_enabled() and not self._close_requested():
            # a loop that fails again and again (a bug, not the device): ~every 40 s -> throttled per port; the
            # '+n suppressed' count still shows how often. The restart lines of _reconnect are DEBUG then
            self._lost_by_loop = True
            log_throttled(logger, logging.WARNING, ('port_loop_failed', self.port_id),
                          f"Port {self.port_id}: port loop stopped after {errors} errors in a row, restarting "
                          f"the port: {last}", throttle=_LOOP_FAIL_LOG)
        else:
            logger.warning(f"Port {self.port_id}: port loop stopped after {errors} errors in a row, port off, "
                           f"restart needed: {last}")

    def _reconnect_enabled(self) -> bool:
        if not self.supports_reconnect or not self._port_cfg.get('parm_dev_reconnect', True):
            return False
        mc = getattr(self, 'multi_ch_tnc', None)
        return not getattr(mc, 'is_multi_ch_slave', False)     # slaves: the master restarts the device

    def _want_reconnect(self) -> bool:
        return getattr(self, '_device_lost', False) and not self._close_requested() and self._reconnect_enabled()

    def reconnect_now(self) -> bool:
        """ X3b/D2: skip the rest of the backoff, the next attempt comes within RECONNECT_TICK_S (e.g. the
            managed Dire Wolf runs again, core/ext_process/port_relink). Thread safe, does not block.
            False: no device restart for this port (driver, parm_dev_reconnect off, slave) or it is closing """
        if not self._reconnect_enabled() or self._close_requested():
            return False
        self._reconnect_asap = True
        return True

    def _backoff_max(self) -> float:
        try:
            from ax25.ax25_ports.port_limits import PORT_LIMITS
            low, high = PORT_LIMITS['parm_dev_backoff_max']
            return min(float(high), max(float(low), float(self._port_cfg.get('parm_dev_backoff_max',
                                                                              RECONNECT_BACKOFF_S[-1]))))
        except (TypeError, ValueError):
            return float(RECONNECT_BACKOFF_S[-1])

    def _reconnect(self) -> bool:
        """ Backoff 1-2-5-10-30 s (cap parm_dev_backoff_max), unlimited attempts. True: device open again.
            False: close requested (the caller ends the loop, finally closes) """
        self._device_state = DEVICE_RECONNECTING
        self._device_down_t = time.monotonic()
        self.device_retries = 0
        start = getattr(self, '_backoff_start', 0)     # M2: loop failures again and again -> longer waits
        self._backoff_start = 0
        self._reconnect_asap = False        # a reconnect_now() from before the loss does not count
        self._group_report_up(False)        # port group snapshot: 'down' at once (not at the first reopen)
        self._txlock_drop('device lost')     # P182 A: held frames go, the open claim is released
        cap = self._backoff_max()
        by_loop = getattr(self, '_lost_by_loop', False)     # M2: _note_loop_failed logged it (throttled)
        self._lost_by_loop = False
        logger.log(logging.DEBUG if by_loop else logging.WARNING,
                   f"Port {self.port_id}: device lost ({self.device_error}), restart with backoff up to "
                   f"{cap:g} s; links stay")
        port_events.record(self.port_id, port_events.PORT_DOWN, self.device_error)     # B28: audit window
        try:
            while True:
                wait = min(cap, RECONNECT_BACKOFF_S[min(self.device_retries + start, len(RECONNECT_BACKOFF_S) - 1)])
                self.device_next_try = time.monotonic() + wait
                if not self._backoff_wait(self.device_next_try):
                    return False
                self.device_retries += 1
                try:
                    self._device_reopen()
                    if not self.device_is_running:
                        raise AX25DeviceERROR('device not running after reopen', self)
                except Exception as ex:
                    self.device_error = str(ex) or repr(ex)
                    # every 30 s for hours: the first failure at once, then once an hour (the state change
                    # lines 'device lost' / 'device back' always come)
                    log_throttled(logger, logging.WARNING, ('dev_reconnect', self.port_id),
                                  f"Port {self.port_id}: device still not reachable ({self.device_retries} "
                                  f"attempt(s)): {self.device_error}", throttle=_RECONNECT_LOG)
                    continue
                if self._close_requested():
                    return False
                logger.log(logging.DEBUG if by_loop else logging.INFO,
                           f"Port {self.port_id}: device back after {time.monotonic() - self._device_down_t:.1f} s, "
                           f"{self.device_retries} attempt(s)")
                port_events.record(self.port_id, port_events.PORT_UP, '',
                                   down_s=time.monotonic() - self._device_down_t)
                self._device_lost = False
                self.device_error = ''
                self.device_next_try = 0.0
                self._device_state = ''
                self.multi_ch_tnc.master_reopened()     # slaves: new handle, their KISS parameters again
                self._group_report_up()
                return True
        finally:
            if self._device_state == DEVICE_RECONNECTING:
                self._device_state = ''

    def _backoff_wait(self, until: float) -> bool:
        """ Wait until `until`; close() ends it at once (event). D6 jobs and the watchdog go on (also those
            of multi channel slaves). False: close requested """
        while True:
            if self._close_requested():
                return False
            now = time.monotonic()
            if now >= until or getattr(self, '_reconnect_asap', False):
                self._reconnect_asap = False
                return True
            self._backoff_tick()
            self._close_req.wait(min(RECONNECT_TICK_S, until - now))

    def _backoff_tick(self):
        for port in [self] + list(self.multi_ch_tnc.slave_ports()):
            port._loop_watchdog = time.time()
            try:
                if getattr(port, '_disco_requests', None):
                    port._disco_drain()
                if getattr(port, '_conn_tasks', None):
                    port._conn_task_drain()
                port._drop_tx_backlog()
            except Exception as ex:
                # logged (throttled, counted like a loop error); the backoff goes on
                self._loop_error('backoff', ex)

    def _drop_tx_backlog(self):
        """ U2c B1: no device (backoff, also for days when the TNC/modem does not come): beacons/UI, digi and
            RX-Echo frames are lost like on air instead of piling up (tx_out drops them the same way); the
            link buffers of the connections are L2's (window, N2) """
        dropped = 0
        for buf in (getattr(self, '_unProto_buf', None), getattr(self, '_digi_buf', None)):
            if buf is not None and not buf.is_empty:
                dropped += len(buf.buffer_read_all())
        echo = getattr(getattr(self._popt_handler, 'port_manager', None), 'rx_echo', {}).get(self.port_id)
        if echo is not None and echo.tx_buff:
            dropped += len(echo.tx_buff)
            echo.tx_buff = []
        if dropped:
            log_throttled(logger, logging.DEBUG, ('dev_reconnect_backlog', self.port_id),
                          f"Port {self.port_id}: device restarting, {dropped} queued TX frame(s) dropped")
        return dropped

    def _device_reopen(self):
        """ Driver hook (supports_reconnect): close the old handle, open the device again (init()).
            Raises on failure; called in the port thread only """
        raise AX25DeviceERROR('no device restart for this port type', self)

    def _loop_error(self, where: str, ex: Exception) -> bool:
        """ Unexpected error in the port loop: count, log (throttled per port and place), go on """
        self.loop_errors = getattr(self, 'loop_errors', 0) + 1
        self.loop_last_error = f"{where}: {ex!r}"
        log_throttled(logger, logging.ERROR, ('port_loop', self.port_id, where),
                      f"Port {self.port_id}: {where} failed, port goes on: {ex!r}", exc_info=True)
        return True

    ##########################################################
    # Port/Connection Tasker
    def _task_Port(self):
        """ Execute Port related Cronjob like Beacon sending"""
        if getattr(self, '_disco_requests', None):
            self._disco_drain()
        if getattr(self, '_conn_tasks', None):
            self._conn_task_drain()
        if self._group_rx_queue:
            """ Port group: frames received by the other members (B4) """
            self._group_rx_drain()
        if self.port_group is not None:
            try:
                self._group_hand_back()
            except Exception as ex:
                # the port loop goes on, the group stays on the stand-in (review R17b)
                logger.error(f"Port {self.port_id}: port group hand back failed: {ex!r}", exc_info=True)
        self._task_connections()
        self._digi_task()
        """ Multi Channel TNC """
        self.multi_ch_tnc.multi_ch_slave_tasks()

    def _task_connections(self):
        """ Execute Cronjob on all Connections"""
        for uid, conn in dict(self.connections).items():
            if hasattr(conn, 'exec_cron'):
                conn.exec_cron()
    #########################################
    #
    def port_get_port_cfg(self):
        return dict(self._port_cfg)

    ################################
    # Watchdog
    def get_watchdog_timer(self):
        return self._loop_watchdog

    def reset_watchdog_timer(self):
        self._loop_watchdog = time.time()

    ################################
    # Port Ctrl
    def set_block_incoming_conn(self, state=0):
        self._block_incoming_conn = state

    def get_block_incoming_conn(self):
        return self._block_incoming_conn


def _courtesy_of(conn) -> dict:
    """ the courtesy counters of a link that ever started the courtesy, {} otherwise (no timer, nothing counted) """
    if conn is None or getattr(conn, '__dict__', {}).get('_courtesy') is None:
        return {}
    try:
        stats = conn.courtesy_stats()
    except Exception:       # noqa: BLE001 - counters for a display only
        return {}
    return stats if isinstance(stats, dict) and (stats.get('starts') or stats.get('holding')) else {}
