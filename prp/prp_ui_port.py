"""
S2 facade of PRP (core/ui_port/REGISTRIEREN.md; KOORDINATION>PRP-57, wish of DEV-GUI): what the PRP admin window
and the PRP side bar (gui/prp/guiPRP_control.py) read instead of conn.prp / get_PH_mainGUI.

    prp.chan       query, operator: the PRP link of one channel {ch_id, uid, call, station, state}, None for a
                   channel without one
    prp.stations   query, operator: the station list of the admin window [{ch_id, uid, call, state}, ...],
                   sorted by channel; the same rule as the window (prp/prp_station_view.py)

state: 'none' (no handshake), 'handshake' (PRP up, not logged in at the remote), 'admin' (logged in there).
A query here, not a field in channel_states: the PRP state is PRP's, channel_states stays the core's.
No secrets, no addresses: calls and states only. local_only (S3: DEV-Security). Tk-free, Python >= 3.8.
"""
import logging

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from core.ui_port.queries import query
from prp.prp_station_view import is_station, link_prp, station_state

MAX_CH = 10000          # a channel number beyond any real one is refused, not looked up


def _conns(core) -> dict:
    try:
        conns = core.get_all_connections()
    except (AttributeError, TypeError, RuntimeError) as ex:
        log_throttled(logger, logging.WARNING, 'prp_ui_port_conns',
                      f'PRP facade: no connections ({type(ex).__name__})')
        return {}
    return conns if isinstance(conns, dict) else {}


def _row(ch_id, conn, prp) -> dict:
    """ plain data of one PRP link; a link that cannot be read is 'none' (fail closed: never 'admin') """
    try:
        state = station_state(prp)
    except (AttributeError, TypeError, KeyError, ValueError) as ex:
        log_throttled(logger, logging.WARNING, 'prp_ui_port_state',
                      f'PRP facade: state of channel {ch_id} unreadable ({type(ex).__name__})')
        state = 'none'
    try:
        station = bool(is_station(conn, prp))
    except (AttributeError, TypeError, KeyError, ValueError) as ex:
        log_throttled(logger, logging.WARNING, 'prp_ui_port_station',
                      f'PRP facade: channel {ch_id} not checkable ({type(ex).__name__})')
        station = False
    return {'ch_id': int(ch_id), 'uid': str(prp.uid), 'call': str(prp.to_call_str or ''), 'station': station,
            'state': state}


@query('prp.chan', role='operator', args={'ch_id': int}, local_only=True)
def _chan(core, ch_id):
    """ the PRP link of a channel: {ch_id, uid, call, station, state}; None for a channel without PRP """
    if not 0 <= ch_id <= MAX_CH:
        raise ValueError('ch_id out of range')
    conn = _conns(core).get(ch_id)
    prp = link_prp(conn) if conn is not None else None
    if prp is None:
        return None
    return _row(ch_id, conn, prp)


@query('prp.stations', role='operator', args={}, local_only=True)
def _stations(core):
    """ the PRP stations of the admin window, sorted by channel: [{ch_id, uid, call, state}] """
    out = {}
    for ch_id, conn in sorted(_conns(core).items(), key=lambda kv: int(kv[0])):
        prp = link_prp(conn) if conn is not None else None
        if prp is None:
            continue
        row = _row(ch_id, conn, prp)
        if not row.pop('station'):
            continue
        # keyed by the PRP uid: on a loopback both links have the same connection uid, the PRP uid is unique
        out.setdefault(row['uid'], row)
    return list(out.values())
