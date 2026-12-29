"""
PRIO 178 (KOORDINATION>CORE-213, shared with DEV-PRP): the reader of the anonymized replay corpus.

A corpus is a folder of JSON lines (axudp.jsonl, kiss_tcp.jsonl, aprs_is.jsonl, telnet.jsonl, head.json), made by
AGENTS/tools/replay_anon.py: calls MD5AAA.., aliases AL0000.., peers peer<n>, payloads only their form (len, lines,
character classes). One line:
    {"t": seconds from the start, "dir": "in"|"out", "svc": ..., "peer": "peerN",
     "frame": {"ax25": {src, dst, digi, cr, type, nr, ns, pf, pid, netrom: {...}, info: {len, lines, cls}}, "crc": 1}}

    corpus_dir(name)                    the folder of a corpus or None (the tests skip then), first found of
                                        (KOORDINATION>CORE-218):
                                        - $POPT_FUNK_REPLAY_CI=1: ~/popt-ci/replay/<name> (ws/ws2; pi_suite passes
                                          no '/' or '~' in POPT_FUNK_* values, so the flag names the place)
                                        - $POPT_FUNK_REPLAY_DIR/<name> (a local run only, for the same reason)
                                        - the coordination's folder integration/testdaten/replay/<name> (local)
                                        - tests/replay/_korpus/<name> (only in a test copy, never in the repo)
    iter_lines(path, svc=None, limit=None, since=0.0, until=None)
                                        the lines as dicts, in file order (t rises); a broken line is skipped and
                                        counted in the generator's .bad (see Lines)
    call_str([call, ssid])              'MD5AAA' / 'MD5AAA-7'
    head(folder)                        head.json as a dict ({} when missing)

A corpus never goes into the repo (not even an excerpt of it): a test excerpt is made up (MD<n>xxx).
Tk-free, standard library only (Python >= 3.8).
"""
import json
import os

ENV = 'POPT_FUNK_REPLAY_DIR'        # suite.sh passes only POPT_FUNK_* to the test computers
ENV_CI = 'POPT_FUNK_REPLAY_CI'
CI = '~/popt-ci/replay'
COORD = '/home/masto/PoPT-DEV/DEV-Koordination/integration/testdaten/replay'
LOCAL = os.path.join(os.path.dirname(os.path.abspath(__file__)), '_korpus')


def _bases():
    if os.environ.get(ENV_CI) == '1':
        yield os.path.expanduser(CI)
    yield os.path.expanduser(os.environ.get(ENV, ''))
    yield COORD
    yield LOCAL


def corpus_dir(name: str):
    for base in _bases():
        if base:
            path = os.path.join(base, name)
            if os.path.isdir(path):
                return path
    return None


def call_str(call) -> str:
    """ [call, ssid] (or 'CALL' / 'CALL-n') -> 'CALL' / 'CALL-n' """
    if isinstance(call, (list, tuple)) and call:
        base = str(call[0])
        ssid = int(call[1]) if len(call) > 1 and str(call[1]).isdigit() else 0
        return f'{base}-{ssid}' if ssid else base
    return str(call or '')


class Lines:
    """ iterable of the lines of one file; .bad: lines that were no JSON object, .read: lines given """

    def __init__(self, path, svc=None, limit=None, since=0.0, until=None):
        self.path, self.svc, self.limit, self.since, self.until = path, svc, limit, since, until
        self.bad = 0
        self.read = 0

    def __iter__(self):
        with open(self.path, encoding='utf-8') as f:
            for raw in f:
                try:
                    line = json.loads(raw)
                except ValueError:
                    self.bad += 1
                    continue
                if not isinstance(line, dict):
                    self.bad += 1
                    continue
                if self.svc is not None and line.get('svc') != self.svc:
                    continue
                t = line.get('t', 0.0)
                if not isinstance(t, (int, float)) or t < self.since:
                    continue
                if self.until is not None and t > self.until:
                    return
                yield line
                self.read += 1
                if self.limit is not None and self.read >= self.limit:
                    return


def iter_lines(path, svc=None, limit=None, since=0.0, until=None) -> Lines:
    return Lines(path, svc=svc, limit=limit, since=since, until=until)


def head(folder) -> dict:
    try:
        with open(os.path.join(folder, 'head.json'), encoding='utf-8') as f:
            value = json.load(f)
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}
