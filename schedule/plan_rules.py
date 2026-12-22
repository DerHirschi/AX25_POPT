"""
Time rules of the planner (PRIO 69, schedule/planner.py). Named plan_rules so it is not mixed up with
automation/rules.py (W5). Tk-free, Python 3.8.

Every rule has:
  next_due()         -> epoch of the next run or None (none: impossible plan, event driven, off)
  next_kind()        -> 'due' | 'impossible' | 'event'
  poll(now)          for rules that run: None = not due; True = due, run it (the rule moved on);
                     False = due but skipped by the rule itself (time window), the rule moved on
  restart(now)       manual start: the gap starts again from now (PoPTSchedule.manual_trigger)
  describe(lang)     short text for GUI/CLI
  conf               the config the rule was built from (for conf_hash)

CalendarRule is the scheduler plan of today (getNew_schedule_config) and uses PoPTSchedule itself,
with the planner's clock: the dates are the very same (S0 golden tests). DailyRule and WindowRule
only show the next date of automation rules and system jobs (observe); they build on
automation.rules.parse_hhmm / in_window, so there is one window logic (DEV-Plan-Automation §2.3).
IntervalRule on a fixed grid is the option interval_grid (F5, off by default, used from S7 on).
"""
import math
from datetime import datetime, timedelta
from typing import Optional

from automation.rules import in_window, parse_hhmm
from schedule.popt_sched import CLOCK_BACK_SLACK_S, PoPTSchedule, wall_ts

KIND_DUE, KIND_IMPOSSIBLE, KIND_EVENT = 'due', 'impossible', 'event'
_WD_DE = ('Mo', 'Di', 'Mi', 'Do', 'Fr', 'Sa', 'So')
_WD_EN = ('Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun')
_WD_KEYS = ('MO', 'DI', 'MI', 'DO', 'FR', 'SA', 'SO')


def _fmt_min(minutes, lang) -> str:
    minutes = float(minutes)
    if minutes >= 60 and minutes % 60 == 0:
        n = int(minutes // 60)
        return f'{n} h'
    if minutes == int(minutes):
        return f'{int(minutes)} min'
    return f'{round(minutes * 60)} s'


class CalendarRule:
    """ the plan of a beacon / APRS beacon / forward / AutoMail task, unchanged (PoPTSchedule) """

    def __init__(self, conf: dict, clock):
        self.conf = conf
        self._clock = clock
        self._sched = PoPTSchedule(conf, clock=clock)

    def next_due(self) -> Optional[float]:
        t = self._sched._next_run
        if t is None or t <= 0 or t == math.inf:
            return None
        return t

    def next_kind(self) -> str:
        return KIND_DUE if self.next_due() is not None else KIND_IMPOSSIBLE

    def check_clock(self) -> bool:
        """ owner thread (planner tick): a clock jump back recalculates the plan (hunt R42) """
        return self._sched.check_clock_back()

    def clock_jumped(self) -> bool:
        """ owner thread: the planner saw the wall clock jump forward (hunt R43) """
        return self._sched.clock_jumped_forward()

    def poll(self, now=None):
        self._sched.check_clock_back()              # hunt R42: a clock jump back must not silence the plan
        if self.next_due() is None or self._clock() < self._sched._next_run:
            return None
        return bool(self._sched.is_schedule())

    def restart(self, now=None):
        self._sched.manual_trigger()

    def describe(self, lang='de') -> str:
        c = self.conf or {}
        parts = []
        sel = lambda k: sorted(x for x, v in (c.get(k) or {}).items() if v)      # noqa: E731
        if c.get('repeat_min'):
            parts.append(('alle ' if lang == 'de' else 'every ') + _fmt_min(c['repeat_min'], lang))
        days = [d for d in _WD_KEYS if (c.get('week_days') or {}).get(d)]
        if days:
            names = _WD_DE if lang == 'de' else _WD_EN
            parts.append(', '.join(names[_WD_KEYS.index(d)] for d in days))
        if sel('month_day'):
            parts.append(', '.join(f'{d}.' for d in sel('month_day')))
        if sel('month'):
            parts.append('/'.join(str(m) for m in sel('month')))
        hours, mins = sel('hours'), sel('minutes')
        if hours or mins:
            hh = ','.join(f'{h:02d}' for h in hours) if hours else '*'
            mm = ','.join(f'{m:02d}' for m in mins) if mins else '*'
            parts.append(f'{hh}:{mm}')
        if c.get('move'):
            parts.append(f"+{int(c['move'])} s")
        if c.get('window_from') and c.get('window_to'):
            parts.append(f"{c['window_from']}-{c['window_to']}")
        if not parts:
            return '–'
        return ', '.join(parts)


class IntervalRule:
    """ pure interval on a fixed grid: anchor + k * interval + offset, no drift (F5 option interval_grid) """

    def __init__(self, seconds: float, clock, offset_s: float = 0.0, anchor: Optional[float] = None):
        self.seconds = max(1.0, float(seconds))
        self.offset_s = float(offset_s or 0.0)
        self._clock = clock
        self.anchor = float(anchor) if anchor is not None else float(clock())
        self.conf = dict(seconds=self.seconds, offset_s=self.offset_s)
        self._next = self._grid_after(self._clock())

    def _grid_after(self, t: float) -> float:
        base = self.anchor + self.offset_s
        k = max(1, math.floor((t - base) / self.seconds) + 1)      # the first run one interval after the anchor
        return base + k * self.seconds

    def next_due(self) -> Optional[float]:
        return self._next

    def next_kind(self) -> str:
        return KIND_DUE

    def poll(self, now=None):
        now = self._clock() if now is None else now
        if now < self._next:
            return None
        self._next = self._grid_after(now)
        return True

    def check_clock(self) -> bool:
        """ live probe R43: the clock went back: the next run lay up to the jump ahead (a day back = a day
        without the job); the grid starts again from now. -> True if moved """
        now = self._clock()
        if self._next - now <= self.seconds + CLOCK_BACK_SLACK_S:
            return False
        self.restart(now)
        return True

    def clock_jumped(self) -> bool:
        """ live probe R43: the planner saw the clock jump forward: the run that was jumped over is not made up """
        now = self._clock()
        if self._next > now:
            return False
        self.restart(now)
        return True

    def restart(self, now=None):
        now = self._clock() if now is None else now
        self.anchor = now - self.offset_s
        self._next = self._grid_after(now)

    def describe(self, lang='de') -> str:
        text = ('alle ' if lang == 'de' else 'every ') + _fmt_min(self.seconds / 60.0, lang)
        return text + (f', +{int(self.offset_s)} s' if self.offset_s else '')


class DailyRule:
    """ 'at HH:MM on these days' (0 = Monday; empty = every day), local time, like the RuleEngine
    trigger 'time'. A time that does not exist on a DST day (spring, 02:30) is due at the first valid
    minute after the gap (03:00, F4 hunt R42, like the automation and cron); a time that comes twice
    (autumn) counts once (the first). catchup_s: how long after a missed date
    the source still runs it (the rule's own business; None = planner default, off). """

    def __init__(self, at: str, days=None, clock=None, catchup_s=None):
        self.at = str(at or '')
        self.days = sorted({int(d) for d in (days or [])})
        self.catchup_s = catchup_s
        self._clock = clock
        self._minute = parse_hhmm(self.at)
        self.conf = dict(at=self.at, days=self.days, catchup_s=catchup_s)
        self._next = self.next_after(clock()) if clock is not None else None

    def next_after(self, t: float) -> Optional[float]:
        if self._minute is None:
            return None
        h, m = divmod(self._minute, 60)
        day = datetime.fromtimestamp(t).date()
        for i in range(0, 9):
            d = day + timedelta(days=i)
            if self.days and d.weekday() not in self.days:
                continue
            ts = wall_ts(datetime(d.year, d.month, d.day, h, m))     # DST gap: first valid minute after it
            if ts > t:
                return ts
        return None

    def next_due(self) -> Optional[float]:
        return self._next

    def next_kind(self) -> str:
        return KIND_DUE if self._next is not None else KIND_IMPOSSIBLE

    def advance(self, t: float):
        """ the source ran (or let the date pass): next date after t """
        self._next = self.next_after(t)

    def poll(self, now=None):
        return None                                 # observe only: the source decides

    def restart(self, now=None):
        pass

    def describe(self, lang='de') -> str:
        if not self.days:
            day_text = 'täglich' if lang == 'de' else 'daily'
        else:
            names = _WD_DE if lang == 'de' else _WD_EN
            day_text = ', '.join(names[d] for d in self.days if 0 <= d <= 6)
        return f'{day_text} {self.at}'


class WindowRule:
    """ time window [from, to) as the automation condition/trigger 'window' (in_window): next_due is
    the start of the next window, or while it is open the start of this one (in the past, stays the
    same for the whole window: the planner list does not change every round) """

    def __init__(self, start: str, end: str, days=None, clock=None):
        self.start, self.end = str(start or ''), str(end or '')
        self.days = sorted({int(d) for d in (days or [])})
        self._clock = clock
        self.conf = dict(start=self.start, end=self.end, days=self.days)
        self._next = self.next_after(clock()) if clock is not None else None

    def _open(self, t: float) -> bool:
        return in_window(datetime.fromtimestamp(t), self.start, self.end, self.days or None)

    def next_after(self, t: float) -> Optional[float]:
        a = parse_hhmm(self.start)
        if a is None or parse_hhmm(self.end) is None:
            return None
        h, m = divmod(a, 60)
        day = datetime.fromtimestamp(t).date()
        if self._open(t):
            for i in (0, 1):                        # the window started today or (past midnight) yesterday
                d = day - timedelta(days=i)
                ts = datetime(d.year, d.month, d.day, h, m).timestamp()
                if ts <= t and self._open(ts):
                    return ts
            return t                                # whole-day window over several days: open now
        for i in range(0, 9):
            d = day + timedelta(days=i)
            ts = datetime(d.year, d.month, d.day, h, m).timestamp()
            if ts > t and self._open(ts):
                return ts
        return None

    def next_due(self) -> Optional[float]:
        return self._next

    def next_kind(self) -> str:
        return KIND_DUE if self._next is not None else KIND_IMPOSSIBLE

    def advance(self, t: float):
        self._next = self.next_after(t)

    def poll(self, now=None):
        return None

    def restart(self, now=None):
        pass

    def describe(self, lang='de') -> str:
        text = f'{self.start}-{self.end}'
        if self.days:
            names = _WD_DE if lang == 'de' else _WD_EN
            text += ' ' + ', '.join(names[d] for d in self.days if 0 <= d <= 6)
        return text
