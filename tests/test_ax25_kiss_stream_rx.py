"""
Round X3 (finding K1/K6 of DEV-AX25/berichte/BERICHT_AX25_ANALYSE.md): the KISS-TCP, KISS serial and
AGWPE-TCP ports split the byte stream into frames. Before, one read was taken as one frame: two
frames in one TCP segment came back as one (the second one inside the payload), a frame split
over two segments was lost.
No device is opened: socket/serial objects are fakes; _rx() is called like the port loop does.
"""
import logging
import socket
import unittest
from unittest import mock

import cli  # noqa: import order (circular imports in PoPT)
from ax25.ax25_l2.ax25AGWPE import AGWPEHandler, AGWPEDeframer
from ax25.ax25_l2.ax25Kiss import Kiss, FEND
from ax25.ax25_ports import ax25Port_AGWPE_TCP as agwpe_mod, ax25Port_KISS as kiss_mod
from ax25.ax25_ports.ax25Port_AGWPE_TCP import AGWPE_TCP
from ax25.ax25_ports.ax25Port_KISS import KissTCP, KISSSerial
from collections import deque

AX25 = bytes(ord(c) << 1 for c in 'MD1ABC') + b'\xe0' + bytes(ord(c) << 1 for c in 'MD2XYZ') + b'\x6b\x3f'
AX25_I = AX25[:-1] + b'\x00\xf0' + b'hallo \xc0\xdb welt'


_PATCHERS = []


def setUpModule():
    logging.disable(logging.WARNING)
    # R29: the TCP drivers wait with select() (wait_readable) before recv(); FakeSocket has no fileno: always
    # 'readable', its recv() raises socket.timeout when nothing is left, like before
    for mod in (kiss_mod, agwpe_mod):
        patcher = mock.patch.object(mod, 'wait_readable', lambda sock, timeout=None: True)
        patcher.start()
        _PATCHERS.append(patcher)


def tearDownModule():
    while _PATCHERS:
        _PATCHERS.pop().stop()
    logging.disable(logging.NOTSET)


class FakeSocket:
    """ recv() hands out the prepared chunks, then socket.timeout like the real port socket """
    def __init__(self, chunks):
        self.chunks = list(chunks)

    def recv(self, n):
        if not self.chunks:
            raise socket.timeout
        chunk = self.chunks.pop(0)
        assert len(chunk) <= n
        return chunk


class FakeSerial:
    """ in_waiting = bytes of the current chunk; read() returns b'' (timeout) when nothing is left """
    def __init__(self, chunks):
        self.chunks = list(chunks)
        self.reads = []

    @property
    def in_waiting(self):
        return len(self.chunks[0]) if self.chunks else 0

    def read(self, n=1):
        self.reads.append(n)
        if not self.chunks:
            return b''
        chunk = self.chunks[0]
        data, rest = chunk[:n], chunk[n:]
        if rest:
            self.chunks[0] = rest
        else:
            self.chunks.pop(0)
        return data


def _port(cls, device, cfg=None):
    port = object.__new__(cls)
    port.port_id = 0
    port._logTag = ''
    port._port_param = ('192.0.2.1', 10093)
    port._port_cfg = dict(cfg or {})
    port.device = device
    port.device_is_running = True
    port._loop_is_running = True
    if cls is AGWPE_TCP:
        port.tnc_protocol = AGWPEHandler({})
        port._agw_deframer = AGWPEDeframer()
        port._agw_rx_queue = deque()
    else:
        port.tnc_protocol = Kiss(port._port_cfg)
        port._init_kiss_rx()
    return port


def _drain(port, calls=50):
    res = []
    for _ in range(calls):
        buf = port._rx()
        if buf is not None:
            res.append((buf.raw_data, buf.tnc_channel))
    return res


class TestKissTcpStream(unittest.TestCase):
    def setUp(self):
        k = Kiss({})
        self.f1 = k.encode_tnc(AX25)
        self.f2 = k.encode_tnc(AX25_I, 2)

    def test_two_frames_in_one_segment(self):
        port = _port(KissTCP, FakeSocket([self.f1 + self.f2]))
        self.assertEqual(_drain(port), [(AX25, 0), (AX25_I, 2)])

    def test_frame_split_over_segments(self):
        stream = self.f1 + FEND + self.f2 + self.f1
        for cut in (1, 2, 3, 7, 20, len(self.f1) + 1):
            chunks = [stream[i:i + cut] for i in range(0, len(stream), cut)]
            port = _port(KissTCP, FakeSocket(chunks))
            self.assertEqual(_drain(port, calls=len(chunks) + 5), [(AX25, 0), (AX25_I, 2), (AX25, 0)], cut)

    def test_k2_double_fend_on_segment_border(self):
        port = _port(KissTCP, FakeSocket([self.f1, FEND + self.f2[1:]]))
        self.assertEqual(_drain(port), [(AX25, 0), (AX25_I, 2)])
        self.assertFalse(port.tnc_protocol._is_smack)

    def test_kiss_frame_field_holds_one_frame(self):
        port = _port(KissTCP, FakeSocket([self.f1 + self.f2]))
        self.assertEqual(port._rx().kiss_frame, self.f1)
        self.assertEqual(port._rx().kiss_frame, self.f2)

    def test_reinit_drops_rest_of_old_stream(self):
        port = _port(KissTCP, FakeSocket([self.f1[:10]]))
        self.assertIsNone(port._rx())
        port._reset_kiss_rx()
        port.device = FakeSocket([self.f1[10:] + self.f2])
        self.assertEqual(_drain(port), [(AX25_I, 2)])


class TestKissSerialStream(unittest.TestCase):
    def test_reads_what_is_waiting(self):
        k = Kiss({})
        f1, f2 = k.encode_tnc(AX25), k.encode_tnc(AX25_I)
        dev = FakeSerial([f1 + f2[:5], f2[5:]])
        port = _port(KISSSerial, dev)
        self.assertEqual(_drain(port, 5), [(AX25, 0), (AX25_I, 0)])
        self.assertEqual(dev.reads[:2], [len(f1) + 5, len(f2) - 5])     # K6: no byte-wise reads any more

    def test_banner_text_is_no_frame(self):
        k = Kiss({})
        port = _port(KISSSerial, FakeSerial([b'cmd:KISS ON\r\n' + k.encode_tnc(AX25)]))
        self.assertEqual(_drain(port, 3), [(AX25, 0)])


class TestAgwpeStream(unittest.TestCase):
    def test_stream(self):
        raw = AGWPEHandler({}).encode_tnc(AX25)
        stream = raw * 3
        port = _port(AGWPE_TCP, FakeSocket([stream[:50], stream[50:90], stream[90:]]))
        self.assertEqual(_drain(port), [(AX25, 0)] * 3)


if __name__ == '__main__':
    unittest.main()
