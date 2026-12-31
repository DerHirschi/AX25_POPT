"""B1 replay (Koordination 22.12.): in the anonymised 3 h AXIP capture the TNN node MD001Q calls the neighbour
MD022, which never answers, with 267 SABM (89 bursts of 3, every ~122 s, without end). PoPT in the same
situation: at most link_max_sabm SABM per try (the AX.25 side asks the engine) and a growing pause
(link_tries_fast, link_pause_max; R42: on AXIP at most 300 s, so a way back is seen after 5 min at the
latest, TNN ~2 min). The neighbour's own frames of the capture (none) are fed as 'heard'.
Fixture: tests/routing_capture/dead_neighbour_sabm.json (SABM times only). With POPT_TEST_CORPUS (folder
or file) the fixture is checked against the full capture as well."""
import glob
import json
import os
import unittest
from types import SimpleNamespace
from unittest import mock

from core.routing import link_manager as LM
from tests.test_routing_sim import make_engine, WIRE, ENGINES

HERE = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(HERE, 'routing_capture', 'dead_neighbour_sabm.json'), encoding='utf-8') as _f:
    FIX = json.load(_f)
NBR = FIX['neighbour']


def corpus_path():
    path = os.environ.get('POPT_TEST_CORPUS', '') or os.environ.get('POPT_FUNK_TEST_CORPUS', '')  # suite.sh: POPT_FUNK_*
    if os.path.isdir(path):
        found = sorted(glob.glob(os.path.join(path, '*_anon_3h*.jsonl.gz')))
        return found[0] if found else ''
    return path if os.path.isfile(path) else ''


class Clock:
    def __init__(self):
        self.now = 1_000_000.0

    def __call__(self):
        return self.now


class TestCaptureFacts(unittest.TestCase):
    """What TNN does (the fixture): the reference for B1."""

    def test_tnn_calls_without_end(self):
        sabm = FIX['sabm']
        self.assertEqual(len(sabm), 267)
        self.assertEqual(FIX['frames_from_neighbour'], [])
        bursts, cur = [], [sabm[0]]
        for a, b in zip(sabm, sabm[1:]):
            if b - a > 10:
                bursts.append(cur)
                cur = [b]
            else:
                cur.append(b)
        bursts.append(cur)
        self.assertEqual(len(bursts), 89)
        self.assertEqual({len(b) for b in bursts}, {3})
        gaps = [round(bursts[i + 1][0] - bursts[i][-1]) for i in range(len(bursts) - 1)]
        self.assertTrue(all(115 <= g <= 130 for g in gaps), gaps)      # no backoff: ~122 s to the end
        self.assertGreater(sabm[-1], FIX['duration'] - 200)            # still calling at the end

    @unittest.skipUnless(corpus_path(), 'POPT_TEST_CORPUS not set (full capture)')
    def test_fixture_matches_full_capture(self):
        import gzip
        sabm, heard = 0, 0
        with gzip.open(corpus_path(), 'rt') as f:
            for line in f:
                rec = json.loads(line)
                raw = bytes.fromhex(rec['hex'])[:-2]
                dest = ''.join(chr(b >> 1) for b in raw[:6]).strip()
                src = ''.join(chr(b >> 1) for b in raw[7:13]).strip()
                ctl = raw[14] if raw[13] & 1 else None
                if rec['dir'] == 'tx' and dest == NBR and src == FIX['node'] and ctl is not None and ctl & 0xEF == 0x2F:
                    sabm += 1
                heard += src == NBR
        self.assertEqual((sabm, heard), (len(FIX['sabm']), len(FIX['frames_from_neighbour'])))


class TestPoptSameSituation(unittest.TestCase):
    """PoPT as MD001Q with a configured INP link to the dead neighbour, for the length of the capture."""

    def setUp(self):
        WIRE.clear()
        ENGINES.clear()
        self.e = make_engine(FIX['node'], 'A001Q', [])
        routing = dict(links=[dict(call=NBR, typ='I', port_id=0, enabled=True)])
        self.e.db.set_peers(self.e.links.build_peers(routing))
        self.e.refresh_claim_map()
        self.peer = self.e.db.find_peer(NBR, 0)
        self.e.port_typ = lambda port_id: 'AXIP'          # the capture is an AXIP link
        self.clock = Clock()
        patcher = mock.patch.object(LM.time, 'time', self.clock)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _replay(self):
        """Tries (times relative to the start) over the capture; the neighbour's frames end a pause."""
        start, tries, pauses = self.clock.now, [], []
        heard = list(FIX['frames_from_neighbour'])
        while self.clock.now - start <= FIX['duration']:
            while heard and heard[0] <= self.clock.now - start:
                heard.pop(0)
                self.e.links.heard(self.peer, 'capture')
            self.e.links.tick()
            while self.e.links._requests:
                action, peer = self.e.links._requests.popleft()
                if action == 'connect':
                    tries.append(self.clock.now - start)
                    pauses.append(peer.next_connect - self.clock.now)
                    # the AX.25 side ends the try after link_max_sabm SABM without answer: 'failed'
                    peer.set_link_state('down')
            self.clock.now += 1
        return tries, pauses

    def test_sabm_per_try_is_limited(self):
        outgoing = SimpleNamespace(is_incoming_conn=False, l3_link=self.e)
        self.assertEqual(self.e.link_max_sabm(outgoing), 3)

    def test_far_fewer_sabm_than_tnn(self):
        tries, pauses = self._replay()
        sabm = len(tries) * self.e.link_max_sabm(SimpleNamespace(is_incoming_conn=False, l3_link=self.e))
        # tries at 0, 30, 90, 210, 450 s, then every 300 s (AXIP)
        self.assertEqual(len(tries), 40)
        self.assertEqual(sabm, 120)
        self.assertLess(sabm * 2, len(FIX['sabm']))                    # TNN: 267 in the same 3 h
        self.assertEqual(pauses, sorted(pauses))                       # the pause only grows
        self.assertEqual(max(pauses), 300)                             # a way back is seen after 5 min at most
        last_hour = [t for t in tries if t > FIX['duration'] - 3600]
        self.assertLessEqual(len(last_hour) * 3, 36)                   # TNN: about 88 SABM in the last hour

    def test_frame_of_the_neighbour_would_end_the_pause(self):
        """The capture has none; a frame in the middle would bring the next try at once."""
        with mock.patch.dict(FIX, frames_from_neighbour=[5000.0]):
            tries, _p = self._replay()
        self.assertIn(5000, [round(t) for t in tries])
        self.assertEqual(FIX['frames_from_neighbour'], [])


if __name__ == '__main__':
    unittest.main()
