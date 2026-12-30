"""
PRIO 88 stage 5 (KOORDINATION>GUI-200/201, sketch DEV-GUI/berichte/SKIZZE_GUI200_ANHAENGE.md): the Tk free model
of the window 'Received files' - the 7plus files the BBS put together and the ones still being collected, over
the facade of DEV-BBS (bbs/bbs_ui_port.py):

    snapshot bbs.attach_files     the received files (index of the BBS's file folder)
    snapshot bbs.attach_pending   the files being collected (parts found of total)
    query    bbs.attach_get       a piece of a file of the index, base64, at most GET_MAX bytes
    query    bbs.attach_folder    the file folder on the PoPT computer (to show it there)

All four are local only: over a network the core refuses them (paths of the PoPT computer never leave it), the
window then says so (local()). Snapshots are read again only when their version changed (ui_access.snapshot).

Download: the pieces one after the other over query_async (no wait in the Tk thread; the old way where the window
has no collector that polls), written to '<target>.part' (0600) and moved to the target at the end; the size of
the index row, the offsets and the eof flag are checked, a closed window aborts it (the .part file is removed).
Snapshots and answers come frozen from the client (tuples, mappingproxy): read as Mapping / sequence, the rows
are plain copies. Names: only of the snapshot (never typed); the name suggested for saving is the last path part
without control characters (safe_name). Nothing is opened or run (decision GUI-205 (3)).
Tk-free; Tk thread only.
"""
import base64
import binascii
import logging
import os
import time
from collections.abc import Mapping

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from gui.guiMain import ui_access
from gui.guiMain.ui_access import snapshot_version   # S3.4a: the version from the event stream
import fnc.date_fmt as date_fmt  # PRIO 184 (rest d): the date format of the GUI

HELP_TOPIC = 'attachments'  # data/help/<lang>/topics/attachments.txt: both windows (send and receive)
FILES = 'bbs.attach_files'
PENDING = 'bbs.attach_pending'
GET = 'bbs.attach_get'
FOLDER = 'bbs.attach_folder'
GET_MAX = 32 * 1024         # = bbs_ui_port.GET_MAX: bytes of one bbs.attach_get
FILE_MAX = 64 * 1024 * 1024     # a row above this is not downloaded (the BBS stores at most 512 kB per file)
NAME_MAX = 120              # characters of a suggested file name
TIME_FMT = '%d.%m.%y %H:%M'     # = msgcenter center_win.TIME_FMT

# status keys (texts in cfg/string_tab_msgcenter.py)
ST_OK = 'mc_files_st_ok'
ST_REPAIRED = 'mc_files_st_repaired'
ST_UNPACKED = 'mc_files_st_unpacked'
ST_REFUSED = 'mc_files_st_refused'


# ------------------------------------------------------------------ rows
def fmt_size(size) -> str:
    if not isinstance(size, int) or isinstance(size, bool) or size < 0:
        return ''
    if size < 1000:
        return f'{size} B'
    if size < 1000 * 1000:
        return f'{size / 1000:.1f} kB'
    return f'{size / (1000 * 1000):.1f} MB'


def fmt_time(epoch) -> str:
    if not isinstance(epoch, (int, float)) or isinstance(epoch, bool) or epoch <= 0:
        return ''
    try:
        return date_fmt.strftime(TIME_FMT, time.localtime(epoch))
    except (OverflowError, OSError, ValueError):
        return ''


def _text(value) -> str:
    return '' if value is None else str(value)


def status(row: dict, tr) -> str:
    """ the status column of a received file: ok / repaired / unpacked (n) / unpack refused: reason """
    unzip = _text(row.get('unzip'))
    if unzip == 'ok':
        text = tr(ST_UNPACKED).format(len(row.get('files') or ()))
    elif unzip:
        reason = unzip.split(':', 1)[1].strip() if ':' in unzip else unzip
        text = tr(ST_REFUSED).format(reason)
    else:
        text = tr(ST_OK)
    if row.get('repaired'):
        text = f"{text}, {tr(ST_REPAIRED)}"
    return text


def file_rows(snap) -> list:
    """ the rows of bbs.attach_files, newest first; each: dict with file, files, size, sender, receiver, time,
        bids, repaired, unzip (only rows with a file name) """
    rows = []
    for row in snap if isinstance(snap, (list, tuple)) else ():
        if not isinstance(row, Mapping) or not _text(row.get('file')):
            continue
        size = row.get('bytes')
        rows.append({'file': _text(row.get('file')), 'files': [_text(n) for n in row.get('files') or () if n],
                     'size': size if isinstance(size, int) and not isinstance(size, bool) else None,
                     'sender': _text(row.get('sender')), 'receiver': _text(row.get('receiver')),
                     'time': row.get('time'), 'bids': [_text(b) for b in row.get('bids') or () if b],
                     'repaired': bool(row.get('repaired')), 'unzip': _text(row.get('unzip'))})
    rows.reverse()
    return rows


def missing_parts(parts, total) -> list:
    """ the part numbers 1..total not in parts """
    if not isinstance(total, int) or isinstance(total, bool) or total <= 0:
        return []
    have = {p for p in parts or () if isinstance(p, int) and not isinstance(p, bool)}
    return [n for n in range(1, min(total, 255) + 1) if n not in have]


def ranges(numbers) -> str:
    """ 1 2 3 5 7 8 -> '1-3, 5, 7-8' """
    out, start, last = [], None, None
    for n in sorted(numbers):
        if start is None:
            start = last = n
        elif n == last + 1:
            last = n
        else:
            out.append(str(start) if start == last else f'{start}-{last}')
            start = last = n
    if start is not None:
        out.append(str(start) if start == last else f'{start}-{last}')
    return ', '.join(out)


def pending_rows(snap) -> list:
    """ the rows of bbs.attach_pending, oldest first; each: dict with name, sender, receiver, size, total,
        found, missing (numbers), first, expires (None until the facade gives it) """
    rows = []
    for row in snap if isinstance(snap, (list, tuple)) else ():
        if not isinstance(row, Mapping):
            continue
        total = row.get('total') if isinstance(row.get('total'), int) else 0
        found = sorted({p for p in row.get('parts') or () if isinstance(p, int) and not isinstance(p, bool)})
        given = row.get('missing')
        missing = [p for p in given if isinstance(p, int)] if isinstance(given, (list, tuple)) else \
            missing_parts(found, total)
        expires = row.get('expires')
        rows.append({'name': _text(row.get('name83')), 'sender': _text(row.get('sender')),
                     'receiver': _text(row.get('receiver')), 'size': row.get('size'), 'total': total,
                     'found': len(found), 'missing': missing, 'first': row.get('first'),
                     'expires': expires if isinstance(expires, (int, float)) else None})
    rows.sort(key=lambda r: r['first'] if isinstance(r['first'], (int, float)) else 0)
    return rows


def safe_name(name: str) -> str:
    """ the name suggested for saving: the last path part (either slash), no control characters, not empty,
        not a dot name; at most NAME_MAX characters (the extension kept) """
    base = str(name or '').replace('\\', '/').rsplit('/', 1)[-1]
    base = ''.join(ch for ch in base if ch.isprintable() and ch not in '<>:"|?*').strip().strip('.')
    if not base:
        return 'file'
    if len(base) > NAME_MAX:
        stem, dot, ext = base.rpartition('.')
        base = (stem[:NAME_MAX - len(ext) - 1] + '.' + ext) if dot and len(ext) < 16 else base[:NAME_MAX]
    return base


# ------------------------------------------------------------------ core
def _ask(owner, query: str, done, /, **args) -> int:
    """ a query without waiting where the window's collector polls the client (query_async), else the old way
        (core_query_then answers a short query at once). done(ok, error, value); the ticket / job, 0 if not sent """
    col = ui_access._collector_of(owner)
    if col is not None and hasattr(col, 'poll_client'):
        ticket = ui_access.core_query_async(owner, query, done, **args)
        if ticket:
            return ticket
    return ui_access.core_query_then(owner, query, done, **args)


class AttachModel:
    """ owner: the window (its main window holds the client) """

    def __init__(self, owner):
        self._owner = owner

    def local(self) -> bool:
        """ the client is the one of the PoPT computer (the facade is local only) """
        client = ui_access.client_of(self._owner)
        return client is not None and getattr(client, 'origin', 'local') == 'local'

    def versions(self) -> tuple:
        """ (files, pending) version: the window redraws only when one changed """
        return snapshot_version(self._owner, FILES), snapshot_version(self._owner, PENDING)

    def files(self) -> list:
        return file_rows(ui_access.snapshot(self._owner, FILES))

    def pending(self) -> list:
        return pending_rows(ui_access.snapshot(self._owner, PENDING))

    def folder(self, done) -> int:
        """ done(path or '') - the file folder on the PoPT computer """
        def came(ok, _error='', value=None):
            done(str(value) if ok and isinstance(value, str) else '')
        return _ask(self._owner, FOLDER, came)

    def download(self, row: dict, name: str, target: str, on_progress=None, on_done=None):
        """ a Download of name (the row's file or one of its files) to target; started at once """
        dl = Download(self._owner, name, target, row.get('size') if name == row.get('file') else None,
                      on_progress, on_done)
        dl.start()
        return dl


class Download:
    """ the pieces of one file to target: on_progress(done_bytes, size), on_done(ok, error) once """

    def __init__(self, owner, name: str, target: str, size=None, on_progress=None, on_done=None, ask=None):
        self._owner, self._name, self._target = owner, str(name), str(target)
        self._size = size if isinstance(size, int) and size >= 0 else None
        self._progress, self._on_done = on_progress, on_done
        self._ask = ask or (lambda query, done, /, **args: _ask(owner, query, done, **args))
        self._part = self._target + '.part'
        self._fd = None
        self._offset = 0
        self._gen = 0
        self.finished = False
        self.error = ''
        self._made = False          # the .part is ours (O_EXCL): only then is it removed

    @property
    def offset(self) -> int:
        return self._offset

    def start(self):
        if self._size is not None and self._size > FILE_MAX:
            return self._end(False, 'too big')
        try:
            # SEC-418: O_EXCL - an existing file or link of that name is neither followed nor overwritten
            self._fd = os.open(self._part, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_BINARY', 0),
                               0o600)
            self._made = True
        except FileExistsError:
            return self._end(False, f'{os.path.basename(self._part)} exists')
        except OSError as ex:
            return self._end(False, f'{type(ex).__name__}: {ex.strerror or ex}')
        self._next()

    def cancel(self):
        """ the window closed or the user stopped: no done; the .part file goes """
        if self.finished:
            return
        self._gen += 1
        self.finished = True
        self._close(remove=True)

    # ------------------------------------------------------------ inside
    def _next(self):
        self._gen += 1
        gen = self._gen

        def came(ok, error='', value=None):
            if gen == self._gen and not self.finished:
                self._piece(ok, error, value)
        if not self._ask(GET, came, name=self._name, offset=self._offset, length=GET_MAX):
            if not self.finished:
                self._end(False, 'no connection to the core')

    def _piece(self, ok, error, value):
        if not ok:
            return self._end(False, str(error or 'failed'))
        if not isinstance(value, Mapping) or value.get('offset') != self._offset:
            return self._end(False, 'unexpected answer')
        size = value.get('size')
        if not isinstance(size, int) or size < 0 or size > FILE_MAX or \
                (self._size is not None and size != self._size):
            return self._end(False, 'the file changed')
        self._size = size
        try:
            data = base64.b64decode(str(value.get('data') or ''), validate=True)
        except (binascii.Error, ValueError):
            return self._end(False, 'unexpected answer')
        if len(data) > GET_MAX or self._offset + len(data) > size:
            return self._end(False, 'unexpected answer')
        try:
            view = memoryview(data)
            while view:
                view = view[os.write(self._fd, view):]
        except OSError as ex:
            return self._end(False, f'{type(ex).__name__}: {ex.strerror or ex}')
        self._offset += len(data)
        if self._progress is not None:
            self._progress(self._offset, size)
        if value.get('eof') or self._offset >= size:
            if self._offset != size:
                return self._end(False, 'the file changed')
            return self._finish()
        if not data:
            return self._end(False, 'unexpected answer')
        self._next()

    def _finish(self):
        try:
            os.fsync(self._fd)
        except OSError:
            pass                # a file system without fsync: the replace below still makes it whole
        self._close(remove=False)
        try:
            os.replace(self._part, self._target)
        except OSError as ex:
            self._remove_part()
            return self._end(False, f'{type(ex).__name__}: {ex.strerror or ex}')
        self._end(True, '')

    def _close(self, remove: bool):
        fd, self._fd = self._fd, None
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass            # closing only
        if remove:
            self._remove_part()

    def _remove_part(self):
        if not self._made:
            return              # not made by us (refused by O_EXCL, never opened): left as it is
        self._made = False
        try:
            os.remove(self._part)
        except FileNotFoundError:
            pass                # never made or already gone: nothing to remove
        except OSError as ex:
            log_throttled(logger, logging.WARNING, 'mc_files_part', f'Received files: .part not removed ({ex})')

    def _end(self, ok: bool, error: str):
        if self.finished:
            return
        self.finished, self.error = True, error
        if not ok:
            self._close(remove=True)
        if self._on_done is not None:
            self._on_done(ok, error)
