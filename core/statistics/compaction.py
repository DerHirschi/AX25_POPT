"""
S2b (a): compaction of the port statistic in the night job of DEV-Core (core/db_nightjob.py, KOORDINATION-44,
CORE>STATISTIK-14). Tk-free, standard library only.

  minutes older than minute_keep_days  -> hour rows   (DEV-DB stat_roll_up('hour'))
  hours   older than hour_keep_days    -> day rows    (stat_roll_up('day'))
  0 = never. Factory 30 / 400 days.

stat_roll_up MOVES the rows of a range in ONE transaction (insert into the level above + delete), so nothing is
deleted that was not rolled up first. Minutes go one hour, hours one local day per call: the write lock stays
short (~20 ms for an hour of 6 ports); should_stop() is asked between two portions (program end). Rows the roll-up leaves (port ids outside 0..MAX_PORTS-1, never shown) are
deleted with stat_delete_older only after every portion of the range was rolled up without an error. The run time
table StatUptime (busy_pct gaps) is cut at the hour limit too: day buckets do not need it.
The port provider reads all levels (S2b b, 2321e95d), so views and the month report stay complete.
"""
import time
from datetime import date, datetime, timedelta

from cfg.logger_config import logger

CFG_KEY = 'stat_compaction'             # POPT_CFG section (DEV-Config), local only
DEFAULTS = {'minute_keep_days': 30, 'hour_keep_days': 400}
KEEP_RANGE = (2, 3650)                  # 0 = never; else days in this range
# (level written, level read, cfg key, portion per stat_roll_up call): minutes go one hour at a time (lock ~20 ms
# instead of ~420 ms for a day of 6 ports, DB>STATISTIK-12), hours one day at a time
STEPS = (('hour', 'minute', 'minute_keep_days', timedelta(hours=1)),
         ('day', 'hour', 'hour_keep_days', timedelta(days=1)))


def compaction_cfg(raw) -> dict:
    """ settings over the factory values; unreadable -> factory value, 1 -> 2, above 3650 -> 3650 """
    cfg = dict(DEFAULTS)
    if isinstance(raw, dict):
        for key in DEFAULTS:
            try:
                val = int(raw.get(key, cfg[key]))
            except (TypeError, ValueError):
                continue
            # like cfg/stat_compaction_cfg.normalize (DEV-Config e916ff42): 0 = never, else clamped
            cfg[key] = 0 if val <= 0 else min(KEEP_RANGE[1], max(KEEP_RANGE[0], val))
    return cfg


def read_cfg() -> dict:
    try:
        from cfg.popt_config import POPT_CFG
        return compaction_cfg(POPT_CFG.get_CFG_by_key(CFG_KEY))
    except Exception:       # tools/tests without the PoPT config, or the key not there yet: factory values
        return dict(DEFAULTS)


def _midnight(day: date) -> datetime:
    return datetime(day.year, day.month, day.day)


def _parse(text):
    if isinstance(text, datetime):
        return text
    return datetime.strptime(str(text)[:19], '%Y-%m-%d %H:%M:%S')


def compact(db, cfg=None, now=None, should_stop=None) -> dict:
    """
    db: sql_db object with stat_roll_up / stat_oldest / stat_delete_older (DEV-DB); cfg None = read POPT_CFG.
    Returns counters: chunks (roll-up calls), hour_rows / day_rows written, minutes / hours moved, left_deleted,
    uptime_cut, stopped. SQL errors propagate (the night job logs them); nothing is deleted after an error.
    """
    res = {'chunks': 0, 'hour_rows': 0, 'day_rows': 0, 'minutes': 0, 'hours': 0, 'left_deleted': 0,
           'uptime_cut': 0, 'stopped': False}
    needed = ('stat_roll_up', 'stat_oldest', 'stat_delete_older')
    if db is None or not all(callable(getattr(db, name, None)) for name in needed):
        return res
    cfg = compaction_cfg(read_cfg() if cfg is None else cfg)
    now = now or datetime.now()
    t0 = time.monotonic()
    for level, src, key, step in STEPS:
        keep = cfg[key]
        if not keep:
            continue
        cutoff = _midnight(now.date() - timedelta(days=keep))
        oldest = db.stat_oldest(src)
        if not oldest:
            continue
        first = _parse(oldest)
        part = (first.replace(minute=0, second=0, microsecond=0) if step < timedelta(days=1)
                else _midnight(first.date()))
        while part < cutoff:
            if should_stop is not None and should_stop():
                res['stopped'] = True
                _log(res, t0)
                return res
            nxt = part + step
            written, moved = db.stat_roll_up(level, part, min(nxt, cutoff))
            res['chunks'] += 1
            res[f'{level}_rows'] += int(written or 0)
            res['minutes' if src == 'minute' else 'hours'] += int(moved or 0)
            part = nxt
        res['left_deleted'] += int(db.stat_delete_older(src, cutoff) or 0)
        if level == 'day':
            cut = getattr(db, 'stat_uptime_delete_older', None)
            if callable(cut) and cut(cutoff):
                res['uptime_cut'] = 1
    _log(res, t0)
    return res


def _log(res, t0):
    if res['minutes'] or res['hours'] or res['left_deleted'] or res['stopped']:
        logger.info(f"Statistics: compaction {res['minutes']} minute rows -> {res['hour_rows']} hour rows, "
                    f"{res['hours']} hour rows -> {res['day_rows']} day rows, {res['left_deleted']} left over "
                    f"deleted, {res['chunks']} portions in {time.monotonic() - t0:.1f} s"
                    + (', stopped' if res['stopped'] else ''))
