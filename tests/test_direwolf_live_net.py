"""
R41: the test helper DireWolfNet (tests/direwolf_live.py): several Dire Wolf instances on one simulated
radio channel, no sound card, no radio. For DEV-AX25's timer tests (T1/T2 with real sending time at 1200 Bd)
and paths over a digipeater. Integration test, skipped without Dire Wolf/ALSA.
"""
import socket
import threading
import time
import unittest

from tests.direwolf_live import DireWolfNet, HAS_AIR, NO_AIR, HOST


def addr(call: str, last: bool, h_bit: bool = False) -> bytes:
    base, _, ssid = call.partition('-')
    return (bytes(ord(c) << 1 for c in base.ljust(6))
            + bytes([0x60 | (0x80 if h_bit else 0) | (int(ssid or 0) << 1) | (0x01 if last else 0)]))


def ui_frame(dest: str, src: str, text: bytes, via: tuple = ()) -> bytes:
    calls = [addr(dest, False), addr(src, not via)]
    calls += [addr(v, i == len(via) - 1) for i, v in enumerate(via)]
    return b''.join(calls) + b'\x03\xf0' + text


def kiss_escape(data: bytes) -> bytes:
    return bytes(data).replace(b'\xdb', b'\xdb\xdd').replace(b'\xc0', b'\xdb\xdc')


def kiss_unescape(data: bytes) -> bytes:
    return bytes(data).replace(b'\xdb\xdc', b'\xc0').replace(b'\xdb\xdd', b'\xdb')


class KissClient:
    """ KISS TCP client of one instance: frames it gets, with arrival time """
    def __init__(self, port: int):
        self.sock = socket.create_connection((HOST, port), 5)
        self.sock.settimeout(0.2)
        self.got = []
        self._buf = b''
        self._th = threading.Thread(target=self._run, name='kiss-client', daemon=True)
        self._th.start()

    def _run(self):
        while True:
            try:
                data = self.sock.recv(4096)
            except socket.timeout:
                continue
            except OSError:
                return
            if not data:
                return
            self._buf += data
            parts = self._buf.split(b'\xc0')
            self._buf = parts.pop()
            for part in parts:
                if len(part) > 1 and part[0] & 0x0F == 0:
                    self.got.append((time.monotonic(), kiss_unescape(part[1:])))

    def send(self, frame: bytes):
        self.sock.sendall(b'\xc0\x00' + kiss_escape(frame) + b'\xc0')

    def wait(self, text: bytes, n: int = 1, timeout: float = 15.0) -> list:
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            hits = [g for g in list(self.got) if text in g[1]]
            if len(hits) >= n:
                return hits
            time.sleep(0.02)
        return [g for g in list(self.got) if text in g[1]]

    def close(self):
        self.sock.close()
        self._th.join(2)


@unittest.skipUnless(HAS_AIR, NO_AIR)
class TestDireWolfNet(unittest.TestCase):
    def clients(self, net):
        res = [KissClient(dw.kiss_port) for dw in net.dw]
        for c in res:
            self.addCleanup(c.close)
        return res

    def test_two_stations_both_ways(self):
        net = DireWolfNet(calls=('MD1DW', 'MD2DW'))
        self.addCleanup(net.close)
        a, b = self.clients(net)
        a.send(ui_frame('MD2TST', 'MD1TST', b'a to b'))
        self.assertTrue(b.wait(b'a to b'))
        b.send(ui_frame('MD1TST', 'MD2TST', b'b to a'))
        self.assertTrue(a.wait(b'b to a'))
        self.assertEqual(a.wait(b'a to b', timeout=0.5), [])    # nobody hears himself

    def test_sending_takes_real_time(self):
        """ 200 bytes at 1200 Bd take > 1.3 s on the air: the time is real, not a burst """
        net = DireWolfNet(calls=('MD1DW', 'MD2DW'))
        self.addCleanup(net.close)
        a, b = self.clients(net)
        a.send(ui_frame('MD2TST', 'MD1TST', b'warm up'))
        b.wait(b'warm up')
        t0 = time.monotonic()
        a.send(ui_frame('MD2TST', 'MD1TST', b'x' * 200))
        hits = b.wait(b'x' * 200)
        self.assertTrue(hits)
        self.assertGreater(hits[0][0] - t0, 1.3)

    def test_connected_mode_digipeater(self):
        """ SABM via the digi (CDIGIPEAT; DIGIPEAT alone repeats only UI frames, found by DEV-AX25) """
        net = DireWolfNet(calls=('MD1DW', 'MD9DW', 'MD2DW'), digi=(1,))
        self.addCleanup(net.close)
        a, _digi, c = self.clients(net)
        sabm = addr('MD2TST', False, h_bit=True) + addr('MD1TST', False) + addr('MD9DW', True) + b'\x3f'
        a.send(sabm)
        hits = c.wait(sabm[:14], n=2)
        self.assertEqual(len(hits), 2, (c.got, net.dw[1].snapshot()[-8:]))     # direct and digipeated
        self.assertEqual(sorted(bool(frame[20] & 0x80) for _t, frame in hits), [False, True])
        self.assertTrue(all(frame[21] == 0x3F for _t, frame in hits))

    def test_binary_data_is_escaped(self):
        """ frames with 0xC0/0xDB in them go through KISS escaped and come back whole """
        net = DireWolfNet(calls=('MD1DW', 'MD2DW'))
        self.addCleanup(net.close)
        a, b = self.clients(net)
        text = b'bin\xc0\xdb\xdb\xdc\xc0\xdd end'
        a.send(ui_frame('MD2TST', 'MD1TST', text))
        hits = b.wait(text)
        self.assertTrue(hits, b.got)
        self.assertTrue(hits[0][1].endswith(b'\x03\xf0' + text))

    def test_digipeater(self):
        net = DireWolfNet(calls=('MD1DW', 'MD9DW', 'MD2DW'), digi=(1,))
        self.addCleanup(net.close)
        a, _digi, c = self.clients(net)
        a.send(ui_frame('MD2TST', 'MD1TST', b'via digi', via=('MD9DW',)))
        hits = c.wait(b'via digi', n=2)
        self.assertEqual(len(hits), 2, c.got)                  # heard direct and digipeated
        h_bits = sorted(bool(frame[20] & 0x80) for _t, frame in hits)
        self.assertEqual(h_bits, [False, True])


if __name__ == '__main__':
    unittest.main()
