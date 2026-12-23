"""
Common resume store (PLAN_DATEI §3.2): <rx_dir>/.popt_ft/<key>.popt-part + <key>.json.

The key is built from the peer (base call of the L2 connection), protocol, name, size, date and CRC of the
announced file: a partial file is only continued for the same station and the same file (Anhang A2.3 -
same name with other content must never be appended). The bytes on disk count, the .json only describes
them; the sender checks the CRC of those bytes before it continues (#BIN#) - a damaged fragment can not
slip through. Tk-free; used by DefaultMODE.open_file (AutoBIN now, YAPP in S3).

DIDADIT after AutoBIN (WinSTOP, planung/WINSTOP_ANALYSE.md point 5): an AutoBIN fragment has another key (CRC and
date of the #BIN# header). foreign_fragment() finds one of the same station, name and size, adopt() takes it over
without its last bytes (reconnect text may stand there); the DIDADIT sender checks PARTMD5 of the rest.
"""
import hashlib
import json
import os
import stat
import time

from ax25.ax25_ft import ft_rx_guard as guard
from ax25.ax25_ft.ft_rx_guard import PART_EXT, STORE_DIR, META_EXT, REASON_SIZE, REASON_SPACE, REASON_STORE
from cfg.ft_cfg import base_call
from ax25.ax25_ft.ft_bin import autobin_name
from cfg.logger_config import logger
from fnc.crc_fnc import get_crc

_READ_STEP = 64 * 1024
_META_MAX = 4096
ADOPT_PROTOS = ('AutoBin', 'Bin')   # FT_MODES whose fragments a DIDADIT reception may continue
REASON_OTHER_FILE = 'resume: other file'   # YAPP: the repeated bytes differ from the fragment
_SCAN_MAX = 200                     # .json files looked at per search (the store is cleaned by cleanup_parts)


def store_path(root: str) -> str:
    """ the resume store folder in root (created), '' if it is not a plain folder inside root """
    path = os.path.join(root, STORE_DIR)
    try:
        os.mkdir(path, 0o700)
    except FileExistsError:
        pass
    except OSError as e:
        logger.warning(f"FT-RX: cannot create the resume store {path!r}: {e}")
        return ''
    if os.path.islink(path) or not os.path.isdir(path) or not guard._inside(root, path):
        logger.warning(f"FT-RX: {path!r} is not a plain folder, resume disabled")
        return ''
    return path


def resume_key(peer: str, proto: str, name, size, date=None, crc=None) -> str:
    if isinstance(name, bytes):
        name = name.decode('latin-1')
    raw = '\x00'.join((base_call(peer or ''), proto or '', name, str(size), str(date or 0),
                       '' if crc is None else str(crc)))
    return hashlib.sha256(raw.encode('utf-8', 'surrogateescape')).hexdigest()[:32]


def _read_meta(path: str):
    try:
        if os.path.getsize(path) > _META_MAX:
            return None
        with open(path, 'r', encoding='utf-8') as fh:
            meta = json.load(fh)
    except (OSError, ValueError):
        return None
    return meta if isinstance(meta, dict) else None


def _find_foreign(store: str, peer: str, name: str, size, protos=ADOPT_PROTOS, skip: str = ''):
    """ (part path, meta path, bytes) of the largest fragment of another protocol for this station/name/size """
    if not store or size is None:
        return None
    try:
        metas = sorted(f for f in os.listdir(store) if f.endswith(META_EXT))[:_SCAN_MAX]
    except OSError:
        return None
    best = None
    peer = base_call(peer or '')
    want = autobin_name(str(name))
    for fn in metas:
        meta_path = os.path.join(store, fn)
        part = meta_path[:-len(META_EXT)] + PART_EXT
        if part == skip:
            continue
        meta = _read_meta(meta_path)
        # the name as PoPT's AutoBIN sender writes it ('Probe Datei.Bin' -> 'PROBE_DATEI.BIN', 'ü' -> 'UE'; live
        # hunt r44, FT-N1); a wrong match is harmless, the DIDADIT sender checks PARTMD5 of the fragment
        if meta is None or meta.get('proto') not in protos or meta.get('peer') != peer \
                or autobin_name(str(meta.get('name') or '')) != want or meta.get('size') != size:
            continue
        with guard._active_lock:
            if part in guard._active_parts:
                continue                    # another transfer writes it right now
        try:
            st = os.lstat(part)
        except OSError:
            continue
        if stat.S_ISREG(st.st_mode) and 0 < st.st_size < size and (best is None or st.st_size > best[2]):
            best = (part, meta_path, st.st_size)
    return best


def foreign_fragment(cfg: dict, peer: str, name, size) -> int:
    """ bytes of an AutoBIN fragment a DIDADIT reception of this file could continue, 0 = none (no folder made) """
    root = guard.rx_root(cfg)
    if not root:
        return 0
    store = os.path.join(root, STORE_DIR)
    if os.path.islink(store) or not os.path.isdir(store):
        return 0
    found = _find_foreign(store, peer, guard.sanitize_filename(name) or '', size)
    return found[2] if found else 0


class ResumableRxFile(guard.RxFile):
    """ an RxFile whose partial file lives in the resume store and can be continued """

    def __init__(self, cfg: dict, name, size, peer: str, proto: str, date=None, crc=None, resume_back=0):
        """ resume_back: continue that many bytes before the end of the fragment (YAPP: 256, fbb) """
        super().__init__(cfg, name, size)
        self.resume_back = int(resume_back or 0)
        self.key = resume_key(peer, proto, name, size, date, crc)
        self.meta = dict(peer=base_call(peer or ''), proto=proto, name=self.name, size=self.size,
                         date=date, crc=crc)
        self.meta_path = ''
        self.resume_offset = 0      # bytes already there (from an earlier transfer)
        self._verify = b''          # resume_back: the dropped end of the fragment, compared with what comes again
        self.resume_crc = 0         # CRC (fnc.crc_fnc.get_crc) of those bytes

    def _existing(self, part: str, meta: str) -> int:
        """ usable bytes of an earlier partial file of this key, 0 = start new """
        try:
            st = os.lstat(part)
            if not stat.S_ISREG(st.st_mode) or os.path.getsize(meta) > _META_MAX:
                return 0
            with open(meta, 'r', encoding='utf-8') as fh:
                old = json.load(fh)
        except (OSError, ValueError):
            return 0
        if not isinstance(old, dict) or any(old.get(k) != v for k, v in self.meta.items()):
            return 0
        n = st.st_size
        if self.size is None or not 0 < n < self.size:
            return 0
        return n

    def _write_meta(self):
        meta = dict(self.meta, received=self.received, time=int(time.time()))
        tmp = self.meta_path + '.tmp'
        try:
            with open(tmp, 'w', encoding='utf-8') as fh:
                json.dump(meta, fh)
            os.replace(tmp, self.meta_path)
        except (OSError, ValueError) as e:
            logger.warning(f"FT-RX: cannot write {self.meta_path!r}: {e}")
            try:
                os.unlink(tmp)              # no .json.tmp left behind (DEV-Cleanup r42 NIT)
            except OSError as e2:
                logger.debug(f"FT-RX: {tmp!r} not removed: {e2}")

    def _unlink(self, path: str):
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass

    def open(self, resume: bool = True) -> str:
        """ '' when open (resume_offset > 0: continued), else a reason for the peer """
        if self.size is not None and (self.size < 0 or (self.max_bytes and self.size > self.max_bytes)):
            return REASON_SIZE
        self.root = guard.rx_root(self._cfg)
        if not self.root:
            return REASON_STORE
        guard.cleanup_parts(self.root, self._cfg)
        store = store_path(self.root)
        if not store:
            return REASON_STORE
        part = os.path.join(store, self.key + PART_EXT)
        with guard._active_lock:
            if part in guard._active_parts:
                # the same file from the same station on another connection right now: no resume
                self.key += os.urandom(4).hex()
                part = os.path.join(store, self.key + PART_EXT)
                resume = False
            guard._active_parts.add(part)
        self.part_path = part
        self.meta_path = os.path.join(store, self.key + META_EXT)
        reason = self._open_part(resume)
        if reason:
            with guard._active_lock:
                guard._active_parts.discard(part)
            self.part_path = ''
        return reason

    def _open_part(self, resume: bool) -> str:
        part = self.part_path
        full = offset = self._existing(part, self.meta_path) if resume else 0
        if offset and self.resume_back:
            offset = max(0, offset - self.resume_back)
        if not self.space_ok((self.size or 0) - offset):
            logger.warning(f"FT-RX: not enough free space in {self.root} for {self.size} bytes")
            return REASON_SPACE
        nofollow = getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0)
        try:
            if offset:
                fd = os.open(part, os.O_RDWR | nofollow)
                fh = os.fdopen(fd, 'r+b')
                if not stat.S_ISREG(os.fstat(fd).st_mode):
                    fh.close()
                    return REASON_STORE
                crc = 0
                left = offset
                while left:
                    chunk = fh.read(min(_READ_STEP, left))
                    if not chunk:
                        break
                    crc = get_crc(chunk, crc)
                    left -= len(chunk)
                offset -= left
                # WinSTOP point 7: the bytes received again must be the same, else it is another file
                self._verify = fh.read(max(0, full - offset)) if self.resume_back else b''
                fh.truncate(offset)
                fh.seek(offset)
                self.resume_offset = offset
                self.resume_crc = crc
            else:
                self._unlink(part)          # a fragment of this key that can not be continued: start new
                flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | nofollow
                try:
                    fd = os.open(part, flags, 0o644)
                except FileNotFoundError:
                    # the empty store was just removed by a finished transfer: once more
                    if not store_path(self.root):
                        return REASON_STORE
                    fd = os.open(part, flags, 0o644)
                fh = os.fdopen(fd, 'wb')
        except (OSError, ValueError) as e:
            logger.warning(f"FT-RX: cannot open {part!r}: {e}")
            return REASON_STORE
        self._fh = fh
        self.received = self.resume_offset
        self.hold()
        self._next_free_check = self.received + guard.FREE_CHECK_STEP
        self.final_path = os.path.join(self.root, self.name)
        self._write_meta()
        if self.peer_name not in (self.name, self.name.encode()):
            logger.info(f"FT-RX: file name {self.peer_name!r} stored as {self.name!r}")
        return ''

    def adopt(self, back: int, protos=ADOPT_PROTOS) -> int:
        """
        DIDADIT after AutoBIN: this (new, empty) partial file takes over the largest fragment of protos for the same
        station, name and size, without its last <back> bytes (WinSTOP: repeat bytes - reconnect text). The fragment
        is renamed, not copied. Returns the bytes now there (resume_offset), 0 = nothing taken over.
        """
        if self._fh is None or self.received or not self.meta_path:
            return 0
        found = _find_foreign(os.path.dirname(self.part_path), self.meta['peer'], self.name, self.size, protos,
                              skip=self.part_path)
        if not found:
            return 0
        part, meta_path, size = found
        keep = size - max(0, int(back or 0))
        if keep <= 0:
            return 0
        nofollow = getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0)
        try:
            self._fh.close()
            self._fh = None
            os.replace(part, self.part_path)
            fd = os.open(self.part_path, os.O_RDWR | nofollow)
            fh = os.fdopen(fd, 'r+b')
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                fh.close()
                raise OSError('not a regular file')
            fh.truncate(keep)
            fh.seek(keep)
        except OSError as e:
            logger.warning(f"FT-RX: cannot take over the fragment {part!r}: {e}, received from the start")
            self._reopen_empty()
            return 0
        self._unlink(meta_path)
        self._fh = fh
        self.resume_offset = self.received = keep
        self.resume_crc = 0             # DIDADIT checks PARTMD5 (host), not the AutoBIN CRC
        self._next_free_check = self.received + guard.FREE_CHECK_STEP
        self._write_meta()
        logger.info(f"FT-RX: {self.name!r}: fragment of {size} bytes of another protocol taken over, "
                    f"continued at byte {keep} (the last {size - keep} bytes are received again)")
        return keep

    def _reopen_empty(self):
        """ after a failed adopt: a new empty partial file again (the reception goes on from 0) """
        self._unlink(self.part_path)
        nofollow = getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0)
        try:
            fd = os.open(self.part_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | nofollow, 0o644)
            self._fh = os.fdopen(fd, 'wb')
        except OSError as e:
            logger.warning(f"FT-RX: cannot open {self.part_path!r} again: {e}")
            self._fh = None
            self.error = REASON_STORE

    def write(self, data: bytes) -> bool:
        if self._verify:
            n = min(len(data), len(self._verify))
            if bytes(data[:n]) != self._verify[:n]:
                logger.warning(f"FT-RX: {self.name!r}: the bytes sent again differ from the partial file - "
                               f"another file with the same name, size and date; not appended, the next "
                               f"transfer starts from the beginning")
                self._verify = b''
                self.error = REASON_OTHER_FILE
                self.forget()
                self._unlink(self.part_path)
                self.meta_path = ''
                return False
            self._verify = self._verify[n:]
        return super().write(data)

    def close(self):
        """ stop; the partial file and its .json stay for a later resume """
        was_open = self._fh is not None
        super().close()
        if was_open and not self.done and self.meta_path:
            self._write_meta()

    def forget(self):
        """ the partial file must not be continued (e.g. CRC mismatch): the .json goes """
        self.close()
        if self.meta_path:
            self._unlink(self.meta_path)

    def finalize(self) -> str:
        final = super().finalize()
        if final and self.meta_path:
            self._unlink(self.meta_path)
            try:
                os.rmdir(os.path.dirname(self.meta_path))     # only when empty: no clutter in rx_dir
            except OSError:
                pass
        return final
