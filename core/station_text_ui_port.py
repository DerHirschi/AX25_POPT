"""
R58 (KOORDINATION>CONFIG-87, plan C 3): facade area stat, the text files of an own station - what the station
settings page reads and writes (before, the GUI opened data/userdata/<CALL>/ of its own computer).

    stat.texts(call)                         query: {'texts': {file name: text}, 'skipped': [file names]} - the
                                             station's text files, the normal ones and those of the variants;
                                             'skipped': files over MAX_TEXT_CHARS or beyond READ_BUDGET_CHARS;
                                             a call that is not an own station: no texts and 'error'
    stat.texts_save(call, writes, deletes)   command, result {file name: 'delete' / 'write'}: deletes, then writes the
                                             files (the folder is made when missing); {} = all done

Writing is atomic per file (SECURITY>CONFIG-39): a temporary file in the same folder, fsync, os.replace - a crash
or a full disk never leaves a cut station text (ctx/btx go on air), a link is replaced, never its target; an
OSError of one file is its error in the result, the others are still written, no temporary file stays. The
folder itself must lie inside data/userdata (realpath), a file over MAX_TEXT_CHARS * 4 bytes is not read
(SECURITY>CONFIG-38).

A file name is <CALL>.<kind> or <CALL>.<variant>.<kind>: kind one of TEXT_KINDS or utx (unknown command, U1),
variant a valid variant name (cfg/station_text_cfg.valid_variant: never a path). The call must be an own
station (stat config) with a safe folder name (cfg.cfg_fnc.is_safe_call_dirname). Anything else is refused
before a file is touched. admin, local only. Owner: DEV-Config. Tk-free (Python >= 3.8).
"""
import os

from cfg.logger_config import logger
from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import query

MAX_TEXT_CHARS = 32 * 1024
READ_BUDGET_CHARS = 150 * 1024          # below queries.RESULT_MAX_BYTES (192 KiB in the wire form)
MAX_FILES = 200
EXTRA_KINDS = ('utx',)


def text_dir(call: str) -> str:
    """ data/userdata/<CALL>; ValueError when it leads out of data/userdata (a link) """
    from cfg.constant import CFG_data_path, CFG_usertxt_path
    base = os.path.realpath(CFG_data_path + CFG_usertxt_path)
    folder = os.path.join(base, call)
    try:
        inside = os.path.commonpath([os.path.realpath(folder), base]) == base
    except ValueError:                  # other drive (Windows)
        inside = False
    if not inside or os.path.realpath(folder) == base:
        raise ValueError(f'{call}: text folder outside {CFG_usertxt_path}')
    return folder


def checked_call(call) -> str:
    """ the call of an own station whose folder name is safe, else ValueError """
    from cfg.cfg_fnc import is_safe_call_dirname
    from cfg.popt_config import POPT_CFG
    if not is_safe_call_dirname(call):
        raise ValueError('call: not a station folder name')
    if call not in POPT_CFG.get_stat_CFG_keys():
        raise ValueError(f'{call}: no own station')
    return call


def valid_name(call: str, name) -> bool:
    """ <CALL>.<kind> or <CALL>.<variant>.<kind> of this call """
    from cfg.station_text_cfg import TEXT_KINDS, valid_variant
    if not isinstance(name, str) or not name.startswith(call + '.'):
        return False
    rest = name[len(call) + 1:]
    variant, _dot, kind = rest.rpartition('.')
    if kind not in TEXT_KINDS + EXTRA_KINDS:
        return False
    return variant == '' and _dot == '' or (kind in TEXT_KINDS and valid_variant(variant))


def read_texts(call: str) -> dict:
    """ the answer of stat.texts; a call that is not an own station (or no folder name) gets nothing and why """
    from fnc.file_fnc import get_str_fm_file
    try:
        call = checked_call(call)
        folder = text_dir(call)
    except ValueError as ex:
        return {'texts': {}, 'skipped': [], 'error': str(ex)}
    try:
        entries = sorted(os.listdir(folder))
    except OSError:
        return {'texts': {}, 'skipped': []}             # no folder yet: a new station
    texts, skipped, budget = {}, [], READ_BUDGET_CHARS
    for name in entries[:MAX_FILES * 4]:
        path = os.path.join(folder, name)
        if not valid_name(call, name) or os.path.islink(path) or not os.path.isfile(path):
            continue
        if len(texts) >= MAX_FILES or _size(path) > MAX_TEXT_CHARS * 4:   # never read a huge file whole
            skipped.append(name)
            continue
        text = get_str_fm_file(path)
        if text is None:
            continue
        if len(text) > MAX_TEXT_CHARS or len(text) > budget:
            skipped.append(name)
            continue
        texts[name] = text
        budget -= len(text)
    return {'texts': texts, 'skipped': skipped}


def _size(path: str) -> int:
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def write_atomic(path: str, text: str):
    """ temporary file in the same folder (unique name, O_EXCL), fsync, os.replace; on OSError the temporary file
    is removed before it is raised """
    import tempfile
    from fnc.file_fnc import TEXT_ENCODING
    folder, name = os.path.split(path)
    fd, tmp = tempfile.mkstemp(prefix=f'.{name}.', suffix='.tmp', dir=folder)
    try:
        if hasattr(os, 'fchmod'):
            os.fchmod(fd, 0o644)                    # as the texts were written before (mkstemp: 0o600)
        with os.fdopen(fd, 'w', encoding=TEXT_ENCODING) as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass                                    # already replaced
        raise


def save_texts(call: str, writes: dict, deletes: list) -> dict:
    """ {file name: 'delete' / 'write'}; refuses the whole job when a name or a text is not allowed """
    call = checked_call(call)
    if len(writes) + len(deletes) > MAX_FILES:
        raise ValueError('too many files')
    for name in list(writes) + list(deletes):
        if not valid_name(call, name):
            raise ValueError(f'file name not allowed: {name!r}')
    for name, text in writes.items():
        if not isinstance(text, str) or len(text) > MAX_TEXT_CHARS:
            raise ValueError(f'{name}: text too long or not a text')
    folder = text_dir(call)
    errors = {}
    for name in deletes:
        try:
            os.remove(os.path.join(folder, name))
        except FileNotFoundError:
            pass                                        # an empty variant text never had a file
        except OSError:
            errors[name] = 'delete'
    if writes:
        try:
            os.makedirs(folder, exist_ok=True)          # a new or renamed station has no folder yet (r42)
        except OSError:
            raise JobFailed(f'{call}: text folder not created')
    for name, text in writes.items():
        try:
            write_atomic(os.path.join(folder, name), text)
        except OSError as ex:
            errors[name] = 'write'
            logger.error(f"Station texts: {name} not written: {type(ex).__name__}")
    for name in [n for n, e in errors.items() if e == 'delete']:
        logger.error(f"Station texts: {name} not deleted")
    return errors


@query('stat.texts', role='admin', local_only=True, args={'call': str})
def _texts(core, call):
    """ {'texts': {file name: text}, 'skipped': [file names]} of an own station """
    return read_texts(call)


@command('stat.texts_save', role='admin', local_only=True, result=True, key='call',
         args={'call': str, 'writes': dict, 'deletes': list})
def _texts_save(core, call, writes, deletes):
    """ deletes, then writes text files of an own station; result {file name: 'delete' / 'write'} """
    return save_texts(call, writes, deletes)
