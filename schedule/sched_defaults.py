"""
The default schedule config (getNew_schedule_config), without the scheduler: the planner dialogs import it from
here (R58, pure: tests/test_import_allowed_pure.py); schedule/popt_sched.py keeps the name.
"""


def getNew_schedule_config(intervall: float = 0,
                           move_time: int = 0,
                           minutes=None,
                           hours=None,
                           week_days=None,
                           month=None,
                           month_day=None,
                           set_interval=True,
                           ):
    if month_day is None:
        month_day = {}
    if month is None:
        month = {}
    if week_days is None:
        week_days = {}
    if hours is None:
        hours = {}
    if minutes is None:
        minutes = {}
    return {
        "repeat_min": int(intervall),
        "move": int(move_time),
        "minutes": dict(minutes),
        "hours": dict(hours),
        "week_days": dict(week_days),
        "month": dict(month),
        "month_day": dict(month_day),
        "set_interval": bool(set_interval),
    }
