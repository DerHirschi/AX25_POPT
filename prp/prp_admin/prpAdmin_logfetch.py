"""
PRIO 17 P4: fetch all log files of the remote station in one go ("Logs holen"), client side, no GUI.

    1. GET_LOGS {op: files, since}           -> list of the log files (name, size, mtime)
    2. per file GET_LOGS {op: fetch, f, off}  -> ranges of whole lines, binary, LZHUF compressed (admin v2)

Always one request on the air, so QSO/CLI fit in between. Every range is checked (offset, CRC32 of the text).
The files go into a new folder '<call>_logs_<YYMMDD-HHMMSS>' below the chosen folder: nothing of the user is
overwritten, and a name from the remote station must pass the same rule as on the server (no path).

Counted for the proof that the transfer is compressed: raw = bytes read from the log files on the remote
station, wire = bytes of the admin answers on the link (after LZHUF, with headers).
"""
import os
import re
import shutil
import time
import zlib

from cfg.logger_config import PRP_ADMIN_LOG
from prp.prp_admin.prpAdmin_v2 import RAW_KEY
from prp.prp_admin.prp_admin_modules.prpAdminMod_log import is_log_name, DL_RANGE_MAX

logger = PRP_ADMIN_LOG

PART_SUFFIX = '.part'

TOTAL_MAX   = 1 << 30       # listed bytes of one fetch; more is refused (a remote names the sizes itself)
SPACE_RESERVE = 64 << 20    # free space left in the target folder after the fetch
ST_LISTING  = 'listing'
ST_CONFIRM  = 'confirm'     # the list came, the user is asked (confirm returned None; answer() goes on)
ST_FETCHING = 'fetching'
ST_DONE     = 'done'
ST_FAILED   = 'failed'
ST_STOPPED  = 'stopped'


def folder_name(call: str, now=None) -> str:
    call = re.sub(r'[^A-Za-z0-9-]', '', str(call or '')) or 'station'
    return f"{call}_logs_{time.strftime('%y%m%d-%H%M%S', time.localtime(now))}"


class LogFetch:
    """
    Drives the download with the admin client (PRPAdminClient.request). on_change(fetch) runs after every
    step (in the thread of the client's callbacks: the PRP tasker since R56 2b). confirm(fetch) runs once after
    the list came (files, total known), before anything is fetched: True goes on, False stops, None waits in
    ST_CONFIRM for answer(go) (the window asks the user, prp.logs_answer). The folder is 0700, the files 0600.
    """

    def __init__(self, client, dest_dir: str, call: str, since: str = '', on_change=None, label=None,
                 confirm=None):
        self.client     = client
        self.since      = since or ''
        self.dir        = os.path.join(dest_dir, folder_name(call))
        self.on_change  = on_change
        self._confirm   = confirm
        self._label     = label or (lambda text: text)
        self.state      = ST_LISTING
        self.error      = ''
        self.files      = []        # [[name, size, mtime], ...] as listed
        self.idx        = 0         # file being fetched
        self.off        = 0         # next offset in it
        self.done_files = []        # names saved
        self.changed    = []        # names that were rotated while fetching (saved as far as read)
        self.truncated  = False     # the remote list was cut (more files than one answer holds)
        self.raw        = 0         # bytes read from the log files (remote)
        self.text       = 0         # bytes of log text received (after masking)
        self.wire       = 0         # bytes of the answers on the link
        self.masked     = 0         # secret values the remote station masked
        self.cut_lines  = 0         # lines longer than a range: only their start came (remote 'cut')
        self.total      = 0         # listed bytes (less the part of a file rotated meanwhile)
        self.listed     = 0         # listed bytes as the list came: the bound of what is written
        self.started    = time.time()
        self.job        = None
        self._fh        = None
        self._part      = ''

    # ======================================================================
    @property
    def active(self):
        return self.state in (ST_LISTING, ST_CONFIRM, ST_FETCHING)

    @property
    def ratio(self):
        """ wire / raw in percent (100 = not compressed), None before anything came """
        return round(self.wire * 100 / self.raw) if self.raw else None

    def progress(self):
        """ -> (bytes so far, bytes listed) """
        return min(self.raw, self.total), self.total

    def start(self):
        self.job = self.client.request('GET_LOGS', {'op': 'files', 'since': self.since},
                                       label=self._label('files'), on_done=self._on_files)
        self._check_sent()
        return self

    def stop(self):
        if not self.active:
            return
        if self.job is not None:
            self.client.cancel(self.job.id)
        self._end(ST_STOPPED)

    # ======================================================================
    def _check_sent(self):
        # a request that could not be sent comes back through on_done (error); None = no client answer at all
        if self.active and self.job is None:
            self._fail('not sent')

    def _on_files(self, job):
        if not self.active or job.state == 'cancelled':
            return
        if not job.ok:
            self._fail(self._reason(job))
            return
        files = []
        for item in (job.result or {}).get('files') or []:
            try:
                name, size, mtime = str(item[0]), int(item[1]), int(item[2])
            except (IndexError, TypeError, ValueError):
                continue
            if not is_log_name(name) or size < 0 or name in (f[0] for f in files):
                logger.warning(f"PRP Admin log download: name {name[:60]!r} of the remote station skipped")
                continue
            files.append([name, size, mtime])
        self.files = files
        self.truncated = bool((job.result or {}).get('truncated'))
        self.total = sum(f[1] for f in files)
        self.listed = self.total
        self.wire += int(job.rx_total or 0)
        if not files:
            self._end(ST_DONE)
            return
        if self.total > TOTAL_MAX:
            self._fail(f'{self.total} bytes listed, at most {TOTAL_MAX}')
            return
        go = self._confirm(self) if self._confirm is not None else True
        if go is None:
            self.state = ST_CONFIRM
            self._changed()
            return
        if not go:
            self._end(ST_STOPPED)
            return
        self._begin()

    def answer(self, go: bool) -> bool:
        """ the user's answer while ST_CONFIRM: go on or stop; False if nothing waited for it """
        if self.state != ST_CONFIRM:
            return False
        if go:
            self._begin()
        else:
            self._end(ST_STOPPED)
        return True

    def _begin(self):
        try:
            free = shutil.disk_usage(os.path.dirname(os.path.abspath(self.dir))).free
        except OSError as ex:
            self._fail(f'free space unknown: {ex.strerror or ex}')
            return
        if free < self.total + SPACE_RESERVE:
            self._fail(f'{self.total} bytes do not fit (free {free})')
            return
        try:
            os.makedirs(self.dir, mode=0o700, exist_ok=False)
        except OSError as ex:
            self._fail(f'{self.dir}: {ex.strerror or ex}')
            return
        self.state = ST_FETCHING
        self.idx = -1
        self._next_file()

    def _next_file(self):
        self._close(keep=True)
        self.idx += 1
        if self.idx >= len(self.files):
            self._end(ST_DONE)
            return
        name = self.files[self.idx][0]
        self.off = 0
        try:
            path = os.path.join(self.dir, name + PART_SUFFIX)
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_BINARY', 0)
            self._fh = os.fdopen(os.open(path, flags, 0o600), 'wb')
            self._part = path
        except OSError as ex:
            self._fail(f'{name}: {ex.strerror or ex}')
            return
        if self.files[self.idx][1] == 0:
            self._next_file()
            return
        self._request_range()

    def _request_range(self):
        name, size, _mtime = self.files[self.idx]
        self.job = self.client.request('GET_LOGS', {'op': 'fetch', 'f': name, 'off': self.off, 'len': DL_RANGE_MAX},
                                       label=self._label(name), on_done=self._on_range,
                                       expect_bytes=min(DL_RANGE_MAX, max(1, size - self.off)) // 3)
        self._changed()
        self._check_sent()

    def _on_range(self, job):
        if not self.active or job.state == 'cancelled':
            return
        name, size, _mtime = self.files[self.idx]
        if not job.ok and 'line start' in self._reason(job):
            # the file under the name changed (rotated, longer again): keep what was read
            self.changed.append(name)
            self.total -= size - min(size, self.off)
            self._next_file()
            return
        if not job.ok:
            self._fail(self._reason(job))
            return
        r = job.result
        text = r.get(RAW_KEY, b'') or b''
        try:
            n, nxt, rsize = int(r.get('n', -1)), int(r.get('next', -1)), int(r.get('size', -1))
        except (TypeError, ValueError):
            n = nxt = rsize = -1
        if (r.get('f') != name or r.get('off') != self.off or n < 0 or nxt != self.off + n
                or len(text) > DL_RANGE_MAX + 1 or format(zlib.crc32(text) & 0xFFFFFFFF, '08x') != r.get('crc32')):
            self._fail(f'{name}: range {self.off} damaged')
            return
        if self.text + len(text) > self.listed + DL_RANGE_MAX * len(self.files):
            # a log that grows is not followed (one range past its listed size at most): more is a wrong remote
            self._fail(f'{name}: more than the listed {self.listed} bytes')
            return
        try:
            # a cut line (only its start came): end it, so the next line does not stick to it
            self._fh.write(text + b'\n' if r.get('cut') and not text.endswith(b'\n') else text)
        except OSError as ex:
            self._fail(f'{name}: {ex.strerror or ex}')
            return
        self.raw += n
        self.text += len(text)
        self.wire += int(job.rx_total or 0)
        self.masked += int(r.get('masked') or 0)
        self.cut_lines += 1 if r.get('cut') else 0
        self.off = nxt
        if rsize < self.off or (rsize < size and self.off < size):
            # rotated while fetching: the name is a new file now - keep what was read
            self.changed.append(name)
            self.total -= size - min(size, self.off)
            self._next_file()
            return
        if r.get('eof') or self.off >= size or n == 0:
            # the listed size is the snapshot: a log that grows meanwhile is not followed
            self.total += max(0, self.off - size)
            self._next_file()
            return
        self._request_range()

    # ======================================================================
    @staticmethod
    def _reason(job):
        return job.error or str((job.result or {}).get('reason', '')) or job.state

    def _close(self, keep: bool):
        fh, self._fh = self._fh, None
        if fh is None:
            return
        part = self._part                   # fdopen: fh.name is the descriptor
        try:
            fh.close()
            if keep:
                os.replace(part, part[:-len(PART_SUFFIX)])
                self.done_files.append(os.path.basename(part[:-len(PART_SUFFIX)]))
            else:
                os.remove(part)
        except OSError as ex:
            logger.warning(f"PRP Admin log download: {os.path.basename(part)} ({type(ex).__name__})")

    def _fail(self, text):
        self.error = text
        logger.warning(f"PRP Admin log download stopped: {text}")
        self._end(ST_FAILED)

    def _end(self, state):
        self._close(keep=False)
        self.state = state
        self.job = None
        if state == ST_DONE:
            logger.info(f"PRP Admin log download: {len(self.done_files)} files, {self.raw} bytes in the logs, "
                        f"{self.wire} bytes on the link ({self.ratio}%), {self.masked} values masked")
        self._changed()

    def _changed(self):
        if self.on_change is not None:
            self.on_change(self)
