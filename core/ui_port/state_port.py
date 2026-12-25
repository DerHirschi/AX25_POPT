"""
S2 (Fern-GUI), order 3 part 5 (GUI>KOORDINATION-294 Q9/Q14): small state queries of the main window.

    snapshot core_state       {'ending': bool, 'can_restart': bool, 'rx_echo': bool, 'glb_port_blocking': int,
                               'dx_alarm': bool}
    query    port_calls(port_id)  -> [str]: the own station calls on a port ([] for a port that is not running)
    query    text.expand(text, ch_id=0) -> str: the $ variables of a text replaced (cli/StringVARS), for the
                                   connection of the channel when ch_id is given (macro texts, BBS messages)

Local only for now (S3: Security). Tk-free (Python >= 3.8).
"""
from core.ui_port.queries import query, snapshot


@snapshot('core_state', dirty_on=('alarm',), local_only=True)
def _core_state(core):
    """ PoPT is ending, a restart can be asked for now, RX echo of the ports on, global blocking of incoming
        connects (0 off, 1 ignore, 2 reject, 3 reject with text; GUI>KOORDINATION-302 5), the DX alarm is on
        (CORE-103: the window's resync reads it here) """
    get_end = getattr(core, 'get_ph_end', None)
    manager = getattr(core, 'port_manager', None)
    blocking = getattr(manager, '_glb_port_blocking', 0)
    return {'ending': bool(get_end()) if callable(get_end) else False,
            'can_restart': bool(getattr(core, 'can_restart', False)),
            'rx_echo': bool(getattr(manager, 'rx_echo_on', False)),
            'glb_port_blocking': blocking if type(blocking) is int else 0,
            'dx_alarm': _dx_alarm(core)}


def _dx_alarm(core) -> bool:
    get_dx = getattr(getattr(core, 'api', None), 'get_dxAlarm', None)
    if not callable(get_dx):
        return False
    try:
        return get_dx() is True
    except Exception:
        return False                # no MH yet (start-up): no alarm


@query('port_calls', args={'port_id': int}, local_only=True)
def _port_calls(core, port_id):
    """ the own station calls on a port ([] when the port is not running) """
    return [str(call) for call in core.api.get_stat_calls_fm_port(port_id)]


TEXT_MAX = 64 * 1024


@query('text.expand', role='operator', args={'text': str, 'ch_id': (int, 0)}, local_only=True)
def _text_expand(core, text, ch_id):
    """ the $ variables of a text replaced (cli/StringVARS: time, own call, the station of the channel ...) """
    if len(text) > TEXT_MAX:
        raise ValueError(f'text longer than {TEXT_MAX} characters')
    if '$' not in text:
        return text
    from cli.StringVARS import replace_StringVARS
    conn = core.get_all_connections().get(ch_id) if ch_id else None
    return str(replace_StringVARS(input_string=text, port_handler=core, connection=conn))
