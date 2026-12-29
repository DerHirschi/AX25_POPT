"""
PRIO 170 (user 29.12., KOORDINATION>CORE-192, CORE>GUI-53): the DX alarm switch is the station's, in the core
(mh_cfg.parm_dx_alarm_on, DEV-Core 97e211a64) - before, it was only the local GUI's (gui_cfg_dx_alarm): without a GUI
there was no switch, and off in the GUI the core still started the DX mode on an alarm.

* read(owner): the value of the config area mh_cfg over the main window's mirror - locally and in the remote GUI
  alike (mh.alarm_cfg is local only); None when it cannot be read (the caller keeps what it shows).
* write(owner, on): locally mh.set_alarm_cfg (applies it to the MH list at once, admin); in the remote GUI, where
  mh.set_alarm_cfg is local only, the area over cfg.set (CfgMirror.set: base version, the core checks and applies
  it). -> True when it went out; a refusal comes back as the next read.
gui_cfg_dx_alarm is no longer written: the core takes it once when its key is missing (migration).
Tk-free.
"""
from collections.abc import Mapping
from typing import Optional

from cfg.logger_config import logger
from gui.guiMain.ui_access import client_of, core_call, mirror_of

KEY = 'parm_dx_alarm_on'
AREA = 'mh_cfg'


def _area(owner) -> Optional[Mapping]:
    try:
        value = mirror_of(owner).get_CFG_MH()
    except Exception as ex:     # noqa: BLE001 - no copy yet (remote GUI before its first read), refused
        logger.debug(f'DX alarm switch: mh_cfg not read ({type(ex).__name__})')
        return None
    return value if isinstance(value, Mapping) else None


def read(owner) -> Optional[bool]:
    """ the station's switch; on when the area has no key yet (the core's factory value) """
    area = _area(owner)
    if area is None:
        return None
    return bool(area.get(KEY, True))


def _remote(owner) -> bool:
    return getattr(client_of(owner), 'origin', 'local') != 'local'


def write(owner, on: bool) -> bool:
    on = bool(on)
    if not _remote(owner):
        return bool(core_call(owner, 'mh.set_alarm_cfg', cfg={KEY: on}))
    area = _area(owner)
    if area is None:
        return False
    from core.ui_port.plain import thaw
    new = thaw(area)
    new[KEY] = on
    try:
        return bool(mirror_of(owner).set(AREA, new))
    except Exception as ex:     # noqa: BLE001 - MirrorWriteError / refused (not admin): the switch goes back
        logger.warning(f'DX alarm switch: not sent ({type(ex).__name__}: {ex})')
        return False
