"""
PRIO 98 (KOORDINATION order R70 a): settings that name a file, folder, device or program over the network.
With a remote GUI they are those of the core's computer: the file dialog and the serial port list of this computer
would offer the wrong ones, and the core takes such a field from the net only with its switch 'remote system'
(core_only, SECURITY>CORE-72: cfg/schema LOCAL_FIELDS of program, file and device areas, TLS files).

    if remote_fields.refuse_picker(win):        # at the start of a "..." button: over the net it says why, True
        return
    ports, remote = remote_fields.serial_ports(win)     # this computer's ports; over the net the usual names

Locally nothing changes. Tk thread (messagebox); the rest Tk-free.
"""
from cfg.logger_config import logger
from gui.settings import core_link

PICKER_KEY = 'cfg_remote_system'    # "path on the core's computer - only with system access"
PORTS_KEY = 'cfg_remote_ports'      # "serial ports of the core's computer cannot be listed here"
DEFAULT_PORTS = ('/dev/ttyUSB0', '/dev/ttyACM0', 'COM3', 'COM4')


def remote(win) -> bool:
    try:
        return core_link.remote(win)
    except Exception as ex:     # noqa: BLE001 - a half built window: as before (local)
        logger.debug(f'Settings: remote not decidable: {ex!r}')
        return False


def remote_gui(owner) -> bool:
    """ the GUI is a network client of the core (its config mirror is remote, PRIO 172). Here, not in speech_block:
        a page that imports it does not take over the speech block's commands (test_settings_remote_pages) """
    try:
        from gui.guiMain.ui_access import mirror_of
        return getattr(mirror_of(owner), 'remote', False) is True
    except Exception:           # noqa: BLE001  no main window / mirror (tests): this computer
        return False


def text(key: str) -> str:
    from cfg.popt_config import POPT_CFG     # the GUI's own language (a GUI area)
    from fnc.str_fnc import get_strTab
    return get_strTab(key, POPT_CFG.get_guiCFG_language())


def refuse_picker(win, parent=None) -> bool:
    """ over the net: no file dialog of this computer for a path of the core's computer - the reason, True """
    if not remote(win):
        return False
    from tkinter import messagebox, TclError
    try:
        messagebox.showinfo(title=text('cfg_sec_remote_system'), message=text(PICKER_KEY), parent=parent or win)
    except TclError:
        pass                    # closed meanwhile
    return True


def serial_ports(win) -> tuple:
    """ (port names, remote): locally the serial ports of this computer (the usual names if none); over the net the
        usual names only - this computer's ports are not the core's """
    if remote(win):
        return list(DEFAULT_PORTS), True
    try:
        import serial.tools.list_ports
        ports = [p.device for p in serial.tools.list_ports.comports()]
    except (OSError, ImportError) as ex:
        # W-P2 (R82, Windows): comports() raised PermissionError [WinError 5] - the station settings window broke
        # off in __init__ (guiStationSettings). The usual names, said once
        global _PORTS_FAILED
        if not _PORTS_FAILED:
            _PORTS_FAILED = True
            logger.warning(f'Settings: serial ports not listed, the usual names shown: {ex!r}')
        return list(DEFAULT_PORTS), False
    return (ports or list(DEFAULT_PORTS)), False


_PORTS_FAILED = False


__all__ = ['remote', 'refuse_picker', 'serial_ports', 'DEFAULT_PORTS', 'PICKER_KEY', 'PORTS_KEY']
