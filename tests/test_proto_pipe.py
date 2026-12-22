"""Protocol tests: pipe tool (PRIO 60), seen from the spec (doc/protokolle/pipe.md, CORE>TESTWACHE-2 points 1-5).

1 UI frames on air: own>dest,via, PID and cmd/pf from the config, info <= PacLen, <= MaxFrame frames per
  MaxPacDelay, all 256 byte values transparent (no escaping).
2 UI receive: only the reverse path, fully digipeated; other frames never reach the backend.
3 connected pipe in the two-station simulation: transparent both ways, PacLen/MaxFrame of the pipe visible in the
  I-frames, back pressure -> RNR -> RR without loss or duplicates (random backend speed, fixed seed).
4 backends: tcp-client reconnects after a loss (UI) or ends (connected, no reconnect).
5 end: pipe removed -> link stays; backend error -> DISC; on_end exactly once.
Not repeated here (DEV-Core/DEV-AX25 have them): c_text, server keeps listening, file backend (test_pipe_s6_*,
test_ax25_pipe_endpoint). Calls invented (MD<n>xxx), TCP only on 127.0.0.1 with ports from the OS.
Skipped where the pipe endpoints are not in the tree.
"""
import select
import socket
import time
import unittest
from types import SimpleNamespace

import cli  # noqa: F401  (import order)
from tests.proto_helpers import rng

try:
    from ax25.ax25_util.pipe_endpoint import ConnPipeEndpoint, UiPipeEndpoint
    from core.pipe.buffers import ByteQueue
    from core.pipe.backends.tcp_client import TcpClientBackend
except ImportError:                 # not merged yet
    ConnPipeEndpoint = None

need_pipe = unittest.skipIf(ConnPipeEndpoint is None, 'pipe endpoints not in this tree')


def _call(c, last=False, h=False):
    base, _, ssid = c.partition('-')
    return (bytes(x << 1 for x in base.ljust(6).encode())
            + bytes([0x60 | (int(ssid or 0) << 1) | (0x80 if h else 0) | (1 if last else 0)]))


def _rx_frame(src, dst, vias=(), hs=(), ctl=0x03, pid=0xF0, payload=b'hi'):
    from ax25.ax25_l2.ax25dec_enc import AX25Frame
    raw = _call(dst, last=not vias, h=True) + _call(src, last=not vias)
    for i, (v, h) in enumerate(zip(vias, hs)):
        raw += _call(v, last=i == len(vias) - 1, h=h)
    raw += bytes([ctl]) + (bytes([pid]) if ctl & 0xEF == 0x03 else b'') + payload
    f = AX25Frame()
    f.decode_ax25frame(raw)
    return f


class _Chan:
    """ the two queues of a pipe channel (core.pipe.buffers.ByteQueue) """
    def __init__(self, limit=4096):
        self.to_ax25 = ByteQueue(1 << 20)
        self.to_backend = ByteQueue(limit)


class _UiPort:
    """ AX25Port.send_UI_frame for real (frame built and encoded), the UI buffer collected """
    def __init__(self):
        self.port_typ = 'KISSTCP'
        self.port_id = 1
        self._mh = SimpleNamespace(get_AXIP_fm_DB_MH=lambda call_str: ('', 0))
        self.frames = []
        self._unProto_buf = SimpleNamespace(buffer_write=self.frames.append)

    def send_UI_frame(self, **kw):
        from ax25.ax25_ports.ax25Port import AX25Port
        return AX25Port.send_UI_frame(self, **kw)

    def decoded(self):
        from ax25.ax25_l2.ax25dec_enc import AX25Frame
        out = []
        for f in self.frames:
            g = AX25Frame()
            g.decode_ax25frame(bytes(f.data_bytes))
            out.append(g)
        return out


@need_pipe
class TestUiTx(unittest.TestCase):

    def _ep(self, ch, **kw):
        args = dict(own_call='MD1ABC', dest='MD2XYZ', via=['MD3DIG', 'MD4DIG'], pid=0xF0, cmd_pf=(False, False),
                    paclen=100, maxframe=2, max_pac_delay_s=10)
        args.update(kw)
        return UiPipeEndpoint(ch, ch.to_backend.put, **args)

    def test_all_byte_values_paclen_and_address(self):
        ch = _Chan()
        port = _UiPort()
        ep = self._ep(ch, maxframe=100, max_pac_delay_s=0)
        data = bytes(range(256)) * 3
        ch.to_ax25.put(data)
        ep.tick(port, now=1000.0)
        frames = port.decoded()
        self.assertEqual(b''.join(f.payload for f in frames), data)
        self.assertTrue(all(len(f.payload) <= 100 for f in frames))
        for f in frames:
            conf = f.get_frame_conf()
            self.assertEqual(f.ctl_byte.flag, 'UI')
            self.assertEqual((f.from_call.call_str, f.to_call.call_str), ('MD1ABC', 'MD2XYZ'))
            self.assertEqual([v.call_str for v in f.via_calls], ['MD3DIG', 'MD4DIG'], conf)

    def test_pid_and_cmd_pf_from_config(self):
        for pid in (0xF0, 0xCF, 0xCC, 0x08, 0x01, 0xFF):
            for cmd_pf in ((False, False), (True, True), (True, False), (False, True)):
                ch = _Chan()
                port = _UiPort()
                ep = self._ep(ch, pid=pid, cmd_pf=cmd_pf)
                ch.to_ax25.put(b'x')
                ep.tick(port, now=1000.0)
                f = port.decoded()[0]
                self.assertEqual((f.pid_byte.hex, f.ctl_byte.cmd, f.ctl_byte.pf), (pid, cmd_pf[0], cmd_pf[1]),
                                 (hex(pid), cmd_pf))

    def test_maxframe_per_max_pac_delay(self):
        ch = _Chan()
        port = _UiPort()
        ep = self._ep(ch, paclen=10, maxframe=3, max_pac_delay_s=30)
        ch.to_ax25.put(b'z' * 200)
        counts = []
        for t in (0, 1, 29.9, 30, 31, 60, 61):
            before = len(port.frames)
            ep.tick(port, now=1000.0 + t)
            counts.append(len(port.frames) - before)
        self.assertEqual(counts, [3, 0, 0, 3, 0, 3, 0])

    def test_refused_send_keeps_the_data(self):
        ch = _Chan()
        ep = self._ep(ch, maxframe=5, max_pac_delay_s=0)
        ch.to_ax25.put(b'keep me')
        fail = SimpleNamespace(port_id=1, send_UI_frame=lambda **kw: False)
        ep.tick(fail, now=1000.0)
        port = _UiPort()
        ep.tick(port, now=1001.0)
        self.assertEqual(b''.join(f.payload for f in port.decoded()), b'keep me')


@need_pipe
class TestUiRx(unittest.TestCase):

    def setUp(self):
        self.ch = _Chan()
        self.ep = UiPipeEndpoint(self.ch, self.ch.to_backend.put, 'MD1ABC', 'MD2XYZ', via=['MD3DIG', 'MD4DIG'])

    def test_only_reverse_path_fully_digipeated(self):
        cases = {
            'reverse, all repeated': (('MD2XYZ', 'MD1ABC', ['MD4DIG', 'MD3DIG'], [True, True]), True),
            'reverse, one digi left': (('MD2XYZ', 'MD1ABC', ['MD4DIG', 'MD3DIG'], [True, False]), False),
            'own direction': (('MD1ABC', 'MD2XYZ', ['MD3DIG', 'MD4DIG'], [True, True]), False),
            'digis not reversed': (('MD2XYZ', 'MD1ABC', ['MD3DIG', 'MD4DIG'], [True, True]), False),
            'other station': (('MD5OTH', 'MD1ABC', ['MD4DIG', 'MD3DIG'], [True, True]), False),
            'other SSID': (('MD2XYZ-1', 'MD1ABC', ['MD4DIG', 'MD3DIG'], [True, True]), False),
            'direct (no digis)': (('MD2XYZ', 'MD1ABC', [], []), False),
        }
        for name, (args, want) in cases.items():
            self.assertEqual(want, self.ep.matches(_rx_frame(*args)), name)

    def test_port_gives_only_ui_frames_to_the_endpoint(self):
        """ AX25Port.rx_handler: an I-frame on the pipe's address must not reach the UI endpoint """
        from unittest import mock
        from ax25.ax25_ports.ax25Port import AX25Port
        port = mock.MagicMock()
        for name in dir(AX25Port):
            if name.startswith('_rx_') and name != '_rx_ui_endpoints':
                setattr(port, name, mock.Mock(return_value=False))
        port._ui_endpoints = (self.ep,)
        port._rx_ui_endpoints = lambda f: AX25Port._rx_ui_endpoints(port, f)
        port.pipes = {}
        args = ('MD2XYZ', 'MD1ABC', ['MD4DIG', 'MD3DIG'], [True, True])
        AX25Port.rx_handler(port, _rx_frame(*args, ctl=0x00, payload=b'I-frame'))
        AX25Port.rx_handler(port, _rx_frame(*args, payload=b'UI-frame'))
        self.assertEqual(self.ch.to_backend.get(), b'UI-frame')

    def test_backend_full_keeps_whole_frames_oldest_dropped(self):
        ch = _Chan(limit=4096)                      # the smallest queue (LIMIT_MIN)
        ep = UiPipeEndpoint(ch, ch.to_backend.put, 'MD1ABC', 'MD2XYZ', rx_max=3)
        big = b'B' * 3000
        for i in range(6):
            ep.rx(big[:-1] + bytes([0x30 + i]))     # 3000 bytes each: one fits the backend queue
        self.assertEqual(ch.to_backend.get(), big[:-1] + b'0')
        ep.tick(SimpleNamespace(send_UI_frame=lambda **kw: True), now=0)
        got = [ch.to_backend.get()]
        for _ in range(4):
            ep.tick(SimpleNamespace(send_UI_frame=lambda **kw: True), now=0)
            got.append(ch.to_backend.get())
        self.assertEqual([g[-1:] for g in got if g], [b'3', b'4', b'5'])
        self.assertTrue(all(len(g) == 3000 for g in got if g))     # whole frames, never cut
        self.assertEqual(ep.status()['dropped'], 2)


@need_pipe
class TestConnInSim(unittest.TestCase):

    def _sim(self, limit=4096, paclen=0, maxframe=0):
        from tests.test_ax25_l2_two_station_sim import Sim
        from tests.test_ax25_pipe_endpoint import _bind_sim_conn
        self.iframes = []

        def tap(src, conf, n):
            if conf.get('ctl_flag') == 'I' or str(conf.get('ctl_mon_str', '')).startswith('I'):
                self.iframes.append((src, len(conf.get('payload', b'') or b''), conf.get('ctl_mon_str', '')))
            return False
        sim = Sim(drop=tap, baud=9600)
        sim.__enter__()
        self.addCleanup(sim.__exit__, None, None, None)
        self.assertTrue(sim.run_until(lambda: sim.b is not None and sim.a.l3_state_id == 5
                                      and sim.b.l3_state_id == 5))
        _bind_sim_conn(sim.a)
        ch = _Chan(limit)
        self.ends = []
        ep = ConnPipeEndpoint(ch, ch.to_backend.put, self.ends.append, paclen=paclen, maxframe=maxframe)
        self.assertTrue(ep.attach(sim.a))
        return sim, ch, ep

    def test_all_bytes_both_ways_paclen_maxframe(self):
        sim, ch, ep = self._sim(paclen=64, maxframe=2)
        up = bytes(range(256)) * 8
        down = bytes(reversed(range(256))) * 8
        ch.to_ax25.put(up)
        sim.b.tx_raw += down
        got = bytearray()
        ok = sim.run_until(lambda: (got.extend(ch.to_backend.get()) or True)
                           and len(sim.b.rx_data) >= len(up) and len(got) >= len(down), max_ticks=40000)
        self.assertTrue(ok, (len(sim.b.rx_data), len(got)))
        self.assertEqual(bytes(sim.b.rx_data), up)
        self.assertEqual(bytes(got), down)
        a_frames = [x for x in self.iframes if x[0] == 'A']
        self.assertTrue(a_frames)
        self.assertTrue(all(n <= 64 for _s, n, _m in a_frames), max(n for _s, n, _m in a_frames))
        # MaxFrame 2: never more than 2 I-frames of A in a row without a frame of B in between
        run = most = 0
        for _t, src, mon, _d in sim.chan.log:
            if src == 'A' and str(mon).startswith('I'):
                run += 1
                most = max(most, run)
            elif src == 'B':
                run = 0
        self.assertLessEqual(most, 2)
        self.assertEqual(self.ends, [])

    def test_back_pressure_random_backend_no_loss_no_duplicate(self):
        r = rng('pipe-backpressure')
        sim, ch, ep = self._sim(limit=1024)
        sent = bytes(r.randrange(256) for _ in range(9000))
        sim.b.tx_raw += sent
        got = bytearray()
        while len(got) < len(sent) and sim.tick < 60000:
            if r.random() < 0.05:
                got += ch.to_backend.get(r.randint(0, 600))
            sim.step()
        got += ch.to_backend.get()
        self.assertEqual(len(got), len(sent))
        self.assertEqual(bytes(got), sent)
        mon_a = sim.chan.mon('A')
        self.assertTrue(any(m.startswith('RNR') for m in mon_a))
        last_rnr = max(i for i, m in enumerate(mon_a) if m.startswith('RNR'))
        self.assertTrue(any(m.startswith('RR') for m in mon_a[last_rnr:]), mon_a[last_rnr:last_rnr + 5])
        self.assertFalse(ep.status()['rnr'])
        self.assertEqual((ch.to_backend.dropped, ep.status()['rx_dropped']), (0, 0))

    def test_detach_link_stays_and_on_end_once(self):
        sim, ch, ep = self._sim()
        sim.a.tx_raw.clear()
        ep.detach(sim.a, 'removed')
        ep.detach(sim.a, 'removed again')
        sim.run_until(lambda: False, max_ticks=sim.tick + 300)
        self.assertEqual(sim.a.l3_state_id, 5)
        self.assertIsNone(sim.a.app_bind)
        self.assertEqual(len(self.ends), 1, self.ends)
        self.assertTrue(self.ends[0].startswith('detached'))

    @unittest.expectedFailure   # TESTWACHE 22.12.: close() after detach() still sends DISC (owner DEV-AX25)
    def test_close_after_detach_keeps_the_link(self):
        """ The pipe was removed (detach: 'the link stays'), then a close() comes late - e.g. PipeManager.task()
            sees the backend in 'error' before it handled the 'detached' on_end, or close_port()/close_all() in the
            same window. The endpoint no longer owns the link: close() must not disconnect it. """
        sim, ch, ep = self._sim()
        ep.detach(sim.a, 'removed')
        ep.close('backend error')
        sim.run_until(lambda: False, max_ticks=sim.tick + 300)
        self.assertEqual(sim.a.l3_state_id, 5)
        self.assertNotIn('DISC+', sim.chan.mon('A'))

    def test_close_disc_and_on_end_once_after_peer_disc(self):
        sim, ch, ep = self._sim()
        ep.close('backend error')
        sim.run_until(lambda: sim.a.l3_state_id in (0, 1) or sim.a.closed, max_ticks=sim.tick + 3000)
        self.assertIn('DISC+', sim.chan.mon('A'))
        ep.on_event(sim.a, 'disconnected', {'reason': 'peer'})
        self.assertEqual(self.ends, ['closed: backend error'])


class _Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def _drive(be, clock, until, secs=5.0, sink=None):
    """ the PipeLoop part for one backend: tick, writable, readable; what read() gives goes to sink """
    sink = bytearray() if sink is None else sink
    end = time.monotonic() + secs
    while time.monotonic() < end:
        be.tick(clock())
        w = be.write_fileno()
        r = be.fileno()
        rl = [r] if r is not None else []
        wl = [w] if w is not None and be.wants_write else []
        if rl or wl:
            rr, ww, _x = select.select(rl, wl, [], 0.02)
            if ww:
                be.on_writable()
            if rr:
                sink += be.read(4096)
        else:
            time.sleep(0.01)
        if be.pending():
            sink += be.read(4096)
        if until():
            return True
    return until()


@need_pipe
class TestTcpClientBackend(unittest.TestCase):

    def _server(self):
        s = socket.socket()
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(('127.0.0.1', 0))
        s.listen(2)
        s.settimeout(3)
        self.addCleanup(s.close)
        return s, s.getsockname()[1]

    def test_ui_reconnects_after_loss(self):
        srv, port = self._server()
        clock = _Clock()
        be = TcpClientBackend('127.0.0.1', port, c_text=b'hello\r', reconnect=True, clock=clock)
        self.addCleanup(be.close)
        got = bytearray()
        be.open()
        self.assertTrue(_drive(be, clock, lambda: be.state == 'up', sink=got))
        c1, _ = srv.accept()
        c1.close()
        self.assertTrue(_drive(be, clock, lambda: be.state == 'waiting', sink=got), be.state)
        clock.t += 61                                   # past any backoff step
        self.assertTrue(_drive(be, clock, lambda: be.state == 'up' and be.connects == 2, sink=got),
                        (be.state, be.connects))
        c2, _ = srv.accept()
        self.addCleanup(c2.close)
        c2.sendall(bytes(range(256)))
        _drive(be, clock, lambda: len(got) >= 256 + 12, sink=got)
        self.assertEqual(bytes(got), b'hello\r' * 2 + bytes(range(256)))

    def test_connected_no_reconnect_ends_in_error(self):
        srv, port = self._server()
        clock = _Clock()
        be = TcpClientBackend('127.0.0.1', port, reconnect=False, clock=clock)
        self.addCleanup(be.close)
        be.open()
        self.assertTrue(_drive(be, clock, lambda: be.state == 'up'))
        c1, _ = srv.accept()
        c1.close()
        self.assertTrue(_drive(be, clock, lambda: be.state == 'error'), be.state)
        clock.t += 120
        _drive(be, clock, lambda: False, secs=0.3)
        self.assertEqual((be.state, be.connects), ('error', 1))

    def test_refused_target_waits_with_backoff(self):
        s = socket.socket()
        s.bind(('127.0.0.1', 0))
        port = s.getsockname()[1]
        s.close()                                       # nobody listens there
        clock = _Clock()
        be = TcpClientBackend('127.0.0.1', port, reconnect=True, clock=clock)
        self.addCleanup(be.close)
        be.open()
        self.assertTrue(_drive(be, clock, lambda: be.state == 'waiting'), be.state)
        self.assertEqual(be.connects, 0)


@need_pipe
class TestSpecLimits(unittest.TestCase):
    """ doc/protokolle/pipe.md 3.4/3.5: numbers of the spec """

    def test_backoff_steps(self):
        from core.pipe.backends.base import Backoff
        b = Backoff()
        self.assertEqual([b.fail(0) for _ in range(8)], [2, 4, 8, 16, 30, 60, 60, 60])
        b.reset()
        self.assertEqual(b.fail(0), 2)

    def test_queue_hysteresis_full_and_below_half(self):
        q = ByteQueue(4096)
        q.put(b'x' * 4095)
        self.assertFalse(q.high())
        q.put(b'x')
        self.assertTrue(q.high())
        q.get(2047)
        self.assertFalse(q.low())                   # 2049 left: not below half
        q.get(2)
        self.assertTrue(q.low())

    def test_buffer_defaults(self):
        from ax25.ax25_util import pipe_endpoint as pe
        self.assertEqual((pe.RX_PENDING_MAX, pe.UI_RX_MAX), (64 * 1024, 64))

    def test_connect_timeout_20s_then_backoff(self):
        clock = _Clock()
        be = TcpClientBackend('127.0.0.1', 9, reconnect=True, clock=clock)
        self.addCleanup(be.close)
        be._sock, be._connecting, be._connect_started = socket.socket(), True, clock.t
        be._set_state('starting')
        clock.t += 19.9
        be.tick(clock.t)
        self.assertEqual(be.state, 'starting')
        clock.t += 0.2
        be.tick(clock.t)
        self.assertEqual(be.state, 'waiting')
        self.assertIsNone(be._sock)


if __name__ == '__main__':
    unittest.main()
