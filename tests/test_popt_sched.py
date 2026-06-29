import os
import sys
import time
from datetime import datetime, timezone
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

os.environ['TZ'] = 'UTC'
time.tzset()

from schedule.popt_sched import PoPTSchedule, getNew_schedule_config


def _ts(y, m, d, h, mi, s=0):
    return datetime(y, m, d, h, mi, s, tzinfo=timezone.utc).timestamp()


# =============================================================================
# getNew_schedule_config
# =============================================================================

class TestGetNewScheduleConfig:
    def test_defaults(self):
        c = getNew_schedule_config()
        assert c['repeat_min'] == 0
        assert c['move'] == 0
        assert c['minutes'] == {}
        assert c['hours'] == {}
        assert c['week_days'] == {}
        assert c['month'] == {}
        assert c['month_day'] == {}
        assert c['set_interval'] is True

    def test_custom(self):
        c = getNew_schedule_config(intervall=5.5, move_time=20,
                                   minutes={10: True}, hours={3: True},
                                   week_days={'MO': True}, month={1: True},
                                   month_day={15: True}, set_interval=False)
        assert c['repeat_min'] == 5
        assert c['move'] == 20
        assert c['minutes'] == {10: True}
        assert c['hours'] == {3: True}
        assert c['week_days'] == {'MO': True}
        assert c['month'] == {1: True}
        assert c['month_day'] == {15: True}
        assert c['set_interval'] is False


# =============================================================================
# Interval-only mode (no date conditions)
# =============================================================================

class TestIntervalOnly:
    def test_basic_interval(self):
        t0 = _ts(2024, 6, 15, 10, 0, 0)
        with patch('time.time', return_value=t0):
            conf = getNew_schedule_config(intervall=5)
            sched = PoPTSchedule(conf)
            assert not sched.is_schedule()

        with patch('time.time', return_value=t0 + 5 * 60 + 1):
            assert sched.is_schedule()

        with patch('time.time', return_value=t0 + 5 * 60 + 2):
            assert not sched.is_schedule()

        with patch('time.time', return_value=t0 + 10 * 60 + 1):
            assert sched.is_schedule()

    def test_multiple_intervals(self):
        t0 = _ts(2024, 6, 15, 10, 0, 0)
        with patch('time.time', return_value=t0):
            conf = getNew_schedule_config(intervall=1)
            sched = PoPTSchedule(conf)

        for i in range(1, 5):
            with patch('time.time', return_value=t0 + i * 60 + 1):
                assert sched.is_schedule(), f"missed trigger #{i}"
            with patch('time.time', return_value=t0 + i * 60 + 2):
                assert not sched.is_schedule(), f"double trigger #{i}"

    def test_repeat_min_zero_never_triggers(self):
        t0 = _ts(2024, 6, 15, 10, 0, 0)
        with patch('time.time', return_value=t0):
            conf = getNew_schedule_config(intervall=0)
            sched = PoPTSchedule(conf)
            assert not sched.is_schedule()

        for offset in [60, 3600, 86400]:
            with patch('time.time', return_value=t0 + offset):
                assert not sched.is_schedule()

    def test_manual_trigger_resets_interval(self):
        t0 = _ts(2024, 6, 15, 10, 0, 0)
        with patch('time.time', return_value=t0):
            conf = getNew_schedule_config(intervall=5)
            sched = PoPTSchedule(conf)
            sched.manual_trigger()
            assert not sched.is_schedule()

        with patch('time.time', return_value=t0 + 5 * 60 + 1):
            assert sched.is_schedule()


# =============================================================================
# Date mode – minutes only
# =============================================================================

class TestDateMinutes:
    def test_specific_minutes(self):
        t0 = _ts(2024, 6, 15, 10, 0, 0)
        with patch('time.time', return_value=t0):
            conf = getNew_schedule_config(intervall=0, minutes={0: True, 30: True})
            sched = PoPTSchedule(conf)
            assert not sched.is_schedule()

        with patch('time.time', return_value=_ts(2024, 6, 15, 10, 0, 1)):
            assert sched.is_schedule()

        with patch('time.time', return_value=_ts(2024, 6, 15, 10, 0, 2)):
            assert not sched.is_schedule()

        with patch('time.time', return_value=_ts(2024, 6, 15, 10, 30, 1)):
            assert sched.is_schedule()

    def test_non_matching_minutes(self):
        t0 = _ts(2024, 6, 15, 10, 0, 0)
        with patch('time.time', return_value=t0):
            conf = getNew_schedule_config(intervall=0, minutes={45: True})
            sched = PoPTSchedule(conf)
            assert not sched.is_schedule()

        with patch('time.time', return_value=_ts(2024, 6, 15, 10, 30, 1)):
            assert not sched.is_schedule()

        with patch('time.time', return_value=_ts(2024, 6, 15, 10, 45, 1)):
            assert sched.is_schedule()

    def test_all_minutes_enabled_via_repeat_min(self):
        t0 = _ts(2024, 6, 15, 10, 0, 0)
        with patch('time.time', return_value=t0):
            conf = getNew_schedule_config(intervall=1, minutes={})
            sched = PoPTSchedule(conf)
            assert not sched.is_schedule()

        for offset in [61, 121, 181]:
            with patch('time.time', return_value=t0 + offset):
                assert sched.is_schedule()


# =============================================================================
# Date mode – hours (with and without minutes)
# =============================================================================

class TestDateHours:
    def test_hour_only_triggers_once_per_interval(self):
        t0 = _ts(2024, 6, 15, 2, 55, 0)
        with patch('time.time', return_value=t0):
            conf = getNew_schedule_config(intervall=5, hours={3: True})
            sched = PoPTSchedule(conf)
            assert not sched.is_schedule()

        with patch('time.time', return_value=_ts(2024, 6, 15, 3, 5, 1)):
            assert sched.is_schedule()

    def test_hour_with_minute(self):
        t0 = _ts(2024, 6, 15, 2, 0, 0)
        with patch('time.time', return_value=t0):
            conf = getNew_schedule_config(intervall=0, hours={3: True}, minutes={30: True})
            sched = PoPTSchedule(conf)
            assert not sched.is_schedule()

        with patch('time.time', return_value=_ts(2024, 6, 15, 3, 30, 1)):
            assert sched.is_schedule()

        with patch('time.time', return_value=_ts(2024, 6, 15, 4, 30, 1)):
            assert not sched.is_schedule()

    def test_non_matching_hour(self):
        t0 = _ts(2024, 6, 15, 3, 0, 0)
        with patch('time.time', return_value=t0):
            conf = getNew_schedule_config(intervall=0, hours={5: True}, minutes={0: True})
            sched = PoPTSchedule(conf)
            assert not sched.is_schedule()

        with patch('time.time', return_value=_ts(2024, 6, 15, 5, 0, 1)):
            assert sched.is_schedule()


# =============================================================================
# Date mode – weekdays
# =============================================================================

class TestDateWeekDays:
    def test_weekday_matches(self):
        t0 = _ts(2024, 6, 17, 10, 0, 0)  # Monday = MO
        with patch('time.time', return_value=t0):
            conf = getNew_schedule_config(intervall=0, week_days={'MO': True}, hours={10: True})
            sched = PoPTSchedule(conf)
            assert not sched.is_schedule()

        with patch('time.time', return_value=_ts(2024, 6, 17, 10, 0, 1)):
            assert sched.is_schedule()

    def test_weekday_does_not_match(self):
        t0 = _ts(2024, 6, 18, 10, 0, 0)  # Tuesday = DI
        with patch('time.time', return_value=t0):
            conf = getNew_schedule_config(intervall=0, week_days={'MO': True}, hours={10: True})
            sched = PoPTSchedule(conf)
            assert not sched.is_schedule()

        with patch('time.time', return_value=_ts(2024, 6, 18, 10, 0, 1)):
            assert not sched.is_schedule()

        with patch('time.time', return_value=_ts(2024, 6, 24, 10, 0, 1)):
            assert sched.is_schedule()


# =============================================================================
# Date mode – month / month_day
# =============================================================================

class TestDateMonth:
    def test_month_matches(self):
        t0 = _ts(2024, 6, 1, 10, 0, 0)
        with patch('time.time', return_value=t0):
            conf = getNew_schedule_config(intervall=0, month={6: True}, hours={10: True})
            sched = PoPTSchedule(conf)
            assert not sched.is_schedule()

        with patch('time.time', return_value=_ts(2024, 6, 1, 10, 0, 1)):
            assert sched.is_schedule()

    def test_month_does_not_match(self):
        t0 = _ts(2024, 7, 1, 10, 0, 0)
        with patch('time.time', return_value=t0):
            conf = getNew_schedule_config(intervall=0, month={6: True}, hours={10: True})
            sched = PoPTSchedule(conf)
            assert not sched.is_schedule()

        with patch('time.time', return_value=_ts(2024, 7, 1, 10, 0, 1)):
            assert not sched.is_schedule()

    def test_month_day_matches(self):
        t0 = _ts(2024, 6, 15, 10, 0, 0)
        with patch('time.time', return_value=t0):
            conf = getNew_schedule_config(intervall=0, month_day={15: True}, hours={10: True})
            sched = PoPTSchedule(conf)
            assert not sched.is_schedule()

        with patch('time.time', return_value=_ts(2024, 6, 15, 10, 0, 1)):
            assert sched.is_schedule()


# =============================================================================
# Move offset
# =============================================================================

class TestMoveOffset:
    def test_move_zero_triggers_at_sec_1(self):
        t0 = _ts(2024, 6, 15, 10, 0, 0)
        with patch('time.time', return_value=t0):
            conf = getNew_schedule_config(intervall=5, move_time=0)
            sched = PoPTSchedule(conf)
            assert not sched.is_schedule()

        with patch('time.time', return_value=t0 + 5 * 60 + 0):
            assert not sched.is_schedule()

        with patch('time.time', return_value=t0 + 5 * 60 + 1):
            assert sched.is_schedule()

    def test_move_20_triggers_at_sec_21(self):
        t0 = _ts(2024, 6, 15, 10, 0, 0)
        with patch('time.time', return_value=t0):
            conf = getNew_schedule_config(intervall=5, move_time=20)
            sched = PoPTSchedule(conf)
            assert not sched.is_schedule()

        with patch('time.time', return_value=t0 + 5 * 60 + 20):
            assert not sched.is_schedule()

        with patch('time.time', return_value=t0 + 5 * 60 + 21):
            assert sched.is_schedule()

    def test_move_59_never_triggers(self):
        t0 = _ts(2024, 6, 15, 10, 0, 0)
        with patch('time.time', return_value=t0):
            conf = getNew_schedule_config(intervall=5, move_time=59)
            sched = PoPTSchedule(conf)

        for offset in [5 * 60 + 1, 10 * 60 + 1, 60 * 60 + 1]:
            with patch('time.time', return_value=t0 + offset):
                assert not sched.is_schedule()

    def test_move_with_minutes(self):
        t0 = _ts(2024, 6, 15, 10, 0, 0)
        with patch('time.time', return_value=t0):
            conf = getNew_schedule_config(intervall=0, move_time=10, minutes={0: True, 30: True})
            sched = PoPTSchedule(conf)
            assert not sched.is_schedule()

        with patch('time.time', return_value=_ts(2024, 6, 15, 10, 0, 10)):
            assert not sched.is_schedule()

        with patch('time.time', return_value=_ts(2024, 6, 15, 10, 0, 11)):
            assert sched.is_schedule()


# =============================================================================
# set_interval flag
# =============================================================================

class TestSetInterval:
    def test_set_interval_true_delays_first_trigger(self):
        """With set_interval=True and date conditions, the interval delay
        is applied before the first date check, so the first trigger happens
        at the first matching date AFTER init + interval has elapsed."""
        t0 = _ts(2024, 6, 15, 10, 0, 0)
        with patch('time.time', return_value=t0):
            conf = getNew_schedule_config(intervall=10, minutes={0: True})
            sched = PoPTSchedule(conf)
            assert not sched.is_schedule()

        with patch('time.time', return_value=_ts(2024, 6, 15, 10, 0, 1)):
            assert not sched.is_schedule()

        with patch('time.time', return_value=_ts(2024, 6, 15, 11, 0, 1)):
            assert sched.is_schedule()

    def test_set_interval_false_triggers_immediately(self):
        t0 = _ts(2024, 6, 15, 10, 0, 0)
        with patch('time.time', return_value=t0):
            conf = getNew_schedule_config(intervall=10, minutes={0: True}, set_interval=False)
            sched = PoPTSchedule(conf)
            assert not sched.is_schedule()

        with patch('time.time', return_value=_ts(2024, 6, 15, 10, 0, 1)):
            assert sched.is_schedule()


# =============================================================================
# manual_trigger
# =============================================================================

class TestManualTrigger:
    def test_manual_resets_calculation(self):
        t0 = _ts(2024, 6, 15, 10, 0, 0)
        with patch('time.time', return_value=t0):
            conf = getNew_schedule_config(intervall=5, minutes={0: True})
            sched = PoPTSchedule(conf)
            sched.manual_trigger()

        with patch('time.time', return_value=_ts(2024, 6, 15, 10, 0, 1)):
            assert not sched.is_schedule()

        with patch('time.time', return_value=_ts(2024, 6, 15, 11, 0, 1)):
            assert sched.is_schedule()

    def test_manual_trigger_allows_immediate_recalc_interval(self):
        t0 = _ts(2024, 6, 15, 10, 0, 0)
        with patch('time.time', return_value=t0):
            conf = getNew_schedule_config(intervall=5)
            sched = PoPTSchedule(conf)
            sched.manual_trigger()

        with patch('time.time', return_value=t0 + 5 * 60 + 1):
            assert sched.is_schedule()


# =============================================================================
# re_init
# =============================================================================

class TestReInit:
    def test_re_init_resets_state(self):
        t0 = _ts(2024, 6, 15, 10, 0, 0)
        with patch('time.time', return_value=t0):
            conf = getNew_schedule_config(intervall=5)
            sched = PoPTSchedule(conf)
            sched.re_init()
            assert not sched.is_schedule()


# =============================================================================
# Combined conditions
# =============================================================================

class TestCombined:
    def test_month_weekday_hour_minute(self):
        t0 = _ts(2024, 6, 17, 10, 0, 0)
        with patch('time.time', return_value=t0):
            conf = getNew_schedule_config(
                intervall=0,
                month={6: True},
                week_days={'MO': True},
                hours={10: True},
                minutes={0: True},
            )
            sched = PoPTSchedule(conf)
            assert not sched.is_schedule()

        with patch('time.time', return_value=_ts(2024, 6, 17, 10, 0, 1)):
            assert sched.is_schedule()

        with patch('time.time', return_value=_ts(2024, 6, 18, 10, 0, 1)):
            assert not sched.is_schedule()

    def test_no_conditions_but_repeat_min(self):
        t0 = _ts(2024, 6, 15, 10, 0, 0)
        with patch('time.time', return_value=t0):
            conf = getNew_schedule_config(intervall=10)
            sched = PoPTSchedule(conf)
            assert not sched.is_schedule()

        with patch('time.time', return_value=t0 + 600 + 1):
            assert sched.is_schedule()

    def test_no_date_conditions_and_no_repeat_min_never_triggers(self):
        t0 = _ts(2024, 6, 15, 10, 0, 0)
        with patch('time.time', return_value=t0):
            conf = getNew_schedule_config(intervall=0)
            sched = PoPTSchedule(conf)
            assert not sched.is_schedule()

        with patch('time.time', return_value=t0 + 86400):
            assert not sched.is_schedule()


# =============================================================================
# Edge cases
# =============================================================================

class TestEdgeCases:
    def test_no_matching_time_in_range(self):
        t0 = _ts(2024, 6, 15, 10, 0, 0)
        with patch('time.time', return_value=t0):
            conf = getNew_schedule_config(
                intervall=0,
                month={12: True},
                month_day={25: True},
                hours={10: True},
                minutes={0: True},
            )
            sched = PoPTSchedule(conf)
            assert not sched.is_schedule()

        with patch('time.time', return_value=_ts(2024, 12, 25, 10, 0, 1)):
            assert sched.is_schedule()

    def test_set_interval_false_with_hourly(self):
        t0 = _ts(2024, 6, 15, 9, 55, 0)
        with patch('time.time', return_value=t0):
            conf = getNew_schedule_config(intervall=0, hours={10: True}, set_interval=False)
            sched = PoPTSchedule(conf)
            assert not sched.is_schedule()

        with patch('time.time', return_value=_ts(2024, 6, 15, 10, 0, 1)):
            assert sched.is_schedule()

    def test_multiple_hours_same_day(self):
        t0 = _ts(2024, 6, 15, 8, 0, 0)
        with patch('time.time', return_value=t0):
            conf = getNew_schedule_config(intervall=0, hours={9: True, 17: True}, minutes={0: True})
            sched = PoPTSchedule(conf)
            assert not sched.is_schedule()

        with patch('time.time', return_value=_ts(2024, 6, 15, 9, 0, 1)):
            assert sched.is_schedule()

        with patch('time.time', return_value=_ts(2024, 6, 15, 17, 0, 1)):
            assert sched.is_schedule()

    def test_cross_midnight(self):
        t0 = _ts(2024, 6, 15, 23, 45, 0)
        with patch('time.time', return_value=t0):
            conf = getNew_schedule_config(intervall=0, hours={0: True}, minutes={5: True})
            sched = PoPTSchedule(conf)
            assert not sched.is_schedule()

        with patch('time.time', return_value=_ts(2024, 6, 16, 0, 5, 1)):
            assert sched.is_schedule()

    def test_empty_minutes_with_hours_no_double_trigger(self):
        t0 = _ts(2024, 6, 15, 9, 59, 55)
        with patch('time.time', return_value=t0):
            conf = getNew_schedule_config(intervall=1, hours={10: True})
            sched = PoPTSchedule(conf)
            assert not sched.is_schedule()

        with patch('time.time', return_value=_ts(2024, 6, 15, 10, 1, 1)):
            assert sched.is_schedule()

        with patch('time.time', return_value=_ts(2024, 6, 15, 10, 1, 2)):
            assert not sched.is_schedule()
