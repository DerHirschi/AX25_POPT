"""
Settings tab "Export/Import": the commands cfg.export / cfg.import with a result (Fern-GUI S2, R55).

They are slow commands with a result (core/ui_port/commands.command(result=True)): the answer comes as job_done.result,
only to a subscription of the calling client - like a slow query (gui/guiMain/ui_access.core_query_then), so the main
window's collector (TkUiCollector.results_of / result_waiters) hands it over in the Tk thread:

    job, reason = call_result(owner, 'cfg.import', done, path=..., dry_run=True)
    # later, Tk thread: done(ok, error, result)

owner is the main window (or anything with it as root, like ui_access). Never raises: (0, reason) if there is no
client, no collector or the core refused the command at once (done is not called then). Tk-free.
"""
import logging

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

WAITERS_MAX = 64            # the same bound as ui_access.JOB_WAITERS_MAX


def _collector_of(owner):
    for obj in (owner, getattr(owner, '_gui_root', None), getattr(owner, '_root_class', None),
                getattr(owner, '_root_cl', None), getattr(owner, '_gui', None)):
        col = getattr(obj, 'ui_collector', None) if obj is not None else None
        if col is not None:
            return col
    return None


def call_result(owner, name: str, done, /, **args) -> tuple:
    """ the command name(**args); done(ok, error, result) when its job_done arrives -> (job id, '') or (0, reason) """
    from gui.guiMain.ui_access import client_of
    from gui.settings.cfg_transfer.model import NO_CORE
    client, col = client_of(owner), _collector_of(owner)
    if client is None or col is None or not hasattr(col, 'result_waiters') or not col.results_of(client):
        log_throttled(logger, logging.WARNING, ('settings_transfer_no_client', name),
                      f"Settings: {name} not sent, no connection to the core (UiClient)")
        return 0, NO_CORE
    from core.ui_port.commands import CommandRefused
    try:
        job = int(client.call(name, **args) or 0)
    except CommandRefused as ex:
        logger.warning(f"Settings: {name} refused: {ex}")
        return 0, str(ex)
    if not job:
        return 0, NO_CORE
    waiters = col.result_waiters
    while len(waiters) >= WAITERS_MAX:
        waiters.pop(next(iter(waiters)))        # the oldest: its job_done got lost
    waiters[job] = done
    return job, ''
