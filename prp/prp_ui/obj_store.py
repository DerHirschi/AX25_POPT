"""
PRIO 76, spec appendix C.10: piece store of PRP objects over UI. Tk-free, thread-safe (one lock).

Per object (key: full HASH) in data/prp_ui_obj/: <hash>.json (values of the ANN, BLIST, block lists) and a
sparse <hash>.dat with the blocks at their offsets. Blocks are either
  checked  - matched a BLIST whose BLHASH came from a trusted ANN (signed by the pair, or a broadcast of the
             allow list): they count as present;
  kept     - matched a BLIST that is not trusted yet (passive collection of others' transfers): they never count;
             promote() checks them once a trusted ANN with the same HASH and BLHASH arrives.
Budget (ui_obj_store_max) over the bytes of all blocks; to make room the oldest incomplete objects go first.
Write errors raise (the receiver drops the object, B-0318); a broken meta file is skipped with a log line.
"""
import json
import logging
import os
import threading
import time

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from prp.prp_ui.obj_frame import BLOCK_PIECES, BL_ENTRY, block_hash, n_pieces, n_blocks, sha256

DIR_NAME = 'prp_ui_obj'
HANDED_FILE = 'handed.json'
HANDED_MAX = 256                # hashes of handed-over objects remembered (a repeat gets HAVE=2, T7)


class StoreEntry:
    __slots__ = ('hash', 'size', 'psize', 'blhash', 'blist', 'blist_trusted', 'checked', 'kept', 'name',
                 'sender', 'mtime', 'kind', 'comp', 'orig', 'trust', 'last', 'done', 'dropped')

    def __init__(self, hash_, size, psize, blhash):
        self.hash, self.size, self.psize, self.blhash = bytes(hash_), int(size), int(psize), bytes(blhash)
        self.blist = None
        self.blist_trusted = False
        self.checked, self.kept = set(), set()
        self.name, self.sender, self.mtime, self.kind, self.comp, self.orig = '', '', 0, 1, 0, 0
        self.trust = ''                 # 'signed' / 'bc' once a trusted ANN was seen, else ''
        self.last = 0.0
        self.done = False               # complete and checked against HASH
        self.dropped = False            # removed from the store (room, drop): never written again

    @property
    def n(self):
        return n_pieces(self.size, self.psize)

    @property
    def nb(self):
        return n_blocks(self.n)

    @property
    def hex(self):
        return self.hash.hex()

    def block_len(self, b) -> int:
        step = BLOCK_PIECES * self.psize
        return max(0, min(step, self.size - b * step))

    def stored_bytes(self) -> int:
        return sum(self.block_len(b) for b in self.checked | self.kept)

    @property
    def complete(self) -> bool:
        return self.blist_trusted and len(self.checked) == self.nb

    def to_json(self) -> dict:
        return {'hash': self.hex, 'size': self.size, 'psize': self.psize, 'blhash': self.blhash.hex(),
                'blist': None if self.blist is None else self.blist.hex(), 'blist_trusted': self.blist_trusted,
                'checked': sorted(self.checked), 'kept': sorted(self.kept), 'name': self.name,
                'sender': self.sender, 'mtime': self.mtime, 'kind': self.kind, 'comp': self.comp,
                'orig': self.orig, 'trust': self.trust, 'last': self.last, 'done': self.done}

    @classmethod
    def from_json(cls, d: dict):
        e = cls(bytes.fromhex(d['hash']), int(d['size']), int(d['psize']), bytes.fromhex(d['blhash']))
        e.blist = None if d.get('blist') is None else bytes.fromhex(d['blist'])
        e.blist_trusted = d.get('blist_trusted') is True
        nb = e.nb
        e.checked = {int(b) for b in d.get('checked', []) if 0 <= int(b) < nb}
        e.kept = {int(b) for b in d.get('kept', []) if 0 <= int(b) < nb} - e.checked
        e.name, e.sender = str(d.get('name', '')), str(d.get('sender', ''))
        e.mtime, e.kind = int(d.get('mtime', 0)), int(d.get('kind', 1))
        e.comp, e.orig = int(d.get('comp', 0)), int(d.get('orig', 0))
        e.trust, e.last, e.done = str(d.get('trust', '')), float(d.get('last', 0.0)), d.get('done') is True
        if e.blist is not None and (len(e.blist) != nb * BL_ENTRY or sha256(e.blist) != e.blhash):
            e.blist, e.blist_trusted, e.checked, e.kept = None, False, set(), set()
        if not e.blist_trusted:
            e.kept |= e.checked
            e.checked = set()
        return e


class ObjStore:
    def __init__(self, folder: str, budget=lambda: 50 * 1024 * 1024, clock=time.time):
        self._dir = folder
        self._budget = budget
        self._clock = clock
        self._lock = threading.RLock()
        self._entries = None            # hash -> StoreEntry, loaded on first use
        self._handed = None             # hex hashes of objects handed over, oldest first

    # ------------------------------------------------------------------ files
    def _path(self, e, ext):
        return os.path.join(self._dir, e.hex + ext)

    def _load(self):
        if self._entries is not None:
            return
        self._entries = {}
        if not os.path.isdir(self._dir):
            return
        for name in sorted(os.listdir(self._dir)):
            if not name.endswith('.json'):
                continue
            try:
                with open(os.path.join(self._dir, name), 'r', encoding='utf-8') as f:
                    e = StoreEntry.from_json(json.load(f))
                self._entries[e.hash] = e
            except (OSError, ValueError, KeyError, TypeError) as ex:
                log_throttled(logger, logging.WARNING, ('prp_ui_obj_meta', name),
                              f"PRP-UI objects: {name} not readable ({type(ex).__name__}), skipped")

    def _save(self, e):
        os.makedirs(self._dir, mode=0o700, exist_ok=True)
        path = self._path(e, '.json')
        tmp = path + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(e.to_json(), f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)

    def _remove_files(self, e):
        for ext in ('.json', '.dat', '.json.tmp'):
            try:
                os.remove(self._path(e, ext))
            except FileNotFoundError:
                pass                    # never written: nothing to remove
            except OSError as ex:
                log_throttled(logger, logging.WARNING, ('prp_ui_obj_rm', type(ex).__name__),
                              f"PRP-UI objects: {e.hex[:16]}{ext} not removed ({type(ex).__name__})")

    # ------------------------------------------------------------------ handed over
    def _load_handed(self):
        if self._handed is not None:
            return
        self._handed = []
        path = os.path.join(self._dir, HANDED_FILE)
        if not os.path.exists(path):
            return
        try:
            with open(path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            self._handed = [str(h) for h in data if isinstance(h, str)][-HANDED_MAX:]
        except (OSError, ValueError, TypeError) as ex:
            log_throttled(logger, logging.WARNING, ('prp_ui_obj_handed', type(ex).__name__),
                          f"PRP-UI objects: {HANDED_FILE} not readable ({type(ex).__name__}), started empty")

    def was_handed(self, hash_) -> bool:
        with self._lock:
            self._load_handed()
            return bytes(hash_).hex() in self._handed

    def handed(self, e):
        """ the object was handed over: forget its blocks, remember its HASH (a repeat is answered HAVE=2) """
        with self._lock:
            self._load_handed()
            if e.hex not in self._handed:
                self._handed = (self._handed + [e.hex])[-HANDED_MAX:]
            os.makedirs(self._dir, mode=0o700, exist_ok=True)
            path = os.path.join(self._dir, HANDED_FILE)
            tmp = path + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump(self._handed, f)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
            self._drop(e)

    # ------------------------------------------------------------------ entries
    def get(self, hash_):
        with self._lock:
            self._load()
            return self._entries.get(bytes(hash_))

    def used(self) -> int:
        with self._lock:
            self._load()
            return sum(e.stored_bytes() for e in self._entries.values())

    def _alive(self, e) -> bool:
        """ SECURITY>PRP-48 (1): only an entry the store still holds is written. _make_room may drop an entry
        a receiver still has open; written on, its .dat/.json grew outside the budget and _load took it back
        after a restart """
        return self._entries is not None and self._entries.get(e.hash) is e

    def _make_room(self, need, keep) -> bool:
        budget = int(self._budget())
        used = sum(e.stored_bytes() for e in self._entries.values())
        if used + need <= budget:
            return True
        for e in sorted((e for e in self._entries.values() if e is not keep and not e.done),
                        key=lambda x: x.last):
            used -= e.stored_bytes()
            self._drop(e)
            if used + need <= budget:
                return True
        return False

    def open(self, ann, sender, trust='') -> StoreEntry:
        """ the entry for this HASH (made or reset to the values of this ANN), or None when it cannot have room
        for the object. trust 'signed'/'bc': the ANN is trusted, its BLHASH counts. """
        with self._lock:
            self._load()
            e = self._entries.get(ann.hash)
            if e is not None and (e.size != ann.size or e.psize != ann.psize or e.blhash != ann.blhash):
                if e.blist_trusted and not trust:
                    return e            # an untrusted ANN never replaces a trusted layout
                self._drop(e)
                e = None
            need = ann.size - (e.stored_bytes() if e is not None else 0)
            if not self._make_room(need, e):
                return None
            if e is None:
                e = StoreEntry(ann.hash, ann.size, ann.psize, ann.blhash)
                self._entries[e.hash] = e
            e.name, e.sender, e.mtime, e.kind, e.comp, e.orig = ann.name, sender, ann.mtime, ann.kind, \
                ann.comp, ann.orig
            e.last = self._clock()
            if trust and not e.trust:
                e.trust = trust
            if ann.blist is not None and e.blist is None:
                e.blist = ann.blist     # inline: already checked against BLHASH by the decoder
            if trust and e.blist is not None and not e.blist_trusted:
                e.blist_trusted = True
                self._promote(e)
            self._save(e)
            return e

    def set_blist(self, e, blist: bytes, trusted: bool) -> bool:
        """ BLIST from list pieces; False when it does not match BLHASH (the caller drops the pieces) """
        with self._lock:
            if not self._alive(e):
                raise OSError('entry dropped from the store')
            if len(blist) != e.nb * BL_ENTRY or sha256(blist) != e.blhash:
                return False
            e.blist = bytes(blist)
            if trusted and not e.blist_trusted:
                e.blist_trusted = True
                self._promote(e)
            self._save(e)
            return True

    def _promote(self, e):
        """ kept blocks -> checked when they match the now trusted BLIST (T6, T8b) """
        for b in sorted(e.kept):
            try:
                ok = block_hash(self._read(e, b)) == e.blist[b * BL_ENTRY:(b + 1) * BL_ENTRY]
            except OSError as ex:
                log_throttled(logger, logging.WARNING, ('prp_ui_obj_read', type(ex).__name__),
                              f"PRP-UI objects: block not readable ({type(ex).__name__}), requested again")
                ok = False
            e.kept.discard(b)
            if ok:
                e.checked.add(b)

    def write_block(self, e, b: int, data: bytes, checked: bool):
        """ store a block that matched the BLIST (checked: the BLIST is trusted). OSError/MemoryError raise. """
        with self._lock:
            if not self._alive(e):
                raise OSError('entry dropped from the store')
            if len(data) != e.block_len(b):
                raise ValueError('block length')
            if b in e.checked:
                return
            if b not in e.kept and not self._make_room(len(data), e):
                raise OSError('piece store full')
            os.makedirs(self._dir, mode=0o700, exist_ok=True)
            path = self._path(e, '.dat')
            with open(path, 'r+b' if os.path.exists(path) else 'w+b') as f:
                f.seek(b * BLOCK_PIECES * e.psize)
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            if checked:
                e.checked.add(b)
                e.kept.discard(b)
            else:
                e.kept.add(b)
            e.last = self._clock()
            self._save(e)

    def _read(self, e, b) -> bytes:
        with open(self._path(e, '.dat'), 'rb') as f:
            f.seek(b * BLOCK_PIECES * e.psize)
            data = f.read(e.block_len(b))
        if len(data) != e.block_len(b):
            raise OSError('block short')
        return data

    def read_object(self, e) -> bytes:
        with self._lock:
            return b''.join(self._read(e, b) for b in range(e.nb))

    def mark_done(self, e):
        with self._lock:
            if not self._alive(e):
                return                  # dropped meanwhile: nothing written back
            e.done = True
            self._save(e)

    def drop(self, e):
        with self._lock:
            self._drop(e)

    def _drop(self, e):
        e.dropped = True
        if self._entries is not None and self._entries.get(e.hash) is e:
            self._entries.pop(e.hash, None)
        self._remove_files(e)

    def snapshot(self) -> list:
        """ plain values for the display (GUI thread) """
        with self._lock:
            self._load()
            return [{'hash': e.hex, 'name': e.name, 'sender': e.sender, 'size': e.size, 'blocks': len(e.checked),
                     'blocks_total': e.nb, 'kept': len(e.kept), 'verified': e.trust == 'signed',
                     'state': 'done' if e.done else ('complete' if e.complete else 'open')}
                    for e in sorted(self._entries.values(), key=lambda x: x.last)]
