"""
R58 (KOORDINATION>CONFIG-87, plan C 3): facade area stat, the text files of an own station - what the station
settings page reads and writes (before, the GUI opened data/userdata/<CALL>/ of its own computer).

    stat.texts(call)                         query: {'texts': {file name: text}, 'skipped': [file names]} - the
                                             station's text files, the normal ones and those of the variants;
                                             'skipped': files over MAX_TEXT_CHARS or beyond READ_BUDGET_CHARS;
                                             a call that is not an own station: no texts and 'error'
    stat.texts_save(call, writes, deletes)   command, result {file name: 'delete' / 'write'}: deletes, then writes the
                                             files (the folder is made when missing); {} = all done

A file name is <CALL>.<kind> or <CALL>.<variant>.<kind>: kind one of TEXT_KINDS or utx (unknown command, U1),
variant a valid variant name (cfg/station_text_cfg.valid_variant: never a path). The call must be an own
station (stat config) with a safe folder name (cfg.cfg_fnc.is_safe_call_dirname). Anything else is refused
before a file is touched. admin, local only. Owner: DEV-Config. Tk-free (Python >= 3.8).
"""
import os

from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import query

MAX_TEXT_CHARS = 32 * 1024
READ_BUDGET_CHARS = 150 * 1024          # below queries.RESULT_MAX_BYTES (192 KiB in the wire form)
MAX_FILES = 200
EXTRA_KINDS = ('utx',)


def text_dir(call: str) -> str:
    from cfg.constant import CFG_data_path, CFG_usertxt_path
    return os.path.join(CFG_data_path + CFG_usertxt_path, call)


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
    except ValueError as ex:
        return {'texts': {}, 'skipped': [], 'error': str(ex)}
    folder = text_dir(call)
    try:
        entries = sorted(os.listdir(folder))
    except OSError:
        return {'texts': {}, 'skipped': []}             # no folder yet: a new station
    texts, skipped, budget = {}, [], READ_BUDGET_CHARS
    for name in entries[:MAX_FILES * 4]:
        path = os.path.join(folder, name)
        if not valid_name(call, name) or os.path.islink(path) or not os.path.isfile(path):
            continue
        if len(texts) >= MAX_FILES:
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


def save_texts(call: str, writes: dict, deletes: list) -> dict:
    """ {file name: 'delete' / 'write'}; refuses the whole job when a name or a text is not allowed """
    from fnc.file_fnc import save_str_to_file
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
        path = os.path.join(folder, name)
        if os.path.islink(path):
            errors[name] = 'write'
            continue
        if save_str_to_file(path, text) is False:
            errors[name] = 'write'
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
