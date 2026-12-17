import time
from datetime import datetime

from classes.CLbuffers import ByteArrayBuffer, ListBuffer
from ax25.ax25_l3.ax25RTT import RTT
from cfg.constant import CLI_TYP_NO_CLI, TAG_QSO_PRP_STATUS_RX, TAG_QSO_PRP_STATUS_TX
from cfg.logger_config import LOG_BOOK, logger
from cli import CLI_OPT, NoneCLI
from cfg.default_config import getNew_station_cfg
from cfg.popt_config import POPT_CFG



class _NetRomL3State:
    def is_state_5(self):
        return True

    def __str__(self):
        return 'CONNECTED'

class _DummyPRP:
    def is_tx_buffer(self):
        return False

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



class NetRomL4Session:
    """Minimal GUI/CLI-compatible NetRom L4 session adapter."""

    def __init__(self, popt_handler, dest_call: str, own_call: str, port_id: int = -1, circuit=None):
        self._popt_handler = popt_handler
        self._userDB = popt_handler.userDB
        self.port_id = int(port_id)
        self.own_port = _DummyPort(self)
        self._port_cfg = POPT_CFG.get_port_CFG_fm_id(self.port_id) or {}
        self.port_name = self._port_cfg.get('parm_PortName', 'NETROM')
        self.parm_PacLen = self._port_cfg.get('parm_PacLen', 236)
        self.parm_MaxFrame = self._port_cfg.get('parm_MaxFrame', 3)
        self._incoming_conn = False
        self.uid = f"NR-{int(time.time() * 1000)}-{id(self) & 0xFFFF:04X}"
        self.to_call_str_add = str(dest_call or '').upper()
        self.to_call_str = str(dest_call or '').upper()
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
        self._tx_buf_protocolData = ListBuffer()
        self.rx_buf_rawData = bytearray()
        self.rx_tx_buf_guiData = ListBuffer()
        self.LINK_Connection = None
        self.is_link = False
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
        self._prp_remote = _DummyPRP()
        self.L3_State = _NetRomL3State()
        self._init_cli()
        if hasattr(self.user_db_ent, 'sys_pw_autologin'):
            if not self.user_db_ent.sys_pw_autologin:
                self.cli.change_cli_state(state=1)
            else:
                self.cli.change_cli_state(state=6)
        else:
            self.cli.change_cli_state(state=1)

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
            if getattr(self.user_db_ent, 'sys_pw_autologin', False):
                self.cli.change_cli_state(state=6)
                return
            self.cli.change_cli_state(state=0)
            out = self.cli._StateManager.state_exec()
            if out:
                self.cli.send_output(out, env_vars=True)
        except Exception as e:
            logger.error(f'NetRomL4Session: start_cli failed: {e}')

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
        return False

    @property
    def prp(self):
        return self._prp_remote

    @property
    def is_incoming_conn(self):
        return bool(self._incoming_conn)

    def is_incoming_connection(self):
        return bool(self._incoming_conn)

    @property
    def get_tx_buff_len(self):
        return self.tx_buf_rawData.length

    @property
    def get_unACK_buff_len(self):
        return 0

    @property
    def get_tx_buff(self):
        return self.tx_buf_rawData.buffer_get

    @property
    def is_tx_buff_empty(self):
        return self.tx_buf_rawData.is_empty

    def is_disco(self):
        return self._disconnected

    def set_protocol_handler(self, handler):
        self.protocol_handler = handler
        return True

    def send_protocol_data(self, data: bytes):
        return False

    def _get_router(self):
        engine = getattr(self._popt_handler, 'get_routing_engine', lambda: None)()
        return getattr(engine, 'netrom', None) if engine else None

    def _get_circuit_mgr(self):
        router = self._get_router()
        return getattr(router, 'circuits', None) if router else None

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

    def remote_monitor_update_tx(self, ax25frame_conf: dict):
        # NetRom L4 session has no AX25 remote-monitor PRP channel; ignore safely.
        return

    def send_data(self, data: bytes, gui_echo=True, file_trans=False, use_prp=False):
        if self._disconnected or not data or not isinstance(data, (bytes, bytearray)):
            return False
        data = bytes(data)
        if self.ft_obj is not None and not file_trans:
            return False
        self._link_holder_reset()
        if gui_echo:
            self._send_gui_QSO_tx(data)
        self.tx_byte_count += len(data)
        self.tx_pack_count += 1
        mgr = self._get_circuit_mgr()
        if mgr and self.circuit and hasattr(mgr, 'send_user_data'):
            try:
                ok = bool(mgr.send_user_data(self.circuit, data))
                if not ok:
                    self.send_sys_Msg_to_gui('\r*** NET/ROM: no active circuit\r')
                return ok
            except Exception as error:
                logger.error(f'NetRomL4Session: send failed: {error}')
                self.send_sys_Msg_to_gui(f'\r*** NET/ROM send error: {error}\r')
                return False
        self.send_sys_Msg_to_gui('\r*** NET/ROM: not connected\r')
        return False

    def _send_gui_QSO_tx(self, data: bytes):
        if self.ft_obj or self.pipe:
            return
        self.rx_tx_buf_guiData.buffer_write(('TX', data))

    def _send_gui_QSO_rx(self, data: bytes):
        if self.ft_obj or self.pipe:
            return
        self.rx_tx_buf_guiData.buffer_write(('RX', data))

    def _send_gui_QSO_sysMsg(self, data: str):
        self.rx_tx_buf_guiData.buffer_write(('SYS', data))

    def send_sys_Msg_to_gui(self, data: str):
        if not data:
            return
        lb_msg = f"CH {int(self.ch_index)} - {str(self.my_call_str)}: - {str(self.uid)} - Port: {int(self.port_id)}"
        LOG_BOOK.info(lb_msg)
        LOG_BOOK.info(f"CH {int(self.ch_index)} - {str(self.my_call_str)}: {data}")
        self._send_gui_QSO_sysMsg(data)

    def send_gui_QSO_PRPstatus(self, data: str, tx: bool, no_eol=False):
        tag = TAG_QSO_PRP_STATUS_TX if tx else TAG_QSO_PRP_STATUS_RX
        if no_eol:
            data = '\n' + data
        self.rx_tx_buf_guiData.buffer_write((tag, data))

    def receive_netrom_data(self, data: bytes):
        if not data:
            return
        self.rx_byte_count += len(data)
        self.rx_pack_count += 1
        self.rx_buf_last_data = bytearray(data)
        self.rx_buf_rawData += data
        self._send_gui_QSO_rx(bytes(data))
        self.exec_cli(bytes(data))

    def exec_cli(self, inp=b''):
        if self.ft_obj or self.pipe or not self.cli_remote:
            return False
        self.cli.cli_exec(inp)
        return True

    def enter_converse_cli(self):
        return False

    def conn_disco(self):
        if self._disconnected:
            return
        self._disconnected = True
        mgr = self._get_circuit_mgr()
        circuit = self.circuit
        if mgr and circuit:
            try:
                # Prevent close_circuit() -> _close_circuit() -> on_netrom_disconnect() recursion.
                if getattr(circuit, 'session', None) is self:
                    circuit.session = None
                if hasattr(mgr, 'close_circuit'):
                    mgr.close_circuit(circuit)
                elif hasattr(mgr, '_close_circuit'):
                    mgr._close_circuit(circuit, notify=False)
            except Exception:
                pass
        self.send_sys_Msg_to_gui(f'\r*** Disconnected fm {self.to_call_str}\r')
        try:
            cm = getattr(self._popt_handler, 'connection_manager', None)
            if cm and hasattr(cm, 'netrom_connections'):
                cm.netrom_connections.pop(self.uid, None)
            if cm:
                cm.end_connection(self)
        except Exception:
            pass

    def on_netrom_disconnect(self):
        if self._disconnected:
            return
        self._disconnected = True
        self.send_sys_Msg_to_gui(f'\r*** NET/ROM disconnected: {self.to_call_str}\r')
        try:
            mgr = getattr(self._popt_handler, 'connection_manager', None)
            if mgr and hasattr(mgr, 'netrom_connections'):
                mgr.netrom_connections.pop(self.uid, None)
            if mgr:
                mgr.end_connection(self)
        except Exception:
            pass

    def conn_cleanup(self):
        self._disconnected = True
        if hasattr(self.cli, 'cli_conn_cleanup'):
            try:
                self.cli.cli_conn_cleanup()
            except Exception:
                pass

    def clear_tx_buff(self):
        self.tx_buf_rawData.buffer_clear()


class _DummyPort:
    def __init__(self, session):
        self._session = session
        self.port_id = session.port_id
        self.popt_handler = session._popt_handler

    def del_connections(self, conn=None):
        return
