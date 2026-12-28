"""
PRIO 158 (KOORDINATION>BBS-205/206/207): reachability profile of a forward partner -> one call window suggestion
(bbs/bbs_fwd_reach.py). Patterns are built in local time (like the scheduler), so the tests do not depend on the
time zone. Invented calls MD<n>xxx, nothing on air.
"""
import datetime
import json
import os
import shutil
import stat
import tempfile
import unittest
from unittest import mock

import cli  # noqa: F401  (import order)
from bbs import bbs_fwd_reach as fr
from bbs import bbs_fwd_window
from log_assert import assert_no_logs

START = datetime.datetime(2026, 11, 2, 0, 30)          # a Monday, local time


def ts(dt):
    return dt.timestamp()


def fill(reach, call, weeks, reached, way=fr.WAY_AXIP, every_h=1, start=START):
    """ one try every every_h hours for weeks; reached(datetime) -> bool """
    dt = start
    end = start + datetime.timedelta(weeks=weeks)
    while dt < end:
        reach.note(call, reached(dt), way, ts(dt))
        dt += datetime.timedelta(hours=every_h)
    return ts(end)


def night(dt):                      # every day 22-06
    return dt.hour >= 22 or dt.hour < 6


def weekend_night(dt):              # 23-05, starting Saturday and Sunday (after midnight: Sunday and Monday)
    start_day = dt.weekday() if dt.hour >= 23 else (dt.weekday() - 1) % 7
    return (dt.hour >= 23 or dt.hour < 5) and start_day in (5, 6)


def evening(dt):                    # every day about 18-02
    return dt.hour >= 18 or dt.hour < 2


class Suggest(unittest.TestCase):
    def setUp(self):
        self.reach = fr.FwdReach(persist=False)

    def test_night_box_every_day(self):
        now = fill(self.reach, 'MD5BOX-2', 6, night)
        got = self.reach.suggest('md5box', now=now)
        self.assertEqual(got['state'], fr.SUGGEST)
        self.assertEqual(got['window'], {'window_from': '22:00', 'window_to': '06:00', 'window_days': []})
        self.assertEqual((got['inside'], got['outside'], got['weeks']), (1.0, 0.0, 6))
        self.assertEqual(bbs_fwd_window.norm(got['window']), (got['window'], ''), 'the format of block A')

    def test_weekend_night_over_midnight_belongs_to_the_start_day(self):
        """ user 28.12.: '23:00-05:00 always Saturday and Sunday' - Sat 23 to Sun 05 and Sun 23 to Mon 05 """
        now = fill(self.reach, 'MD5BOX', 6, weekend_night)
        got = self.reach.suggest('MD5BOX', now=now)
        self.assertEqual(got['window'], {'window_from': '23:00', 'window_to': '05:00', 'window_days': [5, 6]})
        win = got['window']
        self.assertTrue(bbs_fwd_window.is_open(win, ts(datetime.datetime(2026, 12, 14, 3, 0))))     # Monday 03:00
        self.assertFalse(bbs_fwd_window.is_open(win, ts(datetime.datetime(2026, 12, 12, 3, 0))))    # Saturday 03:00

    def test_over_the_change_of_summer_time(self):
        """ local time like the scheduler: 6 weeks over the end of summer time (Europe 25.10., USA 01.11.) """
        start = datetime.datetime(2026, 10, 5, 0, 30)
        now = fill(self.reach, 'MD5BOX', 6, night, start=start)
        self.assertEqual(self.reach.suggest('MD5BOX', now=now)['window'],
                         {'window_from': '22:00', 'window_to': '06:00', 'window_days': []})

    def test_evening_box(self):
        now = fill(self.reach, 'MD5BOX', 4, evening)
        self.assertEqual(self.reach.suggest('MD5BOX', now=now)['window'],
                         {'window_from': '18:00', 'window_to': '02:00', 'window_days': []})

    def test_bad_edge_hour_left_out(self):
        """ 06-07 is reached once a week only: inside would still make 80 %, but it stays outside """
        now = fill(self.reach, 'MD5BOX', 6, lambda dt: night(dt) or (dt.hour == 6 and dt.weekday() == 0))
        self.assertEqual(self.reach.suggest('MD5BOX', now=now)['window']['window_to'], '06:00')

    def test_always_reachable_no_suggestion(self):
        now = fill(self.reach, 'MD5BOX', 6, lambda dt: dt.hour != 4)
        got = self.reach.suggest('MD5BOX', now=now)
        self.assertEqual((got['state'], got['window']), (fr.MOSTLY_REACHED, None))

    def test_few_data(self):
        now = fill(self.reach, 'MD5BOX', 2, night)
        self.assertEqual(self.reach.suggest('MD5BOX', now=now)['state'], fr.NO_DATA)
        now = fill(self.reach, 'MD6BOX', 6, night, every_h=48)              # 6 weeks, 21 hours
        self.assertEqual(self.reach.suggest('MD6BOX', now=now)['state'], fr.NO_DATA)
        self.assertEqual(self.reach.suggest('MD9ZZZ', now=now)['state'], fr.NO_DATA)

    def test_pattern_of_two_windows_gives_none(self):
        """ weekdays at night, the weekend all day: no single window (F2) """
        now = fill(self.reach, 'MD5BOX', 6, lambda dt: night(dt) or dt.weekday() >= 5)
        got = self.reach.suggest('MD5BOX', now=now)
        self.assertEqual((got['state'], got['window']), (fr.NO_WINDOW, None))

    def test_never_reached_gives_none(self):
        now = fill(self.reach, 'MD5BOX', 6, lambda dt: False)
        self.assertEqual(self.reach.suggest('MD5BOX', now=now)['state'], fr.NO_WINDOW)

    def test_way_filter(self):
        fill(self.reach, 'MD5BOX', 6, night, way=fr.WAY_AXIP)
        now = fill(self.reach, 'MD5BOX', 6, lambda dt: True, way=fr.WAY_RADIO, every_h=2)
        self.assertEqual(self.reach.suggest('MD5BOX', way='a', now=now)['state'], fr.SUGGEST)
        self.assertEqual(self.reach.suggest('MD5BOX', way='r', now=now)['state'], fr.MOSTLY_REACHED)
        self.assertNotEqual(self.reach.suggest('MD5BOX', now=now)['state'], fr.SUGGEST, 'both ways together')

    def test_decline_and_another_window(self):
        now = fill(self.reach, 'MD5BOX', 6, night)
        key = self.reach.suggest('MD5BOX', now=now)['key']
        self.assertTrue(self.reach.decline('MD5BOX', key, now=now))
        self.assertEqual(self.reach.suggest('MD5BOX', now=now)['state'], fr.DECLINED)
        self.assertEqual(self.reach.suggest('MD5BOX', now=now + fr.DECLINE_DAYS * 86400 - 60)['state'],
                         fr.NO_DATA, 'the old data are gone after 8 weeks anyway')
        self.reach._data['MD5BOX']['d'] = {'01:00-02:00-all': now + 999}
        self.assertEqual(self.reach.suggest('MD5BOX', now=now)['state'], fr.SUGGEST, 'another window')
        self.assertFalse(self.reach.decline('MD9ZZZ', key, now=now))

    def test_key_checked_against_the_current_suggestion(self):
        """ SECURITY>BBS-98 MUSS 1: the client sends only partner + key; the core computes the window anew """
        now = fill(self.reach, 'MD5BOX', 6, night)
        fill(self.reach, 'MD6BOX', 6, evening)
        key = self.reach.suggest('MD5BOX', now=now)['key']
        self.assertEqual(self.reach.check_key('MD5BOX-1', key, now=now),
                         {'window_from': '22:00', 'window_to': '06:00', 'window_days': []})
        self.assertIsNone(self.reach.check_key('MD6BOX', key, now=now), 'the key of another partner')
        self.assertIsNone(self.reach.check_key('MD5BOX', '22:00-06:00-all', now=now), 'no hand-made key')
        self.assertIsNone(self.reach.check_key('MD5BOX', '', now=now))
        self.assertTrue(self.reach.decline('MD5BOX', key, now=now))
        self.assertIsNone(self.reach.check_key('MD5BOX', key, now=now), 'a declined suggestion')
        self.assertFalse(self.reach.decline('MD5BOX', key, now=now))


class Encoding(unittest.TestCase):
    def test_all_27_states_round_trip(self):
        seen = set()
        for a in range(3):
            for r in range(3):
                for n in range(3):
                    char = fr._encode((a, r, n))
                    self.assertEqual(fr._decode(char), (a, r, n))
                    seen.add(char)
        self.assertEqual(len(seen), 27)
        self.assertIn('.', seen)


class Cells(unittest.TestCase):
    def setUp(self):
        self.reach = fr.FwdReach(persist=False)

    def test_outage_counts_hours_not_tries(self):
        """ live log before the backoff fix: 42 tries in 3.5 h -> 4 hours, not 42 failures """
        t0 = ts(datetime.datetime(2026, 12, 28, 13, 33))
        for i in range(42):
            self.reach.note('MD5BOX', False, fr.WAY_AXIP, t0 + i * 300)
        g = self.reach.grid('MD5BOX', now=t0 + 42 * 300)
        self.assertEqual((g['hours'], g['reached']), (4, 0))

    def test_ok_wins_over_fail_in_the_same_hour(self):
        t0 = ts(datetime.datetime(2026, 12, 28, 10, 5))
        self.reach.note('MD5BOX', False, 'a', t0)
        self.reach.note('MD5BOX', True, 'a', t0 + 600)
        self.reach.note('MD5BOX', False, 'a', t0 + 1200)
        self.reach.note('MD5BOX', False, 'r', t0 + 1300)
        row = self.reach._data['MD5BOX']['h']['20261228']
        self.assertEqual(fr._decode(row[10]), (fr._OK, fr._FAIL, fr._NONE))
        self.assertEqual(row[:10] + row[11:], '.' * 23)
        g = self.reach.grid('MD5BOX', now=t0)
        self.assertEqual((g['hours'], g['reached'], g['n'][0][10], g['k'][0][10]), (1, 1, 1, 1))
        self.assertEqual(self.reach.grid('MD5BOX', way='r', now=t0)['reached'], 0)

    def test_bad_input_not_noted(self):
        self.assertFalse(self.reach.note('', True))
        self.assertFalse(self.reach.note('MD5BOX', True, 'x'))
        self.assertEqual(self.reach.calls(), [])

    def test_cell_states(self):
        self.assertEqual([fr.cell_state(*nk) for nk in ((1, 1), (5, 4), (5, 1), (5, 2), (0, 0))],
                         [fr.CELL_UNKNOWN, fr.CELL_GOOD, fr.CELL_BAD, fr.CELL_MIXED, fr.CELL_UNKNOWN])

    def test_eight_weeks_kept(self):
        now = fill(self.reach, 'MD5BOX', 10, night)
        self.assertLessEqual(len(self.reach._data['MD5BOX']['h']), fr.KEEP_DAYS + 1)
        self.assertEqual(self.reach.grid('MD5BOX', now=now)['hours'], fr.KEEP_DAYS * 24)

    def test_partner_bound_and_keep_only(self):
        for i in range(fr.CALLS_MAX):
            self.assertTrue(self.reach.note(f'MD{i % 9 + 1}B{i:03d}', True, 'a', ts(START)))
        with self.assertLogs('BBS', 'INFO'):
            self.assertFalse(self.reach.note('MD1NEW', True, 'a', ts(START)))
        self.reach.keep_only(['MD1B000', 'MD2B001-3'])
        self.assertEqual(self.reach.calls(), ['MD1B000', 'MD2B001'])


class Probe(unittest.TestCase):
    """ F3 / SECURITY>BBS-98 MUSS 2: at most one probe a week and partner, also over a restart """

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_reach_')
        self.addCleanup(shutil.rmtree, self.dir, True)

    def test_first_time_drawn_then_weekly_and_over_a_restart(self):
        now = ts(START)
        r = fr.FwdReach(self.dir, clock=lambda: now)
        with mock.patch.object(fr.random, 'uniform', return_value=3600.0):
            self.assertFalse(r.probe_due('MD5BOX', now), 'the first time is drawn, not now')
        self.assertFalse(r.probe_due('MD5BOX', now + 3599))
        self.assertTrue(r.probe_due('MD5BOX', now + 3600))
        r.probe_done('MD5BOX', now + 3600)
        self.assertTrue(r.save(force=True))
        again = fr.FwdReach(self.dir, clock=lambda: now)
        self.assertFalse(again.probe_due('MD5BOX', now + 3600 + fr.PROBE_EVERY_S - 1))
        self.assertTrue(again.probe_due('MD5BOX', now + 3600 + fr.PROBE_EVERY_S))

    def test_a_time_far_ahead_is_drawn_again(self):
        r = fr.FwdReach(persist=False)
        r._data['MD5BOX'] = {'h': {}, 'd': {}, 'p': ts(START) + 99 * 86400}
        with mock.patch.object(fr.random, 'uniform', return_value=60.0):
            self.assertFalse(r.probe_due('MD5BOX', ts(START)))
        self.assertTrue(r.probe_due('MD5BOX', ts(START) + 60))

    def test_no_call(self):
        self.assertFalse(fr.FwdReach(persist=False).probe_due('', ts(START)))


class File(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_reach_')
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.now = [ts(START)]

    def reach(self):
        return fr.FwdReach(self.dir, clock=lambda: self.now[0])

    def test_round_trip_0600_and_once_a_minute(self):
        r = self.reach()
        fill(r, 'MD5BOX', 1, night)
        self.assertTrue(r.save())
        path = os.path.join(self.dir, fr.FILE_NAME)
        if os.name == 'posix':
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        r.note('MD5BOX', True, 'r', self.now[0])
        self.assertFalse(r.save(), 'not again within a minute')
        self.assertTrue(r.save(force=True))
        self.assertFalse(r.save(force=True), 'nothing new')
        again = self.reach()
        self.assertEqual(again._data, r._data)
        self.assertEqual([f for f in os.listdir(self.dir) if f != fr.FILE_NAME], [], 'no temp file left')

    def test_broken_file_set_aside_and_starts_empty(self):
        """ SECURITY>BBS-98 SOLL 2: never half taken over """
        path = os.path.join(self.dir, fr.FILE_NAME)
        with open(path, 'w') as f:
            f.write('{"MD5BOX": ')
        with self.assertLogs('BBS', 'WARNING'):
            self.assertEqual(self.reach().calls(), [])
        self.assertFalse(os.path.exists(path))
        with open(path + '.bad') as f:
            self.assertEqual(f.read(), '{"MD5BOX": ')

    def test_bad_values_dropped_on_read(self):
        good = 'U' + '.' * 23
        raw = {'MD5BOX': {'h': {'20261228': good, 'x': good, '20261229': 'U!' + '.' * 22, '20261230': 5,
                                '20261231': 'U'},
                          'd': {'k': 'soon', 'j': 9.0}},
               'BAD CALL': {'h': {'20261228': good}}, 'MD6BOX': 'nope'}
        with open(os.path.join(self.dir, fr.FILE_NAME), 'w') as f:
            json.dump(raw, f)
        with assert_no_logs(self, 'BBS'):
            r = self.reach()
        self.assertEqual(r._data, {'MD5BOX': {'h': {'20261228': good}, 'd': {'j': 9.0}}})

    def test_too_big_file_refused(self):
        with open(os.path.join(self.dir, fr.FILE_NAME), 'w') as f:
            f.write(' ' * (fr.FILE_MAX + 1))
        with self.assertLogs('BBS', 'WARNING'):
            self.assertEqual(self.reach().calls(), [])

    def test_full_load_fits(self):
        """ load test (blown-up form): 256 partners x 8 weeks x 3 ways stay well under FILE_MAX """
        r = self.reach()
        end = START + datetime.timedelta(days=fr.KEEP_DAYS)
        for i in range(fr.CALLS_MAX):
            ent = r._data.setdefault(f'MD{i % 9 + 1}B{i:03d}', {'h': {}, 'd': {}})
            dt = START
            while dt < end:
                ent['h'][dt.strftime('%Y%m%d')] = 'Z' * 24
                dt += datetime.timedelta(days=1)
        r._dirty = True
        self.assertTrue(r.save(force=True))
        self.assertLess(os.path.getsize(os.path.join(self.dir, fr.FILE_NAME)), fr.FILE_MAX // 2)
        self.assertEqual(len(self.reach().calls()), fr.CALLS_MAX)


if __name__ == '__main__':
    unittest.main()
