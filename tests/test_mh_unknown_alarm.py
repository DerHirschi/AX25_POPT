"""Station alarm "Not in user DB" (parm_unknown_alarm; Handbuch R81, KOORDINATION>CORE-238): the MH never passed
unknown to StationAlarm.decide, so the switch did nothing. Now the MH frame path and the APRS-RF hook pass
userdb_blank(entry): no entry, or one without any data and never connected (doc/specs/station_alarm.txt 2) -
the MH creates an entry for every heard station, so "no entry" alone would never alarm. Real MH (mh_input /
mh_task) with a fake user DB. Counter-check: without unknown= in _station_alarm_decide the frame test is red.
Calls invented.
"""
import tempfile
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order)
from ax25.ax25_util import ax25MHList, ax25Statistics
from ax25.ax25_util.ax25MHList import userdb_blank


def _frame(fm):
    return dict(from_call_str=fm, to_call_str='CQ', via_calls=[], ctl_flag='UI', raw_len=20, payload_len=5,
                rx_time=datetime.now(), axip_add=('', 0), uid=f'{fm}:CQ')


def _entry(**fields):
    base = dict(LOC='', Distance=0, Name='', QTH='', Connects=0, last_conn=None)
    base.update(fields)
    return SimpleNamespace(**base)


class _UserDB:
    def __init__(self, entries):
        self.entries = entries

    def get_entry(self, call, add_new=True):
        ent = self.entries.get(call)
        if ent is None and add_new:
            ent = self.entries[call] = _entry()       # the MH creates a blank entry for a new station
        return ent

    def set_typ(self, **kwargs):
        pass

    def get_AXIP(self, call):
        return '', 0


class Blank(unittest.TestCase):
    def test_rules(self):
        self.assertTrue(userdb_blank(None))
        self.assertTrue(userdb_blank(_entry()))
        self.assertFalse(userdb_blank(_entry(Name='Otto')))
        self.assertFalse(userdb_blank(_entry(LOC='JO40AA')))
        self.assertFalse(userdb_blank(_entry(Connects=1)))
        self.assertFalse(userdb_blank(_entry(last_conn=datetime.now())))
        self.assertFalse(userdb_blank(_entry(Connects='x')))        # odd entry: no alarm reason


class Flood(unittest.TestCase):
    """ SECURITY KANN 1 (CORE>SECURITY-103): a flood of invented calls with "Not in user DB" on - the brake of
        StationAlarm (flood_h per hour over all reasons, then one '+n more') caps it; factory: the switch off """
    def test_hundred_invented_calls(self):
        from core.station_alarm import DEFAULTS, StationAlarm
        self.assertIs(DEFAULTS['unknown'], False)
        for flood_h, want in ((20, 20), (1, 1)):
            alarm = StationAlarm({'new': False, 'back_days': 0, 'rare': False, 'dx_km': 0, 'unknown': True,
                                  'per_call_h': 6, 'flood_h': flood_h}, own_bases=lambda: frozenset())
            t0 = 1_800_000_000.0 - 1_800_000_000.0 % 3600 + 60
            got = [alarm.decide(f'MD{i % 10}X{i:03d}', 'ax25', 0, t0 + i * 0.5, unknown=True) for i in range(100)]
            self.assertEqual(sum(d is not None for d in got), want)
            more = alarm.take_more(t0 + 3600)
            self.assertIsNotNone(more)
            self.assertEqual((more.reason, more.more), ('more', 100 - want))

    def test_dx_mode_not_started_by_unknown_from_factory(self):
        from core import dx_mode
        self.assertIs(dx_mode.DX_DEFAULTS['auto_on_dx_alarm'], False)
        self.assertEqual(dx_mode.DX_DEFAULTS['auto_reasons'], ['dx'])


class MHPath(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.userdb = _UserDB({'MD2KNW': _entry(Name='Bekannt')})
        for name, value in (('CFG_mh_data_file', tmp.name + '/mh.popt'), ('USER_DB', self.userdb)):
            p = mock.patch.object(ax25MHList, name, value)
            p.start()
            self.addCleanup(p.stop)
        # its own factory mh_cfg: the MH loads dx_alarm_perma_hist from POPT_CFG, an earlier test of the run may
        # have left alarms there (test_mh_statistics: AAA, DIGI1 'new') - red only in *mh*.py, green alone
        from cfg.default_config import getNew_MH_cfg
        p = mock.patch.object(ax25MHList.POPT_CFG, 'get_CFG_MH', lambda: getNew_MH_cfg())
        p.start()
        self.addCleanup(p.stop)
        self.mh = ax25Statistics.MH(SimpleNamespace(api=SimpleNamespace(set_dxAlarm=lambda: None)))
        for key, value in (('parm_new_call_alarm', False), ('parm_lastseen_alarm', 0), ('parm_distance_alarm', 0),
                           ('parm_rare_alarm', False), ('parm_unknown_alarm', True), ('parm_alarm_ports', [0]),
                           ('parm_alarm_per_call_h', 0), ('alarm_white', []), ('alarm_black', [])):
            setattr(self.mh, key, value)

    def _reasons(self):
        return {h['call_str']: h['reason'] for h in self.mh.dx_alarm_perma_hist.values()}

    def _feed(self, call):
        self.mh.mh_input(_frame(call), 0, tx=False)
        self.assertTrue(self.mh.mh_task())

    def test_frame_of_a_blank_station_alarms(self):
        self._feed('MD2NEU')
        self._feed('MD2KNW')
        self.assertEqual(self._reasons(), {'MD2NEU': 'unknown'})

    def test_switch_off_no_alarm(self):
        self.mh.parm_unknown_alarm = False
        self._feed('MD2NEU')
        self.assertEqual(self._reasons(), {})

    def test_aprs_rf_hook(self):
        self.assertTrue(self.mh.station_alarm_heard('MD3NEU', 'aprs_rf', port_id=0))
        self.assertFalse(self.mh.station_alarm_heard('MD2KNW', 'aprs_rf', port_id=0))
        self.assertEqual(self._reasons(), {'MD3NEU': 'unknown'})


if __name__ == '__main__':
    unittest.main()
