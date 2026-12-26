"""
R66 pre-RC sweep (DEV-GUI-2): a window's event subscription that never takes the window down. UiClient.subscribe
raises RuntimeError('<client>: closed') once the client is closed (core gone, S3: link lost); a window built then
must still open - without its job_done events, its queries say "no connection" as before - and close without a
traceback. One throttled log line per window name.
"""
import logging

from cfg.log_helpers import log_throttled

logger = logging.getLogger('PoPT')


def subscribe_or_none(ui, handler, kinds, name: str):
    """ ui.subscribe(handler, kinds=kinds, name=name), or None without a client or when it refuses """
    if ui is None:
        return None
    try:
        return ui.subscribe(handler, kinds=kinds, name=name)
    except (RuntimeError, ConnectionError, OSError) as ex:
        log_throttled(logger, logging.WARNING, ('ui_subscribe', name),
                      f"GUI: {name} opens without core events: {ex}")
        return None


__all__ = ['subscribe_or_none']
