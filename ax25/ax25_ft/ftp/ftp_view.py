"""
The FTP tree of one session (PRIO 145, ftp_ipoax25.md §4): a view, no file system path.

    /           the file area (share_area.SHARE_ROOT), read only
    /PRIVAT/    the private folder of the logged-in base call (share_private), read only; listed only with
                share_private_enabled and at least one file in it (as FS)
    /UPLOAD/    the quarantine folder of the logged-in base call (share_upload): its own uploads are listed,
                STOR puts a new one there, DELE takes one away (as FS UDEL); only with share_upload_enabled

A name from the client is never joined to a path: every path word is compared with the names of a listing
(ShareArea.cd / find_file). '.', '..', empty words and a leading '/' are words of the view; nothing leaves '/'.
Anonymous (call '') sees only the file area. A real folder of the file area called PRIVAT or UPLOAD is hidden
by the virtual one while that one is shown.

    view = FtpView('MD1ABC', cfg)
    view.cwd('docs') -> True / False;  view.pwd() -> '/docs'
    view.listing('') -> [Entry] or None (no such directory)
    view.file('docs/a.txt') -> Located or None
    view.store_dir('a.txt') -> 'a.txt' (the name in /UPLOAD/) or ''

Tk-free.
"""
from ax25.ax25_ft import share_private, share_upload
from ax25.ax25_ft.share_area import MAX_DEPTH, SHARE_ROOT, Entry, ShareArea, visible_name

PUB, PRIV, UPL = 'pub', 'priv', 'upl'
VIRTUAL = {share_private.PRIVATE_DIR: PRIV, 'UPLOAD': UPL}
MAX_PATH = 512                  # characters of one path argument


class Located:
    """ a file found in the view: area, position in it, the listed entry, which part of the tree """
    __slots__ = ('area', 'rel', 'entry', 'kind', 'path')

    def __init__(self, area, rel, entry, kind, path):
        self.area, self.rel, self.entry, self.kind, self.path = area, rel, entry, kind, path


def _words(path: str):
    """ (absolute, [words]) of a path argument; None for one that is too long or has control characters """
    text = str(path or '')
    if len(text) > MAX_PATH or any(ord(ch) < 32 for ch in text):
        return None
    return text.startswith('/'), [w for w in text.replace('\\', '/').split('/') if w not in ('', '.')]


class FtpView:
    def __init__(self, call: str, cfg: dict, share_root: str = None, private_root: str = None,
                 upload_root: str = None):
        self.call = share_upload.call_dir_name(call) if call else ''     # '' = anonymous
        self._cfg = dict(cfg or {})
        self._share = ShareArea(share_root or SHARE_ROOT)
        self._private_root = private_root
        self._upload_root = upload_root
        self._cwd = ()          # (kind, rel) as words: () or ('PRIVAT',) or ('UPLOAD',) or public names

    def set_cfg(self, cfg: dict):
        """ the switches of now (a session runs long); a position that is gone goes back to / """
        self._cfg = dict(cfg or {})
        self.refresh()

    # -------------------------------------------------------------- the parts of the tree
    def shown(self, kind: str) -> bool:
        if not self.call:
            return kind == PUB
        if kind == PRIV:
            return bool(self._cfg.get('share_private_enabled')) and \
                bool(share_private.files(self.call, self._private_root))
        if kind == UPL:
            return bool(self._cfg.get('share_upload_enabled'))
        return True

    def _area(self, kind: str) -> ShareArea:
        if kind == PRIV:
            return share_private.area(self.call, self._private_root)
        if kind == UPL:
            return ShareArea(share_upload.call_dir(self.call, False, self._upload_root))
        return self._share

    def _split(self, words: tuple):
        """ (kind, rel) of a position """
        if words and words[0] in VIRTUAL and self.shown(VIRTUAL[words[0]]):
            return VIRTUAL[words[0]], tuple(words[1:])
        return PUB, tuple(words)

    # -------------------------------------------------------------- positions
    def _walk(self, start: tuple, words: list):
        """ the position after the words, or None; every word is checked against a listing """
        pos = list(start)
        for word in words:
            if word == '..':
                if pos:
                    pos.pop()
                continue
            if not visible_name(word):
                return None
            if not pos and word in VIRTUAL and self.shown(VIRTUAL[word]):
                pos.append(word)
                continue
            kind, rel = self._split(tuple(pos))
            if kind != PUB or len(rel) >= MAX_DEPTH:
                return None             # no folders below PRIVAT/ and UPLOAD/
            new = self._share.cd(rel, word)
            if new is None:
                return None
            pos.append(new[-1])         # the listed spelling
        return tuple(pos)

    def _position(self, path: str):
        split = _words(path)
        if split is None:
            return None
        absolute, words = split
        return self._walk(() if absolute else self._cwd, words)

    def pwd(self) -> str:
        return '/' + '/'.join(self._cwd)

    def cwd(self, path: str) -> bool:
        pos = self._position(path)
        if pos is None:
            return False
        kind, rel = self._split(pos)
        if self._area(kind).listdir(rel) is None and kind == PUB:
            return False
        self._cwd = pos
        return True

    def refresh(self):
        """ a position that is gone (switch off, folder removed): back to / """
        pos = self._walk((), list(self._cwd))
        if pos is None or (self._split(pos)[0] == PUB and self._share.listdir(self._split(pos)[1]) is None):
            self._cwd = ()

    # -------------------------------------------------------------- listings and files
    def listing(self, path: str = ''):
        """ [Entry] of a directory (or of a single file), None if there is none """
        pos = self._position(path)
        if pos is None:
            found = self.file(path)
            return [found.entry] if found is not None else None
        kind, rel = self._split(pos)
        entries = self._area(kind).listdir(rel)
        if entries is None:
            if kind == PUB:
                return None
            entries = []                # an own folder that is not made yet: empty
        if kind != PUB:
            return [e for e in entries if not e.is_dir]
        if not pos:
            virtual = [Entry(name, True, 0, 0, '') for name, k in VIRTUAL.items() if self.shown(k)]
            hidden = {e.name for e in virtual}
            entries = virtual + [e for e in entries if e.name not in hidden]
        return entries

    def file(self, path: str):
        """ Located of a listed file, or None """
        split = _words(path)
        if split is None or not split[1]:
            return None
        absolute, words = split
        if words[-1] == '..':
            return None
        pos = self._walk(() if absolute else self._cwd, words[:-1])
        if pos is None:
            return None
        kind, rel = self._split(pos)
        area = self._area(kind)
        entry = area.find_file(rel, words[-1])
        if entry is None:
            return None
        return Located(area, rel, entry, kind, '/' + '/'.join(pos + (entry.name,)))

    def store_name(self, path: str) -> str:
        """ the name for STOR / DELE when the path points into /UPLOAD/, else '' """
        split = _words(path)
        if split is None or not split[1] or not self.call or not self.shown(UPL):
            return ''
        absolute, words = split
        pos = self._walk(() if absolute else self._cwd, words[:-1])
        if pos is None or self._split(pos) != (UPL, ()):
            return ''
        name = words[-1]
        return name if visible_name(name) else ''
