import logging
import time
from ax25.ax25Error import AX25EncodingERROR
from ax25.ax25_l3.ax25Connection import AX25Conn
from cfg.logger_config import logger
from cfg.log_helpers import log_throttled
from cfg.popt_config import POPT_CFG
from cfg.default_config import getNew_digi_cfg
from fnc.ax25_fnc import build_ax25uid, reverse_uid


DIGI_RNR_FRAMES_FACTOR = 2      # RNR when more than 2 x MaxFrame frames wait (digi_cfg 'rnr_frames_factor')
DOWNLINK_PATHS = ('full', 'entry')  # R47 L2 digi_cfg 'downlink_path'


TX_PORT_RULES = ('ssid', 'mh', 'rx')


def tx_port_rule(digi_conf: dict) -> str:
    """ D5: digi_cfg 'tx_port_rule' if set, else from the two old switches as before (digi_ssid_port wins
    over digi_auto_port; same as gui/settings/digi_model.tx_port_mode) """
    rule = str(digi_conf.get('tx_port_rule', '') or '')
    if rule in TX_PORT_RULES:
        return rule
    if digi_conf.get('digi_ssid_port', True):
        return 'ssid'
    if digi_conf.get('digi_auto_port', True):
        return 'mh'
    return 'rx'


def digi_ssids(digi_conf: dict) -> tuple:
    """ R46 S1: digi_cfg 'digi_ssids' as a sorted tuple of SSIDs 1-15 (list, tuple or '1, 2' text); broken or
    out-of-range entries are left out. Empty: every SSID that has a port """
    raw = (digi_conf or {}).get('digi_ssids', ()) or ()
    if isinstance(raw, str):
        raw = raw.replace(',', ' ').split()
    if not isinstance(raw, (list, tuple, set)):
        return ()
    res = set()
    for val in raw:
        try:
            if isinstance(val, bool):
                continue
            ssid = int(val)
        except (TypeError, ValueError):
            continue
        if 1 <= ssid <= 15:
            res.add(ssid)
    return tuple(sorted(res))


def _int(value, default: int) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return default


# B26: an old digi config without a key runs with the factory value of getNew_digi_cfg (not an older literal)
DIGI_FACTORY = getNew_digi_cfg()

class AX25DigiConnection:
    def __init__(self, digi_conf: dict):
        self._conf_max_buff = digi_conf.get('max_buff', 10)     # BYTES, only with rnr_frames_factor 0
        self._conf_rnr_factor = _int(digi_conf.get('rnr_frames_factor', DIGI_RNR_FRAMES_FACTOR), DIGI_RNR_FRAMES_FACTOR)
        self._conf_dm_on_fail = bool(digi_conf.get('digi_dm_on_fail', True))
        self._conf_max_n2 = digi_conf.get('max_n2', DIGI_FACTORY['max_n2'])     # B26: factory value, was 5
        # R46 S4: 'short_via_calls' is gone - it never shortened the onward link (built from the conf copied
        # before), which keeps the full path like TNN (BEFUND_DIGI_L2_R46 B4, T3)
        # R46 S3: UI keeps its path by default (AX.25 and TNN never shorten, B3); a stored True still shortens
        self._conf_UI_short_via = digi_conf.get('UI_short_via', False)
        self._conf_last_rx_fail = digi_conf.get('last_rx_fail_sec', DIGI_FACTORY['last_rx_fail_sec'])   # B26: was 20
        self._conf_digi_ssid_port = digi_conf.get('digi_ssid_port', True)
        self._conf_digi_auto_port = digi_conf.get('digi_auto_port', True)
        self._conf_tx_rule = tx_port_rule(digi_conf)
        self._conf_ui_mh_rx = bool(digi_conf.get('ui_mh_rx_port', False))
        # R47 (BEFUND_DIGI_L2_R46 6.4, NETROM-104), all off by default = behaviour before
        path = str(digi_conf.get('downlink_path', 'full') or 'full')
        self._conf_downlink_path = path if path in DOWNLINK_PATHS else 'full'
        self._conf_collision_ssid = bool(digi_conf.get('collision_ssid', False))
        self._conf_ui_port_ssid = bool(digi_conf.get('ui_port_ssid', False))
        self._conf_digi_ssids = digi_ssids(digi_conf)
        # station of the digi call; set by the port for an alias (D5), whose call has no station config
        self._station = str(digi_conf.get('digi_station', '') or '')
        self._ax25_conf = digi_conf.get('ax25_conf', {})
        self._digi_call = digi_conf.get('digi_call', '')
        self._digi_ssid = digi_conf.get('digi_ssid', 0)
        self._onward_entry = str(self._digi_call)   # our entry in the onward path (collision_ssid: another SSID)
        self._route = dict(digi_conf.get('route', {}) or {})    # routing digi (see AX25Port._rx_routing_digi)
        self._rx_conn_uid = str(self._ax25_conf.get('uid', ''))
        self._digi_key = str(self._rx_conn_uid)     # key in rx_port._digi_connections (uid of the first frame)
        self._tx_conn_uid = ''
        self._rx_port = digi_conf.get('rx_port', None)
        self._tx_port = None
        self._rx_conn = None
        self._tx_conn = None
        self._port_handler = None
        if self._rx_port:
            self._port_handler = self._rx_port.popt_handler

        self._state = 1
        self._state_tab = {
            0: self._state_0_error,     # error: both sides are disconnected
            1: self._state_1_rx,        # first SABM of the caller: set up both sides
            2: self._state_2,           # onward link being set up, caller's SABMs reset the fail timer
            3: self._state_3,           # linked (or ending / aborted): frames go to the caller's side
        }
        self._last_rx = time.time()

        if not all((
                self._ax25_conf,
                self._digi_call,
                self._rx_port,
                self._port_handler
        )):
            logger.error(f"{self._tag}init failed: frame conf {bool(self._ax25_conf)}, "
                         f"rx port {self._rx_port is not None}, handler {self._port_handler is not None}")
            self._state_0_error()

    @property
    def _tag(self) -> str:
        """ log prefix: digi call and uid of the caller's first frame """
        return f"DIGI {getattr(self, '_digi_call', '')} {getattr(self, '_digi_key', '')}: "

    def _stat_cfg_fallback(self) -> str:
        """ Station config both links of the digi borrow (no CLI on them). Neither link ends at a PoPT station:
            the caller's side is addressed to the target, the onward side comes from the caller. Routing digi:
            the node station (also when the path names the routing alias, which has no config). Alias (D5): its
            station. Else the digi call itself, set_station_cfg also tries it without SSID. R34: before, a managed
            digi under its own call passed no fallback and AX25Conn.__init__ raised ConnectionError ('No Station
            Config for <target>'): no connect went through. """
        return str(self._station or self._digi_call)

    def _next_hop(self) -> str:
        """ Call the onward link sends to: the first via after our digi call, else the target """
        vias = [str(v) for v in self._ax25_conf.get('via_calls_str', [])]
        own = str(self._digi_call)
        if own in vias:
            rest = vias[vias.index(own) + 1:]
            if rest:
                return rest[0]
        return str(self._ax25_conf.get('to_call_str', ''))

    def _next_hop_axip(self) -> tuple:
        """ R35 B2: AXIP address of the next hop (user DB, MH). The connection manager looks up via_calls[0]
            when it gets none: on a digi that is the digi call itself (or an earlier digi), so a digi onward link
            on an AXIP port failed with 'No AXIP Address'. ('', 0) if unknown: the manager does as before. """
        mh = getattr(self._port_handler, 'get_MH', None)
        lookup = getattr(mh, 'get_AXIP_fm_DB_MH', None)
        if not callable(lookup):
            return '', 0
        try:
            addr = lookup(self._next_hop())
        except Exception as ex:
            logger.warning(f"{self._tag}AXIP lookup of {self._next_hop()} failed: {ex!r}")
            return '', 0
        return tuple(addr) if addr and addr[0] else ('', 0)

    def _init_digi_conn(self, ax25_frame):
        logger.debug(f"{self._tag}set up")
        self._rx_conn = AX25Conn(ax25_frame, port=self._rx_port, stat_cfg_fallback=self._stat_cfg_fallback(),
                                 digi_rx=True)
        # R35 B3: no own channel here. The caller's link gets its service channel when it goes into the port
        # (add_rx_conn_cron -> insert_new_connection_PH, under the manager's lock). Before, it took the first
        # free one from 11 while not yet listed, the onward link got the same one and the manager moved it (ERROR).
        # digi_rx: its SABM in AX25Conn.__init__ takes no channel and is announced in add_rx_conn_cron (before:
        # user channel 1 and logbook 'CH 1', TESTBBS>AX25-13); 0 = no channel, as before
        self._rx_conn.ch_index = 0
        self._rx_conn.cli.change_cli_state(5)
        self._rx_conn.is_link_remote = False
        self._rx_conn.cli_remote = False
        self._rx_conn.is_digi = True
        self._rx_conn.my_call_str = str(self._digi_call)
        self._rx_conn.digi_call = str(self._digi_call)
        self._rx_conn_uid = str(self._rx_conn.uid)

        try:
            self._rx_conn.set_station_cfg()
        except ConnectionError as e:
            self._state_0_error()
            raise e

        if self._rx_conn_uid in self._rx_port.connections.keys():
            logger.warning(f"{self._tag}caller's link {self._rx_conn_uid} already exists on the port")
            self._state_0_error()
            return
        if self._route:
            # routing digi (FlexNet path passing): port, path and AXIP come from the routing table
            via_calls = self._onward_path(int(self._route.get('port_id', -1)),
                                          self._route.get('dest_call', self._ax25_conf.get('to_call_str', '')),
                                          list(self._route.get('via_calls', [])))
            if via_calls is None:
                return
            tx_conn = self._port_handler.connection_manager.new_outgoing_connection(
                dest_call=self._route.get('dest_call', self._ax25_conf.get('to_call_str', '')),
                own_call=self._ax25_conf.get('from_call_str', ''),
                via_calls=via_calls,
                port_id=int(self._route.get('port_id', -1)),
                axip_add=tuple(self._route.get('axip', ('', 0))),
                exclusive=True,
                is_service=True,
                stat_cfg_fallback=self._stat_cfg_fallback(),
            )
        else:
            tx_port_id = self._tx_port_id(ui=False)
            if tx_port_id != -1 and self._port_handler.port_manager.get_port_by_id(tx_port_id) is None:
                # S11/D5: e.g. tx_port_rule 'ssid' and no port with that number. Before: the caller got no
                # answer at all; now a DM (digi_dm_on_fail) and the port counts it (reason code, R25A SOLL-4)
                self._count('no_port')
                self._fail_setup(f"no sending port {tx_port_id}")
                return
            via_calls = self._onward_path(tx_port_id, self._ax25_conf.get('to_call_str', ''), self._downlink_vias())
            if via_calls is None:
                return
            tx_conn = self._port_handler.connection_manager.new_outgoing_connection(
                dest_call=self._ax25_conf.get('to_call_str', ''),
                own_call=self._ax25_conf.get('from_call_str', ''),
                via_calls=via_calls,                                 # R47 L2: full path or first via + our entry
                port_id=tx_port_id,                                  # -1 Auto lookup in MH list
                axip_add=self._next_hop_axip(),                      # R35 B2: AXIP of the next hop, not via[0]
                exclusive=True,                                      # True = no lookup in MH list
                is_service=True,
                stat_cfg_fallback=self._stat_cfg_fallback(),         # the caller's call has no config (R34)
            )
        if not tx_conn[0]:
            # any other refusal of the onward link (rights, call, AXIP address): DM as well (S10)
            self._fail_setup(str(tx_conn[1]))
            return
        self._tx_conn = tx_conn[0]
        self._limit_setup_n2(self._tx_conn)
        # P3f: each side of the digi is its own link with its own modulus; a caller with SABME (EAX.25) makes
        # the onward link try SABME too (fallback to SABM), unless the onward port has eax_mode 'off'
        self._tx_conn.eax_request = ax25_frame.ctl_byte.flag == 'SABME'
        if not self._tx_conn.new_digi_connection(self._rx_conn):
            logger.error(f"{self._tag}onward link not linked to the caller's link")
            self._state_0_error()
            return
        self._tx_conn.is_link_remote = True
        self._tx_conn.cli_remote = False
        self._tx_conn.is_digi = True
        self._tx_conn.my_call_str = str(self._digi_call)
        self._tx_conn.set_station_cfg()
        self._pin_digi_calls()

        self._tx_conn_uid = str(self._tx_conn.uid)
        self._tx_port = self._tx_conn.own_port
        logger.debug(f"{self._tag}onward link {self._tx_conn_uid} on port {getattr(self._tx_port, 'port_id', '?')}")
        self._state = 2

    def add_rx_conn_cron(self):
        logger.debug("LinkConn : ADD Crone ")
        if not self._rx_conn:
            logger.debug(f"{self._tag}accept: caller's link is gone")
            self._state_0_error()
            return False
        if self._link_connections():
            if self._rx_conn_uid in self._tx_port.connections:
                logger.warning(f"{self._tag}caller's link {self._rx_conn_uid} already on the sending port")
                self._state_0_error()
                return False
            self._pin_digi_calls()
            self._rx_port.connections[str(self._rx_conn_uid)] = self._rx_conn
            self._port_handler.connection_manager.insert_new_connection_PH(self._rx_conn, is_service=True)
            if getattr(self._rx_conn, '_digi_rx', False) is True:
                self._rx_conn.accept_digi_rx()      # logbook 'Connected fm' with the service channel
            self._state = 3
            logger.debug(f"{self._tag}linked")
            return True
        logger.debug(f"{self._tag}accept: links not joined")
        self._state_0_error()
        return False

    def _link_connections(self):
        if not self._rx_conn or not self._tx_conn:
            self._state_0_error()
            logger.error(f"{self._tag}link: one side is missing")
            return False
        if self._rx_conn.new_digi_connection(self._tx_conn):
            return True
        if self._tx_conn.new_digi_connection(self._rx_conn):
            return True
        logger.debug(f"{self._tag}link: not accepted")
        return False

    def _state_0_error(self, ax25_frame=None):
        logger.error(f"{self._tag}error in state {self._state}, both sides disconnect")
        self._state = 0
        self._disco_tx_conn()
        self._disco_rx_conn()

    def _state_1_rx(self, ax25_frame):
        if ax25_frame.ctl_byte.flag in ('SABM', 'SABME'):      # SABME: EAX.25 caller (P3f)
            if not self._tx_conn_uid:
                self._init_digi_conn(ax25_frame)
            else:
                logger.error(f"{self._tag}SABM in state 1, but the onward link exists")
                self._state_0_error()
        elif ax25_frame.ctl_byte.flag in ['DISC', 'DM']:
            logger.debug(f"{self._tag}{ax25_frame.ctl_byte.flag} in state 1")
            if self.is_done():
                self._rx_port.add_frame_to_digiBuff(ax25_frame)
            else:
                self._abort_digi_conn(ax25_frame)
        else:
            logger.warning(f"{self._tag}{ax25_frame.ctl_byte.flag} before the link is set up, ignored")

    def _state_2(self, ax25_frame=None):
        if ax25_frame.ctl_byte.flag in ('SABM', 'SABME'):
            logger.debug(f"{self._tag}SABM again while setting up")
            self._last_rx = time.time()
            if self._onward_failed():
                self._fail_to_caller()
                return
            if self._check_txConn_state():
                # the onward link is up already (e.g. AXIP faster than the caller's port): accept now
                self._tx_conn.accept_digi_connection()
                self._rx_conn.change_l3_state(5)
                self._state = 3

        elif ax25_frame.ctl_byte.flag in ['DISC', 'DM']:
            self._abort_digi_conn(ax25_frame)
            logger.debug(f"{self._tag}{ax25_frame.ctl_byte.flag} from the caller while setting up")

    def _state_3(self, ax25_frame=None):
        if ax25_frame:
            if self._rx_conn:
                self._rx_conn.handle_rx(ax25_frame=ax25_frame)
        if self.is_done():
            # the table is on the port (before: popt_handler, AttributeError -> port thread ended, D1/M2)
            delete = getattr(self._rx_port, 'delete_digi_conn', None)
            if delete is not None:
                delete(self._digi_key)

    def is_done(self):
        if all((not self._rx_conn, not self._tx_conn)):
            return True
        if self._rx_conn:
            if self._rx_conn.l3_state_id:
                return False
        if self._tx_conn:
            if self._tx_conn.l3_state_id:
                return False
        return True

    def _is_running(self):
        if any((not self._rx_conn, not self._tx_conn)):
            return False
        if self._rx_conn:
            if self._rx_conn.l3_state_id < 5:
                return False
        if self._tx_conn:
            if self._tx_conn.l3_state_id < 5:
                return False
        return True

    def _disco_tx_conn(self):
        # the onward link may be on another port: DISC in its port loop (D6/S7)
        if self._tx_conn:
            if self._tx_conn.l3_state_id:
                if self._tx_conn.is_tx_buff_empty:
                    self._tx_conn.request_conn_disco('digi end')

    def _disco_rx_conn(self):
        if self._rx_conn:
            if self._rx_conn.l3_state_id:
                if self._rx_conn.is_tx_buff_empty:
                    self._rx_conn.conn_disco()

    def _UI_digi(self, ax25_frame):
        if self._conf_UI_short_via:
            ax25_frame.short_via_calls(self._digi_call)
        tx_port_id = self._tx_port_id(ui=True)
        if tx_port_id == -1:
            # rule 'mh' without ui_mh_rx_port: a UI has no target to look up, dropped as before - an own
            # counter on DEBUG, not 'no_port' with a warning per frame (R26)
            logger.debug(f"{self._tag}UI: rule 'mh', not repeated (ui_mh_rx_port off)")
            self._count('ui_mh_drop')
            return
        port = self._port_handler.port_manager.get_port_by_id(tx_port_id)
        if not port:
            # once a minute per digi and port: comes with every UI while the config is wrong (DEV-Logs F1)
            log_throttled(logger, logging.WARNING, ('digi_no_port', str(self._digi_call), tx_port_id),
                          f"{self._tag}UI: no sending port {tx_port_id} (SSID {self._digi_ssid})")
            self._count('no_port')
            return
        # set our H bit and encode: before, the UI went out unchanged and receivers took it as not
        # repeated (PRIO 38 D2/M4)
        try:
            in_path = ax25_frame.digi_check_and_encode(call=self._ui_entry(ax25_frame), h_bit_enc=True)
        except AX25EncodingERROR as ex:
            # CORE-114 MUSS: a heard frame with a call we never send (empty sender): not repeated, one throttled
            # line - before the error went up into the port loop, a stream of them could close the port
            log_throttled(logger, logging.WARNING, ('digi_enc_drop', str(self._digi_call)),
                          f"{self._tag}UI: not digipeated, address not sendable: {ex.reason or 'encoding'}")
            return
        if not in_path:
            # foreign stations can cause it with every frame (DEV-Logs F2)
            log_throttled(logger, logging.WARNING, ('digi_not_in_path', str(self._digi_call)),
                          f"{self._tag}UI: not in the path, not digipeated")
            return
        port.add_frame_to_digiBuff(ax25_frame)

    def digi_rx_handle(self, ax25_frame):
        if ax25_frame.ctl_byte.flag == 'UI':
            self._UI_digi(ax25_frame)
            return
        state_exec = self._state_tab.get(self._state, None)
        if state_exec is None:
            self._state_0_error()
            logger.error(f"{self._tag}unknown state {self._state}")
            return

        state_exec(ax25_frame=ax25_frame)

    def _abort_digi_conn(self, ax25_frame=None):
        logger.debug(f"{self._tag}abort set up")
        if ax25_frame and self._rx_conn:
            self._rx_conn.handle_rx(ax25_frame=ax25_frame)
        self._disco_tx_conn()
        del self._rx_conn
        self._rx_conn = None
        self._state = 3

    ################################################
    # Crone Tasks
    def digi_crone(self):
        """ called from the port loop (_digi_task) """
        if self._state == 2:
            if self._onward_failed():
                self._fail_to_caller()
                return
            self._check_last_SABM()
            return
        if self._state == 3:
            if self._is_running():
                self._check_RNR()

    def _count(self, key: str):
        count = getattr(self._rx_port, 'digi_count', None)
        if count is not None:
            count(key)

    def _rx_port_id(self):
        return getattr(self._rx_port, 'port_id', None)

    def _onward_link_taken(self, port_id: int, dest_call: str, via_calls) -> str:
        """ R46 L3 (NETROM-101): the address of a link is its UID. An onward link with the address of a link that
        is there already (same caller, target and path, e.g. the caller came in on another port) would take over
        that link's frames; the port would send the caller under another SSID instead (B6). Looked up both ways on
        the sending port, the onward links of the other digis and the link connections. Rule 'mh' (-1): the port
        of the target's MH entry, as the connection manager takes it (R47 F2, NETROM-103; before: every port).
        '' if free, else where it was found. """
        if port_id == -1:
            port_id = self._mh_port(dest_call)
            if port_id is None:
                return ''       # no MH entry: the setup fails anyway (DM, S10)
        uid = build_ax25uid(str(self._ax25_conf.get('from_call_str', '')), str(dest_call),
                            [str(call) for call in via_calls or []], dec=False)
        if not uid:
            return ''
        uids = {uid, reverse_uid(uid)}
        ports = dict(getattr(getattr(self._port_handler, 'port_manager', None), 'ax25_ports', None) or {})

        def on_port(pid) -> bool:
            return port_id == -1 or pid == port_id

        for pid, port in ports.items():
            if port is not None and on_port(pid) and uids & set(getattr(port, 'connections', None) or {}):
                return f'link on port {pid}'
        for port in ports.values():
            for digi in list((getattr(port, '_digi_connections', None) or {}).values()):
                tx = getattr(digi, '_tx_conn', None)
                if digi is self or tx is None:
                    continue
                if str(getattr(tx, 'uid', '')) in uids and on_port(getattr(tx, 'port_id', None)):
                    return 'onward link of another digi'
        links = getattr(getattr(self._port_handler, 'connection_manager', None), 'link_connections', None) or {}
        if uids & set(links):
            return 'link connection'
        return ''

    def _mh_port(self, dest_call: str):
        """ R47 F2: sending port of the rule 'mh' - the port of the target's MH entry, the primary port for a port
        group (like connection_manager.new_outgoing_connection). None: no entry; -1: no MH list (stand-in): every
        port is checked, as before """
        lookup = getattr(getattr(self._port_handler, 'get_MH', None), 'mh_get_data_fm_call', None)
        if lookup is None:
            return -1
        try:
            entry = lookup(str(dest_call), -1)
            if not entry:
                return None
            port_id = int(getattr(entry, 'port_id', -1))
        except (TypeError, ValueError, AttributeError) as ex:
            logger.debug(f"{self._tag}MH port of {dest_call}: {ex!r}")
            return -1
        port = self._port_handler.port_manager.get_port_by_id(port_id)
        primary = getattr(port, 'dualPort_primaryPort', None)
        return int(getattr(primary, 'port_id', port_id)) if primary is not None else port_id

    def _caller_served_elsewhere(self) -> bool:
        """ NETROM-103 F1: another digi serves the caller's address already - the same SABM was heard on a
        second port (two ports on one channel, no port group). Its onward link is not 'in use' by somebody else:
        a DM from here would end the caller's setup through the first digi. """
        rx_uid = str(getattr(self, '_rx_conn_uid', '') or '')
        if not rx_uid:
            return False
        ports = dict(getattr(getattr(self._port_handler, 'port_manager', None), 'ax25_ports', None) or {})
        for port in ports.values():
            for digi in list((getattr(port, '_digi_connections', None) or {}).values()):
                if digi is self or str(getattr(digi, '_rx_conn_uid', '') or '') != rx_uid:
                    continue
                if getattr(digi, '_state', None) in (1, 2):
                    return True     # still setting up: before both links run is_done says True (AX25>NETROM-34)
                done = getattr(digi, 'is_done', None)
                if done is None or not done():      # an ended digi waiting for the port's cleanup: no
                    return True
        return False

    def _onward_path(self, port_id: int, dest_call: str, via_calls):
        """ R46 L1/L3: the onward link's address is in use - DM to the caller as TNN does ('link already
        there', test net 23.12.), the existing link stays as it is, port counter 'busy'. The same SABM heard
        on a second port is dropped without an answer (counter 'sabm_copy', NETROM-103 F1). R47 collision_ssid (off by
        default): our entry with the next free SSID instead of the DM (counter 'collision_ssid').
        -> the via list for the onward link, None: refused (answered or dropped). """
        via_calls = [str(call) for call in via_calls or []]
        if self._caller_served_elsewhere():
            self._count('sabm_copy')     # own counter: 'dupe' is the UI duplicate (AX25>NETROM-34)
            logger.debug(f"{self._tag}caller's SABM served by the digi of another port, dropped")
            self._abort_digi_conn()
            return None
        where = self._onward_link_taken(port_id, dest_call, via_calls)
        if not where:
            return via_calls
        if self._conf_collision_ssid:
            other = self._collision_vias(port_id, dest_call, via_calls)
            if other is not None:
                self._count('collision_ssid')
                log_throttled(logger, logging.INFO, ('digi_collision_ssid', str(self._digi_call)),
                              f"{self._tag}onward address in use ({where}), sent via {self._onward_entry}")
                return other
        self._count('busy')
        self._state = 2
        self._fail_to_caller(reason=f'busy, address in use ({where})')
        return None

    def _downlink_vias(self) -> list:
        """ R47 L2 digi_cfg 'downlink_path': 'full' (default, as before) - the caller's path as it is; 'entry'
        (TNN, BEFUND_DIGI_L2_R46 6.1 point 2) - the caller's first via, our entry as the caller used it (call or
        alias) and the rest of the path; the digis between them are dropped. Our entry first: no doubling. """
        vias = [str(call) for call in self._ax25_conf.get('via_calls_str', []) or []]
        own = str(self._digi_call)
        if self._conf_downlink_path != 'entry' or own not in vias:
            return vias
        index = vias.index(own)
        return ([vias[0]] if index else []) + vias[index:]

    def _collision_vias(self, port_id: int, dest_call: str, via_calls: list):
        """ R47 collision_ssid: our entry in the onward path with the next free SSID 1-15 whose address is free.
        Not: the SSID the caller used, a port number (rule 'ssid'), one of digi_ssids, an own station, an alias of
        that base call. None: none
        free (the caller gets the DM). The answers come back through the link handler (address of the link). """
        own = str(self._digi_call)
        if own not in via_calls:
            return None
        base, _sep, ssid = own.partition('-')
        blocked = {int(ssid or 0)} | set(self._conf_digi_ssids)
        ports = getattr(getattr(self._port_handler, 'port_manager', None), 'ax25_ports', None) or {}
        blocked |= {pid for pid in ports if isinstance(pid, int)}
        blocked |= self._own_station_ssids(base)
        blocked |= self._alias_ssids(base)
        index = via_calls.index(own)
        for new_ssid in range(1, 16):
            if new_ssid in blocked:
                continue
            vias = list(via_calls)
            vias[index] = f'{base}-{new_ssid}'
            if not self._onward_link_taken(port_id, dest_call, vias):
                self._onward_entry = vias[index]
                return vias
        return None

    @staticmethod
    def _alias_ssids(base: str) -> set:
        """ SSIDs of digi aliases with this base call (digi_alias MD2DIG-4 of the station MD2DIG: not 4,
        AX25>NETROM-35) """
        try:
            digi_cfg = dict(POPT_CFG.get_digi_CFG() or {})
        except Exception:       # stand-in config (tests): nothing blocked
            return set()
        res = set()
        for cfg in digi_cfg.values():
            alias = str((cfg or {}).get('digi_alias', '') or '').strip().upper() if isinstance(cfg, dict) else ''
            call, _sep, ssid = alias.partition('-')
            if alias and call == base.upper():
                try:
                    res.add(int(ssid or 0))
                except ValueError:
                    continue
        return res

    @staticmethod
    def _own_station_ssids(base: str) -> set:
        try:
            keys = list(POPT_CFG.get_stat_CFG_keys())
        except Exception:       # stand-in config without station table (tests): nothing blocked
            return set()
        res = set()
        for key in keys:
            call, _sep, ssid = str(key).upper().partition('-')
            if call == base.upper():
                try:
                    res.add(int(ssid or 0))
                except ValueError:
                    continue
        return res

    def _pin_digi_calls(self):
        """ R47 collision_ssid: the onward link answers under our other entry, the caller's side under the one
        the caller used. Joining the links copies the digi call from one side to the other (new_digi_connection):
        each side gets its own back, also in the link table (the link handler takes the frames by it). """
        if self._onward_entry == str(self._digi_call):
            return
        links = getattr(getattr(self._port_handler, 'connection_manager', None), 'link_connections', None)
        for conn, call in ((self._tx_conn, self._onward_entry), (self._rx_conn, str(self._digi_call))):
            if conn is None:
                continue
            conn.digi_call = call
            if links is not None and str(conn.uid) in links:
                links[str(conn.uid)] = conn, call

    def _ui_entry(self, ax25_frame) -> str:
        """ R47 L5 digi_cfg 'ui_port_ssid' (off by default): a UI through the SSID port switch (rule 'ssid',
        station call) goes out with our entry carrying the number of the receiving port as SSID, as TNN does:
        answers to that entry find the way back to the receiving port. -> our entry to set the H bit on """
        own = str(self._digi_call)
        if not self._conf_ui_port_ssid or self._conf_tx_rule != 'ssid':
            return own
        rx_id = self._rx_port_id()
        if not isinstance(rx_id, int) or not 0 <= rx_id <= 15:
            return own
        for call in ax25_frame.via_calls:
            if call.call_str == own and not call.c_bit:
                base = own.split('-')[0]
                call.call_str = f'{base}-{rx_id}' if rx_id else base
                call.call, call.ssid = base, rx_id
                return call.call_str
        return own

    def _fail_setup(self, reason: str):
        # every SABM of the caller comes here while the config is wrong (DEV-Logs F3)
        log_throttled(logger, logging.ERROR, ('digi_setup', str(self._digi_call), self._rx_port_id()),
                      f"{self._tag}no onward link: {reason}")
        self._state = 2
        self._fail_to_caller(reason=reason)

    def _tx_port_id(self, ui: bool) -> int:
        """ Sending port by the rule (D5): 'ssid' = port number of the digi SSID, 'mh' = from the MH list of
        the target (-1), 'rx' = the receiving port. A UI frame has no target to look up: with 'mh' it is dropped
        as before (no port -1), unless digi_cfg 'ui_mh_rx_port' sends it on the receiving port (R25A SOLL-3). """
        if self._conf_tx_rule == 'ssid':
            return int(self._digi_ssid)
        if self._conf_tx_rule == 'mh' and not (ui and self._conf_ui_mh_rx):
            return -1
        return int(self._rx_port.port_id)

    @staticmethod
    def _limit_setup_n2(conn):
        """ R42 (decision DEV-Plan-Protokoll AX25-29, option A; like B1 link_max_sabm for routing links): the onward
            link is set up with at most max(3, N2 // 2) SABM; the port's N2 comes back once it is up
            (_n2_after_setup, AX25Conn.change_l3_state). The digi has to give up before a caller with the same N2,
            or its DM (S10) never reaches the caller: with the T1 limit (parm_T1_max) the caller's SABM gaps stay
            under last_rx_fail_sec and both ran the full N2, the caller (it started first) ended first. """
        try:
            port_n2 = int(getattr(conn, 'parm_N2', 0) or 0)
        except (TypeError, ValueError):
            return
        most = max(3, port_n2 // 2)
        if not 0 < most < port_n2:
            return
        if conn.__dict__.get('_n2_after_setup') is None:
            conn._n2_after_setup = port_n2
        conn.parm_N2 = most

    def _onward_failed(self) -> bool:
        """ The onward link has failed for good: DM from the target ('busy'), N2 without an answer ('failed')
        or it is gone (state 0). Only while waiting for it (state 2). """
        tx = self._tx_conn
        if tx is None:
            return False                # _check_txConn_state handles a missing link
        return getattr(tx, 'l2_end_reason', '') in ('busy', 'failed') or not tx.l3_state_id

    def _fail_to_caller(self, reason: str = ''):
        """ S10 (decision KOORDINATION-31, like TNN/TF): the caller gets a DM when the digi gives up the
        setup - the onward link failed, or the caller was quiet for last_rx_fail_sec while it still tried.
        Before: no answer, the caller only stopped by its own N2. digi_cfg 'digi_dm_on_fail' (default on). """
        reason = reason or getattr(self._tx_conn, 'l2_end_reason', '') or 'gone'
        log_throttled(logger, logging.INFO, ('digi_fail', str(self._digi_call), self._rx_port_id()),
                      f"{self._tag}onward link to {self._ax25_conf.get('to_call_str', '')} "
                      f"failed ({reason}), DM to caller: {self._conf_dm_on_fail}")
        if self._conf_dm_on_fail and self._rx_conn:
            try:
                frame = self._rx_conn._get_new_ax25frame()      # return path of the caller, via us
                frame.ctl_byte.DMcByte()
                if not frame.digi_check_and_encode(call=str(self._digi_call), h_bit_enc=True):
                    frame.encode_ax25frame()
                self._rx_port.send_digi_frame(frame)
            except Exception as ex:
                logger.error(f"{self._tag}DM to caller failed: {ex!r}", exc_info=True)
        self._abort_digi_conn()

    def on_cleanup(self):
        """ The port drops this digi (both sides ended). Still setting up: the onward link failed and took
        the caller's side with it in the same round (N2, DM) - the caller is told (S10). """
        if self._state == 2 and self._rx_conn is not None:
            self._fail_to_caller()

    def _check_last_SABM(self):
        if self._state != 2:
            return
        if time.time() - self._last_rx > self._conf_last_rx_fail:
            logger.debug(f"{self._tag}caller quiet for {self._conf_last_rx_fail} s, give up")
            # the caller may only wait for its next try (T1 backoff, often > last_rx_fail_sec): tell it
            self._fail_to_caller(reason='timeout')

    def _check_RNR(self):
        if self._check_buffer_limit_RxConn():
            self._set_TxConn_RNR()
        else:
            self._unset_TxConn_RNR()

        if self._check_buffer_limit_TxConn():
            self._set_RxConn_RNR()
        else:
            self._unset_RxConn_RNR()

    def _set_TxConn_RNR(self):
        if not self._tx_conn:
            logger.error(f"{self._tag}_set_TxConn_RNR: link is gone")
            self._state_0_error()
            return
        if self._tx_conn.rnr_wanted('digi'):
            return
        # in the port loop of the onward link (D6/S7); a pending "off" is overruled. Busy reason 'digi' (R43
        # AX25_RNR_HOEFLICHKEIT 3.1): another reason (courtesy, app) ending does not release it
        self._tx_conn.request_rnr(True, 'digi')

    def _unset_TxConn_RNR(self):
        if not self._tx_conn:
            logger.error(f"{self._tag}_unset_TxConn_RNR: link is gone")
            self._state_0_error()
            return
        if not self._tx_conn.rnr_wanted('digi'):
            return
        self._tx_conn.request_rnr(False, 'digi')

    def _set_RxConn_RNR(self):
        if not self._rx_conn:
            logger.error(f"{self._tag}_set_RxConn_RNR: link is gone")
            self._state_0_error()
            return
        if 'digi' in self._rx_conn.busy_reasons():
            return
        self._rx_conn.set_busy('digi', True)

    def _unset_RxConn_RNR(self):
        if not self._rx_conn:
            logger.error(f"{self._tag}_unset_RxConn_RNR: link is gone")
            self._state_0_error()
            return
        if 'digi' not in self._rx_conn.busy_reasons():
            return
        self._rx_conn.set_busy('digi', False)

    def _check_buffer_limit_RxConn(self):
        return self._over_rnr_limit(self._rx_conn)

    def _check_buffer_limit_TxConn(self):
        return self._over_rnr_limit(self._tx_conn)

    def _over_rnr_limit(self, conn) -> bool:
        """ True = the other side gets RNR: conn has max_n2 retries (both sides alike, before: > on the TX
        side) or too much data waiting to go out on conn. Waiting data (PRIO 38 D4, decision KOORDINATION-31):
        rnr_frames_factor > 0: more frames than factor x MaxFrame of conn (frames = bytes / PacLen, rounded up);
        0: the old byte limit max_buff (bytes, default 10). max_buff 0 with factor 0 = no limit. """
        if self._conf_max_n2 and conn.n2 >= self._conf_max_n2:
            return True
        waiting = conn.get_tx_buff_len
        if self._conf_rnr_factor > 0:
            paclen = int(getattr(conn, 'parm_PacLen', 0) or 0) or 128
            maxframe = int(getattr(conn, 'parm_MaxFrame', 0) or 0) or 1
            return -(-waiting // paclen) > self._conf_rnr_factor * maxframe
        if not self._conf_max_buff:
            return False
        return waiting > self._conf_max_buff

    def get_state(self):
        return self._state

    def get_tx_uid(self):
        return str(self._tx_conn_uid)

    def get_tx_conn(self):
        return self._tx_conn

    def get_rx_conn(self):
        return self._rx_conn

    def _check_txConn_state(self):
        if not self._tx_conn:
            logger.debug(f"{self._tag}onward link is gone")
            self._state_0_error()
            return False                # before: went on with None (AttributeError, D1/M3)
        txConn_state = self._tx_conn.l3_state_id
        if txConn_state != 2:
            if txConn_state < 5:
                logger.debug(f"{self._tag}onward link in state {txConn_state}")
                self._state_0_error()
                return False
            return True
        return False

