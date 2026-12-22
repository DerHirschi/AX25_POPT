"""
PRIO 76 U2: signatures for PRP datagrams over UI frames (no connection, no login). Tk-free.

No encryption (amateur radio): content and header stay readable, the tag proves origin and freshness only.

Key: 16 random bytes per station pair, entered at BOTH ends locally (SECURITY>PRP-23 MUSS-1: never sent, not
even over a signed admin connection - it is readable there). Kept in data/prp_ui_keys.json (0600, atomic,
not in popt_cfg, never readable remotely: DENIED_NAMES of the admin file module).

Tag (6 B) = HMAC-SHA256(key, LABEL | from > to | service | request id | counter (4) | [request counter (4)]
| data)[:6]. From and to are in the tag (a frame of A to B is no frame of B to A with the same key). Every
direction has its own counter; the receiver keeps the last accepted one on disk. An answer also carries the
counter of the request it answers (SOLL-3: the 1-byte request id alone would match an old answer after 256
requests).

Order (SOLL-2): a counter is written to disk (fsync) BEFORE the frame is sent or the request is carried out;
when writing fails nothing is sent / carried out (fail closed, B-0318).

Bad tags (SOLL-1): the sender call of a UI frame can be forged, a lock would lock the real owner out. So valid
tags are always accepted; after FAIL_LIMIT bad tags of one base call in FAIL_WINDOW_S only the logging and the
security notice of further bad tags pause for FAIL_QUIET_S. A 48-bit tag cannot be guessed at radio rates.
"""
import hashlib
import hmac
import json
import logging
import os
import re
import threading
import time

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

KEY_LEN       = 16
TAG_LEN       = 6
CTR_MAX       = 0xFFFFFFFF
LABEL         = b'PRP-UI|v1|'
LABEL_OBJ     = b'PRP-UI-OBJ|v1|'    # OCTL frames of appendix C (own label: never valid as an OPT 40 tag)
FILE_NAME     = 'prp_ui_keys.json'
FILE_VERSION  = 1
FAIL_LIMIT    = 5
FAIL_WINDOW_S = 600.0
FAIL_QUIET_S  = 1800.0

_HEX_SEP = re.compile(r'[\s:\-]')


def _fsync_dir(path):
    """ make the rename durable (power loss after os.replace would bring the old counter back - replay,
    SECURITY>PRP-24 SOLL-B). POSIX only; an error is logged, not raised: the file itself is written. """
    if os.name == 'nt':
        return
    try:
        fd = os.open(os.path.dirname(os.path.abspath(path)), os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    except OSError as ex:
        log_throttled(logger, logging.WARNING, ('prp_ui_dir_fsync', type(ex).__name__),
                      f"PRP-UI: folder of {os.path.basename(path)} not synced ({type(ex).__name__})")


def new_key() -> bytes:
    return os.urandom(KEY_LEN)


def parse_key(text) -> bytes:
    """ '1a2b 3c4d …' (32 hex digits, spaces, '-' and ':' allowed) -> 16 bytes; ValueError otherwise """
    raw = _HEX_SEP.sub('', str(text or ''))
    if len(raw) != KEY_LEN * 2:
        raise ValueError(f'key needs {KEY_LEN * 2} hex digits')
    return bytes.fromhex(raw)


def format_key(key: bytes) -> str:
    """ 16 bytes -> '1a2b-3c4d-…' (8 groups of 4 hex digits, for typing it in at the other end) """
    raw = bytes(key).hex()
    return '-'.join(raw[i:i + 4] for i in range(0, len(raw), 4))


def norm_call(call) -> str:
    return str(call or '').strip().upper()


def base_call(call) -> str:
    return norm_call(call).split('-')[0]


def pair_id(own, peer) -> str:
    """ one key per pair, the same at both ends: the two exact calls (with SSID), sorted """
    a, b = norm_call(own), norm_call(peer)
    if not a or not b or a == b:
        raise ValueError('pair needs two different calls')
    return '|'.join(sorted((a, b)))


def make_tag(key: bytes, frm, to, service: int, req_id: int, counter: int, data: bytes,
             req_counter=None) -> bytes:
    msg = bytearray(LABEL)
    msg += norm_call(frm).encode('ascii', 'replace') + b'>' + norm_call(to).encode('ascii', 'replace') + b'|'
    msg += bytes((int(service) & 0xFF, int(req_id) & 0xFF))
    msg += (int(counter) & CTR_MAX).to_bytes(4, 'big')
    if req_counter is None:
        msg += b'\x00'
    else:
        msg += b'\x01' + (int(req_counter) & CTR_MAX).to_bytes(4, 'big')
    msg += bytes(data or b'')
    return hmac.new(bytes(key), bytes(msg), hashlib.sha256).digest()[:TAG_LEN]


def make_obj_tag(key: bytes, frm, to, opt: int, typ: int, oid: bytes, counter: int, fields: bytes) -> bytes:
    """ appendix C.3: tag of a directed OCTL frame """
    msg = bytearray(LABEL_OBJ)
    msg += norm_call(frm).encode('ascii', 'replace') + b'>' + norm_call(to).encode('ascii', 'replace') + b'|'
    msg += bytes((int(opt) & 0xFF, int(typ) & 0xFF)) + bytes(oid)
    msg += (int(counter) & CTR_MAX).to_bytes(4, 'big')
    msg += bytes(fields or b'')
    return hmac.new(bytes(key), bytes(msg), hashlib.sha256).digest()[:TAG_LEN]


class UISigStore:
    """ keys and counters of all pairs; thread-safe. Every change goes to disk before it takes effect. """

    def __init__(self, path: str, clock=time.time, security=None):
        self._path = path
        self._clock = clock
        self._security = security           # callable -> security engine (tests); default core.security
        self._lock = threading.RLock()
        self._pairs = {}                    # pair id -> {'key': hex, 'ctr': {'A>B': last}}
        self._loaded = False
        self._broken = False                # unreadable file: nothing is signed or accepted
        self._fails = {}                    # base call -> [times of bad tags]
        self._quiet_until = {}              # base call -> no log/notice of bad tags before

    # ------------------------------------------------------------------ file
    def _load(self):
        if self._loaded:
            return
        self._loaded = True
        if not os.path.exists(self._path):
            return
        try:
            with open(self._path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            pairs = data.get('pairs') if isinstance(data, dict) else None
            if not isinstance(pairs, dict):
                raise ValueError('no pairs')
            for pid, entry in pairs.items():
                key = parse_key(entry.get('key', '')) if isinstance(entry, dict) else None
                ctr = entry.get('ctr', {}) if isinstance(entry, dict) else None
                if key is None or not isinstance(ctr, dict) or not all(
                        isinstance(v, int) and 0 <= v <= CTR_MAX for v in ctr.values()):
                    raise ValueError('bad entry')
                self._pairs[str(pid)] = {'key': key.hex(), 'ctr': {str(k): int(v) for k, v in ctr.items()}}
        except Exception as ex:
            # counters unknown: accepting anything could replay old frames - nothing is signed or accepted
            # until the sysop looks at it (the file stays as it is)
            self._pairs = {}
            self._broken = True
            logger.error(f"PRP-UI: {os.path.basename(self._path)} not readable ({type(ex).__name__}), "
                         f"UI datagrams off until the file is fixed or removed")

    def _save(self):
        """ atomic, 0600, fsync; OSError goes to the caller """
        tmp = self._path + '.tmp'
        data = json.dumps({'version': FILE_VERSION, 'pairs': self._pairs}, ensure_ascii=True, indent=1)
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                # an old .tmp keeps its rights under O_CREAT: set 0600 before a key is written, or fail
                if hasattr(os, 'fchmod'):     # not on Windows before 3.13 (no Unix rights there)
                    os.fchmod(f.fileno(), 0o600)
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
        except BaseException:
            try:
                os.remove(tmp)
            except OSError:  # cleanup only: the error is raised below, the caller logs and refuses
                pass
            raise
        os.replace(tmp, self._path)
        _fsync_dir(self._path)

    # ------------------------------------------------------------------ keys (local only)
    @property
    def usable(self) -> bool:
        with self._lock:
            self._load()
            return not self._broken

    def pairs(self) -> list:
        """ [(call, call)] of every pair with a key, sorted (for the settings; never the keys) """
        with self._lock:
            self._load()
            return sorted(tuple(pid.split('|', 1)) for pid in self._pairs)

    def has_key(self, own, peer) -> bool:
        with self._lock:
            self._load()
            try:
                return pair_id(own, peer) in self._pairs
            except ValueError:
                return False

    def set_key(self, own, peer, key: bytes):
        """ local setting only. A new key starts both counters at 0 (the other end enters the same key). """
        key = bytes(key)
        if len(key) != KEY_LEN:
            raise ValueError('key length')
        with self._lock:
            self._load()
            if self._broken:
                raise OSError('key file not readable')
            pid = pair_id(own, peer)
            old = self._pairs.get(pid)
            self._pairs[pid] = {'key': key.hex(), 'ctr': {}}
            try:
                self._save()
            except BaseException:
                if old is None:
                    self._pairs.pop(pid, None)
                else:
                    self._pairs[pid] = old
                raise

    def remove_key(self, own, peer):
        with self._lock:
            self._load()
            if self._broken:
                raise OSError('key file not readable')
            pid = pair_id(own, peer)
            old = self._pairs.pop(pid, None)
            if old is None:
                return
            try:
                self._save()
            except BaseException:
                self._pairs[pid] = old
                raise

    # ------------------------------------------------------------------ sign / verify
    def sign(self, own, peer, service: int, req_id: int, data: bytes, req_counter=None) -> tuple:
        """ -> (counter, tag) for a frame own -> peer. The counter is on disk before this returns; any error
        raises (the caller does not send). """
        return self._sign(own, peer, lambda key, ctr: make_tag(key, own, peer, service, req_id, ctr, data,
                                                               req_counter))

    def sign_obj(self, own, peer, opt: int, typ: int, oid: bytes, fields: bytes) -> tuple:
        """ appendix C: (counter, tag) for a directed OCTL own -> peer; same counter space as sign() """
        return self._sign(own, peer, lambda key, ctr: make_obj_tag(key, own, peer, opt, typ, oid, ctr, fields))

    def _sign(self, own, peer, make) -> tuple:
        with self._lock:
            self._load()
            if self._broken:
                raise OSError('key file not readable')
            pid = pair_id(own, peer)
            entry = self._pairs.get(pid)
            if entry is None:
                raise KeyError('no key for this pair')
            direction = f'{norm_call(own)}>{norm_call(peer)}'
            counter = entry['ctr'].get(direction, 0) + 1
            if counter > CTR_MAX:
                raise OverflowError('counter used up, set a new key')
            entry['ctr'][direction] = counter
            try:
                self._save()
            except BaseException:
                entry['ctr'][direction] = counter - 1
                raise
            return counter, make(bytes.fromhex(entry['key']), counter)

    def verify(self, peer, own, service: int, req_id: int, counter: int, data: bytes, tag: bytes,
               req_counter=None, ip=None) -> bool:
        """ frame peer -> own. True only with our key, a valid tag and a counter above the last one, and only
        after the new counter is on disk. Every error: False (fail closed). """
        return self._verify(peer, own, counter, tag, ip,
                            lambda key: make_tag(key, peer, own, service, req_id, counter, data, req_counter))

    def verify_obj(self, peer, own, opt: int, typ: int, oid: bytes, counter: int, fields: bytes, tag: bytes,
                   ip=None) -> bool:
        """ appendix C: directed OCTL peer -> own, same rules and counter space as verify() """
        return self._verify(peer, own, counter, tag, ip,
                            lambda key: make_obj_tag(key, peer, own, opt, typ, oid, counter, fields))

    def _verify(self, peer, own, counter, tag, ip, make) -> bool:
        try:
            with self._lock:
                self._load()
                if self._broken:
                    return False
                try:
                    pid = pair_id(own, peer)
                except ValueError:
                    return False
                entry = self._pairs.get(pid)
                if entry is None:
                    return False            # unknown pair: dropped without a word (no store, no answer)
                want = make(bytes.fromhex(entry['key']))
                if not hmac.compare_digest(want, bytes(tag or b'')):
                    self._bad_tag(peer, ip)
                    return False
                direction = f'{norm_call(peer)}>{norm_call(own)}'
                last = entry['ctr'].get(direction, 0)
                if not isinstance(counter, int) or counter <= last or counter > CTR_MAX:
                    log_throttled(logger, logging.INFO, ('prp_ui_replay', base_call(peer)),
                                  f"PRP-UI: old counter from {norm_call(peer)} ({counter} <= {last}), dropped")
                    return False
                entry['ctr'][direction] = counter
                try:
                    self._save()
                except BaseException:
                    entry['ctr'][direction] = last
                    raise
                return True
        except Exception as ex:
            log_throttled(logger, logging.WARNING, ('prp_ui_verify', type(ex).__name__),
                          f"PRP-UI: check failed ({type(ex).__name__}), frame dropped")
            return False

    # ------------------------------------------------------------------ bad tags
    def _get_security(self):
        if self._security is not None:
            return self._security()
        from core.security import get_security
        return get_security()

    def _bad_tag(self, peer, ip):
        base = base_call(peer)
        now = self._clock()
        fails = [t for t in self._fails.get(base, []) if now - t < FAIL_WINDOW_S]
        fails.append(now)
        self._fails[base] = fails[-FAIL_LIMIT * 4:]
        if now < self._quiet_until.get(base, 0.0):
            return                          # paused: counted, not logged (SOLL-1)
        if len(fails) >= FAIL_LIMIT:
            self._quiet_until[base] = now + FAIL_QUIET_S
            logger.warning(f"PRP-UI: {len(fails)} bad tags from {base} in {int(FAIL_WINDOW_S)} s, further ones "
                           f"not logged for {int(FAIL_QUIET_S // 60)} min (valid frames still accepted)")
        else:
            log_throttled(logger, logging.WARNING, ('prp_ui_bad_tag', base),
                          f"PRP-UI: bad tag from {norm_call(peer)}, frame dropped")
        try:
            sec = self._get_security()
            sec.notice('prp', 'prp_ui_bad_tag', severity='warn', ref=f'call:{base}',
                       text=f'PRP-UI datagram from {norm_call(peer)} with a wrong signature dropped')
            if ip:
                sec.report('axip', ip, 'prp_ui_bad_tag')
        except Exception as ex:
            log_throttled(logger, logging.WARNING, ('prp_ui_bad_tag_notice', type(ex).__name__),
                          f"PRP-UI: security notice failed ({type(ex).__name__})")
