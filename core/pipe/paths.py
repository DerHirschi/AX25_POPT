"""
Path rule of the pipe files (PRIO 60 S9 / D1, rule SECURITY>CORE-11).

Every pipe has its folder data/pipe/<id>/ (id = config key '<port>-<own call>', only [A-Za-z0-9_-]).
- A relative TX/RX name lies in that folder ('tx.txt', 'in/rx.txt'). Written from the PoPT folder
  ('data/pipe/<id>/tx.txt') it means the same.
- Old settings: an absolute path outside data/ - or a relative one whose file exists in the PoPT folder outside
  data/ - is still used, with a WARNING once per pipe and start (move the files to data/pipe/<id>/). Old means:
  stored so in the config file when PoPT started (note_start); every way that stores a pipe (cfg.set/patch/
  set_many from the net, pipe.save/attach, the station dialog) refuses a NEW path outside the folder
  (check_cfg, CORE-264 / E13.88) - a value written later can never become 'old'.
- Never: anything else under data/ (popt_cfg.popt, the user DB, security/ ...), '..', NUL, a symlink that leads
  out of the pipe folder.
The files are opened with O_NOFOLLOW where the system has it; new RX files get 0600, the folder 0700.
Tk-free, Python >= 3.8.
"""
import os
import re

from cfg.constant import CFG_data_path
from fnc.path_fnc import bad_parts, inside

PIPE_SUBDIR = 'pipe'
_ID_RE = re.compile(r'^[A-Za-z0-9_-]{1,64}\Z')
O_NOFOLLOW = getattr(os, 'O_NOFOLLOW', 0)


class PipePathError(ValueError):
    """ a path the rule refuses; str() is the reason for the log/status (without the path) """


def pipe_id_ok(pipe_id) -> bool:
    return bool(_ID_RE.match(str(pipe_id or '')))


def pipe_dir(pipe_id, data_path: str = CFG_data_path) -> str:
    if not pipe_id:
        raise PipePathError('own call missing (no pipe folder)')
    if not pipe_id_ok(pipe_id):
        raise PipePathError('pipe id not usable as a folder name')
    return os.path.join(str(data_path), PIPE_SUBDIR, str(pipe_id))


def resolve(path, pipe_id, data_path: str = CFG_data_path) -> tuple:
    """ -> (path to use, old: bool). '' stays ''. old = outside data/pipe/<id>/, allowed for old settings.
    PipePathError when the rule refuses it. """
    text = str(path or '')
    if not text:
        return '', False
    base = pipe_dir(pipe_id, data_path)
    if bad_parts(text):
        raise PipePathError("'..', NUL or an empty name in the path")
    if not os.path.isabs(text):
        from_popt = os.path.abspath(text)
        if inside(base, from_popt):
            return from_popt, False                     # 'data/pipe/<id>/tx.txt' from the PoPT folder
        if inside(data_path, from_popt):
            raise PipePathError('a PoPT data file outside data/pipe/<id>/')
        if os.path.isfile(from_popt):
            return from_popt, True                      # old relative setting, the file is there
        full = os.path.join(base, text)
        if not inside(base, full):
            raise PipePathError('the path leads out of the pipe folder')
        return full, False
    if inside(base, text):
        return text, False
    if inside(data_path, text) or inside(data_path, os.path.dirname(text) or text):
        raise PipePathError('a PoPT data file outside data/pipe/<id>/')
    return text, True


# ---------------------------------------------------------------------------- CORE-264 (E13.88): new paths
PATH_FIELDS = ('pipe_parm_pipe_tx', 'pipe_parm_pipe_rx')
NEW_OUTSIDE = 'a new path outside data/pipe/<id>/ (only a path stored before the start stays)'
_AT_START = {}              # (pipe id, field) -> the path as the stored config had it when PoPT started
_started = []               # [True] once note_start ran


def note_start(pipe_cfgs) -> None:
    """ once per process, right after the config file is loaded: the paths stored then are the 'old settings' """
    if _started:
        return
    _started.append(True)
    for key, cfg in dict(pipe_cfgs or {}).items():
        if isinstance(cfg, dict):
            for field in PATH_FIELDS:
                value = cfg.get(field)
                if isinstance(value, str) and value:
                    _AT_START[(str(key), field)] = value


def stored_at_start(pipe_id, field, value) -> bool:
    return bool(value) and _AT_START.get((str(pipe_id), field)) == str(value)


def check_cfg(cfg, pipe_id, data_path: str = CFG_data_path) -> list:
    """ [(field, reason)] for the TX/RX paths of one pipe config before it is stored: what resolve refuses, and a
    path outside data/pipe/<id>/ that is not the one stored at the start (symlinks resolved, realpath). For every
    backend: a path stored beside a tcp/serial backend would else be 'old' after the next start and used once the
    backend is switched to file. Empty paths are fine. Never raises """
    if not isinstance(cfg, dict):
        return []
    out = []
    for field in PATH_FIELDS:
        value = cfg.get(field)
        if not value:
            continue
        if not isinstance(value, str):
            out.append((field, 'not a text'))
            continue
        try:
            _path, old = resolve(value, pipe_id, data_path)
        except PipePathError as ex:
            out.append((field, str(ex)))
            continue
        except (OSError, ValueError, TypeError) as ex:
            out.append((field, f'not readable ({type(ex).__name__})'))
            continue
        if old and not stored_at_start(pipe_id, field, value):
            out.append((field, NEW_OUTSIDE))
    return out


def check_area(pipe_cfgs, data_path: str = CFG_data_path) -> list:
    """ [(key, field, reason)] for a whole pipe_cfgs area (cfg.set/patch/set_many) """
    out = []
    for key, cfg in dict(pipe_cfgs or {}).items() if isinstance(pipe_cfgs, dict) else ():
        out += [(str(key), field, reason) for field, reason in check_cfg(cfg, key, data_path)]
    return out


def area_refusal(pipe_cfgs, data_path: str = CFG_data_path) -> str:
    """ '' or why a whole pipe_cfgs value cannot be stored (CORE-264/266: cfg.set/patch/set_many, --set-cfg, PRP
    SET_CONFIG, Main_CFG.set_CFG_by_key). The pipe key, the field and the reason, never the path. A rule that
    cannot run refuses (fail closed). Never raises """
    try:
        bad = check_area(pipe_cfgs, data_path)
        if not bad:
            # E13.102: the limits of cfg/pipe_cfg (numbers in range, texts not too long) - before only clamped
            from cfg.pipe_cfg import limit_problems
            bad = [(str(key), field, reason) for key, cfg in dict(pipe_cfgs or {}).items()
                   for field, reason in limit_problems(cfg)] if isinstance(pipe_cfgs, dict) else []
    except Exception as ex:     # noqa: BLE001  the rule could not run: nothing is stored
        return f'pipe paths not checked ({type(ex).__name__})'
    if not bad:
        return ''
    key, field, reason = bad[0]
    more = f' (+{len(bad) - 1})' if len(bad) > 1 else ''
    return f'pipe {key[:64]} {field}: {reason}{more}'
