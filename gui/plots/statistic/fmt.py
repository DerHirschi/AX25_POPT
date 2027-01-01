"""
    PoPT - statistics window: value formatting and chart data (Tk-free, no Tk/matplotlib/gui imports).

    Units come from the providers as metric base units (core/statistics: count, bytes, percent, ms, s,
    distance km, temperature °C, pressure hPa, wind km/h, rain mm, humidity %); conversion to the user's
    unit system only here, through cfg/units.py.
"""
import math
from datetime import datetime

import cfg.units as units
import fnc.date_fmt as date_fmt  # PRIO 184 (rest d): the date format of the GUI

UNIT_FMT = {
    'distance': units.fmt_distance,
    'temperature': units.fmt_temperature,
    'pressure': units.fmt_pressure,
    'wind': units.fmt_wind,
    'rain': units.fmt_rain,
}


def fmt_bytes(num) -> str:
    num = float(num or 0)
    for limit, div, unit in ((10000, 1, 'B'), (10_000_000, 1024, 'kB'), (10_000_000_000, 1048576, 'MB')):
        if abs(num) < limit:
            return f'{num / div:.0f} {unit}' if div == 1 else f'{num / div:.1f} {unit}'
    return f'{num / 1073741824:.1f} GB'


def fmt_count(num) -> str:
    num = float(num)
    if not math.isfinite(num):
        return '–'
    if num == int(num):
        return f'{int(num):,}'.replace(',', ' ')       # thin space: readable in every language
    return f'{num:.1f}'


def fmt_value(value, unit: str, unit_cfg=None) -> str:
    """ value in base unit -> text in the user's units; None -> '–' """
    if value is None:
        return '–'
    try:
        value = float(value)
    except (TypeError, ValueError):
        return str(value)
    if not math.isfinite(value):
        return '–'
    if unit == 'bytes':
        return fmt_bytes(value)
    if unit == 'bytes_s':
        return fmt_bytes(value) + '/s'
    if unit in ('percent', 'humidity'):
        return f'{value:.1f} %'
    if unit == 'ok':                    # state: 1 = fine, 0 = not (L18 database); the tile colour says more
        return '✔' if value else '✘'
    if unit == 'ms':
        return f'{value:.0f} ms'
    if unit == 's':
        return f'{value:.0f} s' if value < 120 else f'{value / 60:.1f} min'
    if unit in UNIT_FMT:
        return UNIT_FMT[unit](value, unit_cfg)
    return fmt_count(value)


def axis_unit(unit: str, unit_cfg=None) -> str:
    """ label suffix for a chart axis (values on the axis stay in display units, see to_display) """
    return {
        'bytes': 'B', 'bytes_s': 'B/s', 'percent': '%', 'humidity': '%', 'ms': 'ms', 's': 's',
        'distance': units.distance_unit(unit_cfg), 'temperature': units.temperature_unit(unit_cfg),
        'pressure': units.pressure_unit(unit_cfg), 'wind': units.speed_unit(unit_cfg),
        'rain': units.rain_unit(unit_cfg),
    }.get(unit, '')


def is_finite(value) -> bool:
    """ a number that can be drawn (not None, NaN, inf, bool or text) """
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def to_display(value, unit: str, unit_cfg=None):
    """ base unit -> display unit (number) for chart axes; None for no value, NaN, inf or a non-number """
    if not is_finite(value):
        return None
    conv = {
        'distance': units.to_display_distance, 'temperature': units.to_display_temperature,
        'pressure': units.to_display_pressure, 'wind': units.to_display_speed, 'rain': units.to_display_rain,
    }.get(unit)
    return conv(value, unit_cfg) if conv else value


def delta_pct(value, compare):
    """ change in % against the comparison value; None when not computable """
    if not is_finite(value) or not is_finite(compare) or compare == 0:
        return None
    return (float(value) - float(compare)) / abs(float(compare)) * 100.0


def fmt_delta(delta) -> str:
    if delta is None:
        return ''
    arrow = '▲' if delta > 0.05 else ('▼' if delta < -0.05 else '=')
    return f'{arrow} {delta:+.1f} %'


def bucket_labels(buckets, resolution: str) -> list:
    fmt = date_fmt.pattern({'minute': '%H:%M', 'hour': '%d.%m.\n%H:00', 'day': '%d.%m.%y'}.get(
        resolution, '%d.%m.\n%H:00'))
    return [datetime.fromtimestamp(b).strftime(fmt) for b in buckets]


MEAN_KINDS = ('gauge', 'ratio')             # combined over entities/cells as mean; counter: sum; peak: max


def combine_by_metric(series_set, metric_ids, kinds=None, entity_id=None) -> dict:
    """ {metric id: [value per bucket]} over all entities (or only entity_id): counter summed,
    peak as maximum, gauge/ratio as mean (kinds: {metric id: MetricDef.kind}); None = no data """
    out = {}
    width = len(series_set.buckets) if series_set else 0
    for metric_id in metric_ids:
        kind = (kinds or {}).get(metric_id, 'counter')
        acc = [None] * width
        num = [0] * width
        for ser in (series_set.series if series_set else []):
            if ser.metric_id != metric_id or (entity_id is not None and ser.entity_id != entity_id):
                continue
            for idx, val in enumerate(ser.values[:width]):
                if not is_finite(val):
                    continue                # None, NaN, inf, text: no data
                num[idx] += 1
                if acc[idx] is None:
                    acc[idx] = float(val)
                elif kind == 'peak':
                    acc[idx] = max(acc[idx], val)
                else:
                    acc[idx] += val
        if kind in MEAN_KINDS:
            acc = [None if v is None else v / num[i] for i, v in enumerate(acc)]
        out[metric_id] = acc
    return out


def sum_by_metric(series_set, metric_ids) -> dict:
    """ {metric id: [value per bucket]} summed over all entities (None = no data in any entity) """
    return combine_by_metric(series_set, metric_ids)


def _clean(values) -> list:
    """ None for everything that cannot be drawn (NaN, inf, text) """
    return [v if is_finite(v) else None for v in values]


def by_entity(series_set, metric_id, entity_ids=None) -> list:
    """ [(entity id, values, vmin, vmax)] of one metric, in the provider's order (or entity_ids') """
    width = len(series_set.buckets) if series_set else 0
    found = {}
    for ser in (series_set.series if series_set else []):
        if ser.metric_id == metric_id and ser.entity_id not in found:
            found[ser.entity_id] = (ser.entity_id, _clean(ser.values[:width]),
                                    _clean(ser.vmin[:width]) if ser.vmin else None,
                                    _clean(ser.vmax[:width]) if ser.vmax else None)
    order = [e for e in (entity_ids or []) if e in found] or list(found)
    return [found[e] for e in order]


def bucket_pos(buckets, ts):
    """ x position (bucket index, fractional) of a time stamp on a time chart; None outside """
    if not buckets:
        return None
    step = buckets[1] - buckets[0] if len(buckets) > 1 else 3600.0
    if ts < buckets[0] or ts >= buckets[-1] + step:
        return None
    for idx in range(len(buckets) - 1, -1, -1):
        if ts >= buckets[idx]:
            nxt = buckets[idx + 1] if idx + 1 < len(buckets) else buckets[idx] + step
            return idx - 0.5 + (ts - buckets[idx]) / (nxt - buckets[idx])
    return None


def totals(values) -> float:
    return sum(v for v in values if v is not None)


def weekday_hour_matrix(buckets, values, mean: bool = False):
    """ hour buckets -> 7 x 24 sums, or means (gauges) (row 0 = Monday); cells without data are None """
    matrix = [[None] * 24 for _ in range(7)]
    count = [[0] * 24 for _ in range(7)]
    for ts, val in zip(buckets, values):
        if val is None:
            continue
        dt = datetime.fromtimestamp(ts)
        cell = matrix[dt.weekday()][dt.hour]
        matrix[dt.weekday()][dt.hour] = (cell or 0.0) + val
        count[dt.weekday()][dt.hour] += 1
    if mean:
        matrix = [[None if v is None else v / count[d][h] for h, v in enumerate(row)] for d, row in enumerate(matrix)]
    return matrix
