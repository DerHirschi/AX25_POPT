"""
Converse: nickname and personal text over a restart (R73 user bug: /nick and /pers lived in memory only, /pers
said "saved" though nothing reached the disk; what the host network told of its users was lost as well. TNN keeps
both).

Two kinds of entries, one small JSON file (data/converse_pers.json):
- local: per login name, what the user set here (/nick, /nonick, /pers, /pers @). Read back at the next login.
- net:   per name@host, what a host link told (user/udat/uadd), with the time of the last change. A user without a
         local entry who logs in here later gets the newest personal text of the same name (as TNN).
Bounded: texts cut as the commands do (PERS_MAX, hostproto.TEXT_LEN, NAME_MAX), control characters removed, at most
LOCAL_MAX and NET_MAX entries (the oldest of each go), the file at most FILE_MAX bytes. The engine changes the
entries under its own lock (this store has its own lock below it and never calls the engine). Writing: never in the
caller's thread - tick() starts one short writer thread at most every SAVE_S seconds when something changed, flush()
at the stop writes what is left (joined at most JOIN_S). A missing, damaged or too big file: start empty, one log
line. Without a path (tests, no facade) the store keeps the entries in memory only.
Tk-free, standard library only (Python >= 3.8).
"""
import json
import logging
import os
import threading
import time

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

FILE_NAME = 'converse_pers.json'
FILE_MAX = 1024 * 1024         # a full local book in UTF-8 always fits (500 x 256 x 4 bytes + keys, SECURITY>CORE-117)
LOCAL_MAX = 500                 # entries per book: a host link flooding names never pushes a local one out
NET_MAX = 1000
SAVE_S = 60                     # at most this often (and once at the stop)
JOIN_S = 5.0
KEY_MAX = 80                    # name@host (hostproto.NAME_LEN each, with room)
VERSION = 1


_FORMAT = frozenset(chr(c) for c in list(range(0x200B, 0x2010)) + list(range(0x202A, 0x202F)) +
                    list(range(0x2066, 0x206A)))      # zero width and bidi controls (SECURITY>CORE-116 KANN 2)


def clean(text, limit: int) -> str:
    """ one line of printable text: C0/C1 control characters, DEL and the zero width / bidi controls removed,
        cut to limit """
    text = ''.join(c for c in str(text or '') if c >= ' ' and not '\x7f' <= c <= '\x9f' and c not in _FORMAT)
    return text.strip()[:max(0, int(limit))]


def looks_like_call(name: str) -> bool:
    """ a valid AX.25 call without SSID, by the call check of the login and the UserDB (fnc.ax25_fnc.
        validate_ax25Call: CB calls without a digit and numbers like '12' too): only such names are learned from the
        net (SECURITY>CORE-116 KANN 1, an invented name of a flood never fills the book) """
    from fnc.ax25_fnc import validate_ax25Call
    name = str(name or '').upper()
    return '-' not in name and validate_ax25Call(name)


def _key(name: str, host: str = '') -> str:
    name = clean(name, KEY_MAX).lower()
    host = clean(host, KEY_MAX).lower()
    return f'{name}@{host}'[:KEY_MAX] if host else name


def _dump(local: dict, net: dict) -> bytes:
    # ensure_ascii=False: UTF-8 takes at most 4 bytes a character, \uXXXX escapes 6 or 12 (SECURITY>CORE-117)
    return json.dumps({'v': VERSION, 'local': local, 'net': net}, sort_keys=True, ensure_ascii=False).encode('utf-8')


class PersStore:
    def __init__(self, path: str = '', clock=time.time, local_max: int = LOCAL_MAX, net_max: int = NET_MAX):
        self.path = str(path or '')
        self._clock = clock
        self._max = {'local': int(local_max), 'net': int(net_max)}
        self._lock = threading.Lock()
        self._local = {}            # name -> {'nick', 'pers', 't'}
        self._net = {}              # name@host -> {'name', 'nick', 'pers', 't'}
        self._dirty = False
        self._saved_at = 0.0
        self._writer = None
        if self.path:
            self._load()

    # ------------------------------------------------------------------ read
    def local(self, name: str) -> tuple:
        """ (nick, pers) the user set here; ('', '') without """
        with self._lock:
            ent = self._local.get(_key(name))
        return (ent['nick'], ent['pers']) if ent else ('', '')

    def has_local(self, name: str) -> bool:
        with self._lock:
            return _key(name) in self._local

    def net_pers(self, name: str) -> str:
        """ the newest personal text the host network told of this name (any host); '' without """
        name = _key(name)
        with self._lock:
            found = [e for e in self._net.values() if e['name'] == name and e['pers']]
        return max(found, key=lambda e: e['t'])['pers'] if found else ''

    def net(self, name: str, host: str) -> tuple:
        with self._lock:
            ent = self._net.get(_key(name, host))
        return (ent['nick'], ent['pers']) if ent else ('', '')

    def __len__(self):
        with self._lock:
            return len(self._local) + len(self._net)

    def rows(self, kind: str, offset: int = 0, limit: int = 200, match: str = '') -> tuple:
        """ (rows, total) of one book, newest first: local {name, nick, pers, t}, net {name, host, nick, pers, t};
            match: part of the key (name or name@host), case ignored """
        match = clean(match, KEY_MAX).lower()
        with self._lock:
            book = self._local if kind == 'local' else self._net
            items = sorted(((k, e) for k, e in book.items() if match in k), key=lambda ke: (-ke[1]['t'], ke[0]))
        out = []
        for key, ent in items[max(0, int(offset)):max(0, int(offset)) + max(0, int(limit))]:
            row = {'name': key.partition('@')[0], 'nick': ent['nick'], 'pers': ent['pers'], 't': ent['t'],
                   'source': 'local' if kind == 'local' else 'net'}
            if kind != 'local':
                row['host'] = key.partition('@')[2]
            out.append(row)
        return out, len(items)

    def clear_net(self) -> int:
        """ every entry learned from the net removed; their number """
        with self._lock:
            count = len(self._net)
            if count:
                self._net.clear()
                self._dirty = True
            return count

    def delete(self, name: str, host: str = '') -> bool:
        """ one entry removed (host '' = the local one); False: there is none """
        key = _key(name, host)
        with self._lock:
            book = self._net if host else self._local
            if book.pop(key, None) is None:
                return False
            self._dirty = True
            return True

    # ------------------------------------------------------------------ change
    def set_local(self, name: str, nick=None, pers=None, nick_max: int = 9, pers_max: int = 256):
        """ None: keep that field. An entry with neither nick nor text is removed """
        key = _key(name)
        if not key:
            return
        with self._lock:
            ent = dict(self._local.get(key) or {'nick': '', 'pers': ''})
            if nick is not None:
                ent['nick'] = clean(nick, nick_max)
            if pers is not None:
                ent['pers'] = clean(pers, pers_max)
            self._put(self._local, key, ent)

    def learn(self, name: str, host: str, nick=None, pers=None, nick_max: int = 9, pers_max: int = 255):
        """ what a host link told of name@host (None: not told) """
        key = _key(name, host)
        if '@' not in key or key.startswith('@') or not looks_like_call(name):
            return
        with self._lock:
            ent = dict(self._net.get(key) or {'name': _key(name), 'nick': '', 'pers': ''})
            if nick is not None:
                ent['nick'] = clean(nick, nick_max)
            if pers is not None:
                ent['pers'] = clean(pers, pers_max)
            self._put(self._net, key, ent)

    def _put(self, book: dict, key: str, ent: dict):
        """ under the lock """
        old = book.get(key)
        if not ent['nick'] and not ent['pers']:
            if old is not None:
                del book[key]
                self._dirty = True
            return
        if old is not None and old['nick'] == ent['nick'] and old['pers'] == ent['pers']:
            return
        ent['t'] = float(self._clock())
        book[key] = ent
        self._dirty = True
        self._trim()

    def _trim(self):
        """ under the lock: at most LOCAL_MAX / NET_MAX entries, the oldest of that book go """
        for book, limit in ((self._local, self._max['local']), (self._net, self._max['net'])):
            over = len(book) - limit
            if over > 0:
                for _t, k in sorted((e['t'], k) for k, e in book.items())[:over]:
                    del book[k]

    # ------------------------------------------------------------------ file
    def tick(self, now: float = None):
        """ core clock: a writer thread when something changed and SAVE_S passed (never writes here) """
        if not self.path or not self._dirty:
            return
        now = self._clock() if now is None else now
        if now - self._saved_at < SAVE_S or (self._writer is not None and self._writer.is_alive()):
            return
        self._saved_at = now
        data = self._take()
        self._writer = threading.Thread(target=self._write, args=(data,), name='converse-pers', daemon=True)
        self._writer.start()

    def flush(self):
        """ the stop: what is left goes to the disk (the running writer first) """
        writer = self._writer
        if writer is not None:
            writer.join(JOIN_S)
        if self.path and self._dirty:
            self._write(self._take())

    def _take(self) -> bytes:
        """ the file's content. Over FILE_MAX the oldest net entries stay out of it (the local book is always
            written whole: a link flooding the net book never stops local changes from being stored, SECURITY>CORE-116
            SOLL 1); in memory they stay until the book's own limit """
        with self._lock:
            self._dirty = False
            local, net = dict(self._local), dict(self._net)
        data = _dump(local, net)
        if len(data) > FILE_MAX and net:
            keys = [k for _t, k in sorted((e['t'], k) for k, e in net.items())]
            lo, hi = 0, len(keys)               # the fewest oldest net entries to leave out
            while lo < hi:
                mid = (lo + hi) // 2
                if len(_dump(local, {k: net[k] for k in keys[mid:]})) > FILE_MAX:
                    lo = mid + 1
                else:
                    hi = mid
            data = _dump(local, {k: net[k] for k in keys[lo:]})
            log_throttled(logger, logging.WARNING, ('converse-pers', 'cut'),
                          f'Converse: personal texts over {FILE_MAX} bytes, the {lo} oldest net entries not written')
        return data

    def _write(self, data: bytes) -> bool:
        from cfg.cfg_fnc import write_file_atomic
        if len(data) > FILE_MAX:
            log_throttled(logger, logging.WARNING, ('converse-pers', 'size'),
                          f'Converse: personal texts {len(data)} bytes, over {FILE_MAX}: not written')
            return False
        try:
            os.makedirs(os.path.dirname(self.path) or '.', exist_ok=True)
            write_file_atomic(self.path, lambda fh: fh.write(data))
        except OSError as ex:
            with self._lock:
                self._dirty = True          # again at the next tick
            log_throttled(logger, logging.WARNING, ('converse-pers', 'write'),
                          f'Converse: personal texts not written to {self.path}: {ex!r}')
            return False
        return True

    def _load(self):
        try:
            if os.path.getsize(self.path) > FILE_MAX:
                logger.warning(f'Converse: {self.path} larger than {FILE_MAX} bytes, personal texts start empty')
                return
            with open(self.path, 'r', encoding='utf-8') as fh:
                data = json.load(fh)
        except FileNotFoundError:
            return
        except (OSError, ValueError) as ex:
            logger.warning(f'Converse: {self.path} not readable, personal texts start empty: {ex!r}')
            return
        if not isinstance(data, dict) or data.get('v') != VERSION:
            logger.warning(f'Converse: {self.path} not in the known form, personal texts start empty')
            return
        for book, src, net in ((self._local, data.get('local'), False), (self._net, data.get('net'), True)):
            if not isinstance(src, dict):
                continue
            for key, ent in list(src.items())[:max(self._max.values())]:
                if not isinstance(ent, dict):
                    continue
                key = clean(key, KEY_MAX).lower()
                row = {'nick': clean(ent.get('nick'), 15), 'pers': clean(ent.get('pers'), 256)}
                try:
                    row['t'] = float(ent.get('t') or 0)
                except (TypeError, ValueError):
                    row['t'] = 0.0
                if net:
                    if '@' not in key:
                        continue
                    row['name'] = key.partition('@')[0]
                if key and (row['nick'] or row['pers']):
                    book[key] = row
        self._trim()
