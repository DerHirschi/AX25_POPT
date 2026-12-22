""" Local storage of the box mail list (no Tk).

    <root>/<BOX_CALL>/index.json    {"version": 1, "rows": {"<nr>": {...row..., "seen": t, "stored": bool,
                                                                         "complete": bool}}}
    <root>/<BOX_CALL>/msg/<nr>.txt  the mail as received (decoded, '\\r' -> '\\n')

root is data/userdata/<OWN_CALL>/boxmail (see root_for). Every write goes through write_file_atomic; a box call that
is not a safe directory name, or a number that is not a plain integer, is never written. """
import json
import logging
import os
import shutil
import time

from cfg.cfg_fnc import is_safe_call_dirname, write_file_atomic
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from cfg.constant import CFG_data_path, CFG_usertxt_path

MAX_ROWS = 2000            # list entries per box (oldest seen go first)
MAX_MSGS = 500             # stored mails per box (oldest stored go first)
MAX_MSG_BYTES = 64 * 1024  # one mail
MAX_BOXES = 50             # box folders per own call; only folders without stored mails go (security hunt r42)
INDEX_VERSION = 1
DIR_MODE = 0o700           # private mails: owner only (like B-0481)
FILE_MODE = 0o600


def _read_text(path: str) -> str:
    """ index.json as text: UTF-8; an index written by an older PoPT on Windows (code page cp1252, P7) is read in
    that code page instead of being thrown away - the next write stores it in UTF-8 """
    with open(path, 'rb') as f:
        return _read_text_bytes(f.read(), os.path.dirname(path))


def _read_text_bytes(raw: bytes, where: str = '') -> str:
    try:
        return raw.decode('utf-8')
    except UnicodeDecodeError:
        log_throttled(logger, logging.WARNING, ('boxmail_cp1252', where),
                      f'Box mail: index in {where or "?"} is no UTF-8 (older PoPT on Windows), read as cp1252')
        return raw.decode('cp1252', errors='replace')


def root_for(own_call: str) -> str:
    """ '' if the own call is no safe directory name: then nothing is stored """
    own = str(own_call or '').upper()
    if not is_safe_call_dirname(own):
        return ''
    return os.path.join(CFG_data_path, CFG_usertxt_path, own, 'boxmail')


def _box_name(box: str) -> str:
    box = str(box or '').upper()
    return box if is_safe_call_dirname(box) else ''


class BoxMailStore:
    def __init__(self, root: str, clock=time.time):
        self._root = root
        self._clock = clock
        self._cache = {}
        self._unstored = set()      # boxes whose list could not be stored (MAX_BOXES full, gap audit R42 L30)
        self._locked = set()        # boxes whose unreadable index could not be set aside: never overwritten

    @property
    def root(self) -> str:
        return self._root

    # ------------------------------------------------------------------ paths
    def _box_dir(self, box: str) -> str:
        name = _box_name(box)
        return os.path.join(self._root, name) if (self._root and name) else ''

    def _msg_path(self, box: str, nr) -> str:
        d = self._box_dir(box)
        if not d or not isinstance(nr, int) or nr < 0:
            return ''
        return os.path.join(d, 'msg', f'{nr}.txt')

    # ------------------------------------------------------------------ index
    def boxes(self) -> list:
        if not self._root or not os.path.isdir(self._root):
            return []
        return sorted(n for n in os.listdir(self._root)
                      if is_safe_call_dirname(n) and os.path.isfile(os.path.join(self._root, n, 'index.json')))

    def rows(self, box: str) -> dict:
        """ {nr(int): row dict}; a missing index is an empty list. A broken one (CLEANUP>CORE-11) is set aside as
        index.json.bad-<time> with a WARNING, so the next write does not overwrite the old entries; if that fails
        the box is not written at all """
        name = _box_name(box)
        if not name:
            return {}
        if name in self._cache:
            return self._cache[name]
        rows = {}
        d = self._box_dir(name)
        try:
            data = json.loads(_read_text(os.path.join(d, 'index.json')))
            for key, row in (data.get('rows') or {}).items():
                key = str(key)
                if key.isascii() and key.isdigit() and isinstance(row, dict):     # not '²' (int() would raise)
                    rows[int(key)] = row
        except FileNotFoundError:
            rows = {}
        except (OSError, ValueError, AttributeError) as ex:
            rows = {}
            self._set_aside(name, os.path.join(d, 'index.json'), ex)
        self._cache[name] = rows
        return rows

    def _set_aside(self, name: str, path: str, ex: Exception):
        bad = f"{path}.bad-{time.strftime('%Y%m%d-%H%M%S', time.localtime(self._clock()))}"
        try:
            os.replace(path, bad)
        except OSError as ex2:
            self._locked.add(name)
            logger.warning(f"Box mail: index of {name} unreadable ({type(ex).__name__}) and not movable "
                           f"({type(ex2).__name__}): the box is not written until it is fixed")
            return
        logger.warning(f"Box mail: index of {name} unreadable ({type(ex).__name__}: {ex}), set aside as "
                       f"{os.path.basename(bad)}; the list starts empty, the stored mails stay in msg/")

    def _write_index(self, box: str):
        d = self._box_dir(box)
        if not d:
            return
        if _box_name(box) in self._locked:
            return
        rows = self.rows(box)
        if len(rows) > MAX_ROWS:
            for nr in sorted(rows, key=lambda n: (rows[n].get('seen', 0), n))[:len(rows) - MAX_ROWS]:
                if not rows[nr].get('stored'):
                    del rows[nr]
        if not self._ensure_dir(box):
            return
        data = {'version': INDEX_VERSION, 'rows': {str(k): v for k, v in sorted(rows.items())}}
        # bytes in UTF-8 (P7): in text mode Windows wrote the platform code page (cp1252), read back as UTF-8 that
        # failed at the first umlaut and the index was lost
        raw = json.dumps(data, ensure_ascii=False, indent=1).encode('utf-8')
        write_file_atomic(os.path.join(d, 'index.json'), lambda f: f.write(raw), mode=FILE_MODE)

    def _ensure_dir(self, box: str) -> str:
        """ the box folder, owner only (makedirs gives only the last folder the mode). A new one may push out the
        oldest box without stored mails; with MAX_BOXES folders that all keep mails no folder is made: '' (the list
        stays unstored, one throttled WARNING; SECURITY>GUI-21: stored mails are never deleted automatically). """
        d = self._box_dir(box)
        name = _box_name(box)
        if os.path.isdir(d):
            self._unstored.discard(name)
            return d
        if not self._make_room(keep=name):
            log_throttled(logger, logging.WARNING, ('boxmail_full', self._root),
                          f'Box mail: {MAX_BOXES} box folders with stored mails, list of {box} not stored')
            self._unstored.add(name)
            return ''
        os.makedirs(self._root, mode=DIR_MODE, exist_ok=True)
        os.makedirs(d, mode=DIR_MODE, exist_ok=True)
        self._unstored.discard(name)
        return d

    def is_unstored(self, box: str) -> bool:
        """ L30: the list of this box was not stored (no room); the view says it instead of only the log """
        return _box_name(box) in self._unstored

    def _has_mails(self, box: str) -> bool:
        try:
            if os.listdir(os.path.join(self._root, box, 'msg')):
                return True
        except OSError:
            pass
        return any(r.get('stored') for r in self.rows(box).values())

    def _make_room(self, keep: str) -> bool:
        """ room for one more box folder: the oldest index without stored mails goes; False if there is none """
        others = [b for b in self.boxes() if b != keep]
        surplus = len(others) - MAX_BOXES + 1
        if surplus <= 0:
            return True
        free = [b for b in others if not self._has_mails(b)]
        if len(free) < surplus:
            return False

        def age(b):
            try:
                return os.path.getmtime(os.path.join(self._root, b, 'index.json'))
            except OSError:
                return 0.0
        for b in sorted(free, key=age)[:surplus]:
            shutil.rmtree(os.path.join(self._root, b), ignore_errors=True)
            self._cache.pop(b, None)
        return True

    def merge_rows(self, box: str, list_rows) -> int:
        """ the rows of one recognised list; returns how many were new """
        if not self._box_dir(box):
            return 0
        rows = self.rows(box)
        now = int(self._clock())
        new = 0
        for r in list_rows:
            old = rows.get(r.nr)
            if old is None:
                new += 1
                old = {'stored': False, 'complete': False}
            old.update({'flag': r.flag, 'size': r.size, 'to': r.to, 'at': r.at, 'frm': r.frm,
                        'date': r.date, 'title': r.title, 'seen': now})
            if getattr(r, 'raw', ''):
                old['raw'] = r.raw          # tolerant parser: the line as the box sent it
            else:
                old.pop('raw', None)
            rows[r.nr] = old
        self._write_index(box)
        return new

    # ------------------------------------------------------------------ mails
    def save_msg(self, box: str, nr: int, text: str, complete: bool) -> bool:
        path = self._msg_path(box, nr)
        if not path:
            return False
        data = str(text).replace('\r\n', '\n').replace('\r', '\n').encode('utf-8')[:MAX_MSG_BYTES]
        if not self._ensure_dir(box):
            return False
        os.makedirs(os.path.dirname(path), mode=DIR_MODE, exist_ok=True)
        write_file_atomic(path, lambda f: f.write(data), mode=FILE_MODE)
        rows = self.rows(box)
        row = rows.setdefault(nr, {'flag': '', 'size': 0, 'to': '', 'at': '', 'frm': '', 'date': '', 'title': '',
                                   'seen': int(self._clock())})
        row.update({'stored': True, 'complete': bool(complete), 'stored_at': int(self._clock())})
        stored = sorted((n for n in rows if rows[n].get('stored')), key=lambda n: (rows[n].get('stored_at', 0), n))
        for old in stored[:max(0, len(stored) - MAX_MSGS)]:
            self._drop_file(box, old)
        self._write_index(box)
        return True

    def read_msg(self, box: str, nr: int) -> str:
        path = self._msg_path(box, nr)
        try:
            with open(path, 'r', encoding='utf-8', errors='replace') as f:
                return f.read()
        except (OSError, TypeError):
            return ''

    def _drop_file(self, box: str, nr: int):
        path = self._msg_path(box, nr)
        try:
            os.remove(path)
        except OSError:
            pass                # already gone: the index below is what counts
        row = self.rows(box).get(nr)
        if row is not None:
            row['stored'] = False
            row['complete'] = False

    def delete_msg(self, box: str, nr: int):
        """ the local copy only; the list entry stays """
        if not self._msg_path(box, nr):
            return
        self._drop_file(box, nr)
        self._write_index(box)
