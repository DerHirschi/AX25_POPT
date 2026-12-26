"""
Fern-GUI S2 (R56): how a settings tab reads the running core - queries and commands of the facade over the main
window's client (gui/guiMain/ui_access.py), never the core handler itself.

    core_link.query(win, 'converse.state')          a copy of plain data, None without client or answer
    core_link.snapshot(win, 'ports')                a snapshot, read again only when its version changed
    core_link.call(win, 'beacon.reinit')            a command; the job id, 0 if not sent
    core_link.call_then(win, 'port.delete', done, port_id=3)    done(ok, error) when the core answered
    core_link.call_result(win, 'port.apply_cfg', done, port_id=3)   a command with a result: done(ok, error, result)

win is the settings window or a tab's window (anything with get_root_gui(), or the main window itself). Commands
that need the new config of a save go with the save instead: tx.call(...) in the cfg_tx block (cfg_write.py).
Tk-free.
"""
import logging

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from gui.guiMain import ui_access

NO_CORE = 'no connection to the core'
WAITERS_MAX = 64            # the same bound as ui_access.JOB_WAITERS_MAX


# attributes a page or window uses for the window above it (port window -> settings window -> main window ...)
UP_ATTRS = ('setting_win_root', '_settings_win', '_root_win', 'root_win', '_main_cl', '_main_win', 'main_win',
            '_tab', '_root_win_ref')
DEPTH = 5


def _ups(obj) -> list:
    out = []
    get_root = getattr(obj, 'get_root_gui', None)
    if callable(get_root):
        try:
            out.append(get_root())
        except Exception:       # noqa: a half built window - its other references may still lead up
            pass
    try:
        attrs = vars(obj)
    except TypeError:
        attrs = {}
    out += [attrs[name] for name in UP_ATTRS if attrs.get(name) is not None]
    return [o for o in out if o is not None]


def owner_of(win):
    """ the object whose client carries the facade: win itself if it has one, else the first window above it that
    has one (get_root_gui() or the usual references, a few levels); win itself if none has """
    if win is None:
        return None
    seen, level = set(), [win]
    for _ in range(DEPTH):
        nxt = []
        for obj in level:
            if id(obj) in seen:
                continue
            seen.add(id(obj))
            main = ui_access.main_of(obj)
            if main is not None:
                return main         # the holder of the client itself (R67): one main window, its collector
            nxt += _ups(obj)
        level = nxt
    return win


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


def query_then(win, name: str, done, /, **args) -> int:
    """ a query, slow ones too (query(slow=True)): done(ok, error, answer) in the Tk thread - at once for a query that
    is not slow (-1). 0: not sent (no client, refused; done is not called) """
    owner = owner_of(win)
    if owner is None or not connected(win):
        logger.debug(f"Settings: query {name!r} not sent, no connection to the core")
        return 0
    return ui_access.core_query_then(owner, name, done, **args)


def _collector_of(owner):
    """ the main window's TkUiCollector (it hands job_done.result over in the Tk thread) """
    for obj in (owner, getattr(owner, '_gui_root', None), getattr(owner, '_root_class', None),
                getattr(owner, '_root_cl', None), getattr(owner, '_gui', None)):
        col = getattr(obj, 'ui_collector', None) if obj is not None else None
        if col is not None:
            return col
    return None


def call_result(win, name: str, done, /, **args) -> tuple:
    """ a command with a result (command(result=True), e.g. cfg.import, port.apply_cfg): done(ok, error, result) in
    the Tk thread when its job_done arrives - the result reaches only a subscription of the calling client, the main
    window's collector keeps one (TkUiCollector.results_of / result_waiters, like ui_access.core_query_then).
    (job id, '') or (0, reason): no client / collector or refused at once (done is not called then). """
    owner = owner_of(win)
    client = ui_access.client_of(owner) if owner is not None else None
    col = _collector_of(owner) if owner is not None else None
    if client is None or col is None or not hasattr(col, 'result_waiters') or not col.results_of(client):
        log_throttled(logger, logging.WARNING, ('settings_no_client', name),
                      f"Settings: {name} not sent, no connection to the core (UiClient)")
        return 0, NO_CORE
    from core.ui_port.commands import CommandRefused
    try:
        job = int(ui_access.transport(client.call, name, name, **args) or 0)     # S3.4b point 6
    except CommandRefused as ex:
        # R65 (GUI-2): throttled - a closed client refuses every tick (notify.popup_take each second, no end)
        log_throttled(logger, logging.WARNING, ('settings_refused', name, str(ex)),
                      f"Settings: {name} refused: {ex}")
        return 0, str(ex)
    if not job:
        return 0, NO_CORE
    waiters = col.result_waiters
    while len(waiters) >= WAITERS_MAX:
        waiters.pop(next(iter(waiters)))        # the oldest: its job_done got lost
    waiters[job] = done
    return job, ''
