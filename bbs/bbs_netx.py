"""
NETX S3 (bbs_netx.md 3.10, SECURITY>BBS-104): the NETX block - build, parse, check, the seq store.

    -----BEGIN POPT-NETX-----
    fmt=POPT-NETX/1
    call=MD2BBS
    ...
    lines=11
    sig=Xq3mJw0aZ1k
    crc=0B1C7E2A
    -----END POPT-NETX-----

Pure: no Tk, no network, no database, no core; the only file is the seq store (data/bbs/netx_seq.json). Nothing
of a block is executed or used as a path, pattern or format string. The partner key comes in as bytes (the caller
reads UserDB/sync/keys.py); a wrong sig is never logged.

    build(head, rows, key=None, tail='') -> text of one part (ValueError: a bad value or over the limits)
    parse(text)                          -> (result, block | reason | fmt)   none / damaged / unsupported / ok
    check(block, sender_bbs, lowest_r, own_call, key=None, key_expected=False) -> (result, signed)
    SeqStore(folder).take(block, signed, has_key=False) -> (result, marks)   stale / replay / duplicate / rate / ok
    seq36 / seq_value / bid
"""
import base64
import calendar
import copy
import hashlib
import hmac
import json
import logging
import os
import re
import tempfile
import threading
import time

from cfg.log_helpers import log_throttled
from cfg.logger_config import BBS_LOG
from core.notify.status_block import checksum, normalize

BEGIN = '-----BEGIN POPT-NETX-----'
END = '-----END POPT-NETX-----'
FMT = 'POPT-NETX/1'
SIG_PREFIX = b'POPT-NETX/1\n'       # domain separation from UDS1 (6.2, SECURITY SOLL 4)
SIG_BYTES = 8
LINE_MAX = 64
MAIL_MAX = 64 * 1024                # mails over it are not looked at (2.3)
PART_MAX = 6 * 1024                 # a part, with the UDS1 tail of kind udb (5.1)
PART_LINES = 200
PARTS_MAX = 8
KINDS = ('routes', 'links', 'udb', 'ask')
ROW_PREFIX = {'routes': 'r', 'links': 'l'}
# 3.2.1 change update: gone rows of a delta, rx.<i>=<target> / lx.<i>=<call> (only with delta=)
GONE_PREFIX = {'routes': 'rx', 'links': 'lx'}
ROW_MAX = {'routes': 400, 'links': 200}
HEAD_ORDER = ('call', 'bbs', 'sw', 'kind', 'seq', 'gen', 'part', 'trunc', 'want', 'since', 'delta')
HEAD_NEEDED = ('call', 'bbs', 'sw', 'kind', 'seq', 'gen')
SEQ_MAX = 36 ** 4 - 1               # 'zzzz'

KEY_RE = re.compile(r'^[a-z0-9._]{1,24}\Z')
VALUE_RE = re.compile(r'^[A-Za-z0-9.#/,:+\-]*\Z')
CALL_RE = re.compile(r'^(?=[A-Z0-9]*[0-9])(?=[A-Z0-9]*[A-Z])[A-Z0-9]{3,6}\Z')
H_RE = re.compile(r'^[A-Z0-9#]{1,12}(\.[A-Z0-9#]{1,12})*\Z')
SW_RE = re.compile(r'^PoPT/[0-9][0-9.]{0,10}\Z')
KIND_RE = re.compile(r'^[a-z][a-z0-9]{0,11}\Z')
SEQ_RE = re.compile(r'^(0|[1-9a-z][0-9a-z]{0,3})\Z')
GEN_RE = re.compile(r'^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}Z\Z')
PART_RE = re.compile(r'^([1-8])/([1-8])\Z')
NUM_RE = re.compile(r'^(0|[1-9][0-9]{0,5})\Z')
SIG_RE = re.compile(r'^[A-Za-z0-9_\-]{11}\Z')
CRC_RE = re.compile(r'^[0-9A-F]{8}\Z')
ROW_RE = re.compile(r'^([a-z]{1,2})\.([1-9][0-9]{0,3})\Z')
FMT_RE = re.compile(r'^POPT-NETX/(\d{1,3})(\.\d{1,3})?\Z')


# ---------------------------------------------------------------- small helpers
def base(call) -> str:
    return str(call or '').strip().upper().split('.')[0].split('-')[0]


def seq36(n: int) -> str:
    if not isinstance(n, int) or isinstance(n, bool) or not 0 <= n <= SEQ_MAX:
        raise ValueError('seq out of range')
    digits = '0123456789abcdefghijklmnopqrstuvwxyz'
    out = ''
    while True:
        n, r = divmod(n, 36)
        out = digits[r] + out
        if not n:
            return out


def seq_value(text):
    """ the number of a canonical seq text (lower case, no leading 0), None otherwise """
    return int(text, 36) if isinstance(text, str) and SEQ_RE.match(text) else None


def bid(seq: int, part: int, call) -> str:
    """ N<SEQ:4><part><call:6> (2.1): every part its own BID """
    if not 1 <= int(part) <= PARTS_MAX:
        raise ValueError('part out of range')
    call = base(call)
    if not CALL_RE.match(call):
        raise ValueError('bad call')
    return f'N{seq36(seq).upper():0>4}{int(part)}{call}'


def gen_epoch(text):
    """ epoch of a gen text, None if it is no real time """
    if not isinstance(text, str) or not GEN_RE.match(text):
        return None
    try:
        return calendar.timegm(time.strptime(text, '%Y-%m-%dT%H:%MZ'))
    except ValueError:
        return None


def gen_text(epoch: float) -> str:
    return time.strftime('%Y-%m-%dT%H:%MZ', time.gmtime(epoch))


def _want_ok(value: str) -> bool:
    items = value.split(',')
    return bool(value) and len(set(items)) == len(items) and all(i in KINDS and i != 'ask' for i in items)


def _head_ok(key: str, value: str, head: dict) -> bool:
    if key == 'call':
        return bool(CALL_RE.match(value))
    if key == 'bbs':
        return len(value) <= 40 and bool(H_RE.match(value)) and value.split('.')[0] == head.get('call')
    if key == 'sw':
        return len(value) <= 16 and bool(SW_RE.match(value))
    if key == 'kind':
        return bool(KIND_RE.match(value))
    if key in ('seq', 'since'):
        return seq_value(value) is not None
    if key == 'delta':                  # 3.2.1: seq of the whole run this delta builds on
        return head.get('kind') in GONE_PREFIX and seq_value(value) is not None
    if key == 'gen':
        return gen_epoch(value) is not None
    if key == 'part':
        m = PART_RE.match(value)
        return bool(m) and int(m.group(1)) <= int(m.group(2))
    if key == 'trunc':
        return value == '1'
    if key == 'want':
        return _want_ok(value)
    return False


def _row_kind(key: str):
    """ ('r', 3) for 'r.3', None for no row key """
    m = ROW_RE.match(key)
    return (m.group(1), int(m.group(2))) if m else None


def _sign(key: bytes, lines) -> str:
    data = SIG_PREFIX + '\n'.join(lines).encode('ascii')
    digest = hmac.new(bytes(key), data, hashlib.sha256).digest()[:SIG_BYTES]
    return base64.urlsafe_b64encode(digest).decode('ascii').rstrip('=')


# ---------------------------------------------------------------- build
def build(head: dict, rows=(), key=None, tail: str = '') -> str:
    """ one part; every value checked by its type (a bad one is the caller's error, never cut silently) """
    head = {k: str(v) for k, v in (head or {}).items()}
    for k in head:
        if k not in HEAD_ORDER:
            raise ValueError(f'unknown head key {k}')
    for k in HEAD_NEEDED:
        if k not in head:
            raise ValueError(f'missing {k}')
    lines = [f'fmt={FMT}']
    for k in HEAD_ORDER:
        if k in head:
            if not _head_ok(k, head[k], head):
                raise ValueError(f'bad {k}')
            lines.append(f'{k}={head[k]}')
    prefix = ROW_PREFIX.get(head['kind'])
    allowed = (prefix, GONE_PREFIX[head['kind']]) if 'delta' in head else (prefix,)
    seen = set()
    for k, v in rows or ():
        row = _row_kind(k)
        if row is None or row[0] not in allowed or row[1] > ROW_MAX[head['kind']] or k in seen:
            raise ValueError(f'bad row key {k}')
        if not VALUE_RE.match(str(v)):
            raise ValueError(f'bad row value {k}')
        seen.add(k)
        lines.append(f'{k}={v}')
    lines.append(f'lines={len(lines)}')
    if key is not None:
        if not isinstance(key, (bytes, bytearray)) or not key:
            raise ValueError('empty key')       # SECURITY>BBS-105 KANN: never silently unsigned
        lines.append(f'sig={_sign(key, lines)}')
    lines.append(f'crc={checksum(lines)}')
    if any(len(ln) > LINE_MAX for ln in lines):
        raise ValueError('line too long')
    if tail and head['kind'] != 'udb':
        raise ValueError('tail only for udb')
    text = '\n'.join([BEGIN] + lines + [END])
    if len(lines) > PART_LINES or len(text) + len(tail or '') > PART_MAX:
        raise ValueError('part too big')
    return text + ('\n' + tail if tail else '')


# ---------------------------------------------------------------- parse
def parse(text):
    """ ('ok', block) | ('none', None) | ('damaged', reason) | ('unsupported', fmt); order of 2.3 """
    if not isinstance(text, str) or len(text) > MAIL_MAX or BEGIN not in text:
        return 'none', None
    if text.count(BEGIN) != 1 or text.count(END) != 1:
        return 'damaged', 'not exactly one block'
    body = text.split(BEGIN, 1)[1]
    if END not in body:
        return 'damaged', 'no end'
    body, tail = body.split(END, 1)
    if len(body) > PART_MAX:
        return 'damaged', 'too long'
    lines = normalize(body.replace('\r', '\n').split('\n'))
    if lines and lines[0].startswith('fmt='):
        m = FMT_RE.match(lines[0][4:])
        if m and m.group(1) != '1':
            return 'unsupported', lines[0][4:]
    if len(lines) > PART_LINES or len(lines) < 4:
        return 'damaged', 'line count'
    values = {}
    for ln in lines:
        k, sep, v = ln.partition('=')
        if not sep or not KEY_RE.match(k) or len(ln) > LINE_MAX or k in values:
            return 'damaged', 'bad line'
        if not (SIG_RE.match(v) if k == 'sig' else VALUE_RE.match(v)):
            return 'damaged', 'bad line'
        values[k] = v
    if not lines[0].startswith('fmt=') or not FMT_RE.match(values['fmt']):
        return 'damaged', 'no fmt'
    if not lines[-1].startswith('crc='):
        return 'damaged', 'no crc'
    signed = lines[-2].startswith('sig=')
    n_lines = len(lines) - (3 if signed else 2)
    if not lines[n_lines].startswith('lines='):
        return 'damaged', 'no lines'
    # SECURITY>BBS-105 SOLL: fmt, lines, sig and crc only at their places (end order lines, [sig], crc)
    places = {'fmt': (0,), 'lines': (n_lines,), 'sig': (len(lines) - 2,) if signed else (), 'crc': (len(lines) - 1,)}
    for n, ln in enumerate(lines):
        k = ln.partition('=')[0]
        if k in places and n not in places[k]:
            return 'damaged', f'{k} out of place'
    # field types (2.3: before lines and crc)
    head = {}
    for k in HEAD_NEEDED:
        if k not in values:
            return 'damaged', f'missing {k}'
    for k in HEAD_ORDER:
        if k in values:
            head[k] = values[k]
            if not _head_ok(k, values[k], head):
                return 'damaged', f'bad {k}'
    kind = head['kind']
    prefix, rows, gone = ROW_PREFIX.get(kind), [], []
    gone_prefix = GONE_PREFIX.get(kind) if 'delta' in head else None
    for ln in lines[1:n_lines]:
        k, _sep, v = ln.partition('=')
        row = _row_kind(k)
        if row is None:
            continue                        # a head key, or an unknown key of a later minor version
        if (row[0] in ROW_PREFIX.values() and row[0] != prefix) or \
                (row[0] in GONE_PREFIX.values() and row[0] != gone_prefix):
            return 'damaged', 'row of another kind'     # rx/lx only in a delta of their kind
        if row[0] in (prefix, gone_prefix):
            if row[1] > ROW_MAX[kind]:
                return 'damaged', 'row index'
            (rows if row[0] == prefix else gone).append((k, v))
    if not NUM_RE.match(values['lines']) or not CRC_RE.match(values['crc']):
        return 'damaged', 'bad lines/crc'
    if int(values['lines']) != n_lines:
        return 'damaged', 'lines'
    if values['crc'] != checksum(lines[:-1]):
        return 'damaged', 'crc'
    tail = tail.strip('\r\n')
    if tail.strip():
        if kind != 'udb':
            return 'damaged', 'text after end'       # SECURITY>BBS-104 SOLL 2
        if len(body) + len(tail) > PART_MAX:
            return 'damaged', 'too long'
    else:
        tail = ''
    return 'ok', {'head': head, 'rows': rows, 'gone': gone, 'signed_lines': lines[:n_lines + 1], 'sig': values.get('sig', ''),
                  'crc': values['crc'], 'tail': tail}


# ---------------------------------------------------------------- check
def check(block: dict, sender_bbs, lowest_r, own_call, key=None, key_expected: bool = False):
    """ origin (2.3), then the signature (3.10.3) -> ('ok', signed) | ('foreign', False) | ('signature', False) """
    call = block['head']['call']
    if base(sender_bbs) != call or base(lowest_r) != call or call == base(own_call):
        return 'foreign', False
    sig = block.get('sig', '')
    if key:
        if not sig or not hmac.compare_digest(sig, _sign(key, block['signed_lines'])):
            return 'signature', False
        return 'ok', True
    if key_expected:
        return 'signature', False           # F2: an error never means allowed
    return 'ok', False                      # F3: a sig without a key here is unsigned, never shown as signed


# ---------------------------------------------------------------- seq store
FILE_NAME = 'netx_seq.json'
FILE_MAX = 1024 * 1024
SENDERS_MAX = 500
RUNS_A_DAY = 3
STALE_PAST_S = 14 * 86400
STALE_AHEAD_S = 2 * 86400
SEQ_JUMP = 1000
SAVE_EVERY_S = 60


def _utc_day(epoch: float) -> str:
    return time.strftime('%Y-%m-%d', time.gmtime(epoch))


def _clean(raw) -> dict:
    """ the file as it must be, ValueError otherwise (nothing half taken over) """
    def num(v):
        return isinstance(v, (int, float)) and not isinstance(v, bool)

    if not isinstance(raw, dict) or raw.get('v') != 1 or not isinstance(raw.get('senders'), dict):
        raise ValueError('form')
    own = raw.get('own', 0)
    if not isinstance(own, int) or isinstance(own, bool) or not 0 <= own <= SEQ_MAX:
        raise ValueError('own')
    out = {}
    for call, ent in raw['senders'].items():
        if not (isinstance(call, str) and CALL_RE.match(call) and isinstance(ent, dict) and num(ent.get('heard'))
                and isinstance(ent.get('signed'), bool) and isinstance(ent.get('key'), bool)
                and isinstance(ent.get('kinds'), dict) and len(ent['kinds']) <= len(KINDS)):
            raise ValueError('sender')
        kinds = {}
        for kind, st in ent['kinds'].items():
            if not (kind in KINDS and isinstance(st, dict) and isinstance(st.get('seq'), int)
                    and 0 <= st['seq'] <= SEQ_MAX and isinstance(st.get('n'), int) and 1 <= st['n'] <= PARTS_MAX
                    and isinstance(st.get('parts'), dict) and isinstance(st.get('day'), str)
                    and isinstance(st.get('runs'), int) and isinstance(st.get('signed'), bool)):
                raise ValueError('kind')
            for i, crc in st['parts'].items():
                if i not in [str(n) for n in range(1, PARTS_MAX + 1)] or not CRC_RE.match(str(crc)):
                    raise ValueError('part')
            kinds[kind] = dict(seq=st['seq'], n=st['n'], parts=dict(st['parts']), day=st['day'][:10],
                               runs=st['runs'], signed=st['signed'])
        out[call] = dict(heard=float(ent['heard']), signed=ent['signed'], key=ent['key'], kinds=kinds)
    if len(out) > SENDERS_MAX:
        raise ValueError('senders')
    return {'v': 1, 'own': own, 'senders': out}


class SeqStore:
    def __init__(self, folder: str, clock=time.time, persist: bool = True):
        self._folder = folder
        self._clock = clock
        self._persist = persist
        self._lock = threading.Lock()
        self._data = {'v': 1, 'own': 0, 'senders': {}}
        self._dirty = False
        self._saved_at = 0.0
        if persist:
            self._load()

    # ------------------------------------------------------------ receive
    def take(self, block: dict, signed: bool, has_key: bool = False, now: float = None):
        """ a part that passed check(); (result, marks). Only 'ok' changes the store (3.10.4). """
        now = self._clock() if now is None else float(now)
        head = block['head']
        call, kind, crc = head['call'], head['kind'], block['crc']
        seq = seq_value(head['seq'])
        i, n = (int(x) for x in head.get('part', '1/1').split('/'))
        gen = gen_epoch(head['gen'])
        if gen is None or now - gen > STALE_PAST_S or gen - now > STALE_AHEAD_S:
            return 'stale', set()
        marks = {'signed'} if signed else set()
        with self._lock:
            sender = self._data['senders'].get(call)
            st = (sender or {}).get('kinds', {}).get(kind)
            same = bool(st) and seq == st['seq']
            if same and n != st['n']:
                return 'damaged', set()         # SECURITY>BBS-105 KANN: 3/4 beside 1/2 is no part of that run
            seen = same and str(i) in st['parts']
            if st:
                if signed and (seq < st['seq'] or seen):
                    return 'replay', set()
                if not signed:
                    if seen and st['parts'][str(i)] == crc:
                        return 'duplicate', set()
                    if seq < st['seq'] or seen:
                        marks.add('replay')
                    if seq > st['seq'] + SEQ_JUMP:
                        marks.add('suspicious')
            day = _utc_day(now)
            if not same:
                runs = st['runs'] if st and st['day'] == day else 0
                if runs >= RUNS_A_DAY:
                    return 'rate', set()
            # ---- ok: note it
            if sender is None:
                sender = self._data['senders'][call] = dict(heard=now, signed=signed, key=has_key, kinds={})
            sender.update(heard=max(now, sender['heard']), signed=signed, key=has_key or sender['key'])
            if same:
                st['parts'].setdefault(str(i), crc)
            elif st is None or seq > st['seq']:
                runs = st['runs'] if st and st['day'] == day else 0
                sender['kinds'][kind] = dict(seq=seq, n=n, parts={str(i): crc}, day=day, runs=runs + 1,
                                             signed=signed)
            else:                           # unsigned, lower seq, taken with the mark: seq is never lowered
                st['runs'] = (st['runs'] if st['day'] == day else 0) + 1
                st['day'] = day
            self._limit(call)
            self._dirty = True
        return 'ok', marks

    def _limit(self, keep: str):
        """ SECURITY>BBS-104 SOLL 1: pushed out only among unsigned senders """
        senders = self._data['senders']
        while len(senders) > SENDERS_MAX:
            free = [c for c, e in senders.items() if c != keep and not e['signed'] and not e['key']]
            if not free:
                if senders[keep]['signed'] or senders[keep]['key']:
                    free = [c for c in senders if c != keep]
                else:
                    free = [keep]           # every other one is protected: the new unsigned one is not kept
            del senders[min(free, key=lambda c: (senders[c]['heard'], c))]

    def known(self, call) -> dict:
        with self._lock:
            return copy.deepcopy(self._data['senders'].get(base(call)) or {})

    # ------------------------------------------------------------ send
    def next_seq(self):
        """ the next own seq, stored before the mail is built; None at the end (zzzz) or when not written """
        with self._lock:
            own = self._data['own']
            if own >= SEQ_MAX:
                return None
            self._data['own'] = own + 1
            self._dirty = True
        if self._persist and not self.save(force=True):
            with self._lock:
                self._data['own'] = own     # nothing sent with a seq that was not stored
            return None
        return own + 1

    # ------------------------------------------------------------ file
    def _path(self) -> str:
        return os.path.join(self._folder, FILE_NAME)

    def _load(self):
        path = self._path()
        try:
            if not os.path.isfile(path):
                return
            if os.path.getsize(path) > FILE_MAX:
                raise ValueError('file too big')
            with open(path, 'r', encoding='ascii') as f:
                self._data = _clean(json.load(f))
        except (OSError, ValueError, TypeError, AttributeError) as ex:
            BBS_LOG.warning(f'BBS NETX: {FILE_NAME} not read, set aside as {FILE_NAME}.bad, the seq store starts '
                            f'empty ({ex!r})')
            self._data = {'v': 1, 'own': 0, 'senders': {}}
            try:
                os.replace(path, path + '.bad')
            except OSError:
                pass            # cannot move it: the next save overwrites it, nothing of it was taken over

    def save(self, force: bool = False) -> bool:
        """ at most once a minute (force: next_seq and the stop); False if nothing was written """
        now = self._clock()
        with self._lock:
            if not self._persist or not self._dirty or (not force and now - self._saved_at < SAVE_EVERY_S):
                return False
            text = json.dumps(self._data, separators=(',', ':'), sort_keys=True)
            self._dirty, self._saved_at = False, now
        try:
            os.makedirs(self._folder, mode=0o700, exist_ok=True)
            fd, tmp = tempfile.mkstemp(prefix='.netx_seq.', dir=self._folder)
            try:
                if hasattr(os, 'fchmod'):
                    os.fchmod(fd, 0o600)
                with os.fdopen(fd, 'w', encoding='ascii') as f:
                    f.write(text)
                os.replace(tmp, self._path())
            except BaseException:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass            # the temp file is gone already; the error that matters is raised below
                raise
        except OSError as ex:
            with self._lock:
                self._dirty = True
            log_throttled(BBS_LOG, logging.WARNING, 'netx_seq_save', f'BBS NETX: {FILE_NAME} not written: {ex!r}')
            return False
        return True
