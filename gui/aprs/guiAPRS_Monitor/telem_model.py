"""
    PoPT - APRS monitor telemetry tab, model (PRIO 37 T2, SKIZZE_APRS_TELEMETRIE §3.2). Tk-free.

    Works on copies from ax25aprs.aprs_telemetry.TelemetryStore (stations(), reports(), definition()):
    station list rows, the curves of the analog channels (converted with EQNS, names/units from PARM/UNIT),
    the bit lamps of the newest report and the rows for the detail tab. Receive and display only.
"""
from datetime import datetime

from ax25aprs.aprs_telemetry import ANALOG_N, BITS_N, apply_definition, new_definition, parse_base91, parse_report

PERIODS = (('1h', 3600.0), ('24h', 86400.0), ('all', None))
PERIOD_DEFAULT = '1h'


def period_seconds(name):
    return dict(PERIODS).get(name, dict(PERIODS)[PERIOD_DEFAULT])


def fmt_time(epoch) -> str:
    try:
        return datetime.fromtimestamp(float(epoch)).strftime('%H:%M:%S')
    except (TypeError, ValueError, OverflowError, OSError):
        return ''


def fmt_value(value) -> str:
    if value is None:
        return '–'
    text = f'{value:.3f}'.rstrip('0').rstrip('.')
    return text if text not in ('-0', '') else '0'


def raw_line(report: dict) -> str:
    """ T2 'copy last report': the report in T# form (raw values, missing ones empty, as in APRS101 ch. 13);
    a Base91 report from a position comment comes out in the same form """
    if not report:
        return ''
    values = [fmt_value(v) if v is not None else '' for v in report.get('analog', ())]
    text = f"T#{report.get('seq', '')}," + ','.join(values)
    if report.get('bits'):
        text += ',' + report['bits']
    if report.get('comment'):
        text += report['comment'] if report.get('bits') else ',' + report['comment']
    return text


def channel_counts(report: dict) -> str:
    """ '5+8': analog values present + bits present """
    analog = sum(1 for v in (report or {}).get('analog', ()) if v is not None)
    return f"{analog}+{len((report or {}).get('bits', ''))}"


def station_rows(stations: list, reports_of, tr) -> list:
    """ SortableTree rows (iid, values, tags): call, title, seq, last time, channels, source.
    reports_of(call) -> reports (only the newest one is used) """
    rows = []
    for st in stations or ():
        last = (reports_of(st['call']) or [{}])[-1]
        title = st.get('title') or (tr('aprs_tel_no_def') if not st.get('defined') else '')
        tags = () if st.get('defined') else ('off',)
        rows.append((st['call'], (st['call'], title, st.get('seq', ''), fmt_time(st.get('time')),
                                  channel_counts(last), st.get('source', '')), tags))
    return rows


def converted(reports: list, defn: dict) -> list:
    """ [(time, apply_definition result)] in time order """
    return [(r.get('time', 0.0), apply_definition(defn, r)) for r in reports or ()]


def channel_series(reports: list, defn: dict, since=None) -> list:
    """ analog channels with at least one value: [(idx, name, unit, times, values)]; missing value -> None
    (a gap in the curve) """
    rows = [(t, v) for t, v in converted(reports, defn) if since is None or t >= since]
    out = []
    for idx in range(ANALOG_N):
        values = [v['analog'][idx][1] for _t, v in rows]
        if all(x is None for x in values):
            continue
        name, _value, unit, _raw = rows[0][1]['analog'][idx]
        out.append((idx, name, unit, [t for t, _v in rows], values))
    return out


def channel_names(defn: dict) -> list:
    """ the five analog names for the check boxes """
    values = apply_definition(defn, {'analog': [None] * ANALOG_N, 'bits': ''})
    return [(name, unit) for name, _v, unit, _raw in values['analog']]


def latest_lines(reports: list, defn: dict) -> list:
    """ newest report: ['Battery 10.348 v/100', ...] for the info line """
    if not reports:
        return []
    values = apply_definition(defn, reports[-1])
    return [f'{name} {fmt_value(value)} {unit}'.rstrip() for name, value, unit, _raw in values['analog']
            if value is not None]


def bit_lamps(reports: list, defn: dict) -> list:
    """ newest report: [(name, active, label)] for the bits it carries """
    if not reports:
        return []
    values = apply_definition(defn, reports[-1])
    return [(name, active, label) for name, bit, active, label in values['bits'] if bit][:BITS_N]


def bit_history(reports: list, defn: dict, idx: int, last_n: int = 20) -> str:
    """ tooltip: the last n states of one bit, oldest first ('●' active, '○' not, '·' missing) """
    out = []
    for _t, values in converted(reports[-last_n:], defn):
        _name, bit, active, _label = values['bits'][idx]
        out.append('·' if not bit else ('●' if active else '○'))
    return ''.join(out)


def detail_rows(pack: dict, definition_of, tr) -> list:
    """ detail tab: rows for a T# report (channels converted) or a PARM/UNIT/EQNS/BITS message.
    definition_of(call) -> definition dict; [] for other packets """
    fmt = (pack or {}).get('format', '')
    report = None
    if fmt == 'telemetry':
        report = parse_report(pack.get('telemetry_raw', ''))
    elif isinstance((pack or {}).get('telemetry'), dict):         # T3: Base91 in a position comment
        raw = str(pack.get('raw', '') or '')
        report = parse_base91(raw.split(':', 1)[1] if ':' in raw else '')
    if fmt == 'telemetry' or report is not None:
        if report is None:
            return []
        defn = definition_of(pack.get('from', '')) or new_definition()
        values = apply_definition(defn, report)
        rows = [(tr('aprs_tel_seq'), str(report['seq']) + (f"  ({defn['title']})" if defn.get('title') else ''))]
        for name, value, unit, raw in values['analog']:
            if raw is None:
                continue
            text = f'{fmt_value(value)} {unit}'.rstrip()
            if value != raw:
                text += f"   ({tr('aprs_tel_raw')} {fmt_value(raw)})"
            rows.append((name, text))
        lamps = [f"{'●' if active else '○'} {name}" for name, bit, active, _l in values['bits'] if bit]
        if lamps:
            rows.append((tr('aprs_tel_bits'), '  '.join(lamps)))
        if report.get('comment'):
            rows.append((tr('aprs_mon_c_text'), report['comment']))
        return rows
    if fmt == 'telemetry-message':
        parts = [k[1:] for k in ('tPARM', 'tUNIT', 'tEQNS', 'tBITS') if k in pack]
        return [(tr('aprs_tel_def_for'), f"{pack.get('addresse', '')}  ({', '.join(parts)})")]
    return []
