"""
Pack files as one ZIP before sending (DEV-FileTransfer F5.5, decision 4 of the user: stdlib only, readable by
every unzip program). Used by the send dialog (option, off by default) through FileTransport(zip_paths=...);
the archive is built in the TX load worker, never in the Tk thread. Tk free.

    zip_name(paths)        name of the archive: 'karte.zip' for one file, 'karte_3.zip' for three
    arc_names(paths)       names inside the archive: file names only (no directories), duplicates numbered
    check(paths)           '' or why the files cannot be packed (count, total size, unreadable)
    pack(paths)            (bytes of the archive, error text) - ZIP_DEFLATED level 9
"""
import io
import os
import zipfile

ZIP_MAX_FILES = 100
ZIP_MAX_BYTES = 64 * 1024 * 1024        # sum of the file sizes (the archive is held in RAM like any TX file)
NAME_MAX = 60                           # characters of the archive name without '.zip'
COMPRESS_LEVEL = 9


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
        try:
            if not os.path.isfile(path):
                return f"not a file: {os.path.basename(str(path))}"
            total += os.path.getsize(path)
        except (OSError, ValueError) as e:
            return f"cannot read {os.path.basename(str(path))}: {e}"
        if total > ZIP_MAX_BYTES:
            return f"more than {ZIP_MAX_BYTES // (1024 * 1024)} MiB together"
    return ''


def pack(paths) -> tuple:
    """ (archive bytes, '') or (b'', error); every file is read once, block-wise by zipfile """
    paths = list(paths or ())
    error = check(paths)
    if error:
        return b'', error
    buf = io.BytesIO()
    try:
        with zipfile.ZipFile(buf, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=COMPRESS_LEVEL,
                             strict_timestamps=False) as zf:
            for path, name in zip(paths, arc_names(paths)):
                zf.write(path, arcname=name)
    except (OSError, ValueError, zipfile.BadZipFile, zipfile.LargeZipFile) as e:
        return b'', f"packing failed: {e}"
    return buf.getvalue(), ''
