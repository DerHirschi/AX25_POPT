"""
S2 (Fern-GUI), main window (GUI>KOORDINATION-294 Q5/Q6): heard stations and the load of the radio ports.

    snapshot mh_recent         [{call, last_seen (epoch), distance, port, port_id, pac_n, route [str], dx_alarm}]
                               the 20 stations heard last, newest first (side bar MH), every 2 s
    query    mh_bandwidth      {'generation': int|None, 'ports': {port_id: [load % per 10 s, oldest first]}} of the
                               running radio ports (the same generation: the same data)

The ports snapshot (queries.py) carries radio, baud and calls for the monitor port filter, the load plot and the
UI send targets. Local only for now (S3: Security). Tk-free (Python >= 3.8).
"""
import datetime

from core.ui_port.queries import query, snapshot

NO_RADIO_TYPES = ('AXIP', 'TELNET')         # load in % of a baud rate makes no sense there (BwPlotFrame)
MH_RECENT_N = 20
MH_RECENT_REFRESH_S = 2.0


def _epoch(value):
    if isinstance(value, datetime.datetime):
        try:
            return value.timestamp()
        except (OverflowError, OSError, ValueError):
            return None
    return None


def _num(value, default):
    if isinstance(value, bool):
        return default
    return value if isinstance(value, (int, float)) else default


def _mh(core):
    get = getattr(core, 'get_mh', None)
    return get() if callable(get) else None


def radio_bauds(core) -> dict:
    """ {port_id: baud} of the running ports with a radio channel """
    from cfg.popt_config import POPT_CFG
    out = {}
    for port_id in sorted(getattr(core.port_manager, 'ax25_ports', {}) or {}):
        cfg = POPT_CFG.get_port_CFG_fm_id(port_id) or {}
        if str(cfg.get('parm_PortTyp', '')).upper() in NO_RADIO_TYPES:
            continue
        out[port_id] = int(_num(cfg.get('parm_baud', 1200), 1200) or 1200)
    return out


@snapshot('mh_recent', refresh_s=MH_RECENT_REFRESH_S, local_only=True)
def _mh_recent(core):
    """ the 20 stations heard last, newest first: call, last_seen (epoch), distance, port, port_id, frames,
        last route, DX alarm """
    mh = _mh(core)
    if mh is None:
        return []
    rows = []
    for ent in list(mh.output_sort_entr(MH_RECENT_N)):
        call = str(getattr(ent, 'own_call', '') or '')
        rows.append({'call': call,
                     'last_seen': _epoch(getattr(ent, 'last_seen', None)),
                     'distance': _num(getattr(ent, 'distance', -1), -1),
                     'port': str(getattr(ent, 'port', '') or ''),
                     'port_id': int(_num(getattr(ent, 'port_id', 0), 0)),
                     'pac_n': int(_num(getattr(ent, 'pac_n', 0), 0)),
                     'route': [str(d) for d in (getattr(ent, 'route', None) or [])],
                     'dx_alarm': bool(mh.is_dx_alarm_f_call(call))})
    return rows


@query('mh_bandwidth', local_only=True)
def _mh_bandwidth(core):
    """ load of the running radio ports, % per 10 s bucket for the last 10 minutes, oldest first """
    mh = _mh(core)
    bauds = radio_bauds(core)
    if mh is None or not bauds:
        return {'generation': None, 'ports': {}}
    gen, data = mh.get_bandwidth_all(bauds)
    return {'generation': gen if isinstance(gen, int) else None,
            'ports': {int(pid): [float(v) for v in values] for pid, values in data.items()}}
