"""
Mail attachments, stage 1 (PRIO 88): send a file as 7PLUS parts, one ordinary text mail per part.
Spec: doc/protokolle/bbs_forward.md section 3.9; format: doc/protokolle/7plus.md (fnc/sevenplus).

Every box in the network forwards 7PLUS parts as normal mails, so this needs nothing from the partner.
Rules:
* Tk-free; called from a worker thread (message center facade), never from the Tk or a port thread;
* all checks (sender, address, size, name, encoding) before the first mail is stored: a bad request stores
  nothing. The route is checked with part 1: if part 1 cannot be queued, it gets flag 'DL' and nothing else
  is stored. A later part that fails (DB error) is reported as 'bbs_7p_partial' with the parts that went;
* PN and bulletins (KOORDINATION>BBS-159, R69): a bulletin goes to every box of its area, so it has its own,
  smaller limits (size, parts; set by the sysop in pms_cfg) and a day limit per sender (BlDayCount);
* the file is read with a size limit before reading (stat) and after (read at most limit + 1 bytes);
* the result keys are string keys of cfg/string_tab_bbs (bbs_7p_*);
* ZIP (KOORDINATION>BBS-92): before the 7PLUS coding the files can be packed with zipfile/deflate. One file
  becomes NAME.zip (only when that is smaller), several files always go in one ZIP; a file that is compressed
  already (zip, gz, 7z, jpg, png, mp3 ...) is not packed again. Entries carry only plain names. A ZIP with
  encrypted entries is refused (no encryption on the air). The size limit holds for the result.
"""
import io
import os
import stat
import time
import zipfile

from cfg.logger_config import BBS_LOG
from bbs.bbs_cfg_check import ATTACH_BL_LIMITS, ATTACH_PN_LIMITS
from fnc import sevenplus

MAX_FILE = 512 * 1024                   # bytes per file in stage 1 (question 3: ~60 parts, hours at 1200 Bd)
PART_LINES = sevenplus.DEFAULT_SPLIT    # 138 code lines = 8556 bytes, about 9.8 kB of text per mail
SUBJECT_MAX = 80                        # = bbs_charset.SUBJECT_MAX_BIN: the title of a binary (FA) proposal
PREFIX_MAX = 30
NAME_MAX = 40
MARK = '7+'
MAX_INPUT = 8 * 1024 * 1024             # bytes read in all before packing (the result must fit MAX_FILE)
MAX_FILES = 32                          # files in one sending (one ZIP)
PACKED_EXT = ('zip', 'gz', 'tgz', 'bz2', 'xz', 'lzh', 'lha', '7z', 'rar', 'zst', 'jpg', 'jpeg', 'png', 'gif',
              'webp', 'mp3', 'ogg', 'opus', 'm4a', 'mp4', 'mkv', 'pdf', 'docx', 'xlsx', 'odt', 'apk', 'jar')

OK = 'bbs_7p_ok'
EMPTY = 'bbs_7p_empty'
TOO_BIG = 'bbs_7p_too_big'
NO_FILE = 'bbs_7p_no_file'
BULLETIN = 'bbs_7p_bulletin'
NO_ROUTE = 'bbs_7p_no_route'
PARTIAL = 'bbs_7p_partial'
FAILED = 'bbs_7p_failed'
ENCRYPTED = 'bbs_7p_encrypted'
TOO_MANY = 'bbs_7p_too_many'
BL_TOO_BIG = 'bbs_7p_bl_too_big'
BL_DAY = 'bbs_7p_bl_day'
PN_DAY = 'bbs_7p_pn_day'
RESULT_KEYS = (OK, EMPTY, TOO_BIG, NO_FILE, BULLETIN, NO_ROUTE, PARTIAL, FAILED, ENCRYPTED, TOO_MANY, BL_TOO_BIG,
               BL_DAY, PN_DAY)

# Bulletins with files (R69): pms_cfg key -> (default, lowest, highest). A bulletin is copied to every box of its
# area: kept well below the PN limits; day: files (sendings) per sender and local day, 0 = no bulletin files
BL_LIMITS = ATTACH_BL_LIMITS        # kept in bbs_cfg_check (pure, the settings window checks with it)
BL_ON = 'attach_bl'             # R69 (KOORDINATION>BBS-168, user): the switch, off from the factory; a config
                                # without it (older ones, a hand-written one) is off - no bulletin files at all
UNZIP = 'attach_unzip'          # unpack received ZIP files (bbs_7plus_rx), off from the factory
BL_DAY_FILE = 'bl_7plus_day.json'
PN_DAY_FILE = 'pn_7plus_day.json'       # R71 BBS-170: bytes of PN files per sender and day
BL_DAY_SENDERS_MAX = 500


def bl_on(pms_cfg) -> bool:
    """ bulletins with files switched on by the sysop (only True, never a truthy value) """
    return (pms_cfg or {}).get(BL_ON) is True


def bl_limit(pms_cfg, key: str) -> int:
    """ the sysop's value of a bulletin limit, the default if not set or not a number, kept in its range;
        the day limit is 0 (no bulletin files) while the switch attach_bl is off """
    if key == 'attach_bl_day_max' and not bl_on(pms_cfg):
        return 0
    default, low, high = BL_LIMITS[key]
    value = (pms_cfg or {}).get(key, default)
    if isinstance(value, bool):
        value = default
    try:
        value = int(value)
    except (TypeError, ValueError):
        value = default
    return min(max(value, low), high)


class BlDayCount:
    """ sendings of bulletin files per sender (base call) and local day, kept over a restart (a small JSON file
        in the BBS data folder; at most BL_DAY_SENDERS_MAX senders, the oldest days go first). Thread-safe. """
    def __init__(self, folder: str, file_name: str = BL_DAY_FILE):
        import threading
        self._file = os.path.join(folder, file_name)
        self._lock = threading.Lock()
        self._days = None               # sender -> 'YYYY-MM-DD=n'

    @staticmethod
    def _day(now=None) -> str:
        return time.strftime('%Y-%m-%d', time.localtime(time.time() if now is None else now))

    def _load(self) -> dict:
        """ the stored counts; a damaged file (no JSON, not a dict) is put aside as <file>.bad with a WARNING,
            never overwritten silently (SECURITY>KOORDINATION-441 KANN 1); then the count starts empty """
        import json
        try:
            with open(self._file, 'r', encoding='utf-8') as f:
                data = json.load(f)
            if not isinstance(data, dict):
                raise ValueError(f'not a dict but {type(data).__name__}')
            return {str(k)[:12]: str(v)[:24] for k, v in data.items()}
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as ex:
            self._put_aside(ex)
            return {}

    def _put_aside(self, ex):
        import logging
        from cfg.log_helpers import log_throttled
        bad = self._file + '.bad'
        try:
            os.replace(self._file, bad)
            kept = f'kept as {bad}'
        except OSError as ex2:
            kept = f'could not be put aside ({type(ex2).__name__})'
        log_throttled(BBS_LOG, logging.WARNING, ('7plus_day_bad', self._file),
                      f'BBS 7plus> day count {self._file} damaged ({type(ex).__name__}), {kept}; '
                      f'the count of today starts empty')

    def _count(self, sender: str, day: str) -> int:
        c_day, _sep, c_n = str(self._days.get(sender, '')).partition('=')
        return int(c_n) if c_day == day and c_n.isdigit() else 0

    def used(self, sender: str, now=None) -> int:
        with self._lock:
            if self._days is None:
                self._days = self._load()
            return self._count(_base_call(sender), self._day(now))

    def add(self, sender: str, now=None, n: int = 1):
        import json
        from cfg.cfg_fnc import write_file_atomic
        sender, day = _base_call(sender), self._day(now)
        with self._lock:
            if self._days is None:
                self._days = self._load()
            self._days[sender] = f'{day}={self._count(sender, day) + max(0, int(n))}'
            if len(self._days) > BL_DAY_SENDERS_MAX:
                for old in sorted(self._days, key=self._days.get)[:len(self._days) - BL_DAY_SENDERS_MAX]:
                    del self._days[old]
            data = json.dumps(self._days, sort_keys=True).encode('utf-8')
            try:
                os.makedirs(os.path.dirname(self._file) or '.', exist_ok=True)
                write_file_atomic(self._file, lambda f: f.write(data))
            except OSError as ex:
                BBS_LOG.warning(f'BBS 7plus> {self._file} not written: {ex!r}')


def _base_call(call) -> str:
    return str(call or '').strip().upper().split('-')[0][:12] or '?'


def bl_day_count(bbs) -> BlDayCount:
    """ the day count of a BBS (one per BBS object, in the BBS data folder) """
    return _day_count(bbs, '_bl_7plus_day', BL_DAY_FILE)


def _day_count(bbs, attr: str, file_name: str) -> BlDayCount:
    got = getattr(bbs, attr, None)
    if not isinstance(got, BlDayCount):
        from cfg.constant import CFG_bbs_data_path
        got = BlDayCount(CFG_bbs_data_path, file_name)
        try:
            setattr(bbs, attr, got)
        except AttributeError:      # a BBS object without attributes (slots): a new counter, read from the file
            pass
    return got


# ---------------------------------------------------------------------- PN files per sender and day (R71, BBS-170)
def pn_day_count(bbs) -> BlDayCount:
    """ bytes of PN files (the packed file, once per PN recipient) per sender (base call) and local day """
    return _day_count(bbs, '_pn_7plus_day', PN_DAY_FILE)


def pn_limit_kb(pms_cfg) -> int:
    """ the sysop's KB of PN files per sender and day, 0 = no limit; default if missing or not a number """
    default, low, high = ATTACH_PN_LIMITS['attach_pn_day_kb']
    value = (pms_cfg or {}).get('attach_pn_day_kb', default)
    if isinstance(value, bool):
        value = default
    try:
        value = int(value)
    except (TypeError, ValueError):
        value = default
    return min(max(value, low), high)


def pn_exempt(bbs, sender) -> bool:
    """ the own station (its sysop stations, the box call) and the BBS sysop are not limited """
    cfg = (bbs.get_pms_cfg() if callable(getattr(bbs, 'get_pms_cfg', None)) else None) or {}
    own = [cfg.get('user', ''), cfg.get('sysop', '')]
    calls = getattr(bbs, '_attach_calls', None)
    if callable(calls):
        try:
            own += list(calls() or ())
        except Exception as ex:     # noqa: BLE001 - no list: only box call and sysop count as own
            BBS_LOG.warning(f'BBS 7plus> own calls not readable ({type(ex).__name__})')
    base = _base_call(sender)
    return base != '?' and base in {_base_call(c) for c in own if str(c or '').strip()}


def pn_check(bbs, pms_cfg, sender, size: int):
    """ size bytes more of PN files from sender today: AttachError(PN_DAY) over the limit (never for own calls) """
    limit = pn_limit_kb(pms_cfg)
    if not limit or pn_exempt(bbs, sender):
        return
    if pn_day_count(bbs).used(sender) + int(size) > limit * 1024:
        raise AttachError(PN_DAY)


def pn_add(bbs, sender, size: int):
    """ size bytes of PN files from sender went to the forward (own calls are not counted) """
    if size > 0 and not pn_exempt(bbs, sender):
        pn_day_count(bbs).add(sender, n=int(size))


def bl_check(pms_cfg, parts: list, data_len: int):
    """ the limits of a bulletin with a file (size of the coded data, parts): AttachError(BL_TOO_BIG) """
    if data_len > bl_limit(pms_cfg, 'attach_bl_max_kb') * 1024 or len(parts) > bl_limit(pms_cfg,
                                                                                         'attach_bl_max_parts'):
        raise AttachError(BL_TOO_BIG)


# R69 (KOORDINATION>BBS-160): the send window's estimate, so the 7PLUS formula stays here
ZIP_ENTRY_BYTES = 76 + 2 * NAME_MAX     # local + central header of one ZIP entry, names at most NAME_MAX
ZIP_END_BYTES = 22
LINE_TEXT = 70                          # characters of one code line in a mail (69 and the line end)
PART_TEXT = 140                         # header and footer line of a part
FILE_TEXT = 70                          # the rest of a file's text (checked against sevenplus.encode)
BPS_1200 = 100                          # bytes of mail text a second at 1200 Bd (AX.25 frames, waits, acks)
PLAN_SIZES_MAX = MAX_FILES


def estimate(sizes: list, use_zip: bool = True, typ: str = 'P', pms_cfg=None) -> dict:
    """ the send window's estimate for files of these sizes (bytes), before reading them: {parts, too_big,
        minutes_1200, bytes (coded data)}. An upper bound: a ZIP is taken as stored (deflate only makes it
        smaller), so pack() may need fewer parts. too_big: over MAX_FILE / 255 parts, a bulletin (typ 'B') over
        its limits (attach_bl_max_kb, attach_bl_max_parts). use_zip: a single file never gets bigger by it,
        several files are one ZIP anyway - kept for the call of the window. Raises ValueError on bad sizes """
    if not isinstance(sizes, (list, tuple)) or not 0 < len(sizes) <= PLAN_SIZES_MAX or \
            not all(isinstance(n, int) and not isinstance(n, bool) and n >= 0 for n in sizes):
        raise ValueError(f'sizes: 1..{PLAN_SIZES_MAX} sizes in bytes')
    data = sum(sizes)
    if len(sizes) > 1:                  # several files: always one ZIP
        data += len(sizes) * ZIP_ENTRY_BYTES + ZIP_END_BYTES
    lines = -(-data // sevenplus.LINE_BYTES)
    parts = max(1, -(-lines // PART_LINES))
    text = lines * LINE_TEXT + parts * PART_TEXT + FILE_TEXT
    too_big = data == 0 or data > min(MAX_FILE, sevenplus.MAX_FILE_SIZE) or parts > 255 or \
        sum(sizes) > MAX_INPUT
    if str(typ).upper() == 'B':
        too_big = too_big or data > bl_limit(pms_cfg, 'attach_bl_max_kb') * 1024 or \
            parts > bl_limit(pms_cfg, 'attach_bl_max_parts')
    return {'parts': parts, 'too_big': bool(too_big), 'minutes_1200': -(-text // (BPS_1200 * 60)), 'bytes': data}


class AttachError(ValueError):
    """ args[0]: a result key """


def dos_time(when=None) -> int:
    """ MS-DOS packed date/time (date in the high word) for the 7PLUS footer """
    t = time.localtime(time.time() if when is None else when)
    year = min(max(t.tm_year, 1980), 2107)
    date = ((year - 1980) << 9) | (t.tm_mon << 5) | t.tm_mday
    clock = (t.tm_hour << 11) | (t.tm_min << 5) | (t.tm_sec // 2)
    return (date << 16) | clock


def subject(name: str, number: int, total: int, prefix: str = '') -> str:
    """ 'PREFIX NAME.EXT 01/03 7+': part numbers with as many digits as the total, at least two """
    width = max(2, len(str(total)))
    tail = f' {number:0{width}d}/{total:0{width}d} {MARK}'
    name = sevenplus.safe_name(name)[:NAME_MAX]
    prefix = ' '.join(str(prefix or '').split())[:PREFIX_MAX]
    text = f'{prefix} {name}' if prefix else name
    return text[:SUBJECT_MAX - len(tail)] + tail


def read_file(path, max_size: int = MAX_INPUT):
    """ -> (plain name, bytes). Only a regular file; the size is checked before and after reading. """
    try:
        info = os.stat(path)
    except (OSError, TypeError, ValueError):
        raise AttachError(NO_FILE) from None
    if not stat.S_ISREG(info.st_mode):
        raise AttachError(NO_FILE)
    if info.st_size > max_size:
        raise AttachError(TOO_BIG)
    try:
        with open(path, 'rb') as fh:
            data = fh.read(max_size + 1)
    except OSError:
        raise AttachError(NO_FILE) from None
    if len(data) > max_size:
        raise AttachError(TOO_BIG)                  # grew while reading
    return sevenplus.safe_name(os.path.basename(str(path))), data


def is_packed(name: str) -> bool:
    """ the extension names a compressed format: packing again gains nothing """
    return str(name).rpartition('.')[2].lower() in PACKED_EXT if '.' in str(name) else False


def _encrypted_zip(data: bytes) -> bool:
    """ a ZIP (by its signature) with an encrypted entry; a damaged ZIP counts as encrypted (cannot be checked) """
    if not data.startswith(b'PK\x03\x04') and not data.startswith(b'PK\x05\x06'):
        return False
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            return any(info.flag_bits & 0x1 for info in zf.infolist())
    except (zipfile.BadZipFile, ValueError, NotImplementedError, OSError, EOFError):
        return True


def _stem(name: str) -> str:
    name = sevenplus.safe_name(name)
    return name.rpartition('.')[0] or name


def pack(files: list, use_zip: bool = True, when=None):
    """ files: [(name, bytes)] -> (name, bytes) to be coded. Raises AttachError(key).
        One file: as it is without use_zip or when compressed already, else NAME.zip if that is smaller.
        Several files: always one ZIP (7PLUS carries one file), named after the first. """
    files = [(sevenplus.safe_name(n), bytes(d or b'')) for n, d in files]
    if not files:
        raise AttachError(NO_FILE)
    if len(files) > MAX_FILES:
        raise AttachError(TOO_MANY)
    if sum(len(d) for _n, d in files) > MAX_INPUT:
        raise AttachError(TOO_BIG)
    if any(_encrypted_zip(d) for _n, d in files):
        raise AttachError(ENCRYPTED)
    if len(files) == 1:
        name, data = files[0]
        if not data:
            raise AttachError(EMPTY)
        if not use_zip or is_packed(name):
            return name, data
        packed = _zip(files, when)
        return (_stem(name) + '.zip', packed) if len(packed) < len(data) else (name, data)
    if not any(d for _n, d in files):
        raise AttachError(EMPTY)
    return _stem(files[0][0]) + '.zip', _zip(files, when)


def _zip(files: list, when) -> bytes:
    """ deflate, plain unique names, no directories, fixed rights, no encryption """
    stamp = time.localtime(time.time() if when is None else when)[:6]
    stamp = (max(stamp[0], 1980),) + tuple(stamp[1:])
    out = io.BytesIO()
    taken = set()
    with zipfile.ZipFile(out, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in files:
            base, dot, ext = name.rpartition('.')
            unique, n = name, 1
            while unique.lower() in taken:
                n += 1
                unique = f'{base}_{n}.{ext}' if dot else f'{name}_{n}'
            taken.add(unique.lower())
            info = zipfile.ZipInfo(unique, date_time=stamp)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            zf.writestr(info, data)
    return out.getvalue()


def plan(data: bytes, name: str, prefix: str = '', max_size: int = MAX_FILE, part_lines: int = PART_LINES,
         when=None) -> list:
    """ -> [(subject, body bytes)], one entry per part. Raises AttachError(key). """
    data = bytes(data or b'')
    if not data:
        raise AttachError(EMPTY)
    if len(data) > min(int(max_size), sevenplus.MAX_FILE_SIZE):
        raise AttachError(TOO_BIG)
    try:
        parts = sevenplus.encode(data, name, part_lines=part_lines, timestamp=dos_time(when))
    except sevenplus.SevenPlusError:
        raise AttachError(TOO_BIG) from None        # more than 255 parts
    total = len(parts)
    return [(subject(name, n, total, prefix), body) for n, body in enumerate(parts, 1)]


def queue(bbs, base: dict, parts: list, home_bbs: str = ''):
    """ Store and queue one mail per part, the way of a mail written in the PMS (new_msg +
        add_local_msg_to_fwd_by_id). base: the message struct without subject/msg (type 'P').
        -> (key, mids of the parts queued). Type 'P' or 'B' (R69; home_bbs only for a PN), else BULLETIN """
    typ = str(base.get('message_type', 'P')).upper()
    if typ not in ('P', 'B'):
        return BULLETIN, []
    if typ == 'B':
        home_bbs = ''                   # a bulletin goes by its distributor to the BL partners
    log_tag = 'BBS 7plus> '
    mids = []
    total = len(parts)
    for number, (title, body) in enumerate(parts, 1):
        struc = dict(base, subject=title, msg=body, message_type=typ)
        mid = bbs.new_msg(struc)
        queued = bool(mid) and bool(bbs.add_local_msg_to_fwd_by_id(mid, home_bbs) if home_bbs
                                    else bbs.add_local_msg_to_fwd_by_id(mid))
        if queued:
            mids.append(mid)
            continue
        if mid:
            _drop(bbs, mid)
        addr = f"{base.get('receiver', '')}@{base.get('recipient_bbs', '')}"
        if number == 1:
            BBS_LOG.warning(log_tag + f"{title}: part 1 not queued for {addr}, nothing sent")
            return NO_ROUTE, []
        BBS_LOG.error(log_tag + f"{title}: part {number}/{total} not queued for {addr}; "
                                f"{len(mids)} parts went (MID {mids[0]}..{mids[-1]})")
        return PARTIAL, mids
    BBS_LOG.info(log_tag + f"{total} parts queued for {base.get('receiver', '')}@{base.get('recipient_bbs', '')}"
                           f" (MID {mids[0]}..{mids[-1]})")
    return OK, mids


def _drop(bbs, mid):
    """ a stored part that did not go: flag DL as a deleted own mail (never in the forward) """
    try:
        db = bbs.get_db()
        if db is not None:
            db.bbs_set_out_flag_by_MID(mid, 'DL')
    except Exception as ex:     # noqa: BLE001  best effort, the mail is not queued anyway
        BBS_LOG.warning(f'BBS 7plus> MID {mid}: flag DL not set ({type(ex).__name__})')
