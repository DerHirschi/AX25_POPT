"""
User bug R82 (KOORDINATION>CORE-250): in the QSO window '*** Disconnected fm <node>' stood before the rest the node
had sent just before its DISC (echo, '73 de ...').

Cause: the received text goes the QSO stream's way (conn.rx_tx_buf_guiData -> core tasker pump_qso -> ring ->
qso_new -> the window reads the ring in a later round, over the net a query later still), while
connection_manager.end_connection sent the end line as the bus event 'sysmsg', which the window writes at once
(gui/guiMain/ui_events_tk._ev_sysmsg -> sysMsg_to_qso). The event overtook the stream; local and remote GUI alike.
The other end lines (Busy, Failure, Link Setup, NET/ROM) go through the connection's buffer, in order already.

Fix: with the stream on, the end line goes into the stream behind the connection's own lines
(Streams.end_line: its buffer first, under the pump lock); the event only while the stream is off.

Tests: a real AX25Conn of PoPT (tests/node_e2e_sim: real port, state machine, cleanup, connection manager) on an
AXIP-like port (TXD 0, T2 = AXIP_T2_AUTO_MAX) gets its peer's last I frame and DISC in one receive pass (one UDP
read loop). The port takes the I frame into the QSO buffer first, the DISC then; the cleanup waits for the core
tasker to drain the buffer and ends the link one T2 later (RR + UA), while the window model (writes 'sysmsg' at
once, reads the stream 0.4 s after qso_new) has not read the text yet. Without the fix test_text_then_end_line
shows the end line before the text (as the user's screenshot).
Calls MD<n>xxx.
"""
import threading
import unittest
from types import SimpleNamespace

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_l3.ax25Connection import AXIP_T2_AUTO_MAX
from classes.CLbuffers import ListBuffer
from core.ui_port.streams import Streams

from node_e2e_sim import NodeSim

END = '*** Disconnected fm '
AXIP_BAUD = 115200          # AXIP: no air time worth speaking of
READ_LAG_TICKS = 40         # the window reads the stream every 0.25 s and gets the answer a round later (ui_streams_tk
#                             _start/_flight): about 0.4 s after qso_new locally, over the net later still


class _Window:
    """ what the QSO window of the channel shows, in order: a 'sysmsg' event at once (ui_events_tk), the stream
    when it reads the ring after a qso_new """

    def __init__(self, streams):
        self.streams = streams
        self.lines = []             # ('SYS'|'RX'|'TX', text, uid)
        self.seq = {}
        self.events = []

    def publish(self, kind, **f):
        self.events.append((kind, f))
        if kind == 'sysmsg' and f.get('target') == 'qso':
            self.lines.append(('SYS', f.get('text', ''), f.get('uid', '')))

    def read(self):
        for ch_id, ring in self.streams.qso_channels().items():
            got = ring.read(self.seq.get(ch_id, 0))
            self.seq[ch_id] = got['seq']
            for e in got['entries']:
                text = bytes.fromhex(e['raw']).decode('ascii', 'replace') if 'raw' in e else e.get('text', '')
                self.lines.append((e['dir'], text, e.get('uid', '')))

    def text(self):
        return ''.join(t for _d, t, _u in self.lines)


class _StreamSim(NodeSim):
    """ NodeSim with the core's QSO stream instead of the bare buffer drain: core tasker every 50 ticks
    (pump_qso + announce), the window reads READ_LAG_TICKS later """

    def __init__(self, **kw):
        super().__init__(**kw)
        self.streams = Streams()
        self.streams.qso_on = True              # a window reads the stream (every window since S2)
        self.window = _Window(self.streams)
        self.handler.ui_streams = self.streams
        self.handler.ui_events = self.window
        self._read_at = None
        for pid, port in self.ports.items():
            # AXIP: no TX delay; T2 at most AXIP_T2_AUTO_MAX (0.2 s, ax25Connection.calc_irtt): the RR + UA to the
            # last I frame and the DISC wait for it, then the link ends - before the window read the text (0.4 s).
            # The connection reads its own copy of the port config (POPT_CFG), the port its _port_cfg
            axip = dict(parm_TXD=0, parm_T2_auto=False, parm_T2=int(AXIP_T2_AUTO_MAX * 1000))
            self.cfg['port_cfgs'][pid].update(axip)
            port._port_cfg.update(axip)
        self.held = None                        # a list: A's frames are held back, then come in one receive pass

    def release(self):
        """ AXIP: the held frames reach the port in one receive pass (one UDP read loop), in their order """
        held, self.held = self.held or [], None
        port = self.ports[self.mh_port]
        for raw in held:
            self._d_rx(port, raw)
        return len(held)

    def step(self):
        self.medium.step()
        for frame in self._frames(self.a):
            if self.held is not None:
                self.held.append(bytes(frame.data_bytes))
            else:
                self.medium.radios['A'].send(bytes(frame.data_bytes))
        for port in self.ports.values():
            port._task_Port()
            if self.clock.now > port._TXD:
                port._tx_handler()
        self._ticks += 1
        if not self._ticks % 50:
            self.streams.pump_qso(self.handler)
            self.streams.announce(self.window)
            self._read_at = self._ticks + READ_LAG_TICKS
        if self._read_at is not None and self._ticks >= self._read_at:
            self.window.read()
            self._read_at = None
        self.clock.now += 0.01


class TestDiscOrder(unittest.TestCase):
    def test_text_then_end_line(self):
        with _StreamSim(mode='node', baud=AXIP_BAUD) as sim:
            self.assertTrue(sim.run_until(sim.a_up, max_s=60))
            sim.run_for(5)
            sim.held = []
            sim.a.tx_raw += b'73 de MD1AAA\r'               # the peer's last text ...
            self.assertTrue(sim.run_until(lambda: not sim.a.tx_raw, max_s=10))
            sim.a.conn_disco()
            sim.a.conn_disco()                              # ... and its DISC (the 2nd conn_disco sends it now)
            sim.run_for(0.2)
            self.assertGreaterEqual(sim.release(), 2)       # I frame(s) and DISC in one receive pass (AXIP)
            self.assertTrue(sim.run_until(lambda: not sim.d_conns(), max_s=120))
            sim.run_for(2)                                  # the window's last read
            text = sim.window.text()
            self.assertIn('73 de MD1AAA', text)
            self.assertIn(END, text)
            self.assertLess(text.index('73 de MD1AAA'), text.index(END), sim.window.lines)
            self.assertEqual(text.count(END), 1)            # once: not as event and stream
            self.assertFalse([k for k, f in sim.window.events if k == 'sysmsg' and f.get('target') == 'qso'])
            end = [line for line in sim.window.lines if line[1].startswith(END)][0]
            self.assertTrue(end[2])                         # P151: the end line carries the connection's uid


class _Conn:
    def __init__(self, ch, uid, items=()):
        self.ch_index = ch
        self.uid = uid
        self.rx_tx_buf_guiData = ListBuffer()
        for item in items:
            self.rx_tx_buf_guiData.buffer_write(item)


class TestEndLine(unittest.TestCase):
    def test_leftover_buffer_first(self):
        """ a forced cleanup (cleanup_force) ends a connection with lines still in its buffer: they come first,
        on the channel they were written on (P151) """
        st = Streams()
        st.qso_on = True
        conn = _Conn(3, 'MD2AAA:MD1XYZ', [('RX', b'last\r', 3), ('SYS', '*** note', 0)])
        self.assertTrue(st.end_line(conn, 3, END + 'MD2AAA', 'MD2AAA:MD1XYZ', 7))
        got = st.qso_ring(3).read(0)['entries']
        self.assertEqual([e['dir'] for e in got], ['RX', 'SYS', 'SYS'])
        self.assertEqual(got[-1]['text'], END + 'MD2AAA')
        self.assertEqual((got[-1]['uid'], got[-1]['gen']), ('MD2AAA:MD1XYZ', 7))
        self.assertTrue(conn.rx_tx_buf_guiData.is_empty)

    def test_stream_off_keeps_the_event(self):
        st = Streams()
        self.assertFalse(st.end_line(_Conn(3, 'U'), 3, END + 'X', 'U', 0))
        self.assertEqual(st.qso_channels(), {})

    def test_manager_event_while_stream_off(self):
        """ no window on the stream (headless, before the first read): the 'sysmsg' event as before """
        from unittest import mock
        from core.connection_manager import ConnectionManager
        events = []
        handler = SimpleNamespace(ui_streams=Streams(),
                                  ui_events=SimpleNamespace(publish=lambda k, **f: events.append((k, f))))
        cm = ConnectionManager.__new__(ConnectionManager)
        cm._popt_handler = handler
        cm._ch_pending = {}
        cm._ch_lock = threading.RLock()
        cm._gui = lambda: None
        cm.update_conn_history = lambda *a, **k: None
        cm.get_all_connections = lambda: {}
        conn = SimpleNamespace(to_call_str='MD2AAA', my_call_str='MD1XYZ', ch_index=3, uid='MD2AAA:MD1XYZ',
                               port_id=0, rx_tx_buf_guiData=ListBuffer())
        with mock.patch('core.connection_manager.forget_path'), mock.patch('core.connection_manager.LOG_BOOK'):
            cm.end_connection(conn)
        sys_ev = [f for k, f in events if k == 'sysmsg']
        self.assertEqual([f['text'] for f in sys_ev], [END + 'MD2AAA'])
        self.assertEqual(sys_ev[0]['uid'], 'MD2AAA:MD1XYZ')

    def test_pump_and_end_line_from_two_threads(self):
        """ the core tasker reads a buffer while the port thread ends the connection: the end line is last """
        for _ in range(200):
            st = Streams()
            st.qso_on = True
            conn = _Conn(2, 'U', [('RX', b'x%d' % i, 2) for i in range(50)])
            core = SimpleNamespace(get_all_connections=lambda c=conn: {2: c})
            t = threading.Thread(target=st.pump_qso, args=(core,))
            t.start()
            st.end_line(conn, 2, END + 'X', 'U', 0)
            t.join()
            got = st.qso_ring(2).read(0)['entries']
            self.assertEqual(len(got), 51)
            self.assertEqual(got[-1].get('text'), END + 'X')


if __name__ == '__main__':
    unittest.main()
