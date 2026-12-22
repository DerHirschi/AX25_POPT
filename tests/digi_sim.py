"""
Digipeater simulation on level 2 (PRIO 38 D2, DEV-AX25/berichte/BERICHT_DIGI_L2.md): station A connects
station C via PoPT's digi D. A and C do not hear each other, both hear D.
- A and C: plain AX.25 stations (real L2 state machine via SimConn).
- D: a real AX25Port with its real receive path (rx_handler: link handler, managed/simple digi), the real
  AX25DigiConnection and the real link mechanics of AX25Conn (new_digi_connection, accept_connection,
  _link_crone, send_to_link, link_disco, end_connection). Replaced is only what is outside layer 2: the
  connection manager (a small table), station config, user DB, CLI and GUI.
- The radio channel is the medium of tests/portgroup_sim.py (TNC with DCD, p-persistence, bursts, collisions).

Not a test module itself (no test_ prefix): tests/test_ax25_digi_sim.py uses it.
Calls are free inventions (MD<n>xxx).
"""
import logging
import threading
from collections import deque
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_l3 import ax25Connection, ax25_L3_StateTab, ax25RTT, ax25Digi
from ax25.ax25_l3.ax25Connection import AX25Conn
from ax25.ax25_ports import ax25Port as port_mod
from ax25.ax25_ports.ax25Port_Classes import RxBuf
from cfg.default_config import getNew_digi_cfg
from classes.CLbuffers import ByteArrayBuffer, ListBuffer
from portgroup_sim import Clock, Medium, Radio, _make_port, decode
from test_ax25_l2_two_station_sim import SimConn

TICK = 0.01
CALL_A = 'MD1AAA'       # caller
CALL_C = 'MD3CCC'       # target
DIGI = 'MD2DIG'         # PoPT digi call (SSID = TX port with digi_ssid_port, default)


class _Cli:
    def change_cli_state(self, *a, **kw):
        pass

    def cli_conn_cleanup(self):
        pass

    def send_prompt(self):
        pass


class LinkConn(SimConn):
    """ SimConn for PoPT's side of the digi: real address setup and real link mechanics of AX25Conn """
    accept_connection = AX25Conn.accept_connection
    accept_digi_rx = AX25Conn.accept_digi_rx
    accept_digi_connection = AX25Conn.accept_digi_connection
    new_digi_connection = AX25Conn.new_digi_connection
    send_to_link = AX25Conn.send_to_link
    link_disco = AX25Conn.link_disco
    del_link = AX25Conn.del_link
    _link_cleanup = AX25Conn._link_cleanup
    _link_crone = AX25Conn._link_crone
    _process_recv_data = AX25Conn._process_recv_data
    end_connection = AX25Conn.end_connection
    conn_disco = AX25Conn.conn_disco

    def __init__(self, frame_conf: dict, incoming: bool, port, handler, **conn_kw):
        my, to = ((frame_conf['to_call_str'], frame_conf['from_call_str']) if incoming
                  else (frame_conf['from_call_str'], frame_conf['to_call_str']))
        super().__init__(my, to, incoming, **conn_kw)
        self._popt_handler = handler
        self.own_port = port
        self.port_id = port.port_id
        self._init_address(frame_conf, rx=incoming)
        self.tx_buf_rawData = ByteArrayBuffer()
        self.LINK_rx_buff = ByteArrayBuffer()
        self.rx_tx_buf_guiData = ListBuffer()
        self.cli = _Cli()
        self.ch_index = 0
        self.app_bind = None
        self.is_digi = False
        self.is_link_remote = False
        self.cli_remote = False
        self.ft_queue = []
        self.eax_request = False
        self._is_tx_buffer = lambda: bool(self.tx_buf_rawData.buffer_get) or bool(self._tx_buf_l3)
        handler.all_conns.append(self)

    # --- outside layer 2
    def set_station_cfg(self):
        pass

    def _set_user_db_ent(self):
        pass

    def _l3_link_event(self, up: bool):
        self._event('up' if up else 'down')

    def _emit_event(self, *a, **kw):
        pass

    def exec_cli(self, inp=b''):
        return False

    def _get_payload_fm_tx_buffer(self):
        return bytes(self.tx_buf_rawData.buffer_read(self.parm_PacLen))

    def _app_cron(self):
        self._link_crone()
        return True

    def conn_cleanup(self):
        if self.tx_buf_ctl:
            return
        self._link_cleanup()
        self._event('cleanup')
        self.closed = True
        self.own_port.connections.pop(self.uid, None)


class ConnManager:
    """ the part of core/connection_manager.py the digi uses """

    def __init__(self, sim):
        self._sim = sim
        self.link_connections = {}

    def new_outgoing_connection(self, dest_call, own_call, via_calls=None, port_id=-1, axip_add=('', 0),
                                exclusive=False, is_service=False, stat_cfg_fallback='', link_conn=None,
                                channel=1):
        port = self._sim.ports.get(port_id) if port_id != -1 else self._sim.ports.get(self._sim.mh_port)
        if port is None:
            return False, 'Error: Invalid Port'
        frame = AX25Frame(dict(from_call_str=str(own_call), to_call_str=str(dest_call),
                               via_calls=list(via_calls or []), axip_add=tuple(axip_add)))
        frame.ctl_byte.SABMcByte()
        frame.encode_ax25frame()
        conn = LinkConn(frame.get_frame_conf(), incoming=False, port=port, handler=self._sim.handler,
                        **self._sim.conn_kw)
        port.connections[conn.uid] = conn
        self._sim.events.append(('outgoing', port.port_id, conn.uid))
        return conn, 'ok'

    def insert_new_connection_PH(self, new_conn, ind=1, is_service=False):
        self._sim.events.append(('insert', new_conn.uid))

    def accept_new_connection(self, conn):
        self._sim.events.append(('accept', conn.uid))

    def del_link(self, uid):
        self.link_connections.pop(uid, None)

    def end_connection(self, conn):
        pass


class DigiSim:
    """
    A -> C via D. Knobs:
      digi_cfg      overrides of getNew_digi_cfg() for DIGI (managed_digi, max_buff, ...)
      ports         port ids of D (frames from A and C arrive on the first; digi_ssid_port picks the TX port)
      digi_ssid     SSID of the digi call in A's path
      c_present     False: C never answers
      c_refuses     True: C answers SABM with DM
      loss          frame loss on every link (seeded)
      a_connects    False: A does not connect (UI tests); send frames with send_from_a()
      block         port block list of D {base call: 1 ignore | 2 reject}
      a_via         A's path (default [digi_call]), e.g. an alias of D
      threaded      True: every port acts as if its loop ran in a thread of its own (D6): jobs for its links
                    (request_conn_task) wait for its next port task, also those from its own digi
    """

    def __init__(self, digi_cfg=None, ports=(1,), digi_ssid=1, c_present=True, c_refuses=False, loss=0.0,
                 seed=1, baud=1200, paclen=128, maxframe=3, n2=10, a_connects=True, block=None, a_via=None,
                 threaded=False):
        self.clock = Clock()
        self.medium = Medium(self.clock, seed=seed)
        self.conn_kw = dict(paclen=paclen, maxframe=maxframe, n2=n2, baud=baud)
        self.events = []
        self.digi_call = f'{DIGI}-{digi_ssid}' if digi_ssid else DIGI
        cfg = dict(getNew_digi_cfg(), digi_enabled=True, **(digi_cfg or {}))
        self.cfg = {DIGI: cfg}
        self.handler = SimpleNamespace(all_conns=[], get_gui=lambda: None, get_all_connections=lambda: {})
        self.handler.connection_manager = ConnManager(self)
        self.ports = {pid: _make_port(pid, baud) for pid in ports}
        self.mh_port = ports[0]
        self.handler.port_manager = SimpleNamespace(ax25_ports=self.ports, get_port_by_id=self.ports.get,
                                                    rx_echo={})
        self._patches = [mock.patch.object(m, 'time', SimpleNamespace(time=self.clock, monotonic=self.clock))
                         for m in (ax25Connection, ax25_L3_StateTab, ax25RTT, port_mod, ax25Digi)]
        self._patches += [
            mock.patch.object(port_mod.POPT_CFG, 'get_digi_CFG', lambda: dict(self.cfg)),
            mock.patch.object(port_mod.POPT_CFG, 'get_digi_is_enabled', lambda c: str(c).split('-')[0] in self.cfg
                              and self.cfg[str(c).split('-')[0]].get('digi_enabled')),
            mock.patch.object(port_mod.POPT_CFG, 'get_stationCalls_fm_port', lambda pid: []),
            mock.patch.object(port_mod.POPT_CFG, 'get_block_list_by_id', lambda pid: dict(block or {})),
            mock.patch.object(ax25Digi, 'AX25Conn', self._digi_rx_conn),
        ]
        for p in self._patches:
            p.start()
        logging.disable(logging.CRITICAL)
        for pid, port in self.ports.items():
            name = f'D{pid}'
            port._popt_handler = self.handler
            port._reset_ft_wait_timer = lambda frame: None
            port._rx_UI_handler = lambda ax25_frame: None
            port._rx_routing_digi = lambda frame: False
            port.multi_ch_tnc = SimpleNamespace(multi_ch_tx=lambda frame: False, multi_ch_slave_tasks=lambda: None)
            port.pipes = {}
            port._unProto_buf = ListBuffer()
            port.tx_out = lambda fr, ch=0, name=name: self.medium.radios[name].send(bytes(fr.data_bytes))
            self.medium.add(Radio(name, baud=baud), lambda raw, port=port: self._d_rx(port, raw))
            if threaded:
                port._loop_thread = threading.Thread(target=lambda: None, name=f'sim-port-{pid}')  # never started
                port._loop_is_running = True
                port._conn_tasks = deque()
                port._conn_task_keys = set()
                port._conn_task_lock = threading.Lock()
        self.medium.add(Radio('A', baud=baud), self._a_rx)
        self.medium.add(Radio('C', baud=baud), self._c_rx)
        first = f'D{ports[0]}'
        for st in ('A', 'C'):
            if st == 'C' and not c_present:
                continue
            for pid in ports:
                # every station hears every port of D (one channel); A and C do not hear each other
                self.medium.link(st, f'D{pid}', p=1.0 - loss)
        self._first = first
        self.c_present = c_present
        self.c_refuses = c_refuses
        self.a = None
        if a_connects:
            self.a = SimConn(CALL_A, CALL_C, incoming=False, **self.conn_kw)
            self.a.via_calls = list(a_via or [self.digi_call])
        self.c = None
        self.rx_frames = []         # (port_id, frame) everything D received
        self.a_rx_frames = []       # everything A heard
        self.c_rx_frames = []       # everything C heard

    def _digi_rx_conn(self, ax25_frame, port, rx=True, stat_cfg_fallback='', digi_rx=False):
        """ ax25Digi's AX25Conn(...): the incoming side of the digi """
        conn = LinkConn(ax25_frame.get_frame_conf(), incoming=True, port=port, handler=self.handler,
                        **self.conn_kw)
        # as AX25Conn.__init__(rx=True): timers, state S1, the first frame goes through the state table;
        # digi_rx: S1 takes no channel and does not accept (ax25Digi accepts when the links are joined)
        conn._digi_rx = bool(digi_rx)
        conn.set_T1()
        conn.set_T3()
        conn.handle_rx(ax25_frame)
        return conn

    def close(self):
        for p in self._patches:
            p.stop()
        logging.disable(logging.NOTSET)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False

    # --- stations
    def _d_rx(self, port, raw):
        frame = decode(raw)
        self.rx_frames.append((port.port_id, frame))
        port._set_rx_TXD()          # real: TX and digi TX wait after every received frame
        if port.port_id != self.mh_port:
            return                  # one channel: all ports hear it, the first one handles it
        port.rx_handler(frame)

    def _a_rx(self, raw):
        frame = decode(raw)
        self.a_rx_frames.append(frame)
        if self.a is None or frame.to_call.call_str != CALL_A or not frame.is_digipeated or self.a.closed:
            return
        self.a.handle_rx(frame)

    def _c_rx(self, raw):
        frame = decode(raw)
        self.c_rx_frames.append(frame)
        if frame.to_call.call_str != CALL_C or not frame.is_digipeated:
            return
        if self.c is not None and self.c.closed and frame.ctl_byte.flag == 'DISC':
            # disconnected: a DISC (e.g. a repeat after our UA was lost) gets DM, as on air (AX.25 2.2 6.3.4)
            self._c_dm(frame)
            return
        if self.c is None:
            if frame.ctl_byte.flag not in ('SABM', 'SABME'):
                return
            if self.c_refuses:
                dm = AX25Frame(dict(from_call_str=CALL_C, to_call_str=frame.from_call.call_str,
                                    via_calls=[ca.call_str for ca in reversed(frame.via_calls)]))
                dm.ctl_byte.DMcByte()
                dm.ctl_byte.pf = True
                dm.encode_ax25frame()
                self.medium.radios['C'].send(bytes(dm.data_bytes))
                return
            self.c = SimConn(CALL_C, frame.from_call.call_str, incoming=True, **self.conn_kw)
            self.c.via_calls = [ca.call_str for ca in reversed(frame.via_calls)]
            self.c.set_T1()
            self.c.set_T3()
        if not self.c.closed:
            self.c.handle_rx(frame)

    def _c_dm(self, frame):
        dm = AX25Frame(dict(from_call_str=CALL_C, to_call_str=frame.from_call.call_str,
                            via_calls=[ca.call_str for ca in reversed(frame.via_calls)]))
        dm.ctl_byte.DMcByte()
        dm.ctl_byte.pf = True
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
            # one round of the real port loop (_port_loop): port task, then the TX handler after TXD
            port._task_Port()
            if self.clock.now > port._TXD:
                port._tx_handler()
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
    def send_from_a(self, flag='UI', vias=None, payload=b'hello'):
        frame = AX25Frame(dict(from_call_str=CALL_A, to_call_str=CALL_C,
                               via_calls=list(vias if vias is not None else [self.digi_call])))
        getattr(frame.ctl_byte, f'{flag}cByte')()
        frame.payload = payload
        frame.encode_ax25frame()
        self.medium.radios['A'].send(bytes(frame.data_bytes))

    def a_up(self):
        return self.a is not None and not self.a.closed and self.a.l3_state_id >= 5

    def c_up(self):
        return self.c is not None and not self.c.closed and self.c.l3_state_id >= 5

    def digi_entries(self):
        return sum(len(p._digi_connections) for p in self.ports.values())

    def d_conns(self):
        return [c for p in self.ports.values() for c in p.connections.values()]

    def mon(self, sender):
        out = []
        for _s, f in self.medium.frames(sender):
            vias = ','.join(ca.call_str + ('*' if ca.c_bit else '') for ca in f.via_calls)
            out.append(f'{f.from_call.call_str}>{f.to_call.call_str},{vias} {f.ctl_byte.flag}')
        return out
