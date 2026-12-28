"""
NETX S1 (bbs_netx.md 3.9.1): intake of service mails.

A private mail to a service user (NETX, WP) of the own box that came in by the regular forward from a partner is
never stored in the mail tables: the forward session hands it here (take). It is kept as one file in the service
folder <bbs data>/bbs_service/<kind>/<BID>.msg (JSON, mode 0600, written atomically) for KEEP_S, bounded by
FILES_MAX and BYTES_MAX (oldest first out), and read by the reader of its kind in the BBS cron (run), never in the
forward session or the Tk thread. Local hand-in (BBS.check_address) and the passive forward never come here.

    service_kind(msg, own_call)   -> 'NETX' / 'WP' / ''   the mail is one for the intake
    ServiceMail(folder)           .take(msg, partner) / .run() / .cron() / .entries(kind) / .register(kind, fnc)

A reader is fnc(record) -> None; record = dict(bid, kind, partner, ts, sender, sender_bbs, subject, path,
header, msg) with header/msg as bytes. A reader error never loses the mail (it stays, one ERROR line).
"""
import hashlib
import json
import logging
import os
import re
import threading
import time

from cfg.log_helpers import log_throttled
from cfg.logger_config import BBS_LOG

SERVICE_USERS = ('NETX', 'WP')
FOLDER_NAME = 'bbs_service'
EXT = '.msg'
FILE_MODE = 0o600
KEEP_S = 7 * 86400              # 7 days in the folder
FILES_MAX = 2000
BYTES_MAX = 32 * 1024 * 1024
MAIL_MAX = 64 * 1024            # a reader never looks at more (2.3); the file keeps the mail up to this size
LINES_MAX = 1000                # SECURITY>BBS-94 SOLL 4: cut when kept, before any reader
RUN_MAX = 20                    # mails read per run (main cron budget)
PENDING_MAX = 500
PURGE_EVERY_S = 3600
LOG_TAG = 'BBS service: '
_NAME_RE = re.compile(r'^[A-Za-z0-9_\-]{1,12}\Z')       # SECURITY>BBS-94 MUSS 3: a BID used as a file name
BID_MAX = 64
_TEXT_KEYS = ('sender', 'sender_bbs', 'subject')


def _base(value) -> str:
    """ 'md1bbs-3.#ab.deu.eu' -> 'MD1BBS' """
    text = value.decode('latin-1', 'replace') if isinstance(value, bytes) else str(value or '')
    return text.strip().upper().split('.')[0].split('-')[0]


def is_service_address(user, bbs, own_call) -> str:
    """ SECURITY>BBS-94 SOLL 1, the one check of every way (hook, check_address, local store, passive forward):
        the service user ('NETX' / 'WP') when user (no SSID, any case) is one and bbs is empty or has the own base
        call ('NETX-1', 'netx', 'WP' @ 'OWN.#XX.DEU.EU'), else '' """
    user = _base(user)
    if user not in SERVICE_USERS:
        return ''
    bbs = _base(bbs)
    if not bbs:
        return user
    own = _base(own_call)
    return user if own and bbs == own else ''


def service_kind(msg: dict, own_call: str) -> str:
    """ the service user of a private mail to the own box, '' for every other mail """
    if not isinstance(msg, dict) or str(msg.get('message_type', '')).upper() != 'P':
        return ''
    return is_service_address(msg.get('receiver', ''), msg.get('recipient_bbs') or msg.get('recipient_bbs_call')
                              or '', own_call)


def file_name(bid: str) -> str:
    """ MUSS 3: the BID itself only when it is [A-Za-z0-9_-]{1,12}, else 'h' + 16 hex digits of its SHA-256 """
    if _NAME_RE.match(bid):
        return bid
    return 'h' + hashlib.sha256(bid.encode('utf-8', 'replace')).hexdigest()[:16]


def _cut_lines(data: bytes) -> bytes:
    data = data[:MAIL_MAX]
    parts = data.split(b'\r')
    return b'\r'.join(parts[:LINES_MAX]) if len(parts) > LINES_MAX else data


def _as_bytes(value) -> bytes:
    if isinstance(value, (bytes, bytearray)):
        return bytes(value)
    return str(value or '').encode('latin-1', 'replace')


def _text(value, limit: int = 256) -> str:
    text = value.decode('latin-1', 'replace') if isinstance(value, bytes) else str(value or '')
    return ''.join(ch if ch.isprintable() else '?' for ch in text)[:limit]


class ServiceMail:
    def __init__(self, folder: str, clock=time.time):
        self._root = os.path.join(folder, FOLDER_NAME)
        self._clock = clock
        self._lock = threading.Lock()
        self._readers = {}
        self._pending = []              # (kind, bid) waiting for the reader
        self._next_purge = 0.0

    @property
    def root(self) -> str:
        return self._root

    def register(self, kind: str, fnc):
        """ the reader of a kind (NETX: S3/S4, WP: T1); without one the mail is only kept """
        self._readers[str(kind).upper()] = fnc

    # ------------------------------------------------------------------ take (forward session)
    def take(self, msg: dict, kind: str, partner: str) -> bool:
        """ keep the mail in the folder and queue it for its reader. False (nothing kept) for a bad BID or kind;
            the caller then refuses nothing more - the BID is known, the partner gets no second copy """
        kind = str(kind or '').upper()
        bid = _text(msg.get('bid_mid', ''), BID_MAX + 1).strip()
        if kind not in SERVICE_USERS or not bid or len(bid) > BID_MAX:
            BBS_LOG.warning(LOG_TAG + f'{kind or "?"} mail with a bad BID {bid!r} from {_text(partner, 12)} dropped')
            return False
        record = {'bid': bid, 'kind': kind, 'partner': _base(partner), 'ts': float(self._clock()),
                  'path': [_text(p, 128) for p in list(msg.get('path') or [])[:64]],
                  'header': _cut_lines(_as_bytes(msg.get('header', b''))).decode('latin-1'),
                  'msg': _cut_lines(_as_bytes(msg.get('msg', b''))).decode('latin-1')}
        for key in _TEXT_KEYS:
            record[key] = _text(msg.get(key, ''))
        try:
            self._write(kind, bid, record)
        except OSError as ex:
            BBS_LOG.error(LOG_TAG + f'{kind} mail {bid} from {record["partner"]} not kept: {ex!r}')
            return False
        with self._lock:
            if len(self._pending) < PENDING_MAX:
                self._pending.append((kind, bid))
        BBS_LOG.info(LOG_TAG + f'{kind} mail {bid} from partner {record["partner"]} taken '
                               f'({len(record["msg"])} bytes)')
        return True

    def _dir(self, kind: str) -> str:
        return os.path.join(self._root, kind)

    def _write(self, kind: str, bid: str, record: dict):
        folder = self._dir(kind)
        os.makedirs(folder, mode=0o700, exist_ok=True)
        path = os.path.join(folder, file_name(bid) + EXT)
        tmp = path + '.tmp'
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, FILE_MODE)
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                json.dump(record, f, ensure_ascii=False)
            os.replace(tmp, path)
            os.utime(path, (record['ts'], record['ts']))     # the purge goes by the time taken (clock of the BBS)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)

    def read(self, kind: str, bid: str):
        """ the kept record (header / msg as bytes) or None """
        bid = str(bid or '')
        if not bid or str(kind).upper() not in SERVICE_USERS:
            return None
        try:
            with open(os.path.join(self._dir(str(kind).upper()), file_name(bid) + EXT), encoding='utf-8') as f:
                record = json.load(f)
        except (OSError, ValueError):
            return None
        if not isinstance(record, dict) or record.get('bid') != bid:
            return None
        record['header'] = str(record.get('header', '')).encode('latin-1', 'replace')
        record['msg'] = str(record.get('msg', '')).encode('latin-1', 'replace')
        return record

    # ------------------------------------------------------------------ run / cron (BBS main cron)
    def run(self, limit: int = RUN_MAX) -> int:
        """ hand the waiting mails to their readers; -> number read """
        done = 0
        while done < limit:
            with self._lock:
                if not self._pending:
                    break
                kind, bid = self._pending.pop(0)
            reader = self._readers.get(kind)
            if reader is None:
                continue
            record = self.read(kind, bid)
            if record is None:
                continue
            try:
                reader(record)
            except Exception as ex:     # noqa: BLE001 - a reader never loses the mail: it stays in the folder
                log_throttled(BBS_LOG, logging.ERROR, f'service_reader_{kind}',
                              LOG_TAG + f'{kind} reader failed on {bid}: {ex!r}', exc_info=True)
            done += 1
        return done

    def cron(self, now=None) -> int:
        """ once an hour: drop files older than KEEP_S, then the oldest above FILES_MAX / BYTES_MAX; -> dropped """
        now = self._clock() if now is None else now
        if now < self._next_purge:
            return 0
        self._next_purge = now + PURGE_EVERY_S
        files = self._files()
        drop = [f for f in files if now - f[0] > KEEP_S]
        rest = [f for f in files if now - f[0] <= KEEP_S]
        size = sum(f[1] for f in rest)
        while rest and (len(rest) > FILES_MAX or size > BYTES_MAX):
            oldest = rest.pop(0)
            size -= oldest[1]
            drop.append(oldest)
        for _mtime, _size, path in drop:
            try:
                os.remove(path)
            except OSError:
                pass            # gone meanwhile (another purge): nothing to drop
        if drop:
            BBS_LOG.info(LOG_TAG + f'{len(drop)} service mail(s) dropped (older than 7 days or over the bound)')
        return len(drop)

    def _files(self) -> list:
        """ [(mtime, size, path)] of every kept mail, oldest first """
        out = []
        for kind in SERVICE_USERS:
            folder = self._dir(kind)
            try:
                names = os.listdir(folder)
            except OSError:
                continue
            for name in names:
                if not name.endswith(EXT):
                    continue
                path = os.path.join(folder, name)
                try:
                    st = os.stat(path)
                except OSError:
                    continue
                out.append((st.st_mtime, st.st_size, path))
        out.sort()
        return out

    def entries(self, kind: str = '') -> list:
        """ [dict(kind, name, ts, size)] newest first, for the BBS window (S6); name = file_name(BID) """
        out = []
        for mtime, size, path in self._files():
            this = os.path.basename(os.path.dirname(path))
            if kind and this != str(kind).upper():
                continue
            out.append({'kind': this, 'name': os.path.basename(path)[:-len(EXT)], 'ts': mtime, 'size': size})
        return out[::-1]

    def pending(self) -> int:
        with self._lock:
            return len(self._pending)
