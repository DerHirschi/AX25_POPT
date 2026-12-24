"""
Piece store of the PACSAT receiver (doc/protokolle/PACSAT_BROADCAST.md 3.3).

One sparse part file and one JSON state per key under <root>/part/ - for keys with a valid header only. Before the
header (provisional keys) the pieces stay in memory (Entry.mem, bounded by the receiver's rx_unknown_budget): no
file at a far offset, which a file system without sparse files would fill with zeros (Security-260 M1). The part
file is written only where pieces arrived; it is never filled up to the file size ([PB-22]). The interval list says which bytes are present; it is
kept merged and sorted and limited (MAX_INTERVALS). The JSON is written atomically (temp file + rename) and only
when flush() finds it changed, not per frame: after a crash some pieces are collected again, nothing wrong is kept.
"""
import json
import os
import re

from cfg.logger_config import logger

MAX_INTERVALS = 4096
MAX_KEYS_LOADED = 2000          # JSON states read at start (a full folder is cut, the rest is cleaned up)
_KEY_CHARS = re.compile(r'[^A-Z0-9-]')


class Intervals:
    """ sorted, merged half-open byte ranges [start, end) """

    def __init__(self, pairs=()):
        self.pairs = []
        for start, end in pairs:
            self.add(int(start), int(end))

    def __len__(self):
        return len(self.pairs)

    def add(self, start: int, end: int):
        if end <= start:
            return
        out = []
        placed = False
        for a, b in self.pairs:
            if b < start:
                out.append([a, b])
            elif end < a:
                if not placed:
                    out.append([start, end])
                    placed = True
                out.append([a, b])
            else:
                start, end = min(a, start), max(b, end)
        if not placed:
            out.append([start, end])
        out.sort()
        self.pairs = out

    def remove(self, start: int, end: int):
        if end <= start:
            return
        out = []
        for a, b in self.pairs:
            if b <= start or a >= end:
                out.append([a, b])
                continue
            if a < start:
                out.append([a, start])
            if b > end:
                out.append([end, b])
        self.pairs = out

    def missing(self, start: int, end: int) -> list:
        """ gaps inside [start, end) """
        gaps = []
        pos = start
        for a, b in self.pairs:
            if b <= pos:
                continue
            if a >= end:
                break
            if a > pos:
                gaps.append((pos, min(a, end)))
            pos = max(pos, b)
            if pos >= end:
                break
        if pos < end:
            gaps.append((pos, end))
        return gaps

    def covers(self, start: int, end: int) -> bool:
        return not self.missing(start, end)

    def present(self) -> int:
        return sum(b - a for a, b in self.pairs)

    def prefix_end(self) -> int:
        """ end of the range that starts at 0 (0 if byte 0 is missing) """
        if self.pairs and self.pairs[0][0] == 0:
            return self.pairs[0][1]
        return 0

    def end(self) -> int:
        return self.pairs[-1][1] if self.pairs else 0


def key_name(port_id, source: str, file_id: int) -> str:
    """ file name safe key of (port, source call with SSID, file_id) """
    src = _KEY_CHARS.sub('', str(source or '').upper())[:12] or 'NOCALL'
    try:
        port = int(port_id)
    except (TypeError, ValueError):
        port = 0
    return f'p{port}_{src}_{int(file_id) & 0xFFFFFFFF:08x}'


class Entry:
    """ one key: meta (JSON) and its interval list """

    def __init__(self, key: str, meta: dict, in_memory: bool = False):
        self.key = key
        self.meta = meta
        self.intervals = Intervals(meta.pop('intervals', ()))
        self.dirty = True
        self.mem = {} if in_memory else None        # start offset -> bytes (no overlaps) while in memory

    def to_json(self) -> dict:
        return dict(self.meta, intervals=self.intervals.pairs)


class PartStore:
    def __init__(self, root: str):
        self.root = root
        self.part_dir = os.path.join(root, 'part')
        self.entries = {}

    # ------------------------------------------------------------------ files
    def _part_path(self, key: str) -> str:
        return os.path.join(self.part_dir, key + '.part')

    def _meta_path(self, key: str) -> str:
        return os.path.join(self.part_dir, key + '.json')

    def load(self):
        """ the states of an earlier run (a broken JSON is removed with its part file) """
        if not os.path.isdir(self.part_dir):
            return
        names = sorted(n for n in os.listdir(self.part_dir) if n.endswith('.json'))[:MAX_KEYS_LOADED]
        for name in names:
            key = name[:-5]
            try:
                with open(self._meta_path(key), 'r', encoding='utf-8') as fh:
                    meta = json.load(fh)
                if not isinstance(meta, dict):
                    raise ValueError('no object')
                if meta.get('state') == 'provisional':
                    raise ValueError('provisional state of an older version')
                self.entries[key] = Entry(key, meta)
                self.entries[key].dirty = False
            except (OSError, ValueError) as ex:
                logger.warning(f'PACSAT: state {name} unreadable, removed: {ex!r}')
                self._remove_files(key)

    def _remove_files(self, key: str):
        for path in (self._part_path(key), self._meta_path(key)):
            try:
                os.remove(path)
            except FileNotFoundError:
                pass        # never written
            except OSError as ex:
                logger.warning(f'PACSAT: cannot remove {path}: {ex!r}')

    # ------------------------------------------------------------------ entries
    def get(self, key: str):
        return self.entries.get(key)

    def create(self, key: str, meta: dict, in_memory: bool = False) -> Entry:
        entry = Entry(key, dict(meta), in_memory)
        self.entries[key] = entry
        return entry

    def drop(self, key: str):
        self.entries.pop(key, None)
        self._remove_files(key)

    def drop_part(self, key: str):
        """ the part file only (complete keys keep their small state) """
        try:
            os.remove(self._part_path(key))
        except FileNotFoundError:
            pass            # never written
        except OSError as ex:
            logger.warning(f'PACSAT: cannot remove part of {key}: {ex!r}')

    # ------------------------------------------------------------------ bytes
    def put(self, entry: Entry, offset: int, data: bytes, max_intervals: int = MAX_INTERVALS) -> tuple:
        """
        (bytes added, conflict): only missing ranges are written; where bytes are present already the piece is
        compared, a difference is a conflict and nothing of that range is changed ([PB-18]).
        """
        data = bytes(data)
        end = offset + len(data)
        if not data:
            return 0, False
        gaps = entry.intervals.missing(offset, end)
        conflict = False
        present = []
        pos = offset
        for a, b in gaps:
            if a > pos:
                present.append((pos, a))
            pos = b
        if pos < end:
            present.append((pos, end))
        if present:
            for a, b in present:
                if self.read(entry, a, b) != data[a - offset:b - offset]:
                    conflict = True
                    break
        if not gaps or conflict:
            return 0, conflict          # [PB-18]: a contradicting piece is dropped whole, its holes stay holes
        if len(entry.intervals) + len(gaps) > max_intervals:
            raise OverflowError('too many holes')
        if entry.mem is not None:
            for a, b in gaps:
                entry.mem[a] = data[a - offset:b - offset]
        else:
            self._write(entry, [(a, data[a - offset:b - offset]) for a, b in gaps])
        added = 0
        for a, b in gaps:
            entry.intervals.add(a, b)
            added += b - a
        entry.dirty = True
        return added, conflict

    def _write(self, entry: Entry, chunks):
        os.makedirs(self.part_dir, exist_ok=True)
        path = self._part_path(entry.key)
        with open(path, 'r+b' if os.path.exists(path) else 'w+b') as fh:
            for start, chunk in sorted(chunks):
                fh.seek(start)
                fh.write(chunk)

    def materialize(self, entry: Entry):
        """ the header is valid and accepted: the pieces held in memory go into the part file (OSError passes) """
        if entry.mem is None:
            return
        chunks = list(entry.mem.items())
        entry.mem = None
        if chunks:
            self._write(entry, chunks)
        entry.dirty = True

    def memory_bytes(self) -> int:
        return sum(len(chunk) for e in self.entries.values() if e.mem is not None for chunk in e.mem.values())

    def read(self, entry: Entry, start: int, end: int) -> bytes:
        if end <= start:
            return b''
        if entry.mem is not None:
            buf = bytearray(end - start)
            for a, chunk in entry.mem.items():
                lo, hi = max(a, start), min(a + len(chunk), end)
                if lo < hi:
                    buf[lo - start:hi - start] = chunk[lo - a:hi - a]
            return bytes(buf[:max(0, min(end, entry.intervals.end()) - start)])
        try:
            with open(self._part_path(entry.key), 'rb') as fh:
                fh.seek(start)
                return fh.read(end - start)
        except OSError:
            return b''

    def forget(self, entry: Entry, start: int, end: int):
        """ bytes are no longer present (bad header or body: collected again) """
        entry.intervals.remove(start, end)
        if entry.mem is not None:
            kept = {}
            for a, chunk in entry.mem.items():
                b = a + len(chunk)
                if a < start:
                    kept[a] = chunk[:min(b, start) - a]
                if b > end:
                    lo = max(a, end)
                    kept[lo] = chunk[lo - a:]
            entry.mem = {a: c for a, c in kept.items() if c}
        entry.dirty = True

    # ------------------------------------------------------------------ state
    def flush(self, entry: Entry = None):
        """ write changed states (one entry or all) atomically """
        for item in ([entry] if entry is not None else list(self.entries.values())):
            if not item.dirty or self.entries.get(item.key) is not item or item.mem is not None:
                continue                    # in memory: not kept over a restart (collected again)
            os.makedirs(self.part_dir, exist_ok=True)
            path = self._meta_path(item.key)
            tmp = path + '.tmp'
            try:
                with open(tmp, 'w', encoding='utf-8') as fh:
                    json.dump(item.to_json(), fh)
                os.replace(tmp, path)
                item.dirty = False
            except OSError as ex:
                logger.warning(f'PACSAT: state of {item.key} not written: {ex!r}')
