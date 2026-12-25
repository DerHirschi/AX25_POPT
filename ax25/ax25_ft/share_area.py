"""
File area (Freigabebereich, DEV-FileTransfer S5, PLAN_DATEI 3.3 B): read-only files a station offers to
connected stations (CLI 'FS', cli/cli_commands/cli_cmd_share.py). Tk-free, no IO outside the root.

Rules (DEV-Koordination KOORDINATION>FILETRANSFER-11):
- one fixed root below data/ (SHARE_ROOT); no configurable path, nothing outside it
- no path from foreign data: a name of the peer is never joined to a path. It is only compared with the
  names of a directory listing; a directory position is the tuple of such listed names
- no symlinks (neither files nor directories), no hard links (nlink > 1), no hidden names ('.x'), no partial files, no special files;
  every resolved path is checked once more with realpath against the root
- read only: nothing here writes, renames or deletes

    area = ShareArea()                      # SHARE_ROOT
    area.listdir(())                        -> [Entry]  (directories first, then files, sorted)
    area.cd((), 'maps')                     -> ('maps',) or None
    area.find_file(('maps',), 'jo40.png')   -> Entry (entry.path: absolute path) or None
    area.new_files(days=7)                  -> [(rel_dir, Entry)] newest first
    area.open_entry(('maps',), entry)       -> binary file object (no link followed, same inode as listed)
    ShareOpener(area, rel, entry)           -> .size / .open() for FileTransport(opener=...)

TOCTOU (review R19e FT-S6): a file or directory swapped for a symlink between listing and reading is never
followed: the path is opened step by step relative to the opened root (dir_fd, O_NOFOLLOW) and the opened
file must be the listed one (fstat: regular file, same st_dev/st_ino).
"""
import os
import stat
import time
import unicodedata

from cfg.constant import CFG_data_path

SHARE_ROOT = os.path.join(CFG_data_path, 'ft_share')
UPLOAD_ROOT = os.path.join(CFG_data_path, 'ft_share_upload')    # quarantine of share_upload (pure, R58)
MAX_DEPTH = 8                   # directory levels below the root
MAX_ENTRIES = 500               # entries read per directory
MAX_NAME = 120                  # longer names are not offered
MAX_WALK = 5000                 # entries looked at by new_files
HIDDEN_SUFFIXES = ('.part', '.popt-part', '.tmp', '.json~')


class Entry:
    __slots__ = ('name', 'is_dir', 'size', 'mtime', 'path', 'dev', 'ino')

    def __init__(self, name, is_dir, size, mtime, path, dev=0, ino=0):
        self.name, self.is_dir, self.size, self.mtime, self.path = name, is_dir, size, mtime, path
        self.dev, self.ino = dev, ino

    def __repr__(self):
        return f"Entry({self.name!r}, dir={self.is_dir}, {self.size})"


def visible_name(name: str) -> bool:
    """ a name the area shows (and therefore accepts) """
    if not name or len(name) > MAX_NAME or name.startswith('.') or name in ('.', '..'):
        return False
    if name.lower().endswith(HIDDEN_SUFFIXES):
        return False
    for ch in name:
        if ch in '/\\:' or unicodedata.category(ch)[0] == 'C':     # separators, control/format chars
            return False
    return True


def _fold(name: str) -> str:
    return unicodedata.normalize('NFC', name).casefold()


class ShareArea:
    def __init__(self, root: str = SHARE_ROOT):
        self._root_cfg = root

    # -- root
    def root(self) -> str:
        """ real path of the root, '' if missing (never created here: the sysop creates the folder) """
        try:
            st = os.lstat(self._root_cfg)
        except (OSError, ValueError):
            return ''
        if not stat.S_ISDIR(st.st_mode):
            return ''           # also a symlinked root: the area must be a real folder
        return os.path.realpath(os.path.abspath(self._root_cfg))

    def _inside(self, root: str, path: str) -> bool:
        try:
            real = os.path.realpath(path)
            return os.path.commonpath([root, real]) == root
        except (OSError, ValueError):
            return False

    # -- directories
    def _dir_path(self, rel) -> str:
        """ absolute path of a position (tuple of listed names), checked step by step; '' if invalid """
        root = self.root()
        if not root or len(rel) > MAX_DEPTH:
            return ''
        path = root
        for name in rel:
            entry = self._lookup(path, name, want_dir=True)
            if entry is None:
                return ''
            path = entry.path
        return path if self._inside(root, path) else ''

    def _scan(self, path: str):
        """ visible entries of a real directory (lstat: links are skipped) """
        out = []
        try:
            with os.scandir(path) as it:
                for n, de in enumerate(it):
                    if n >= MAX_ENTRIES * 4:
                        break
                    name = de.name
                    if not visible_name(name):
                        continue
                    try:
                        st = os.lstat(de.path)
                    except OSError:
                        continue
                    if stat.S_ISDIR(st.st_mode):
                        out.append(Entry(name, True, 0, st.st_mtime, de.path, st.st_dev, st.st_ino))
                    elif stat.S_ISREG(st.st_mode) and st.st_nlink <= 1:
                        out.append(Entry(name, False, st.st_size, st.st_mtime, de.path, st.st_dev, st.st_ino))
                    # symlinks, hard links (nlink > 1: may be a file outside, review R19f), sockets, devices,
                    # fifos: never offered
        except (OSError, ValueError):
            return []
        out.sort(key=lambda e: (not e.is_dir, _fold(e.name)))
        return out[:MAX_ENTRIES]

    def _lookup(self, path: str, name: str, want_dir: bool):
        """ the listed entry called name (exact first, else the only one equal without case), or None """
        if not visible_name(name):
            return None
        entries = [e for e in self._scan(path) if e.is_dir == want_dir]
        for e in entries:
            if e.name == name:
                return e
        folded = [e for e in entries if _fold(e.name) == _fold(name)]
        return folded[0] if len(folded) == 1 else None

    # -- public
    def available(self) -> bool:
        return bool(self.root())

    def listdir(self, rel=()):
        path = self._dir_path(tuple(rel))
        return self._scan(path) if path else None

    def cd(self, rel, arg: str):
        """ new position or None: '/' root, '..' up, a listed directory name (one level per step) """
        rel = tuple(rel)
        arg = (arg or '').strip()
        if arg in ('/', '\\', ''):
            return ()
        if arg == '..':
            return rel[:-1]
        path = self._dir_path(rel)
        if not path or len(rel) >= MAX_DEPTH:
            return None
        entry = self._lookup(path, arg, want_dir=True)
        return rel + (entry.name,) if entry is not None else None

    def find_file(self, rel, name: str):
        """ the listed file `name` in the position rel (final realpath check), or None """
        path = self._dir_path(tuple(rel))
        if not path:
            return None
        entry = self._lookup(path, (name or '').strip(), want_dir=False)
        if entry is None or not self._inside(self.root(), entry.path):
            return None
        return entry

    def open_entry(self, rel, entry):
        """
        The listed file `entry` in the position rel, opened for reading without following any link
        (OSError otherwise). With dir_fd (POSIX): every component relative to the opened directory before
        it, O_NOFOLLOW. Without (Windows): the listed path, then the same identity check.
        """
        root = self.root()
        if not root or entry is None or entry.is_dir:
            raise OSError('file area not available')
        nofollow = getattr(os, 'O_NOFOLLOW', 0)
        nonblock = getattr(os, 'O_NONBLOCK', 0)         # a fifo swapped in must not block the open
        binary = getattr(os, 'O_BINARY', 0)
        if nofollow and os.open in os.supports_dir_fd:
            dflags = os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0) | nofollow
            fd = os.open(root, dflags)
            try:
                for name in rel:
                    if not visible_name(name):
                        raise OSError('bad directory name')
                    nfd = os.open(name, dflags, dir_fd=fd)
                    os.close(fd)
                    fd = nfd
                ffd = os.open(entry.name, os.O_RDONLY | nofollow | nonblock | binary, dir_fd=fd)
            finally:
                os.close(fd)
        else:
            path = os.path.join(root, *rel, entry.name)
            if not self._inside(root, path) or os.path.islink(path):
                raise OSError('link in the file area')
            ffd = os.open(path, os.O_RDONLY | nofollow | binary)
        try:
            st = os.fstat(ffd)
            if not stat.S_ISREG(st.st_mode) or st.st_nlink > 1 or \
                    (st.st_dev, st.st_ino) != (entry.dev, entry.ino):
                raise OSError('file changed since it was listed')
            return os.fdopen(ffd, 'rb')
        except BaseException:
            os.close(ffd)
            raise

    def new_files(self, days: float = 7, limit: int = 50):
        """ files changed in the last `days` days, newest first: [(rel, Entry)] """
        root = self.root()
        if not root:
            return []
        since = time.time() - days * 86400
        out = []
        todo = [()]
        seen = 0
        while todo and seen < MAX_WALK:
            rel = todo.pop()
            path = self._dir_path(rel)
            if not path:
                continue
            for e in self._scan(path):
                seen += 1
                if e.is_dir:
                    if len(rel) + 1 <= MAX_DEPTH:
                        todo.append(rel + (e.name,))
                elif e.mtime >= since:
                    out.append((rel, e))
        out.sort(key=lambda x: -x[1].mtime)
        return out[:limit]


def rel_text(rel) -> str:
    return '/' + '/'.join(rel)


class ShareOpener:
    """ for FileTransport(opener=...): size of the listing, safe open() in the worker thread """

    def __init__(self, area: ShareArea, rel, entry: Entry):
        self._area, self._rel, self._entry = area, tuple(rel), entry
        self.size = entry.size

    def open(self):
        return self._area.open_entry(self._rel, self._entry)
