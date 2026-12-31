"""
    PoPT - statistics provider 'sensors' (DEV-Automation S3b).

    History of the sensors of automation/sensors.py (CPU, system, IIO e.g. BME280, 1-Wire, GPIO
    inputs) from automation/sensor_history.py, current values from the sensor store.
    One metric per quantity (gauge, entity_type 'sensor'), the entities are the sensor names
    ('cpuTemp', 'sens.bme280.temp', '1wire-1' ...). Values metric, the reader converts (cfg/units).
    No Tk; read only; snapshot() only from memory.

    Spec: doc/specs/statistics_provider.txt
"""
import time

from automation import sensors as se
from automation.sensor_history import HISTORY
from core.statistics.periods import bucket_seconds, bucket_starts
from core.statistics.provider import StatProvider
from core.statistics.types import (ColumnDef, Entity, Kpi, MetricDef, PanelDef, Series, SeriesSet,
                                   Snapshot, Table, TableDef, ViewDef)

# two entity types (DEV-Statistik): the selection bar of a view lists only its own sensors
ENTITY_TYPE = 'sensor'              # environment: temperature, pressure, humidity (CPU, IIO, 1-Wire)
HOST_ENTITY_TYPE = 'host_sensor'    # host: free memory/disk, load, GPIO inputs
NOW_SLACK = 120.0

# metric id: (sensor kind, unit, cli label, factor store -> metric, entity type)
METRICS = {
    'temperature': (se.TEMPERATURE, 'temperature', 'Temp', 1.0, ENTITY_TYPE),
    'pressure': (se.PRESSURE, 'pressure', 'Pressure', 1.0, ENTITY_TYPE),
    'humidity': (se.HUMIDITY, 'humidity', 'Humidity', 1.0, ENTITY_TYPE),
    'percent': (se.PERCENT, 'percent', 'Free %', 1.0, HOST_ENTITY_TYPE),
    'load': (se.LOAD, 'number', 'Load', 1.0, HOST_ENTITY_TYPE),
    'level': (se.LEVEL, 'percent', 'GPIO on %', 100.0, HOST_ENTITY_TYPE),   # mean of 0/1 -> % 'on'
}
KIND_METRIC = {m[0]: mid for mid, m in METRICS.items()}
TYPE_KINDS = {etype: [m[0] for m in METRICS.values() if m[4] == etype] for etype in (ENTITY_TYPE, HOST_ENTITY_TYPE)}
STORE_UNIT = {se.TEMPERATURE: 'temperature', se.PRESSURE: 'pressure', se.HUMIDITY: 'humidity',
              se.PERCENT: 'percent', se.LOAD: 'number', se.LEVEL: 'count', se.DURATION: 's'}
FIXED_LABELS = {'cpuTemp': 'stat_k_sensors_cpu_temp', 'memFree': 'stat_e_sensors_mem_free',
                'diskFree': 'stat_k_sensors_disk_free', 'load': 'stat_m_sensors_load'}


def _tr(key: str) -> str:
    try:
        from cfg.popt_config import POPT_CFG
        from fnc.str_fnc import get_strTab
        return get_strTab(key, POPT_CFG.get_guiCFG_language())
    except Exception:
        return key


def entity_label(name: str, kind: str = None, tr=_tr) -> str:
    """ readable label, the id stays the technical name: 'BME280 Temperatur', '1-Wire 3', 'GPIO 23' """
    if name in FIXED_LABELS:
        return tr(FIXED_LABELS[name])
    if name.startswith('sens.') and name.count('.') >= 2:
        dev = name.split('.')[1].upper()
        mid = KIND_METRIC.get(kind)
        return f"{dev} {tr('stat_m_sensors_' + mid)}" if mid else dev
    if name.startswith('1wire-'):
        return f"1-Wire {name[6:]}"
    if name.startswith('gpio') and name[4:].isdigit():
        return f"GPIO {name[4:]}"
    return name


def _mean(acc):
    return acc[2] / acc[3] if acc and acc[3] else None


class SensorStatProvider(StatProvider):
    id = 'sensors'
    title_key = 'stat_area_sensors'
    order = 80
    public = False

    def __init__(self, store=None, history=None, clock=time.time):
        self._store = store or se.STORE
        self._history = history or HISTORY
        self._clock = clock

    # ---------------------------------------------------------------- description
    def available(self):
        if self._store.names() or self._history.names():
            return True, ''
        return False, 'stat_sensors_none'

    def metrics(self):
        return [MetricDef(mid, f'stat_m_sensors_{mid}', unit, 'gauge', entity_type=etype, cli_label=cli)
                for mid, (_kind, unit, cli, _f, etype) in METRICS.items()]

    def tables(self):
        return [TableDef('current', 'stat_t_sensors_current', [
            ColumnDef('sensor', 'stat_c_sensors_sensor', 'text', cli_label='Sensor'),
            ColumnDef('value', 'stat_c_sensors_value', 'number', cli_label='Value'),
            ColumnDef('unit', 'stat_c_sensors_unit', 'text', cli_label='Unit'),
            ColumnDef('age', 'stat_c_sensors_age', 's', cli_label='Age'),
            ColumnDef('status', 'stat_c_sensors_status', 'text', cli_label='Status'),
        ], default_sort='sensor', public=False)]

    def views(self):
        return [
            ViewDef('environment', 'stat_v_sensors_environment', [
                PanelDef('kpi', ['cpu_temp', 'env_temp', 'disk_free']),
                PanelDef('timeseries', ['temperature'], {'by_entity': True}),
                PanelDef('timeseries', ['pressure'], {'by_entity': True}),
                PanelDef('timeseries', ['humidity'], {'by_entity': True}),
            ]),
            ViewDef('system', 'stat_v_sensors_system', [
                PanelDef('timeseries', ['percent'], {'by_entity': True}),
                PanelDef('timeseries', ['load'], {'by_entity': True}),
                PanelDef('timeseries', ['level'], {'by_entity': True}),
            ]),
            ViewDef('current', 'stat_v_sensors_current', [
                PanelDef('table', ['current']),
            ]),
        ]

    # ---------------------------------------------------------------- data
    def entities(self, entity_type=ENTITY_TYPE, start=0.0, end=0.0):
        """ sensors of this type with data in the period (without a period: all known);
        by quantity (temperature first), then by name. Label readable, id = technical name. """
        wanted = TYPE_KINDS.get(entity_type)
        if not wanted:
            return []
        kinds = {}
        for name in self._history.names():
            kind = self._history.kind(name)
            if kind not in wanted:
                continue
            if start and end and not self._history.buckets(name, float(start), float(end), 'hour'):
                continue
            kinds[name] = kind
        if not (start and end):
            for name in self._store.names():
                rd = self._store.get(name)
                if rd is not None and rd.kind in wanted:
                    kinds.setdefault(name, rd.kind)
        names = sorted(kinds, key=lambda n: (wanted.index(kinds[n]), n))
        return [Entity(n, entity_label(n, kinds[n])) for n in names]

    def _names_for(self, kind, entity_ids):
        """ the window keeps ONE selection per provider, not per entity type: a selection from the
        view 'environment' (no host sensor in it) must not empty the view 'system' -> then all """
        names = self._history.names(kind)
        if entity_ids:
            wanted = set(entity_ids)
            etype = METRICS[KIND_METRIC[kind]][4]
            same_type = [n for n in self._history.names() if self._history.kind(n) in TYPE_KINDS[etype]]
            if wanted & set(same_type):
                names = [n for n in names if n in wanted]
        return names

    def series(self, query):
        res = query.resolution if query.resolution in ('minute', 'hour', 'day') else 'hour'
        buckets = bucket_starts(query.start, query.end, res)
        result = SeriesSet(resolution=res, buckets=buckets, source='sensors')
        cover = [0.0] * len(buckets)
        n_entities = 0
        for mid in query.metric_ids:
            if mid not in METRICS:
                continue
            kind, _unit, _cli, factor, _etype = METRICS[mid]
            for name in self._names_for(kind, query.entity_ids):
                data = self._history.buckets(name, query.start, query.end, res)
                values, vmin, vmax = [], [], []
                for idx, b in enumerate(buckets):
                    acc = data.get(b)
                    if not acc or not acc[3]:
                        values.append(None)
                        vmin.append(None)
                        vmax.append(None)
                        continue
                    values.append(round(_mean(acc) * factor, 3))
                    vmin.append(round(acc[0] * factor, 3))
                    vmax.append(round(acc[1] * factor, 3))
                    cover[idx] += min(1.0, acc[4] * 60.0 / bucket_seconds(b, res))
                result.series.append(Series(mid, values, entity_id=name, vmin=vmin, vmax=vmax))
                n_entities += 1
        if n_entities:
            result.coverage = [round(c / n_entities, 4) for c in cover]
        return result

    def coverage(self):
        return self._history.oldest()

    def _current_rows(self) -> list:
        now = self._clock()
        rows = []
        for name in self._store.names():
            rd = self._store.get(name)
            if rd is None or rd.kind == se.TEXT:       # rule variables (text) are no sensors
                continue
            value = self._store.value(name)
            age = round(max(0.0, now - rd.time), 1)
            status = rd.status if value is not None or rd.value is None else 'stale'
            if rd.value is None and rd.status == se.OK:
                status = 'n/a'
            elif rd.status != se.OK and getattr(rd, 'reason', '') not in ('', rd.status):
                status = f'{rd.status} ({rd.reason})'      # R83: 'error (crc)', 'error (power_on)'
            rows.append([name, value, STORE_UNIT.get(rd.kind, ''), age, status])
        return rows

    def table(self, table_id, start=None, end=None, entity_ids=None, limit=200):
        if table_id != 'current':
            return None
        if end is not None and float(end) < self._clock() - NOW_SLACK:
            return None                     # current values only for a period up to now
        rows = self._current_rows()
        if entity_ids:
            rows = [r for r in rows if r[0] in set(entity_ids)]
        return Table('current', rows=rows[:max(0, int(limit))])

    def _period_mean(self, name, start, end):
        if not name:
            return None, []
        res = 'minute' if end - start <= 48 * 3600 else 'hour'
        data = self._history.buckets(name, start, end, res)
        accs = [data[b] for b in sorted(data) if start - 3600 < b < end and data[b][3]]
        total = sum(a[2] for a in accs)
        count = sum(a[3] for a in accs)
        hours = self._history.buckets(name, start, end, 'hour')
        trend = [round(_mean(hours[b]), 2) for b in sorted(hours) if hours[b][3]][-24:]
        return (round(total / count, 2) if count else None), trend

    def _env_temp_name(self):
        names = [n for n in self._history.names(se.TEMPERATURE) if n != 'cpuTemp']
        iio = [n for n in names if n.startswith('sens.')]
        return (iio or names or [None])[0]

    def kpis(self, start=None, end=None):
        """ mean over the period from the history (trend: hourly means, last 24) """
        end = self._clock() if end is None else float(end)
        start = end - 86400 if start is None else float(start)
        out = []
        for kid, key, name, unit, cli in (
                ('cpu_temp', 'stat_k_sensors_cpu_temp', 'cpuTemp', 'temperature', 'CPU temp'),
                ('env_temp', 'stat_k_sensors_env_temp', self._env_temp_name(), 'temperature', 'Temp'),
                ('disk_free', 'stat_k_sensors_disk_free', 'diskFree', 'percent', 'Disk free')):
            value, trend = self._period_mean(name, start, end)
            severity = 'ok'
            if kid == 'disk_free' and value is not None and value < 10:
                severity = 'warn'
            if kid == 'cpu_temp' and value is not None and value >= 75:
                severity = 'warn'
            out.append(Kpi(kid, key, value, unit, trend=trend, severity=severity, cli_label=cli,
                           public=False))
        return out

    def snapshot(self):
        """ state NOW from memory: current table + current values """
        rows = self._current_rows()
        return Snapshot(ts=self._clock(), tables=[Table('current', rows=rows)],
                        state={'sensors': {r[0]: r[1] for r in rows}})


def make(popt_core=None):
    return SensorStatProvider()
