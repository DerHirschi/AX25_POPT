"""
PACSAT, R70 run on the testnet (DEV-TestBBS, 27.12.2026, TNN node and two PoPT test copies MD9PRX/MD9PRY on a
KISS port of their own, nothing on the live net; KOORDINATION R71). Replay excerpt: tests/replay_pacsat_r70_excerpt
.json.gz, the 29 different PID 0xBB/0xBD UI frames and the order of all 2898 heard, with the AX.25 command/response
and poll bits; the node call is renamed MD3TNN in the AX.25 header only.

Found by the run: TNN sends its broadcasts as AX.25 commands (poll bit set), PoPT sent its requests and broadcasts
as responses (send_UI_frame's default). Since R71 PoPT sends commands, without the poll bit (spec 3.5 / 3.6).
Not covered by the run (TestBBS report, point 5), tested here through the real link and the real port: at most
pb_req_max_per_hour requests per port in any 3600 s with several files (one file alone is held back by the gap
per key first), and PoPT's own connected session goes first for requests and broadcasts.
Example values only (calls MD<n>xxx).
"""
import gzip
import hashlib
import json
import os
import shutil
import tempfile
import random
import unittest
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from ax25.ax25_ft.pacsat import pb_frame as F
from ax25.ax25_ft.pacsat import pb_link, pb_rx, pb_tx
from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_ports.ax25Port import AX25Port

REPLAY = 'replay_pacsat_r70_excerpt.json.gz'
TNN_FILE = ('6b2d2a5f.dat', 3603, '8ac88a767fef94fec6645a8d3d774ed2ec87ddf970cb6e25923a7f6e205ba26e')
POPT_FILE = ('MD9TX.TXT', 'db910920259d044b39cc55d7806ba5d18bb9a34b0294a2c7550f9244fe975203')


def replay():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), REPLAY)
    with gzip.open(path, 'rt', encoding='utf-8') as fh:
        doc = json.load(fh)
    return [dict(f, info=bytes.fromhex(f['info'])) for f in doc['frames']], doc['order']


def cr_bits(raw: bytes):
    """ ('command' | 'response', poll bit) of an encoded AX.25 frame without digipeaters """
    kind = {(1, 0): 'command', (0, 1): 'response'}[(raw[6] >> 7, raw[13] >> 7)]
    return kind, (raw[14] >> 4) & 1


class _Handler:
    def __init__(self, port):
        self.port_manager = type('PM', (), {'ax25_ports': {0: port}})()


def real_port():
    """ an AX25Port without a device: send_UI_frame and connected_waiting are the real ones """
    p = object.__new__(AX25Port)
    p.port_id, p.port_typ = 0, 'KISSTCP'
    p._mh = mock.Mock(get_AXIP_fm_DB_MH=mock.Mock(return_value=('', 0)))
    p._unProto_buf = mock.Mock()
    p._port_cfg = dict(parm_PacLen=160, parm_baud=1200, parm_MaxFrame=3)
    p.connections = {}
    p.quiet_for = lambda: 60.0                  # nobody else on the channel
    return p


def sent_frames(port) -> list:
    """ (destination, pid, info) of every UI frame the port encoded """
    out = []
    for call in port._unProto_buf.buffer_write.call_args_list:
        frame = AX25Frame()
        frame.decode_ax25frame(bytes(call.args[0].data_bytes))
        out.append((frame.to_call.call_str, frame.pid_byte.hex, bytes(frame.payload)))
    return out


class _Conn:
    """ PoPT's own connected session on the port: data waits to be sent while to_send is not empty """
    def __init__(self):
        self.tx_buf_2send = []
        self._is_tx_buffer = lambda: False


class TestR70Capture(unittest.TestCase):

    def setUp(self):
        self.frames, self.order = replay()
        self.dir = tempfile.mkdtemp(prefix='pb_r70_')
        self.addCleanup(shutil.rmtree, self.dir, True)
        cfg = pb_rx.config_defaults()
        cfg.update(pb_rx_enabled=True, pb_rx_ports=[1])
        self.now = 1798329600.0
        self.rx = pb_rx.PacsatReceiver(self.dir, cfg_fn=lambda: cfg, now_fn=lambda: self.now,
                                       history_fn=lambda *a: None, free_fn=lambda: False,
                                       own_calls_fn=lambda: ['MD1ABC-3'])

    def of(self, src, to_qst):
        return [f for f in self.frames if f['src'] == src and F.is_qst1_str(f['dst']) == to_qst]

    def body(self, call, name):
        with open(os.path.join(self.dir, 'in', call, name), 'rb') as fh:
            return fh.read()

    def test_replay_as_heard(self):
        """ every frame of the run in its order: the TNN file and the file of PoPT's server, unchanged """
        for index in self.order:
            frame = self.frames[index]
            self.now += 0.5
            self.rx.on_frame(1, frame['src'], frame['dst'], frame['pid'], 'UI', frame['info'])
        name, size, sha = TNN_FILE
        body = self.body('MD3TNN', name)
        self.assertEqual((len(body), hashlib.sha256(body).hexdigest()), (size, sha))
        name, sha = POPT_FILE
        self.assertEqual(hashlib.sha256(self.body('MD9PRX', name)).hexdigest(), sha)
        c = self.rx.counters
        self.assertEqual((c['complete'], c['request_heard']), (2, 2))
        self.assertFalse({'crc_bad', 'crc_swapped', 'block_mode', 'pfh_bad', 'body_bad', 'conflict'} & set(c))

    def test_tnn_sends_commands(self):
        """ the reference: every TNN frame (0xBB and 0xBD to QST-1) is an AX.25 command with the poll bit """
        tnn = self.of('MD3TNN', True)
        self.assertEqual({f['pid'] for f in tnn}, {F.PID_FILE, F.PID_DIR})
        self.assertEqual({(f['cr'], f['pf']) for f in tnn}, {('command', 1)})

    def test_popt_r70_frames(self):
        """ what PoPT sent in R70: responses (fixed in R71), hole requests CC=2 with block size PACLEN 160 - 13 """
        popt = self.of('MD9PRX', True) + self.of('MD9PRX', False)
        self.assertEqual({(f['cr'], f['pf']) for f in popt}, {('response', 0)})
        requests = self.of('MD9PRX', False)
        self.assertEqual(len(requests), 2)
        for frame in requests:
            self.assertEqual((frame['dst'], frame['pid']), ('MD3TNN', F.PID_FILE))
            req, reason = F.parse_request(frame['info'])
            self.assertEqual(reason, '')
            self.assertEqual((req.cc, req.block_size), (F.CC_HOLES, 160 - 13))
            self.assertTrue(req.holes)
        heads = [f for f in self.of('MD9PRX', True) if F.parse_broadcast(f['info'])[0].offset == 0]
        self.assertTrue(heads and all(F.parse_broadcast(f['info'])[0].data[:2] == b'\xaa\x55' for f in heads))

    def test_popt_now_sends_like_tnn(self):
        """ R71: a request and a broadcast through the real link and the real port's encoder go out as AX.25
        commands like TNN's, without the poll bit (PoPT asks for no answer frame) """
        port = real_port()
        handler = _Handler(port)                # the link keeps a weak reference only
        link = pb_link.PortLink(handler)
        link.own_call = lambda port_id: 'MD9PRX'
        request = self.of('MD9PRX', False)[0]
        broadcast = self.of('MD9PRX', True)[0]
        self.assertTrue(link.send('MD3TNN', F.PID_FILE, request['info'], 0))
        self.assertTrue(link.send('QST-1', F.PID_FILE, broadcast['info'], 0))
        sent = [bytes(c.args[0].data_bytes) for c in port._unProto_buf.buffer_write.call_args_list]
        self.assertEqual(len(sent), 2)
        tnn = self.of('MD3TNN', True)[0]
        for raw in sent:
            self.assertEqual(cr_bits(raw), ('command', 0))
            self.assertEqual(cr_bits(raw)[0], tnn['cr'])
        again = AX25Frame()
        again.decode_ax25frame(sent[0])
        self.assertEqual((again.pid_byte.hex, bytes(again.payload)), (F.PID_FILE, request['info']))



class TestNotCoveredByTheRun(unittest.TestCase):
    """ TestBBS report point 5: the hourly limit with several files, PoPT's own connected session """

    def setUp(self):
        try:
            from tests import pacsat_ref as ref
        except ImportError:
            import pacsat_ref as ref
        self.ref = ref
        self.dir = tempfile.mkdtemp(prefix='pb_r70g_')
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.now = 1798329600.0
        self.port = real_port()
        self.handler = _Handler(self.port)           # the link keeps a weak reference only
        self.link = pb_link.PortLink(self.handler, rng=random.Random(3))
        self.link.own_call = lambda port_id: 'MD9PRX'

    def receiver(self):
        cfg = dict(pb_rx_enabled=True, pb_rx_ports=['0'], pb_req_enabled=True, pb_req_ports=['0'])
        return pb_rx.PacsatReceiver(os.path.join(self.dir, 'rx'), cfg_fn=lambda: cfg, now_fn=lambda: self.now,
                                    history_fn=lambda *a: None, free_fn=lambda: False,
                                    own_calls_fn=lambda: ['MD9PRX'], link=self.link)

    def feed_with_hole(self, rx, file_id):
        data = self.ref.build_file(bytes(range(256)) * 8, [(0x26, b'f%d.bin' % file_id)], file_number=file_id)
        for off in range(0, len(data), 100):
            if off != 1000:                         # this piece never comes: the key asks again and again
                rx.on_frame('0', 'MD3TNN', 'QST-1', 0xBB, 'UI', self.ref.encode_broadcast(file_id, 0, off,
                                                                                           data[off:off + 100]))

    def run_for(self, obj, seconds):
        for _ in range(int(seconds)):
            self.now += 1
            obj.housekeeping()

    def requests(self):
        return [f for f in sent_frames(self.port) if f[0] == 'MD3TNN' and f[1] == F.PID_FILE]

    def test_at_most_6_requests_per_hour_with_several_files(self):
        rx = self.receiver()
        times = []
        sent = 0
        for file_id in range(1, 9):                 # 8 keys with a hole: without the limit 8 at once
            self.feed_with_hole(rx, file_id)
        for _ in range(3 * 3600):
            self.now += 1
            rx.housekeeping()
            if len(self.requests()) > sent:
                times += [self.now] * (len(self.requests()) - sent)
                sent = len(self.requests())
        self.assertGreater(len(times), 6, 'the limit is per hour, not for ever')
        for i in range(len(times) - 6):
            self.assertGreaterEqual(times[i + 6] - times[i], 3600, (i, times))
        self.assertGreater(rx.counters.get('req_hour_limit', 0), 0)
        # counted once per plan that waits at the limit, not on every tick (R72: thousands before)
        self.assertLessEqual(rx.counters['req_hour_limit'], 8 * 3)
        self.assertEqual(len({info[1:5] for _d, _p, info in self.requests()[:6]}), 6, 'six different files')

    def test_own_session_first_for_requests(self):
        rx = self.receiver()
        conn = _Conn()
        conn.tx_buf_2send.append(b'connected data')
        self.port.connections = {1: conn}
        self.feed_with_hole(rx, 1)
        self.run_for(rx, 900)
        self.assertEqual(self.requests(), [], 'nothing while PoPT\'s own session has data waiting')
        conn.tx_buf_2send.clear()
        self.run_for(rx, 5)
        self.assertEqual(len(self.requests()), 1)

    def test_own_session_first_for_broadcasts(self):
        root = os.path.join(self.dir, 'tx')
        os.makedirs(os.path.join(root, 'out'))
        with open(os.path.join(root, 'out', 'MD9TX.TXT'), 'wb') as fh:
            fh.write(b'MD9TX Zeile 01: Testdaten.\r\n' * 40)
        srv = pb_tx.PacsatServer(root, cfg_fn=lambda: dict(pb_tx_enabled=True, pb_tx_ports=['0']),
                                 now_fn=lambda: self.now, link=self.link, own_calls=lambda: ['MD9PRX'])
        conn = _Conn()
        conn.tx_buf_2send.append(b'connected data')
        self.port.connections = {1: conn}
        self.run_for(srv, 600)
        self.assertEqual(sent_frames(self.port), [], 'no broadcast while PoPT\'s own session has data waiting')
        conn.tx_buf_2send.clear()
        self.run_for(srv, 60)
        frames = sent_frames(self.port)
        self.assertTrue(frames)
        self.assertEqual({(d, p) for d, p, _i in frames}, {('QST-1', F.PID_FILE)})


if __name__ == '__main__':
    unittest.main()
