"""
Tk-free and core-free helpers of the APRS dialogs (R58, way to S2 ratchet 0): small checks and parsers the
GUI uses directly and the core re-exports from its own modules. No state, no side effects on import; only
the standard library, aprslib and the APRS constant modules.
"""
import aprslib

from ax25aprs import aprs_parse_safe

from ax25aprs.aprs_constant import APRS_CQ_ADDRESSES
from ax25aprs.aprs_limits_constant import APRS_NODE_KEEP_DAYS_DEFAULT, APRS_NODE_MAX_DEFAULT, \
    NODE_KEEP_DAYS_RANGE, NODE_MAX_RANGE, WX_KEEP_DAYS_DEFAULT


def parse_aprs_fm_aprsframe(aprs_frame):
    """ aprslib.parse(); {} if aprslib cannot read it """
    try:
        return aprs_parse_safe.parse(aprs_frame)
    except aprslib.UnknownFormat:
        return {}
    except aprslib.ParseError:
        return {}


def is_cq_call(aprs_call: str):
    for cq_call in APRS_CQ_ADDRESSES:
        if aprs_call.startswith(cq_call):
            return True
    return False


def ais_config_problem(call, passwd, host) -> str:
    """ L20: '' if the APRS-IS settings are complete, else what is missing: 'call' | 'pass' | 'host' """
    if not call:
        return 'call'
    if not passwd:
        return 'pass'
    if not host or not host[0] or not host[1]:
        return 'host'
    return ''


def node_limits_from_text(keep_text, max_text):
    """ settings tab -> ({'aprs_node_keep_days': n, 'aprs_node_max': n}, bad keys); clamped, Tk-free """
    values, bad = {}, []
    for key, text, default, (low, high) in (
            ('aprs_node_keep_days', keep_text, APRS_NODE_KEEP_DAYS_DEFAULT, NODE_KEEP_DAYS_RANGE),
            ('aprs_node_max', max_text, APRS_NODE_MAX_DEFAULT, NODE_MAX_RANGE)):
        try:
            value = int(str(text).strip())
        except (TypeError, ValueError):
            value = default
            bad.append(key)
        values[key] = min(max(value, low), high)
    return values, bad


def wx_keep_days_of(aprs_cfg) -> int:
    """ Days a WX packet stays in the DB (aprs_ais 'aprs_wx_keep_days' of aprs_cfg); 0 = forever """
    try:
        days = int(aprs_cfg.get('aprs_wx_keep_days', WX_KEEP_DAYS_DEFAULT))
    except (AttributeError, TypeError, ValueError):
        return WX_KEEP_DAYS_DEFAULT
    return max(0, days)


def beacon_text_one_line(text) -> str:
    """ N162 (5), user decision 25.12. via coordination: line breaks in an APRS beacon text become one space
    each (CR LF counts as one); before, the beacon sent a CR inside the comment, the settings dropped them """
    return str(text or '').replace('\r\n', ' ').replace('\n', ' ').replace('\r', ' ')
