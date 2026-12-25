"""
S2 facade of the beacons (scheduler, core/ui_port/REGISTRIEREN.md): after the beacon settings are stored, the
running beacon tasks are built again from the config (gui/settings/guiBeaconSettings.py: reinit_beacon_task;
CONFIG>KOORDINATION-140 C 8).

    beacon.reinit   command, admin: PoPTCore.reinit_beacon_task() in the core tasker (the scheduler is not
                    thread safe, so not slow; it only rebuilds its task list)

    beacon.files          query, admin (R58, KOORDINATION>CONFIG-87 C2): the names of the regular files directly in
                          data/beacon of the core's computer, sorted, at most MAX_FILES (the beacon page's list;
                          before, a file dialog showed the GUI's own computer)
    beacon.file_preview   query, admin, name: {'text': the first PREVIEW_CHARS characters of the file, 'inside':
                          the name is a file of data/beacon, 'problem': '' or why it is not shown} - only a file
                          inside data/beacon (L6: what the beacon may send;
                          before, the page previewed any typed path)

local_only (S3: DEV-Security). Tk-free, Python >= 3.8.
"""
import os

from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import query

MAX_FILES = 500
PREVIEW_CHARS = 256
PREVIEW_BYTES = 4096


@command('beacon.reinit', role='admin', local_only=True, key='')
def _reinit(core):
    """ rebuild the beacon tasks of the scheduler from the stored beacon config """
    reinit = getattr(core, 'reinit_beacon_task', None)
    if not callable(reinit):
        raise JobFailed('no scheduler')
    reinit()


def _beacon_dir() -> str:
    from schedule.tasks.BeaconTask import BEACON_DIR
    return os.path.realpath(BEACON_DIR)


def beacon_files() -> list:
    """ regular files directly in data/beacon (no folders, no link leading out of it) """
    base = _beacon_dir()
    try:
        entries = sorted(os.listdir(base))
    except OSError:
        return []                                   # no folder yet: nothing to choose (a query creates nothing)
    names = []
    for name in entries:
        path = os.path.realpath(os.path.join(base, name))
        if os.path.dirname(path) == base and os.path.isfile(path):
            names.append(name)
        if len(names) >= MAX_FILES:
            break
    return names


def file_preview(name: str) -> dict:
    """ the start of a beacon file inside data/beacon, else the reason it is not shown """
    from schedule.tasks.BeaconTask import beacon_file_name, resolve_beacon_file
    name = str(name or '').strip()
    if not name:
        return {'text': '', 'inside': False, 'problem': ''}
    stored, problem = beacon_file_name(name)
    path = resolve_beacon_file(stored)[0] if stored is not None else None
    base = _beacon_dir()
    if path is None or not _inside(os.path.realpath(path), base):
        return {'text': '', 'inside': False, 'problem': problem or 'outside data/beacon'}
    if not os.path.isfile(path):               # a folder, a FIFO (open() would block the worker), nothing yet
        return {'text': '', 'inside': True, 'problem': 'not a file'}
    try:
        with open(path, 'rb') as handle:
            raw = handle.read(PREVIEW_BYTES)
    except OSError as ex:
        return {'text': '', 'inside': True, 'problem': type(ex).__name__}
    return {'text': raw.decode('utf-8', 'ignore')[:PREVIEW_CHARS], 'inside': True, 'problem': ''}


def _inside(path: str, base: str) -> bool:
    try:
        return os.path.commonpath([path, base]) == base
    except ValueError:                  # other drive (Windows)
        return False


@query('beacon.files', role='admin', local_only=True, args={})
def _files(core):
    """ the names of the files in data/beacon (sorted, at most MAX_FILES) """
    return beacon_files()


@query('beacon.file_preview', role='admin', local_only=True, args={'name': str})
def _file_preview(core, name):
    """ {'text', 'inside', 'problem'}: the start of a file inside data/beacon """
    return file_preview(name)
