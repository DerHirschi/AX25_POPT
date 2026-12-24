"""
S2 (Fern-GUI), order 3 part 5 (GUI>KOORDINATION-294 Q9/Q14): small state queries of the main window.

    snapshot core_state       {'ending': bool, 'can_restart': bool, 'rx_echo': bool}
    query    port_calls(port_id)  -> [str]: the own station calls on a port ([] for a port that is not running)

Local only for now (S3: Security). Tk-free (Python >= 3.8).
"""
from core.ui_port.queries import query, snapshot


@snapshot('core_state', local_only=True)
def _core_state(core):
    """ PoPT is ending, a restart can be asked for now, RX echo of the ports on """
    get_end = getattr(core, 'get_ph_end', None)
    return {'ending': bool(get_end()) if callable(get_end) else False,
            'can_restart': bool(getattr(core, 'can_restart', False)),
            'rx_echo': bool(getattr(getattr(core, 'port_manager', None), 'rx_echo_on', False))}


@query('port_calls', args={'port_id': int}, local_only=True)
def _port_calls(core, port_id):
    """ the own station calls on a port ([] when the port is not running) """
    return [str(call) for call in core.api.get_stat_calls_fm_port(port_id)]
