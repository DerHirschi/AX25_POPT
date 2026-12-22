import glob
import json
import pickle
import os
import re
import stat
import tempfile
import time

from cfg import cfg_notices
from cfg.constant import CFG_data_path, CFG_usertxt_path, CFG_ft_downloads, MAX_PORTS, CFG_logging_path, \
    CFG_bbs_data_path, CFG_bbs_import_path, STYLES_AWTHEMES_PATH
from cfg.default_config import getNew_station_cfg
from cfg.logger_config import logger, BBS_LOG


_CALL_DIRNAME = re.compile(r'^[A-Za-z0-9][A-Za-z0-9-]*$')


def is_safe_call_dirname(call) -> bool:
    """ A station call becomes a directory and file name (data/userdata/<CALL>/stat<CALL>.popt):
    letters, digits and '-' only, no path parts, nothing hidden, at most 12 characters. """
    return isinstance(call, str) and 0 < len(call) <= 12 and _CALL_DIRNAME.match(call) is not None


def cleanup_obj(class_obj: object):
    for att in dir(class_obj):
        if '__' not in att and not callable(getattr(class_obj, att)):
            setattr(class_obj, att, getattr(class_obj, att))
    return class_obj


def convert_obj_to_dict(class_obj: object):
    out = {}
    for att in dir(class_obj):
        if '__' not in att and not callable(getattr(class_obj, att)):
            out[att] = getattr(class_obj, att)
    return out


def set_obj_att(new_obj: object, input_obj: object):
    inp = cleanup_obj(input_obj)
    for att in dir(inp):
        if hasattr(new_obj, att):
            if '__' not in att and not callable(getattr(new_obj, att)) and not callable(getattr(input_obj, att)):
                setattr(new_obj, att, getattr(inp, att))
    return new_obj


def set_obj_att_fm_dict(new_obj: object, input_obj: dict):
    for att in list(input_obj.keys()):
        if hasattr(new_obj, att):
            if '__' not in att and not callable(getattr(new_obj, att)):
                setattr(new_obj, att, input_obj[att])
    return new_obj


def cleanup_obj_dict(inp_dict: dict):
    tmp = {}
    for k in inp_dict.keys():
        # tmp[k] = cleanup_obj(inp_dict[k])
        tmp[k] = convert_obj_to_dict(inp_dict[k])
    return tmp


# os.replace() on Windows fails with PermissionError while another program (virus scanner,
# backup, indexer) has the target open. Such locks are short: try again a few times.
_REPLACE_ATTEMPTS = 5
_REPLACE_DELAY = 0.1    # seconds between attempts

# Read once at import: os.umask() can only be read by setting it (not thread safe later).
_UMASK = os.umask(0o022)
os.umask(_UMASK)


# Config files may hold passwords and tokens (B-0481): owner only, whatever the umask. Has no effect on Windows.
CFG_SECRET_MODE = 0o600


def write_file_atomic(path: str, write_fn, binary=True, mode=None):
    """ Writes a file via a temporary file in the same directory + os.replace().
    write_fn(file_obj) does the actual dump. If it raises (or PoPT dies while writing),
    the old file stays untouched; before, the target was truncated first and a failed
    dump left an empty or broken file. Exceptions are re-raised unchanged.
    The temporary name is random (mkstemp), not predictable. The file mode is `mode` if
    given (e.g. 0o600 for files with secrets), else the one of the existing file, else the
    one open() would give. """
    directory = os.path.dirname(path) or '.'
    fd, tmp_path = tempfile.mkstemp(prefix='.' + os.path.basename(path) + '.', suffix='.tmp', dir=directory)
    try:
        # text: UTF-8 on every system, not the locale (cp1252 on Windows, P9)
        with (os.fdopen(fd, 'wb') if binary else os.fdopen(fd, 'w', encoding='utf-8')) as file:
            write_fn(file)
            file.flush()
            os.fsync(file.fileno())
        # mkstemp creates the file with mode 0600
        if mode is None:
            try:
                mode = os.stat(path).st_mode & 0o777
            except FileNotFoundError:
                mode = 0o666 & ~_UMASK
        os.chmod(tmp_path, mode)
        _replace_with_retry(tmp_path, path)
    except BaseException:
        try:
            os.remove(tmp_path)
        except OSError:
            pass
        raise


def secure_cfg_files(data_path: str = None, extra=()) -> list:
    """ B-0481: config files written before R42 may be readable by every account (umask 002 -> 664). Sets the
    main config, port and station configs, the given extra names (runtime files), their .bad-* copies and all
    files of data/backup to CFG_SECRET_MODE when group or others have any access. Only POSIX; never raises.
    Returns the paths changed. """
    if os.name != 'posix':
        return []
    data_path = CFG_data_path if data_path is None else data_path
    pattern_names = ['popt_cfg.popt*', 'port*.popt*'] + [str(name) + '*' for name in extra]
    paths = []
    for pattern in pattern_names:
        paths += glob.glob(os.path.join(glob.escape(data_path), pattern))
    paths += glob.glob(os.path.join(glob.escape(data_path + CFG_usertxt_path), '*', 'stat*.popt*'))
    for root, _dirs, files in os.walk(os.path.join(data_path, 'backup')):
        paths += [os.path.join(root, name) for name in files]
    changed = []
    for path in sorted(set(paths)):
        try:
            st = os.lstat(path)
            if not stat.S_ISREG(st.st_mode) or not st.st_mode & 0o077:
                continue
            os.chmod(path, CFG_SECRET_MODE)
            changed.append(path)
        except OSError as ex:
            logger.warning(f"Config files: could not restrict {path} to owner only: {ex!r}")
    if changed:
        logger.warning(f"Config files: {len(changed)} were readable by others, now owner only (mode 600)")
    return changed


def _replace_with_retry(src: str, dst: str):
    """ os.replace(), repeated on PermissionError (see _REPLACE_ATTEMPTS). The last error is raised. """
    for attempt in range(1, _REPLACE_ATTEMPTS + 1):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt == _REPLACE_ATTEMPTS:
                raise
            logger.debug(f"save_to_file: {dst} locked, retry {attempt}/{_REPLACE_ATTEMPTS - 1}")
            time.sleep(_REPLACE_DELAY)


def save_to_pickle_file(filename: str, data):
    # Format unchanged (pickle protocol 2). The old file stays valid if dumping fails, so the
    # former "load the old file first and write it back on error" fallback is not needed.
    # Same exceptions handled as before; others still reach the caller (old file kept).
    # Returns False when the file was not written (CLEANUP>CONFIG-15 NIT).
    try:
        write_file_atomic(CFG_data_path + filename, lambda file: pickle.dump(data, file, 2), mode=CFG_SECRET_MODE)
    except (EOFError, TypeError) as e:
        logger.error(f"save_to_file Error: {filename}: {e!r} - old file kept")
        cfg_notices.add('cfg_note_not_written', CFG_data_path + filename, type(e).__name__,
                        throttle=('write', filename))       # L4: the user sees it
        return False
    return True


# what pickle.load raises for a damaged file (ImportError: a class of another version, raised on as before)
UNREADABLE_ERRORS = (pickle.UnpicklingError, EOFError, ValueError, TypeError, AttributeError, IndexError, KeyError)


def keep_bad_copy(path: str) -> str:
    """ Copy of an unreadable config file before a save replaces it: <file>.bad-<time>, owner only.
    Returns the name of the copy or a short reason why there is none. A file that stays unreadable (port and
    station files are not rewritten) is copied once: an existing copy with the same bytes is named instead. """
    target = '{}.bad-{}'.format(path, time.strftime('%Y%m%d-%H%M%S'))
    try:
        with open(path, 'rb') as file:
            raw = file.read()
        for old in sorted(glob.glob(glob.escape(path) + '.bad-*')):
            with open(old, 'rb') as file:
                if file.read() == raw:
                    return old
        # created owner only from the start, never through a link at the name (SECURITY>CONFIG-17 NIT)
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_BINARY', 0)
        fd = os.open(target, flags, CFG_SECRET_MODE)
        with os.fdopen(fd, 'wb') as file:
            file.write(raw)
    except OSError as ex:
        return f'not possible ({ex!r})'
    return target


def unreadable_cfg_file(path: str, err, what: str):
    """ A config file that exists but cannot be read: never a crash, never silently gone (old configs hunt,
    KOORDINATION>CONFIG-37). An empty file has nothing to rescue: a WARNING, no copy (CLEANUP>CONFIG-15). """
    try:
        if isinstance(err, EOFError) and os.path.getsize(path) == 0:
            logger.warning('{}: {} is empty, PoPT goes on without it'.format(what, path))
            cfg_notices.add('cfg_note_empty', path)        # L3: the user sees it
            return
    except OSError:
        pass                            # size unknown: report it like a damaged file
    copy = keep_bad_copy(path)
    logger.error('{}: {} cannot be read ({!r}), PoPT goes on without it; copy: {}'.format(what, path, err, copy))
    cfg_notices.add('cfg_note_unreadable', path, copy)      # L3: which file, where the copy is


def load_fm_pickle_file(filename: str):
    path = CFG_data_path + filename
    try:
        with open(path, 'rb') as inp:
            return pickle.load(inp)
    except FileNotFoundError:
        return ''
    except ImportError:
        logger.error(
            f"CFG: Falsche Version der CFG Datei. Bitte {CFG_data_path + filename} löschen und PoPT neu starten!")
        raise
    except UNREADABLE_ERRORS as ex:
        unreadable_cfg_file(path, ex, 'CFG')
        return ''

def save_to_json_file(filename: str, data):
    # atomic, see save_to_pickle_file: the old file stays valid if dumping fails
    try:
        write_file_atomic(CFG_data_path + filename, lambda file: json.dump(data, file), binary=False,
                          mode=CFG_SECRET_MODE)
    except Exception as e:
        logger.error(f"save_to_file Error: {filename}: {e!r} - old file kept")
        raise e


def load_fm_json_file(filename: str):
    try:
        with open(CFG_data_path + filename, 'rb') as inp:
            return json.load(inp)
    except (FileNotFoundError, EOFError):
        return ''
    except ImportError:
        logger.error(
            f"CFG: Falsche Version der CFG Datei. Bitte {CFG_data_path + filename} löschen und PoPT neu starten!")
        raise



def get_all_stat_CFGs():
    stat_cfg_path = CFG_data_path + CFG_usertxt_path
    stat_cfg = [x[0] for x in os.walk(stat_cfg_path)]
    ret = {}

    if len(stat_cfg) > 1:
        stat_cfg = stat_cfg[1:]
        for folder in stat_cfg:
            call = folder.split('/')[-1]
            # print(folder + '/stat' + call + '.popt')
            try:
                with open(folder + '/stat' + call + '.popt', 'rb') as inp:
                    ret[call] = pickle.load(inp)
            except FileNotFoundError:
                pass                    # a folder without station file (user data only)
            except ImportError:
                logger.error(
                    f"Station CFG: Falsche Version der CFG Datei. Bitte {folder + '/stat' + call + '.popt'} löschen und PoPT neu starten!")
                raise
            except UNREADABLE_ERRORS as ex:
                unreadable_cfg_file(folder + '/stat' + call + '.popt', ex, 'Station CFG')
            """
            with open(f'{call}_stat.json', 'w') as save_file:
                json.dump(ret[call], save_file)
            """

    return ret


def save_station_CFG_to_file(conf: dict):
    if not conf:
        return False
    if not is_safe_call_dirname(conf.get('stat_parm_Call', '')):
        return False
    if conf.get('stat_parm_Call', '') == getNew_station_cfg().get('stat_parm_Call', ''):
        return False

    exist_userpath(conf.get('stat_parm_Call', ''))
    file = '{1}{0}/stat{0}.popt'.format(conf.get('stat_parm_Call', ''), CFG_usertxt_path)

    return save_to_pickle_file(file, conf)


def del_user_data(call: str):
    if not call:
        return False
    user_dir = '{0}{1}{2}'.format(CFG_data_path, CFG_usertxt_path, call)
    if os.path.exists(user_dir):
        files = [x[2] for x in os.walk(user_dir)][0]
        for f in files:
            f_dest = '{0}{1}{2}/{3}'.format(CFG_data_path, CFG_usertxt_path, call, f)
            if os.path.exists(f_dest):
                os.remove(f_dest)
        os.rmdir(user_dir)
        return True
    return False


def exist_userpath(usercall: str):
    if not os.path.exists(CFG_data_path + CFG_usertxt_path + usercall):
        # print(CFG_data_path + CFG_usertxt_path + usercall)
        os.makedirs(CFG_data_path + CFG_usertxt_path + usercall)
        return False
    return True

def exist_awthemes_path():
    if os.path.exists(STYLES_AWTHEMES_PATH):
        return True
    return False

def _make_missing_dir(path: str, log=None):
    """ Create a missing directory: expected on the first start or after an update, so INFO (LOGS>CONFIG-9);
    a failing makedirs raises as before. """
    os.makedirs(path)
    (log or logger).info(f'Directory {path} created (was missing)')


def init_dir_struct():
    first_setup = False
    if not os.path.exists(CFG_data_path):
        _make_missing_dir(CFG_data_path)
        first_setup = True
    if not os.path.exists(CFG_data_path + CFG_usertxt_path):
        _make_missing_dir(CFG_data_path + CFG_usertxt_path)
        first_setup = True
    # File Transfer
    if not os.path.exists(CFG_ft_downloads):
        _make_missing_dir(CFG_ft_downloads)
    # Logging
    if not os.path.exists(CFG_logging_path):
        _make_missing_dir(CFG_logging_path)
    return first_setup

def init_bbs_dir():
    if not os.path.exists(CFG_bbs_data_path):
        _make_missing_dir(CFG_bbs_data_path, BBS_LOG)
    if not os.path.exists(CFG_bbs_import_path):
        _make_missing_dir(CFG_bbs_import_path, BBS_LOG)

###############################
# Port CFGs
"""
def load_port_cfg_fm_file(port_id: int):
    file = CFG_data_path + f'port{port_id}.popt'
    try:
        with open(file, 'rb') as inp:
            return pickle.load(inp)
            # port_cfg = set_obj_att(D, port_cfg)
    except (FileNotFoundError, EOFError):
        return
    except ImportError:
        logger.error(
            f"Port CFG: Falsche Version der CFG Datei. Bitte {file} löschen und PoPT neu starten!")
        raise
"""

def load_all_port_cfg_fm_file():
    ret = {}
    for port_id in list(range(MAX_PORTS)):
        file = CFG_data_path + f'port{port_id}.popt'
        try:
            with open(file, 'rb') as inp:
                ret[port_id] = pickle.load(inp)
        except FileNotFoundError:
            pass                        # port not configured
        except ImportError:
            logger.error(
                f"Port CFG: Falsche Version der CFG Datei. Bitte {file} löschen und PoPT neu starten!")
            raise
        except UNREADABLE_ERRORS as ex:
            unreadable_cfg_file(file, ex, 'Port CFG')
        """
        with open(f'{port_id}_port.json', 'w') as save_file:
            json.dump(ret[port_id], save_file)
        """
    return ret

def save_all_port_cfg_to_file(configs: dict):
    if not configs:
        return False

    for port_id, cfg in configs.items():
        if any((not 0 <= port_id < MAX_PORTS,
                 cfg.get('parm_PortNr', -1) != port_id)):
            continue
        file = f'port{port_id}.popt'
        save_to_pickle_file(file, cfg)
    return True

def del_port_data(port_id):
    port_file = '{0}port{1}.popt'.format(CFG_data_path, port_id)
    if os.path.exists(port_file):
        os.remove(port_file)
