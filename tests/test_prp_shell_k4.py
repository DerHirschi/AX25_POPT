"""
PRIO 104 K4: shell output throttle by the port of the connection (prp/prp_shell/rate.py, ShellServer._collect).
"""
import json
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order, circular imports in PoPT)
from ax25.ax25_ports.port_group import estimate_airtime
from prp.prp_shell import rate, sig
from prp.prp_shell import server as srv


def _port(baud=1200, typ='KISSSER'):
    return SimpleNamespace(port_typ=typ, _port_cfg={'parm_baud': baud})


class PlanTest(unittest.TestCase):
    def test_radio_ports(self):
        # 30 % (default): 1200 Bd = 150 B/s -> 45 B/s, 180 B on air per answer (4 s)
        chunk, pause = rate.plan(_port(1200), 30)
        self.assertEqual(chunk, 180)
        # pause = air time incl. TXD 300 ms and tail 150 ms (NIT-1) / share
        self.assertAlmostEqual(pause(180), estimate_airtime(180, 1200, 300, 150) / 0.3)
        self.assertEqual(rate.plan(_port(9600), 50)[0], 2400)                 # plan §3 table, 50 %
        self.assertEqual(rate.plan(_port(200), 30)[0], rate.CHUNK_MIN)        # 30 B -> at least 32

    def test_share_clamped(self):
        self.assertEqual(rate.plan(_port(1200), 90)[0], rate.plan(_port(1200), 50)[0])
        self.assertEqual(rate.plan(_port(1200), 1)[0], rate.plan(_port(1200), 10)[0])
        self.assertAlmostEqual(rate.plan(_port(1200), 90)[1](100), rate.plan(_port(1200), 50)[1](100))

    def test_net_ports(self):
        for typ in ('AXIP', 'TELNET', 'INTERN'):
            chunk, pause = rate.plan(_port(typ=typ), 30)
            self.assertEqual((chunk, pause(4096)), (4096, 2.0))

    def test_unknown_port_slowest_logged(self):
        slow = rate.plan(_port(rate.FALLBACK_BAUD), 30)
        for port in (None, SimpleNamespace(port_typ='KISSSER', _port_cfg={}), _port('x'), _port(0)):
            with mock.patch.object(rate, 'log_throttled') as log:
                chunk, pause = rate.plan(port, 30)
            self.assertEqual(chunk, slow[0])
            self.assertGreaterEqual(pause(100), slow[1](100))
            self.assertTrue(log.called, port)

    def test_port_of(self):
        port = _port()
        self.assertIs(rate.port_of(SimpleNamespace(connection=SimpleNamespace(own_port=port))), port)
        self.assertIsNone(rate.port_of(SimpleNamespace()))


class _Session:
    def __init__(self, data):
        self.buf, self.ended = bytearray(data), ''

    def peek(self, n):
        return bytes(self.buf[:n])

    def take(self, n):
        data = bytes(self.buf[:n])
        del self.buf[:n]
        return data, bool(self.buf), 0

    def buffered(self):
        return len(self.buf)


class PacingTest(unittest.TestCase):
    def setUp(self):
        from tests import prp_shell_fake_sec
        prp_shell_fake_sec.use(self)

    def _run(self, data, answers=2):
        clock = [100.0]

        def sleep(s):
            clock[0] += s

        session = _Session(data)
        admin = SimpleNamespace(prp_root=SimpleNamespace(connection=SimpleNamespace(own_port=_port(1200))))
        server = srv.ShellServer(admin, cfg_getter=lambda: {'admin_shell_rate_pct': 30}, clock=lambda: clock[0])
        sent = []
        signer = sig.ShellSigner(bytes(32), 'server')
        answer = server._signed_reply(signer, srv.OPS['poll'], 1, lambda body: sent.append((clock[0], body)))
        with mock.patch.object(srv.time, 'sleep', side_effect=sleep):
            for _ in range(answers):
                server._collect(session, answer)
        return sent

    def test_answers_keep_the_share(self):
        """ text: one answer <= chunk on air, the next waits its air time / share """
        sent = self._run(b'x' * 1000)
        (t1, a1), (t2, a2) = sent
        on_air = len(json.dumps(a1, separators=(',', ':')).encode()) + srv.FRAME_OVERHEAD
        self.assertLessEqual(on_air, 180)
        self.assertTrue(a1['more'] and a1['d'])
        self.assertGreaterEqual(t2 - t1, estimate_airtime(on_air, 1200, 300, 150) / 0.3 - 0.11)

    def test_binary_output_counts_encoded(self):
        """ SECURITY>PRP-32 SOLL-1: binary output (escapes up to 6x) - the encoded answer fits the chunk and the
        pause matches what went on air """
        sent = self._run(bytes(range(32)) * 40, answers=3)
        for (t1, a1), (t2, _a2) in zip(sent, sent[1:]):
            on_air = len(json.dumps(a1, separators=(',', ':')).encode()) + srv.FRAME_OVERHEAD
            self.assertLessEqual(on_air, 180)
            self.assertTrue(a1['d'])                                          # progress
            self.assertGreaterEqual(t2 - t1, estimate_airtime(on_air, 1200, 300, 150) / 0.3 - 0.11)

    def test_slow_port_still_moves(self):
        """ 200 Bd: chunk smaller than the answer around the output - still OUT_MIN bytes per answer, the pause
        follows the larger answer """
        clock = [0.0]
        session = _Session(b'y' * 100)
        admin = SimpleNamespace(prp_root=SimpleNamespace(connection=SimpleNamespace(own_port=_port(200))))
        server = srv.ShellServer(admin, cfg_getter=lambda: {'admin_shell_rate_pct': 30}, clock=lambda: clock[0])
        body = server._fit(session, rate.plan(_port(200), 30)[0])
        self.assertEqual(len(body['d']), srv.OUT_MIN)

    def test_no_split_utf8(self):
        """ SECURITY>PRP-34 NIT: a cut inside a character waits for the next answer """
        self.assertEqual(srv.utf8_cut('aä'.encode()[:2]), 1)
        self.assertEqual(srv.utf8_cut('aä'.encode()), 3)
        self.assertEqual(srv.utf8_cut('a€'.encode()[:3]), 1)
        self.assertEqual(srv.utf8_cut(b'abc'), 3)
        self.assertEqual(srv.utf8_cut(b'\xff\xfe'), 2)                      # not UTF-8: as it is
        session = _Session('ä'.encode() * 100)
        out = ''
        while session.buf:
            out += srv.ShellServer._fit(session, 120)['d']
        self.assertEqual(out, 'ä' * 100)

    def test_collect_error_frees(self):
        admin = SimpleNamespace(prp_root=SimpleNamespace())
        server = srv.ShellServer(admin, cfg_getter=lambda: {})
        server._busy = True
        session = mock.Mock(ended='')
        session.peek.side_effect = RuntimeError('x')
        with mock.patch.object(srv, 'log_throttled') as log, mock.patch.object(srv.rate, 'log_throttled'):
            server._collect(session, lambda body: None)
        self.assertTrue(log.called)
        self.assertFalse(server._busy)


if __name__ == '__main__':
    unittest.main()
