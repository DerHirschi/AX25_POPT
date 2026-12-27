"""
S2 (Fern-GUI), order 3 part 2 (KOORDINATION>CORE-62, GUI>KOORDINATION-294 Q1/Q2): the channel state for the status
bar and the side frame.

    snapshot channel_states   {ch_id: state row} of every channel with a connection, built every STATES_REFRESH_S
                              in the core tasker round; its version only goes up when a value changed, so the window
                              polls snapshot_version() at its own rate and reads only a new version
                              (KOORDINATION>CORE-62 point 1: no job per channel and round)
    query    channel_detail(ch_id)  the side frame of one channel: UserDB display fields, link holder, CLI, file
                              transfers; None without a connection

A state row holds deadlines as epoch seconds (t1_at, t3_at, link_holder_at): the window computes the rest itself,
the row does not change every second because of a countdown. Tk-free (Python >= 3.8).
"""
import datetime

from core.ui_port.queries import query, snapshot

STATES_REFRESH_S = 0.2


def _int(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _float(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _epoch(value):
    if isinstance(value, datetime.datetime):
        return value.timestamp()
    if type(value) in (int, float):
        return float(value)
    return None


def l3_state_name(conn) -> str:
    from ax25.ax25_l3.ax25_L3_StateTab import AX25L3_STATE_TAB
    try:
        return str(AX25L3_STATE_TAB[conn.l3_state_id][1])
    except Exception:
        return ''


def _comp(conn):
    """ the compression state of the link (gui ax25_details.comp_snapshot), plain values only """
    for name in ('comp_link', '_comp_link', 'comp'):
        snap = getattr(getattr(conn, name, None), 'snapshot', None)
        if callable(snap):
            try:
                got = snap()
            except Exception:
                return None
            if isinstance(got, dict):
                return {str(k): v for k, v in got.items() if type(v) in (type(None), bool, int, float, str)}
    return None


def _prp_handshake(conn) -> bool:
    """ the PRP handshake with the remote station is done (PRPremote.is_handshake; read only, no prp import in
    the core: a link without PRP or a stub without the property is False) """
    try:
        return getattr(getattr(conn, 'prp', None), 'is_handshake', False) is True
    except Exception:       # noqa: BLE001 - a broken PRP object must not stop the status bar
        return False


def _courtesy_row(conn) -> dict:
    """ {active, own (True/False/None = the port's), holding, time_s, starts, max_ends}; {} for a link without the
    courtesy (stand-ins, other link types) """
    active = getattr(conn, 'courtesy_active', None)
    stats = getattr(conn, 'courtesy_stats', None)
    if not callable(active) or not callable(stats):
        return {}
    try:
        got = stats()
        own = getattr(conn, '__dict__', {}).get('_courtesy_link_on')
        return {'active': bool(active()), 'own': own if isinstance(own, bool) else None,
                'holding': bool(got.get('holding')), 'time_s': _float(got.get('time_s', 0.0)),
                'starts': _int(got.get('starts', 0)), 'max_ends': _int(got.get('max_ends', 0))}
    except Exception:       # noqa: BLE001 - a display row only
        return {}


def state_row(conn) -> dict:
    port_cfg = getattr(conn, 'get_port_cfg', None) or {}
    rtt = getattr(conn, 'RTT_Timer', None)
    cli = getattr(conn, 'cli', None)
    ft = getattr(conn, 'ft_obj', None)
    return {
        'my_call': str(getattr(conn, 'my_call_str', '') or ''),
        'state': l3_state_name(conn),
        'n2': _int(getattr(conn, 'n2', 0)), 'n2_max': _int(getattr(conn, 'parm_N2', 0)),
        'vs': _int(getattr(conn, 'vs', 0)), 'vr': _int(getattr(conn, 'vr', 0)),
        'unack': _int(getattr(conn, 'get_unACK_buff_len', 0)),
        'max_frame': _int(getattr(conn, 'parm_MaxFrame', 0)),
        'max_frame_auto': bool(getattr(conn, 'parm_MaxFrameAuto', False)),
        'pac_len': _int(getattr(conn, 'parm_PacLen', 0)),
        'modulo': _int(getattr(conn, 'modulo', 8), 8),
        't1_at': _float(getattr(conn, 't1', 0)), 't3_at': _float(getattr(conn, 't3', 0)),
        't3_parm': _int(getattr(conn, '_parm_T3', 0)),
        't2_ms': int(_float(getattr(conn, 'get_param_T2', 0)) * 1000),
        't2_auto': bool(port_cfg.get('parm_T2_auto', True)),
        't2_set_ms': _int(port_cfg.get('parm_T2', 0)),                  # the value set by hand (port config)
        'rtt_last': round(_float(getattr(rtt, 'rtt_last', 0)), 2),
        'rtt_avg': round(_float(getattr(rtt, 'rtt_average', 0)), 2),
        'rtt_best': round(_float(getattr(rtt, 'rtt_best', 999.0), 999.0), 2),     # 999.0: none yet
        'rtt_worst': round(_float(getattr(rtt, 'rtt_worst', 0)), 2),
        'conn_start': _epoch(getattr(conn, 'time_start', None)),
        'cli_remote': bool(getattr(conn, 'cli_remote', False)),
        # GUI>KOORDINATION-301 (3): the text encoding of the station (UserDB; this snapshot is local only)
        'encoding': str(getattr(getattr(conn, 'user_db_ent', None), 'Encoding', '') or ''),
        'tx_buff': _int(getattr(conn, 'get_tx_buff_len', 0)),
        'tx_bytes': _int(getattr(conn, 'tx_byte_count', 0)), 'rx_bytes': _int(getattr(conn, 'rx_byte_count', 0)),
        'rnr': bool(getattr(conn, 'is_RNR', False)),
        # AX25_RNR_HOEFLICHKEIT 7 and 9 (KOORDINATION>CORE-115 2): courtesy of the link - may act, own switch, counters
        'courtesy': _courtesy_row(conn),
        'link': bool(getattr(conn, 'is_link', False)),
        'pipe': getattr(conn, 'pipe', None) is not None,
        'ft_dir': str(getattr(ft, 'dir', '') or '') if ft is not None else '',
        # GUI>KOORDINATION-302 (6): the digipeater path of the connection
        'via': [str(c) for c in (getattr(conn, 'via_calls', None) or []) if isinstance(c, str)],
        'sysop_priv': bool(getattr(cli, 'sysop_priv', False)),
        'link_holder': bool(getattr(conn, 'link_holder_on', False)),
        'comp': _comp(conn),
        # KOORDINATION R72 (user wish): 'P' in the QSO state field of the status bar
        'prp_handshake': _prp_handshake(conn),
        # Security SOLL 2 (SECURITY>CORE-32): the remote call is a node's word only (alias, reconnect, short command)
        'call_unproven': getattr(conn, 'call_unproven', False) is True,
    }


@snapshot('channel_states', dirty_on=('channel_changed',), refresh_s=STATES_REFRESH_S, local_only=True)
def _channel_states(core):
    """ {ch_id: state} of the channels with a connection: L3 state, N2, VS/VR, unACK, T1/T3 deadlines (epoch),
        T2, RTT, buffers, bytes, RNR, link, pipe, file transfer direction, Priv, link holder, compression """
    return {int(ch): state_row(conn) for ch, conn in sorted(core.get_all_connections().items()) if conn is not None}


def _userdb_row(ent):
    if not ent:
        return None
    return {'name': str(getattr(ent, 'Name', '') or ''), 'qth': str(getattr(ent, 'QTH', '') or ''),
            'loc': str(getattr(ent, 'LOC', '') or ''), 'distance': round(_float(getattr(ent, 'Distance', 0)), 1),
            'typ': str(getattr(ent, 'TYP', '') or ''), 'software': str(getattr(ent, 'Software', '') or ''),
            'encoding': str(getattr(ent, 'Encoding', '') or '')}


def _ft_rows(ch_id, conn):
    """ ft_status.active_rows (wait = param_wait, seconds between the TX blocks) and last_tx: when the running
        transfer sends its next block (epoch, 0 = not waiting; GUI>KOORDINATION-302 6) """
    try:
        from ax25.ax25_ft.ft_status import active_rows
        rows = active_rows({ch_id: conn})
    except Exception:
        return []
    running = getattr(conn, 'ft_obj', None)
    for row in rows:
        last_tx = getattr(running, 'last_tx', 0) if running is not None and row.get('key') == id(running) else 0
        row['last_tx'] = float(last_tx) if type(last_tx) in (int, float) and last_tx > 0 else 0.0
    return rows


@query('channel_detail', role='operator', args={'ch_id': int}, local_only=True)
def _channel_detail(core, ch_id):
    """ one channel for the side frame: the state row, UserDB display fields, link holder, CLI, file transfers;
        None without a connection """
    conn = core.get_all_connections().get(ch_id)
    if conn is None:
        return None
    cli = getattr(conn, 'cli', None)
    link = getattr(conn, 'LINK_Connection', None)
    row = state_row(conn)
    row.update({
        'ch_id': int(ch_id),
        'to_call': str(getattr(conn, 'to_call_str', '') or ''),
        'port_id': getattr(conn, 'port_id', None),
        'port_name': str(getattr(conn, 'port_name', '') or ''),
        'link_ch': _int(getattr(link, 'ch_index', 0)) if link is not None else None,
        'time_start': _epoch(getattr(cli, 'time_start', None)),
        'cli_type': str(getattr(conn, 'cli_type', '') or ''),
        'cli_name': str(getattr(cli, 'cli_name', '') or ''),
        'cli_remote': bool(getattr(conn, 'cli_remote', False)),
        'link_holder_on': bool(getattr(conn, 'link_holder_on', False)),
        'link_holder_text': str(getattr(conn, 'link_holder_text', '') or '').replace('\r', '\n'),
        'link_holder_min': _int(getattr(conn, 'link_holder_interval', 0)),
        'link_holder_at': _float(getattr(conn, 'link_holder_timer', 0)),
        'userdb': _userdb_row(getattr(conn, 'user_db_ent', None)),
        'ft': _ft_rows(ch_id, conn),
    })
    return row
