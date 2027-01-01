"""
    PoPT - statistics: CSV export of a SeriesSet or Table (user decision question 12).

    dialect 'rfc4180': comma, CRLF, decimal point, quotes as needed (RFC 4180)
    dialect 'excel_de': semicolon, CRLF, decimal comma, UTF-8 BOM (opens directly in a German
                        Excel/LibreOffice)
    Times are local 'YYYY-MM-DD HH:MM:SS'; values are raw (metric, unformatted), None -> empty.
    Text cells (callsigns, comments from radio data) that start with = + - @ TAB or CR get a
    leading ' so spreadsheets do not run them as formulas (CSV injection); numbers stay as they are.
    fileobj: text file opened with newline='' and encoding='utf-8'.
"""
import csv
from datetime import datetime

from core.statistics.types import ROW_CSV

DIALECTS = ('rfc4180', 'excel_de')
_FORMULA_START = ('=', '+', '-', '@', '\t', '\r')


def _safe_text(text) -> str:
    text = str(text)
    if text.startswith(_FORMULA_START):
        return "'" + text
    return text


def _fmt_num(val, dialect):
    if val is None:
        return ''
    if isinstance(val, bool):
        return '1' if val else '0'
    if isinstance(val, float):
        text = repr(round(val, 6))
        if text.endswith('.0'):
            text = text[:-2]
        return text.replace('.', ',') if dialect == 'excel_de' else text
    if isinstance(val, int):
        return str(val)
    return _safe_text(val)


def _writer(fileobj, dialect):
    if dialect not in DIALECTS:
        raise ValueError(f'unknown CSV dialect {dialect!r}')
    if dialect == 'excel_de':
        fileobj.write('﻿')
        return csv.writer(fileobj, delimiter=';', lineterminator='\r\n', quoting=csv.QUOTE_MINIMAL)
    return csv.writer(fileobj, delimiter=',', lineterminator='\r\n', quoting=csv.QUOTE_MINIMAL)


def write(fileobj, data, dialect: str = 'rfc4180', labels: dict = None) -> int:
    """ Writes data, returns the number of data rows. labels: {metric/column id: header text} """
    labels = labels or {}
    out = _writer(fileobj, dialect)
    if hasattr(data, 'buckets'):            # SeriesSet
        heads = ['time']
        for ser in data.series:
            name = labels.get(ser.metric_id, ser.metric_id)
            heads.append(_safe_text(f'{name} [{ser.entity_id}]' if ser.entity_id is not None else name))
        out.writerow(heads)
        for idx, bucket in enumerate(data.buckets):
            row = [datetime.fromtimestamp(bucket).strftime('%Y-%m-%d %H:%M:%S')]
            for ser in data.series:
                row.append(_fmt_num(ser.values[idx] if idx < len(ser.values) else None, dialect))
            out.writerow(row)
        return len(data.buckets)
    # Table
    rows = 0
    if labels.get('__columns__'):
        out.writerow([_safe_text(c) for c in labels['__columns__']])
    for row in data.rows:
        out.writerow([_fmt_num(ROW_CSV.get(v, v) if isinstance(v, str) else v, dialect) for v in row])
        rows += 1
    if data.total and data.rows and str(data.total[0] or '').strip():
        # WEB-76: only a labelled total row ('Total ...'), never an unlabelled one, never on no data; a key label
        # ('stat_sec_top_sum|20') as 'Total'
        cells = list(data.total)
        if str(cells[0]).startswith('stat_'):
            cells[0] = 'Total'
        out.writerow([_fmt_num(v, dialect) for v in cells])
    return rows
