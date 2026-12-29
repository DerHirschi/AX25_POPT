"""
PRIO 178 (KOORDINATION>CORE-213): AXUDP lines through PoPT's real layer 2 (tests/replay/l2_node.ReplayNode).
Checked: no ERROR log line and no exception on the receive path, the link table bounded, every link ended after a
drain (no hanging connection), the time per 100k frames, the resident memory; and PoPT's answers against the
recorded node's (KOORDINATION>CORE-222): every received DISC a UA or DM within 3 s (10 % tolerance), SABM(E) and
UA counts against the recorded node's.
- Synthetic: a made-up excerpt (MD<n>xxx) with the frame kinds of the corpus - always.
- Corpus: the first REPLAY_LINES lines (default 100000; POPT_FUNK_REPLAY_LINES, 0 = all) of each folder, time
  compressed (virtual clock) - only with the corpus (POPT_FUNK_REPLAY_DIR or tests/replay/_korpus).
"""
import os
import unittest

from replay import corpus
from replay.l2_node import ReplayNode, own_calls_of

FOLDERS = ('cb_net_72h', 'cb_net_tcp24h')
LINES = int(os.environ.get('POPT_FUNK_REPLAY_LINES', '100000') or 0) or None
DRAIN_S = 2 * 3600.0
WALL_PER_100K_MAX_S = 600.0
DISC_LATE_SHARE = 0.10       # KOORDINATION>CORE-222: received DISCs without UA/DM in 3 s (base: 2 of 71 / 82)
SABM_PER_RECORDED = 4        # PoPT's SABM(E) at most 4x the recorded node's + 20 (base 231/66, 46/45; DISC
SABM_SLACK = 20              # ignored: 583, 515)
UA_PER_RECORDED = 0.3        # PoPT's UA at least 0.3x the recorded node's (base 142/166, 95/188; DISC ignored: 16)
RSS_MAX_MB = 1500.0          # KOORDINATION>CORE-221: the run stops above it (ws ran full once, 29.12.)
RSS_EVERY = 5000
OWN, PEER, PEER2, PEER3 = 'MD1NOD', 'MD2PEE', 'MD3PEE', 'MD4PEE'


def line(t, typ, src, dst, direction='in', **kw):
    ax25 = dict(src=[src, 0], dst=[dst, 0], type=typ, cr=kw.pop('cr', 'cmd'), pf=kw.pop('pf', 0))
    ax25.update(kw)
    return {'t': t, 'dir': direction, 'svc': 'axudp', 'peer': 'peer0', 'frame': {'ax25': ax25, 'crc': 1}}


def synthetic():
    text = {'pid': 240, 'info': {'len': 20, 'lines': [20]}}
    return [
        line(0.0, 'SABM', PEER, OWN, pf=1),
        line(0.1, 'UA', OWN, PEER, direction='out', cr='resp', pf=1),
        line(0.5, 'I', PEER, OWN, nr=0, ns=0, **text),
        line(0.6, 'I', PEER, OWN, nr=0, ns=1, **text),
        line(1.0, 'RR', PEER, OWN, nr=0, pf=1),
        line(1.5, 'REJ', PEER, OWN, nr=0, cr='resp'),
        line(2.0, 'I', PEER, OWN, nr=5, ns=2, **text),             # N(R) out of the window
        line(3.0, 'DISC', PEER, OWN, pf=1),
        line(3.5, 'I', PEER, OWN, nr=0, ns=3, **text),             # after the DISC
        line(4.0, 'SABME', PEER2, OWN, pf=1),
        line(4.5, 'I', PEER2, OWN, nr=0, ns=0, mod=128, **text),
        line(4.6, 'RR', PEER2, OWN, nr=100, mod=128, cr='resp'),
        line(5.0, 'UI', PEER2, 'CQ', pid=240, info={'len': 8}),
        line(5.5, 'XID', PEER3, OWN, pf=1),
        line(6.0, 'SABM', PEER3, OWN, pf=1),                      # then silent: PoPT ends the link (T3, N2)
        line(6.5, 'SREJ', PEER3, OWN, nr=1, cr='resp'),
        line(7.0, 'DM', PEER2, OWN, cr='resp', pf=1),
        {'t': 7.5, 'dir': 'in', 'svc': 'axudp', 'peer': 'peer1', 'frame': {'bad': 'short', 'shape': {'len': 9}}},
        line(8.0, 'UI', PEER, OWN, pid=207, netrom={'kind': 'nodes', 'alias': 'AL0000'}, info={'len': 30}),
    ]


class Synthetic(unittest.TestCase):
    def test_excerpt(self):
        lines = synthetic()
        self.assertEqual(own_calls_of(lines), [OWN])
        with ReplayNode([OWN]) as node:
            for item in lines:
                node.feed(item)
            busy = node.conns_max
            node.drain(DRAIN_S)
            stats = node.stats()
            self.assertEqual(node.errors.lines, [])
            self.assertEqual(node.exceptions, [])
            self.assertEqual(node.open_links(), [], stats)
        self.assertGreaterEqual(busy, 1)
        self.assertGreaterEqual(stats.get('tx_UA', 0), 1, stats)
        self.assertEqual(stats.get('dropped', 0), 1, stats)          # the bad datagram
        self.assertEqual((stats.get('disc_answered', 0), stats.get('disc_unanswered', 0)), (1, 0), stats)
        self.assertEqual(stats.get('rx', 0), len([x for x in lines if x['dir'] == 'in']) - 1, stats)


@unittest.skipUnless(any(corpus.corpus_dir(n) for n in FOLDERS),
                     f'no replay corpus (${corpus.ENV_CI}=1 or ${corpus.ENV})')
class Corpus(unittest.TestCase):
    def run_folder(self, name):
        path = os.path.join(corpus.corpus_dir(name), 'axudp.jsonl')
        own = own_calls_of(corpus.iter_lines(path, limit=20000))
        self.assertTrue(own, name)
        with ReplayNode(own) as node:
            lines = corpus.iter_lines(path, svc='axudp', limit=LINES)
            rss = rss0 = node.rss_mb()
            for i, item in enumerate(lines):
                node.feed(item)
                if i % RSS_EVERY == 0:
                    rss = node.rss_mb()
                    if rss > RSS_MAX_MB:
                        self.fail(f'{name}: {rss:.0f} MB resident after {i} lines (cap {RSS_MAX_MB:.0f} MB)')
            busy = node.conns_max
            node.drain(DRAIN_S)
            stats = node.stats()
            errors, exceptions, links = list(node.errors.lines), list(node.exceptions), node.open_links()
        frames = max(1, stats.get('rx', 0) + stats.get('out_skipped', 0))
        per_100k = stats['wall_s'] * 100000 / frames
        print(f'\nreplay {name}: {stats} conns_max={busy} wall/100k={per_100k:.1f}s rss={rss0:.0f}->{rss:.0f} MB')
        self.assertEqual(lines.bad, 0)
        self.assertEqual(errors[:10], [], f'{len(errors)} ERROR lines')
        self.assertEqual(exceptions[:10], [], f'{len(exceptions)} exceptions')
        self.assertEqual(links[:10], [], f'{len(links)} links still open after {DRAIN_S:.0f} s')
        self.assertLess(busy, 200)
        self.check_counts(name, stats)
        self.assertLess(per_100k, WALL_PER_100K_MAX_S)

    def check_counts(self, name, stats):
        """ KOORDINATION>CORE-222 (Testwache's counter-probe: DISC ignored stayed green): PoPT's answers against
        the recorded node's frames ('out' lines), with a tolerance """
        late = stats.get('disc_unanswered', 0)
        discs = stats.get('disc_answered', 0) + late
        if discs >= 10:
            self.assertLessEqual(late, max(3, DISC_LATE_SHARE * discs), f'{name}: {late} of {discs} DISC unanswered')
        sabm = stats.get('tx_SABM', 0) + stats.get('tx_SABME', 0)
        recorded = stats.get('out_SABM', 0) + stats.get('out_SABME', 0)
        self.assertLessEqual(sabm, SABM_PER_RECORDED * recorded + SABM_SLACK, f'{name}: SABM {sabm} vs {recorded}')
        if stats.get('out_UA', 0) >= 20:
            self.assertGreaterEqual(stats.get('tx_UA', 0), UA_PER_RECORDED * stats['out_UA'], f'{name}: UA')

    def test_folders(self):
        for name in FOLDERS:
            if corpus.corpus_dir(name):
                with self.subTest(name):
                    self.run_folder(name)


if __name__ == '__main__':
    unittest.main()
