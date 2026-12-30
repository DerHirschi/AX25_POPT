"""
R83 N3: the model of the dialog "carrier protection" (carrier_views) - the answer of ext.carrier as rows with a sign
and a text, Tk-free (B-0049). The states are those of ax25/ax25_ports/carrier_guard (names only, no import of the
port side). Python >= 3.8.
"""
STATE_TAGS = {'off': 'off', 'no_source': 'wait', 'ok': 'up', 'check': 'wait', 'pause': 'wait', 'locked': 'down'}
STATE_KEYS = {'off': 'cg_st_off', 'no_source': 'cg_st_no_source', 'ok': 'cg_st_ok', 'check': 'cg_st_check',
              'pause': 'cg_st_pause', 'locked': 'cg_st_locked'}
SOURCE_KEYS = {'dw': 'cg_src_dw', 'gpio': 'cg_src_gpio', '6pack': 'cg_src_6pack', '': 'cg_src_none'}
RESULT_KEYS = {'released': 'cg_res_released', 'failed': 'cg_res_failed', '': 'cg_res_open'}


def _num(value, default=0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _fmt(value) -> str:
    value = _num(value)
    return str(int(value)) if value == int(value) else f'{value:.1f}'


def rows_of(answer) -> list:
    """ the ports of ext.carrier, sorted by id; anything broken is left out """
    ports = answer.get('ports') if isinstance(answer, dict) else None
    out = []
    for row in ports if isinstance(ports, list) else []:
        if not isinstance(row, dict) or isinstance(row.get('id'), bool) or not isinstance(row.get('id'), int):
            continue
        out.append(dict(row, state=row.get('state') if row.get('state') in STATE_TAGS else 'off'))
    return sorted(out, key=lambda r: r['id'])


def port_label(row: dict) -> str:
    name = str(row.get('name') or '').strip()
    return f"{row['id']} {name}" if name else str(row['id'])


def state_text(get, row: dict) -> tuple:
    """ (show_state tag, text) of one port: its state in one short line """
    state = row.get('state', 'off')
    source = get(SOURCE_KEYS.get(row.get('source') or '', 'cg_src_none'))
    text = get(STATE_KEYS[state]).format(max_s=_fmt(row.get('max_s')), source=source,
                                        pause_s=_fmt(row.get('pause_s')), trips=int(_num(row.get('trips'))))
    return STATE_TAGS[state], text


def last_text(get, row: dict) -> str:
    """ the last trip of the port ('' without one): the tooltip of its state """
    last = row.get('last')
    if not isinstance(last, dict):
        return ''
    return get('cg_last').format(held_s=_fmt(last.get('held_s')), min=int(_num(last.get('age_s')) // 60),
                                 result=get(RESULT_KEYS.get(last.get('result') or '', 'cg_res_open')))


def can_release(row: dict) -> bool:
    return row.get('state') == 'locked'
