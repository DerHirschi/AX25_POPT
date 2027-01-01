import calendar
import time
from datetime import datetime, timedelta
from typing import Optional

from automation.rules import in_window
from cfg.logger_config import logger
from fnc.str_fnc import get_weekDay_fm_dt
from schedule.sched_defaults import getNew_schedule_config  # noqa: F401  (the old name)


def wall_ts(dt: datetime) -> float:
    """ timestamp of a local wall-clock time. A time that summer time skips (02:30 on the day the clock jumps
    02:00 -> 03:00) gives the first valid minute after the gap (03:00, plus the seconds of dt): F4 of the bug
    hunt R42, decision KOORDINATION>SCHEDULER-11, the same as the automation 'time' rule (da846f94) and cron.
    Before, mktime moved it by the gap (02:30 -> 03:30). """
    ts = dt.timestamp()
    back = datetime.fromtimestamp(ts)
    if (back.hour, back.minute) == (dt.hour, dt.minute):
        return ts
    probe = dt.replace(second=0, microsecond=0)
    for _ in range(24 * 60):                    # gaps are 30 or 60 minutes; a day is a safe end
        probe += timedelta(minutes=1)
        pts = probe.timestamp()
        pb = datetime.fromtimestamp(pts)
        if (pb.hour, pb.minute) == (probe.hour, probe.minute):
            return pts + dt.second
    return ts

# Search limit of the calendar part of _calc_next_run. The calendar repeats after 28 years (leap
# days and week days), so a plan that has no date within it can never run.
SEARCH_YEARS = 28
CLOCK_BACK_SLACK_S = 120.0     # a clock step back by more than this recalculates the plan (NTP slews are smaller)
# Days of each month in a leap year: 29.02. exists (in some years), 30.02. never.
_MAX_MONTH_DAYS = (31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)


class PoPTSchedule:
    def __init__(self, conf, clock=None):
        """ clock: optional wall clock (-> epoch seconds) for the planner (schedule/planner.py) and tests;
        None = time.time(), looked up at each call, so the behaviour is the same as before """
        self.conf = conf
        self._clock = clock
        self._next_run = 0.0
        self._last_trigger = 0.0
        self._calc_at = 0.0                 # wall clock of the last calculation (clock jump back, hunt R42)
        self._month_day_en = False
        self._month_en = False
        self._weekDay_en = False
        self._hour_en = False
        self._min_en = False
        self._has_date_cond = False
        self._rep_min_en = False
        self.re_init()
        self._calc_next_run(initial=self.conf.get('set_interval', True))

    def re_init(self):
        self._next_run = 0.0
        self._last_trigger = 0.0
        self._month_day_en = self._is_enabled('month_day')
        self._month_en = self._is_enabled('month')
        self._weekDay_en = self._is_enabled('week_days')
        self._hour_en = self._is_enabled('hours')
        self._min_en = self._is_enabled('minutes')
        self._rep_min_en = bool(self.conf.get('repeat_min'))
        self._has_date_cond = any([
            self._month_day_en,
            self._month_en,
            self._weekDay_en,
            self._hour_en,
            self._min_en,
        ])

    def _now(self) -> float:
        return self._clock() if self._clock is not None else time.time()

    def first_run_at(self, ts: float) -> bool:
        """ N178/1 (user decision 26.12.): a plain interval (no date condition) runs first at ts, then on its
        interval from there; a date plan keeps its own times. True if the plan now starts at ts """
        if self._has_date_cond or not self._rep_min_en:
            return False
        ts = float(ts)
        target_sec = self._target_second(self.conf.get('move', 0))      # the same second of the minute as
        if self._moved():
            self._next_run = self._at_second(ts, target_sec)            # _calc_next_run (no 1.5 s apart)
            return True
        sec = datetime.fromtimestamp(ts).second
        if sec < target_sec:
            ts += target_sec - sec
        self._next_run = ts
        return True

    def _moved(self) -> bool:
        """ E13.05: an offset is set (move > 0); offset 0 keeps the interval exactly from the run (G-08) """
        try:
            return int(self.conf.get('move', 0) or 0) > 0
        except (TypeError, ValueError):
            return False

    @staticmethod
    def _at_second(ts: float, target_sec: int) -> float:
        """ the first time >= ts at target_sec of a minute. E13.05: only a second before target_sec was moved -
            after it the offset was lost (offset 0 and 30 sent in the same second) """
        sec = datetime.fromtimestamp(ts).second
        if sec <= target_sec:
            return ts + (target_sec - sec)
        return ts + (60 - sec + target_sec)

    def manual_trigger(self):
        self._last_trigger = self._now()
        self._calc_next_run()

    def _is_enabled(self, conf_k):
        if not self.conf.get(conf_k):
            return False
        for k in self.conf.get(conf_k).keys():
            if self.conf.get(conf_k)[k]:
                return True
        return False

    @staticmethod
    def _target_second(move):
        """ second of the minute for a run: offset + 1, at most 59 (offset 58 and 59 -> :59).
        Before, offset 59 gave second 60, which switched the task off without a word (S-03). """
        try:
            move = int(move)
        except (TypeError, ValueError):
            move = 0
        return min(max(move, 0) + 1, 59)

    def _sel(self, conf_k, key) -> bool:
        return bool(self.conf[conf_k].get(key, False))

    def _date_possible(self) -> bool:
        """ False if month and day of month never meet (e.g. only 30./31. and only February) """
        if not (self._month_en and self._month_day_en):
            return True
        return any(self._sel('month', m) and self._sel('month_day', d)
                   for m in range(1, 13) for d in range(1, _MAX_MONTH_DAYS[m - 1] + 1))

    def _no_date(self, why):
        self._next_run = float('inf')
        logger.warning(f"Scheduler: no date for this plan ({why}), task will not run: "
                       f"month={self._selected('month')} day={self._selected('month_day')} "
                       f"week_days={self._selected('week_days')} hours={self._selected('hours')} "
                       f"minutes={self._selected('minutes')}")

    def _selected(self, conf_k):
        return sorted((k for k, v in (self.conf.get(conf_k) or {}).items() if v), key=str)

    def clock_jumped_forward(self) -> bool:
        """ hunt R43: the planner saw the wall clock jump forward (NTP on a Pi without RTC, set by hand): a date
        that was jumped over is not sent late; the plan starts again from now, as after a start (catching up is
        only the planner's catchup option). Before, every beacon sent at once and a date plan twice.
        A gate that held the plan is no jump: it keeps its one run after opening (F10). -> True if recalculated """
        now_t = self._now()
        if not 0 < self._next_run < now_t or self._next_run == float('inf'):
            return False
        self._last_trigger = 0.0
        self._calc_next_run(initial=True)
        return True

    def check_clock_back(self, slack: float = CLOCK_BACK_SLACK_S) -> bool:
        """ the wall clock went back (NTP, a Pi without RTC, set by hand) by more than slack since the last
        calculation: the next run is calculated again from now, as after a restart. Before, a beacon stayed
        silent as long as the jump (one day back = one day without a beacon). -> True if recalculated """
        now_t = self._now()
        if not self._calc_at or now_t >= self._calc_at - slack:
            return False
        logger.warning(f"Scheduler: clock went back by {int(self._calc_at - now_t)} s, next run calculated again")
        ran = self._last_trigger
        self._last_trigger = 0.0
        self._calc_next_run(initial=True)
        if ran and self._has_date_cond and abs(self._next_run - ran) < 1.0:
            # hunt R43: the date that ran just before the jump comes again (10:00 ran, clock 10:30 -> 09:30):
            # not twice; the next date after it
            self._last_trigger = ran
            self._calc_next_run(initial=False)
        return True

    def _calc_next_run(self, initial=True):
        now_t = self._now()
        self._calc_at = now_t
        rep_min = self.conf.get('repeat_min', 0)
        move = self.conf.get('move', 0)
        target_sec = self._target_second(move)

        if not self._has_date_cond:
            if not self._rep_min_en:
                self._next_run = float('inf')
                return
            if self._moved():
                # E13.05: an offset lands on its second, from the planned run (a round a second late kept it
                # only by luck, after its second it was lost); the first run and one a whole interval late
                # count from now
                start = self._last_trigger if 0.0 < self._last_trigger <= now_t else now_t
                self._next_run = self._at_second(start + rep_min * 60, target_sec)
                return
            base = now_t + (rep_min * 60)       # offset 0: the gap from the moment the run was seen (G-08)
            base_dt = datetime.fromtimestamp(base)
            if base_dt.second < target_sec:
                base += target_sec - base_dt.second
            self._next_run = base
            return

        if self._last_trigger > 0.0:
            earliest = max(now_t, self._last_trigger + rep_min * 60)
            next_min_ts = (datetime.fromtimestamp(self._last_trigger)
                           .replace(second=0, microsecond=0)
                           + timedelta(minutes=1)).timestamp()
            if next_min_ts > earliest:
                earliest = next_min_ts
        elif not self._min_en and self._date_matches(datetime.fromtimestamp(now_t)):
            # F2 limit: started inside an open window (hours / days, no minute raster): now + interval as before.
            # Else every restart would send at once and all such beacons together (a burst at the start).
            earliest = now_t + max(rep_min * 60, 0)
        else:
            # F2 (hunt R42, decision KOORDINATION>SCHEDULER-11, like cron): the first run after a start or a
            # change is the next matching date; the interval counts from that run on. Before, it came after
            # now + interval ('every 60 min at :00', started 10:05: 12:00 instead of 11:00).
            earliest = now_t

        if not self._date_possible():
            self._no_date('month and day of month never meet')
            return
        # S-02: same checks and order as the former minute by minute loop, but a step skips the
        # whole month / day / hour that cannot match, so a rare plan needs some hundred steps,
        # not up to a million (a blocked core loop for seconds, on a Pi for minutes).
        dt = datetime.fromtimestamp(earliest).replace(second=0, microsecond=0)
        last_year = dt.year + SEARCH_YEARS
        while dt.year <= last_year:
            if self._month_en and not self.conf['month'].get(dt.month, False):
                dt = self._next_month(dt)
                continue
            if self._month_day_en and not self.conf['month_day'].get(dt.day, False):
                dt = self._next_day(dt)
                continue
            if self._weekDay_en:
                wd = get_weekDay_fm_dt(dt.weekday())
                if not self.conf['week_days'].get(wd, False):
                    dt = self._next_day(dt)
                    continue
            if self._hour_en and not self.conf['hours'].get(dt.hour, False):
                dt = self._next_hour(dt)
                continue
            if self._min_en and not self.conf['minutes'].get(dt.minute, False):
                dt += timedelta(minutes=1)
                continue

            cand_ts = wall_ts(dt.replace(second=target_sec))
            if cand_ts >= earliest:
                self._next_run = cand_ts
                return
            dt += timedelta(minutes=1)

        self._no_date(f'none within {SEARCH_YEARS} years')

    def last_date_before(self, now_t: float, span_s: float) -> Optional[float]:
        """ L5 catchup: the latest date of a plan with a minute raster in [now - span, now), else None. Plans
        without a minute raster (only hours / days) or with no date condition have no single date to miss. """
        if not self._has_date_cond or not self._min_en or span_s <= 0:
            return None
        target_sec = self._target_second(self.conf.get('move', 0))
        dt = datetime.fromtimestamp(now_t).replace(second=0, microsecond=0)
        low = now_t - span_s
        for _ in range(int(span_s // 60) + 2):
            if self._date_matches(dt) and self.conf['minutes'].get(dt.minute, False):
                ts = wall_ts(dt.replace(second=target_sec))
                if low <= ts < now_t:
                    return ts
            if dt.timestamp() < low:
                break
            dt -= timedelta(minutes=1)
        return None

    def _date_matches(self, dt) -> bool:
        """ dt meets the month / day / weekday / hour conditions (not the minutes) """
        if self._month_en and not self.conf['month'].get(dt.month, False):
            return False
        if self._month_day_en and not self.conf['month_day'].get(dt.day, False):
            return False
        if self._weekDay_en and not self.conf['week_days'].get(get_weekDay_fm_dt(dt.weekday()), False):
            return False
        return not (self._hour_en and not self.conf['hours'].get(dt.hour, False))

    # Steps of the calendar search: local wall time, like the former 'dt += 1 minute'
    @staticmethod
    def _next_hour(dt):
        return dt.replace(minute=0) + timedelta(hours=1)

    @staticmethod
    def _next_day(dt):
        return dt.replace(hour=0, minute=0) + timedelta(days=1)

    @staticmethod
    def _next_month(dt):
        days = calendar.monthrange(dt.year, dt.month)[1] - dt.day + 1
        return dt.replace(hour=0, minute=0) + timedelta(days=days)

    def is_active(self, now=None) -> bool:
        """ time window (DEV-Automation S4d): optional keys 'window_from'/'window_to' ('HH:MM',
        over midnight if from > to) and 'window_days' (0 = Monday .. 6). Without a window the
        task is always active, so existing configs keep working. """
        start, end = self.conf.get('window_from', ''), self.conf.get('window_to', '')
        if not start or not end:
            return True
        if now is None:
            now = datetime.fromtimestamp(self._clock()) if self._clock is not None else datetime.now()
        return in_window(now, start, end, self.conf.get('window_days') or None)

    def is_schedule(self):
        self.check_clock_back()
        if self._next_run <= 0:
            return False
        if self._next_run == float('inf'):
            return False
        now_t = self._now()
        if now_t >= self._next_run:
            late = now_t - self._next_run
            rep_s = self.conf.get('repeat_min', 0) * 60
            # a run later than a whole interval counts from now: else the next date was the next minute (twice)
            self._last_trigger = now_t if rep_s and late >= rep_s else self._next_run
            self._calc_next_run()
            return self.is_active()         # outside the time window: this run is skipped
        return False
