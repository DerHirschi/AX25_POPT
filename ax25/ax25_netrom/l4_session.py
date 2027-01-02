import itertools
import time
import threading
from datetime import datetime

from classes.CLbuffers import ByteArrayBuffer, ListBuffer
from ax25.ax25_l3.ax25RTT import RTT
from ax25.ax25_netrom.l4_setup import l4_uplink_in_setup
from cfg.constant import CLI_TYP_NO_CLI, TAG_QSO_PRP_STATUS_RX, TAG_QSO_PRP_STATUS_TX
from cfg.logger_config import LOG_BOOK, logger
from cfg.log_helpers import fmt_logbook
from cli import CLI_OPT, NoneCLI
from ax25.ax25_ft.ft_transport import ft_rx, ft_cron, ft_disconnected, l4_backlog
from cfg.default_config import getNew_station_cfg
from cfg.popt_config import POPT_CFG
from core import auto_login_gate, qso_secret
from core.boxmail.hub import boxmail_link_end, boxmail_tap
from cli.conv_detect import conv_tap
from fnc.ansi_strip import conn_text_out
from fnc.str_fnc import conv_time_DE_str


def _ch_of(conn) -> int:
    """ P151: the channel of a QSO line when it is written (core/ui_port/streams.pump_qso files it there, also when
        the connection moved before the pump) """
    try:
        return int(conn.ch_index or 0)
    except (AttributeError, TypeError, ValueError):
        return 0


# conn_disco(): text still in the session buffers (BBS 'FQ', CLI quit text) goes out first,
# DISREQ follows. If the circuit cannot take it in this time, disconnect anyway.
L4_DISC_FLUSH_MAX = 60.0    # s
# Remote monitor: NET/ROM interlink call pairs kept to hide their frames; the oldest go first above this
INTERLINKS_MAX = 256
# Security review COMP B5 (R42, as AX25Conn RX_RAW_MAX): rx_buf_rawData (the QSO text read by the PMS forward start
# of AutoConnTask after its connect script) keeps only its newest bytes instead of growing over the whole circuit.
RX_RAW_MAX = 32768


def add_rx_raw(session, data):
    """received QSO text for the PMS forward start (AutoConnTask), only the newest RX_RAW_MAX bytes (a function, not
    a method: test fakes of the session call receive_netrom_data unbound)"""
    buf = session.rx_buf_rawData
    if not isinstance(buf, bytearray):
        buf = bytearray(buf or b'')
    buf += data
    over = len(buf) - RX_RAW_MAX
    if over > 0:
        del buf[:over]
    session.rx_buf_rawData = buf



def _why(reason: str) -> str:
    """Tail of the end message: R42 (doc/protokolle 3.12) the node left the node table."""
    return ': node unreachable' if reason == 'node_gone' else ''


_UID_SEQ = itertools.count(1)     # the uid's own part (next() of a count is atomic in CPython)


class _NetRomL3State:
    def is_state_5(self):
        return True

    def __str__(self):
        return 'CONNECTED'

class _DummyPRP:
    def is_tx_buffer(self):
        return False

    def init_prp_handshake(self, remote_identy):
        # no PRP over L4 / a local link: the CLI's station-ID hook starts nothing (H48-BBS-6, e2e f2)
        return None

    def prp_tx_esc_cli(self, data):
        return False

    def get_cli_esc_sender_status(self):
        return ''

    def is_prp_opt_id_in_tx_buff(self, opt_id: int):
        return False

    @property
    def prp_tx_buffer(self):
        return self

    def get_payload_fm_tx_buffer(self, pac_len: int):
        return b''


class _PreCLI:
    """ Placeholder CLI until _init_cli(): no identity yet (same result as NoneCLI) """
    stat_identifier = None

    @staticmethod
    def get_own_stat_identy():
        return None


class _DummyUser:
    Language = -1
    sysop = False
    name = ''
    last_conn = None
    sys_pw_autologin = False
    Connects = 0
    Bytes_tx = 0
    Bytes_rx = 0
    sys_pw = ''
    is_new = True
    # read by cliMain.__init__ (a CLI is built for every session, also for unknown calls)
    Encoding = 'UTF-8'
    cli_sidestop = 0          # read by cliMain.send_output (0 = no paging)
    software_str = ''
    CText = ''
    Name = ''
    TYP = ''



def _norm_call(call) -> str:
    """ 'md2bbb-0 ' -> 'MD2BBB' (same rule as AX25Conn.is_requested_call) """
    call = str(call or '').strip().upper()
    return call[:-2] if call.endswith('-0') else call


class NetRomL4Session:
    """Minimal GUI/CLI-compatible NetRom L4 session adapter."""

    net_label = 'NET/ROM'      # shown in the channel's system messages
    SEND_FROM_CLI = True       # cli_send: our CLI's answers set no onward connect expectation (GCV-76)
    ft_stepwise = True         # file transfers send in pieces (the circuit queue has no room for a file)

    def __init__(self, popt_handler, dest_call: str, own_call: str, port_id: int = -1, circuit=None,
                 incoming: bool = False, fixed_rights_level: str = ''):
        auto_login_gate.mark_built(self)    # built for a GUI client below admin: both marks (SECURITY>CORE-85)
        self._popt_handler = popt_handler
        self._userDB = popt_handler.userDB
        self.port_id = int(port_id)
        self.own_port = _DummyPort(self)
        self._port_cfg = POPT_CFG.get_port_CFG_fm_id(self.port_id) or {}
        self.port_name = self._port_cfg.get('parm_PortName', 'NETROM')
        self.parm_PacLen = self._port_cfg.get('parm_PacLen', 236)
        self.parm_MaxFrame = self._port_cfg.get('parm_MaxFrame', 3)
        # Direction first: the CLI reads it while it is built (BBS auto login only on our own
        # outgoing connections, review R18).
        self._incoming_conn = bool(incoming)
        # Fixed rights level bound to the connection (UserDB.rights_manager.fixed_rights_level), e.g.
        # a telnet guest that came over a local link stays a guest. Set before PRP and the CLI exist.
        self.fixed_rights_level = str(fixed_rights_level or '')
        # one number per session: id(self) & 0xFFFF had only ~12 bits (objects are 16-byte aligned), two sessions of
        # the same millisecond (a local link builds uplink and target at once) could get the same uid and push one
        # another out of connection_manager.l4_sessions (R73 ws run, test_routing_local_link)
        self.uid = f"NR-{int(time.time() * 1000)}-{next(_UID_SEQ) & 0xFFFF:04X}"
        self.to_call_str_add = str(dest_call or '').upper()
        self.to_call_str = str(dest_call or '').upper()
        # Destination our side chose when it built this session (C command, uplink, operator QSO);
        # '' on an incoming one. Fixed here, never taken from text (DEV-CLI auto login, review R19).
        self._requested_call = '' if self._incoming_conn else self.to_call_str
        self.my_call_str_add = str(own_call or '').upper()
        self.my_call_str = str(own_call or '').upper()
        self.my_call = str(self.my_call_str).split('-')[0]
        self.via_calls = []
        self.axip_add = ('', 0)
        self.ch_index = 0
        self.tx_buf_ctl = []
        self.tx_buf_2send = []
        self.tx_buf_unACK = {}
        self.rx_buf_last_data = bytearray()
        self.tx_buf_rawData = ByteArrayBuffer()
        # Klartext für den Circuit, solange PRP aktiv ist: geht über den PRP-Sendepuffer raus, der
        # Text nur zwischen vollständigen PRP-Frames einfügt (nie mitten in einen Frame)
        self._prp_raw_out   = ByteArrayBuffer()
        self._interlinks    = {}         # Remote-Monitor: NET/ROM-Interlinks (from, to) ausblenden, älteste zuerst
        self._tx_buf_protocolData = ListBuffer()
        self.rx_buf_rawData = bytearray()
        self.rx_tx_buf_guiData = ListBuffer()
        self.LINK_Connection = None
        self.LINK_rx_buff = ByteArrayBuffer()     # NET/ROM -> linked AX.25 connection
        self.is_link = False
        self.downlink = False                     # True: L4 circuit to an external local (L/L+) station
        self.cli_uplink = False                   # True: started by 'C <node>' in the node CLI of the linked user
        self.connected_said = False               # on_netrom_connected ran ('*** Connected to' is out)
        self._pre_connect_rx = bytearray()        # rx_to_link before that (worker thread): after the line
        self._pre_connect_lock = threading.Lock()
        self.dest_alias = ''
        self.via_call = ''
        self.is_link_remote = False
        self.digi_call = ''
        self.is_digi = False
        self.t1 = 0
        self.t2 = 0
        self.t3 = 0
        self.n2 = 0
        self._await_disco = False
        self.REJ_is_set = False
        self.is_RNR = False
        self.IRTT = 0
        self.vs = 0
        self.vr = 0
        self.RTT_Timer = RTT(self)
        self.tx_byte_count = 0
        self.rx_byte_count = 0
        self.tx_pack_count = 0
        self.rx_pack_count = 0
        self.time_start = datetime.now()
        self.ft_queue = []
        self.ft_obj = None
        self.pipe = None
        self.bbs_connection = None
        self.link_holder_on = False
        self.link_holder_interval = 30
        self.link_holder_timer = time.time()
        self.link_holder_text = '\r'
        self.user_db_ent = self._userDB.get_entry(self.to_call_str)
        if self.user_db_ent is None:
            self.user_db_ent = _DummyUser()
        self.last_connect = getattr(self.user_db_ent, 'last_conn', None)
        self.cli_remote = True
        self.noty_bell = False
        self.cli_type = ''
        self.protocol_handler = None
        self._rx_ax25_frame_conf = {}
        self._stat_cfg = POPT_CFG.get_stat_CFG_fm_call(self.my_call_str) or POPT_CFG.get_stat_CFG_fm_call(self.my_call) or {}
        if not self._stat_cfg:
            # Fallback for missing station config: keep normal user CLI behavior.
            self._stat_cfg = dict(getNew_station_cfg())
            self._stat_cfg['stat_parm_Call'] = self.my_call_str
        self.circuit = circuit
        self._disconnected = False
        self._disc_flush_until = None             # conn_disco() waits for the session buffers (monotonic)
        self._bbs_rx = ByteArrayBuffer()          # BBS forward: RX (worker thread) -> cron (core thread)
        # Like AX25Conn (NoneCLI there): PRP asks session.cli for the own station identity while it is
        # created. The real CLI follows in _init_cli(); PRP reads the identity again for the handshake.
        self.cli = _PreCLI()
        self._prp_remote = self._init_prp()
        self.L3_State = _NetRomL3State()
        self._init_cli()
        if not self._incoming_conn and getattr(self.user_db_ent, 'sys_pw_autologin', False):
            self.cli.change_cli_state(state=6)      # auto sys login: own outgoing connections only
        else:
            self.cli.change_cli_state(state=1)

    def _init_prp(self):
        """ PRP (Fernwartung) auch über NET/ROM-Circuits; bei Problemen bleibt es beim Dummy """
        try:
            from prp.prp_remote import PRPremote
            return PRPremote(self._popt_handler, dict(uid=self.uid, remote_uid=f'{self.uid}:R',
                                                      to_call_str=self.to_call_str, conn_typ='ax25_l3'), self)
        except Exception as ex:
            logger.warning(f'NetRomL4Session: PRP not available: {ex}')
            return _DummyPRP()

    def _new_prp(self):
        """ R83-2 D1: a new PRP instance for the partner called now (ax25Connection.renew_prp) """
        return self._init_prp()

    @property
    def _has_prp(self):
        return not isinstance(self._prp_remote, _DummyPRP) and not self.is_link

    def _prp_cron(self):
        """ PRP-Tasker und PRP-Sendepuffer in den Circuit, höchstens ein Sendefenster im Rückstand """
        prp = self._prp_remote
        prp.tasker()
        cir = self.circuit
        engine = self._get_engine()
        if cir is None or cir.state != 2 or engine is None:
            return
        while len(cir.tx_in) + cir.numtx < max(1, int(self.parm_MaxFrame)):
            payload = prp.prp_tx_buffer.get_payload_fm_tx_buffer(int(self.parm_PacLen), raw_buf=self._prp_raw_out)
            if not payload:
                break
            if not engine.l4_send(cir, bytes(payload)):
                # taken from the buffer, refused by the L4 (circuit ending from elsewhere): never silent
                logger.warning(f'{self._log_ctx()} circuit refused data, {len(payload)} bytes dropped')
                break
            self.tx_byte_count += len(payload)

    def _init_cli(self):
        cli_key = str(self._stat_cfg.get('stat_parm_cli', '') or '').upper()
        # NetRom-L4 user session: use destination station's configured CLI.
        # NETROM CLI is reserved for node<>node INP/link service sessions.
        if cli_key in ('NETROM', '', 'NONE'):
            fallback = str((getNew_station_cfg() or {}).get('stat_parm_cli', CLI_TYP_NO_CLI) or CLI_TYP_NO_CLI).upper()
            if fallback in ('NETROM', '', 'NONE'):
                fallback = 'NODE' if 'NODE' in CLI_OPT else str(CLI_TYP_NO_CLI)
            cli_key = fallback
            self._stat_cfg['stat_parm_cli'] = cli_key
        elif cli_key == 'NO-CLI':
            # Respect explicit NO-CLI config.
            pass
        self.cli_type = str(cli_key or CLI_TYP_NO_CLI)
        self.cli = CLI_OPT.get(self.cli_type, NoneCLI)(self)

    def start_cli(self):
        try:
            # Trigger normal C-Text/prompt flow for incoming user session.
            if not self._incoming_conn:
                return
            # No auto sys login here: the caller chose the challenge (relay login / MD5 oracle).
            self.cli.change_cli_state(state=0)
            out = self.cli._StateManager.state_exec()
            if out:
                self.cli.send_output(out, env_vars=True)
        except Exception as e:
            logger.error(f'NetRomL4Session: start_cli failed: {e}', exc_info=True)

    @property
    def l3_state_id(self):
        return 0 if self._disconnected else 5

    def change_l3_state(self, state: int):
        # CLI quit cron uses this to request disconnect.
        if int(state) in (0, 4):
            self.conn_disco()

    @property
    def get_stat_cfg(self):
        return dict(self._stat_cfg)

    @property
    def get_port_cfg(self):
        return dict(self._port_cfg)

    @property
    def get_param_T2(self):
        return float(self._port_cfg.get('parm_T2', 2))

    @property
    def get_PacLen(self):
        return self.parm_PacLen

    @property
    def get_MaxPac(self):
        return self.parm_MaxFrame

    @property
    def _is_service_connection(self):
        # like AX25Conn: the CLI decides (BOX/NODE: service channel >= 11, SYSOP/CONV: normal channel)
        return bool(getattr(self.cli, 'service_cli', False))

    @property
    def prp(self):
        return self._prp_remote

    def is_prp_opt_id_in_tx_buff(self, opt_id: int):
        """ as AX25Conn: the CLI's abort check (cliMain._check_abort_cmd) asks for a PRP CLI escape waiting to go
        out - GCV-42: "A" at the box over the node (local link) raised AttributeError, no prompt came """
        return self._prp_remote.is_prp_opt_id_in_tx_buff(opt_id)

    @property
    def requested_call(self) -> str:
        """ Like AX25Conn.requested_call: the destination our side asked for, '' when incoming """
        return getattr(self, '_requested_call', '')

    def is_requested_call(self, call: str = None) -> bool:
        """ call (default to_call_str) is the destination we asked for; case and SSID -0 do not
        count. Always False on an incoming session. """
        requested = _norm_call(self.requested_call)
        if not requested:
            return False
        return _norm_call(self.to_call_str if call is None else call) == requested

    @property
    def is_incoming_conn(self):
        return bool(self._incoming_conn)

    def is_incoming_connection(self):
        return bool(self._incoming_conn)

    @property
    def get_tx_buff_len(self):
        # + data queued on the circuit and not sent yet: file transfers send more only when this is 0
        # (the L4 queue must stay below L4_MAX_TXQUEUE, DEV-FileTransfer S7)
        return self.tx_buf_rawData.length + self._prp_raw_out.length + l4_backlog(self.circuit)

    @property
    def get_unACK_buff_len(self):
        return 0

    @property
    def l4_unacked(self) -> int:
        """FT-F2 over L4 (R42, DEV-FileTransfer): frames of the circuit sent and not yet acknowledged by the
        partner's L4 (get_unACK_buff_len stays 0: nACK display and LocalConverse unchanged). 0 without circuit."""
        cir = self._own_circuit()
        try:
            return max(0, int(getattr(cir, 'unacked', 0) or 0))
        except (TypeError, ValueError):
            return 0

    @property
    def rx_frame_count(self) -> int:
        """FT-F2 over L4 (R42, DEV-FileTransfer): frames heard on the L2 link under the circuit (AX25Conn
        rx_frame_count of the neighbour the circuit uses: every I, S, U frame, also of other circuits), so a slow
        but living link keeps a transfer alive. Only rises: on a new link (other way, reconnect) counting goes
        on from that link's current value. Core thread; never raises."""
        cir = self._own_circuit()
        peer = (getattr(cir, 'last_peer', None) or getattr(cir, 'rx_peer', None)) if cir is not None else None
        conn = getattr(peer, 'conn', None)
        total = getattr(self, '_rx_frames_total', 0)
        if conn is None:
            return total
        try:
            count = int(getattr(conn, 'rx_frame_count', 0) or 0)
        except (TypeError, ValueError):
            return total
        if conn is getattr(self, '_rx_frames_conn', None) and count >= self._rx_frames_seen:
            total += count - self._rx_frames_seen
        self._rx_frames_conn, self._rx_frames_seen, self._rx_frames_total = conn, count, total
        return total

    def _own_circuit(self):
        """The circuit while it still belongs to this session. Between the circuit's detach (slot free) and
        on_netrom_disconnect a new circuit may take the slot: its values are not ours (review DEV-Security)."""
        cir = self.circuit
        if cir is None or getattr(cir, 'session', self) is not self:
            return None
        return cir

    @property
    def get_tx_buff(self):
        return self.tx_buf_rawData.buffer_get

    @property
    def is_tx_buff_empty(self):
        return self.tx_buf_rawData.is_empty and self._prp_raw_out.is_empty and not l4_backlog(self.circuit)

    def is_disco(self):
        return self._disconnected

    def set_protocol_handler(self, handler):
        self.protocol_handler = handler
        return True

    def send_protocol_data(self, data: bytes):
        return False

    def _get_engine(self):
        get_engine = getattr(self._popt_handler, 'get_routing_engine', None)
        return get_engine() if get_engine else None

    def set_distance(self):
        if self.user_db_ent and getattr(self.user_db_ent, 'LOC', ''):
            try:
                my_loc = POPT_CFG.get_guiCFG_locator()
                if my_loc:
                    from fnc.loc_fnc import locator_distance
                    self.user_db_ent.Distance = locator_distance(my_loc, self.user_db_ent.LOC)
            except Exception:
                pass

    def _link_holder_reset(self):
        self.link_holder_timer = time.time()

    def wants_remote_monitor(self) -> bool:
        """ N174 R2: True while the PRP remote monitor of this session is on """
        if not self._has_prp:
            return False
        wants = getattr(self._prp_remote, 'wants_remote_monitor', None)
        return bool(wants()) if wants is not None else False

    def remote_monitor_update_tx(self, ax25frame_conf: dict):
        if not self._has_prp:
            return
        # Der Remote-Monitor dieser Session läuft selbst über einen NET/ROM-Interlink. Dessen Frames
        # (I mit PID CF, dazu RR/REJ) würden mitgeschickt, erzeugen neue Interlink-Frames und so fort:
        # Rückkopplung. Daher alle Interlinks (Rufzeichenpaare, auf denen PID CF lief) ausblenden.
        pair = (ax25frame_conf.get('from_call_str', ''), ax25frame_conf.get('to_call_str', ''))
        pid = str(ax25frame_conf.get('pid_hex', '') or '').lower()
        if pid == '0xcf' or ax25frame_conf.get('netrom_cfg'):
            for key in (pair, pair[::-1]):
                self._interlinks.pop(key, None)
                self._interlinks[key] = True
            while len(self._interlinks) > INTERLINKS_MAX:    # capped (review DEV-Cleanup)
                del self._interlinks[next(iter(self._interlinks))]
            return
        if pair in self._interlinks:
            return
        self._prp_remote.remote_monitor_update(ax25frame_conf)

    def send_data(self, data: bytes, gui_echo=True, file_trans=False, use_prp=False, from_cli=False):
        if self._disconnected or not data or not isinstance(data, (bytes, bytearray)):
            return False
        data = bytes(data)
        if self.ft_obj is not None and not file_trans:
            return False
        if not file_trans:
            data = conn_text_out(self, data)            # R82 (cli_station_ident_login.md 2.5), as AX25Conn
            if not data:
                return True
        self._link_holder_reset()
        self._onward_tx(data, file_trans or from_cli)
        if use_prp and self._has_prp and self._prp_remote.prp_tx_esc_cli(data):
            if gui_echo:
                no_eol = data.endswith(b'\n') or data.endswith(b'\r')
                self.send_gui_QSO_PRPstatus(data=self._prp_remote.get_cli_esc_sender_status(), tx=True,
                                            no_eol=no_eol)
                self._send_gui_QSO_tx(data)
            return True
        if gui_echo:
            self._send_gui_QSO_tx(data)
        self.tx_pack_count += 1
        if self._has_prp:
            if self.circuit is None or self.circuit.state != 2:
                self.send_sys_Msg_to_gui('\r*** NET/ROM: not connected\r')
                return False
            self._prp_raw_out.buffer_write(data)     # _prp_cron sendet (und zählt die Bytes)
            return True
        self.tx_byte_count += len(data)
        engine = self._get_engine()
        if engine is not None and engine.l4_send(self.circuit, data):
            return True
        self.send_sys_Msg_to_gui('\r*** NET/ROM: not connected\r')
        return False

    def _send_gui_QSO_tx(self, data: bytes):
        if self.ft_obj or self.pipe:
            return
        data = qso_secret.mask_tx(self, data)   # BBS>CORE-27: a secret line the station sends is '***' in the QSO
        boxmail_tap(self, 'TX', data)       # R62b: the core's box mail hub (one flag check while off)
        conv_tap(self, 'TX', data)         # PRIO 113: converse mark of the channel button
        self.rx_tx_buf_guiData.buffer_write(('TX', data, _ch_of(self)))

    def _send_gui_QSO_rx(self, data: bytes):
        if self.ft_obj or self.pipe:
            return
        data = qso_secret.mask(self, data)  # SECURITY-753: a password line the CLI asked for is '***' in the QSO
        boxmail_tap(self, 'RX', data)       # R62b: the core's box mail hub (one flag check while off)
        conv_tap(self, 'RX', data)         # PRIO 113: converse mark of the channel button
        self.rx_tx_buf_guiData.buffer_write(('RX', data, _ch_of(self)))

    def _send_gui_QSO_sysMsg(self, data: str):
        self.rx_tx_buf_guiData.buffer_write(('SYS', data, _ch_of(self)))

    def send_sys_Msg_to_gui(self, data: str):
        if not data:
            return
        LOG_BOOK.info(fmt_logbook(int(self.ch_index), self.my_call_str, data, self.uid, int(self.port_id)))
        self._send_gui_QSO_sysMsg(data)

    def send_gui_QSO_PRPstatus(self, data: str, tx: bool, no_eol=False):
        tag = TAG_QSO_PRP_STATUS_TX if tx else TAG_QSO_PRP_STATUS_RX
        if no_eol:
            data = '\n' + data
        self.rx_tx_buf_guiData.buffer_write((tag, data, _ch_of(self)))

    def rx_to_link(self, data: bytes) -> bool:
        """Routing worker: bytes for a linked AX.25 connection (bridge, downlink, 'C <node>') go
        into its buffer at once (ByteArrayBuffer is locked); receive_netrom_data(link_done=True)
        does the rest in the core thread. False: not linked, everything follows there."""
        if (not data or not self.is_link or self.LINK_Connection is None or self.bbs_connection is not None
                or self.ft_obj is not None or self._disconnected):
            return False
        if getattr(self, 'cli_uplink', False) and not getattr(self, 'connected_said', True):
            # live (v.100, KOORDINATION): the peer's greeting right after CONNECT ACK reached the user before
            # '*** Connected to' - the 'connected' event waits in the core queue, these bytes went into the
            # user's buffer at once. Until it ran they wait here; on_netrom_connected hands them on after the line
            with self._pre_connect_lock:
                if not self.connected_said:
                    self._pre_connect_rx.extend(data)
                    return True
        self.LINK_rx_buff.buffer_write(bytes(data))
        return True

    def receive_netrom_data(self, data: bytes, link_done: bool = False):
        """Core thread (engine.dispatch_sessions). link_done: rx_to_link() has passed the bytes
        on already: transit data, no BBS/file transfer/PRP check."""
        if not data:
            return
        self.rx_byte_count += len(data)
        self.rx_pack_count += 1
        if link_done:
            self.rx_buf_last_data = bytearray(data)
            add_rx_raw(self, data)
            self._send_gui_QSO_rx(bytes(data))
            if not self.downlink:
                self.exec_cli(bytes(data))
            return
        if self.bbs_connection is not None:
            # BBS forward is running (like AX25Conn: before PRP and CLI): the bytes belong to the
            # forward protocol, binary (LZHUF) included, and are passed on unchanged
            self.rx_buf_last_data = bytearray(data)
            self._bbs_rx.buffer_write(bytes(data))
            self._onward_gap()
            return
        if ft_rx(self, data):
            # file transfer (header line or running transfer, as AX25Conn: before PRP and CLI; S7)
            self.rx_buf_last_data = bytearray()
            self._onward_gap()
            return
        if self._has_prp:
            data = self._prp_remote.prp_rx(bytes(data))   # PRP-Frames heraus, Rest ist Text
            if not data:
                self._onward_gap()
                return
        self.rx_buf_last_data = bytearray(data)
        add_rx_raw(self, data)
        self._send_gui_QSO_rx(bytes(data))
        self.onward_rx(bytes(data))
        if self.is_link and self.LINK_Connection is not None:
            # like AX25Conn._process_recv_data(): the partner pulls it in its _link_crone()
            self.LINK_rx_buff.buffer_write(bytes(data))
            if self.downlink:
                return
        if getattr(self, '_disc_flush_until', None) is not None:
            return      # disconnect requested, last text still going out: no CLI answer to late input
        self.exec_cli(bytes(data))

    # ------------------------------------------------------------------ onward connect (GCV-76)
    def onward_operator(self) -> bool:
        """ GCV-76 (live 31.12.): a session of a terminal channel our operator built (L4 'C <node>' of the GUI, a
            local connect to the own node): the node's '[re]connected to' answers move the channel on, as on an
            AX.25 link (fwd_connect, AX25Conn._set_dest_call_fm_data_inp). Not: an incoming session, a link of the
            node (uplink of a user's 'C', bridge, L/L+ downlink: the text is the user's), the BBS forward over the
            own node (onward_detect: LocalLinkSession._onward_rx) """
        return (not self.is_incoming_conn and not self.is_link and self.cli_uplink is not True
                and self.downlink is not True and getattr(self, 'onward_detect', False) is not True)

    def _onward_tx(self, data: bytes, gap: bool):
        if not self.onward_operator():
            return
        from ax25.ax25_l3.fwd_connect import fwd_state
        if gap or self.bbs_connection is not None or self.pipe is not None:
            fwd_state(self).note_tx_gap()   # our CLI's answer, forward or file data: no command (as AX25Conn)
        else:
            from ax25.ax25_l3.ax25Connection import onward_tx
            onward_tx(self, data)

    def _onward_gap(self):
        if self.onward_operator():
            from ax25.ax25_l3.fwd_connect import fwd_state
            fwd_state(self).rx_gap()

    def onward_rx(self, data: bytes) -> bool:
        """ Core thread: the node's answer lines of the operator's session (onward_operator) """
        if not self.onward_operator() or self.pipe is not None:
            return False
        from ax25.ax25_l3.ax25Connection import onward_rx
        if not onward_rx(self, data):
            return False
        if hasattr(self, 'to_call_str_add'):
            self.to_call_str_add = self.to_call_str     # LocalLinkSession: the channel's shown call
        return True

    def _set_user_db_ent(self):
        """ the call taken from the node's answer (onward_rx): its user DB entry, as AX25Conn """
        ent = self._userDB.get_entry(self.to_call_str)
        if ent is None:
            self.user_db_ent = _DummyUser()
            return
        self.user_db_ent = ent
        ent.Connects += 1
        self.last_connect = ent.last_conn
        ent.last_conn = conv_time_DE_str()
        self.set_distance()

    def _reinit_cli(self):
        """ onward_rx: the CLI for the new partner; never the SYS auto login (call_by_line, as AX25Conn) """
        self._init_cli()
        self.cli.change_cli_state(state=1)

    def exec_cli(self, inp=b''):
        if self.ft_obj or self.pipe or not self.cli_remote:
            return False
        self.cli.cli_exec(inp)
        return True

    def enter_converse_cli(self, channel=None):
        """ CONV / CONVERS at the node prompt, like AX25Conn: a configured converse host partner
        (TNN conversd over NET/ROM, its port 255) becomes a host link, everybody else a user.
        channel: join this converse channel instead of 0 (CONV <channel>). Proposal DEV-Converse. """
        from cli.cli_frontends.cliConv import ConverseCLI
        cli = ConverseCLI(self, channel=channel)
        # host link: accept_host_link has set ConverseLinkCLI; refused login: the old CLI is back
        if not cli.has_left():
            self.cli = cli
        return True

    def conn_disco(self):
        """ User/CLI wants to disconnect: DISREQ is sent by the L4 after the TX queue is empty """
        if self._disconnected or getattr(self, 'end_pending', False):
            return                          # circuit gone, the end is queued for the core thread
        # getattr: sessions built without __init__ (tests, D6 fakes) have no PRP
        prp = None if getattr(self, 'is_link', False) else getattr(self, '_prp_remote', None)
        end_streams = getattr(prp, 'end_streams', None)
        if callable(end_streams):
            # like L2: monitor/log stream subscriptions end, their queue is dropped (never raises)
            end_streams()
        engine = self._get_engine()
        if engine is not None and self.circuit is not None:
            if self._session_tx_pending():
                # the L4 refuses data once the disconnect is requested: let cron() hand the buffers
                # to the circuit first, then disconnect (TNN: DISREQ after the TX queue is empty)
                if getattr(self, '_disc_flush_until', None) is None:
                    self._disc_flush_until = time.monotonic() + L4_DISC_FLUSH_MAX
                return
            self._disc_flush_until = None
            engine.l4_disconnect(self.circuit)
        elif engine is not None and hasattr(engine, 'end_session'):
            # no circuit (yet): any thread (D6) - the end reaches the session in the core thread
            engine.end_session(self, 'local')
        else:
            self.on_netrom_disconnect('local')

    def _session_tx_pending(self) -> bool:
        """Data written by the session (BBS, CLI, linked connection) that the circuit has not taken yet.
        Only while the circuit is connected: before that nothing can go out anyway."""
        cir = self.circuit
        if cir is None or getattr(cir, 'state', 2) != 2:
            return False
        if not self.tx_buf_rawData.is_empty or not self._prp_raw_out.is_empty:
            return True
        # PRP: CLI-ESC text / admin answer in the prio queue (or a prio frame begun) holds the end too;
        # stream frames (monitor, log) do not - end_streams() dropped them
        has_user_tx = getattr(self._prp_remote, 'has_user_tx', None) if self._has_prp else None
        return bool(has_user_tx()) if callable(has_user_tx) else False

    def _disc_flush_cron(self):
        """Core thread, end of cron(): the delayed conn_disco() once the buffers are in the circuit."""
        until = getattr(self, '_disc_flush_until', None)
        if until is None or self._disconnected:
            return
        pending = self._session_tx_pending()
        if pending and time.monotonic() < until:
            return
        self._disc_flush_until = None
        if pending:
            left = self.tx_buf_rawData.length + self._prp_raw_out.length
            logger.warning(f'{self._log_ctx()} disconnect: circuit took no data for '
                           f'{L4_DISC_FLUSH_MAX:.0f} s, {left} bytes dropped')
        engine = self._get_engine()
        if engine is not None and self.circuit is not None:
            engine.l4_disconnect(self.circuit)

    def request(self, kind: str):
        """Any thread (D6, e.g. the port thread of the linked AX25Conn): 'disco' = conn_disco() in
        the core thread. Without a core tasker (GUI quit) it runs here at once."""
        if kind != 'disco':
            raise ValueError(f'unknown session request {kind!r}')
        engine = self._get_engine()
        if engine is None or not hasattr(engine, 'post_session_call'):
            self.conn_disco()
            return
        engine.post_session_call(self, 'conn_disco')

    # D6, the same names as DEV-AX25 AX25Conn.request_*: a linked AX25Conn (link_disco in its port
    # thread) tells this session through them, and it is done in the core thread like all session work.
    def _in_core(self, method: str, *args, **kwargs) -> bool:
        """Run session.<method>() in the core thread: at once when the caller is the core thread
        already (e.g. a local link session ending its partner in cron(): same order as before),
        else queued for it (engine.post_session_call). Without an engine: at once."""
        engine = self._get_engine()
        post = getattr(engine, 'post_session_call', None) if engine is not None else None
        in_core = getattr(engine, 'in_core_thread', None) if engine is not None else None
        if not callable(post) or (callable(in_core) and in_core() is True):
            getattr(self, method)(*args, **kwargs)
        else:
            post(self, method, *args, **kwargs)
        return True

    def request_link_disco(self, reason: str = '', unlink: bool = False) -> bool:
        """Any thread: the linked AX.25 side ended, end this session (and drop the link)."""
        return self._in_core('_linked_side_ended', unlink)

    def _linked_side_ended(self, unlink: bool):
        if unlink:
            self.del_link()
        self.conn_disco()

    def request_cli_state(self, state: int, text: str = '', prompt: bool = False, unlink: bool = False) -> bool:
        """Any thread: back to (or on to) a CLI state, e.g. the node CLI after 'C <call>' ended."""
        return self._in_core('_set_cli_state', int(state), text, prompt, unlink)

    def _set_cli_state(self, state: int, text: str, prompt: bool, unlink: bool):
        if (text or prompt) and not (self._disconnected or getattr(self, 'end_pending', False)):
            self._flush_tx_raw()            # before unlink: an L4 partner's LINK_rx_buff is still reachable
        if unlink:
            self.del_link()
        if self._disconnected or getattr(self, 'end_pending', False) or self.cli is None:
            return
        self.cli.change_cli_state(state)
        if text:
            self.cli.send_output(text, env_vars=False)
        if prompt:
            self.cli.send_prompt()

    def _flush_tx_raw(self):
        """ R63 (partner OpenBCM, live log 25.12.): what waits in tx_buf_rawData (the last text of a local link or
            linked session, e.g. the box's FQ handed on by _other_side_ended) goes before CLI text sent at once
            ('*** Reconnected', prompt): before, it went out in the next cron, behind the prompt. Same condition
            as cron(): only into a connected circuit. """
        buf = getattr(self, 'tx_buf_rawData', None)     # sessions built without __init__ (tests) have none
        link = getattr(self, 'LINK_Connection', None)
        if buf is not None and getattr(self, 'is_link', False) and isinstance(link, NetRomL4Session):
            # K1 (NETROM>BBS-15): as cron(), L4 <-> L4 - the linked session's text first into our buffer
            data = link.LINK_rx_buff.buffer_flush()
            if data:
                buf.buffer_write(data)
        if buf is None or buf.is_empty or not (self.circuit is None or self.circuit.state == 2):
            return
        data = buf.buffer_flush()
        if data:
            self.send_data(bytes(data), gui_echo=True)

    def request_unlink(self) -> bool:
        """Any thread: forget the linked side (del_link in the core thread)."""
        return self._in_core('del_link')

    @staticmethod
    def _request_cli_state(user, state: int, text: str = '', prompt: bool = False, unlink: bool = False):
        """D6: the CLI of a linked AX25Conn is changed in its port thread (DEV-AX25
        conn.request_cli_state). Older AX.25 code without it: the old direct calls."""
        req = getattr(user, 'request_cli_state', None)
        if callable(req):
            req(state, text=text, prompt=prompt, unlink=unlink)
            return
        if unlink:
            user.del_link()
        cli = getattr(user, 'cli', None)
        if cli is None:
            if text:
                user.tx_buf_rawData.buffer_write(text.encode('ASCII', 'ignore'))
            return
        cli.change_cli_state(state)
        if text:
            cli.send_output(text, env_vars=False)
        if prompt:
            cli.send_prompt()

    def on_netrom_connected(self):
        self.send_sys_Msg_to_gui(f'\r*** Connected to {self.to_call_str} ({self.net_label})\r')
        if self.cli_uplink and self.is_link and self.LINK_Connection is not None:
            user = self.LINK_Connection
            if getattr(user, 'cli', None) is not None or callable(getattr(user, 'request_cli_state', None)):
                self._request_cli_state(user, 5)
            self.send_to_link(f'\r*** Connected to {self._dest_str()}\r'.encode('ASCII', 'ignore'))
        NetRomL4Session._release_pre_connect(self)      # through the class: stand-ins of tests have no method

    def _release_pre_connect(self):
        """ the peer's bytes rx_to_link held before '*** Connected to' (worker): now, behind the line """
        lock = getattr(self, '_pre_connect_lock', None)
        if lock is None:                    # sessions built without __init__ (tests)
            self.connected_said = True
            return
        with lock:
            self.connected_said = True
            held, self._pre_connect_rx = bytes(self._pre_connect_rx), bytearray()
        if held and self.is_link and self.LINK_Connection is not None:
            self.LINK_rx_buff.buffer_write(held)

    def _node_str(self, user) -> str:
        engine = self._get_engine()
        if engine is not None and engine.alias:
            return f'{engine.alias}:{engine.node_call}'
        return str(user.my_call_str)

    def _dest_str(self) -> str:
        return f'{self.dest_alias}:{self.to_call_str}' if self.dest_alias else self.to_call_str

    def _return_cli_user(self, reason: str):
        """ 'C <node>' from the node CLI: the user stays connected and gets his node prompt back """
        user = self.LINK_Connection
        self.LINK_Connection = None
        self.is_link = False
        cm = getattr(self._popt_handler, 'connection_manager', None)
        if cm is not None:
            cm.del_link(self.uid)
        if user is None:
            return
        # texts as TNN shows them to the user (busy / failure / reconnected)
        if reason in ('busy', 'failure', 'node_gone'):
            text = f"\r*** {'Busy from' if reason == 'busy' else 'Failure with'} {self._dest_str()}{_why(reason)}\r"
        else:
            text = f'\r*** Reconnected to {self._node_str(user)}\r'
        try:
            # same output path as the prompt: text first, then the node prompt (port thread, D6)
            self._request_cli_state(user, 1, text=text, prompt=True, unlink=True)
        except Exception as ex:
            logger.error(f'NetRomL4Session: return to node CLI failed: {ex}', exc_info=True)

    def on_netrom_disconnect(self, reason: str = ''):
        """ Called by the routing engine when the circuit is gone """
        if self._disconnected:
            return
        self._disconnected = True
        self.circuit = None
        boxmail_link_end(self)              # GCV-59: the box mail hub closes the channel (one flag check while off)
        self._bbsFwd_disc()
        text = {'busy': 'Busy fm', 'failure': 'Failure with', 'node_gone': 'Failure with'}.get(reason,
                                                                                         'Disconnected fm')
        cm = getattr(self._popt_handler, 'connection_manager', None)
        failed = reason in ('busy', 'failure', 'node_gone')
        if failed or cm is None:
            # a plain end is logged by connection_manager.end_connection() (log book + QSO window)
            self.send_sys_Msg_to_gui(f'\r*** {text} {self.to_call_str} ({self.net_label}){_why(reason)}\r')
        if self.cli_uplink and self.is_link:
            self._return_cli_user(reason)
        elif getattr(self, 'l2_uplink', False) and failed:
            # L2 user bridged into NET/ROM: tell him why before his link is closed
            self.send_to_link(f'\r*** {text} {self.to_call_str}{_why(reason)}\r'.encode('ASCII', 'ignore'))
        try:
            self.conn_cleanup()
            if cm is not None:
                cm.l4_sessions.pop(self.uid, None)
                cm.end_connection(self)
        except Exception as ex:
            logger.error(f'NetRomL4Session: disconnect cleanup failed: {ex}', exc_info=True)

    def conn_cleanup(self):
        self._disconnected = True
        ft_disconnected(self)               # a running transfer ends, a partial file stays '.part'
        try:
            self.link_disco()
        except Exception as ex:
            logger.error(f'NetRomL4Session: link_disco failed: {ex}', exc_info=True)
        if hasattr(self.cli, 'cli_conn_cleanup'):
            try:
                self.cli.cli_conn_cleanup()
            except Exception as ex:
                logger.error(f'NetRomL4Session: CLI cleanup failed: {ex}', exc_info=True)
        prp_close = getattr(getattr(self, '_prp_remote', None), 'close', None)
        if callable(prp_close):
            try:
                prp_close()     # PRP log stream leaves the log hub (F3); _DummyPRP has none
            except Exception as ex:
                logger.error(f'NetRomL4Session: PRP close failed: {ex}', exc_info=True)

    def clear_tx_buff(self):
        self.tx_buf_rawData.buffer_clear()
        self._prp_raw_out.buffer_clear()

    # ------------------------------------------------------------------
    # BBS forward over the circuit. Same interface as AX25Conn; bbs.BBSConnection uses port_id,
    # to_call_str, rx_buf_last_data, send_data(), conn_disco() and bbs_connection of the session.
    def _log_ctx(self) -> str:
        return f'NET/ROM L4 {self.my_call_str}>{self.to_call_str}:'

    def _get_bbs(self):
        get_bbs = getattr(self._popt_handler, 'get_bbs', None)
        bbs = get_bbs() if get_bbs else None
        if bbs is None:
            logger.warning(f'{self._log_ctx()} BBS forward refused: BBS not running')
        return bbs

    def _bbs_set(self, bbs_conn, what: str) -> bool:
        if bbs_conn is None:
            logger.warning(f'{self._log_ctx()} BBS forward refused ({what}): BBS did not accept, see bbs log')
            return False
        self.bbs_connection = bbs_conn
        logger.info(f'{self._log_ctx()} BBS forward started ({what})')
        return True

    def bbsFwd_init(self):
        """ Outgoing forward (we connected the partner BBS) """
        if self.bbs_connection or self._disconnected:
            return False
        bbs = self._get_bbs()
        if bbs is None:
            return False
        return self._bbs_set(bbs.init_tx_fwd(self), 'outgoing')

    def bbsFwd_start_reverse(self):
        """ Manual forward on a connection that is already up (partner identified as BBS) """
        ident = getattr(self.cli, 'stat_identifier', None)
        if self.bbs_connection or self._disconnected or ident is None \
                or getattr(ident, 'typ', '') != 'BBS' or getattr(ident, 'e', False):
            return False
        bbs = self._get_bbs()
        if bbs is None:
            return False
        return self._bbs_set(bbs.init_rev_fwd_conn(self), 'reverse')

    def bbsFwd_start(self):
        """ Incoming forward: called by cliBOX when a configured FWD partner connects us """
        if self._disconnected:
            return False
        if self.bbs_connection:
            logger.warning(f'{self._log_ctx()} BBS forward already running')
            return False
        bbs = self._get_bbs()
        if bbs is None:
            return False
        return self._bbs_set(bbs.init_fwd_conn(self), 'incoming')

    def _bbsFwd_cron(self):
        """ Core thread: RX data into the forward state machine, then let it work """
        bbs_conn = self.bbs_connection
        if bbs_conn is None:
            return False
        data = self._bbs_rx.buffer_flush()
        if data and not bbs_conn.connection_rx(bytes(data)):
            self.exec_cli(bytes(data))       # like AX25Conn: not taken by the forward -> CLI
        if self.bbs_connection is not None:
            self.bbs_connection.connection_cron()
        return True

    def _bbsFwd_disc(self):
        bbs_conn = self.bbs_connection
        if bbs_conn is None:
            return False
        self._bbs_rx.buffer_clear()
        try:
            bbs_conn.end_conn()
        except Exception as ex:
            logger.error(f'{self._log_ctx()} BBS forward: end failed: {ex}', exc_info=True)
        self.bbs_connection = None
        return True

    # ------------------------------------------------------------------
    # Linked connections (node CLI 'C <call>' and L/L+ downlinks)
    def new_link_connection(self, conn):
        """ Same contract as AX25Conn.new_link_connection() for the non-remote side """
        if conn is None:
            return False
        cm = self._popt_handler.connection_manager
        cm.link_connections[str(conn.uid)] = conn, conn.my_call_str
        self.LINK_Connection = conn
        self.is_link = True
        return True

    def link_disco(self, reconnect=True):
        if not self.is_link or self.LINK_Connection is None:
            return
        link = self.LINK_Connection
        req = getattr(link, 'request_link_disco', None)
        if callable(req):
            # D6: the AX25Conn ends itself in its port thread (set-up aborted or DISC). GCV-50: a 'C <node>'
            # session in setup lets go of us too - nothing of its circuit reaches this user any more
            if l4_uplink_in_setup(link):
                req('l4 end', unlink=True)
            else:
                req('l4 end')
            self.del_link()
            return
        if link.l3_state_id in (1, 2):
            link.set_T1(stop=True)
            link.change_l3_state(0)
        else:
            link.conn_disco()
        self.del_link()

    def send_to_link(self, inp: bytes):
        if inp and self.is_link and self.LINK_Connection is not None:
            self.LINK_Connection.tx_buf_rawData.buffer_write(inp)

    def del_link(self):
        if self.LINK_Connection is not None:
            self.LINK_Connection = None
            self.is_link = False
        self._popt_handler.connection_manager.del_link(self.uid)

    def set_T1(self, stop=False, link_remote=False):
        return

    def set_T2(self, stop=False, link_remote=False):
        return

    # ------------------------------------------------------------------
    # L/L+ downlink
    def start_downlink(self, peer_call: str, via: list, port_id: int, axip: tuple):
        """ Core thread: AX.25 connect '<user> via <node>-<port> [digis]' to the local station """
        self.downlink = True
        self.cli = DownlinkCLI(self)
        cm = self._popt_handler.connection_manager
        conn, msg = cm.new_outgoing_connection(
            dest_call=peer_call, own_call=self.to_call_str, via_calls=list(via), port_id=int(port_id),
            axip_add=tuple(axip), exclusive=True, link_conn=self, is_service=True)
        if not conn:
            logger.warning(f'NetRom: downlink {self.to_call_str} -> {peer_call} failed: {str(msg).strip()}')
            self.on_downlink_lost()
            return False
        return True

    def on_downlink_connected(self):
        engine = self._get_engine()
        if engine is not None and self.circuit is not None:
            engine.post('l4_downlink', self.circuit, True)

    def on_downlink_lost(self):
        self.tx_buf_rawData.buffer_clear()       # no '*** Reconnected' text into the circuit
        self._prp_raw_out.buffer_clear()
        self.LINK_Connection = None
        self.is_link = False
        engine = self._get_engine()
        if engine is not None and self.circuit is not None:
            engine.post('l4_downlink', self.circuit, False)

    def cron(self):
        """ Core thread: data a linked AX.25 connection wrote into tx_buf_rawData goes out via L4 """
        if self._disconnected:
            return
        ft_cron(self)                       # file transfer over the circuit (DEV-FileTransfer S7)
        link = self.LINK_Connection
        if self.is_link and isinstance(link, NetRomL4Session):
            # L4 <-> L4 (node CLI user on a circuit connects on via NET/ROM): an AX25Conn
            # partner moves the data in its _link_crone(), two sessions pull from each other
            data = link.LINK_rx_buff.buffer_flush()
            if data:
                self.tx_buf_rawData.buffer_write(data)
        if not self.tx_buf_rawData.is_empty and (self.circuit is None or self.circuit.state == 2):
            data = self.tx_buf_rawData.buffer_flush()
            if data:
                self.send_data(bytes(data), gui_echo=True)
        self._bbsFwd_cron()
        if self._has_prp:
            self._prp_cron()
        elif not self._prp_raw_out.is_empty:
            # Session ist inzwischen Link/Transit: gepufferten Text direkt senden
            data = self._prp_raw_out.buffer_flush()
            engine = self._get_engine()
            if data and engine is not None and self.circuit is not None:
                if engine.l4_send(self.circuit, bytes(data)):
                    self.tx_byte_count += len(data)
                else:
                    logger.warning(f'{self._log_ctx()} circuit refused data, {len(data)} bytes dropped')
        self._disc_flush_cron()


class DownlinkCLI(NoneCLI):
    """
    CLI stand-in for an L4 circuit that is converted into an AX.25 connection to an
    external local (L/L+) station (TNN: CONREQ to an L3LOCAL destination).
    The linked AX.25 connection reports via change_cli_state():
      5 = connected (accept_connection)  -> send CONACK
      1 = link ended (link_disco)         -> refuse / end the circuit
    """

    def change_cli_state(self, state: int = 1):
        session = self._connection
        if int(state) == 5:
            session.on_downlink_connected()
        elif int(state) == 1:
            session.on_downlink_lost()

    def send_prompt(self):
        return

    def cli_exec(self, inp=b''):
        return ''

    def cli_cron(self):
        return


class _DummyPort:
    def __init__(self, session):
        self._session = session
        self.port_id = session.port_id
        self.popt_handler = session._popt_handler

    def del_connections(self, conn=None):
        return
