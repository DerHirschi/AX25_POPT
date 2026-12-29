"""
BBS housekeeping H-4: the archive of the final stage (doc/protokolle/bbs_housekeeping.md 4; audit A7, H1 a).

One ZIP per month (`bbs_YYYY-MM.zip`) in the archive dir; each night that archives adds one member
`bbs_YYYY-MM-DD.txt` in the format of the mail import (bbs_mail_import.md: `SP|SB to [@ bbs] < from[@bbs] $BID`,
subject line, text, `/EX`), so the import reads it back. SECURITY>BBS-127 MUSS 2: the dir is 0700
(core.security.store.make_private_dir), the ZIP 0600 and replaced atomically (temp file + os.replace); never a
symlink. Too little free space (below twice the new size): nothing written, the caller keeps the mails in X.
No Tk, no DB.
"""
import os
import shutil
import tempfile
import zipfile
from datetime import datetime

from core.security.store import make_private_dir

FILE_MODE = 0o600
ARCHIVE_PREFIX = 'bbs_'
_EOL = b'\n'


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
    return os.path.join(folder, f'{ARCHIVE_PREFIX}{day:%Y-%m}.zip')


def append_night(folder: str, mails, day: datetime, keep: int):
    """ The mails of one night into the month's ZIP (a new member per night). -> path, or None when nothing was
        written (no mail, too little space, an error: the caller keeps the mails in X and logs). Old monthly
        archives over `keep` go, the oldest first. """
    mails = list(mails or ())
    if not mails:
        return None
    data = b''.join(mail_text(m) for m in mails)
    make_private_dir(folder)
    path = archive_path(folder, day)
    if os.path.islink(path):
        return None
    old_size = os.path.getsize(path) if os.path.isfile(path) else 0
    if shutil.disk_usage(folder).free < 2 * (old_size + len(data)):
        return None
    member = f'{ARCHIVE_PREFIX}{day:%Y-%m-%d}.txt'
    fd, tmp = tempfile.mkstemp(prefix='.bbs_arch_', suffix='.tmp', dir=folder)     # 0600 (mkstemp)
    try:
        with os.fdopen(fd, 'wb') as raw, zipfile.ZipFile(raw, 'w', zipfile.ZIP_DEFLATED) as out:
            if old_size:
                with zipfile.ZipFile(path) as old:
                    for info in old.infolist():
                        if info.filename != member:
                            out.writestr(info, old.read(info.filename))
                        else:
                            data = old.read(info.filename) + data      # a second run in the same night appends
            out.writestr(member, data)
        os.replace(tmp, path)
    except (OSError, zipfile.BadZipFile):
        try:
            os.unlink(tmp)
        except OSError:
            pass                    # the temp file is gone already; the old archive is untouched
        return None
    prune(folder, keep)
    return path


def prune(folder: str, keep: int) -> list:
    """ the monthly archives over `keep` (oldest first) go; -> the removed names """
    names = sorted(n for n in os.listdir(folder) if n.startswith(ARCHIVE_PREFIX) and n.endswith('.zip')
                   and not os.path.islink(os.path.join(folder, n)))
    gone = names[:max(0, len(names) - max(1, int(keep)))]
    for name in gone:
        try:
            os.unlink(os.path.join(folder, name))
        except OSError:
            pass                    # removed meanwhile or not ours: tried again at the next prune
    return gone
