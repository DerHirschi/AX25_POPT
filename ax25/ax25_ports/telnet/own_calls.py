"""
Calls a telnet user may not log in with (L4, L3).

own_call(call)        exact call of one of our stations (any port) or the given node call: a telnet
                      user would send frames with our own call (VirtualStation, link connections)
guest_refused(call)   guest login only: base call of our stations, the BBS sysop and BBS forward
                      partners, or a call whose rights reach routing_sysop/'all' (levels admin, extended)

Read from POPT_CFG on every call (no cache: the sysop may change stations while the port runs).
Errors count as "refused" (fail-safe).
"""
import logging

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger


def _base(call: str) -> str:
    return str(call or '').upper().split('-')[0]


def own_station_calls() -> set:
    from cfg.popt_config import POPT_CFG
    calls = set(POPT_CFG.get_stat_CFG_keys())
    calls.update(POPT_CFG.get_all_stationCalls())
    return {str(call).upper() for call in calls if call}


def own_call(call: str, node: str = '') -> bool:
    call = str(call or '').upper()
    if not call:
        return False
    if node and call == str(node).upper():
        return True
    try:
        return call in own_station_calls()
    except Exception as ex:
        log_throttled(logger, logging.WARNING, ('telnet_own_calls', type(ex).__name__), f'Telnet login: own calls not readable: {ex}')
        return True


def _bbs_calls() -> set:
    from cfg.popt_config import POPT_CFG
    bbs_cfg = POPT_CFG.get_BBS_cfg() or {}
    calls = {bbs_cfg.get('sysop', '')}
    calls.update((bbs_cfg.get('fwd_bbs_cfg', {}) or {}).keys())
    return {_base(call) for call in calls if call}


def guest_refused(call: str, rights_check=None) -> bool:
    """ rights_check(call) -> True if the call has sysop rights (see TelnetServer). """
    base = _base(call)
    if not base:
        return True
    try:
        if base in {_base(own) for own in own_station_calls()}:
            return True
        if base in _bbs_calls():
            return True
        if rights_check is not None and rights_check(call):
            return True
    except Exception as ex:
        log_throttled(logger, logging.WARNING, ('telnet_guest_check', type(ex).__name__), f'Telnet login: guest check failed: {ex}')
        return True
    return False
