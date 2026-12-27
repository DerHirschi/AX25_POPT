"""
Path rule of the pipe files (PRIO 60 S9 / D1, rule SECURITY>CORE-11).

Every pipe has its folder data/pipe/<id>/ (id = config key '<port>-<own call>', only [A-Za-z0-9_-]).
- A relative TX/RX name lies in that folder ('tx.txt', 'in/rx.txt'). Written from the PoPT folder
  ('data/pipe/<id>/tx.txt') it means the same.
- Old settings: an absolute path outside data/ - or a relative one whose file exists in the PoPT folder outside
  data/ - is still used, with a WARNING once per pipe and start (move the files to data/pipe/<id>/).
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
