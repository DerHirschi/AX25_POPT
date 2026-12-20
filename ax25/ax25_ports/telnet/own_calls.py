"""
Calls a telnet user may not log in with (L4).

own_call(call)        exact call of one of our stations (any port) or the given node call: a telnet
                      user would send frames with our own call (VirtualStation, link connections)

Read from POPT_CFG on every call (no cache: the sysop may change stations while the port runs).
Errors count as "refused" (fail-safe).
"""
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
        logger.warning(f'Telnet login: own calls not readable: {ex}')
        return True

