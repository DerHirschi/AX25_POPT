"""
Learned link parameters of a peer as text, Tk-free (U7-6, KOORDINATION>USERDB-52; AX25_GEGENSTATION_PARAMETER.md 6
"station info"). Read only. Used by the frame in the user DB window, tab "Stations"; the node CLI can use the same
rows later.

    ports(records)                      port ids with a record, sorted
    record_for(records, port)           the record of that port or None
    table_rows(rec, lang, fmt_time, now) -> [(param text, value, range, confidence, samples, last), ...]
    info_line(rec, lang, fmt_time)      modulo, DAMA, software, links, first and last seen
    empty_text(lang, available, learning_on)

Records come from PeerParamsStore.get_all_ports(call) (UserDB/peer_params.py; semantics peer_params_model.py). Lower bounds (MaxFrame, Paclen) read
"at least n" unless the peer told them by XID. fmt_time(epoch) -> text is the caller's (e.g. the DE date format).
"""
from UserDB import peer_params_model as pp

PARAM_LABELS = {'t1': 'T1', 'resp': None, 't3': 'T3', 'n2': 'N2', 'maxframe_min': 'MaxFrame',
                'paclen_min': 'Paclen'}     # None: from the string table (pp_<param>)
ROW_ORDER = pp.PARAMS + ('maxframe_min', 'paclen_min')
TIMERS = ('t1', 'resp', 't3')
UNITS = {'t1': 's', 'resp': 's', 't3': 's'}


def _s(key, lang):
    from fnc.str_fnc import get_strTab
    return get_strTab(key, lang)


def ports(records) -> list:
    return sorted({rec['port'] for rec in records or () if rec and rec.get('port') is not None}, key=_port_key)


def _port_key(port):
    return (0, port, '') if isinstance(port, int) else (1, 0, str(port))


def record_for(records, port):
    for rec in records or ():
        if rec and rec.get('port') == port:
            return rec
    return None


def number_text(param, number) -> str:
    """ timers in seconds (two decimals below 1 s, else one), counts as whole numbers; '' for None """
    if number is None:
        return ''
    if param in TIMERS:
        number = float(number)
        text = f'{number:.2f}' if abs(number) < 1 else f'{number:.1f}'
        return f'{text} {UNITS[param]}'
    return str(int(round(float(number))))


def param_label(param, lang) -> str:
    label = PARAM_LABELS.get(param, param)
    return label if label is not None else _s('pp_' + param, lang)


def level_text(level, lang) -> str:
    return _s('pp_level_' + (level if level in pp.LEVELS else pp.LEVEL_UNKNOWN), lang)


def _value_text(val, lang) -> str:
    param = val['param']
    if val['value'] is None:
        return ''
    text = number_text(param, val['value'])
    if val['lower_bound']:
        text = _s('pp_at_least', lang).format(text)
    elif val['source'] == 'xid':
        text += ' (XID)'
    if val.get('adaptive'):
        text += ' · ' + _s('pp_adaptive', lang)
    return text


def _range_text(val) -> str:
    if val['lo'] is None or val['hi'] is None:
        return ''
    lo, hi = number_text(val['param'], val['lo']), number_text(val['param'], val['hi'])
    return lo if lo == hi else f'{lo} – {hi}'


def _samples_text(rec, param) -> str:
    """ measurements stored for param (value()['n'] is weighted, e.g. 0.5 for an unconfirmed response) """
    count = len((rec.get('samples') or {}).get(param) or ())
    return str(count) if count else ''


def table_rows(rec, lang: int, fmt_time, now=None) -> list:
    """ one row per parameter, in ROW_ORDER; empty list without a record """
    if rec is None:
        return []
    rows = []
    for param in ROW_ORDER:
        val = pp.value(rec, param, now)
        rows.append((param_label(param, lang), _value_text(val, lang), _range_text(val),
                     level_text(val['level'], lang), _samples_text(rec, param),
                     fmt_time(val['last']) if val['last'] else ''))
    return rows


def info_line(rec, lang: int, fmt_time) -> str:
    if rec is None:
        return ''
    plain = {row['param']: row['value'] for row in pp.display_rows(rec) if 'level' not in row}
    dama = plain.get('dama')
    dama_text = '' if dama is None else _s('pp_yes' if dama else 'pp_no', lang)
    return _s('pp_info', lang).format(plain.get('modulo') or '', dama_text, plain.get('sw') or '',
                                      plain.get('links') or 0,
                                      fmt_time(plain['first_seen']) if plain.get('first_seen') else '',
                                      fmt_time(plain['last_seen']) if plain.get('last_seen') else '')


def empty_text(lang: int, available: bool = True, learning_on: bool = True) -> str:
    """ text instead of the table: no DB/store, learning switched off, or nothing learned yet """
    if not available:
        return _s('pp_unavailable', lang)
    return _s('pp_none' if learning_on else 'pp_off', lang)
