"""Pipe S6 (PRIO 60): end to end through the PipeManager with the real PipeLoop thread, real backends and the real
AX.25 endpoints of DEV-AX25 (S3):
- UI pipe, file backend: the TX file goes out as UI frames (PacLen x MaxFrame), a UI frame from air lands in the RX
  file; close_all closes everything.
- Connected pipe, tcp-server backend on loopback, in the two-station simulation: program -> air and air -> program,
  c_text when the program connects, PacLen/MaxFrame of the pipe config apply (DOKU>CORE-2), the server keeps
  listening when the program leaves (DOKU>CORE-2), DISC when the backend fails for good.
Calls are inventions (MD<n>xxx); the TCP port comes from the OS."""
import os
import shutil
import socket
import tempfile
import time
import unittest
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from cfg.default_config import getNew_pipe_cfg
from core import pipe_manager as pmod
from core.pipe_manager import PipeManager, cfg_key
from core.pipe.backends import tcp_server as srv_mod
from tests.test_ax25_l2_two_station_sim import Sim
from tests.test_ax25_pipe_endpoint import _bind_sim_conn


class _Cfg:
    def __init__(self):
        self.d = {}

    def get_pipe_CFG(self):
        return dict(self.d)

    def set_pipe_CFG(self, cfg):
        self.d[cfg_key(cfg)] = cfg

    def del_pipe_CFG(self, key):
        self.d.pop(key, None)


class _Sec:
    def __getattr__(self, name):
        return lambda *a, **k: True


class _Port:
    def __init__(self, pid):
        self.port_id = pid
        self.device_is_running = True
        self.pipes = {}
        self.eps = []
        self.sent = []

    def add_ui_endpoint(self, ep):
        self.eps.append(ep)
        return True

    def remove_ui_endpoint(self, ep):
        self.eps.remove(ep)
        return True

    def send_UI_frame(self, **kw):
        self.sent.append(kw)
        return True


def _wait(cond, timeout=5.0, step=None):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if step is not None:
            step()
        if cond():
            return True
        time.sleep(0.005)
    return cond()


class _Base(unittest.TestCase):
    def setUp(self):
        self.cfg = _Cfg()
        for target, name, value in ((pmod, 'POPT_CFG', self.cfg), (srv_mod, '_security', lambda: _Sec())):
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch('core.pipe.backends.tcp_server.warn_pipe_server_not_loopback')
        p.start()
        self.addCleanup(p.stop)
        self.ports = {1: _Port(1)}
        handler = mock.Mock()
        handler.get_all_ports = lambda: self.ports
        handler.get_port_by_index = lambda i: self.ports.get(i)
        self.mgr = PipeManager(handler)
        self.addCleanup(self.mgr.close_all)

    def old_setting(self, tx, rx, key='1-MD1ABC'):
        """ CORE-264: files outside data/pipe/<id>/ only as an old setting (stored so at the start) """
        from core.pipe import paths
        p = mock.patch.dict(paths._AT_START, {(key, 'pipe_parm_pipe_tx'): tx, (key, 'pipe_parm_pipe_rx'): rx})
        p.start()
        self.addCleanup(p.stop)


class TestUiFilePipe(_Base):
    def test_file_to_air_and_back(self):
        tmp = tempfile.mkdtemp(prefix='pipe_s6_')
        self.addCleanup(shutil.rmtree, tmp, True)
        tx, rx = os.path.join(tmp, 'tx.txt'), os.path.join(tmp, 'rx.txt')
        with open(tx, 'wb') as f:
            f.write(b'A' * 250)
        cfg = getNew_pipe_cfg()
        cfg.update(pipe_parm_own_call='MD1ABC', pipe_parm_address_str='MD2XYZ MD3DIG', pipe_parm_port=1,
                   pipe_parm_Proto=False, pipe_parm_permanent=True, pipe_parm_pipe_tx=tx, pipe_parm_pipe_rx=rx,
                   pipe_parm_PacLen=100, pipe_parm_MaxFrame=2, pipe_parm_MaxPacDelay=1, pipe_parm_pipe_loop_timer=1,
                   pipe_parm_c_text='hi\r')
        self.old_setting(tx, rx)
        key, errs = self.mgr.save(cfg)
        self.assertEqual((key, errs), ('1-MD1ABC', []))
        port = self.ports[1]
        ep = port.eps[0]
        self.assertTrue(_wait(lambda: sum(len(kw['text']) for kw in port.sent) >= 253,
                              step=lambda: ep.tick(port)))
        texts = [kw['text'] for kw in port.sent]
        self.assertEqual(b''.join(texts), b'hi\r' + b'A' * 250)
        self.assertTrue(all(len(t) <= 100 for t in texts))
        self.assertEqual((port.sent[0]['add_str'], port.sent[0]['own_call']), ('MD2XYZ MD3DIG', 'MD1ABC'))
        ep.rx(b'from air\r')
        self.assertTrue(_wait(lambda: os.path.exists(rx) and open(rx, 'rb').read() == b'from air\r'))
        row = self.mgr.status('1-MD1ABC')
        self.assertEqual((row['state'], row['ports'], row['rx_bytes']), ('up', [1], 9))
        self.mgr.close_all()
        self.assertEqual(port.eps, [])


class TestUiFilePipeCtextFirst(_Base):
    """ R65 full run: the file data reached the air before the connect text once. The loop got the channel before
    c_text was queued and could read the file first. Forced here: adding the channel waits until the loop read
    the file - c_text must be in the queue before that. """
    def test_c_text_before_the_file_data(self):
        tmp = tempfile.mkdtemp(prefix='pipe_s6c_')
        self.addCleanup(shutil.rmtree, tmp, True)
        tx = os.path.join(tmp, 'tx.txt')
        with open(tx, 'wb') as f:
            f.write(b'B' * 40)
        real_add = pmod.PipeLoop.add_channel

        def add_and_let_the_loop_read(loop, ch):
            real_add(loop, ch)
            _wait(lambda: len(ch.to_ax25) >= 40, timeout=3.0)     # the loop read the file now
            return ch
        cfg = getNew_pipe_cfg()
        cfg.update(pipe_parm_own_call='MD1ABC', pipe_parm_address_str='MD2XYZ', pipe_parm_port=1,
                   pipe_parm_Proto=False, pipe_parm_permanent=True, pipe_parm_pipe_tx=tx,
                   pipe_parm_pipe_rx=os.path.join(tmp, 'rx.txt'), pipe_parm_PacLen=100, pipe_parm_MaxFrame=2,
                   pipe_parm_MaxPacDelay=1, pipe_parm_pipe_loop_timer=1, pipe_parm_c_text='hi\r')
        self.old_setting(tx, os.path.join(tmp, 'rx.txt'))
        with mock.patch.object(pmod.PipeLoop, 'add_channel', add_and_let_the_loop_read):
            self.assertEqual(self.mgr.save(cfg)[1], [])
        port = self.ports[1]
        ep = port.eps[0]
        self.assertTrue(_wait(lambda: sum(len(kw['text']) for kw in port.sent) >= 43, step=lambda: ep.tick(port)))
        self.assertEqual(b''.join(kw['text'] for kw in port.sent), b'hi\r' + b'B' * 40)
        self.mgr.close_all()


class TestConnTcpPipe(_Base):
    def test_program_and_station_talk(self):
        s = socket.socket()
        s.bind(('127.0.0.1', 0))
        tcp_port = s.getsockname()[1]
        s.close()
        cfg = getNew_pipe_cfg()
        cfg.update(pipe_parm_own_call='MD1ABC-5', pipe_parm_Proto=True, pipe_parm_port=-1,
                   pipe_parm_backend='tcp-server', pipe_be_address=('127.0.0.1', tcp_port),
                   pipe_parm_PacLen=80, pipe_parm_MaxFrame=2, pipe_parm_c_text='Welcome\r')
        self.cfg.set_pipe_CFG(cfg)
        sim = Sim(baud=9600)
        sim.__enter__()
        self.addCleanup(sim.__exit__, None, None, None)
        self.assertTrue(sim.run_until(lambda: sim.b is not None and sim.a.l3_state_id == 5
                                      and sim.b.l3_state_id == 5))
        _bind_sim_conn(sim.a)
        if not hasattr(sim.a, 'own_port'):
            sim.a.own_port = self.ports[1]
        self.assertTrue(self.mgr.attach_to_conn(sim.a, cfg))
        self.assertEqual((sim.a.parm_PacLen, sim.a.parm_MaxFrame), (80, 2))
        self.assertTrue(_wait(lambda: self.mgr.status('-1-MD1ABC-5').get('state') == 'up'))

        def program():
            c = socket.create_connection(('127.0.0.1', tcp_port), timeout=3)
            c.settimeout(0.02)
            self.addCleanup(c.close)
            return c

        def recv(c, n):
            out = b''
            end = time.monotonic() + 5
            while len(out) < n and time.monotonic() < end:
                sim.step()
                try:
                    out += c.recv(4096)
                except socket.timeout:
                    pass
            return out

        c = program()
        data = bytes(range(32, 127)) * 4
        c.sendall(data)
        want = b'Welcome\r' + data
        self.assertTrue(_wait(lambda: bytes(sim.b.rx_data) == want, timeout=10, step=sim.step))
        sim.b.tx_raw += b'status?\r'
        self.assertEqual(recv(c, 8), b'status?\r')
        c.close()                                               # the program leaves: the link stays
        self.assertTrue(_wait(lambda: not self.mgr.status('-1-MD1ABC-5').get('client'), step=sim.step))
        self.assertEqual(sim.a.l3_state_id, 5)
        c2 = program()
        sim.b.tx_raw += b'again\r'
        self.assertEqual(recv(c2, 6), b'again\r')
        cp = next(iter(self.mgr._conns.values()))
        cp.channel.backend._set_state('error', 'server gone')   # the backend failed for good: link ends
        self.mgr.task()
        sim.run_until(lambda: sim.a.l3_state_id in (0, 1) or sim.a.closed, max_ticks=3000)
        self.assertIn('DISC+', sim.chan.mon('A'))
        self.mgr.task()
        self.assertEqual(self.mgr.status('-1-MD1ABC-5')['state'], 'off')


if __name__ == '__main__':
    unittest.main()
