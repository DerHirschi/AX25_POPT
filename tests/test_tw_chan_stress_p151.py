"""
Testwache PRIO 151 (user 28.12.: "data of other channels seem to land on the chosen channel"): stress test of the
QSO data of 10 channels from the connections' buffers through the core streams (core/ui_port/streams.py) to the
readers - local (LocalClient, the main window's way) and over the real GuiListener (NetClient, admin), there also
through tools netzstoer.py (delay and jitter) when it is there.

Every line written carries its channel, the uid of its connection and a running number: 'CH03 U7 L000123'.
Port threads (one per channel) write RX and TX lines into the connection's rx_tx_buf_guiData (core_buffers
classes.CLbuffers.ListBuffer, as AX25Conn / NET/ROM L4) while the tasker thread pumps (streams.ui_round), readers ask 'qso' per
channel, and a churn thread disconnects and connects anew on the same channel (a new uid) and moves a connection
to another channel (as the channel move / twin logic does). Checked for every entry read on channel N:
  - its uid lived on channel N at some time (never a line of a connection that was never on N),
  - the uid field of the entry is the uid in its text (no entry relabelled),
  - per uid and channel the line numbers rise (no reorder inside one connection's QSO),
  - a line written while its connection sat on channel N is read on N (none lost to another channel).
Counter-check: a core whose get_all_connections() hands one buffer to two channels (a shared list) is caught.
Calls MD<n>xxx, addresses 127.0.0.1, ports 10093 + n.
"""
import cli  # noqa: F401
import itertools
import os
import random
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import unittest
from types import SimpleNamespace

from classes.CLbuffers import ListBuffer
from core.ui_port import streams as st
from core.ui_port.client import LocalClient
from test_ui_port_s2_facade import fake_core, tasker_round

CHANNELS = 10
RUN_S = float(os.environ.get('POPT_FUNK_P151_S', '4.0'))
LINE_RE = re.compile(r'CH(\d{2}) U(\d+) L(\d+)')
NETZSTOER = next((p for p in (os.environ.get('POPT_FUNK_NETZSTOER', ''),
                  os.path.join(os.path.dirname(os.path.abspath(__file__)), 'netzstoer.py'),
                  '/home/masto/PoPT-DEV/AGENTS/tools/netzstoer.py') if p and os.path.exists(p)), '')
_uids = itertools.count(1)


def note(*parts):
    print('P151', *parts, file=sys.stderr)


class FakeConn:
    """ what streams.pump_qso and _qso read of a connection """
    def __init__(self, ch_id):
        self.uid = str(next(_uids))
        self.ch_index = ch_id
        self.rx_tx_buf_guiData = ListBuffer()
        self.to_call_str = f'MD{ch_id % 10}X{int(self.uid) % 100:02d}'
        self.is_incoming_conn = False
        self.n = 0
        self.alive = True


class World:
    """ the core, its channel table and the history of which uid sat on which channel """
    def __init__(self, shared_buffer=False, moves=False):
        self.moves = moves
        self.core = fake_core()
        self.lock = threading.Lock()
        self.on = {}                    # uid -> set of channels it ever sat on
        self.written = {}               # (ch, uid) -> [line numbers written while it sat on ch]
        self.stop = threading.Event()
        self.errors = []
        self.shared = ListBuffer() if shared_buffer else None
        for ch in range(1, CHANNELS + 1):
            self.connect(ch)

    def connect(self, ch):
        conn = FakeConn(ch)
        if self.shared is not None and ch in (3, 4):
            conn.rx_tx_buf_guiData = self.shared        # the fault of the counter-check: one list for two channels
        with self.lock:
            self.core.conns[ch] = conn
            self.on.setdefault(conn.uid, set()).add(ch)
        return conn

    def disconnect(self, ch):
        with self.lock:
            conn = self.core.conns.pop(ch, None)
        if conn is not None:
            conn.alive = False

    def move(self, a, b):
        """ the connection of a to the free channel b (channel move) """
        with self.lock:
            conn = self.core.conns.pop(a, None)
            if conn is None or b in self.core.conns:
                if conn is not None:
                    self.core.conns[a] = conn
                return
            conn.ch_index = b
            self.core.conns[b] = conn
            self.on[conn.uid].add(b)

    # ---- threads
    def port_thread(self, ch):
        """ writes the lines of whatever connection sits on ch now (RX and TX, bytes and text) """
        rnd = random.Random(ch)
        while not self.stop.is_set():
            with self.lock:
                conn = self.core.conns.get(ch)
                if conn is not None:
                    conn.n += 1
                    k = conn.n
                    where = conn.ch_index
                    self.written.setdefault((where, conn.uid), []).append(k)
                    line = f'CH{where:02d} U{conn.uid} L{k:06d}\r'
                    # written under the lock, as the port thread writes while the connection sits on its channel;
                    # with the channel it was written on, as AX25Conn / NET/ROM L4 _send_gui_QSO_rx/_tx do since
                    # P151 (e44db5fb1: (tag, data, ch), streams.pump_qso files it there)
                    # the counter-check's writer is the old one (no channel): a shared list then mixes channels
                    tag = () if conn.rx_tx_buf_guiData is self.shared else (where,)
                    if k % 2:
                        conn.rx_tx_buf_guiData.buffer_write(('RX', line.encode()) + tag)
                    else:
                        conn.rx_tx_buf_guiData.buffer_write(('TX', line) + tag)
            time.sleep(rnd.uniform(0.0005, 0.003))

    def tasker(self):
        while not self.stop.is_set():
            tasker_round(self.core)
            st.ui_round(self.core)
            time.sleep(0.002)

    def churn(self):
        rnd = random.Random(151)
        while not self.stop.is_set():
            time.sleep(rnd.uniform(0.005, 0.03))
            ch = rnd.randint(1, CHANNELS)
            if self.moves and rnd.random() < 0.3:
                free = [c for c in range(CHANNELS + 1, CHANNELS + 4) if c not in self.core.conns]
                if free:
                    self.move(ch, free[0])
                    continue
            self.disconnect(ch)
            if rnd.random() < 0.7:
                self.connect(ch)
            for c in range(CHANNELS + 1, CHANNELS + 4):       # a moved one goes back later (twin back)
                if c in self.core.conns and rnd.random() < 0.2:
                    back = [b for b in range(1, CHANNELS + 1) if b not in self.core.conns]
                    if back:
                        self.move(c, back[0])

    def start(self, *extra):
        threads = [threading.Thread(target=self.port_thread, args=(ch,), daemon=True)
                   for ch in range(1, CHANNELS + 4)]
        threads += [threading.Thread(target=self.tasker, daemon=True), threading.Thread(target=self.churn, daemon=True)]
        threads += [threading.Thread(target=fnc, daemon=True) for fnc in extra]
        for th in threads:
            th.start()
        return threads


class Reader:
    """ reads 'qso' of every channel with its own since per channel, as the main window's StreamReader """
    def __init__(self, world, query, name):
        self.world, self.query, self.name = world, query, name
        self.since = {}
        self.got = {}                   # ch -> [(entry uid, text)]
        self.failed = []

    def round(self):
        for ch in range(1, CHANNELS + 4):
            try:
                res = self.query('qso', ch_id=ch, since=self.since.get(ch, 0))
            except Exception as ex:     # noqa: BLE001
                self.failed.append(f'{type(ex).__name__}: {ex}')
                continue
            for e in res.get('entries') or ():
                item = e[1] if isinstance(e, (list, tuple)) and len(e) == 2 else e
                text = item.get('text')
                if text is None and item.get('raw'):
                    text = bytes.fromhex(item['raw']).decode('latin-1')
                self.got.setdefault(ch, []).append((str(item.get('uid', '')), str(text or '')))
            self.since[ch] = int(res.get('seq', self.since.get(ch, 0)))

    def loop(self):
        while not self.world.stop.is_set():
            self.round()
            time.sleep(0.003)
        time.sleep(0.05)
        self.round()


def check(world, reader):
    """ the four rules of the module text; returns the list of violations (at most 20 shown) """
    bad, seen = [], {}
    for ch, rows in reader.got.items():
        for uid, text in rows:
            for m in LINE_RE.finditer(text):
                wch, wuid, k = int(m.group(1)), m.group(2), int(m.group(3))
                if ch not in world.on.get(wuid, ()):
                    bad.append(f'{reader.name}: channel {ch} shows a line of U{wuid} that never sat on it: {m.group(0)}')
                if wch != ch:
                    bad.append(f'{reader.name}: channel {ch} shows a line written on channel {wch}: {m.group(0)}')
                if uid and uid != wuid:
                    bad.append(f'{reader.name}: entry uid {uid} on a line of U{wuid}: {m.group(0)}')
                last = seen.get((ch, wuid), 0)
                if k <= last:
                    bad.append(f'{reader.name}: channel {ch} U{wuid}: line {k} after {last}')
                seen[(ch, wuid)] = k
    return bad


def kinds(bad):
    out = {}
    for b in bad:
        k = ('never sat' if 'never sat' in b else 'written on another channel' if 'written on channel' in b
             else 'uid relabelled' if 'entry uid' in b else 'order')
        out[k] = out.get(k, 0) + 1
    return out


def lost(world, reader):
    """ lines written while their connection sat on ch that the reader never got on ch """
    got = {}
    for ch, rows in reader.got.items():
        for _uid, text in rows:
            for m in LINE_RE.finditer(text):
                got.setdefault((ch, m.group(2)), set()).add(int(m.group(3)))
    missing = 0
    for (ch, uid), ks in world.written.items():
        missing += len(set(ks) - got.get((ch, uid), set()))
    return missing


class LocalStress(unittest.TestCase):
    def run_local(self, world):
        clients = [LocalClient(world.core, 'admin') for _ in range(2)]
        readers = [Reader(world, c.query, f'local{i}') for i, c in enumerate(clients)]
        threads = world.start(*[r.loop for r in readers])
        time.sleep(RUN_S)
        world.stop.set()
        for th in threads:
            th.join(3)
        return readers

    def test_ten_channels_local(self):
        """ connect / disconnect on the same channels, no move: every line on the channel it was written on """
        world = World()
        readers = self.run_local(world)
        lines = sum(len(rows) for rows in readers[0].got.values())
        bad = sum((check(world, r) for r in readers), [])
        note('p151 local', f'{len(world.on)} connections', f'{lines} entries read', f'lost {lost(world, readers[0])}',
             f'violations {len(bad)}', kinds(bad))
        for b in bad[:6]:
            note('p151 local example', b)
        self.assertTrue(lines > 1000, lines)
        self.assertEqual([], bad[:20])          # a QueryTimeout under load (readers[0].failed) is no fault

    def test_moved_connection_keeps_its_lines_on_their_channel(self):
        """ a connection moved to another channel (twin repair, channel move): the lines written while it sat on
        channel A and not yet pumped stay on A - since P151 every entry carries the channel it was written on and
        pump_qso (core/ui_port/streams.py) files it there, not under the channel at pump time """
        world = World(moves=True)
        readers = self.run_local(world)
        bad = [b for b in check(world, readers[0]) if 'written on channel' in b]
        note('p151 moves', kinds(bad), *bad[:3])
        self.assertEqual([], bad[:10])

    def test_counter_check_shared_buffer_is_caught(self):
        """ the same check on a core with one buffer for channels 3 and 4, written the old way (no channel in the
        entry, before P151): it must report lines on the wrong one """
        world = World(shared_buffer=True)
        readers = self.run_local(world)
        bad = check(world, readers[0])
        self.assertTrue(any('written on channel' in b or 'never sat on it' in b for b in bad), bad[:3])


class NetStress(unittest.TestCase):
    """ the same over the real GuiListener (admin): directly and through netzstoer.py (delay 30 ms, jitter 20) """
    def setUp(self):
        from test_gui_listener_loopback_r66 import Env
        from test_gui_net_api_r66 import PW
        self.world = World()
        self.env = Env('run')
        self.env.setUp()
        self.addCleanup(self.env.doCleanups)
        self.env.core = self.world.core          # noqa - the listener got its core already: rebuild it
        self.env.listener.stop()
        self.proxy_port = 10093 + 51 + os.getpid() % 40
        # NetClient through the proxy sends Host 127.0.0.1:<proxy port> (web/server.host_allowed)
        self.env.listener = self.env.make_listener(dict(self.env.extra,
                                                        allowed_hosts=[f'127.0.0.1:{self.proxy_port}']))
        self.env.acc.users['MD4ADM'] = ['admin', PW, 'h-admin', False]
        self.env.acc.users['MD5ADM'] = ['admin', PW, 'h-admin5', False]     # one login per call
        self.env.stop_ev.set()                  # the world's tasker pumps this core
        self.pw = PW

    def client(self, port, call='MD4ADM'):
        from core.ui_port.net.client import NetClient
        c = NetClient('127.0.0.1', port, tls=False)
        self.addCleanup(c.close)
        got = []
        c.login_async(call, self.pw, lambda ok, error, info: got.append((ok, error)))
        end = time.monotonic() + 5
        while time.monotonic() < end and not (got and c.state == 'connected'):
            c.poll()
            time.sleep(0.01)
        self.assertTrue(got and got[0][0], got)
        return c

    def proxy(self):
        if not NETZSTOER:
            return None
        port = self.proxy_port
        p = subprocess.Popen([sys.executable, NETZSTOER, '--listen', f'127.0.0.1:{port}', '--target',
                              f'127.0.0.1:{self.env.port}', '--delay', '30', '--jitter', '20', '--seed', '151'],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(lambda: (p.terminate(), p.wait(3)))
        end = time.monotonic() + 5
        while time.monotonic() < end:
            try:
                socket.create_connection(('127.0.0.1', port), 0.2).close()
                return port
            except OSError:
                time.sleep(0.05)
        return None

    def test_ten_channels_over_the_line(self):
        ports = [('direct', self.env.port)]
        via = self.proxy()
        if via:
            ports.append(('netzstoer', via))
        readers = [Reader(self.world, self.client(port, f'MD{4 + i}ADM').query, name)
                   for i, (name, port) in enumerate(ports)]
        threads = self.world.start(*[r.loop for r in readers])
        time.sleep(RUN_S)
        self.world.stop.set()
        for th in threads:
            th.join(5)
        bad = []
        for r in readers:
            lines = sum(len(rows) for rows in r.got.values())
            b = check(self.world, r)
            note('p151 net', r.name, f'{lines} entries read', f'lost {lost(self.world, r)}', f'violations {len(b)}',
                 f'failed {len(r.failed)}', kinds(b), r.failed[:2])
            self.assertTrue(lines > 200, (r.name, lines, r.failed[:3]))   # a QueryTimeout under load is no fault
            bad += b
        self.assertEqual([], bad[:20])


if __name__ == '__main__':
    unittest.main()
