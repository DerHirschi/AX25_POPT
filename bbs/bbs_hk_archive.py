"""
BBS housekeeping H-4: the archive of the final stage (doc/protokolle/bbs_housekeeping.md 4; audit A7, H1 a).

One ZIP per night (`bbs_YYYY-MM-DD.zip`, member `bbs_YYYY-MM-DD.txt`; SECURITY>BBS-129 SOLL 1: only the night's
mails are written, never the month again) in the archive dir, in the format of the mail import (bbs_mail_import.md: `SP|SB to [@ bbs] < from[@bbs] $BID`,
subject line, text, `/EX`), so the import reads it back. SECURITY>BBS-127 MUSS 2: the dir is 0700
(core.security.store.make_private_dir), the ZIP 0600 and replaced atomically (temp file + os.replace); never a
symlink. A second run in the same night writes that night's file anew (it holds one night). `keep` counts
months: the nights of the oldest months over it go. Too little free space (below twice the new size): nothing written, the caller keeps the mails in X.
No Tk, no DB.
"""
import os
import re
import time
import shutil
import tempfile
import zipfile
from datetime import datetime

from core.security.store import make_private_dir

FILE_MODE = 0o600
ARCHIVE_PREFIX = 'bbs_'
_EOL = b'\n'
NAME_RE = re.compile(r'^bbs_(\d{4}-\d{2})-\d{2}\.zip\Z')      # KANN 2: only our own files go
TMP_PREFIX = '.bbs_arch_'
TMP_STALE = 3600                    # KANN 3: temp files of a crash older than this go at the next run


def _line(value) -> bytes:
    if isinstance(value, bytes):
        value = value.decode('UTF-8', 'ignore')
    return str(value or '').replace('\r', ' ').replace('\n', ' ').strip().encode('UTF-8', 'ignore')


def _body(header, text) -> bytes:
    """ R: lines first (the import reads the origin from them), then the text; a line '/EX' of the text gets a
        leading '>' (the import strips blanks) so it cannot end the mail early; an empty text becomes one blank
        line (the import needs text) """
    out = []
    for part in (header, text):
        if isinstance(part, str):
            part = part.encode('UTF-8', 'ignore')
        for line in (part or b'').replace(b'\r\n', b'\n').replace(b'\r', b'\n').split(b'\n'):
            out.append(b'>' + line if line.strip().upper() == b'/EX' else line)
    while out and not out[-1].strip():
        out.pop()
    return _EOL.join(out or [b' ']) + _EOL


def mail_text(mail: dict) -> bytes:
    """ one mail in the import format. mail: typ, to_call, to_bbs, from_call, from_bbs, bid, subject, header, msg """
    typ = 'SB' if str(mail.get('typ') or '').upper() == 'B' else 'SP'
    to_add = _line(mail.get('to_call'))
    if mail.get('to_bbs'):
        to_add += b' @ ' + _line(mail.get('to_bbs'))
    from_add = _line(mail.get('from_call'))
    if mail.get('from_bbs'):
        from_add += b'@' + _line(mail.get('from_bbs'))
    head = typ.encode() + b' ' + to_add + b' < ' + from_add
    if mail.get('bid'):
        head += b' $' + _line(mail.get('bid'))
    return head + _EOL + (_line(mail.get('subject')) or b' ') + _EOL + _body(mail.get('header'), mail.get('msg')) \
        + b'/EX' + _EOL


def archive_path(folder: str, day: datetime) -> str:
    return os.path.join(folder, f'{ARCHIVE_PREFIX}{day:%Y-%m-%d}.zip')


def _clean_stale(folder: str, now: float):
    """ KANN 3: temp files left by a crash or a power cut """
    for name in os.listdir(folder):
        full = os.path.join(folder, name)
        try:
            if name.startswith(TMP_PREFIX) and name.endswith('.tmp') and not os.path.islink(full) \
                    and now - os.lstat(full).st_mtime > TMP_STALE:
                os.unlink(full)
        except OSError:
            continue                # gone meanwhile


def append_night(folder: str, mails, day: datetime, keep: int):
    """ The mails of one night into that night's ZIP. -> path, or None when nothing was written (no mail, no data
        folder, too little space, any error: the caller keeps the mails in X and logs). The nights of the months
        over `keep` go, the oldest first. """
    mails = list(mails or ())
    if not mails:
        return None
    data = b''.join(mail_text(m) for m in mails)
    try:
        make_private_dir(folder)
    except OSError:                 # FileNotFoundError: data/bbs is missing (KANN 1); the mails stay in X
        return None
    _clean_stale(folder, time.time())
    path = archive_path(folder, day)
    if os.path.islink(path):
        return None
    old_size = os.path.getsize(path) if os.path.isfile(path) else 0
    if shutil.disk_usage(folder).free < 2 * (old_size + len(data)):
        return None
    member = f'{ARCHIVE_PREFIX}{day:%Y-%m-%d}.txt'
    if old_size:                    # a second run this night: the night's text first (one night, small); read
        try:                        # before mkstemp, so no open fd is left when it fails (SECURITY>BBS-129 KANN)
            with zipfile.ZipFile(path) as old:
                data = old.read(member) + data
        except Exception:           # noqa: BLE001 - a broken night file: nothing written, the mails stay X
            return None
    fd, tmp = tempfile.mkstemp(prefix=TMP_PREFIX, suffix='.tmp', dir=folder)     # 0600 (mkstemp)
    try:
        with os.fdopen(fd, 'wb') as raw, zipfile.ZipFile(raw, 'w', zipfile.ZIP_DEFLATED) as out:
            out.writestr(member, data)
        os.replace(tmp, path)
    except Exception:               # noqa: BLE001 - KANN 1: any error (MemoryError, LargeZipFile, KeyError ...)
        return None
    finally:
        if os.path.exists(tmp):
            try:
                os.unlink(tmp)
            except OSError:
                pass                # gone already; the archive before is untouched
    prune(folder, keep)
    return path


def prune(folder: str, keep: int) -> list:
    """ the nights of the months over `keep` (oldest months first) go; only files of NAME_RE; -> removed names """
    names = sorted(n for n in os.listdir(folder) if NAME_RE.match(n) and not os.path.islink(os.path.join(folder, n)))
    months = sorted({NAME_RE.match(n).group(1) for n in names})
    old = set(months[:max(0, len(months) - max(1, int(keep)))])
    gone = [n for n in names if NAME_RE.match(n).group(1) in old]
    for name in gone:
        try:
            os.unlink(os.path.join(folder, name))
        except OSError:
            pass                    # removed meanwhile: tried again at the next prune
    return gone
