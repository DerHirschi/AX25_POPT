"""
    PoPT - APRS monitor analysis tab, text model (PRIO 23 G5, SKIZZE_APRS_GUI §3.5). Tk-free.

    analysis_lines(snapshot, tr) turns APRSmonStats.snapshot() into lines of (text, tag) pieces for the
    analysis tab; tr(key) -> text. Tags: 'label', 'num', 'dim', 'sent', 'notsent', 'spark'.
"""
from ax25aprs.aprs_decisions import DIGI_CODES, IGATE_CODES, SENT_CODES

SPARK = '▁▂▃▄▅▆▇█'
TYPE_ORDER = ('pos', 'wx', 'msg', 'obj', 'status', 'telem', 'other')
BAR_WIDTH = 20
SPARK_MIN_WIDTH = 30
# RF -> IS decisions of the IGate (the ig_rf_* codes are IS -> RF)
IGATE_RF_TO_IS = tuple(c for c in IGATE_CODES if not c.startswith('ig_rf_'))
IGATE_IS_TO_RF = tuple(c for c in IGATE_CODES if c.startswith('ig_rf_'))


def fmt_int(n) -> str:
    """ 1284 -> '1 284' (narrow no-break space) """
    try:
        return f'{int(n):,}'.replace(',', ' ')
    except (TypeError, ValueError):
        return '0'


def sparkline(values) -> str:
    values = [max(0, int(v or 0)) for v in (values or ())]
    if not values:
        return ''
    top = max(values)
    if top == 0:
        return SPARK[0] * len(values)
    return ''.join(SPARK[min(len(SPARK) - 1, v * (len(SPARK) - 1) // top)] if v else ' ' for v in values)


def type_shares(types: dict) -> list:
    """ [(type, count, percent)] in TYPE_ORDER, only types seen """
    total = sum(int(v) for v in (types or {}).values())
    if not total:
        return []
    keys = [t for t in TYPE_ORDER if types.get(t)] + sorted(t for t in types if t not in TYPE_ORDER and types[t])
    return [(t, int(types[t]), 100.0 * int(types[t]) / total) for t in keys]


def decision_split(counts: dict, codes) -> tuple:
    """ (sent, not_sent, [(code, n)] of the not sent reasons, most first) for the codes of one part """
    counts = {c: int(n) for c, n in (counts or {}).items() if c in codes and n}
    sent = sum(n for c, n in counts.items() if c in SENT_CODES)
    reasons = sorted(((c, n) for c, n in counts.items() if c not in SENT_CODES), key=lambda cn: (-cn[1], cn[0]))
    return sent, sum(n for _, n in reasons), reasons


def _calls(pairs) -> list:
    out = []
    for i, (call, n) in enumerate(pairs or ()):
        if i:
            out.append((' · ', 'dim'))
        out += [(str(call), ''), (f' {fmt_int(n)}', 'num')]
    return out or [('–', 'dim')]


def analysis_lines(snap: dict, tr) -> list:
    """ [[(text, tag), ...], ...] one list per line """
    if not snap:
        return [[(tr('aprs_ana_no_data'), 'dim')]]
    lines = []
    total = snap.get('total', 0)
    lines.append([(tr('aprs_ana_packets') + '\t', 'label'),
                  (fmt_int(total), 'num'), (f"  ({snap.get('per_min', 0.0):.1f}/min)", 'dim'),
                  ('   RF ', 'label'), (fmt_int(snap.get('rf', 0)), 'num'),
                  ('   IS ', 'label'), (fmt_int(snap.get('is', 0)), 'num')])
    for label, key in (('RF/min', 'series_rf'), ('IS/min', 'series_is')):
        values = snap.get(key) or []
        stretch = max(1, SPARK_MIN_WIDTH // max(1, len(values)))       # 10 minutes: 3 characters each
        lines.append([(label + '\t', 'label'), (sparkline([v for v in values for _ in range(stretch)]), 'spark')])
    lines.append([])
    lines.append([(tr('aprs_ana_types'), 'label')])
    for typ, n, pct in type_shares(snap.get('types', {})):
        bar = '█' * max(1, int(round(pct * BAR_WIDTH / 100.0)))
        lines.append([('   ' + tr(f'aprs_mon_t_{typ}') + '\t', ''), (f'{pct:5.1f} %  ', 'num'), (bar, 'spark'),
                      (f'  {fmt_int(n)}', 'dim')])
    lines.append([])
    lines.append([(tr('aprs_ana_loudest') + '\t', 'label')] + _calls(snap.get('stations')))
    lines.append([(tr('aprs_ana_digis') + '\t', 'label')] + _calls(snap.get('digis')))
    dupes = snap.get('dupes', 0)
    pct = f' ({100.0 * dupes / total:.0f} %)' if total else ''
    lines.append([(tr('aprs_ana_dupes') + '\t', 'label'), (fmt_int(dupes), 'num'), (pct, 'dim')])
    lines.append([(tr('aprs_ana_errors') + '\t', 'label'), (fmt_int(snap.get('parse_errors', 0)), 'num'),
                  ('  ' + tr('aprs_ana_errors_hint'), 'dim')])
    lines.append([])
    for title, counts, codes in (('aprs_ana_igate_is', snap.get('igate'), IGATE_RF_TO_IS),
                                 ('aprs_ana_igate_rf', snap.get('igate'), IGATE_IS_TO_RF),
                                 ('aprs_ana_digi', snap.get('digi'), DIGI_CODES)):
        sent, not_sent, reasons = decision_split(counts, codes)
        lines.append([(tr(title) + '\t', 'label'), (fmt_int(sent), 'sent'), (' ' + tr('aprs_ana_sent'), ''),
                      (' · ', 'dim'), (fmt_int(not_sent), 'notsent'), (' ' + tr('aprs_ana_not_sent'), '')])
        for code, n in reasons:
            lines.append([('\t', ''), (f'{fmt_int(n):>6}  ', 'num'), (tr(f'aprs_dec_{code}'), 'dim')])
    return lines


def error_rows(errors: list, fmt_time) -> list:
    """ newest first: (time text, port, error, raw) """
    return [(fmt_time(e.get('time', 0)), str(e.get('port_id', '')), str(e.get('error', '')), str(e.get('raw', '')))
            for e in reversed(errors or [])]
