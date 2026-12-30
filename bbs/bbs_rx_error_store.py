"""
Safe keeping of received mails that could not be stored (KOORDINATION>BBS-11, decision: never drop).

The partner already got '+' for such a mail and will not send it again: the raw text is
written to data/bbs/rx_error/ (one file per mail, size limited) and the sysop gets a PN.
The directory is capped (number of files and bytes): the oldest files go first.

P120 (bbs.rx_errors / bbs.rx_error_read / bbs.rx_error_delete): list_rx_errors, read_rx_error, delete_rx_error -
only a file name of the directory as save_rx_error wrote it (NAME_RE, never a path); a read is cut at READ_MAX.

No Tk; stdlib plus the BBS logger (Python >= 3.8).
"""
import os
import re
import time

from bbs.bbs_private_files import open_new, private_dir
from cfg.logger_config import BBS_LOG

RX_ERROR_DIR        = 'data/bbs/rx_error/'
RX_ERROR_FILE_MAX   = 512 * 1024            # bytes of raw text per file, the rest is cut (noted in the file)
RX_ERROR_MAX_FILES  = 200
RX_ERROR_MAX_BYTES  = 20 * 1024 * 1024

_RE_SAFE = re.compile(r'[^A-Za-z0-9_-]')


def _safe(name: str, max_len=24) -> str:
    return _RE_SAFE.sub('_', str(name))[:max_len] or 'nobid'


def _prune(path: str, max_files: int, max_bytes: int):
    try:
        files = [os.path.join(path, f) for f in os.listdir(path) if f.endswith('.mail')]
    except OSError:
        return
    files.sort(key=lambda f: os.path.getmtime(f))
    total = sum(os.path.getsize(f) for f in files)
    while files and (len(files) > max_files or total > max_bytes):
        old = files.pop(0)
        try:
            total -= os.path.getsize(old)
            os.remove(old)
        except OSError:
            pass


def save_rx_error(raw: bytes, bid: str, partner: str, reason: str, path=RX_ERROR_DIR,
                  file_max=RX_ERROR_FILE_MAX, max_files=RX_ERROR_MAX_FILES, max_bytes=RX_ERROR_MAX_BYTES):
    """ Returns the file name, or '' if it could not be written. Never raises. """
    try:
        os.makedirs(path, exist_ok=True)
        private_dir(path)                       # R67 hunt: raw mail texts, owner only
        raw = bytes(raw or b'')
        cut = len(raw) > file_max
        head = (f"X-PoPT-RX-Error: {reason}\r"
                f"X-PoPT-From-BBS: {partner}\r"
                f"X-PoPT-BID: {bid}\r"
                f"X-PoPT-Time: {time.strftime('%Y-%m-%d %H:%M:%S')}\r"
                f"X-PoPT-Size: {len(raw)}{' (cut)' if cut else ''}\r\r").encode('latin-1', 'replace')
        name = f"{time.strftime('%Y%m%d-%H%M%S')}_{_safe(partner, 10)}_{_safe(bid)}"
        file = os.path.join(path, name + '.mail')
        n = 1
        while os.path.exists(file):
            file = os.path.join(path, f'{name}_{n}.mail')
            n += 1
        with open_new(file) as f:               # 0o600
            f.write(head + raw[:file_max])
    except Exception as ex:
        # the caller reports 'NOT SAVED'; the reason (disk full, rights, path) belongs in the log
        BBS_LOG.error(f'RX error store: mail {bid} from {partner} not written to {path}: {ex!r}')
        return ''
    try:
        _prune(path, max_files, max_bytes)
    except Exception as ex:
        # BBS-13: the mail is written, a failing clean-up must not hide its file name
        BBS_LOG.warning(f'RX error store: clean-up of {path} failed: {ex!r}')
    return file


# ------------------------------------------------------------------------------------------- P120: the diagnose tab
NAME_RE = re.compile(r'^[0-9]{8}-[0-9]{6}_[A-Za-z0-9_-]{1,10}_[A-Za-z0-9_-]{1,24}(?:_[0-9]{1,4})?\.mail\Z')
HEAD_MAX = 1024                 # bytes read for the X-PoPT head of one file in the list
READ_MAX = 64 * 1024            # bytes of a file read for the window (bbs.rx_error_read)
_HEAD_KEYS = {'X-PoPT-RX-Error': 'reason', 'X-PoPT-From-BBS': 'partner', 'X-PoPT-BID': 'bid',
              'X-PoPT-Time': 'time'}


def _file(name: str, path: str):
    """ the full name of a file of the directory, None for anything else (no path, no other name form) """
    name = str(name or '')
    if not NAME_RE.match(name) or os.path.basename(name) != name:
        return None
    file = os.path.join(path, name)
    return file if os.path.isfile(file) and not os.path.islink(file) else None


def _head(data: bytes) -> dict:
    out = {}
    for line in data.split(b'\r\r', 1)[0].split(b'\r')[:8]:
        key, _sep, value = line.decode('latin-1', 'replace').partition(': ')
        if key in _HEAD_KEYS:
            out[_HEAD_KEYS[key]] = ''.join(c if ' ' <= c <= '~' else '?' for c in value)[:120]
    return out


def list_rx_errors(path=RX_ERROR_DIR) -> list:
    """ [{name, size, mtime, reason, partner, bid, time}] newest first, without the mail text """
    try:
        names = [n for n in os.listdir(path) if NAME_RE.match(n)]
    except OSError:
        return []
    out = []
    for name in names:
        file = _file(name, path)
        if file is None:
            continue
        try:
            with open(file, 'rb') as f:
                head = _head(f.read(HEAD_MAX))
            st = os.stat(file)
        except OSError:
            continue
        out.append(dict({'reason': '', 'partner': '', 'bid': '', 'time': ''}, name=name, size=st.st_size,
                        mtime=st.st_mtime, **head))
    return sorted(out, key=lambda e: (-e['mtime'], e['name']))[:RX_ERROR_MAX_FILES]


def read_rx_error(name: str, path=RX_ERROR_DIR, limit: int = READ_MAX):
    """ {name, size, text, cut} - the text latin-1, CR as line end, at most limit bytes; None: no such file """
    file = _file(name, path)
    if file is None:
        return None
    try:
        size = os.path.getsize(file)
        with open(file, 'rb') as f:
            data = f.read(limit)
    except OSError:
        return None
    text = data.replace(b'\r\n', b'\r').replace(b'\n', b'\r').decode('latin-1', 'replace').replace('\r', '\n')
    return {'name': name, 'size': size, 'text': text, 'cut': size > limit}


def delete_rx_error(name: str, path=RX_ERROR_DIR) -> bool:
    file = _file(name, path)
    if file is None:
        return False
    try:
        os.remove(file)
    except OSError as ex:
        BBS_LOG.warning(f'RX error store: {name} not deleted: {ex!r}')
        return False
    BBS_LOG.info(f'RX error store: {name} deleted by the sysop')
    return True
