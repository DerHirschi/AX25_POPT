""" GCV-77 hooks for tests/test_prp_via_node_gcv77.py: run in the user instance U of the 207 pair (Pair.u.cmd('hook')).
What the PRP side bar of U reads (prp.chan_states) and its manual handshake (prp.chan_handshake). """


def _conn_of(core, own: str):
    for ch_id, conn in core.get_all_connections().items():
        if str(getattr(conn, 'my_call_str', '')) == own:
            return int(ch_id), conn
    return None, None


def chan_rows(core, own: str):
    """ the row of the side bar for the channel of own, and what decides it """
    from prp.prp_ui_port import _chan_states
    from prp.prp_station_view import link_prp, user_channel, prp_capable
    ch_id, conn = _conn_of(core, own)
    if conn is None:
        return {'conn': None}
    prp = link_prp(conn)
    rows = _chan_states(core)
    return {'conn': str(conn.uid), 'ch_id': ch_id, 'to_call': str(getattr(conn, 'to_call_str', '')),
            'prp': prp is not None, 'user_channel': bool(user_channel(conn)),
            'capable': bool(prp_capable(prp)) if prp is not None else False,
            'row': rows.get(str(ch_id))}


def handshake(core, own: str):
    """ the manual handshake of the side bar (prp.chan_handshake: prp.manual_handshake, no login after it) """
    from prp.prp_station_view import link_prp
    _ch, conn = _conn_of(core, own)
    prp = link_prp(conn) if conn is not None else None
    if prp is None:
        return {'started': False, 'why': 'no PRP link'}
    prp.no_auto_login_once = True
    return {'started': bool(prp.manual_handshake())}


def hs_state(core, own: str):
    from prp.prp_station_view import link_prp
    _ch, conn = _conn_of(core, own)
    prp = link_prp(conn) if conn is not None else None
    if prp is None:
        return {'hs': None}
    pending = prp.is_handshake_pending
    return {'hs': bool(prp.is_handshake), 'pending': None if pending is None else bool(pending)}


def cli_of(core, own: str):
    _ch, conn = _conn_of(core, own)
    cli = getattr(conn, 'cli', None)
    return {'cli': type(cli).__name__, 'cli_type': str(getattr(conn, 'cli_type', '')),
            'sw_id': str(getattr(cli, 'sw_id', '')), 'borrowed': bool(getattr(conn, '_stat_cfg_borrowed', False))}
