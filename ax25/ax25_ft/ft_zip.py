"""
Pack files as one ZIP before sending (DEV-FileTransfer F5.5, decision 4 of the user: stdlib only, readable by
every unzip program). Used by the send dialog (option, off by default) through FileTransport(zip_paths=...);
the archive is built in the TX load worker, never in the Tk thread. Tk free.

Only a local operator packs (send dialog of the GUI); no peer and no server command can ask for a ZIP
(condition of DEV-Koordination for 'no security review'). Only the chosen files, never a link: a symbolic
link is refused (lstat), and the file is opened with O_NOFOLLOW where the OS has it and must be a regular file
(fstat). The size limit is checked by stat first and again while reading. The archive is held in RAM like every
TX file: no temporary file, nothing to clean up after an error or an abort.

    zip_name(paths)        name of the archive: 'karte.zip' for one file, 'karte_3.zip' for three
    arc_names(paths)       names inside the archive: file names only (no directories), duplicates numbered
    check(paths)           '' or why the files cannot be packed (count, total size, unreadable)
    pack(paths)            (bytes of the archive, error text) - ZIP_DEFLATED level 9
"""
import io
import os
import stat
import time
import zipfile

ZIP_MAX_FILES = 100
ZIP_MAX_BYTES = 64 * 1024 * 1024        # sum of the file sizes (the archive is held in RAM like any TX file)
NAME_MAX = 60                           # characters of the archive name without '.zip'
COMPRESS_LEVEL = 9
_BLOCK = 64 * 1024
_O_NOFOLLOW = getattr(os, 'O_NOFOLLOW', 0)
_O_BINARY = getattr(os, 'O_BINARY', 0)


def _stem(path: str) -> str:
    base = os.path.basename(str(path or '').replace('\\', '/').rstrip('/')) or 'files'
    stem = os.path.splitext(base)[0] or base
    stem = ''.join(ch if ch.isalnum() or ch in '-_.' else '_' for ch in stem).strip('._') or 'files'
    return stem[:NAME_MAX]


def zip_name(paths) -> str:
    paths = list(paths or ())
    stem = _stem(paths[0]) if paths else 'files'
    return f"{stem}.zip" if len(paths) <= 1 else f"{stem}_{len(paths)}.zip"


def arc_names(paths) -> list:
    """ one name per path: the file name, 'name (2).ext' for a second file of the same name """
    seen, out = set(), []
    for path in paths or ():
        base = os.path.basename(str(path).replace('\\', '/')) or 'file'
        name, nr = base, 1
        root, ext = os.path.splitext(base)
        while name.lower() in seen:
            nr += 1
            name = f"{root} ({nr}){ext}"
        seen.add(name.lower())
        out.append(name)
    return out


def check(paths) -> str:
    paths = list(paths or ())
    if not paths:
        return 'no files'
    if len(paths) > ZIP_MAX_FILES:
        return f"more than {ZIP_MAX_FILES} files"
    total = 0
    for path in paths:
        name = os.path.basename(str(path))
        try:
            st = os.lstat(path)
        except (OSError, ValueError) as e:
            return f"cannot read {name}: {e}"
        if stat.S_ISLNK(st.st_mode):
            return f"link, not sent: {name}"
        if not stat.S_ISREG(st.st_mode):
            return f"not a file: {name}"
        total += st.st_size
        if total > ZIP_MAX_BYTES:
            return f"more than {ZIP_MAX_BYTES // (1024 * 1024)} MiB together"
    return ''


class _TooLarge(Exception):
    pass


def _open_file(path: str) -> int:
    """ fd of a regular file, never through a link (O_NOFOLLOW; no such flag: lstat was checked in check()) """
    fd = os.open(path, os.O_RDONLY | _O_NOFOLLOW | _O_BINARY)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError(f"not a file: {os.path.basename(str(path))}")
    except BaseException:
        os.close(fd)
        raise
    return fd


def _zip_info(name: str, mtime: float) -> zipfile.ZipInfo:
    try:
        tm = time.localtime(mtime)
    except (OverflowError, OSError, ValueError):
        tm = None
    when = tm[:6] if tm is not None and 1980 <= tm.tm_year <= 2107 else (1980, 1, 1, 0, 0, 0)   # ZIP date range
    info = zipfile.ZipInfo(name, date_time=when)
    info.compress_type = zipfile.ZIP_DEFLATED
    if hasattr(info, 'compress_level'):         # Python 3.13+
        info.compress_level = COMPRESS_LEVEL
    else:                                       # 3.8 ... 3.12: zf.open(info, 'w') reads this one
        info._compresslevel = COMPRESS_LEVEL
    info.external_attr = 0o644 << 16
    return info


def pack(paths) -> tuple:
    """ (archive bytes, '') or (b'', error); every file is opened once without following a link, read block-wise,
    and the size limit counts the bytes really read (a file may grow after check()) """
    paths = list(paths or ())
    error = check(paths)
    if error:
        return b'', error
    buf = io.BytesIO()
    total = 0
    try:
        with zipfile.ZipFile(buf, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=COMPRESS_LEVEL) as zf:
            for path, name in zip(paths, arc_names(paths)):
                fd = _open_file(path)
                with os.fdopen(fd, 'rb') as src:
                    info = _zip_info(name, os.fstat(src.fileno()).st_mtime)
                    with zf.open(info, 'w') as dst:
                        while True:
                            block = src.read(_BLOCK)
                            if not block:
                                break
                            total += len(block)
                            if total > ZIP_MAX_BYTES:
                                raise _TooLarge()
                            dst.write(block)
    except _TooLarge:
        return b'', f"more than {ZIP_MAX_BYTES // (1024 * 1024)} MiB together"
    except (OSError, ValueError, zipfile.BadZipFile, zipfile.LargeZipFile) as e:
        return b'', f"packing failed: {e}"
    return buf.getvalue(), ''
