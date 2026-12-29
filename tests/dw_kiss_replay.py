"""
PRIO 178 (DEV-Direwolf): replay of the Dire Wolf port (KISS TCP) from the anonymized live corpus.

The corpus keeps no frame bytes, only their form (calls as pseudonyms, control fields, info length and character
classes). The frames are built again from that form here: same addresses, digis with their H bit, command/response
bits, control byte, PID and an info field of the same length and character mix. APRS positions are written with a
fixed made-up position (the form of the info field is what counts at the port).

Line format (LIESMICH of the corpus): {"t": s from start, "dir": "in"|"out", "frame": {"ax25": {...},
"kiss_cmd": 0, "kiss_port": 0} | {"kiss_cmd": n, "param": [v]} | {"ev": "syn"|"synack"|"fin"}}.
"in" is what Dire Wolf gave PoPT, "out" what PoPT sent.
"""
import json
import os
from collections import deque

HERE = os.path.dirname(os.path.abspath(__file__))
EXCERPT = os.path.join(HERE, 'data', 'dw_kiss_replay', 'excerpt.jsonl')
# the corpus itself never goes into the repo. Where it is (KOORDINATION>DIREWOLF-48, the same rule for every replay
# test; to be replaced by DEV-Core's tests/replay/corpus.py once it is in the integration): POPT_FUNK_REPLAY_CI=1 -
# ~/popt-ci/replay of the test hosts ws/ws2; without it the coordination's folder if there; else none (skip)
CORPUS_NAME = os.path.join('cb_net_tcp24h', 'kiss_tcp.jsonl')
CI_ENV = 'POPT_FUNK_REPLAY_CI'
CI_DIR = '~/popt-ci/replay'
LOCAL_DIR = '/home/masto/PoPT-DEV/DEV-Koordination/integration/testdaten/replay'

# control bytes without P/F (AX.25 2.2, modulo 8); I and S frames get N(S)/N(R) below
_U = {'UI': 0x03, 'SABM': 0x2F, 'SABME': 0x6F, 'UA': 0x63, 'DM': 0x0F, 'DISC': 0x43, 'FRMR': 0x87,
      'XID': 0xAF, 'TEST': 0xE3}
_S = {'RR': 0x01, 'RNR': 0x05, 'REJ': 0x09, 'SREJ': 0x0D}
_CLS = {'upper': b'A', 'lower': b'a', 'digit': b'0', 'punct': b'.', 'space': b' ', 'cr': b'\r', 'ctl': b'\x01'}
# KOORDINATION>DIREWOLF-52 (Testwache's counter-check: a broken KISS unescape stayed green): the bytes >= 0x80 of
# the corpus ('hi', 59 frames, ~7 k bytes) are filled with the KISS special bytes FEND C0, FESC DB, TFEND DC and
# TFESC DD - alone and in the pairs a wrong unescape mixes up (raw DB DC / DB DD) - so the escape path runs
HI = b'\xc0\xdb\xdc\xdd\xdb\xdc\xdb\xdd\xc0\xc0\xe4'
SPECIAL = (0xC0, 0xDB, 0xDC, 0xDD)


def corpus_dir():
    """ the folder of the corpora by the rule above, or '' """
    if os.environ.get(CI_ENV) == '1':
        return os.path.expanduser(CI_DIR)
    return LOCAL_DIR if os.path.isdir(LOCAL_DIR) else ''


def corpus_path():
    """ the corpus file, or '' (the full test is skipped then) """
    folder = corpus_dir()
    path = os.path.join(folder, CORPUS_NAME) if folder else ''
    return path if path and os.path.isfile(path) else ''


def load(path):
    """ the records of a file line by line (KOORDINATION>DIREWOLF-50: a corpus is never read whole) """
    with open(path, encoding='utf-8') as f:
        for line in f:
            if line.strip():
                yield json.loads(line)


def time_span(records):
    """ (first t, last t) of a stream of records """
    first = last = None
    for rec in records:
        first = rec['t'] if first is None else first
        last = rec['t']
    return (first or 0.0), (last or 0.0)


def _addr(call, ssid, bit7, last):
    call = str(call).upper().ljust(6)[:6]
    return bytes(ord(c) << 1 for c in call) + bytes([(0x80 if bit7 else 0) | 0x60 | ((int(ssid) & 0x0F) << 1)
                                                      | (1 if last else 0)])


def _text(cls, length):
    """ an info field of length bytes with the character mix of the corpus """
    out = b''.join((HI * (int(n) // len(HI) + 1))[:int(n)] if name == 'hi' else _CLS.get(name, b'x') * int(n)
                   for name, n in sorted((cls or {}).items()))
    return (out + b'x' * length)[:length]


def _info(ax):
    if 'aprs' in ax:
        aprs = ax['aprs']
        text = aprs.get('text') or {}
        sym = aprs.get('sym') or ['/', '-']
        return (str(aprs.get('type') or '!') + '5000.00N' + sym[0] + '00800.00E' + sym[1]).encode() \
            + _text(text.get('cls'), int(text.get('len') or 0))
    info = ax.get('info')
    if info is None:
        return b''
    if 'hex' in info:           # the made-up frames of the excerpt: these exact bytes
        return bytes.fromhex(info['hex'])
    return _text(info.get('cls'), int(info.get('len') or 0))


def is_bad(ax):
    return 'bad' in ax


def bad_frame(ax):
    """ a frame the corpus marks as undecodable (its address is broken): built like a frame (two address fields,
        UI, PID), but the calls have characters no call has; the rest of the length is high bytes like there """
    length = max(int((ax.get('shape') or {}).get('len') or 20), 17)
    head = bytes(ord(c) << 1 for c in '#*%&$!') + b'\x60' + bytes(ord(c) << 1 for c in '?*%&$!') + b'\x61\x03\xf0'
    return (head + b'\xe4' * length)[:length]


def frame_bytes(ax):
    """ the AX.25 frame of a corpus form """
    if is_bad(ax):
        return bad_frame(ax)
    cmd = ax.get('cr') == 'cmd'
    digi = ax.get('digi') or []
    dst, src = ax['dst'], ax['src']
    data = _addr(dst[0], dst[1], cmd, False) + _addr(src[0], src[1], not cmd, not digi)
    for i, (call, ssid, h_bit) in enumerate(digi):
        data += _addr(call, ssid, h_bit, i == len(digi) - 1)
    kind = ax['type']
    pf = 0x10 if ax.get('pf') else 0
    if kind == 'I':
        ctl = (int(ax.get('nr') or 0) & 7) << 5 | pf | (int(ax.get('ns') or 0) & 7) << 1
    elif kind in _S:
        ctl = (int(ax.get('nr') or 0) & 7) << 5 | pf | _S[kind]
    else:
        ctl = _U[kind] | pf
    data += bytes([ctl])
    if kind in ('I', 'UI'):
        data += bytes([int(ax.get('pid') or 0xF0)]) + _info(ax)
    elif kind in ('FRMR', 'XID', 'TEST'):
        data += _info(ax)
    return data


def kiss(frame, port=0, cmd=0):
    body = frame.replace(b'\xdb', b'\xdb\xdd').replace(b'\xc0', b'\xdb\xdc')
    return b'\xc0' + bytes([(port << 4) | cmd]) + body + b'\xc0'


def expect(ax):
    """ what the port must decode: (from, to, digis, type) as the frame conf gives them """
    def call(c):
        return f'{c[0]}-{c[1]}' if int(c[1]) else str(c[0])
    return call(ax['src']), call(ax['dst']), [call(d) for d in ax.get('digi') or []], ax['type']


def rx_records(records):
    """ the records Dire Wolf gave PoPT (frames and the end of the connection), in time order (a generator) """
    return (r for r in records if r.get('dir') == 'in' and ('ax25' in r['frame'] or r['frame'].get('ev') == 'fin'))


def param_frames(records):
    """ the KISS parameter frames PoPT sent after a connect: [(cmd, value)] in their order """
    return [(r['frame']['kiss_cmd'], r['frame']['param'][0]) for r in records
            if r.get('dir') == 'out' and r['frame'].get('kiss_cmd') not in (None, 0) and r['frame'].get('param')]


def densest(records, span):
    """ the records of the span seconds with the most frames from Dire Wolf (streamed: only the window is kept) """
    window, best = deque(), []
    for rec in rx_records(records):
        if 'ax25' not in rec['frame']:
            continue
        window.append(rec)
        while window[0]['t'] < rec['t'] - span:
            window.popleft()
        if len(window) > len(best):
            best = list(window)
    return best
