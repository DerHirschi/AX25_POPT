"""
Fern-GUI S2 (R56): how a settings tab reads the running core - queries and commands of the facade over the main
window's client (gui/guiMain/ui_access.py), never the core handler itself.

    core_link.query(win, 'converse.state')          a copy of plain data, None without client or answer
    core_link.snapshot(win, 'ports')                a snapshot, read again only when its version changed
    core_link.call(win, 'beacon.reinit')            a command; the job id, 0 if not sent
    core_link.call_then(win, 'port.delete', done, port_id=3)    done(ok, error) when the core answered

win is the settings window or a tab's window (anything with get_root_gui(), or the main window itself). Commands
that need the new config of a save go with the save instead: tx.call(...) in the cfg_tx block (cfg_write.py).
Tk-free.
"""
from cfg.logger_config import logger
from gui.guiMain import ui_access


def owner_of(win):
    """ the object whose client carries the facade: win itself if it has one, else its main window """
    if win is None or ui_access.client_of(win) is not None:
        return win
    get_root = getattr(win, 'get_root_gui', None)
    root = get_root() if callable(get_root) else None
    return root if root is not None else win


def connected(win) -> bool:
    """ a client to the core is there (False: tests and windows without the main window) """
    owner = owner_of(win)
    return owner is not None and ui_access.client_of(owner) is not None


def query(win, name: str, /, **args):
    owner = owner_of(win)
    return ui_access.core_query(owner, name, **args) if owner is not None else None


def snapshot(win, name: str):
    owner = owner_of(win)
    return ui_access.snapshot(owner, name) if owner is not None else None


def call(win, name: str, /, **args) -> int:
    """ the job id; 0 without a client (a window without the main window: nothing runs that it could act on, so
    only a debug line) or when the core refused it (logged by ui_access) """
    if not connected(win):
        logger.debug(f"Settings: command {name!r} not sent, no connection to the core")
        return 0
    return ui_access.core_call(owner_of(win), name, **args)


def call_then(win, name: str, done, /, **args) -> int:
    """ call, and done(ok, error) in the Tk thread when the core answered (0: not sent, done is not called) """
    if not connected(win):
        logger.debug(f"Settings: command {name!r} not sent, no connection to the core")
        return 0
    return ui_access.core_call_then(owner_of(win), name, done, **args)
