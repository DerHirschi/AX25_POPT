"""
Port settings, AGWPE part (PRIO 39 G6, DEV-TNC): form values and checks for parm_agw_port, parm_agw_flow and
parm_agw_outstanding of an AGWPE-TCP port. Tk-free; the widgets are built in tab.py (_build_agw).
Limits from ax25/ax25_ports/port_limits.PORT_LIMITS (one source with the config schema and the driver).
Defaults change nothing: -1 (TX on AGW port 0, RX from every AGW port), flow control off, 8.
"""
from ax25.ax25_ports.port_limits import PORT_LIMITS

TYPE = 'AGWPE-TCP'
GROUP = 'agw'
DEFAULTS = dict(parm_agw_port=-1, parm_agw_flow=False, parm_agw_outstanding=8)
FIELD_LABELS = dict(agw_port='t2e_agw_port', agw_outstanding='t2e_agw_outstanding')
_INT_FIELDS = (('agw_port', 'parm_agw_port'), ('agw_outstanding', 'parm_agw_outstanding'))


def shows(choice: str) -> bool:
    return choice == TYPE


def form_of(cfg: dict) -> dict:
    return dict(agw_port=str(cfg.get('parm_agw_port', DEFAULTS['parm_agw_port'])),
                agw_flow=bool(cfg.get('parm_agw_flow', DEFAULTS['parm_agw_flow'])),
                agw_outstanding=str(cfg.get('parm_agw_outstanding', DEFAULTS['parm_agw_outstanding'])))


def _int(text):
    try:
        return int(str(text).strip())
    except (TypeError, ValueError):
        return None


def apply_to_cfg(new: dict, form: dict, errors: list):
    """ form -> new (port config); errors: [(field, text key, format args)] like model.collect """
    for field, key in _INT_FIELDS:
        value = _int(form.get(field, DEFAULTS[key]))
        low, high = PORT_LIMITS[key]
        if value is None:
            errors.append((field, 'tn_err_number', ()))
        elif not low <= value <= high:
            errors.append((field, 'tn_err_range', (low, high)))
        else:
            new[key] = value
    new['parm_agw_flow'] = bool(form.get('agw_flow', DEFAULTS['parm_agw_flow']))


def outstanding_enabled(form: dict) -> bool:
    """ the limit only matters with flow control on """
    return bool(form.get('agw_flow'))


def port_missing(port):
    """ L9 (gap audit r42 part 2): (AGW port, ports offered) when the AGWPE server of the running port does not
        offer the configured AGW port (all it is sent is lost there), else None """
    missing = getattr(getattr(port, 'tnc_protocol', None), 'port_missing', None)
    return tuple(missing) if missing else None
