"""
Safe reception of files (DEV-FileTransfer S1, BERICHT_FT_ANALYSE.md R1, PLAN_DATEI.md R-S1/R-S3,
review R17). Tk-free. Used by the protocol classes in ax25FileTransfer.py / Yapp.py:

    trusted, calls = peer_calls(connection)             # L2 call (not the '*** connected to' text)
    accept, reason = decide_rx(cfg, trusted, size, calls)   # policy, deny list, size limit
    rx = RxFile(cfg, name_from_peer, size)              # size: announced bytes (exact), None = unknown
    err = rx.open()                                     # '' or a reason for the peer
    rx.write(data) -> bool                              # False: over size / limit / free space, not open
    rx.finalize()                                       # complete: '<name>.popt-part' -> '<name>'
    rx.close()                                          # incomplete: '.popt-part' stays (later: resume)

Names from the peer are foreign input: only a sanitized base name is used, the target is
checked with realpath against the target directory, files are created exclusively
(O_EXCL, no symlink followed) and never overwritten (collision -> '<stem>_<n><ext>').
Old partial files ('.popt-part', only PoPT's own) are removed by age and count when a new file is opened.
Reasons are short ASCII texts for '#NO#<reason>' / YAPP NR; they must not start with 'R'
(a YAPP NR whose text starts with 'R' is read as Resume by the peer).

'known' (rx_allow_calls) is a convenience filter, not an authentication: AX.25 calls can be
spoofed on L2. What it does prevent: a peer naming another call in the data stream.
"""
import os
import re
import shutil
import threading
import time
import unicodedata

from cfg.constant import CFG_ft_downloads
from cfg.ft_cfg import normalize_ft_cfg, base_call
from cfg.logger_config import logger
from ax25.ax25_ft.share_area import SHARE_ROOT

MAX_NAME_BYTES = 200        # UTF-8 bytes of the stored name (NAME_MAX 255 incl. '_<n>' and PART_EXT)
MAX_COLLISIONS = 999
MIN_FREE_FLOOR_MB = 10      # always kept free on the target disk, whatever rx_min_free_mb says
FREE_CHECK_STEP = 64 * 1024     # check the free space again after this many written bytes
# '.popt-part': only PoPT names files like this (a peer's name ending in it is changed by
# sanitize_filename), so cleanup_parts never removes '.part' files of other programs in a
# shared rx_dir (review R17b F-S1)
PART_EXT = '.popt-part'
STORE_DIR = '.popt_ft'      # resume store in rx_dir (ft_resume.py): <key>.popt-part + <key>.json
META_EXT = '.json'
_PART_LIKE = (PART_EXT, '.part')
_BAD_CHARS = set('<>:"/\\|?*')
# look like a slash/backslash in a listing, are no separators: shown as '_' (review R17 NIT-5)
_SLASH_LOOKALIKES = set('∕⁄⧸⧵⧹╱╲〳〵')
_BAD_CATEGORIES = ('Cc', 'Cf', 'Cs', 'Co', 'Cn', 'Zl', 'Zp')
_WIN_RESERVED = {'CON', 'PRN', 'AUX', 'NUL', 'CONIN$', 'CONOUT$'} \
    | {'COM%d' % i for i in range(10)} | {'LPT%d' % i for i in range(10)}

# reasons sent to the peer (ASCII, not starting with 'R')
REASON_DENIED = 'Not accepted'
REASON_SIZE = 'File too large'
REASON_SPACE = 'Not enough space'
REASON_STORE = 'Cannot store file'
REASON_HEADER = 'Bad header'
REASON_BATCH = 'Too many files'

_active_parts = set()       # '.part' paths being written right now (never removed by cleanup_parts)
_active_lock = threading.Lock()
_open_rx = set()            # RxFile objects writing right now: the space they still need is reserved (R40 SOLL-3)
_warned_roots = set()       # target directories outside the PoPT directory, warned once


def load_ft_cfg() -> dict:
    """ normalized copy of POPT_CFG ft_cfg (tests patch this function) """
    from cfg.popt_config import POPT_CFG
    return POPT_CFG.get_ft_cfg()


def _cut_utf8(text: str, max_bytes: int) -> str:
    raw = text.encode('utf-8')
    if len(raw) <= max_bytes:
        return text
    return raw[:max_bytes].decode('utf-8', 'ignore')


def decode_peer_name(raw) -> str:
    """
    File name bytes of a peer -> str (coordination decision R44, refined):
    - valid UTF-8: UTF-8;
    - a byte 0xC0-0xFF in it (the letters of Latin-1/CP1252, 'ü' = 0xFC): CP1252 of Windows programs,
      'Grüße €.txt' stays right; the five bytes CP1252 leaves undefined become '_';
    - else bytes 0x80-0x9F (C1 controls in Latin-1, never meant in a name): CP437 of DOS programs,
      'M\\x81ller' -> 'Müller';
    - else Latin-1.
    """
    raw = bytes(raw)
    try:
        return raw.decode('utf-8')
    except UnicodeDecodeError:
        pass        # not UTF-8: one of the 8-bit code pages below
    if any(b >= 0xC0 for b in raw):
        return raw.decode('cp1252', 'replace').replace('\ufffd', '_')
    if any(0x80 <= b <= 0x9F for b in raw):
        return raw.decode('cp437')
    return raw.decode('latin-1')


_DRIVE = re.compile(r'^[A-Za-z]:')


def sanitize_filename(name) -> str:
    """
    A file name from a peer -> a safe base name, '' if nothing usable is left.
    Rules: last path element (/ and \\ are separators, a drive prefix 'A:' at the start goes; any other ':'
    becomes '_', 'Notiz 12:30.txt' -> 'Notiz 12_30.txt', R44), NFKC (fullwidth '／' -> '/'),
    no control/format/unassigned characters, none of <>:"/\\|?* (and slash look-alikes),
    no leading/trailing dots or blanks, Windows reserved names prefixed with '_',
    at most MAX_NAME_BYTES UTF-8 bytes (the extension is kept).
    Note: 'unassigned' depends on the Unicode version of the Python in use.
    """
    if isinstance(name, (bytes, bytearray)):
        name = decode_peer_name(name)
    if not isinstance(name, str):
        return ''
    name = unicodedata.normalize('NFKC', name)
    name = _DRIVE.sub('', name.lstrip(' '))
    name = name.replace('\\', '/').split('/')[-1]
    out = []
    for char in name:
        if char in _BAD_CHARS or char in _SLASH_LOOKALIKES or char == '�':
            out.append('_')
        elif unicodedata.category(char) in _BAD_CATEGORIES:
            continue
        else:
            out.append(char)
    name = ''.join(out).strip(' .')
    if not name or not name.strip('_'):
        return ''
    if name.split('.')[0].upper().rstrip(' ') in _WIN_RESERVED:
        name = '_' + name
    if len(name.encode('utf-8')) > MAX_NAME_BYTES:
        stem, ext = os.path.splitext(name)
        if len(ext.encode('utf-8')) > 16:
            ext = ''
        name = _cut_utf8(stem, MAX_NAME_BYTES - len(ext.encode('utf-8'))).rstrip(' .') + ext
    for ext in _PART_LIKE:
        if name.lower().endswith(ext):
            name = name[:-len(ext)] + '_' + name[-len(ext) + 1:]     # keeps the case
            break
    return name


def fallback_name() -> str:
    return time.strftime('ft_%Y%m%d_%H%M%S') + '.dat'


def is_guest(connection) -> bool:
    """
    G2 (DEV-Telnet): a telnet guest only claims its call (no password): never a trusted call for file reception.
    Recognised by the rights level bound to the connection (UserDB.rights_manager.fixed_rights_level, fail-safe:
    a port that cannot answer counts as guest) or the telnet login mode.
    """
    if connection is None:
        return False
    if getattr(connection, 'telnet_login_mode', '') == 'guest':
        return True
    from UserDB.rights_manager import fixed_rights_level, TELNET_GUEST_LEVEL
    return fixed_rights_level(connection) == TELNET_GUEST_LEVEL


def peer_calls(connection):
    """
    (trusted call, all calls) of the peer of an AX.25 connection.
    The L2 call (to_call_str_add) cannot be changed by data; to_call_str is replaced by a
    '*** connected to <call>' line in the data stream (node/digi connects, ax25Connection).
    Incoming connection: trusted = L2 call. Outgoing: the L2 call only if the text names the
    same station, else '' (unknown: we cannot tell who is behind a node). The deny list is
    checked against all calls. A telnet guest (is_guest) is never trusted: its call is only claimed, and neither is
    a call taken from a node's line (conn.call_unproven: '*** reconnected to', alias).
    """
    if connection is None:
        return '', ()
    text = str(getattr(connection, 'to_call_str', '') or '')
    l2 = getattr(connection, 'to_call_str_add', None)
    if l2 is None:      # no L2 address known (e.g. other transport): treat the text as unknown
        return '', (text,)
    l2 = str(l2)
    calls = tuple(c for c in (l2, text) if c)
    if is_guest(connection):
        return '', calls
    try:
        # ax25Connection.call_unproven (property): the call came from a node's '*** reconnected to' line or an
        # alias, text of the other side - like a claimed call, never trusted (an L2 node call would pass below)
        unproven = getattr(connection, 'call_unproven', False) is True
    except Exception:  # noqa: a broken property counts as unproven (fail closed, B-0318)
        unproven = True
    if unproven:
        return '', calls
    if getattr(connection, 'is_incoming_conn', False):
        return l2, calls
    if base_call(l2) and base_call(l2) == base_call(text):
        return l2, calls
    return '', calls


def rx_root(cfg: dict) -> str:
    """ absolute real path of the target directory (created if missing); '' on error """
    rx_dir = cfg.get('rx_dir') or CFG_ft_downloads
    try:
        root = os.path.realpath(os.path.abspath(rx_dir))
        os.makedirs(root, exist_ok=True)
    except (OSError, ValueError) as e:
        logger.warning(f"FT-RX: target directory {rx_dir!r} not usable: {e}")
        return ''
    if not os.path.isdir(root):
        return ''
    share = os.path.realpath(os.path.abspath(SHARE_ROOT))
    try:
        in_share = os.path.commonpath([share, root]) == share
    except ValueError:
        in_share = False
    if in_share:
        # received files would be offered by the file area at once (review R19e FT-S9)
        if root not in _warned_roots:
            _warned_roots.add(root)
            logger.warning(f"FT-RX: target directory {root} lies in the file area {share} (ft_cfg rx_dir) - "
                           f"reception refused, choose another directory")
        return ''
    home = os.path.realpath(os.getcwd())
    try:
        outside = os.path.commonpath([home, root]) != home
    except ValueError:      # other drive (Windows)
        outside = True
    if outside and root not in _warned_roots:
        _warned_roots.add(root)
        logger.warning(f"FT-RX: target directory {root} is outside the PoPT directory {home} "
                       f"(ft_cfg rx_dir) - received files land there")
    return root


def decide_rx(cfg: dict, call: str, size=None, other_calls=()):
    """
    (True, '') or (False, reason), or (None, '') for 'ask' when a front end can answer (ft_ask.available();
    deny list and size are checked before, a call of rx_allow_calls is accepted at once and never asked).
    Without a front end 'ask' is rx_policy_headless, also for a call of rx_allow_calls ('never' rejects it).
    call:        trusted call of the peer (peer_calls), '' = unknown
    size:        announced bytes, None if not known yet
    other_calls: further calls of the peer (checked against the deny list only)
    """
    trusted = base_call(call)
    if not cfg.get('rx_enabled', True):
        return False, REASON_DENIED
    deny = cfg.get('rx_deny_calls', [])
    for c in (call,) + tuple(other_calls or ()):
        if base_call(c) and base_call(c) in deny:
            return False, REASON_DENIED
    if size is not None:
        max_kb = int(cfg.get('rx_max_size_kb', 0) or 0)
        if size < 0 or (max_kb and size > max_kb * 1024):
            return False, REASON_SIZE
    policy = cfg.get('rx_policy', 'ask')
    if policy == 'ask':
        from ax25.ax25_ft import ft_ask
        if ft_ask.available():
            if trusted and trusted in cfg.get('rx_allow_calls', []):
                return True, ''         # known station: never asked (R22c MUSS-1)
            return None, ''
        # nobody can ask: rx_policy_headless alone decides, 'never' rejects known calls too (R23c SOLL-1)
        policy = cfg.get('rx_policy_headless', 'known')
    return headless_decision(policy, trusted, cfg)


def headless_decision(policy: str, trusted: str, cfg: dict):
    """ (accept, reason) of a policy without asking ('ask' counts as rx_policy_headless) """
    if policy == 'ask':
        policy = cfg.get('rx_policy_headless', 'known')
    if policy == 'never':
        return False, REASON_DENIED
    if policy != 'always':          # 'known' and anything unknown
        if not trusted or trusted not in cfg.get('rx_allow_calls', []):
            return False, REASON_DENIED
    return True, ''


def _free_bytes(root: str):
    try:
        return shutil.disk_usage(root).free
    except OSError:
        return None


def _min_free(cfg: dict) -> int:
    return max(int(cfg.get('rx_min_free_mb', 0) or 0), MIN_FREE_FLOOR_MB) * 1024 * 1024


def _reserved(root: str, me=None) -> int:
    """ bytes the other transfers into root still announce (size - received): parallel transfers must not
        each count the same free space (DEV-Security R40 SOLL-3) """
    with _active_lock:
        return sum(max(0, (f.size or 0) - f.received) for f in _open_rx if f is not me and f.root == root)


def _inside(root: str, path: str) -> bool:
    parent = os.path.realpath(os.path.dirname(path))
    return parent == root and os.path.basename(path) not in ('', '.', '..')


def _old_parts(folder: str, keep_days: int, max_parts: int, now: float) -> list:
    """ PoPT's own partial files in folder to remove: older than keep_days, beyond max_parts the oldest """
    parts = []
    try:
        with os.scandir(folder) as it:
            for entry in it:
                if not entry.name.endswith(PART_EXT) or not entry.is_file(follow_symlinks=False):
                    continue
                with _active_lock:
                    if entry.path in _active_parts:
                        continue        # another connection is receiving into it
                try:
                    parts.append((entry.stat(follow_symlinks=False).st_mtime, entry.path))
                except OSError:
                    continue
    except OSError:
        return []
    parts.sort()
    remove = []
    if keep_days:
        remove = [p for t, p in parts if now - t > keep_days * 86400]
    rest = [p for t, p in parts if p not in remove]
    if max_parts and len(rest) > max_parts:
        remove += rest[:len(rest) - max_parts]
    return remove


def _orphan_meta(store: str) -> list:
    """ '<key>.json' of the resume store without its '<key>.popt-part' """
    ret = []
    try:
        with os.scandir(store) as it:
            for entry in it:
                if entry.name.endswith(META_EXT) and entry.is_file(follow_symlinks=False) and \
                        not os.path.lexists(os.path.join(store, entry.name[:-len(META_EXT)] + PART_EXT)):
                    ret.append(entry.path)
    except OSError:
        pass
    return ret


def cleanup_parts(root: str, cfg: dict, now=None) -> int:
    """
    Removes PoPT's own partial files ('<name>.popt-part'; regular files only, no links, none
    being written) older than rx_part_keep_days and, beyond rx_part_max, the oldest ones - in rx_dir
    and in its resume store (STORE_DIR, with their '.json'). Other files in rx_dir (also '.part' of
    other programs) are never touched. Returns the number of partial files removed.
    """
    keep_days = int(cfg.get('rx_part_keep_days', 0) or 0)
    max_parts = int(cfg.get('rx_part_max', 0) or 0)
    now = time.time() if now is None else now
    remove = _old_parts(root, keep_days, max_parts, now)
    store = os.path.join(root, STORE_DIR)
    if os.path.isdir(store) and not os.path.islink(store):
        remove += _old_parts(store, keep_days, max_parts, now)
    n = 0
    for path in remove:
        try:
            os.unlink(path)
            n += 1
        except OSError:
            pass
    if os.path.isdir(store) and not os.path.islink(store):
        for path in _orphan_meta(store):
            try:
                os.unlink(path)
            except OSError:
                pass
    if n:
        logger.info(f"FT-RX: removed {n} old '{PART_EXT}' file(s) in {root}")
    return n


class RxFile:
    """ one received file: '<name>.popt-part' while receiving, '<name>' when complete """

    def __init__(self, cfg: dict, name, size=None):
        self._cfg = normalize_ft_cfg(cfg)
        self.peer_name = name
        self.name = sanitize_filename(name) or fallback_name()
        self.size = None if size is None else int(size)     # announced size (exact); None = unknown
        max_kb = self._cfg.get('rx_max_size_kb', 0)
        self.max_bytes = max_kb * 1024 if max_kb else 0
        self.root = ''
        self.part_path = ''
        self.final_path = ''
        self.received = 0
        self._fh = None
        self._next_free_check = FREE_CHECK_STEP
        self.done = False
        self.error = ''             # why the last write failed (REASON_SIZE / REASON_SPACE / REASON_STORE)
        self._lost = False          # close() could not write the last bytes: the file is not complete

    # -- naming
    def _candidates(self):
        stem, ext = os.path.splitext(self.name)
        yield self.name
        for n in range(1, MAX_COLLISIONS + 1):
            yield f"{stem}_{n}{ext}"
        # all taken (e.g. many aborted transfers of one name): no lock-out, a unique name
        for _ in range(5):
            yield f"{stem}_{os.urandom(4).hex()}{ext}"

    def _free_name(self):
        for cand in self._candidates():
            path = os.path.join(self.root, cand)
            if not _inside(self.root, path):
                return ''
            if not os.path.lexists(path) and not os.path.lexists(path + PART_EXT):
                return cand
        return ''

    # -- life cycle
    def target_root(self) -> str:
        """ the folder the file goes to ('' = none); share_upload.UploadRxFile: the quarantine """
        return rx_root(self._cfg)

    def open(self) -> str:
        """ '' when open, else a reason for the peer """
        if self.size is not None and (self.size < 0 or (self.max_bytes and self.size > self.max_bytes)):
            return REASON_SIZE
        self.root = self.target_root()
        if not self.root:
            return REASON_STORE
        cleanup_parts(self.root, self._cfg)
        if not self.space_ok(self.size or 0):
            logger.warning(f"FT-RX: not enough free space in {self.root} for {self.size} bytes")
            return REASON_SPACE
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0)
        for _ in range(3):      # a name taken between check and create: next one
            name = self._free_name()
            if not name:
                return REASON_STORE
            part = os.path.join(self.root, name + PART_EXT)
            try:
                fd = os.open(part, flags, 0o644)
            except FileExistsError:
                continue
            except (OSError, ValueError) as e:
                logger.warning(f"FT-RX: cannot create {part!r}: {e}")
                return REASON_STORE
            self._fh = os.fdopen(fd, 'wb')
            with _active_lock:
                _active_parts.add(part)
                _open_rx.add(self)
            self.name = name
            self.part_path = part
            self.final_path = os.path.join(self.root, name)
            if self.peer_name not in (name, name.encode()):
                logger.info(f"FT-RX: file name {self.peer_name!r} stored as {name!r}")
            return ''
        return REASON_STORE

    def space_ok(self, need: int) -> bool:
        """ need more bytes fit into self.root: the minimum free space stays, also after the other open
            transfers into the same folder have got what they announced """
        free = _free_bytes(self.root)
        return free is not None and free - need - _reserved(self.root, self) >= _min_free(self._cfg)

    def hold(self):
        """ count this open file in the reservation (open() does it; subclasses that open differently too) """
        with _active_lock:
            _open_rx.add(self)

    @property
    def is_open(self) -> bool:
        return self._fh is not None

    def write(self, data: bytes) -> bool:
        """ False (nothing written): not open, more than announced, over the size limit or the disk is full """
        if self._fh is None:
            return False
        new_len = self.received + len(data)
        if (self.size is not None and new_len > self.size) or (self.max_bytes and new_len > self.max_bytes):
            logger.warning(f"FT-RX: {self.name!r}: {new_len} bytes exceed the announced "
                           f"{self.size} / limit {self.max_bytes} bytes")
            self.error = REASON_SIZE
            return False
        if new_len >= self._next_free_check:
            self._next_free_check = new_len + FREE_CHECK_STEP
            if not self.space_ok(len(data)):
                logger.warning(f"FT-RX: {self.name!r}: disk almost full, stopped")
                self.error = REASON_SPACE
                return False
        try:
            self._fh.write(data)
        except (OSError, ValueError) as e:
            logger.warning(f"FT-RX: write to {self.part_path!r} failed: {e}")
            self.error = REASON_STORE
            return False
        self.received = new_len
        return True

    def write_at(self, offset: int, data: bytes) -> bool:
        """ DIDADIT: a block at its offset (blocks may come out of order or again); same limits as write """
        if self._fh is None or offset < 0:
            return False
        if offset == self.received:
            return self.write(data)
        end = offset + len(data)
        if (self.size is not None and end > self.size) or (self.max_bytes and end > self.max_bytes):
            logger.warning(f"FT-RX: {self.name!r}: block {offset}+{len(data)} outside the announced "
                           f"{self.size} / limit {self.max_bytes} bytes")
            self.error = REASON_SIZE
            return False
        if not self.space_ok(max(0, end - self.received)):
            logger.warning(f"FT-RX: {self.name!r}: disk almost full, stopped")
            self.error = REASON_SPACE
            return False
        try:
            self._fh.seek(offset)
            self._fh.write(data)
            self._fh.seek(0, os.SEEK_END)
        except (OSError, ValueError) as e:
            logger.warning(f"FT-RX: write to {self.part_path!r} failed: {e}")
            self.error = REASON_STORE
            return False
        self.received = max(self.received, end)
        return True

    def truncate_to(self, length: int):
        """ keep only the first length bytes (DIDADIT: a fragment with gaps keeps its gap-free start) """
        if self._fh is None or not 0 <= length < self.received:
            return
        try:
            self._fh.flush()
            self._fh.truncate(length)
            self._fh.seek(length)
            self.received = length
        except (OSError, ValueError) as e:
            logger.warning(f"FT-RX: cannot truncate {self.part_path!r}: {e}")

    def close(self):
        """ stop without renaming ('.popt-part' stays). The reservation always goes, also when the file is
            closed already (a failed adopt() leaves _fh None: DEV-Cleanup r42 SOLL-2) """
        if self._fh is not None:
            try:
                self._fh.close()
            except OSError as e:
                # the flush of the last buffered bytes failed (disk full at the very end, live hunt r42): the
                # file is shorter than counted - never the final name, and a resume goes on from what is there
                logger.warning(f"FT-RX: closing {self.part_path!r} failed, the last bytes are lost: {e}")
                self.error = REASON_STORE
                self._lost = True
                try:
                    self.received = min(self.received, os.path.getsize(self.part_path))
                except OSError as e2:
                    logger.warning(f"FT-RX: size of {self.part_path!r} unknown: {e2}")
                    self.received = 0
            self._fh = None
        with _active_lock:
            _active_parts.discard(self.part_path)
            _open_rx.discard(self)

    def _rename(self, final: str) -> bool:
        """ '.part' -> final without replacing anything; False if final is taken """
        try:
            # hard link + unlink: never replaces an existing file (os.rename would on POSIX)
            os.link(self.part_path, final)
        except FileExistsError:
            return False
        except OSError:
            pass
        else:
            # the file is complete under its name now; a '.part' that cannot go (Windows lock) only stays as a
            # second name. Before, link and unlink shared one try: a failing unlink tried the next candidate
            # name, one more hard link per name, finalize gave '' (CLEANUP>FILETRANSFER-3)
            try:
                os.unlink(self.part_path)
            except OSError as e:
                logger.warning(f"FT-RX: {final!r} complete, the partial file {self.part_path!r} stays: {e}")
            return True
        # no hard links (e.g. FAT): reserve the name exclusively, then replace our own placeholder
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0)
        try:
            os.close(os.open(final, flags, 0o644))
        except FileExistsError:
            return False
        try:
            os.replace(self.part_path, final)
            return True
        except OSError as e:
            logger.warning(f"FT-RX: cannot rename {self.part_path!r}: {e}")
            try:
                os.unlink(final)
            except OSError:
                pass
            raise

    def finalize(self) -> str:
        """ complete file: rename the partial file without overwriting; returns the final path or '' """
        self.close()
        if not self.part_path or self.done:
            return self.final_path if self.done else ''
        if self._lost:
            logger.warning(f"FT-RX: {self.name!r} not stored completely ({self.received} bytes on disk), "
                           f"kept as {os.path.basename(self.part_path)!r}")
            return ''
        if self.size is not None and self.received != self.size:
            logger.warning(f"FT-RX: {self.name!r} incomplete ({self.received}/{self.size} bytes), "
                           f"kept as {os.path.basename(self.part_path)!r}")
            return ''
        stem, ext = os.path.splitext(self.name)
        targets = [self.name] + [f"{stem}_{n}{ext}" for n in range(1, MAX_COLLISIONS + 1)] \
            + [f"{stem}_{os.urandom(4).hex()}{ext}" for _ in range(5)]
        for cand in targets:
            final = os.path.join(self.root, cand)
            if not _inside(self.root, final) or os.path.lexists(final):
                continue
            try:
                if not self._rename(final):
                    continue
            except OSError:
                return ''
            self.final_path = final
            self.name = cand
            self.done = True
            return final
        return ''
