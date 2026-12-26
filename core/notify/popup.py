"""
Notification target 'popup': the message shows up in a GUI window that has to be confirmed with OK
(user order R31/R32 over DEV-Koordination). Off by default.

Tk only runs in the main thread: send() (notify worker thread) only puts the message into a
bounded queue; the GUI tasker takes it out (take()) and shows it (gui/guiNotifyPopup.py).
Without a GUI (headless, --nogui) the target drops its messages; one log line says so when the
target starts. Tk-free.
"""
import threading
import time
from collections import deque

from cfg.logger_config import logger
from core.notify.targets import NotifyTarget

QUEUE_MAX = 100             # messages waiting for the GUI; the oldest goes when full

_lock     = threading.Lock()
_queue    = deque(maxlen=QUEUE_MAX)
_gui_app  = False
_dropped  = 0
_events   = None            # S3.4b: the core's UI event bus - 'notify_waiting' tells the GUI to take the messages


def set_gui_app(on: bool):
    """ True = a GUI shows the messages (core/notify/__init__.create_notify) """
    global _gui_app
    _gui_app = bool(on)


def gui_app() -> bool:
    return _gui_app


def set_events(events):
    """ the core's UI event bus (core/notify/__init__.create_notify); None: no event, the GUI asks by itself """
    global _events
    _events = events


def put(text: str, now=None):
    global _dropped
    with _lock:
        if len(_queue) == QUEUE_MAX:
            _dropped += 1
        _queue.append((time.time() if now is None else now, str(text or '')))
        waiting = len(_queue)
    events = _events
    if events is not None:
        events.publish('notify_waiting', n=waiting)         # any thread, never blocks (coalesced per kind)


def take() -> list:
    """ [(time, text)] waiting for the GUI, oldest first; the queue is empty afterwards - for every front:
        with two local fronts only the first that asks sees a message (a read pointer per client: S4,
        SECURITY>CONFIG-45 KANN 1) """
    with _lock:
        items = list(_queue)
        _queue.clear()
    return items


def dropped() -> int:
    """ messages the full queue pushed out since the start """
    with _lock:
        return _dropped


def reset():
    """ tests """
    global _dropped, _gui_app
    global _events
    with _lock:
        _queue.clear()
        _dropped = 0
    _gui_app = False
    _events = None


class PopupTarget(NotifyTarget):
    min_gap_s = 0.0
    local     = True                    # stays on this station (own screen)

    def __init__(self, name: str, cfg: dict):
        NotifyTarget.__init__(self, name, cfg)
        if not _gui_app:
            logger.info(f"Notify: target {name}: no GUI, its messages are dropped")

    def send(self, text: str) -> bool:
        if _gui_app:
            put(text)
        return True                     # without GUI: dropped on purpose, never retried
