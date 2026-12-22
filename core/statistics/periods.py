"""
    PoPT - statistics: periods, resolutions and buckets (local time, like the statistic tables).

    period('24h') -> (start, end) in epoch seconds; auto_resolution() picks minute/hour/day so a
    graph gets a sensible number of points; bucket_starts()/bucket_of() map times to buckets.
    Day buckets start at local midnight (DST-safe via datetime arithmetic, 23 h / 25 h days). Minute and hour
    buckets step in epoch seconds from a local clock boundary: the missing hour in March gets no bucket, the
    repeated hour in October two (a naive datetime step merged the one and doubled the other).
"""
import time
from datetime import datetime, timedelta

PERIODS = {
    '1h': timedelta(hours=1),
    '24h': timedelta(hours=24),
    '7d': timedelta(days=7),
    '30d': timedelta(days=30),
    '1y': timedelta(days=365),
}
STEP = {'minute': 60, 'hour': 3600}
MAX_POINTS = {'minute': 24 * 60, 'hour': 31 * 24}


def period(name: str, now: float = None):
    """ Standard period ending now: (start, end) epoch seconds. Unknown name -> ValueError. """
    if name not in PERIODS:
        raise ValueError(f'unknown period {name!r}')
    end = time.time() if now is None else float(now)
    span = PERIODS[name]
    if span <= timedelta(days=1):
        return end - span.total_seconds(), end          # '1h' / '24h': real hours, also on DST days
    start = datetime.fromtimestamp(end) - span          # days: same local clock time n days back
    return start.timestamp(), end



def month_range(year: int, month: int):
    """ Calendar month in local time: (start, end) epoch seconds, end exclusive (first second of the next
    month). month 1..12, else ValueError. """
    if not 1 <= int(month) <= 12:
        raise ValueError(f'month {month!r} not in 1..12')
    start = datetime(int(year), int(month), 1)
    end = datetime(int(year) + (month == 12), 1 if month == 12 else int(month) + 1, 1)
    return start.timestamp(), end.timestamp()

def auto_resolution(start: float, end: float, oldest: dict = None) -> str:
    """ Finest resolution with at most MAX_POINTS buckets that still has data at start
    (oldest: {resolution: oldest epoch second} from the provider's coverage()). A resolution whose data begins
    after start gives way to the coarser one only if that reaches further back (in-memory rings report the
    same oldest hour for 'hour' and 'day': a young ring stays hourly instead of one or two day bars). """
    span = max(0.0, end - start)
    oldest = oldest or {}
    for res in ('minute', 'hour'):
        if span / STEP[res] > MAX_POINTS[res]:
            continue
        first = oldest.get(res)
        coarser = oldest.get(_coarser(res))
        if first is not None and first > start and coarser is not None and coarser < first:
            continue
        return res
    return 'day'


def _coarser(res: str) -> str:
    return {'minute': 'hour', 'hour': 'day'}.get(res, 'day')


def floor_dt(dt: datetime, resolution: str) -> datetime:
    if resolution == 'minute':
        return dt.replace(second=0, microsecond=0)
    if resolution == 'hour':
        return dt.replace(minute=0, second=0, microsecond=0)
    return dt.replace(hour=0, minute=0, second=0, microsecond=0)


def _next(dt: datetime, resolution: str) -> datetime:
    if resolution == 'day':
        return floor_dt(dt + timedelta(hours=26), 'day')        # DST: 23 h / 25 h days
    return datetime.fromtimestamp(dt.timestamp() + STEP[resolution])    # epoch step keeps fold (DST)


def bucket_starts(start: float, end: float, resolution: str) -> list:
    """ Epoch seconds of all bucket starts that overlap [start, end). """
    out = []
    first = floor_dt(datetime.fromtimestamp(start), resolution).timestamp()
    if resolution in STEP:
        step = STEP[resolution]
        ts = first
        while ts < end:
            out.append(ts)
            ts += step
        return out
    dt = datetime.fromtimestamp(first)
    end_dt = datetime.fromtimestamp(end)
    while dt < end_dt:
        out.append(dt.timestamp())
        dt = _next(dt, resolution)
    return out


def bucket_seconds(bucket_start: float, resolution: str) -> float:
    if resolution in STEP:
        return float(STEP[resolution])
    dt = datetime.fromtimestamp(bucket_start)
    return _next(dt, resolution).timestamp() - bucket_start


def bucket_of(dt: datetime, resolution: str) -> float:
    """ bucket start of dt. A naive local time in the repeated October hour is the first pass (fold 0), unless
    dt comes from datetime.fromtimestamp (fold set): database time texts of both passes share one bucket. """
    return floor_dt(dt, resolution).timestamp()
