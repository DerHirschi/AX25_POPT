"""
Safe reception of files (DEV-FileTransfer S1, BERICHT_FT_ANALYSE.md R1, PLAN_DATEI.md R-S1/R-S3).
Tk-free. Used by the protocol classes in ax25FileTransfer.py / Yapp.py:

    accept, reason = decide_rx(cfg, call, size)        # policy, deny list, size limit
    rx = RxFile(cfg, name_from_peer, size)
    err = rx.open()                                     # '' or a reason for the peer
    rx.write(data) -> bool                              # False: over the size limit / not open
    rx.finalize()                                       # complete: '<name>.part' -> '<name>'
    rx.close()                                          # incomplete: '.part' stays (later: resume)

Names from the peer are foreign input: only a sanitized base name is used, the target is
checked with realpath against the target directory, files are created exclusively
(O_EXCL, no symlink followed) and never overwritten (collision -> '<stem>_<n><ext>').
Reasons are short ASCII texts for '#NO#<reason>' / YAPP NR; they must not start with 'R'
(a YAPP NR whose text starts with 'R' is read as Resume by the peer).
"""
import os
import shutil
import time
import unicodedata

from cfg.constant import CFG_ft_downloads
from cfg.ft_cfg import normalize_ft_cfg, base_call
from cfg.logger_config import logger

MAX_NAME_LEN = 100          # characters of the stored name (without .part / collision suffix)
MAX_COLLISIONS = 999
PART_EXT = '.part'
_BAD_CHARS = set('<>:"/\\|?*')
_BAD_CATEGORIES = ('Cc', 'Cf', 'Cs', 'Co', 'Cn', 'Zl', 'Zp')
_WIN_RESERVED = {'CON', 'PRN', 'AUX', 'NUL', 'CONIN$', 'CONOUT$'} \
    | {'COM%d' % i for i in range(10)} | {'LPT%d' % i for i in range(10)}

# reasons sent to the peer (ASCII, not starting with 'R')
REASON_DENIED = 'Not accepted'
REASON_SIZE = 'File too large'
REASON_SPACE = 'Not enough space'
REASON_STORE = 'Cannot store file'
REASON_HEADER = 'Bad header'


def load_ft_cfg() -> dict:
    """ normalized copy of POPT_CFG ft_cfg (tests patch this function) """
    from cfg.popt_config import POPT_CFG
    return POPT_CFG.get_ft_cfg()


def sanitize_filename(name) -> str:
    """
    A file name from a peer -> a safe base name, '' if nothing usable is left.
    Rules: last path element (/, \\ and drive ':' are separators), NFKC (fullwidth '／' -> '/'),
    no control/format/unassigned characters, none of <>:"/\\|?*, no leading/trailing
    dots or blanks, Windows reserved names prefixed with '_', at most MAX_NAME_LEN characters
    (the extension is kept).
    """
    if isinstance(name, (bytes, bytearray)):
        name = bytes(name).decode('utf-8', 'replace')
    if not isinstance(name, str):
        return ''
    name = unicodedata.normalize('NFKC', name)
    for sep in ('\\', ':'):
        name = name.replace(sep, '/')
    name = name.split('/')[-1]
    out = []
    for char in name:
        if char in _BAD_CHARS or char == '�':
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
    if len(name) > MAX_NAME_LEN:
        stem, ext = os.path.splitext(name)
        if len(ext) > 16:
            ext = ''
        name = stem[:MAX_NAME_LEN - len(ext)].rstrip(' .') + ext
    if name.lower().endswith(PART_EXT):
        name = name[:-len(PART_EXT)] + '_part'
    return name


def fallback_name() -> str:
    return time.strftime('ft_%Y%m%d_%H%M%S') + '.dat'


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
    return root


def decide_rx(cfg: dict, call: str, size=None):
    """
    (True, '') or (False, reason). size: announced bytes, None if not known yet.
    'ask' falls back to rx_policy_headless until an accept dialog exists (step S6).
    """
    call = base_call(call)
    if not cfg.get('rx_enabled', True):
        return False, REASON_DENIED
    if call and call in cfg.get('rx_deny_calls', []):
        return False, REASON_DENIED
    policy = cfg.get('rx_policy', 'ask')
    if policy == 'ask':
        policy = cfg.get('rx_policy_headless', 'known')
    if policy == 'never':
        return False, REASON_DENIED
    if policy != 'always':          # 'known' and anything unknown
        if not call or call not in cfg.get('rx_allow_calls', []):
            return False, REASON_DENIED
    if size is not None:
        max_kb = int(cfg.get('rx_max_size_kb', 0) or 0)
        if size < 0 or (max_kb and size > max_kb * 1024):
            return False, REASON_SIZE
    return True, ''


def _free_ok(root: str, size: int, cfg: dict) -> bool:
    min_free = int(cfg.get('rx_min_free_mb', 0) or 0) * 1024 * 1024
    if not min_free:
        return True
    try:
        free = shutil.disk_usage(root).free
    except OSError:
        return False
    return free - max(size, 0) >= min_free


def _inside(root: str, path: str) -> bool:
    parent = os.path.realpath(os.path.dirname(path))
    return parent == root and os.path.basename(path) not in ('', '.', '..')


class RxFile:
    """ one received file: '<name>.part' while receiving, '<name>' when complete """

    def __init__(self, cfg: dict, name, size=0):
        self._cfg = normalize_ft_cfg(cfg)
        self.peer_name = name
        self.name = sanitize_filename(name) or fallback_name()
        self.size = int(size or 0)            # announced size, 0 = unknown
        max_kb = self._cfg.get('rx_max_size_kb', 0)
        self.max_bytes = max_kb * 1024 if max_kb else 0
        self.root = ''
        self.part_path = ''
        self.final_path = ''
        self.received = 0
        self._fh = None
        self.done = False

    # -- naming
    def _candidates(self):
        stem, ext = os.path.splitext(self.name)
        yield self.name
        for n in range(1, MAX_COLLISIONS + 1):
            yield f"{stem}_{n}{ext}"

    def _free_name(self):
        for cand in self._candidates():
            path = os.path.join(self.root, cand)
            if not _inside(self.root, path):
                return ''
            if not os.path.lexists(path) and not os.path.lexists(path + PART_EXT):
                return cand
        return ''

    # -- life cycle
    def open(self) -> str:
        """ '' when open, else a reason for the peer """
        if self.max_bytes and self.size > self.max_bytes:
            return REASON_SIZE
        self.root = rx_root(self._cfg)
        if not self.root:
            return REASON_STORE
        if not _free_ok(self.root, self.size, self._cfg):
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
            self.name = name
            self.part_path = part
            self.final_path = os.path.join(self.root, name)
            if self.peer_name not in (name, name.encode()):
                logger.info(f"FT-RX: file name {self.peer_name!r} stored as {name!r}")
            return ''
        return REASON_STORE

    @property
    def is_open(self) -> bool:
        return self._fh is not None

    def write(self, data: bytes) -> bool:
        """ False (nothing written) if the file is not open or the data would exceed the size limit """
        if self._fh is None:
            return False
        new_len = self.received + len(data)
        if (self.size and new_len > self.size) or (self.max_bytes and new_len > self.max_bytes):
            logger.warning(f"FT-RX: {self.name!r}: {new_len} bytes exceed the announced "
                           f"{self.size} / limit {self.max_bytes} bytes")
            return False
        try:
            self._fh.write(data)
        except (OSError, ValueError) as e:
            logger.warning(f"FT-RX: write to {self.part_path!r} failed: {e}")
            return False
        self.received = new_len
        return True

    def close(self):
        """ stop without renaming ('.part' stays) """
        if self._fh is not None:
            try:
                self._fh.close()
            except OSError:
                pass
            self._fh = None

    def finalize(self) -> str:
        """ complete file: rename '.part' without overwriting; returns the final path or '' """
        self.close()
        if not self.part_path or self.done:
            return self.final_path if self.done else ''
        if self.size and self.received != self.size:
            logger.warning(f"FT-RX: {self.name!r} incomplete ({self.received}/{self.size} bytes), "
                           f"kept as {os.path.basename(self.part_path)!r}")
            return ''
        stem, ext = os.path.splitext(self.name)
        targets = [self.name] + [f"{stem}_{n}{ext}" for n in range(1, MAX_COLLISIONS + 1)]
        for cand in targets:
            final = os.path.join(self.root, cand)
            if not _inside(self.root, final) or os.path.lexists(final):
                continue
            try:
                # hard link + unlink: never replaces an existing file (os.rename would on POSIX)
                os.link(self.part_path, final)
                os.unlink(self.part_path)
            except FileExistsError:
                continue
            except OSError:
                try:
                    if os.path.lexists(final):
                        continue
                    os.rename(self.part_path, final)    # no hard links (e.g. FAT); Windows never replaces
                except OSError as e:
                    logger.warning(f"FT-RX: cannot rename {self.part_path!r}: {e}")
                    return ''
            self.final_path = final
            self.name = cand
            self.done = True
            return final
        return ''
