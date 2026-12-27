"""
PACSAT, R70 run on the testnet (DEV-TestBBS, 27.12.2026, TNN node and two PoPT test copies MD9PRX/MD9PRY on a
KISS port of their own, nothing on the live net; KOORDINATION R71). Replay excerpt: tests/replay_pacsat_r70_excerpt
.json.gz, the 29 different PID 0xBB/0xBD UI frames and the order of all 2898 heard, with the AX.25 command/response
and poll bits; the node call is renamed MD3TNN in the AX.25 header only.

Found by the run: TNN sends its broadcasts as AX.25 commands (poll bit set), PoPT sent its requests and broadcasts
as responses (send_UI_frame's default). Since R71 PoPT sends commands, without the poll bit (spec 3.5 / 3.6).
Example values only (calls MD<n>xxx).
"""
import gzip
import hashlib
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from ax25.ax25_ft.pacsat import pb_frame as F
from ax25.ax25_ft.pacsat import pb_link, pb_rx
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



if __name__ == '__main__':
    unittest.main()
