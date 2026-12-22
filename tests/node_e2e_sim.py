"""
End-to-end simulation of the node station D (PRIO 38 c, R36, DEV-AX25/berichte/BEFUND_L3DIGI_NODECONNECT.md):
station A reaches station C through PoPT's node D. A and C do not hear each other, both hear D.
Paths: L2 digi, L3 (managed) digi, routing digi (node call in the path) and node connect (A connects to D's
NODE station and types 'C <call>').

Unlike tests/digi_sim.py, D runs PoPT's real code from the port up:
- real AX25Port receive and send path (_make_port: no device, no thread; port task and TX handler per tick)
- real AX25Conn on every side of D: station config (set_station_cfg, R34/R35 fallbacks), CLI (NODE), user DB,
  connection cleanup
- real ConnectionManager: channel assignment under its lock, new_outgoing_connection with its checks (port,
  AXIP, SSID collision, rights gate), accept/end handling
- real POPT_CFG with a configuration of its own (port, station, digi config, block list), so
  get_stationCalls_fm_port, get_digi_is_enabled and the SSID handling run as in PoPT
Replaced: the radio channel (tests/portgroup_sim.py), the stations A and C (plain L2 stations, SimConn), the GUI,
sound, MH list (a small table), the GUI's reading of the QSO buffer (as core qso_drain_task, 0.5 s), the user DB's table (empty, real UserDB code) and - for the routing digi only - the routing engine of DEV-NetRom (digi_route:
one fixed route). Every ERROR/CRITICAL log line of D is collected (errors).

Not a test module itself: tests/test_ax25_node_e2e_sim.py uses it. Calls are free inventions (MD<n>xxx).
"""
import copy
import logging
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_l3 import ax25Connection, ax25_L3_StateTab, ax25RTT, ax25Digi
from ax25.ax25_ports import ax25Port as port_mod
from cfg.constant import CLI_TYP_NODE
from cfg.default_config import getNew_digi_cfg, getNew_port_cfg, getNew_station_cfg
from cfg.logger_config import logger as popt_logger
from cfg.popt_config import POPT_CFG
from classes.CLbuffers import ListBuffer
from core.connection_manager import ConnectionManager
from UserDB.UserDBmain import USER_DB
from portgroup_sim import Clock, Medium, Radio, _make_port, decode
from test_ax25_l2_two_station_sim import SimConn

TICK = 0.01
CALL_A = 'MD1AAA'       # caller
CALL_C = 'MD3CCC'       # target
STATION = 'MD2DIG'      # PoPT station of D (CLI NODE), also its digi call
NODE = 'MD2NOD'         # node call of the routing engine (routing digi)


class _Errors(logging.Handler):
    def __init__(self):
        super().__init__(logging.ERROR)
        self.lines = []

    def emit(self, record):
        self.lines.append(f'{record.module}:{record.lineno}: {record.getMessage()}')


class _MH:
    """ the part of the MH list D uses: heard calls {call: port_id}, AXIP addresses from a table """

    def __init__(self, axip, heard=None):
        self.axip = dict(axip)
        self.heard = dict(heard or {})

    def mh_get_data_fm_call(self, call, port_id=-1):
        if str(call) not in self.heard:
            return None
        return SimpleNamespace(port_id=self.heard[str(call)], all_routes=[], route=[], axip_add=('', 0))

    def get_AXIP_fm_DB_MH(self, call_str, param_fail=0):
        return self.axip.get(str(call_str), ('', 0))

    def __getattr__(self, name):
        return lambda *a, **kw: None


class _Engine:
    """ routing engine stand-in (DEV-NetRom): node call and one route per target """

    def __init__(self, node_call, routes):
        self.enabled = True
        self.node_call = node_call
        self.routes = dict(routes)

    def digi_route(self, call):
        return self.routes.get(call)

    def claim_incoming_link(self, conn):
        return None         # no node interlink here (engine.claim_incoming_link: no neighbour of that call)

    def claim_auto_link(self, conn, pid, data):
        return None         # no autorouting


class NodeSim:
    """
    A -> C through D. Knobs:
      mode          'l2' | 'l3' (digi of STATION) | 'route' (node call NODE, routing engine) | 'node' (A connects
                    to STATION and types 'C MD3CCC')
      ports         port ids of D; all hear the one channel, the first handles it
      digi_ssid     SSID of the digi call in A's path (l2/l3); with the rule 'ssid' also D's TX port
      digi_cfg      overrides of getNew_digi_cfg()
      station       False: D has no station config for STATION (only digi_cfg)
      c_present     False: C never answers
      node_call     routing engine's node call ('route'), e.g. STATION: the node call is a PoPT station
      heard         MH list of D {call: port_id}
    """

    def __init__(self, mode='l3', ports=(0,), digi_ssid=0, digi_cfg=None, station=True, c_present=True,
                 seed=1, baud=1200, paclen=128, maxframe=3, n2=10, node_call=NODE, heard=None):
        self.mode = mode
        self.clock = Clock()
        self.medium = Medium(self.clock, seed=seed)
        self.conn_kw = dict(paclen=paclen, maxframe=maxframe, n2=n2, baud=baud)
        self.errors = _Errors()
        self.digi_call = f'{STATION}-{digi_ssid}' if digi_ssid else STATION
        # --- configuration (real POPT_CFG, own content)
        cfg = copy.deepcopy(POPT_CFG._config)
        cfg['port_cfgs'] = {pid: dict(getNew_port_cfg(), parm_PortNr=pid, parm_PortName=f'SIM{pid}',
                                      parm_PortTyp='KISSTCP', parm_baud=baud, parm_PacLen=paclen,
                                      parm_MaxFrame=maxframe, parm_N2=n2, parm_TXD=400,
                                      parm_StationCalls=[STATION] if station else [])
                            for pid in ports}
        cfg['stat_cfgs'] = {STATION: dict(getNew_station_cfg(), stat_parm_Call=STATION,
                                          stat_parm_cli=CLI_TYP_NODE)} if station else {}
        cfg['digi_cfg'] = {}
        if mode in ('l2', 'l3'):
            cfg['digi_cfg'][STATION] = dict(getNew_digi_cfg(), digi_enabled=True, managed_digi=mode == 'l3',
                                            **(digi_cfg or {}))
        cfg['block_list'] = {}
        cfg['pipe_cfgs'] = {}
        self.cfg = cfg
        # --- D
        self.handler = mock.MagicMock(name='popt_handler')     # GUI, sound, API, ... : not on the tested path
        self.handler.get_gui.return_value = None
        self.handler.get_MH = _MH({}, heard)
        self.handler.userDB = USER_DB                           # real user DB, empty table of its own
        self.handler.get_userDB.return_value = USER_DB
        self.node_call = node_call
        self.engine = _Engine(node_call, {CALL_C: dict(port_id=ports[0], digis=[], axip=('', 0))}) \
            if mode == 'route' else None
        self.handler.get_routing_engine.return_value = self.engine
        self.ports = {pid: _make_port(pid, baud) for pid in ports}
        self.handler.port_manager = SimpleNamespace(ax25_ports=self.ports, get_port_by_id=self.ports.get,
                                                    rx_echo={}, get_all_ports=lambda: dict(self.ports))
        self.handler.get_all_ports.side_effect = lambda: dict(self.ports)
        self.manager = ConnectionManager(self.handler)
        self.handler.connection_manager = self.manager
        self.handler.get_all_connections.side_effect = self.manager.get_all_connections
        self.mh_port = ports[0]
        self._patches = [mock.patch.object(m, 'time', SimpleNamespace(time=self.clock, monotonic=self.clock))
                         for m in (ax25Connection, ax25_L3_StateTab, ax25RTT, port_mod, ax25Digi)]
        self._patches += [mock.patch.object(POPT_CFG, '_config', cfg), mock.patch.object(USER_DB, 'db', {})]
        for p in self._patches:
            p.start()
        popt_logger.addHandler(self.errors)
        self._log_level = popt_logger.level
        for pid, port in self.ports.items():
            name = f'D{pid}'
            port._popt_handler = self.handler
            port._port_cfg = POPT_CFG.get_port_CFG_fm_id(pid)
            port._reset_ft_wait_timer = lambda frame: None
            port._rx_UI_handler = lambda ax25_frame: None
            port.multi_ch_tnc = SimpleNamespace(multi_ch_tx=lambda frame: False, multi_ch_slave_tasks=lambda: None)
            port.pipes = {}
            port._unProto_buf = ListBuffer()
            port.tx_out = lambda fr, ch=0, name=name: self.medium.radios[name].send(bytes(fr.data_bytes))
            self.medium.add(Radio(name, baud=baud), lambda raw, port=port: self._d_rx(port, raw))
        self.medium.add(Radio('A', baud=baud), self._a_rx)
        self.medium.add(Radio('C', baud=baud), self._c_rx)
        for st in ('A', 'C'):
            if st == 'C' and not c_present:
                continue
            for pid in ports:
                self.medium.link(st, f'D{pid}', p=1.0)
        self.a = SimConn(CALL_A, STATION if mode == 'node' else CALL_C, incoming=False, **self.conn_kw)
        self.a.via_calls = [] if mode == 'node' else [node_call if mode == 'route' else self.digi_call]
        self.c = None
        self.c_seen_path = None     # path of the first SABM C got (C's view of the caller)
        self._ticks = 0

    def close(self):
        popt_logger.removeHandler(self.errors)
        for p in self._patches:
            p.stop()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False

    # --- stations
    def _d_rx(self, port, raw):
        frame = decode(raw)
        port._set_rx_TXD()
        if port.port_id != self.mh_port:
            return
        port.rx_handler(frame)

    def _a_rx(self, raw):
        frame = decode(raw)
        if frame.to_call.call_str != CALL_A or self.a.closed:
            return
        if frame.via_calls and not frame.is_digipeated:
            return
        self.a.handle_rx(frame)

    def _c_rx(self, raw):
        frame = decode(raw)
        if frame.to_call.call_str != CALL_C or (frame.via_calls and not frame.is_digipeated):
            return
        if self.c is None:
            if frame.ctl_byte.flag not in ('SABM', 'SABME'):
                return
            self.c_seen_path = (frame.from_call.call_str, [ca.call_str for ca in frame.via_calls])
            self.c = SimConn(CALL_C, frame.from_call.call_str, incoming=True, **self.conn_kw)
            self.c.via_calls = [ca.call_str for ca in reversed(frame.via_calls)]
            self.c.set_T1()
            self.c.set_T3()
        if not self.c.closed:
            self.c.handle_rx(frame)
        elif frame.ctl_byte.flag == 'DISC':
            # a real port takes a frame of no link into a new link in S1, which answers a DISC with DM. Before the
            # model dropped it: a lost UA kept D sending DISC up to N2 (R42, T1 jitter moved a UA into D's own send)
            dm = AX25Frame(dict(uid=f'{CALL_C}:{frame.from_call.call_str}', from_call_str=CALL_C,
                                to_call_str=frame.from_call.call_str, via_calls=list(self.c.via_calls),
                                axip_add=('', 0), digi_call=''))
            dm.ctl_byte.DMcByte()
            dm.encode_ax25frame()
            self.medium.radios['C'].send(bytes(dm.data_bytes))

    @staticmethod
    def _frames(conn):
        if conn is None or conn.closed:
            return []
        conn.exec_cron()
        if conn.closed or (conn.t2 and conn.t2 > ax25Connection.time.time()):
            return []
        out = list(conn.tx_buf_ctl) + list(conn.tx_buf_2send)
        conn.tx_buf_ctl = []
        conn.tx_buf_2send = []
        conn.REJ_is_set = False
        for frame in out:
            frame.encode_ax25frame()
        return out

    def step(self):
        self.medium.step()
        for frame in self._frames(self.a):
            self.medium.radios['A'].send(bytes(frame.data_bytes))
        for frame in self._frames(self.c):
            self.medium.radios['C'].send(bytes(frame.data_bytes))
        for port in self.ports.values():
            port._task_Port()
            if self.clock.now > port._TXD:
                port._tx_handler()
        self._ticks += 1
        if not self._ticks % 50:
            # core tasker (0.5 s) without GUI: qso_drain_task empties rx_tx_buf_guiData, conn_cleanup waits for it
            for conn in self.d_conns():
                conn.rx_tx_buf_guiData.buffer_read_all()
        self.clock.now += TICK

    def run_until(self, cond, max_s=600.0):
        end = self.clock.now + max_s
        while not cond():
            if self.clock.now >= end:
                return False
            self.step()
        return True

    def run_for(self, seconds):
        end = self.clock.now + seconds
        while self.clock.now < end:
            self.step()

    # --- evaluation
    def a_up(self):
        return not self.a.closed and self.a.l3_state_id >= 5

    def c_up(self):
        return self.c is not None and not self.c.closed and self.c.l3_state_id >= 5

    def d_conns(self):
        return [c for p in self.ports.values() for c in p.connections.values()]

    def digi_entries(self):
        return sum(len(p._digi_connections) for p in self.ports.values())

    def channels(self):
        return sorted(int(c.ch_index) for c in self.d_conns())

    def a_text(self):
        return bytes(self.a.rx_data).decode('ASCII', 'replace')
