"""
KOORDINATION>CORE-105 (SECURITY>KOORDINATION-278 K2): a call newly put on the rights block list
(glb_rights['block_list'], A23) ends its running mail sessions at once (UserDB.mail_access.notify_blocked), not only
at the mail server's next check.

One config change listener covers every way to that list: the rights editor (cfg.set / cfg.set_many of glb_rights),
PRP config apply, cfg.import, console code in this process. The User-DB 'blocked' flag is DEV-UserDB's
(userdb.entry_set calls notify_blocked itself). The console tools (PoPT.py --block, --rights-block) run only while PoPT does
not (instance lock): no mail session to end there.

attach(cfg) -> detach. The listener runs in the writer's thread after the write, outside the config lock (short:
notify_blocked only sets flags of the sessions). Tk-free (Python >= 3.8).
"""
import logging
import threading

from cfg.log_helpers import log_throttled

logger = logging.getLogger('PoPT')

AREA = 'glb_rights'


def _listed(cfg) -> set:
    try:
        return {str(c).upper() for c in ((cfg.global_rights or {}).get('block_list') or []) if c}
    except Exception as ex:         # unreadable: nothing known, the next good read compares with nothing
        log_throttled(logger, logging.WARNING, ('block_notify_read', type(ex).__name__),
                      f"Rights: block list not readable for the mail sessions ({type(ex).__name__})")
        return set()


def _notify(call: str):
    try:
        from UserDB.mail_access import notify_blocked
        notify_blocked(call)
    except Exception as ex:         # the block stands; the mail server checks it again by itself
        log_throttled(logger, logging.WARNING, ('block_notify', type(ex).__name__),
                      f"Rights: mail sessions of a blocked call not told ({type(ex).__name__})")


def attach(cfg):
    """ the listener on cfg (POPT_CFG); returns its detach function (no-op without change listeners) """
    add = getattr(cfg, 'add_change_listener', None)
    if not callable(add):
        return lambda: None
    lock = threading.Lock()
    known = [_listed(cfg)]

    def listener(area, _version):
        if area != AREA:
            return
        now = _listed(cfg)
        with lock:
            added, known[0] = now - known[0], now
        for call in sorted(added):
            _notify(call)
    add(listener)

    def detach():
        remove = getattr(cfg, 'remove_change_listener', None)
        if callable(remove):
            remove(listener)
    return detach
