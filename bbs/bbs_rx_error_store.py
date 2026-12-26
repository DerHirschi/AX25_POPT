"""
Safe keeping of received mails that could not be stored (KOORDINATION>BBS-11, decision: never drop).

The partner already got '+' for such a mail and will not send it again: the raw text is
written to data/bbs/rx_error/ (one file per mail, size limited) and the sysop gets a PN.
The directory is capped (number of files and bytes): the oldest files go first.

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
