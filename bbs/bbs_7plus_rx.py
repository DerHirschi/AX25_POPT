"""
Mail attachments, stage 2 (PRIO 88): collect incoming 7PLUS parts, put the file together, store it, unpack a ZIP
on request. Spec: doc/protokolle/bbs_forward.md section 3.10; coding: doc/protokolle/7plus.md (fnc/sevenplus).

Rules (module head of fnc/sevenplus.py, KOORDINATION>BBS-92):
* offer() runs in the receive thread and only looks: PN to an own call or a bulletin (R69, receiver = its topic),
  not held, size bounded, ' go_7+.' in the text. Everything else (spool, decoding, storing, unpacking) runs in the worker thread of this class;
* the parts wait in a spool on disk (data/bbs/files/.spool/<SENDER>/<key>/), so a restart loses nothing. Limits per
  sender (open files, spool bytes, files a day) and in all; groups expire after KEEP_DAYS;
* the sender is the From of the mail: anyone writing a mail chooses it, so it is not trusted. The protection comes
  from the global limits (spool bytes, bytes and files on disk, files a day, one repair budget for all senders);
* bulletin files (R69, SECURITY>KOORDINATION-417) come from the whole network: they have a share of their own -
  a spool of their own (.spool_bl) and at most BL_SHARE of the folder, of the files a day and of the repairs -
  so a flood of bulletin files never stops the PN files to this station (they may use everything);
  the limits per sender only keep one honest sender from taking everything (SECURITY>KOORDINATION-253 M1/M2/S1);
* decoding with a sevenplus.RepairBudget per sender AND the one global budget, only when every part number is
  there, at most DECODE_TRIES times per file (a damaged set is not decoded again with every copy, S3);
* a mail without BID is recognised again by a hash of its text (S4);
* the file is stored with ax25_ft.ft_rx_guard.RxFile: plain name (sanitize_filename), created exclusively, never
  overwritten (name_<n>), never executed, rights 0644;
* a ZIP is stored as it came. Unpacking only when the sysop switched it on (pms_cfg 'attach_unzip', default off):
  limits on entries, unpacked bytes and the packing ratio, read with a counter (the sizes in the ZIP are not
  trusted), no encrypted entries, no links, no folders (plain names), into a folder of its own.
"""
import collections
import hashlib
import json
import os
import re
import stat
import threading
import time
import zipfile

from cfg.logger_config import BBS_LOG
from fnc import sevenplus

MAX_MAIL_BYTES = 160 * 1024         # a mail text looked at (a part has at most ~36 kB; a few parts in one mail)
MAX_RX_FILE = 1024 * 1024           # file size from a header
MAX_GROUPS_PER_SENDER = 8           # open (incomplete) files per sender
MAX_SPOOL_PER_SENDER = 4 * 1024 * 1024
MAX_SPOOL = 32 * 1024 * 1024
MAX_STORED = 64 * 1024 * 1024       # bytes on disk in data/bbs/files (without the spool), counted from the disk
FILES_PER_SENDER_DAY = 20
FILES_PER_DAY = 100                 # all senders together (the sender is not trusted)
DECODE_TRIES = 8                    # decodes of one file while it is not complete
BUDGET_SENDERS = 1000               # senders with an own repair budget; the oldest is dropped, never all
KEEP_DAYS = 14
QUEUE_MAX = 200
BL_TOPIC_MAX = 12                   # the topic of a bulletin as receiver (index, spool meta)
INDEX_MAX = 500                     # also the most files kept on disk (unpacked entries count): the index never
                                    # forgets a stored file (M1)
# ZIP (stage 2 option)
UNZIP_ENTRIES = 64
UNZIP_TOTAL = 8 * 1024 * 1024
UNZIP_RATIO = 100                   # unpacked bytes per packed byte, per entry and in all

SPOOL_DIR = '.spool'
SPOOL_BL_DIR = '.spool_bl'          # parts of bulletins (R69): a spool of their own
# R69 SECURITY>KOORDINATION-417: the share of bulletin files - every PN limit stays as it is for all files together
BL_MAX_SPOOL = MAX_SPOOL // 2
BL_MAX_STORED = MAX_STORED // 2
BL_INDEX_MAX = INDEX_MAX // 2       # files (unpacked entries count)
BL_FILES_PER_DAY = FILES_PER_DAY // 2
INDEX_FILE = '.files.json'
_HEAD = re.compile(rb' go_7\+\. (\d{3}) of (\d{3}) (\S{1,12}) +(\d{7}) ')
_SENDER = re.compile(r'[^A-Z0-9]')

# results of unzip()
UNZIP_OK = 'ok'
UNZIP_REFUSED = 'refused'


def _sender_dir(call) -> str:
    return _SENDER.sub('_', str(call or '').upper().split('-')[0])[:10] or 'UNKNOWN'


def _write_json(path: str, data):
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as fh:
        json.dump(data, fh)
    os.replace(tmp, path)


def _read_json(path: str, default):
    try:
        with open(path, encoding='utf-8') as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def _dir_bytes(path: str) -> int:
    total = 0
    for base, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += os.lstat(os.path.join(base, name)).st_size
            except OSError:
                pass        # removed meanwhile: counts nothing
    return total


def disk_usage(root: str) -> tuple:
    """ (files, bytes) under root without the spool and the dot files (index): what the stored files take """
    files = size = 0
    for base, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if not d.startswith('.')]
        for name in names:
            if name.startswith('.'):
                continue
            try:
                info = os.lstat(os.path.join(base, name))
            except OSError:
                continue        # removed meanwhile
            files += 1
            size += info.st_size
    return files, size


class _TwoBudgets:
    """ a repair needs a token of the sender's budget and of the global one (M2) """

    def __init__(self, own, shared):
        self._own, self._shared = own, shared

    def take(self) -> bool:
        return self._own.take() and self._shared.take()


def heads(text: bytes) -> dict:
    """ {(name83 upper, size, total): {part numbers}} from the header lines of a mail text (not checked:
        the decoder checks; this only groups) """
    found = {}
    for m in _HEAD.finditer(text):
        number, total, size = int(m.group(1)), int(m.group(2)), int(m.group(4))
        if not 1 <= number <= total <= sevenplus.MAX_PARTS:
            continue
        key = (m.group(3).decode('latin-1').upper(), size, total)
        found.setdefault(key, set()).add(number)
    return found


def _store(root: str, name: str, data: bytes) -> str:
    """ RxFile into root: plain name, exclusive, never overwritten. -> stored name or '' """
    from ax25.ax25_ft.ft_rx_guard import RxFile
    rx = RxFile({'rx_dir': root, 'rx_max_size_kb': max(1, -(-len(data) // 1024))}, name, len(data))
    if rx.open():
        return ''
    if not rx.write(data):
        rx.close()
        return ''
    final = rx.finalize()
    return os.path.basename(final) if final else ''


def unzip(data: bytes, root: str, room_bytes: int = None, room_files: int = None):
    """ Unpack a received ZIP into root (created). -> (UNZIP_OK, [stored names]) or (UNZIP_REFUSED, reason).
        All checks on the directory first; then each entry is read with a counter. room_bytes / room_files: what
        the file folder still takes (MAX_STORED, INDEX_MAX), None = no further limit. """
    import io
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
        infos = zf.infolist()
    except (zipfile.BadZipFile, ValueError, NotImplementedError, OSError, EOFError):
        return UNZIP_REFUSED, 'not a readable ZIP'
    with zf:
        files = [i for i in infos if not i.is_dir()]
        if len(infos) > UNZIP_ENTRIES:
            return UNZIP_REFUSED, f'more than {UNZIP_ENTRIES} entries'
        if any(i.flag_bits & 0x1 for i in infos):
            return UNZIP_REFUSED, 'encrypted entry'
        if any(stat.S_ISLNK(i.external_attr >> 16) for i in infos):
            return UNZIP_REFUSED, 'link entry'
        declared = sum(i.file_size for i in files)
        if declared > UNZIP_TOTAL:
            return UNZIP_REFUSED, 'too big unpacked'
        if (room_bytes is not None and declared > room_bytes) or (room_files is not None and len(files) > room_files):
            return UNZIP_REFUSED, 'file folder full'
        if declared > UNZIP_RATIO * max(len(data), 1) or any(
                i.file_size > 64 * 1024 and i.file_size > UNZIP_RATIO * max(i.compress_size, 1) for i in files):
            return UNZIP_REFUSED, 'packing ratio too high'
        unpacked = []
        total = 0
        for i in files:
            limit = min(i.file_size, UNZIP_TOTAL - total)
            try:
                with zf.open(i) as fh:
                    chunk = fh.read(limit + 1)
            except (zipfile.BadZipFile, ValueError, NotImplementedError, OSError, EOFError, RuntimeError):
                return UNZIP_REFUSED, f'entry {len(unpacked) + 1} damaged'
            if len(chunk) > limit:
                return UNZIP_REFUSED, 'entry bigger than announced'
            total += len(chunk)
            unpacked.append((i.filename.replace('\\', '/').rsplit('/', 1)[-1], chunk))
    os.makedirs(root, exist_ok=True)
    names = []
    for name, chunk in unpacked:
        stored = _store(root, name, chunk) if chunk else ''
        if chunk and not stored:
            return UNZIP_REFUSED, 'cannot store'
        if stored:
            names.append(stored)
    return UNZIP_OK, names


class SevenPlusInbox:
    """ root: folder of the received files (data/bbs/files/). own_calls(): the calls whose PN are collected.
        unzip_on(): the sysop's switch. on_change(): called by the worker after the index or the spool changed
        (stage 4: UI event bbs_attach_changed). worker=False (tests): call process() yourself. """

    def __init__(self, root: str, own_calls, unzip_on=lambda: False, clock=time.time, worker=True, on_change=None):
        self._root = os.path.abspath(root)
        self._spool = os.path.join(self._root, SPOOL_DIR)
        self._spool_bl = os.path.join(self._root, SPOOL_BL_DIR)
        self._own_calls = own_calls
        self._unzip_on = unzip_on
        self._clock = clock
        self._on_change = on_change
        self._queue = collections.deque()
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._budgets = collections.OrderedDict()
        self._shared_budget = sevenplus.RepairBudget(clock=time.monotonic)
        self._shared_budget_bl = sevenplus.RepairBudget(clock=time.monotonic)    # bulletins: their own (R69)
        self._dropped = 0
        self._worker_on = worker
        self._thread = None
        self._index = None
        self._last_expire = 0.0

    # ------------------------------------------------------------------ receive thread
    def offer(self, msg: dict) -> bool:
        """ a stored incoming mail; True when it was taken for the worker. Cheap, never raises. """
        try:
            typ = str(msg.get('message_type', '')).upper()
            if typ not in ('P', 'B') or msg.get('hold') or msg.get('flag') == 'H':
                return False
            body = msg.get('msg', b'')
            if isinstance(body, str):
                body = body.encode('latin-1', 'ignore')
            if not isinstance(body, (bytes, bytearray)) or not body or len(body) > MAX_MAIL_BYTES \
                    or b' go_7+.' not in body:
                return False
            receiver = str(msg.get('receiver', '')).upper().split('-')[0]
            if typ == 'B':
                # KOORDINATION>BBS-159 (R69): parts of a bulletin, the receiver is its topic; the limits per sender
                # and the global ones hold as for a PN (doc/protokolle/bbs_forward.md 3.10)
                receiver = receiver.strip()[:BL_TOPIC_MAX]
                if not receiver:
                    return False
            else:
                calls = {str(c).upper().split('-')[0] for c in (self._own_calls() or ())}
                if receiver not in calls:
                    return False
            item = dict(bid=str(msg.get('bid_mid') or msg.get('bid') or ''), receiver=receiver, bl=typ == 'B',
                        sender=str(msg.get('sender', '')).upper(), body=bytes(body))
            with self._lock:
                if len(self._queue) >= QUEUE_MAX:
                    self._dropped += 1
                    if self._dropped == 1:
                        BBS_LOG.warning(f'BBS 7plus RX> queue full ({QUEUE_MAX}), parts dropped until it drains')
                    return False
                self._dropped = 0
                self._queue.append(item)
            self._start()
            self._wake.set()
            return True
        except Exception as ex:     # noqa: BLE001  the mail is stored; collecting is only a side job
            BBS_LOG.error(f'BBS 7plus RX> offer failed ({type(ex).__name__})')
            return False

    def _start(self):
        if not self._worker_on or (self._thread is not None and self._thread.is_alive()):
            return
        self._thread = threading.Thread(target=self._run, name='BBS-7plus-RX', daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        self._wake.set()

    def _run(self):
        while not self._stop.is_set():
            self._wake.wait(600)
            self._wake.clear()
            try:
                self.process()
            except Exception as ex:     # noqa: BLE001  the worker must not die on one bad part
                BBS_LOG.error(f'BBS 7plus RX> worker error ({type(ex).__name__}: {ex})')

    # ------------------------------------------------------------------ worker
    def process(self) -> int:
        """ take the queued mails, expire old groups; -> mails handled """
        done = 0
        while True:
            with self._lock:
                if not self._queue:
                    break
                item = self._queue.popleft()
            self._take(item)
            done += 1
        now = self._clock()
        removed = 0
        if now - self._last_expire > 3600:
            self._last_expire = now
            removed = self.expire()
        if (done or removed) and callable(self._on_change):
            try:
                self._on_change()
            except Exception as ex:     # noqa: BLE001  a listener must not stop the worker
                BBS_LOG.error(f'BBS 7plus RX> change listener failed ({type(ex).__name__})')
        return done

    @property
    def root(self) -> str:
        """ the folder of the received files (absolute) """
        return self._root

    def _budget(self, sender: str, bl: bool = False):
        """ the sender's budget joined with the global one (bulletins: the global one of bulletins). The table is
            never emptied: the sender used longest ago is dropped, and a new sender's own budget does not help while
            the global one is spent (M2) """
        own = self._budgets.get(sender)
        if own is None:
            while len(self._budgets) >= BUDGET_SENDERS:
                self._budgets.popitem(last=False)
            own = self._budgets[sender] = sevenplus.RepairBudget()
        self._budgets.move_to_end(sender)
        return _TwoBudgets(own, self._shared_budget_bl if bl else self._shared_budget)

    def _take(self, item: dict):
        sender = _sender_dir(item['sender'])
        for key, numbers in heads(item['body']).items():
            name83, size, total = key
            if not 0 < size <= MAX_RX_FILE:
                BBS_LOG.info(f'BBS 7plus RX> {name83} from {sender}: {size} bytes, over the limit, not collected')
                continue
            group = self._group(sender, key, item)
            if group is None:
                continue
            path, meta = group
            seen = meta.setdefault('seen', list(meta['bids']))
            mark = item['bid'] or 'sha1:' + hashlib.sha1(item['body']).hexdigest()       # S4: no BID
            if mark in seen:
                continue
            spool_file = os.path.join(path, f"{len(seen) + 1:04d}.7p")
            with open(spool_file, 'wb') as fh:
                fh.write(item['body'])
            seen.append(mark)
            if item['bid']:
                meta['bids'].append(item['bid'])
            new_numbers = not numbers <= set(meta['parts'])
            meta['parts'] = sorted(set(meta['parts']) | numbers)
            _write_json(os.path.join(path, 'meta.json'), meta)
            if len(meta['parts']) >= total:
                self._try_decode(path, meta, new_numbers)

    def _group(self, sender: str, key, item):
        """ (folder, meta) of this file of this sender, created within the limits; None: over a limit """
        name83, size, total = key
        digest = hashlib.sha1(f'{name83}|{size}|{total}'.encode()).hexdigest()[:16]
        bl = bool(item.get('bl'))
        spool = self._spool_bl if bl else self._spool
        sender_path = os.path.join(spool, sender)
        path = os.path.join(sender_path, digest)
        meta = _read_json(os.path.join(path, 'meta.json'), None)
        if meta is None:
            open_groups = len(os.listdir(sender_path)) if os.path.isdir(sender_path) else 0
            if open_groups >= MAX_GROUPS_PER_SENDER:
                BBS_LOG.warning(f'BBS 7plus RX> {sender}: {open_groups} files open, {name83} not collected')
                return None
            meta = dict(name83=name83, size=size, total=total, parts=[], bids=[], sender=item['sender'],
                        receiver=item['receiver'], first=self._clock(), noted=False, bl=bl)
        body = len(item['body'])
        spools = sum(_dir_bytes(d) for d in (self._spool, self._spool_bl) if os.path.isdir(d))
        if (os.path.isdir(sender_path) and _dir_bytes(sender_path) + body > MAX_SPOOL_PER_SENDER) or \
                spools + body > MAX_SPOOL or \
                (bl and os.path.isdir(spool) and _dir_bytes(spool) + body > BL_MAX_SPOOL):
            BBS_LOG.warning(f'BBS 7plus RX> spool full for {sender}, part of {name83} not collected')
            return None
        os.makedirs(path, exist_ok=True)
        return path, meta

    def _try_decode(self, path: str, meta: dict, new_numbers: bool = True):
        tries = int(meta.get('tries', 0))
        if tries >= DECODE_TRIES and not new_numbers:
            return                                          # S3: waits for a new part number or expiry
        meta['tries'] = tries + 1
        _write_json(os.path.join(path, 'meta.json'), meta)
        texts = []
        for name in sorted(os.listdir(path)):
            if name.endswith('.7p'):
                with open(os.path.join(path, name), 'rb') as fh:
                    texts.append(fh.read())
        sender = _sender_dir(meta['sender'])
        results = sevenplus.decode_mails(texts, max_size=MAX_RX_FILE, max_parts=meta['total'], max_files=8,
                                         budget=self._budget(sender, bool(meta.get('bl'))))
        for res in results:
            if res.name83.upper() != meta['name83'] or res.size != meta['size']:
                continue
            if res.complete:
                self._deliver(res, meta)
                self._drop_group(path)
                return
            if not meta.get('noted'):
                meta['noted'] = True
                _write_json(os.path.join(path, 'meta.json'), meta)
                BBS_LOG.info(f"BBS 7plus RX> {res.name} from {sender}: damaged lines in parts "
                             f"{sorted(res.missing_lines)}, waiting for a correction or a new copy")
            if meta['tries'] == DECODE_TRIES:
                BBS_LOG.info(f"BBS 7plus RX> {res.name} from {sender}: {DECODE_TRIES} decodes without success, "
                             f"decoded again only with a new part number")

    def _drop_group(self, path: str):
        for name in os.listdir(path):
            os.remove(os.path.join(path, name))
        os.rmdir(path)
        parent = os.path.dirname(path)
        if not os.listdir(parent):
            os.rmdir(parent)

    def _deliver(self, res, meta: dict):
        sender = _sender_dir(meta['sender'])
        now = self._clock()
        with self._lock:
            index = list(self._load_index())
        files, used = disk_usage(self._root)
        if used + res.size > MAX_STORED or files + 1 > INDEX_MAX:
            BBS_LOG.warning(f'BBS 7plus RX> {res.name} from {sender} complete, but the file folder is full '
                            f'({files} files, {used} bytes; at most {INDEX_MAX} files, '
                            f'{MAX_STORED // (1024 * 1024)} MiB): not stored')
            return
        bl = bool(meta.get('bl'))
        if bl:
            bl_files, bl_used = self._bl_usage(index)
            if bl_used + res.size > BL_MAX_STORED or bl_files + 1 > BL_INDEX_MAX:
                BBS_LOG.warning(f'BBS 7plus RX> {res.name} from {sender} complete, but the share of bulletin files '
                                f'is full ({bl_files} files, {bl_used} bytes; at most {BL_INDEX_MAX} files, '
                                f'{BL_MAX_STORED // (1024 * 1024)} MiB): not stored')
                return
        today = [e for e in index if now - e.get('time', 0) < 86400]
        if bl and sum(1 for e in today if e.get('bl')) >= BL_FILES_PER_DAY:
            BBS_LOG.warning(f'BBS 7plus RX> {res.name} from {sender}: {BL_FILES_PER_DAY} bulletin files today, '
                            f'not stored')
            return
        if len(today) >= FILES_PER_DAY:
            BBS_LOG.warning(f'BBS 7plus RX> {res.name} from {sender}: {FILES_PER_DAY} files today from all '
                            f'senders, not stored')
            return
        if sum(1 for e in today if e.get('sender') == meta['sender']) >= FILES_PER_SENDER_DAY:
            BBS_LOG.warning(f'BBS 7plus RX> {res.name} from {sender}: more than {FILES_PER_SENDER_DAY} files '
                            f'today, not stored')
            return
        stored = _store(self._root, res.name, res.data)
        if not stored:
            BBS_LOG.error(f'BBS 7plus RX> {res.name} from {sender}: cannot store')
            return
        entry = dict(name=stored, bytes=res.size, sender=meta['sender'], receiver=meta['receiver'],
                     bids=[b for b in meta['bids'] if b], time=now, repaired=res.repaired, unpacked=[], unzip='',
                     bl=bl)
        if stored.lower().endswith('.zip') and self._unzip_on():
            folder = os.path.join(self._root, os.path.splitext(stored)[0] + '_zip')
            if os.path.lexists(folder):
                folder = os.path.join(self._root, stored.replace('.', '_') + f'_{int(now)}')
            files, used = disk_usage(self._root)
            room_bytes, room_files = MAX_STORED - used, INDEX_MAX - files
            if bl:
                bl_files, bl_used = self._bl_usage(index, extra=stored)
                room_bytes = min(room_bytes, BL_MAX_STORED - bl_used)
                room_files = min(room_files, BL_INDEX_MAX - bl_files)
            result, detail = unzip(res.data, folder, room_bytes=room_bytes, room_files=room_files)
            entry['unzip'] = result if result == UNZIP_OK else f'{result}: {detail}'
            if result == UNZIP_OK:
                entry['unpacked'] = [os.path.join(os.path.basename(folder), n) for n in detail]
                entry['bytes'] += sum(os.path.getsize(os.path.join(folder, n)) for n in detail)
            else:
                BBS_LOG.warning(f'BBS 7plus RX> {stored}: not unpacked ({detail})')
        with self._lock:
            index = (list(self._load_index()) + [entry])[-INDEX_MAX:]
            self._index = index
            _write_json(os.path.join(self._root, INDEX_FILE), index)
        BBS_LOG.info(f"BBS 7plus RX> {stored} ({res.size} bytes) from {meta['sender']} for {meta['receiver']} "
                     f"stored{' and unpacked' if entry['unpacked'] else ''}")

    def _bl_usage(self, index, extra: str = '') -> tuple:
        """ (files, bytes) of the bulletin files still on disk (index entries with bl; unpacked entries count; a
            file the sysop removed no longer counts). extra: a file just stored, not yet in the index """
        names = [extra] if extra else []
        for entry in index:
            if entry.get('bl'):
                names += [entry.get('name')] + list(entry.get('unpacked') or ())
        files = size = 0
        for name in names:
            if not isinstance(name, str) or not name:
                continue
            try:
                info = os.lstat(os.path.join(self._root, name))
            except OSError:
                continue            # removed by the sysop
            files += 1
            size += info.st_size
        return files, size

    def _spool_groups(self):
        """ (sender, folder of the sender) of both spools, PN first """
        for spool in (self._spool, self._spool_bl):
            if os.path.isdir(spool):
                for sender in sorted(os.listdir(spool)):
                    yield sender, os.path.join(spool, sender)

    def expire(self) -> int:
        """ remove groups older than KEEP_DAYS; -> groups removed """
        removed = 0
        limit = self._clock() - KEEP_DAYS * 86400
        for sender, sender_path in list(self._spool_groups()):
            for digest in list(os.listdir(sender_path)) if os.path.isdir(sender_path) else ():
                path = os.path.join(sender_path, digest)
                meta = _read_json(os.path.join(path, 'meta.json'), {})
                if meta.get('first', 0) < limit:
                    missing = sorted(set(range(1, int(meta.get('total', 0)) + 1)) - set(meta.get('parts', ())))
                    BBS_LOG.info(f"BBS 7plus RX> {meta.get('name83', digest)} from {sender} expired, "
                                 f"parts missing: {missing}")
                    self._drop_group(path)
                    removed += 1
        return removed

    # ------------------------------------------------------------------ read (facade)
    def _load_index(self) -> list:
        if self._index is None:
            data = _read_json(os.path.join(self._root, INDEX_FILE), [])
            self._index = [e for e in data if isinstance(e, dict)] if isinstance(data, list) else []
        return self._index

    def files(self) -> list:
        """ the stored files, newest last (copies) """
        with self._lock:
            return [dict(e) for e in self._load_index()]

    def pending(self) -> list:
        """ the files being collected: sender, name83, size, total, parts found, first time; missing (the part
            numbers not found yet) and expires (epoch: first + KEEP_DAYS, then expire() drops it) """
        out = []
        for _sender, sender_path in self._spool_groups():
            for digest in sorted(os.listdir(sender_path)) if os.path.isdir(sender_path) else ():
                meta = _read_json(os.path.join(sender_path, digest, 'meta.json'), None)
                if meta:
                    row = {k: meta.get(k) for k in ('sender', 'receiver', 'name83', 'size', 'total', 'parts', 'first')}
                    try:
                        row['missing'] = sorted(set(range(1, int(meta.get('total') or 0) + 1))
                                                - set(meta.get('parts') or ()))
                        row['expires'] = float(meta.get('first') or 0) + KEEP_DAYS * 86400
                    except (TypeError, ValueError):     # a damaged meta file: shown without them
                        row['missing'], row['expires'] = [], None
                    out.append(row)
        return out
