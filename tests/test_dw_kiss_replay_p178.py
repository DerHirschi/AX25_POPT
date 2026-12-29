"""
PRIO 178 (KOORDINATION>DIREWOLF-46): replay of the Dire Wolf port of a live station into a real KissTCP port.

The corpus (kiss_tcp.jsonl of cb_net_tcp24h: ~3.7 k frames in 22 h, one end of the connection, anonymized) is never
in the repo; the full replay runs only where it is found (tests/dw_kiss_replay.corpus_path). The excerpt in
tests/data/dw_kiss_replay/ is made from it with own calls (MD<n>xxx) and runs always: the reconnect, the broken frame
and frames of every type.

A KISS TCP server in this process plays Dire Wolf: it sends the frames built again from the corpus (port 0) with the
gaps of the corpus (fast mode: time compressed; one short span in real time) and ends the connection where Dire Wolf
did. The port runs with its own thread and its real receive path (KISS stream, decode, heard, RX into the handler);
monitor and MH are taken off. Checked: every frame decoded as sent and in order, the broken one as one WARNING, no
ERROR log, the port comes back after the end of the connection by itself and sends the KISS parameters again like
in the corpus, no thread or socket left, the receive buffers empty, the run time bounded.
Loopback only, nothing goes on air.
"""
import gc
import logging
import os
import socket
import threading
import time
import tracemalloc
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
import dw_kiss_replay as rp
from ax25.ax25_ports import ax25Port as port_mod
from ax25.ax25_ports.ax25Port_KISS import KissTCP
from cfg import log_helpers
from cfg.default_config import getNew_port_cfg

HOST = '127.0.0.1'
FAST_S = 25.0               # the 22 h of the corpus in about this time (fast mode)
GAP_MAX_S = 0.02            # no single gap longer than this in fast mode
REAL_SPAN_S = 30.0          # real time: the densest span of this length
LATENCY_MAX_S = 1.0         # real time: a frame is decoded this soon after Dire Wolf sent it
FACTORY_PARAMS = [(1, 30), (2, 80), (3, 40), (4, 15), (5, 0)]   # TXD, persistence, slot, tail, full duplex


class _Server:
    """ Dire Wolf's KISS TCP side: accepts, reads what the client sends, sends frames, ends the connection """
    def __init__(self):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.bind((HOST, 0))
        self.sock.listen(2)
        self.port = self.sock.getsockname()[1]
        self.conns = []             # [(socket, bytearray of what the client sent)]
        self._lock = threading.Lock()
        self._run = True
        self._threads = [threading.Thread(target=self._accept, daemon=True)]
        self._threads[0].start()

    def _accept(self):
        self.sock.settimeout(0.05)
        while self._run:
            try:
                conn, _addr = self.sock.accept()
            except (socket.timeout, OSError):
                continue
            got = bytearray()
            with self._lock:
                self.conns.append((conn, got))
            th = threading.Thread(target=self._read, args=(conn, got), daemon=True)
            th.start()
            self._threads.append(th)

    def _read(self, conn, got):
        conn.settimeout(0.1)
        while self._run:
            try:
                data = conn.recv(4096)
            except socket.timeout:
                continue
            except OSError:
                return
            if not data:
                return
            with self._lock:
                got.extend(data)

    def connects(self):
        with self._lock:
            return len(self.conns)

    def received(self, index):
        with self._lock:
            return bytes(self.conns[index][1])

    def send(self, data):
        with self._lock:
            conn = self.conns[-1][0]
        conn.sendall(data)

    def end(self):
        """ Dire Wolf ends the connection (restart): FIN from its side """
        with self._lock:
            conn = self.conns[-1][0]
        try:
            conn.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        conn.close()

    def close(self):
        self._run = False
        for th in self._threads:
            th.join(2)
        with self._lock:
            conns = list(self.conns)
        for conn, _got in conns:
            try:
                conn.close()
            except OSError:
                pass
        self.sock.close()


class _Logs(logging.Handler):
    """ INFO and up only: DEBUG records of 3.7 k frames would be the largest memory of the test """
    def __init__(self):
        super().__init__(logging.INFO)
        self.records = []

    def emit(self, record):
        self.records.append(record)

    def at(self, level):
        return [f'{r.levelname} {r.name}: {r.getMessage()}' for r in self.records if r.levelno == level]

    def at_least(self, level):
        return [f'{r.levelname} {r.name}: {r.getMessage()}' for r in self.records if r.levelno >= level]


def _cfg(tcp_port):
    cfg = getNew_port_cfg()
    cfg.update(parm_PortNr=1, parm_PortName='DW', parm_PortTyp='KISSTCP', parm_PortParm=(HOST, tcp_port),
               parm_kiss_is_on=True, parm_set_kiss_param=True, parm_kiss_send_init=False)
    return cfg


def _parse_params(data):
    """ the KISS parameter frames in what the port sent: [(cmd, value)] """
    out = []
    for part in data.split(b'\xc0'):
        if len(part) == 2 and part[0] & 0x0F:
            out.append((part[0] & 0x0F, part[1]))
    return out


def _fds():
    try:
        return len(os.listdir('/proc/self/fd'))
    except OSError:
        return None


class _Replay(unittest.TestCase):
    """ the port and its server; replay() sends records and checks what the port made of them """
    def setUp(self):
        self.logs = _Logs()
        root = logging.getLogger()
        self._level = root.level
        root.addHandler(self.logs)
        root.setLevel(logging.INFO)
        self.addCleanup(self._logs_off)
        # the decode WARNING is throttled per port for the whole process: a fresh throttle for each test
        throttle = mock.patch.object(log_helpers, '_THROTTLE', log_helpers.Throttle())
        throttle.start()
        self.addCleanup(throttle.stop)
        self.threads = set(threading.enumerate())
        self.fds = _fds()
        self.srv = _Server()
        self.addCleanup(self.srv.close)
        handler = SimpleNamespace(is_running=True, get_MH=None,
                                  port_manager=SimpleNamespace(rx_echo={}, rx_echo_on=False))
        with mock.patch.object(port_mod, 'POPT_CFG', SimpleNamespace(get_port_CFG_fm_id=lambda _pid: _cfg(
                self.srv.port))):
            self.port = KissTCP(1, handler)
        self.got = []               # (time, from, to, digis, type, raw bytes)
        self._got_lock = threading.Lock()
        self.port._update_monitor = lambda **kw: None
        self.port._mh_input = lambda conf, tx, copy=False: None
        self.port._mh = SimpleNamespace(count_port_bytes=lambda *a, **k: None)
        self.port.rx_handler = self._rx
        self.loop = threading.Thread(target=self.port.port_tasker, daemon=True, name='replay-port-1')
        self.loop.start()
        self.addCleanup(self._stop)
        self.assertTrue(self._wait(lambda: self.srv.connects() == 1 and self._up(), 5))

    def _logs_off(self):
        root = logging.getLogger()
        root.removeHandler(self.logs)
        root.setLevel(self._level)

    def _rx(self, frame):
        conf = frame.get_frame_conf()
        with self._got_lock:
            self.got.append((time.monotonic(), conf['from_call_str'], conf['to_call_str'],
                             list(conf['via_calls_str']), conf['ctl_flag'], conf['ax25_raw']))

    def _stop(self):
        self.port._loop_is_running = False
        try:
            self.port.close()
        except Exception:
            self.port.close_device()
        self.loop.join(5)

    @staticmethod
    def _wait(cond, timeout):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if cond():
                return True
            time.sleep(0.01)
        return cond()

    def _up(self):
        return getattr(self.port, '_device_state', '') == '' and self.port.device_is_running

    def _count(self):
        with self._got_lock:
            return len(self.got)

    def replay(self, records, speed=None, reconnect_s=15.0):
        """ send the records (a stream) with their gaps (speed: corpus s per real s; None = real time); returns
            (expected frames, send times, broken frames sent) """
        want, sent, bad = [], [], 0
        last_t = None
        connects = self.srv.connects()
        for rec in rp.rx_records(records):
            gap = max(0.0, rec['t'] - last_t) if last_t is not None else 0.0
            last_t = rec['t']
            time.sleep(min(gap / speed, GAP_MAX_S) if speed else gap)
            if rec['frame'].get('ev') == 'fin':
                # Dire Wolf ends the connection: everything sent before it must have arrived first
                self.assertTrue(self._wait(lambda: self._count() == len(want), 10), (self._count(), len(want)))
                self.srv.end()
                connects += 1
                self.assertTrue(self._wait(lambda: self.srv.connects() == connects and self._up(), reconnect_s),
                                ('no reconnect', self.srv.connects(), self.port.device_error))
                continue
            ax = rec['frame']['ax25']
            data = rp.frame_bytes(ax)
            self.srv.send(rp.kiss(data, port=int(rec['frame'].get('kiss_port') or 0)))
            if rp.is_bad(ax):
                bad += 1
            else:
                want.append(rp.expect(ax) + (data,))
                sent.append(time.monotonic())
        self.assertTrue(self._wait(lambda: self._count() >= len(want), 20), (self._count(), len(want)))
        time.sleep(0.1)
        return want, sent, bad

    def check(self, want, bad):
        with self._got_lock:
            got = [g[1:] for g in self.got]
        self.assertEqual(len(got), len(want))
        for i, (g, w) in enumerate(zip(got, want)):
            self.assertEqual(g[:4], w[:4], i)           # from, to, digis, frame type
            self.assertEqual(g[4], w[4], i)             # and every byte as Dire Wolf gave it
        warnings = self.logs.at(logging.WARNING)
        decode = [m for m in warnings if 'decoding error' in m]
        self.assertEqual(len(decode), min(bad, 1), warnings)       # throttled: one per port and minute
        self.assertEqual(self.logs.at_least(logging.ERROR), [])
        # the end of the connection: one 'device lost', one 'device back' each; nothing else to warn about
        ends = self.srv.connects() - 1
        self.assertEqual(len([m for m in warnings if 'device lost' in m]), ends, warnings)
        self.assertEqual(len([m for m in self.logs.at(logging.INFO) if 'device back' in m]), ends)
        self.assertEqual(len(warnings), len(decode) + ends, warnings)
        # every connection began with the KISS parameters (factory values, as in the corpus)
        for i in range(self.srv.connects()):
            self.assertEqual(_parse_params(self.srv.received(i))[:5], FACTORY_PARAMS, i)
        self.assertFalse(getattr(self.port, '_kiss_rx_queue', None))
        self.assertLess(len(getattr(self.port, '_kiss_rx_buf', b'') or b''), 4096)

    def check_nothing_left(self):
        self._stop()
        self.srv.close()
        ok = self._wait(lambda: not [t for t in threading.enumerate() if t not in self.threads and t.is_alive()], 5)
        self.assertTrue(ok, [t.name for t in threading.enumerate() if t not in self.threads and t.is_alive()])
        if self.fds is not None:
            self.assertTrue(self._wait(lambda: _fds() <= self.fds, 5), (_fds(), self.fds))


class TestExcerpt(_Replay):
    """ the excerpt in the repo: all frame types, the broken frame, Dire Wolf ends the connection once """

    def test_excerpt_fast(self):
        self.assertEqual(rp.param_frames(rp.load(rp.EXCERPT)), FACTORY_PARAMS)   # PoPT after the reconnect
        start = time.monotonic()
        want, _sent, bad = self.replay(rp.load(rp.EXCERPT), speed=2000.0)
        self.assertEqual(bad, 1)
        self.check(want, bad)
        self.assertEqual(self.srv.connects(), 2)
        self.assertLess(time.monotonic() - start, 30)
        self.check_nothing_left()

    def test_excerpt_kiss_special_bytes(self):
        """ DIREWOLF-52: frames with FEND, FESC, TFEND and TFESC in the info field - alone, in the pairs a wrong
            unescape mixes up, first and last - go through the stream escaped and come out byte for byte """
        frames = [rp.frame_bytes(r['frame']['ax25']) for r in rp.rx_records(rp.load(rp.EXCERPT))
                  if 'ax25' in r['frame'] and not rp.is_bad(r['frame']['ax25'])]
        body = b''.join(f[15:] for f in frames)         # after address, control and PID (no digis there)
        for byte in rp.SPECIAL:
            self.assertIn(bytes([byte]), body, hex(byte))
        for raw in (b'\xdb\xdc', b'\xdb\xdd', b'\xc0\xc0', b'\xdb\xdb'):
            self.assertIn(raw, body, raw)
        self.assertTrue(any(f.endswith(b'\xc0') for f in frames) and any(f.endswith(b'\xdb') for f in frames))
        stream = b''.join(rp.kiss(f) for f in frames)
        self.assertIn(b'\xdb\xdc', stream)
        self.assertIn(b'\xdb\xdd', stream)
        want, _sent, _bad = self.replay(rp.load(rp.EXCERPT), speed=2000.0)
        with self._got_lock:
            got = [g[5] for g in self.got]
        special = [w[4] for w in want if any(b in w[4][15:] for b in rp.SPECIAL)]
        self.assertGreaterEqual(len(special), 6)
        self.assertEqual([g for g in got if g in special], special)     # each one, byte for byte, in order

    def test_excerpt_types(self):
        records = list(rp.load(rp.EXCERPT))
        kinds = {r['frame']['ax25'].get('type') for r in rp.rx_records(records) if 'ax25' in r['frame']}
        self.assertTrue({'UI', 'I', 'RR', 'REJ', 'SABM', 'UA', 'DM', 'DISC', None} <= kinds, kinds)
        # own calls only (MD7xxx); destinations and digis may be generic (ID, BEACON, APZnnn, WIDEn)
        ax = [r['frame']['ax25'] for r in records if 'ax25' in r['frame'] and 'src' in r['frame']['ax25']]
        calls = {a['src'][0] for a in ax} | {d[0] for a in ax for d in a.get('digi') or [] if 'WIDE' not in d[0]}
        self.assertTrue(all(c.startswith('MD7') for c in calls), calls)


@unittest.skipUnless(rp.corpus_path(), 'replay corpus not here (never in the repo)')
class TestCorpus(_Replay):
    """ the whole corpus: 22 h compressed, and its densest 30 s in real time """

    def test_corpus_fast(self):
        path = rp.corpus_path()
        self.assertEqual(rp.param_frames(rp.load(path)), FACTORY_PARAMS)
        first, last = rp.time_span(rp.load(path))
        tracemalloc.start()
        self.addCleanup(tracemalloc.stop)
        gc.collect()
        before = tracemalloc.get_traced_memory()[0]
        start = time.monotonic()
        want, _sent, bad = self.replay(rp.load(path), speed=(last - first) / FAST_S)
        took = time.monotonic() - start
        self.check(want, bad)
        self.assertGreater(len(want), 2900)
        # the escape path ran on the corpus too: its frames with bytes >= 0x80 carry the KISS special bytes
        self.assertGreater(sum(1 for w in want if b'\xdb' in w[4] and b'\xc0' in w[4]), 50)
        self.assertEqual(self.srv.connects(), 2)
        self.assertLess(took, FAST_S + 60, took)
        # the port keeps nothing per frame: what is left after 3.7 k frames is the test's own lists (~1 MB).
        # A decoded frame is in reference cycles (its byte objects keep bound methods): freed by the collector,
        # not when the last reference goes - so collect first (measured: ~10 MB before, no frame alive after)
        gc.collect()
        self.assertLess(tracemalloc.get_traced_memory()[0] - before, 4 * 1024 * 1024)
        self.check_nothing_left()

    def test_corpus_real_time_span(self):
        span = rp.densest(rp.load(rp.corpus_path()), REAL_SPAN_S)
        self.assertGreater(len(span), 10)
        want, sent, bad = self.replay(span, speed=None)
        self.check(want, bad)
        with self._got_lock:
            got = [g[0] for g in self.got]
        late = max(g - s for g, s in zip(got, sent))
        self.assertLess(late, LATENCY_MAX_S, late)
        self.check_nothing_left()


if __name__ == '__main__':
    unittest.main()
