"""
Uploads to the file area (DEV-FileTransfer S5b, PLAN_DATEI 3.3 B, KOORDINATION>FILETRANSFER-11/-19).

Rules:
- only after the SYS login (CLI side, cli_cmd_share.py), only when ft_cfg share_upload_enabled is on
- an upload never lands in the file area: it goes to the quarantine UPLOAD_ROOT/<BASECALL>/ (fixed folder
  below data/, created by PoPT, never a link) and is offered only after a sysop released it (release())
- one upload per command: the CLI grants it to the connection (grant_upload), the next incoming file of that
  connection takes it (take_grant via FileTransport.open_file); unused it expires after GRANT_WAIT_S
- limits: share_upload_max_file_kb per file, share_upload_call_kb per call and share_upload_total_kb for the
  whole quarantine (files and partial files on disk plus the bytes granted and not yet received)
- no path from foreign data: the stored name is sanitized (ft_rx_guard), names given for release/discard are
  only compared with listings (ShareArea on the quarantine)

    grant, reason = grant_upload(conn, 'MD1ABC', cfg, name='')
    take_grant(ft_root)                         -> UploadGrant or None (FileTransport RX)
    UploadRxFile(cfg, name, size, grant)        -> RxFile in the quarantine of the call
    list_uploads(call=None)                     -> [(call, Entry)]
    release(call, name, area, rel)              -> (True, final name) / (False, reason)
    discard(call, name)                         -> (True, '') / (False, reason)
    notify_waiting(call, name)                  -> notice 'ft_upload' to the sysop (UploadRxFile.finalize)
"""
import os
import re
import shutil
import stat
import threading
import time
import weakref

from cfg.ft_cfg import base_call
from cfg.logger_config import logger
from ax25.ax25_ft.ft_rx_guard import RxFile, MAX_COLLISIONS, REASON_STORE
from ax25.ax25_ft.share_area import UPLOAD_ROOT, ShareArea, visible_name  # noqa: F401 - UPLOAD_ROOT kept here

GRANT_WAIT_S = 120              # the file has to start this soon after the command
RESERVE_MAX_S = 24 * 3600       # a reservation whose transfer never ended (crash) is dropped after this
MAX_SCAN = 5000                 # entries looked at when summing up the quarantine
DETAIL_NAME_MAX = 64            # characters of the file name in the notice detail (Telegram / PR mail)
_CALL_RE = re.compile(r'[A-Z0-9]{1,9}')        # fullmatch: '$' would let a trailing newline through

_lock = threading.Lock()
_grants = weakref.WeakKeyDictionary()       # connection -> UploadGrant (not taken yet)
_reserved = {}                              # id(grant) -> (grant, bytes): granted, not yet on disk


class UploadGrant:
    def __init__(self, call: str, max_bytes: int, name: str = '', proto: str = ''):
        self.call = call                # base call of the uploader (L2, incoming connection)
        self.max_bytes = int(max_bytes)
        self.name = name                # stored name wanted by the uploader ('' = the name of the header)
        self.proto = proto              # protocol named in the command (only a hint for the reply)
        self.created = time.time()
        self.used = False               # a file was opened with it (one file per grant)

    def expired(self, now=None) -> bool:
        return not self.used and (now or time.time()) - self.created > GRANT_WAIT_S


# ------------------------------------------------------------------ folders
def call_dir_name(call: str) -> str:
    """ folder name of a call in the quarantine, '' if it is no plain call """
    base = base_call(call)
    return base if base and _CALL_RE.fullmatch(base) else ''


def _real_dir(path: str, create: bool) -> str:
    """ real path of a folder that is no link (created with 0700 if wanted), '' otherwise """
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        if not create:
            return ''
        try:
            os.mkdir(path, 0o700)
            st = os.lstat(path)
        except OSError as e:
            logger.warning(f"FT-SHARE: cannot create the upload folder {path!r}: {e}")
            return ''
    except OSError:
        return ''
    if not stat.S_ISDIR(st.st_mode):
        logger.warning(f"FT-SHARE: {path!r} is no real folder (link?) - uploads refused")
        return ''
    return os.path.realpath(path)


def upload_root(create: bool = False, root: str = None) -> str:
    return _real_dir(root or UPLOAD_ROOT, create)


def call_dir(call: str, create: bool = False, root: str = None) -> str:
    base = upload_root(create, root)
    name = call_dir_name(call)
    if not base or not name:
        return ''
    path = _real_dir(os.path.join(base, name), create)
    if path and os.path.dirname(path) != base:
        return ''           # never anything but a direct child of the quarantine
    return path


# ------------------------------------------------------------------- limits
def usage(root: str = None):
    """ ({call folder: bytes}, total bytes) on disk, regular files only (partial files included) """
    base = upload_root(False, root)
    per_call, total, seen = {}, 0, 0
    if not base:
        return per_call, total
    try:
        with os.scandir(base) as it:
            dirs = [de for de in it if de.is_dir(follow_symlinks=False)]
    except OSError:
        return per_call, total
    for de in dirs:
        used = 0
        try:
            with os.scandir(de.path) as it:
                for f in it:
                    seen += 1
                    if seen > MAX_SCAN:
                        break
                    try:
                        st = f.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    if stat.S_ISREG(st.st_mode):
                        used += st.st_size
        except OSError:
            continue
        per_call[de.name] = used
        total += used
    return per_call, total


def _purge_locked(now=None):
    now = now or time.time()
    for conn, grant in list(_grants.items()):
        if grant.expired(now):
            del _grants[conn]
    for key, (grant, _n) in list(_reserved.items()):
        if grant.expired(now) or now - grant.created > RESERVE_MAX_S:
            del _reserved[key]


def grant_upload(connection, call: str, cfg: dict, name: str = '', proto: str = '', root: str = None):
    """ (UploadGrant, '') or (None, reason for the peer) """
    if not cfg.get('share_upload_enabled'):
        return None, 'Uploads are not enabled'
    folder = call_dir_name(call)
    if not folder:
        return None, 'No upload for this call'
    if not upload_root(True, root):
        return None, 'Upload folder not available'
    per_file = int(cfg.get('share_upload_max_file_kb', 0) or 0) * 1024
    per_call = int(cfg.get('share_upload_call_kb', 0) or 0) * 1024
    total = int(cfg.get('share_upload_total_kb', 0) or 0) * 1024
    used_call, used_total = usage(root)
    used_call = used_call.get(folder, 0)
    with _lock:
        _purge_locked()
        old = _grants.pop(connection, None)
        if old is not None:
            _reserved.pop(id(old), None)
        for grant, n in _reserved.values():
            used_total += n
            if grant.call == folder:
                used_call += n
        room = min(per_file, per_call - used_call, total - used_total)
        if room <= 0:
            return None, 'Upload space is full'
        grant = UploadGrant(folder, room, name, proto)
        _grants[connection] = grant
        _reserved[id(grant)] = (grant, room)
    return grant, ''


def cancel_grant(connection):
    with _lock:
        grant = _grants.pop(connection, None)
        if grant is not None:
            _reserved.pop(id(grant), None)


def pending_grant(connection):
    with _lock:
        _purge_locked()
        return _grants.get(connection)


def take_grant(ft_root):
    """ FileTransport RX: the grant of its connection (once), kept on the transfer for further files """
    grant = getattr(ft_root, 'upload_grant', None)
    if grant is not None:
        return grant
    conn = getattr(ft_root, 'connection', None)
    if conn is None:
        return None
    with _lock:
        _purge_locked()
        try:
            grant = _grants.pop(conn, None)
        except TypeError:           # connection object not usable as a key
            return None
    if grant is not None:
        ft_root.upload_grant = grant
    return grant


def done_grant(grant):
    """ the upload is closed (complete or not): its reservation ends, the file counts on disk """
    if grant is not None:
        with _lock:
            _reserved.pop(id(grant), None)


# ------------------------------------------------------------------ RX file
class UploadRxFile(RxFile):
    """ an RxFile in the quarantine folder of the uploader, limit = the grant """

    def __init__(self, cfg: dict, name, size, grant: UploadGrant, root: str = None):
        super().__init__(cfg, grant.name or name, size)
        self.grant = grant
        self.max_bytes = grant.max_bytes
        self._upload_root = root

    def target_root(self) -> str:
        path = call_dir(self.grant.call, True, self._upload_root)
        if not path:
            logger.warning(f"FT-SHARE: no quarantine folder for {self.grant.call}")
        return path

    def close(self):
        super().close()
        done_grant(self.grant)

    def finalize(self) -> str:
        was_done = self.done
        path = super().finalize()
        if path and not was_done:
            notify_waiting(self.grant.call, self.name)
        return path


def notify_waiting(call: str, name: str):
    """ PRIO 109 (b): tell the sysop that an upload waits in the quarantine (notify hub, category 'ft_upload').
        The text has no foreign data; call and name only go into detail (shown by targets with details on). One
        key for all calls: the hub groups a burst into one summary, its targets keep their gaps. Never raises. """
    try:
        from cfg.log_helpers import safe_text
        from core import notify
        detail = f"{call_dir_name(call) or '?'}: {safe_text(str(name or ''))[:DETAIL_NAME_MAX]}"
        notify.publish('ft_upload', notify.message('ft_upload'), detail=detail, key='ft_upload')
    except Exception as ex:
        logger.debug(f"FT-SHARE: upload notice failed: {ex!r}")


# --------------------------------------------------------------- sysop side
def quarantine(root: str = None) -> ShareArea:
    """ the quarantine as a ShareArea (listing and name matching; no links, no partial files) """
    return ShareArea(upload_root(False, root) or (root or UPLOAD_ROOT))


def list_uploads(call: str = None, root: str = None):
    """ [(call, Entry)] complete uploads, of one call or of all """
    area = quarantine(root)
    out = []
    for d in area.listdir(()) or []:
        if not d.is_dir or (call and d.name != call_dir_name(call)):
            continue
        for e in area.listdir((d.name,)) or []:
            if not e.is_dir:
                out.append((d.name, e))
    return out


def _find(call: str, name: str, root: str = None):
    folder = call_dir_name(call)
    if not folder or not name:
        return None, None
    area = quarantine(root)
    if area.cd((), folder) is None:
        return None, None
    return area, area.find_file((folder,), name)


def _move_no_replace(src: str, dst: str) -> bool:
    """ src -> dst without ever replacing dst; False if dst exists """
    try:
        os.link(src, dst)
    except FileExistsError:
        return False
    except OSError:
        pass
    else:
        try:                    # dst is in place; a src that cannot go (Windows lock) stays as a second name
            os.unlink(src)
        except OSError as e:
            logger.warning(f"FT-SHARE: {dst!r} in place, {src!r} stays: {e}")
        return True
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0)
    try:
        fd = os.open(dst, flags, 0o644)
    except FileExistsError:
        return False
    try:
        with open(src, 'rb') as fin, os.fdopen(fd, 'wb') as fout:     # other file system: copy
            shutil.copyfileobj(fin, fout, 64 * 1024)
        shutil.copystat(src, dst, follow_symlinks=False)
        os.unlink(src)
        return True
    except OSError:
        try:
            os.unlink(dst)
        except OSError:
            pass
        raise


def release(call: str, name: str, area: ShareArea, rel=(), root: str = None):
    """
    move an upload into the file area at the position rel (a tuple of listed names of `area`).
    (True, stored name) or (False, reason). Never overwrites: a taken name gets '_1', '_2' ...
    """
    qarea, entry = _find(call, name, root)
    if entry is None:
        return False, 'No such upload'
    target_root = area.root()
    if not target_root:
        return False, 'File area not available'
    for part in rel:
        if not visible_name(part):
            return False, 'No such directory'
    target = os.path.join(target_root, *rel)
    if rel and area.cd(tuple(rel[:-1]), rel[-1]) is None:
        return False, 'No such directory'
    src_q = qarea.root()
    src = os.path.join(src_q, call_dir_name(call), entry.name)
    try:
        st = os.lstat(src)
    except OSError:
        return False, 'No such upload'
    if not stat.S_ISREG(st.st_mode) or (st.st_dev, st.st_ino) != (entry.dev, entry.ino):
        return False, 'Upload changed'
    stem, ext = os.path.splitext(entry.name)
    names = [entry.name] + [f"{stem}_{n}{ext}" for n in range(1, MAX_COLLISIONS + 1)]
    for cand in names:
        dst = os.path.join(target, cand)
        if os.path.dirname(os.path.realpath(dst)) != os.path.realpath(target) or os.path.lexists(dst):
            continue
        try:
            if _move_no_replace(src, dst):
                logger.info(f"FT-SHARE: upload {call_dir_name(call)}/{entry.name!r} released as "
                            f"{'/'.join(rel + (cand,)) if rel else cand!r}")
                return True, cand
        except OSError as e:
            logger.warning(f"FT-SHARE: cannot release {src!r}: {e}")
            return False, REASON_STORE
    return False, 'Name taken'


def discard(call: str, name: str, root: str = None):
    """ delete an upload from the quarantine: (True, '') or (False, reason) """
    qarea, entry = _find(call, name, root)
    if entry is None:
        return False, 'No such upload'
    path = os.path.join(qarea.root(), call_dir_name(call), entry.name)
    try:
        st = os.lstat(path)
        if not stat.S_ISREG(st.st_mode) or (st.st_dev, st.st_ino) != (entry.dev, entry.ino):
            return False, 'Upload changed'
        os.unlink(path)
    except OSError as e:
        logger.warning(f"FT-SHARE: cannot delete {path!r}: {e}")
        return False, REASON_STORE
    logger.info(f"FT-SHARE: upload {call_dir_name(call)}/{entry.name!r} deleted")
    return True, ''
