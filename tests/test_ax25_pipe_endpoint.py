"""
Pipe tool S3 (P3a): AX.25 end of the pipe (ax25/ax25_util/pipe_endpoint.py), interface agreed with DEV-Core
(AX25>CORE-13, CORE>AX25-16). The connection side runs in the two-station simulation with DEV-Core's real ByteQueue:
back-pressure gives RNR and later RR without losing a byte, data from to_ax25 goes out under the link's flow
control, close() ends the link once. The UI side runs against a port stand-in and the real AX25Port methods.
Calls are free inventions (MD<n>xxx).
"""
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: import order (circular imports in PoPT)
from ax25.ax25_l2.ax25dec_enc import AX25Frame, via_calls_fm_str
from ax25.ax25_l3.ax25Connection import AX25Conn
from ax25.ax25_ports.ax25Port import AX25Port
from ax25.ax25_util.pipe_endpoint import ConnPipeEndpoint, UiPipeEndpoint
from core.pipe.buffers import ByteQueue
from tests.test_ax25_l2_two_station_sim import Sim


def _data(n, seed=3):
    return bytes((i * 13 + seed) % 251 for i in range(n))


def _channel(limit=4096):
    return SimpleNamespace(to_backend=ByteQueue(limit), to_ax25=ByteQueue(64 * 1024))


class _Ends(list):
    def __call__(self, reason):
        self.append(reason)


def _bind_sim_conn(conn):
    """ SimConn keeps its send data in tx_raw: the endpoint's send_data and the buffer length go there; the
        receive path is the real one down to the app binding """
    conn._process_recv_data = lambda data: AX25Conn._process_recv_data(conn, data)
    conn.send_data = lambda data, **kw: conn.tx_raw.extend(data) or True
    conn.tx_buf_rawData = _TxLen(conn)
    for name, value in (('pipe', None), ('ft_obj', None), ('ft_queue', []), ('l3_link', None)):
        if not hasattr(conn, name):
            setattr(conn, name, value)
    if not hasattr(conn, '_dx_undo'):
        conn._dx_undo = lambda: None


class _TxLen:
    def __init__(self, conn):
        self._conn = conn

    @property
    def length(self):
        return len(self._conn.tx_raw)


class TestConnPipe(unittest.TestCase):
    def _sim(self, limit=4096, paclen=0, maxframe=0):
        sim = Sim(baud=9600)
        sim.__enter__()
        self.addCleanup(sim.__exit__, None, None, None)
        self.assertTrue(sim.run_until(lambda: sim.b is not None and sim.a.l3_state_id == 5
                                      and sim.b.l3_state_id == 5))
        _bind_sim_conn(sim.a)
        ch = _channel(limit)
        ends = _Ends()
        ep = ConnPipeEndpoint(ch, ch.to_backend.put, ends, paclen=paclen, maxframe=maxframe)
        self.assertTrue(ep.attach(sim.a))
        self.assertIs(sim.a.app_bind, ep)
        return sim, ch, ep, ends

    def test_back_pressure_rnr_and_no_byte_lost(self):
        """ the backend takes 100 bytes a second, the peer sends 12 kB into a 4 KiB queue (200 B/s until R49: the
            longer T2 of R50 brings the link below that, the queue never filled) """
        sim, ch, ep, ends = self._sim()
        sent = _data(12000)
        sim.b.tx_raw += sent
        got = bytearray()
        rnr_seen = []
        next_read = sim.clock.now
        while len(got) < len(sent) and sim.clock.now < 1000 + 900:
            if sim.clock.now >= next_read:
                got += ch.to_backend.get(100)
                next_read += 1.0
            rnr_seen.append(ep.status()['rnr'])
            sim.step()
        got += ch.to_backend.get()
        self.assertEqual(bytes(got), sent)
        self.assertIn(True, rnr_seen)
        self.assertFalse(ep.status()['rnr'])                    # released again
        self.assertTrue(any(m.startswith('RNR') for m in sim.chan.mon('A')))
        self.assertEqual((ch.to_backend.dropped, ep.status()['rx_dropped']), (0, 0))
        self.assertEqual(ends, [])

    def test_tx_from_the_backend(self):
        sim, ch, ep, ends = self._sim(paclen=100, maxframe=2)
        self.assertEqual((sim.a.parm_PacLen, sim.a.parm_MaxFrame), (100, 2))     # DOKU>CORE-2: they apply
        payload = _data(5000, 7)
        ch.to_ax25.put(payload)
        most = 0
        while len(sim.b.rx_data) < len(payload) and sim.tick < 20000:
            sim.step()
            most = max(most, len(sim.a.tx_raw))
        self.assertEqual(bytes(sim.b.rx_data), payload)
        self.assertEqual(ep.status()['tx'], len(payload))
        self.assertLessEqual(most, 100 * 2 * 2)                     # two windows wait in the link at most
        self.assertGreater(most, 0)

    def test_close_disconnects_once_and_reads_no_more(self):
        sim, ch, ep, ends = self._sim()
        ch.to_ax25.put(b'left over')
        ep.close('backend error')
        sim.run_until(lambda: sim.a.l3_state_id in (0, 1) or sim.a.closed, max_ticks=3000)
        self.assertIn('DISC+', sim.chan.mon('A'))
        self.assertEqual(ends, ['closed: backend error'])           # once, also after the disconnected event
        self.assertEqual(ch.to_ax25.get(), b'left over')            # nothing read after close()

    def test_rx_after_close_counted(self):
        """ CORE>AX25-17 NIT-1: data after close() is dropped (DISC runs) but shows in status() """
        ends = _Ends()
        ep = ConnPipeEndpoint(_channel(), len, ends)
        ep.close('stop')
        ep.on_rx(SimpleNamespace(uid='u'), b'12345')
        self.assertEqual((ep.status()['rx_dropped'], ep.status()['rx']), (5, 0))

    def test_peer_disconnects(self):
        sim, ch, ep, ends = self._sim()
        sim.b.conn_disco()
        sim.run_until(lambda: bool(ends), max_ticks=3000)
        self.assertEqual(len(ends), 1)
        self.assertTrue(ends[0].startswith('disconnected'))
        self.assertEqual(ep.status()['state'], 'ended')


class TestAttachRefused(unittest.TestCase):
    def _conn(self, **kw):
        conn = SimpleNamespace(l3_state_id=5, app_bind=None, pipe=None, ft_obj=None, l3_link=None, uid='u',
                               _l3_state_exec=object(), _dx_undo=lambda: None)
        conn.__dict__.update(kw)
        conn._port_job = lambda fn, args=(), key=None: fn(*args) or True
        conn.set_app_bind = lambda binder: AX25Conn.set_app_bind(conn, binder)
        conn.ft_queue = []
        return conn

    def test_refused_at_once(self):
        for kw, why in ((dict(l3_state_id=0), 'link gone'), (dict(app_bind=object()), 'already bound'),
                        (dict(pipe=object()), 'pipe/FT/routing link active'),
                        (dict(l3_link=object()), 'pipe/FT/routing link active')):
            with self.subTest(why=why):
                ends = _Ends()
                ep = ConnPipeEndpoint(_channel(), lambda d: len(d), ends)
                self.assertFalse(ep.attach(self._conn(**kw)))
                self.assertEqual(ends, [f'refused: {why}'])
                ep.close('x')
                self.assertEqual(len(ends), 1)                      # exactly once
        ends = _Ends()
        self.assertFalse(ConnPipeEndpoint(_channel(), len, ends).attach(None))
        self.assertEqual(ends, ['refused: no connection'])

    def test_refused_in_the_port_job(self):
        """ the binding is taken between the check and the job: on_end('refused: ...'); attach() says False
            too when the job ran at once (port thread, constructor) """
        conn = self._conn()
        jobs = []
        conn._port_job = lambda fn, args=(), key=None: jobs.append((fn, args)) or True
        ends = _Ends()
        ep = ConnPipeEndpoint(_channel(), len, ends)
        self.assertTrue(ep.attach(conn))                            # queued: no answer yet
        conn.app_bind = object()
        fn, args = jobs.pop()
        fn(*args)
        self.assertEqual(ends, ['refused: already bound'])
        conn = self._conn()
        conn._port_job = lambda fn, args=(), key=None: (setattr(conn, 'app_bind', object()), fn(*args))[0] or True
        ends = _Ends()
        self.assertFalse(ConnPipeEndpoint(_channel(), len, ends).attach(conn))
        self.assertEqual(ends, ['refused: already bound'])


class TestS6ConnHooks(unittest.TestCase):
    """ CORE>AX25-18: set_pipe delegates to the pipe manager, conn.pipe shows the endpoint, attach from the
        constructor (no state yet) is not refused, removing the pipe keeps the link """

    def _conn(self):
        conn = AX25Conn.__new__(AX25Conn)
        conn.__dict__.update(uid='u', app_bind=None, ft_obj=None, ft_queue=[], l3_link=None,
                             parm_PacLen=128, parm_MaxFrame=3, cli=None, cli_type=0, rnr=[])
        conn._port_job = lambda fn, args=(), key=None: fn(*args) or True
        conn._dx_undo = lambda: None
        conn.request_rnr = conn.rnr.append
        return conn

    def test_attach_in_the_constructor_and_pipe_property(self):
        conn = self._conn()                             # no _l3_state_exec yet: being set up
        self.assertIsNone(conn.pipe)
        ends = _Ends()
        ep = ConnPipeEndpoint(_channel(), len, ends, paclen=64, maxframe=2)
        self.assertTrue(ep.attach(conn))
        self.assertEqual(ends, [])
        self.assertIs(conn.app_bind, ep)
        self.assertIs(conn.pipe, ep)                    # readers (GUI, connection manager) see the pipe
        self.assertEqual((conn.parm_PacLen, conn.parm_MaxFrame), (64, 2))
        with self.assertRaises(AttributeError):
            conn.pipe = 'old'                           # no setter: the old AX25Pipe is gone (R40 MUSS-3)

    def test_close_after_detach_keeps_the_link(self):
        """ TESTWACHE>AX25-3 / CORE>AX25-21: the pipe was removed (link stays); a later close() (backend error,
            port closed) must not send DISC; on_end stays once """
        conn = self._conn()
        conn._reinit_cli = lambda: None
        discos = []
        conn.request_conn_disco = discos.append
        ends = _Ends()
        ep = ConnPipeEndpoint(_channel(), len, ends)
        ep.attach(conn)
        AX25Conn.del_pipe_fm_conn(conn)
        ep.close('backend error')
        self.assertEqual((discos, ends), ([], ['detached: pipe removed']))
        ep2 = ConnPipeEndpoint(_channel(), len, _Ends())       # without detach close() still ends the link
        ep2.attach(conn)
        ep2.close('backend error')
        self.assertEqual(discos, ['pipe: backend error'])

    def test_dx_mode_undone_by_the_binding(self):
        """ CORE>AX25-20 SOLL-1: a pipe is not capped by the DX mode (X11); set_app_bind undoes it """
        conn = self._conn()
        undone = []
        conn._dx_undo = lambda: undone.append(1)
        self.assertTrue(ConnPipeEndpoint(_channel(), len, _Ends()).attach(conn))
        self.assertEqual(undone, [1])

    def test_attach_refused_inline_returns_false(self):
        conn = self._conn()
        conn.set_app_bind = lambda binder: False
        ends = _Ends()
        self.assertFalse(ConnPipeEndpoint(_channel(), len, ends).attach(conn))
        self.assertEqual(len(ends), 1)
        self.assertTrue(ends[0].startswith('refused'))

    def test_set_pipe_delegates(self):
        conn = self._conn()
        calls = []
        conn._popt_handler = SimpleNamespace(pipe_manager=SimpleNamespace(
            attach_to_conn=lambda c, cfg: calls.append((c, cfg)) or True))
        none_cli = mock.patch('ax25.ax25_l3.ax25Connection.NoneCLI', lambda c: 'none-cli')
        none_cli.start()
        self.addCleanup(none_cli.stop)
        self.assertTrue(AX25Conn.set_pipe(conn, {'pipe_parm_Proto': True}))
        self.assertEqual(conn.cli, 'none-cli')
        self.assertEqual(calls, [(conn, {'pipe_parm_Proto': True})])
        self.assertIsNone(conn.pipe)                    # the manager stand-in binds nothing
        conn._popt_handler.pipe_manager.attach_to_conn = lambda c, cfg: 1 / 0
        with self.assertLogs('PoPT', 'ERROR'):
            self.assertFalse(AX25Conn.set_pipe(conn, {'pipe_parm_Proto': True}))
        conn._popt_handler = SimpleNamespace()                  # no pipe manager: no old AX25Pipe any more
        with self.assertLogs('PoPT', 'ERROR'):
            self.assertFalse(AX25Conn.set_pipe(conn, {'pipe_parm_Proto': True}))
        self.assertIsNone(conn.pipe)

    def test_remove_pipe_keeps_the_link(self):
        conn = self._conn()
        reinit = []
        conn._reinit_cli = lambda: reinit.append(1)
        ends = _Ends()
        ep = ConnPipeEndpoint(_channel(), lambda d: 0, ends)
        ep.attach(conn)
        ep.on_rx(conn, b'abc')                          # nothing taken: RNR on
        self.assertEqual(conn.rnr, [True])
        AX25Conn.del_pipe_fm_conn(conn)
        self.assertIsNone(conn.app_bind)
        self.assertIsNone(conn.pipe)
        self.assertEqual((conn.rnr, ends, reinit), ([True, False], ['detached: pipe removed'], [1]))


def _ui_frame(src, dst, vias, payload=b'hello'):
    """ vias: 'CALL*' = already repeated (H bit) """
    f = AX25Frame()
    f.from_call.call_str = src
    f.to_call.call_str = dst
    f.via_calls = via_calls_fm_str(' '.join(v.rstrip('*') for v in vias))
    for call, v in zip(f.via_calls, vias):
        call.c_bit = v.endswith('*')
    f.ctl_byte.cmd = True
    f.ctl_byte.UIcByte()
    f.pid_byte.pac_types[0xF0]()
    f.payload = payload
    f.encode_ax25frame(digi=True)           # keeps the H bits
    back = AX25Frame()
    back.decode_ax25frame(bytes(f.data_bytes))
    return back


class TestUiPipe(unittest.TestCase):
    def _ep(self, limit=4096, **kw):
        ch = _channel(limit)
        ep = UiPipeEndpoint(ch, ch.to_backend.put, 'MD1AAA', 'MD2BBB', via=['MD3DIG'], **kw)
        return ch, ep

    def test_reverse_path_fully_digipeated(self):
        ch, ep = self._ep()
        self.assertTrue(ep.matches(_ui_frame('MD2BBB', 'MD1AAA', ['MD3DIG*'])))
        self.assertFalse(ep.matches(_ui_frame('MD2BBB', 'MD1AAA', ['MD3DIG'])))     # not repeated yet
        self.assertFalse(ep.matches(_ui_frame('MD2BBB', 'MD1AAA', [])))
        self.assertFalse(ep.matches(_ui_frame('MD4CCC', 'MD1AAA', ['MD3DIG*'])))

    def test_rx_queue_bounded_oldest_dropped(self):
        ch, ep = self._ep(rx_max=3)
        taken = []
        ep._put = lambda data: 0            # the backend takes nothing
        for i in range(5):
            ep.rx(b'%d' % i)
        self.assertEqual(ep.status(), dict(rx=5, tx=0, dropped=2, waiting=3))
        ep._put = lambda data: taken.append(data) or len(data)
        ep.tick(SimpleNamespace(send_UI_frame=None), now=0.0)
        self.assertEqual(taken, [b'2', b'3', b'4'])                 # in order, whole frames
        self.assertEqual(ep.status()['waiting'], 0)

    def test_tx_maxframe_per_delay(self):
        ch, ep = self._ep(paclen=10, maxframe=2, max_pac_delay_s=30, pid=0xCF, cmd_pf=(True, False))
        sent = []
        port = SimpleNamespace(send_UI_frame=lambda **kw: sent.append(kw) or True)
        ch.to_ax25.put(_data(45))
        self.assertTrue(ep.tick(port, now=100.0))
        self.assertEqual([len(kw['text']) for kw in sent], [10, 10])
        self.assertEqual((sent[0]['add_str'], sent[0]['own_call'], sent[0]['pid'], sent[0]['cmd_poll']),
                         ('MD2BBB MD3DIG', 'MD1AAA', 0xCF, (True, False)))
        self.assertFalse(ep.tick(port, now=110.0))                  # within MaxPacDelay
        self.assertTrue(ep.tick(port, now=130.0))
        self.assertEqual(b''.join(kw['text'] for kw in sent), _data(45)[:40])


    def test_refused_frame_is_kept_and_logged_throttled(self):
        """ CORE>AX25-17 SOLL-1/-2: the port refuses: the bytes go back in front of to_ax25 (order kept), one
            log line for many rounds """
        ch, ep = self._ep(paclen=10, maxframe=2, max_pac_delay_s=0)
        ch.to_ax25.put(_data(25))
        port = SimpleNamespace(port_id=7, send_UI_frame=lambda **kw: False)
        with self.assertLogs('PoPT', 'WARNING') as cm:
            for i in range(20):
                self.assertFalse(ep.tick(port, now=100.0 + i))
        self.assertEqual(len(cm.output), 1)
        self.assertEqual(ch.to_ax25.get(), _data(25))


class TestPortUiEndpoints(unittest.TestCase):
    def _port(self):
        port = SimpleNamespace(port_id=1, _ui_endpoints=(), _ui_ep_lock=threading.Lock())
        for name in ('add_ui_endpoint', 'remove_ui_endpoint', '_rx_ui_endpoints', '_tx_ui_endpoints'):
            setattr(port, name, getattr(AX25Port, name).__get__(port))
        return port

    def test_add_remove_and_dispatch(self):
        port = self._port()
        ch, ep = TestUiPipe()._ep()
        self.assertTrue(port.add_ui_endpoint(ep))
        self.assertFalse(port.add_ui_endpoint(UiPipeEndpoint(ch, len, 'MD1AAA', 'MD2BBB', via=['MD3DIG'])))
        self.assertTrue(port._rx_ui_endpoints(_ui_frame('MD2BBB', 'MD1AAA', ['MD3DIG*'], b'data')))
        self.assertEqual(ch.to_backend.get(), b'data')
        self.assertFalse(port._rx_ui_endpoints(_ui_frame('MD4CCC', 'MD1AAA', [])))
        snapshot = port._ui_endpoints                       # a port round that started before the removal
        self.assertTrue(port.remove_ui_endpoint(ep))
        self.assertFalse(port.remove_ui_endpoint(ep))
        self.assertEqual(port._ui_endpoints, ())
        ch.to_ax25.put(b'late')
        sent = []
        self.assertFalse(snapshot[0].matches(_ui_frame('MD2BBB', 'MD1AAA', ['MD3DIG*'], b'x')))
        self.assertFalse(snapshot[0].tick(SimpleNamespace(send_UI_frame=lambda **kw: sent.append(kw) or True)))
        self.assertEqual((sent, ch.to_ax25.get()), ([], b'late'))

    def test_a_failing_endpoint_does_not_break_the_port(self):
        port = self._port()
        bad = SimpleNamespace(uid='bad-ep', matches=lambda f: 1 / 0, tick=lambda p: 1 / 0)
        port.add_ui_endpoint(bad)
        with self.assertLogs('PoPT', 'ERROR') as cm:
            for _i in range(10):
                self.assertFalse(port._rx_ui_endpoints(_ui_frame('MD2BBB', 'MD1AAA', [])))
                self.assertFalse(port._tx_ui_endpoints())
        self.assertEqual(len(cm.output), 2)                         # one line each for RX and TX (throttled)


if __name__ == '__main__':
    unittest.main()
