"""
TW-247 part 1 (DEV-Testwache): the AGWPE TCP interface against a real Dire Wolf (no radio, tests/direwolf_live.py).

Measure: the AGWPE TCP/IP API description (36 byte header: AGW port, data kind, PID, call from, call to, data length
LE, user; answers R/G/g/X/y/Y, monitor and raw frames) and the Dire Wolf user guide (AGW network protocol). PoPT
itself uses R, G, g, k, K and y (ax25/ax25_l2/ax25AGWPE.py); the other kinds are checked so the test fake
(tests/device_fakes.FakeAgwpe) can behave like a real server.

Seen with Dire Wolf 1.7 and kept as the reference for FakeAgwpe:
- 'R' 8 bytes (2005, 127); 'G' "<n>;" then n names and 'INVALID CHANNEL' entries up to 6 ports, NUL at the end;
  'g' 12 bytes for every port asked (also one that does not exist); 'X' one byte 1 (also a second time);
  'y' 4 bytes LE; 'Y' 4 bytes with the calls echoed, also without a connection;
- no answer to 'k', 'm', 'x', 'H' or an unknown kind; 'K' on a radio port that does not exist is dropped
  (error in Dire Wolf's log, nothing to the client);
- with 'm' on, every frame Dire Wolf sends comes back as 'T' (monitor text).
Calls MD<n>xxx, addresses 127.0.0.1, the AGW port is 10093+n.
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import socket
import struct
import threading
import time
import unittest
from unittest import mock

from tests import direwolf_live
from tests.direwolf_live import DireWolfLive, HAS_DIREWOLF, NO_DIREWOLF, HAS_AIR, NO_AIR, HOST

HDR = 36


def _agw_logger():
    from ax25.ax25_l2 import ax25AGWPE
    return ax25AGWPE.logger


AGWLOG = _agw_logger()
PORT_FIRST = 10093 + 47


def free_agw_port(first=PORT_FIRST, count=150) -> int:
    for port in range(first, first + count):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            s.bind((HOST, port))
            return port
        except OSError:
            continue
        finally:
            s.close()
    raise RuntimeError('no free AGW test port')


def agw(kind, port=0, pid=0, call_from='', call_to='', data=b''):
    return (bytes([port, 0, 0, 0, ord(kind), 0, pid, 0]) + call_from.encode().ljust(10, b'\x00')[:10]
            + call_to.encode().ljust(10, b'\x00')[:10] + struct.pack('<II', len(data), 0) + bytes(data))


def addr(call, last):
    base, _, ssid = call.partition('-')
    return bytes(ord(c) << 1 for c in base.ljust(6)) + bytes([0x60 | (int(ssid or 0) << 1) | (1 if last else 0)])


def ui(src, dest, text):
    return addr(dest, False) + addr(src, True) + b'\x03\xf0' + text


class Frame:
    def __init__(self, raw):
        self.raw = raw
        self.port, self.kind, self.pid = raw[0], chr(raw[4]), raw[6]
        self.call_from = raw[8:18].split(b'\x00')[0].decode('ascii', 'replace')
        self.call_to = raw[18:28].split(b'\x00')[0].decode('ascii', 'replace')
        self.data = raw[HDR:]

    def __repr__(self):
        return f'<{self.kind} p{self.port} {self.call_from}>{self.call_to} {self.data[:60]!r}>'


class AgwClient:
    """ an AGWPE client written from the API description (own framing, not PoPT's) """

    def __init__(self, port, chunk=4096):
        self.sock = socket.create_connection((HOST, port), 5)
        self.sock.settimeout(0.1)
        self.chunk = chunk
        self.frames = []
        self.raw = bytearray()
        self._buf = b''
        self._lock = threading.Lock()
        self._th = threading.Thread(target=self._run, daemon=True)
        self._th.start()

    def _run(self):
        while True:
            try:
                data = self.sock.recv(self.chunk)
            except socket.timeout:
                continue
            except OSError:
                return
            if not data:
                return
            with self._lock:
                self.raw += data
                self._buf += data
                while len(self._buf) >= HDR:
                    n = struct.unpack('<I', self._buf[28:32])[0]
                    if len(self._buf) < HDR + n:
                        break
                    self.frames.append(Frame(self._buf[:HDR + n]))
                    self._buf = self._buf[HDR + n:]

    def send(self, frame):
        self.sock.sendall(frame)

    def got(self, kind=None):
        with self._lock:
            return [f for f in self.frames if kind is None or f.kind == kind]

    def wait(self, kind, n=1, timeout=5.0, cond=None):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            hits = [f for f in self.got(kind) if cond is None or cond(f)]
            if len(hits) >= n:
                return hits
            time.sleep(0.02)
        return [f for f in self.got(kind) if cond is None or cond(f)]

    def ask(self, frame, kind, timeout=5.0):
        before = len(self.got(kind))
        self.send(frame)
        hits = self.wait(kind, before + 1, timeout)
        return hits[before] if len(hits) > before else None

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass
        self._th.join(2)


def start_dw(test, channels=2, extra=''):
    port = free_agw_port()
    dw = DireWolfLive(channels=channels, extra_conf=f'AGWPORT {port}\nFRACK 1\nRETRY 2\n' + extra)
    test.addCleanup(dw.close)
    if not dw.wait_for(f'Ready to accept AGW client application 0 on port {port}', 5):
        test.fail(f'Dire Wolf has no AGW port: {dw.snapshot()[-5:]}')
    return dw, port


@unittest.skipUnless(HAS_DIREWOLF, NO_DIREWOLF)
class _Live(unittest.TestCase):
    def setUp(self):
        self.dw, self.agw_port = start_dw(self)

    def client(self, **kw):
        c = AgwClient(self.agw_port, **kw)
        self.addCleanup(c.close)
        return c

    def sent_line(self, text, since=0, timeout=10.0):
        return self.dw.wait_for(text, timeout, since=since)


class TestQueries(_Live):
    def test_r_version(self):
        f = self.client().ask(agw('R'), 'R')
        self.assertIsNotNone(f, "no answer to 'R'")
        self.assertEqual(len(f.data), 8)
        major, minor = struct.unpack('<II', f.data)
        self.assertGreater(major, 0)

    def test_g_port_list_two_channels(self):
        f = self.client().ask(agw('G'), 'G')
        self.assertIsNotNone(f)
        text = f.data.rstrip(b'\x00').decode()
        fields = text.split(';')
        self.assertEqual(fields[0], '2', text)
        self.assertTrue(fields[1] and fields[2], text)
        self.assertTrue(text.endswith(';'), text)

    def test_g_parsed_by_popt(self):
        from ax25.ax25_l2.ax25AGWPE import AGWPEHandler
        f = self.client().ask(agw('G'), 'G')
        for agw_port, missing in ((1, None), (2, (2, 2))):
            handler = AGWPEHandler({'parm_agw_port': agw_port})
            with self.assertLogs(AGWLOG, level='INFO'):
                handler.decode_tnc(f.raw)
            self.assertEqual(len(handler.server_ports), 2, handler.server_ports)
            self.assertEqual(handler.port_missing, missing)

    def test_g_capabilities_both_ports(self):
        from ax25.ax25_l2.ax25AGWPE import AGWPEHandler
        c = self.client()
        for port in (0, 1):
            f = c.ask(agw('g', port=port), 'g')
            self.assertIsNotNone(f, port)
            self.assertEqual(f.port, port, 'answer on the port asked')
            self.assertEqual(len(f.data), 12)
            handler = AGWPEHandler({'parm_agw_port': port})
            with self.assertLogs(AGWLOG, level='INFO'):
                handler.decode_tnc(f.raw)
            self.assertEqual(handler.port_info['baud'], 1200)
            self.assertEqual(handler.port_info['port'], port)

    def test_x_register(self):
        c = self.client()
        f = c.ask(agw('X', call_from='MD3TST'), 'X')
        self.assertEqual((f.call_from, f.data), ('MD3TST', b'\x01'))
        c.send(agw('x', call_from='MD3TST'))
        f = c.ask(agw('X', call_from='MD3TST'), 'X')
        self.assertEqual(f.data, b'\x01', 'registered again after x')

    def test_no_answer_kinds(self):
        """k, m, x, H and an unknown kind bring no frame back (the R after them is the first answer)"""
        c = self.client()
        for kind in 'kmxHQ':
            c.send(agw(kind, call_from='MD3TST'))
        f = c.ask(agw('R'), 'R')
        self.assertIsNotNone(f)
        self.assertEqual([g.kind for g in c.got()], ['R'])


class TestUnproto(_Live):
    def test_k_raw_on_both_channels(self):
        c = self.client()
        mark = self.dw.mark()
        c.send(agw('K', port=0, data=b'\x00' + ui('MD3TST', 'MD4TST', b'raw zero')))
        c.send(agw('K', port=1, data=b'\x00' + ui('MD3TST', 'MD4TST', b'raw one')))
        self.assertTrue(self.sent_line('[0L] MD3TST>MD4TST:raw zero', mark))
        self.assertTrue(self.sent_line('[1L] MD3TST>MD4TST:raw one', mark))

    def test_k_on_a_port_that_does_not_exist(self):
        c = self.client()
        mark = self.dw.mark()
        c.send(agw('K', port=5, data=b'\x00' + ui('MD3TST', 'MD4TST', b'nowhere')))
        self.assertTrue(self.sent_line('invalid radio channel 5', mark, 5))
        self.assertIsNotNone(c.ask(agw('R'), 'R'), 'the connection goes on')
        self.assertEqual(self.dw.count('nowhere', since=mark), 0)

    def test_m_unproto(self):
        c = self.client()
        mark = self.dw.mark()
        c.send(agw('M', pid=0xF0, call_from='MD3TST', call_to='MD4TST', data=b'ui text'))
        self.assertTrue(self.sent_line('[0L] MD3TST>MD4TST:ui text', mark))

    def test_m_on_port_1(self):
        c = self.client()
        mark = self.dw.mark()
        c.send(agw('M', port=1, pid=0xF0, call_from='MD3TST', call_to='MD4TST', data=b'ui one'))
        self.assertTrue(self.sent_line('[1L] MD3TST>MD4TST:ui one', mark))

    def test_v_unproto_via(self):
        c = self.client()
        mark = self.dw.mark()
        via = bytes([2]) + b'MD5DIG'.ljust(10, b'\x00') + b'MD6DIG'.ljust(10, b'\x00')
        c.send(agw('V', pid=0xF0, call_from='MD3TST', call_to='MD4TST', data=via + b'via text'))
        self.assertTrue(self.sent_line('[0L] MD3TST>MD4TST,MD5DIG,MD6DIG:via text', mark))

    def test_monitor_echo_of_own_frames(self):
        c = self.client()
        c.send(agw('m'))
        c.send(agw('M', pid=0xF0, call_from='MD3TST', call_to='MD4TST', data=b'seen'))
        hits = c.wait('T', cond=lambda f: b'seen' in f.data)
        self.assertTrue(hits, 'no T frame for our own UI with the monitor on')
        self.assertEqual((hits[0].call_from, hits[0].call_to), ('MD3TST', 'MD4TST'))


class TestOutstanding(_Live):
    def test_y_counts_queued_frames_and_drains(self):
        c = self.client()
        frame = agw('K', data=b'\x00' + ui('MD3TST', 'MD4TST', b'x' * 100))
        c.send(frame * 20)
        f = c.ask(agw('y'), 'y')
        self.assertIsNotNone(f)
        self.assertEqual(len(f.data), 4)
        count = struct.unpack('<I', f.data)[0]
        self.assertTrue(0 < count <= 20, count)
        end = time.monotonic() + 60
        while time.monotonic() < end and count:
            time.sleep(0.5)
            count = struct.unpack('<I', c.ask(agw('y'), 'y').data)[0]
        self.assertEqual(count, 0, 'outstanding frames never went out')

    def test_y_per_port(self):
        c = self.client()
        c.send(agw('K', port=1, data=b'\x00' + ui('MD3TST', 'MD4TST', b'y' * 100)) * 10)
        f0 = c.ask(agw('y', port=0), 'y')
        f1 = c.ask(agw('y', port=1), 'y')
        self.assertEqual((f0.port, f1.port), (0, 1))
        self.assertEqual(struct.unpack('<I', f0.data)[0], 0, 'frames of port 1 counted on port 0')
        self.assertGreater(struct.unpack('<I', f1.data)[0], 0)

    def test_big_y_without_connection(self):
        f = self.client().ask(agw('Y', call_from='MD3TST', call_to='MD4TST'), 'Y')
        self.assertIsNotNone(f)
        self.assertEqual((f.call_from, f.call_to, f.data), ('MD3TST', 'MD4TST', bytes(4)))


class TestConnectAlone(_Live):
    """no station answers (no radio): the set-up ends with a 'd' after the retries (FRACK 1, RETRY 2)"""

    def test_c_retry_out(self):
        c = self.client()
        c.send(agw('X', call_from='MD3TST'))
        c.send(agw('C', call_from='MD3TST', call_to='MD4TST'))
        hits = c.wait('d', timeout=30)
        self.assertTrue(hits, "no 'd' after the connect retries")
        self.assertIn(b'DISCONNECTED', hits[0].data)
        self.assertEqual((hits[0].call_from, hits[0].call_to), ('MD4TST', 'MD3TST'), 'from = the far station')

    def test_d_ends_an_attempt(self):
        c = self.client()
        mark = self.dw.mark()
        c.send(agw('C', call_from='MD3TST', call_to='MD4TST'))
        self.assertTrue(self.sent_line('MD3TST>MD4TST:(SABM', mark))
        c.send(agw('d', call_from='MD3TST', call_to='MD4TST'))
        self.assertTrue(c.wait('d', timeout=5), "no 'd' answer to the own disconnect")

    def test_v_connect_via(self):
        c = self.client()
        mark = self.dw.mark()
        c.send(agw('v', call_from='MD3TST', call_to='MD4TST', data=bytes([1]) + b'MD5DIG'.ljust(10, b'\x00')))
        self.assertTrue(self.sent_line('MD3TST>MD4TST,MD5DIG:(SABM', mark))
        c.send(agw('d', call_from='MD3TST', call_to='MD4TST'))

    def test_c_with_pid(self):
        c = self.client()
        mark = self.dw.mark()
        c.send(agw('c', pid=0xCF, call_from='MD3TST', call_to='MD7TST'))
        self.assertTrue(self.sent_line('MD3TST>MD7TST:(SABM', mark))
        c.send(agw('d', call_from='MD3TST', call_to='MD7TST'))


class TestStream(_Live):
    def test_request_split_into_single_bytes(self):
        c = self.client()
        for b in agw('R'):
            c.send(bytes([b]))
            time.sleep(0.005)
        self.assertTrue(c.wait('R'), 'a request split over many TCP segments is not taken')

    def test_requests_glued_and_cut(self):
        c = self.client()
        stream = agw('R') + agw('G') + agw('g', port=1)
        c.send(stream[:50])
        time.sleep(0.2)
        c.send(stream[50:90])
        time.sleep(0.2)
        c.send(stream[90:])
        self.assertTrue(c.wait('g'))
        self.assertEqual([f.kind for f in c.got()], ['R', 'G', 'g'])

    def test_popt_deframer_on_one_byte_reads(self):
        from ax25.ax25_l2.ax25AGWPE import AGWPEDeframer
        c = self.client()
        c.send(agw('R') + agw('G') + agw('g') + agw('y'))
        self.assertTrue(c.wait('y'))
        time.sleep(0.2)
        raw = bytes(c.raw)
        deframer = AGWPEDeframer()
        frames = []
        for i in range(len(raw)):
            frames += deframer.feed(raw[i:i + 1])
        self.assertEqual([bytes(f) for f in frames], [f.raw for f in c.got()])

    def test_abort_mid_frame_and_reconnect(self):
        c = self.client()
        c.send(agw('X', call_from='MD3TST'))
        c.wait('X')
        c.send(agw('R')[:20])
        c.close()
        time.sleep(0.5)
        c2 = self.client()
        self.assertIsNotNone(c2.ask(agw('R'), 'R'), 'Dire Wolf takes a new client after a cut frame')
        self.assertEqual(c2.ask(agw('X', call_from='MD3TST'), 'X').data, b'\x01')

    def test_several_clients(self):
        a, b = self.client(), self.client()
        self.assertIsNotNone(a.ask(agw('R'), 'R'))
        self.assertIsNotNone(b.ask(agw('R'), 'R'))


@unittest.skipUnless(HAS_DIREWOLF, NO_DIREWOLF)
class TestPoptPortAgainstDireWolf(unittest.TestCase):
    """ the real PoPT AGWPE port (ax25Port_AGWPE_TCP) with Dire Wolf as the server """

    def setUp(self):
        self.dw, self.agw_port = start_dw(self)

    def port(self, **cfg):
        from ax25.ax25_ports.ax25Port_AGWPE_TCP import AGWPE_TCP
        from tests.device_fakes import make_port, port_cfg
        port = make_port(AGWPE_TCP, port_cfg(7, 'AGWPE-TCP', (HOST, self.agw_port), **cfg))
        self.addCleanup(port.close_device)
        return port

    def pump(self, port, cond, timeout=10.0):
        from tests.device_fakes import drain_rx
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            drain_rx(port, timeout=0.05, want=1)
            if cond():
                return True
        return cond()

    def test_start_sequence_answers_taken(self):
        port = self.port()
        self.assertTrue(self.pump(port, lambda: port.tnc_protocol.server_ports is not None
                                  and port.tnc_protocol.port_info is not None))
        self.assertEqual(len(port.tnc_protocol.server_ports), 2)

    def test_tx_on_agw_port_1(self):
        from tests.device_fakes import tx_frame
        port = self.port(parm_agw_port=1)
        self.pump(port, lambda: port.tnc_protocol.server_ports is not None)
        mark = self.dw.mark()
        port._tx_device(tx_frame(ui('MD1ABC', 'MD2XYZ', b'popt one')))
        self.assertTrue(self.dw.wait_for('[1L] MD1ABC>MD2XYZ:popt one', 10, since=mark))
        self.assertIsNone(port.tnc_protocol.port_missing)

    def test_missing_agw_port_seen(self):
        port = self.port(parm_agw_port=3)
        self.assertTrue(self.pump(port, lambda: port.tnc_protocol.port_missing is not None))
        self.assertEqual(port.tnc_protocol.port_missing, (3, 2))

    def test_flow_control_with_many_frames(self):
        from tests.device_fakes import tx_frame
        port = self.port(parm_agw_flow=True, parm_agw_outstanding=4)
        mark = self.dw.mark()
        sent, most = 0, 0
        end = time.monotonic() + 90
        while time.monotonic() < end and sent < 20:
            self.pump(port, lambda: True, timeout=0.05)
            if port._device_tx_ready():
                port._tx_device(tx_frame(ui('MD1ABC', 'MD2XYZ', b'flow %02d ' % sent + b'z' * 120)))
                sent += 1
            elif port.tnc_protocol.y_query_due():
                port.device.sendall(port.tnc_protocol.y_query())
            most = max(most, port.tnc_protocol.outstanding)
        self.assertEqual(sent, 20, 'the port stopped for good')
        self.assertTrue(port.tnc_protocol.flow, 'Dire Wolf answers y: flow control stays on')
        self.assertLessEqual(most, 4 + 1, 'more frames handed over than parm_agw_outstanding')
        self.assertTrue(self.dw.wait_for('flow 19', 60, since=mark))


@unittest.skipUnless(HAS_AIR, NO_AIR)
class TestConnectedOverTheAir(unittest.TestCase):
    """ two Dire Wolf instances on the simulated air (DireWolfNet), each with its own AGW port """

    def setUp(self):
        ports = []
        real = direwolf_live.DireWolfLive

        def with_agw(*args, **kw):
            port = free_agw_port(PORT_FIRST + 10 * len(ports) + 1)
            ports.append(port)
            kw['extra_conf'] = kw.get('extra_conf', '') + f'AGWPORT {port}\n'
            return real(*args, **kw)
        with mock.patch.object(direwolf_live, 'DireWolfLive', with_agw):
            self.net = direwolf_live.DireWolfNet(calls=('MD1DW', 'MD9DW'))
        self.addCleanup(self.net.close)
        self.a, self.b = AgwClient(ports[0]), AgwClient(ports[1])
        self.addCleanup(self.a.close)
        self.addCleanup(self.b.close)
        self.assertEqual(self.a.ask(agw('X', call_from='MD3TST'), 'X').data, b'\x01')
        self.assertEqual(self.b.ask(agw('X', call_from='MD4TST'), 'X').data, b'\x01')

    def test_connect_data_disconnect(self):
        self.a.send(agw('C', call_from='MD3TST', call_to='MD4TST'))
        ca = self.a.wait('C', timeout=30)
        cb = self.b.wait('C', timeout=5)
        self.assertTrue(ca and cb, 'no CONNECTED on both sides')
        self.assertIn(b'CONNECTED', ca[0].data)
        self.assertEqual((cb[0].call_from, cb[0].call_to), ('MD3TST', 'MD4TST'))
        self.a.send(agw('D', pid=0xF0, call_from='MD3TST', call_to='MD4TST', data=b'hello over the air\r'))
        got = self.b.wait('D', timeout=30)
        self.assertTrue(got)
        self.assertEqual(got[0].data, b'hello over the air\r')
        y = self.a.ask(agw('Y', call_from='MD3TST', call_to='MD4TST'), 'Y')
        self.assertEqual(len(y.data), 4)
        self.a.send(agw('d', call_from='MD3TST', call_to='MD4TST'))
        self.assertTrue(self.a.wait('d', timeout=30))
        self.assertTrue(self.b.wait('d', timeout=30))


if __name__ == '__main__':
    unittest.main()
