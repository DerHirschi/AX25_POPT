"""
Port events the sysop must see, not only the log (gap audit r42 part 2, KOORDINATION>TNC-19): one system line in
the monitor, throttled per port and event. Tk-free: the line goes through the core API (sysmsg_to_gui), which
queues it for the GUI thread; without a GUI (tests, headless) nothing happens.
Texts: cfg/string_tab_tnc2emu.py (prefix t2e_sysmsg_), every language.
"""
import logging

from cfg.log_helpers import Throttle
from cfg.logger_config import logger

NOTICE_EVERY_S = 600.0          # the same event of one port again at most every 10 minutes
_THROTTLE = Throttle(interval=NOTICE_EVERY_S)


def port_sysmsg(port, key: str, *args, event=None) -> bool:
    """ one monitor line for this port (text key with format args); event = what counts as the same event
        (default: the key). True if the line went out. Never raises. """
    try:
        ok, _swallowed = _THROTTLE.allow((getattr(port, 'port_id', None), event if event is not None else key))
        if not ok:
            return False
        api = getattr(getattr(port, '_popt_handler', None), 'api', None)
        send = getattr(api, 'sysmsg_to_gui', None)
        if send is None:
            return False
        from cfg.popt_config import POPT_CFG
        from fnc.str_fnc import get_strTab
        send(get_strTab(key, POPT_CFG.get_guiCFG_language()).format(*args))
        return True
    except Exception as ex:
        logger.log(logging.ERROR, f'Port {getattr(port, "port_id", "?")}: system line {key} not shown '
                                  f'({type(ex).__name__})')
        return False


def reset():
    """ tests: forget what was shown """
    global _THROTTLE
    _THROTTLE = Throttle(interval=NOTICE_EVERY_S)
