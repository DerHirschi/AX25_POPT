"""
SD card protection mode (PRIO 164 S2, DEV-Core/planung/SKIZZE_P164_SD_SCHONUNG.md section 4; KOORDINATION>CORE-233,
the user's decisions: auto mode, the most protection from the factory, the intervals adjustable, BBS forward paths
kept 3650 days, adjustable). Tk-free; cfg must not import core.

Config key 'sd_mode_cfg' (main config, local only: it is about the disk of this computer):
    mode               'auto' (factory) | 'on' | 'off'
    checkpoint_idle_s  SQLite WAL checkpoint after this much quiet while new frames wait (normal: NORMAL value)
    stat_flush_s       statistics / connect history / peer params / WX rows kept in RAM, written as one block
    autosave_min       MH, User-DB, APRS state, config written at most this often (only what changed, S4)
    notify_beat_s      the uptime beat file of the notifications
    fwd_paths_days     BBS forward paths not seen for this long fall out in the night job (always, not only SD;
                       S6, DEV-BBS / night job)
The SD values apply only while the mode is active; else NORMAL (today's behaviour) - effective(name).

Detection for 'auto' (Linux only, any error: off), once at the start (init):
    1. /sys/firmware/devicetree/base/model names a Raspberry Pi, or
    2. the block device of the data directory (st_dev -> /sys/dev/block/<maj>:<min>, up to the disk) is mmcblk*,
       or it does not rotate and is removable (an USB stick).
The price (section 6): a power cut loses at most stat_flush_s of statistics and autosave_min of MH / User-DB; the
database never becomes inconsistent (WAL and atomic files stay). A clean end writes everything as today.
"""
import os
import threading

CFG_KEY = 'sd_mode_cfg'
MODES = ('auto', 'on', 'off')

DEFAULTS = {
    'mode': 'auto',
    'checkpoint_idle_s': 600,
    'stat_flush_s': 600,
    'autosave_min': 240,
    'notify_beat_s': 1800,
    'fwd_paths_days': 3650,
}
LIMITS = {
    'checkpoint_idle_s': (30, 3600),
    'stat_flush_s': (60, 3600),
    'autosave_min': (10, 1440),
    'notify_beat_s': (600, 7200),
    'fwd_paths_days': (30, 3650),
}
# today's behaviour without the mode (autosave_min None: the GUI's param_autosave stays the value)
NORMAL = {
    'checkpoint_idle_s': 30,
    'stat_flush_s': 60,
    'autosave_min': None,
    'notify_beat_s': 600,
}
ALWAYS = ('fwd_paths_days',)        # applies with and without the mode

SYS_ROOT = '/'                      # tests point it at a fake tree


def getNew_sd_mode_cfg() -> dict:
    return dict(DEFAULTS)


def normalize_sd_mode_cfg(raw) -> dict:
    """ config value -> a new dict: mode one of MODES, numbers clamped (wrong type: default), unknown keys dropped """
    raw = raw if isinstance(raw, dict) else {}
    result = getNew_sd_mode_cfg()
    if raw.get('mode') in MODES:
        result['mode'] = raw['mode']
    for key, (low, high) in LIMITS.items():
        value = raw.get(key)
        if isinstance(value, int) and not isinstance(value, bool):
            result[key] = min(high, max(low, value))
    return result


# ------------------------------------------------------------------ detection
def _read(path: str) -> str:
    try:
        with open(path, 'rb') as f:
            return f.read(256).decode('utf-8', 'replace').replace('\x00', '').strip()
    except OSError:
        return ''


def _sys(root: str, *parts) -> str:
    return os.path.join(root, *parts)


def _block_dir(data_dir: str, root: str):
    """ /sys/dev/block/<maj>:<min> of the data directory's device, resolved (None if unknown) """
    try:
        dev = os.stat(data_dir).st_dev
    except OSError:
        return None
    link = _sys(root, 'sys', 'dev', 'block', f'{os.major(dev)}:{os.minor(dev)}')
    try:
        return os.path.realpath(link) if os.path.exists(link) else None
    except OSError:
        return None


def _disk_of(block: str, root: str):
    """ the disk directory of a partition (its parent when it has a 'partition' file), else the block itself """
    if block is None:
        return None
    if os.path.exists(os.path.join(block, 'partition')):
        parent = os.path.dirname(block)
        if os.path.exists(os.path.join(parent, 'queue')):
            return parent
    return block


def detect(data_dir: str, root: str = None) -> tuple:
    """ (sd, reason): the data directory is on an SD card / USB stick or the computer is a Raspberry Pi.
    reason a short English text for the log and the status ('Raspberry Pi', 'mmcblk0', 'removable sdb', '...');
    never raises: anything unknown is (False, 'unknown') """
    root = SYS_ROOT if root is None else root
    try:
        model = _read(_sys(root, 'sys', 'firmware', 'devicetree', 'base', 'model'))
        if 'raspberry pi' in model.lower():
            return True, 'Raspberry Pi'
        disk = _disk_of(_block_dir(data_dir, root), root)
        if disk is None:
            return False, 'unknown'
        name = os.path.basename(disk)
        if name.startswith('mmcblk'):
            return True, name
        rotational = _read(os.path.join(disk, 'queue', 'rotational'))
        removable = _read(os.path.join(disk, 'removable'))
        if rotational == '0' and removable == '1':
            return True, f'removable {name}'
        return False, name
    except Exception:       # noqa: BLE001 - a detection never stops the start: the mode stays off
        return False, 'unknown'


# ------------------------------------------------------------------ the state of this start
_lock = threading.Lock()
_state = {'mode': 'auto', 'active': False, 'reason': 'not started', 'values': dict(DEFAULTS)}


def init(cfg_value, data_dir: str, root: str = None) -> dict:
    """ once at the start (and after the setting changed): the mode, whether it is active and why """
    value = normalize_sd_mode_cfg(cfg_value)
    mode = value['mode']
    if mode == 'on':
        active, reason = True, 'on'
    elif mode == 'off':
        active, reason = False, 'off'
    else:
        active, reason = detect(data_dir, root)
        reason = f'auto: {reason}'
    with _lock:
        _state.update(mode=mode, active=bool(active), reason=reason, values=value)
    return state()


def state() -> dict:
    """ {'mode', 'active', 'reason'} - for the log, the status query and the settings line """
    with _lock:
        return {'mode': _state['mode'], 'active': _state['active'], 'reason': _state['reason']}


def active() -> bool:
    with _lock:
        return _state['active']


def effective(name: str):
    """ the value of name now: the setting while the mode is active (or for an ALWAYS key), else NORMAL """
    if name not in DEFAULTS or name == 'mode':
        raise KeyError(name)
    with _lock:
        if name in ALWAYS or _state['active']:
            return _state['values'].get(name, DEFAULTS[name])
        return NORMAL[name]
