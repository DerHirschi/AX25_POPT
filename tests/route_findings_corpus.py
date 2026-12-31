"""
Replay helper for the route audit live findings (PRIO 73): reads the anonymised AXIP capture corpus
(one JSON line per datagram: {"t", "dir": "tx"|"rx" seen from the node, "peer", "hex": AX.25 frame + CRC})
through tests/axip_replay.decode_and_classify (the port's real receive checks) and counts, per neighbour of
the observed node, what the counter E8 and the echo counter of DEV-NetRom are meant to deliver
(core/statistics/route_findings.NEIGHBOUR_COLUMNS, NETROM>STATISTIK-12). A stand-in until the routing engine
counts them itself:
    tries / tries_failed  link attempts of the node (SABM until UA, DM or ATTEMPT_S of silence) / without UA
    ups / downs / flaps   link up (UA to a SABM), down (DISC, DM or a new attempt while up), flap = an up
                          after a down; peak_h = most flaps in one hour of the capture
    echo                  targets the node and the neighbour report to each other as reachable (information;
                          the engine counts those whose best route runs over the reporting neighbour)
    pingpong, p11         None: need the routing engine (E6) and the hold-down P11

The full corpus is not part of the repository; the tests find it through the environment variable
POPT_TEST_CORPUS (the .jsonl.gz file, or the folder holding it, found by FULL_GLOB) and skip the full run
without it. EXCERPT is a small extract of the same anonymised corpus in the repository (link frames
SABM/UA/DM/DISC of the node, RIF frames between the node and MD0012); the tests on it always run.
"""
import glob
import gzip
import json
import os

from ax25.ax25_netrom.codec import decode_RIF, is_rif
from core.statistics.route_findings import NEIGHBOUR_COLUMNS
from tests.axip_replay import decode_and_classify

ENV = 'POPT_TEST_CORPUS'
FULL_GLOB = '*_anon_*.jsonl.gz'      # in a POPT_TEST_CORPUS folder: the first match (sorted) is the corpus
EXCERPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'replay_axip_anon_excerpt.jsonl.gz')
ATTEMPT_S = 30.0            # SABMs closer than this belong to one attempt (retries up to N2)


def corpus_path() -> str:
    """ the full corpus from POPT_TEST_CORPUS (the file, or a folder: first FULL_GLOB match), '' if none """
    # suite.sh hands only POPT_FUNK_* to the test hosts: POPT_FUNK_TEST_CORPUS (a folder in the copy root) does too
    path = os.environ.get(ENV, '') or os.environ.get('POPT_FUNK_TEST_CORPUS', '')
    if path and os.path.isdir(path):
        found = sorted(glob.glob(os.path.join(path, FULL_GLOB)))
        path = found[0] if found else ''
    return path if path and os.path.isfile(path) else ''


def frames(path):
    """ (t, direction, summary dict, decoded frame) of every accepted datagram """
    with gzip.open(path, 'rt', encoding='utf-8') as file:
        for line in file:
            rec = json.loads(line)
            verdict = decode_and_classify(bytes.fromhex(rec['hex']))
            if verdict.accepted:
                yield rec['t'], rec['dir'], verdict.summary(), verdict.frame


def _payload(frame) -> bytes:
    data = getattr(frame, 'payload', b'')
    return bytes(data) if isinstance(data, (bytes, bytearray)) else b''


class _Link:
    def __init__(self, call):
        self.row = {c: 0 for c in NEIGHBOUR_COLUMNS}
        self.row.update(nbr=call, port='AXIP', last=None, pingpong=None, p11=None, peak_h=0)
        self.state = ''             # '' never up, 'up', 'down'
        self.attempt = None         # t of the last SABM of an open attempt
        self.incoming = False       # the neighbour sent SABM: our UA brings the link up
        self.hours = {}

    def _close_attempt(self, success):
        if self.attempt is not None and not success:
            self.row['tries_failed'] += 1
        self.attempt = None

    def tick(self, t):
        if self.attempt is not None and t - self.attempt > ATTEMPT_S:
            self._close_attempt(False)

    def sabm_sent(self, t):
        if self.state == 'up':
            self.down(t)
        if self.attempt is None:
            self.row['tries'] += 1
        self.attempt = t

    def up(self, t):
        self._close_attempt(True)
        if self.state == 'up':
            return
        if self.state == 'down':
            self.row['flaps'] += 1
            hour = int(t // 3600)
            self.hours[hour] = self.hours.get(hour, 0) + 1
        self.state = 'up'
        self.row['ups'] += 1
        self.row['last'] = t

    def down(self, t):
        if self.state == 'up':
            self.state = 'down'
            self.row['downs'] += 1
            self.row['last'] = t

    def refused(self, t):
        self._close_attempt(False)
        self.down(t)

    def finish(self):
        self._close_attempt(False)
        self.row['peak_h'] = max(self.hours.values()) if self.hours else 0


def analyse(path, me: str) -> dict:
    """ {'neighbours': [row in NEIGHBOUR_COLUMNS order], 'rips': [(sender, dest, hops, tt)], 'end': t} """
    links = {}
    reported = {}                   # (from, to) -> {dest reachable}
    rips = []
    end_t = 0.0
    for t, direction, info, frame in frames(path):
        end_t = max(end_t, t)
        src, dst, ctl = info['from_call'], info['to_call'], info['ctl']
        if ctl in ('I', 'UI'):
            data = _payload(frame)
            if data and is_rif(data):
                for entry in decode_RIF(data):
                    rip = entry.get('rif_data') or {}
                    hops, tt = rip.get('hop_count', 0), rip.get('transport_time', 0)
                    rips.append((src, rip.get('call', ''), hops, tt))
                    if tt < 60000 and hops <= 30:
                        reported.setdefault((src, dst), set()).add(rip.get('call', ''))
        if me not in (src, dst) or src == dst:
            continue
        other = dst if src == me else src
        link = links.setdefault(other, _Link(other))
        link.tick(t)
        sent = src == me
        if ctl == 'SABM' and sent:
            link.sabm_sent(t)
        elif ctl == 'SABM':
            link.incoming = True
        elif ctl == 'UA' and (link.incoming if sent else link.attempt is not None):
            link.incoming = False           # a UA to a DISC is no up
            link.up(t)
        elif ctl == 'DM' and not sent:
            link.refused(t)
        elif ctl == 'DISC':
            link.down(t)
    rows = []
    for other, link in sorted(links.items()):
        link.finish()
        mine = reported.get((me, other), set())
        link.row['echo'] = len(mine & reported.get((other, me), set()))
        rows.append([link.row[c] for c in NEIGHBOUR_COLUMNS])
    return {'neighbours': rows, 'rips': rips, 'end': end_t}
