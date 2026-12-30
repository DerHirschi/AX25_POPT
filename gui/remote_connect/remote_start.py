"""
Remote GUI (R71, N183): `PoPT.py --remote` - first the connect dialog, then the main window on the network client,
without a core of this process (popt_handler None, SECURITY-449).

- Runs next to a local PoPT: no instance lock, nothing written to the local PoPT's configuration (the window's
  state goes over the mirror to the station; its end saves with save_cfg=False), only its own remote_gui.json.
- The network client is DEV-Web's (core/ui_port/net/client.NetClient, interface GUI>WEB-11). A version without it
  says so and starts nothing.
- Cancel in the dialog: nothing is started, exit code 0.
- N200: the start choice (start_choice.py) hands in the login it got (got=); the window's menu "end the remote
  session and start locally" (back_local) ends with core/restart.RESTART_RC, and PoPT.py starts again with
  --start-local - the same way as a restart (Windows, exe, service).
"""
import tkinter as tk
from tkinter import messagebox

from cfg.logger_config import logger
from gui.remote_connect import connect_dialog
from gui.xft_emoji_guard import apply as xft_guard
from gui.remote_connect.connect_model import ProfileStore
from gui.popt_logo import set_window_icon
from gui.remote_connect.remote_boot import RemoteBoot
from gui.remote_connect.session import RemoteSession

RC_OK = 0
RC_NO_CLIENT = 3
RC_BACK_LOCAL = 4               # N200: = core/restart.RESTART_RC (a test keeps them equal): PoPT.py starts again
_BACK_LOCAL = []                # N200: set by back_local() in the remote window
LOCAL_CHECK = [lambda: '']      # N200: PID text of a local PoPT on this data directory, '' none (set by PoPT.py)


def local_runs() -> bool:
    """ a local station runs (PoPT.py asks the instance lock; the GUI does not import the core, S2) """
    try:
        return bool(LOCAL_CHECK[0]())
    except OSError:
        return True             # unknown: never start a second local PoPT


def back_local():
    """ N200: the remote window ends and PoPT starts this station (its caller closes the window) """
    _BACK_LOCAL[:] = [True]


def net_factory():
    """ DEV-Web's NetClient class - NetClient(host, port, tls, pin) -, or None in a version without it """
    try:
        from core.ui_port.net.client import NetClient
    except ImportError:
        return None
    return NetClient


def tr_of_config():
    from cfg.popt_config import POPT_CFG
    from fnc.str_fnc import get_strTab
    lang = POPT_CFG.get_guiCFG_language()
    return lambda key: get_strTab(key, lang)


def ask_login(factory, tr, store):
    """ the connect dialog on a root of its own (hidden) -> (client, info, profile), or None when cancelled """
    xft_guard()                 # R53: old libXft and colour emoji end the process at the first Tk root
    root = tk.Tk()
    root.withdraw()
    set_window_icon(root, default=True)     # PRIO 136: the logo in its dialogs and boxes
    got = []

    def connected(client, info, profile):
        got.append((client, info, profile))
        root.quit()

    connect_dialog.open_dialog(root, tr, store, factory=factory, on_connected=connected, on_cancel=root.quit)
    try:
        root.mainloop()
    finally:
        connect_dialog._OPEN = None
        root.destroy()
    return got[0] if got else None


def no_client(tr):
    """ this version has no network client yet: said in a box, logged """
    logger.error('Remote GUI: this PoPT has no network client (core/ui_port/net/client.py), nothing started')
    xft_guard()                 # R53: old libXft and colour emoji end the process at the first Tk root
    root = tk.Tk()
    root.withdraw()
    set_window_icon(root, default=True)     # PRIO 136: the logo in its dialogs and boxes
    try:
        messagebox.showerror(tr('rcon_title'), tr('rcon_no_client'), parent=root)
    finally:
        try:
            root.update_idletasks()     # R83 Mac: an event round before destroy (Tk 9 aqua, showRootWindow)
        except tk.TclError:
            pass
        root.destroy()


def run_remote(factory=None, tr=None, store=None, ask=ask_login, window=None, got=None) -> int:
    """ the whole remote start; returns the exit code. got: a login of the start choice (client, info, profile) """
    tr = tr or tr_of_config()
    factory = factory or net_factory()
    if factory is None:
        no_client(tr)
        return RC_NO_CLIENT
    if store is None:
        store = ProfileStore()
        store.load()
    got = got if got is not None else ask(factory, tr, store)
    if got is None:
        logger.info('Remote GUI: not connected, nothing started')
        return RC_OK
    client, info, profile = got
    session = RemoteSession(client, profile, info)
    if window is None:
        from gui.guiMain.guiMain import PoPT_GUI_Main
        window = PoPT_GUI_Main
    logger.info(f"Remote GUI: logged in as {session.role}, starting the window")
    _BACK_LOCAL[:] = []
    try:
        window(None, core_boot=RemoteBoot(session, factory=factory))      # SECURITY-449: no popt_handler
    finally:
        if session.state != 'closed':
            session.close()                 # the window ended without its own close: log out in any case
    if _BACK_LOCAL:
        logger.info('Remote GUI: remote session ended, starting this station')
        return RC_BACK_LOCAL
    return RC_OK
