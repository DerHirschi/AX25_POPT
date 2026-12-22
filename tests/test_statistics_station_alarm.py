"""Station alarm core (R41 S2, core/station_alarm.py; planning DEV-UserDB/berichte/SKIZZE_MH_USERDB_GUI.md
version 4, sections 3/3a, user decisions F1/F2/F6/Q9).

Pure core tests with an injected clock and invented calls (MD<n>xxx), plus the MH hook (white list on a port
whose alarm is off, APRS-RF hook, update note, saved day masks). No files outside a temporary directory.
"""
import os
import pickle
import tempfile
import threading
import time
import unittest
from collections import deque
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

from core import station_alarm as sa
from core.station_alarm import DAY, StationAlarm, days_set, last_days, mark, utc_day

T0 = 1_800_000_000.0 - 1_800_000_000.0 % DAY + 12 * 3600       # noon UTC of a fixed day


def make(**cfg):
    base = {'new': True, 'back_days': 30, 'rare': False, 'dx_km': 150, 'per_call_h': 0, 'flood_h': 1000}
    base.update(cfg)
    return StationAlarm(base, own_bases=lambda: frozenset({'MD9OWN'}))


def reason(dec):
    return None if dec is None else dec.reason


class TestMasks(unittest.TestCase):

    def test_mark_and_count(self):
        rec = [100, 0]
        for d in (100, 98, 95):
            mark(rec, d)
        self.assertEqual(days_set(rec, 90, 100), 3)
        mark(rec, 103)                                  # shifts, old days stay
        self.assertEqual(rec[0], 103)
        self.assertEqual(days_set(rec, 90, 103), 4)
        self.assertEqual(last_days(rec, 103, 2), [100, 98])

    def test_window_drops_old_days(self):
        rec = [0, 0]
        mark(rec, 0)
        mark(rec, sa.WINDOW + 5)
        self.assertEqual(days_set(rec, -10, sa.WINDOW + 5), 1)


class TestReasons(unittest.TestCase):

    def test_new_once_per_base_call_over_sources(self):
        alarm = make()
        self.assertEqual(reason(alarm.decide('MD1AAA-7', 'ax25', 0, T0)), 'new')
        self.assertIsNone(alarm.decide('MD1AAA', 'aprs_rf', 1, T0 + 60))
        self.assertIsNone(alarm.decide('MD1AAA-2', 'ax25', 2, T0 + 120))

    def test_known_in_mh_is_not_new(self):
        self.assertIsNone(make().decide('MD1AAA', 'ax25', 0, T0, known=True))

    def test_aprs_is_never(self):
        alarm = make(white=['MD1AAA'])
        self.assertIsNone(alarm.decide('MD1AAA', 'aprs_is', None, T0))
        self.assertEqual(alarm.days, {})                # not even recorded

    def test_own_calls_never(self):
        alarm = make(white=['MD9*'])
        self.assertIsNone(alarm.decide('MD9OWN-3', 'ax25', 0, T0))

    def test_back_after_gap_minus_downtime(self):
        got = []
        for after in (4 * DAY, 5 * DAY):
            alarm = make(new=False, back_days=3)
            alarm.decide('MD1AAA', 'ax25', 0, T0)
            alarm.set_downtime(T0 + 4 * DAY, 2 * DAY)   # off for 2 days before this start
            dec = alarm.decide('MD1AAA', 'ax25', 0, T0 + after)
            got.append(None if dec is None else (dec.reason, dec.days))
        self.assertEqual(got, [None, ('back', 3)])

    def test_back_uses_callers_last_seen(self):
        alarm = make(new=False, back_days=3)
        dec = alarm.decide('MD1AAA', 'ax25', 0, T0, known=True, last_seen=T0 - 5 * DAY)
        self.assertEqual((reason(dec), dec.days), ('back', 5))

    def test_dx_only_first_time_and_direct(self):
        alarm = make(new=False)
        self.assertIsNone(alarm.decide('MD1AAA', 'ax25', 0, T0, km=200, direct=False))
        self.assertEqual(reason(alarm.decide('MD1BBB', 'ax25', 0, T0, km=200)), 'dx')
        self.assertIsNone(alarm.decide('MD1CCC', 'ax25', 0, T0, km=200, dist_known_before=True))
        self.assertIsNone(alarm.decide('MD1DDD', 'ax25', 0, T0, km=100))

    def test_unknown_only_when_switched_on(self):
        self.assertIsNone(make(new=False).decide('MD1AAA', 'ax25', 0, T0, unknown=True))
        self.assertEqual(reason(make(new=False, unknown=True).decide('MD1AAA', 'ax25', 0, T0, unknown=True)),
                         'unknown')

    def test_port_off(self):
        self.assertIsNone(make().decide('MD1AAA', 'ax25', 0, T0, port_on=False))


class TestRare(unittest.TestCase):

    def run_days(self, alarm, n, until):
        for i in range(n, 0, -1):
            alarm.note_running(until - i * DAY)

    def test_run_in(self):
        alarm = make(new=False, back_days=0, rare=True, rare_window=10, rare_days=2)
        self.run_days(alarm, 9, T0)
        alarm.decide('MD1AAA', 'ax25', 0, T0 - 3 * DAY)
        self.assertIsNone(alarm.decide('MD1AAA', 'ax25', 0, T0))        # 9 running days: run-in

    def test_rare_and_not_rare(self):
        alarm = make(new=False, back_days=0, rare=True, rare_window=10, rare_days=2)
        self.run_days(alarm, 12, T0)
        for d in (3, 7):
            alarm.decide('MD1AAA', 'ax25', 0, T0 - d * DAY)
        for d in (1, 2, 3):
            alarm.decide('MD1BBB', 'ax25', 0, T0 - d * DAY)
        dec = alarm.decide('MD1AAA', 'ax25', 0, T0)
        self.assertEqual((reason(dec), dec.days), ('rare', 2))
        self.assertIsNone(alarm.decide('MD1BBB', 'ax25', 0, T0))         # 3 of 10 days: not rare
        self.assertIsNone(alarm.decide('MD1AAA', 'ax25', 0, T0 + 60))    # heard today already

    def test_off_days_do_not_count(self):
        alarm = make(new=False, back_days=0, rare=True, rare_window=10, rare_days=2)
        for i in list(range(30, 20, -1)):                                # 10 running days long ago
            alarm.note_running(T0 - i * DAY)
        for d in (22, 23, 24):
            alarm.decide('MD1AAA', 'ax25', 0, T0 - d * DAY)
        self.assertIsNone(alarm.decide('MD1AAA', 'ax25', 0, T0))         # 3 of the last 10 running days


@unittest.skipUnless(sa.CallPatterns, 'core/call_pattern.py (DEV-UserDB, R41 S1) not in this tree')
class TestLists(unittest.TestCase):

    def test_black_beats_reasons(self):
        alarm = make(black=['MD1*'])
        self.assertIsNone(alarm.decide('MD1AAA', 'ax25', 0, T0))
        self.assertEqual(reason(alarm.decide('MD2AAA', 'ax25', 0, T0)), 'new')

    def test_white_alarms_without_reason_and_on_ports_off(self):
        alarm = make(new=False, white=['MD1*'])
        dec = alarm.decide('MD1AAA', 'ax25', 0, T0, port_on=False, known=True)
        self.assertEqual((reason(dec), dec.pattern), ('list', 'MD1*'))
        self.assertIsNone(alarm.decide('MD2AAA', 'ax25', 0, T0, port_on=False))

    def test_more_specific_wins_tie_black(self):
        alarm = make(new=False, white=['MD1ABC'], black=['MD1*'])
        self.assertEqual(reason(alarm.decide('MD1ABC', 'ax25', 0, T0)), 'list')
        self.assertIsNone(alarm.decide('MD1XYZ', 'ax25', 0, T0))
        tie = make(new=False, white=['MD1*'], black=['MD1*'])
        self.assertIsNone(tie.decide('MD1ABC', 'ax25', 0, T0))

    def test_reason_keeps_white_pattern(self):
        dec = make(white=['MD1*']).decide('MD1AAA', 'ax25', 0, T0)
        self.assertEqual((reason(dec), dec.pattern), ('new', 'MD1*'))

    def test_cache_cleared_on_configure(self):
        alarm = make(new=False, white=['MD1*'])
        self.assertEqual(alarm.list_verdict('MD1AAA')[0], 'white')
        alarm.configure({'new': False, 'black': ['MD1*'], 'per_call_h': 0})
        self.assertEqual(alarm.list_verdict('MD1AAA')[0], 'black')

    def test_invalid_entries_reported(self):
        alarm = make(white=['*', 'MD1*', 'äö'])
        self.assertEqual(sorted(alarm.invalid), ['*', 'äö'])
        self.assertEqual(alarm.list_verdict('MD1AAA')[0], 'white')


class TestLimits(unittest.TestCase):

    @unittest.skipUnless(sa.CallPatterns, 'needs core/call_pattern.py')
    def test_per_call_limit_also_for_white(self):
        alarm = make(new=False, white=['MD1*'], per_call_h=6)
        self.assertEqual(reason(alarm.decide('MD1AAA', 'ax25', 0, T0)), 'list')
        self.assertIsNone(alarm.decide('MD1AAA-1', 'ax25', 0, T0 + 3600))
        self.assertEqual(reason(alarm.decide('MD1AAA', 'ax25', 0, T0 + 6 * 3600)), 'list')

    def test_flood_brake_and_summary(self):
        alarm = make(flood_h=3)
        hour = T0 - T0 % 3600
        got = [reason(alarm.decide(f'MD{i}AAA', 'ax25', 0, hour + i)) for i in range(1, 7)]
        self.assertEqual(got, ['new'] * 3 + [None] * 3)
        self.assertIsNone(alarm.take_more(hour + 600))                  # hour not over
        more = alarm.take_more(hour + 3600)
        self.assertEqual((more.reason, more.more), ('more', 3))
        self.assertIsNone(alarm.take_more(hour + 3700))                 # once


class TestState(unittest.TestCase):

    def test_round_trip(self):
        alarm = make()
        alarm.decide('MD1AAA', 'ax25', 0, T0)
        state = pickle.loads(pickle.dumps(alarm.to_state()))
        other = make()
        self.assertTrue(other.from_state(state))
        self.assertIsNone(other.decide('MD1AAA', 'ax25', 0, T0 + DAY))   # not new any more
        self.assertEqual(other.running_days(utc_day(T0), utc_day(T0)), 1)

    def test_bad_state(self):
        alarm = make()
        for bad in (None, [], {'v': 2}, {'v': 1, 'days': {'X': 'bad'}, 'run': 'x'}):
            alarm.from_state(bad)
        self.assertEqual(alarm.days, {})

    def test_seed_and_trim(self):
        alarm = make()
        alarm.seed([('MD1AAA', T0 - DAY), ('', T0), ('MD1BBB', 0)])
        self.assertEqual(list(alarm.days), ['MD1AAA'])
        self.assertEqual(alarm.trim(T0 + sa.WINDOW * 5 * DAY), 1)


class TestMHHook(unittest.TestCase):
    """The MH side: settings in mh_cfg, white list on a port whose alarm is off, APRS-RF hook, update note."""

    def setUp(self):
        from ax25.ax25_util import ax25MHList
        self.mhl = ax25MHList
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for name, value in (('USER_DB', MagicMock()), ('LOG_BOOK', MagicMock()),
                            ('CFG_mh_data_file', os.path.join(self.tmp.name, 'mh.popt'))):
            p = patch.object(ax25MHList, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.popt_cfg = MagicMock()
        self.mh_cfg = {'parm_lastseen_alarm': 1, 'parm_alarm_ports': [0], 'parm_new_call_alarm': False,
                       'alarm_white': ['MD5*']}
        self.popt_cfg.get_CFG_MH.side_effect = lambda: dict(self.mh_cfg)
        self.popt_cfg.set_CFG_MH.side_effect = lambda cfg: self.mh_cfg.update(cfg)
        p = patch.object(ax25MHList, 'POPT_CFG', self.popt_cfg)
        p.start()
        self.addCleanup(p.stop)
        mh = ax25MHList.MHList.__new__(ax25MHList.MHList)
        mh._MH_db = {}
        mh._short_MH = deque([], maxlen=40)
        mh._lock = threading.Lock()
        mh._session_start = time.time()
        mh._ssid_index = None
        mh._own_bases = (time.monotonic() + 10 ** 6, frozenset({'MD9OWN'}))
        mh._port_handler = MagicMock()
        mh.dx_alarm_trigger = False
        mh.last_dx_alarm = 0
        mh._load_fm_cfg()
        self.mh = mh

    def test_update_note_once(self):
        self.assertEqual(self.mh.parm_lastseen_alarm, 30)
        self.assertEqual(len(self.mh.alarm_notes), 1)
        self.assertTrue(self.mh_cfg['alarm_v2'])
        self.mh._load_fm_cfg()
        self.assertEqual(self.mh.alarm_notes, [])

    def test_lastseen_off_stays_off(self):
        self.mh_cfg = {'parm_lastseen_alarm': 0}
        self.mh._load_fm_cfg()
        self.assertEqual((self.mh.parm_lastseen_alarm, self.mh.alarm_notes), (0, []))

    @unittest.skipUnless(sa.CallPatterns, 'needs core/call_pattern.py')
    def test_aprs_rf_white_on_port_off_and_aprs_is_never(self):
        self.assertTrue(self.mh.station_alarm_heard('MD5AAA', 'aprs_rf', port_id=3))
        hist = list(self.mh.dx_alarm_perma_hist.values())
        self.assertEqual([(h['call_str'], h['reason'], h['pattern'], h['typ']) for h in hist],
                         [('MD5AAA', 'list', 'MD5*', 'APRS_RF')])
        self.assertFalse(self.mh.station_alarm_heard('MD5BBB', 'aprs_is', port_id=3))

    @unittest.skipUnless(sa.CallPatterns, 'needs core/call_pattern.py')
    def test_event_to_listeners(self):
        got = []
        bad = MagicMock(side_effect=RuntimeError('subscriber bug'))
        self.mh.add_station_alarm_listener(bad)
        self.mh.add_station_alarm_listener(got.append)
        self.mh.add_station_alarm_listener(got.append)                  # once
        with self.assertLogs('PoPT', level='ERROR'):
            self.mh.station_alarm_heard('MD5AAA-9', 'aprs_rf', port_id=2, ts=T0, km=321.5)
        self.assertEqual(len(got), 1)
        ev = got[0]
        self.assertEqual(sorted(ev), sorted(sa.EVENT_FIELDS))
        self.assertEqual((ev['event'], ev['call'], ev['base'], ev['reason'], ev['port'], ev['source'], ev['km'],
                          ev['pattern']),
                         ('station_alarm', 'MD5AAA-9', 'MD5AAA', 'dx', 2, 'aprs_rf', 321.5, 'MD5*'))
        self.mh.remove_station_alarm_listener(got.append)
        self.mh.remove_station_alarm_listener(bad)
        self.mh.station_alarm_heard('MD5BBB', 'aprs_rf', port_id=2, ts=T0)
        self.assertEqual(len(got), 1)

    def test_event_reason_names(self):
        ev = sa.station_alarm_event(call='md1aaa', reason='back', port=-1, km=-1, bearing=370, days=40)
        self.assertEqual((ev['call'], ev['port'], ev['km'], ev['bearing'], ev['days']), ('MD1AAA', None, None,
                                                                                      10.0, 40))
        self.assertEqual(self.mhl.REASON_EVENT, {'lastseen': 'back', 'dist': 'dx'})

    @unittest.skipUnless(sa.CallPatterns, 'needs core/call_pattern.py')
    def test_set_alarm_cfg_lists(self):
        self.assertTrue(self.mh.set_alarm_cfg({'alarm_black': ['md6* '], 'parm_rare_days': 3}))
        self.assertEqual(self.mh_cfg['alarm_black'], ['MD6*'])
        self.assertEqual(self.mh.station_alarm.cfg['rare_days'], 3)
        self.assertEqual(self.mh.station_alarm.list_verdict('MD6AAA')[0], 'black')
        self.assertFalse(self.mh.set_alarm_cfg({'alarm_white': 'MD1*'}))
        self.assertFalse(self.mh.set_alarm_cfg({'parm_rare_days': 31}))

    @unittest.skipUnless(sa.CallPatterns, 'needs core/call_pattern.py')
    def test_state_saved_and_loaded(self):
        self.mh.station_alarm_heard('MD5AAA', 'aprs_rf', port_id=0, ts=T0)
        self.mh._save_alarm_state()
        self.mh.station_alarm = None
        self.mh._load_fm_cfg()
        self.assertIn('MD5AAA', self.mh.station_alarm.days)

    def test_first_start_seeded_from_mh(self):
        ent = MagicMock(last_seen=datetime.fromtimestamp(T0) - timedelta(days=2))
        self.mh._MH_db = {0: {'MD7AAA-1': ent}}
        self.mh.station_alarm = None
        self.mh._load_fm_cfg()
        self.assertIn('MD7AAA', self.mh.station_alarm.days)


class TestAuditEvent(unittest.TestCase):
    """The alarm history of the MH as audit events (routes provider, kind 'station_alarm')."""

    def test_events(self):
        from types import SimpleNamespace
        from core.statistics.ax25_routes_provider import Ax25RoutesProvider
        when = datetime.fromtimestamp(T0)
        mh = SimpleNamespace(dx_alarm_perma_hist={
            'k1': {'ts': when, 'call_str': 'MD1AAA', 'reason': 'rare', 'port_id': 0, 'typ': 'MHEARD',
                   'unseen_days': 2, 'dist': 0},
            'k2': {'ts': when, 'call_str': 'MD2AAA', 'port_id': 1, 'typ': 'MHEARD'},           # before R9
            'k3': {'ts': 'bad', 'call_str': 'MD3AAA'}},
            path_stats=lambda: {})
        prov = Ax25RoutesProvider(get_mh=lambda: mh, get_ports=dict)
        evs = prov.events(T0 - 1, T0 + 1, kinds=['station_alarm'])
        self.assertEqual(sorted((e.entity_id, e.args['reason'], e.args.get('days')) for e in evs),
                         [('MD1AAA', 'rare', 2), ('MD2AAA', '?', None)])
        self.assertTrue(all(e.kind == 'station_alarm' and e.severity == 'warn' for e in evs))
        self.assertEqual(prov.events(T0 - 1, T0 + 1, kinds=['path_new']), [])
        self.assertEqual(len(prov.events(T0 - 1, T0 + 1)), 2)


if __name__ == '__main__':
    unittest.main()
