"""
S2 facade: a file the PRP admin window downloads from the remote station is written by the core (R56 step 2a,
KOORDINATION>PRP-58 point 3) - prp.file_save, with the rules of cfg.export (core/ui_port/cfg_transfer_port.
write_target): an absolute path in an existing folder, never into PoPT's data folder, no file replaced unless
overwrite=True (and then only a regular file), every file 0600. The data never passes the window: the core takes
it from the finished admin job (its token, prp.admin_request) and checks it (offset, CRC, source unchanged).

    op 'open'    path, overwrite, meta {call, path, size, mtime}, resume: <path>.part (+ .part.json) for a v2
                 download; resume=True goes on with a part that belongs to the same source -> {'have': bytes}
    op 'write'   token of a finished FILE_CHUNK_REQ job: its range (v2, 'off' = have) or chunk (v1, 'chunk' = the
                 next) is checked and appended -> {'have', 'eof'}; JobFailed 'file_save_crc' / 'file_save_changed'
                 (the part is dropped then)
    op 'commit'  <path>.part becomes <path> -> {'bytes'}; only with all of meta.size, and never over a file that
                 came up meanwhile at <path> (unless overwrite)
    op 'keep'    the save ends, the part stays for a later resume
    op 'drop'    the save ends, the part files are removed

SECURITY>KOORDINATION-267 M1: never more than meta.size bytes - a range or chunk past it, an end before it, or a
file over FILE_MAX ends the save with 'file_save_size' and drops the part; 'file_save_space' when the folder has
not the room for the rest (plus SPACE_RESERVE). K2: the part is opened for writing with O_NOFOLLOW, regular files
only.

Tk-free, Python >= 3.8.
"""
import base64
import json
import os
import shutil
import stat
import threading
import zlib

from core.ui_port.cfg_transfer_port import write_target
from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from prp.prp_ui_port import ARGS, _target

PART_SUFFIX = '.part'
META_KEYS = ('call', 'path', 'size', 'mtime')
SAVES_MAX = 8
OPS = ('open', 'write', 'commit', 'keep', 'drop')
FILE_MAX = 1 << 30                  # bytes of one download (the remote's files: logs, configs, archives)
SPACE_RESERVE = 64 << 20            # free space left on the target's disk after the download

_SAVES = {}                 # target path -> {'station': (ch_id, uid), 'have', 'meta', 'chunk', 'range'}
_LOCK = threading.Lock()


def _regular_or_absent(path):
    if os.path.lexists(path) and (os.path.islink(path) or not os.path.isfile(path)):
        raise JobFailed('file_save_exists: not a regular file')


def _open_private(path, mode):
    """ a 0600 file, never through a link (O_NOFOLLOW where the system has it) """
    flags = os.O_WRONLY | os.O_CREAT | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_BINARY', 0)
    if mode == 'w':
        flags |= os.O_TRUNC
    fd = os.open(path, flags, 0o600)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass                    # a file system without modes (FAT): the file is still written
    return os.fdopen(fd, 'wb')


def _open_part(path):
    """ the existing part for appending: never through a link, a regular file only (K2) """
    fd = os.open(path, os.O_RDWR | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_BINARY', 0))
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        raise JobFailed('file_save_exists: the part is not a regular file')
    return os.fdopen(fd, 'r+b')


def _room_for(path, need):
    """ JobFailed 'file_save_space' unless the target's disk has need bytes plus SPACE_RESERVE free """
    try:
        free = shutil.disk_usage(os.path.dirname(os.path.abspath(path))).free
    except OSError as ex:
        raise JobFailed(f'file_save_space: free space unknown ({ex.strerror or type(ex).__name__})') from None
    if free < need + SPACE_RESERVE:
        raise JobFailed(f'file_save_space: {need} bytes do not fit (free {free})')


def _saved_meta(part):
    try:
        with open(part + '.json', 'r', encoding='utf-8') as fh:
            return json.load(fh), os.path.getsize(part)
    except (OSError, ValueError):
        return None, 0          # no part, or not readable: start from 0


def _meta(meta):
    out = {k: meta.get(k) for k in META_KEYS}
    if not isinstance(out['call'], str) or not isinstance(out['path'], str):
        raise ValueError('meta: call and path are text')
    for k in ('size', 'mtime'):
        if type(out[k]) is not int or out[k] < 0:
            raise ValueError(f'meta: {k} a number >= 0')
    return out


def _drop_part(path):
    for name in (path + PART_SUFFIX, path + PART_SUFFIX + '.json'):
        try:
            if os.path.isfile(name) and not os.path.islink(name):
                os.remove(name)
        except OSError:
            pass                # gone already: nothing to remove


def _open(path, station, overwrite, meta, resume):
    write_target(path, 'file_save')
    if os.path.lexists(path):
        if not overwrite:
            raise JobFailed('file_save_exists: the file exists (overwrite=True replaces it)')
        _regular_or_absent(path)
    part = path + PART_SUFFIX
    _regular_or_absent(part)
    _regular_or_absent(part + '.json')
    meta = _meta(meta)
    if meta['size'] > FILE_MAX:
        raise JobFailed(f'file_save_size: {meta["size"]} bytes, at most {FILE_MAX}')
    have = 0
    if resume:
        saved, size = _saved_meta(part)
        if saved == meta and size <= meta['size']:
            have = size
    _room_for(path, meta['size'] - have)
    try:
        if not have:
            with _open_private(part + '.json', 'w') as fh:
                fh.write(json.dumps(meta).encode('utf-8'))
            with _open_private(part, 'w'):
                pass
    except OSError as ex:
        raise JobFailed(f'file_save_write: {ex.strerror or type(ex).__name__}') from None
    with _LOCK:
        if path not in _SAVES and len(_SAVES) >= SAVES_MAX:
            raise JobFailed('file_save_busy: too many downloads at once')
        _SAVES[path] = {'station': station, 'have': have, 'meta': meta, 'chunk': 0, 'overwrite': bool(overwrite)}
    return {'have': have}


def _save_of(path, station):
    with _LOCK:
        save = _SAVES.get(path)
    if save is None or save['station'] != station:
        raise JobFailed('file_save_not_open')
    return save


def _crc(raw) -> str:
    return format(zlib.crc32(raw) & 0xFFFFFFFF, '08x')


def _data_of(save, result):
    """ (raw bytes, eof) of a checked answer; JobFailed for a bad or changed one """
    from prp.prp_admin.prpAdmin_v2 import RAW_KEY
    if RAW_KEY in result:
        raw = bytes(result.get(RAW_KEY) or b'')
        if result.get('off') != save['have'] or _crc(raw) != result.get('crc32') or not raw and not result.get('eof'):
            raise JobFailed('file_save_crc: the range does not fit')
        if int(result.get('size', save['meta']['size'])) != save['meta']['size'] \
                or int(result.get('mtime', 0)) != save['meta']['mtime']:
            raise JobFailed('file_save_changed: the file changed on the other station')
        return _within_size(save, raw, bool(result.get('eof')))
    try:
        raw = base64.b64decode(result.get('data', ''), validate=True)
    except (ValueError, TypeError):
        raise JobFailed('file_save_crc: the chunk does not fit') from None
    if _crc(raw) != result.get('crc32') or result.get('chunk') != save['chunk']:
        raise JobFailed('file_save_crc: the chunk does not fit')
    return _within_size(save, raw, bool(result.get('last')))


def _within_size(save, raw, eof):
    """ M1: the data ends exactly at meta.size - more, or an end before it, is refused """
    have, size = save['have'] + len(raw), save['meta']['size']
    if have > size:
        raise JobFailed(f'file_save_size: {have} bytes, the file has {size}')
    if eof and have != size:
        raise JobFailed(f'file_save_size: the end came at {have} of {size} bytes')
    return raw, eof or have == size


def _write(core, ch_id, uid, path, save, token):
    from prp.prp_ui_port_admin import _client, _job_of
    job = _job_of(_client(_target(core, ch_id, uid)), token)
    if job is None or not job.is_final or not job.ok or job.sub_op != 'FILE_CHUNK_REQ':
        raise JobFailed('file_save_no_data: no finished file part of that token')
    try:
        raw, eof = _data_of(save, job.result)
    except JobFailed as ex:
        if str(ex).startswith(('file_save_changed', 'file_save_size')):
            _end(path, drop=True)
        raise
    try:
        with _open_part(path + PART_SUFFIX) as fh:
            fh.seek(save['have'])
            fh.write(raw)
            fh.truncate()
    except OSError as ex:
        raise JobFailed(f'file_save_write: {ex.strerror or type(ex).__name__}') from None
    save['have'] += len(raw)
    save['chunk'] += 1
    return {'have': save['have'], 'eof': eof}


def _end(path, drop):
    with _LOCK:
        _SAVES.pop(path, None)
    if drop:
        _drop_part(path)


def _commit(path, save):
    if save['have'] != save['meta']['size']:
        raise JobFailed(f'file_save_size: {save["have"]} of {save["meta"]["size"]} bytes - not complete')
    if os.path.lexists(path):
        if not save['overwrite']:
            raise JobFailed('file_save_exists: a file came up at the target meanwhile (the part is kept)')
        _regular_or_absent(path)
    try:
        os.replace(path + PART_SUFFIX, path)
        os.chmod(path, 0o600)
    except OSError as ex:
        raise JobFailed(f'file_save_write: {ex.strerror or type(ex).__name__}') from None
    _end(path, drop=True)
    return {'bytes': save['have']}


@command('prp.file_save', role='admin', slow=True, local_only=True, result=True, key='path',
         args=dict(ARGS, path=str, op=str, overwrite=(bool, False), meta=(dict, {}), resume=(bool, False),
                   token=(str, '')))
def _file_save(core, ch_id, uid, path, op, overwrite, meta, resume, token):
    """ writes a file downloaded from the remote station: open, write (a finished part), commit, keep, drop """
    if op not in OPS:
        raise ValueError(f'op: one of {", ".join(OPS)}')
    station = (int(ch_id), str(uid))
    if op == 'open':
        _target(core, ch_id, uid)
        return _open(path, station, overwrite, meta, resume)
    save = _save_of(path, station)
    if op == 'write':
        return _write(core, ch_id, uid, path, save, token)
    if op == 'commit':
        return _commit(path, save)
    _end(path, drop=op == 'drop')
    return {'have': save['have']}
