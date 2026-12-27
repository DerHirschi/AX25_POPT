"""
PACSAT end to end, PoPT <-> PoPT (R72, [PB-24]): the own server (pb_tx) and the own receiver with hole requests
(pb_rx + pb_req) on one virtual channel that loses frames of the server. The server interleaves its files piece by
piece, so the receiver hears a piece of every file every few seconds; before R72 those held bytes kept each key
from going idle and no request was ever sent (a lost piece waited a whole rotation).

Virtual clock, no port, nothing on the air. Calls MD<n>xxx.
"""
import hashlib
import os
import random
import shutil
import tempfile
import unittest

from ax25.ax25_ft.pacsat import pb_rx, pb_tx

SERVER, LISTENER = 'MD1SRV', 'MD2RCV'


class InterleavedServerTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix='popt_pbe2e_')
        self.addCleanup(shutil.rmtree, self.root, True)

    def run_channel(self, req: bool, loss: float, nfiles: int = 3, size: int = 4000, seconds: int = 9000,
                    seed: int = 1):
        """ -> (second when every file is in the quarantine or None, requests sent, receiver counters) """
        now = [1_000_000.0]
        clock = lambda: now[0]      # noqa: E731
        srv_root = os.path.join(self.root, 'srv%d_%d' % (req, seed))
        rcv_root = os.path.join(self.root, 'rcv%d_%d' % (req, seed))
        out = os.path.join(srv_root, 'ft_pacsat', 'out')
        os.makedirs(out)
        want = set()
        rnd = random.Random(seed)
        for n in range(nfiles):
            body = bytes(rnd.getrandbits(8) for _ in range(size))
            want.add(hashlib.sha256(body).hexdigest())
            path = os.path.join(out, 'md1file%d.bin' % n)
            with open(path, 'wb') as fh:
                fh.write(body)
            os.utime(path, (1000 + n, 1000 + n))
        air = []
        srv = pb_tx.make_server(dict(pb_tx_enabled=True, pb_tx_ports=['0']), clock,
                                lambda dest, pid, info, port, digis: air.append((SERVER, dest, pid, info)),
                                srv_root, mycall=SERVER, paclen={'0': 128}, baud={'0': 1200})
        rcv = pb_rx.make_receiver(dict(pb_rx_enabled=True, pb_rx_ports=['0'], pb_req_enabled=req,
                                       pb_req_ports=['0']), clock,
                                  lambda dest, pid, info, port, digis: air.append((LISTENER, dest, pid, info)),
                                  rcv_root, mycall=LISTENER, paclen={'0': 128}, rng=random.Random(seed))
        lossy = random.Random(seed + 7)
        requests = 0
        quarantine = os.path.join(rcv_root, 'ft_pacsat', 'in')
        for sec in range(seconds):
            now[0] += 1
            srv.housekeeping()
            rcv.housekeeping()
            while air:
                src, dest, pid, info = air.pop(0)
                if src == SERVER:
                    if lossy.random() >= loss:
                        rcv.feed(src, dest, pid, info)
                else:
                    requests += 1
                    srv.feed(src, dest, pid, info)
            if sec % 10 == 0 and self.got(quarantine) == want:
                return sec, requests, rcv.counters()
        return None, requests, rcv.counters()

    @staticmethod
    def got(folder: str) -> set:
        out = set()
        for base, _dirs, files in os.walk(folder):
            for name in files:
                if name.endswith('.bin'):
                    with open(os.path.join(base, name), 'rb') as fh:
                        out.add(hashlib.sha256(fh.read()).hexdigest())
        return out

    def test_requests_against_an_interleaving_server(self):
        for seed in (1, 3):
            with self.subTest(seed=seed):
                done, requests, counters = self.run_channel(req=True, loss=0.3, seed=seed)
                self.assertIsNotNone(done, counters)
                # before R72 at most 1 request went out here (held bytes kept every key from going idle)
                self.assertGreaterEqual(requests, 3, 'the receiver asked for its holes')
                self.assertEqual(counters.get('req_sent', 0), requests)
                slow, slow_requests, _counters = self.run_channel(req=False, loss=0.3, seed=seed)
                self.assertEqual(slow_requests, 0)
                self.assertTrue(slow is None or done < slow, (done, slow))


if __name__ == '__main__':
    unittest.main()
