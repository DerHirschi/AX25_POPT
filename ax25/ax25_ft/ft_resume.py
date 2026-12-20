"""
Common resume store (PLAN_DATEI §3.2): <rx_dir>/.popt_ft/<key>.popt-part + <key>.json.

The key is built from the peer (base call of the L2 connection), protocol, name, size, date and CRC of the
announced file: a partial file is only continued for the same station and the same file (Anhang A2.3 -
same name with other content must never be appended). The bytes on disk count, the .json only describes
them; the sender checks the CRC of those bytes before it continues (#BIN#) - a damaged fragment can not
slip through. Tk-free; used by DefaultMODE.open_file (AutoBIN now, YAPP in S3).
"""
import hashlib
import json
import os
import stat
import time

from ax25.ax25_ft import ft_rx_guard as guard
from ax25.ax25_ft.ft_rx_guard import PART_EXT, STORE_DIR, META_EXT, REASON_SIZE, REASON_SPACE, REASON_STORE
from cfg.ft_cfg import base_call
from cfg.logger_config import logger
from fnc.crc_fnc import get_crc

_READ_STEP = 64 * 1024
_META_MAX = 4096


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
        offset = self._existing(part, self.meta_path) if resume else 0
        if offset and self.resume_back:
            offset = max(0, offset - self.resume_back)
        free = guard._free_bytes(self.root)
        if free is None or free - ((self.size or 0) - offset) < guard._min_free(self._cfg):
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
        self._next_free_check = self.received + guard.FREE_CHECK_STEP
        self.final_path = os.path.join(self.root, self.name)
        self._write_meta()
        if self.peer_name not in (self.name, self.name.encode()):
            logger.info(f"FT-RX: file name {self.peer_name!r} stored as {self.name!r}")
        return ''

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
