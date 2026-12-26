"""
After a save of the section web (settings pages "Web" and "Remote GUI"): the core restarts the changed web areas.
SECURITY>GUI-32: no web.service import for the apply in the GUI - the core command web.apply
(core/ui_port/settings_port.py, slow: its worker, never the Tk thread).
KOORDINATION (Security KANN): sent only once the core took the section web over - a refused cfg.set restarts
nothing (a restart drops the sessions for nothing). Two pages in one save send it once, and both lines show the
state afterwards.

The state lines ask the core's query web.status (GUI>CORE-18, R67: status() of the web service with the area
gui) over query_async - no wait in the Tk thread (PRIO 98); only a window without a client to the core (tests,
the page on its own) reads web.service status() of this process. Tk-free.
"""
from collections.abc import Mapping

APPLY = 'web.apply'
STATUS = 'web.status'
AREA = 'web'                    # config area of set_web_cfg (cfg.set answers per area)
_WAITERS = '_web_apply_waiters'


def _names_web(what) -> bool:
    """ a failed job of the save names the area web: alone ('web') or in one cfg.set_many ('web+stat_cfgs',
    cfg/cfg_mirror.CfgTransaction._send; refused, error or timeout - all keyed the same way) """
    return AREA in str(what).split('+')


def apply_after_save(tx, owner, shown):
    """ in a save transaction that wrote the section web: once the core answered, web.apply - only if the area
    web was taken over; then shown(applied: bool) of every page of this transaction """
    waiters = getattr(tx, _WAITERS, None)
    if waiters is not None:
        waiters.append(shown)
        return
    waiters = [shown]
    setattr(tx, _WAITERS, waiters)

    def show_all(applied):
        for fn in waiters:
            fn(applied)

    def saved(failed):
        if any(_names_web(what) for what, _error in failed or ()):
            show_all(False)             # not stored: nothing to restart (the settings window says what failed)
            return
        from gui.settings.cfg_write import cfg_tx
        with cfg_tx(owner) as after:
            after.call(APPLY)
            after.on_done(lambda failed_apply: show_all(not any(w == APPLY for w, _e in failed_apply or ())))
    tx.on_done(saved)


def read_status(win, shown):
    """ shown(status) in the Tk thread: the core's web.status (a plain copy; None: no web service, refused or no
    answer). Over query_async, else query_then; status() of this process only without a client to the core """
    from core.ui_port.plain import thaw
    from gui.guiMain import ui_access
    from gui.settings import core_link

    def done(ok, _error, answer):
        shown(thaw(answer) if ok and isinstance(answer, Mapping) else None)
    owner = core_link.owner_of(win)
    if owner is None or ui_access.client_of(owner) is None:
        shown(local_status())
        return
    if ui_access.core_query_async(owner, STATUS, done) or core_link.query_then(win, STATUS, done):
        return
    shown(None)                         # refused (role, origin net): the state is unknown here


def local_status():
    """ status() of the web service in this process, None without one """
    try:
        from web.service import get_web_service
    except ImportError:
        return None
    service = get_web_service()
    if service is None:
        return None
    try:
        return service.status()
    except Exception:           # noqa: BLE001 - a state line only (as before on the web page)
        return None
