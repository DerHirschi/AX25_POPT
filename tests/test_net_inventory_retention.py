"""
Retention of the network inventory: core/net_inventory/retention.purge_cutoffs (PRIO 63 N4) and, end to end,
net_inventory_purge of DEV-DB on SQLite: nothing inside the retention is deleted, the day just outside is.
"""
import time
import unittest
from unittest import mock

from cfg.net_inventory_cfg import LIMITS, normalize_net_inventory_cfg
from core.net_inventory import retention as ret
from core.net_inventory.catalog import DEFAULTS
from sql_db import db_net_inventory

NOW = 1798000000                 # 2026-12-23, fixed (UTC)
DAY = ret.DAY_S


def utc_day(ts):
    return time.strftime('%Y-%m-%d', time.gmtime(ts))


class CutoffTest(unittest.TestCase):

    def setUp(self):        # one epoch per table, as before feature/db 8aa19f28; split tests patch their own
        patcher = mock.patch.object(ret, '_db_split', return_value=None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_defaults_give_all_tables(self):
        cut = ret.purge_cutoffs({}, NOW)
        self.assertEqual(set(cut), set(ret.TABLE_KEYS) & set(db_net_inventory._PURGE_COL))
        self.assertEqual(cut['net_seen_day'], NOW - 90 * DAY)
        self.assertEqual(cut['net_event'], NOW - 365 * DAY)
        self.assertEqual(cut['net_station'], NOW - 400 * DAY)

    def test_keys_are_config_keys(self):
        for key in ret.TABLE_KEYS.values():
            self.assertIn(key, DEFAULTS)
            self.assertIn(key, LIMITS)
            self.assertEqual(LIMITS[key][0], 0)

    def test_zero_means_never(self):
        cut = ret.purge_cutoffs({'keep_event_d': 0}, NOW)
        self.assertNotIn('net_event', cut)
        self.assertEqual(ret.purge_cutoffs({k: 0 for k in ret.TABLE_KEYS.values()}, NOW), {})

    def test_small_values_count_as_minimum(self):
        for days in (1, 6, 7):
            self.assertEqual(ret.purge_cutoffs({'keep_event_d': days}, NOW)['net_event'],
                             NOW - ret.MIN_KEEP_D * DAY)
        self.assertEqual(ret.purge_cutoffs({'keep_event_d': 8}, NOW)['net_event'], NOW - 8 * DAY)

    def test_bad_values_fall_back_to_default(self):
        for bad in ('30', None, True, 2.5):
            self.assertEqual(ret.purge_cutoffs({'keep_event_d': bad}, NOW)['net_event'], NOW - 365 * DAY)
        self.assertNotIn('net_event', ret.purge_cutoffs({'keep_event_d': -5}, NOW))   # clamped to 0: the safe side
        self.assertEqual(normalize_net_inventory_cfg({'keep_event_d': 99999})['keep_event_d'], 3650)
        self.assertEqual(ret.purge_cutoffs(None, NOW), ret.purge_cutoffs({}, NOW))

    def test_split_without_db_support_takes_the_longer(self):
        with mock.patch.object(ret, '_db_split', return_value=None):
            cut = ret.purge_cutoffs({}, NOW)
            self.assertEqual(cut['net_seen_day'], NOW - 90 * DAY)        # AIS 30 / rest 90 -> 90
            self.assertEqual(cut['net_pos_hist'], NOW - 365 * DAY)
            self.assertNotIn('net_seen_day', ret.purge_cutoffs({'keep_seen_ais_d': 0}, NOW))   # never: keep all
            self.assertEqual(ret.purge_cutoffs({'keep_seen_ais_d': 200}, NOW)['net_seen_day'], NOW - 200 * DAY)

    def test_split_with_db_support(self):
        with mock.patch.object(ret, '_db_split', return_value={'net_seen_day': 'src', 'net_pos_hist': 'mobile'}):
            cut = ret.purge_cutoffs({}, NOW)
            self.assertEqual(cut['net_seen_day'], {'AIS': NOW - 30 * DAY, '*': NOW - 90 * DAY})
            self.assertEqual(cut['net_pos_hist'], {'mobile': NOW - 30 * DAY, '*': NOW - 365 * DAY})
            cut = ret.purge_cutoffs({'keep_seen_ais_d': 0, 'keep_pos_hist_d': 0}, NOW)
            self.assertEqual(cut['net_seen_day'], {'AIS': 0, '*': NOW - 90 * DAY})       # 0: keeps AIS
            self.assertEqual(cut['net_pos_hist'], {'mobile': NOW - 30 * DAY, '*': 0})
            never = ret.purge_cutoffs({'keep_seen_ais_d': 0, 'keep_seen_day_d': 0}, NOW)
            self.assertNotIn('net_seen_day', never)
        with mock.patch.object(ret, '_db_split', return_value={'net_seen_day': 'src'}):      # only one of both
            cut = ret.purge_cutoffs({}, NOW)
            self.assertIsInstance(cut['net_seen_day'], dict)
            self.assertEqual(cut['net_pos_hist'], NOW - 365 * DAY)

    def test_bad_now_gives_nothing(self):
        for bad in (None, 0, -1, True, '1798000000'):
            self.assertEqual(ret.purge_cutoffs({}, bad), {})

    def test_tables_known_to_the_db(self):
        self.assertTrue(set(ret.TABLE_KEYS) - {'net_node_profile'} <= set(db_net_inventory._PURGE_COL))
        self.assertNotIn('net_port', ret.TABLE_KEYS)

    def test_unknown_table_is_left_out(self):
        """ net_node_profile only when the DB method knows it (feature/db d2e1894a), never a ValueError """
        with mock.patch.object(db_net_inventory, '_PURGE_COL', {'net_event': 'ts'}):
            self.assertEqual(set(ret.purge_cutoffs({}, NOW)), {'net_event'})
        with mock.patch.object(db_net_inventory, '_PURGE_COL', dict(db_net_inventory._PURGE_COL,
                                                                   net_node_profile='last_seen')):
            cut = ret.purge_cutoffs({}, NOW)
        self.assertEqual(cut['net_node_profile'], cut['net_station'])


class DetectTest(unittest.TestCase):

    def test_db_split_detection(self):
        self.assertEqual(ret._db_split(), getattr(db_net_inventory, '_PURGE_SPLIT', None))
        with mock.patch.object(db_net_inventory, '_PURGE_SPLIT', {'net_seen_day': 'src'}, create=True):
            self.assertEqual(ret._db_split(), {'net_seen_day': 'src'})


class PurgeKeepsInsideTest(unittest.TestCase):
    """ End to end with the DB method of DEV-DB: a row at the border of the retention stays, one day older goes. """

    def setUp(self):
        import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
        from db_fixtures import make_memory_db
        self.db = make_memory_db(with_data=False)
        patcher = mock.patch.object(ret, '_db_split', return_value=None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _fill(self, cut):
        db = self.db

        def st(call, ts, pinned=0):
            return dict(callsign=call, base_call=call.split('-')[0], typ='NODE', typ_src='NR', typ_time=ts,
                        first_seen=ts, last_seen=ts, last_src='NR', last_how='node', last_port=-1, mobile=0,
                        seen_n_add=1, pinned=pinned)
        c = cut['net_station']
        db.net_station_upsert([st('MD1IN', c), st('MD1OUT', c - 1), st('MD1PIN', c - DAY, pinned=1)])
        c = cut['net_link']
        db.net_link_upsert([dict(a='MD1IN', b='MD2IN', kind='heard', port_id=1, first_seen=c, last_seen=c, n=1),
                            dict(a='MD1OUT', b='MD2OUT', kind='heard', port_id=1, first_seen=c - 1, last_seen=c - 1,
                                 n=1)])
        c = cut['net_event']
        db.net_event_add([dict(ts=c, callsign='MD1IN', kind='new_station'),
                          dict(ts=c - 1, callsign='MD1OUT', kind='new_station')])
        c = cut['net_pos_hist']
        db.net_pos_hist_add([dict(callsign='MD1IN', ts=c, lat=50.0, lon=8.0, src='ARF', accepted=1, mobile=0),
                             dict(callsign='MD1OUT', ts=c - 1, lat=50.0, lon=8.0, src='ARF', accepted=1, mobile=0)])
        c = cut['net_seen_day']
        db.net_seen_day_add([dict(day=utc_day(c), callsign='MD1IN', src='MH', port_id=1, n=1, first_ts=c, last_ts=c),
                             dict(day=utc_day(c - DAY), callsign='MD1OUT', src='MH', port_id=1, n=1,
                                  first_ts=c - DAY, last_ts=c - DAY)])
        c = cut['net_link_day']
        db.net_link_day_add([dict(day=utc_day(c), a='MD1IN', b='MD2IN', kind='heard', n=1),
                             dict(day=utc_day(c - DAY), a='MD1OUT', b='MD2OUT', kind='heard', n=1)])

    def _calls(self, table, col='callsign'):
        return sorted(r[0] for r in self.db._run(f"SELECT {col} FROM {table};"))

    def test_nothing_inside_retention_is_deleted(self):
        cut = ret.purge_cutoffs({}, NOW)
        self._fill(cut)
        res = self.db.net_inventory_purge(cut, pause=0)
        filled = set(cut) - {'net_node_profile'}          # profiles: tested by DEV-DB
        self.assertEqual({t: n for t, n in res.items() if t in filled}, {t: 1 for t in filled})
        self.assertEqual(self._calls('net_station'), ['MD1IN', 'MD1PIN'])
        for table in ('net_event', 'net_pos_hist', 'net_seen_day'):
            self.assertEqual(self._calls(table), ['MD1IN'], table)
        for table in ('net_link', 'net_link_day'):
            self.assertEqual(self._calls(table, 'a'), ['MD1IN'], table)
        self.assertEqual(set(self.db.net_inventory_purge(cut, pause=0).values()), {0})

    def test_zero_keeps_everything(self):
        cut = ret.purge_cutoffs({}, NOW)
        self._fill(cut)
        never = ret.purge_cutoffs({k: 0 for k in ret.TABLE_KEYS.values()}, NOW)
        self.assertEqual(self.db.net_inventory_purge(never, pause=0), {})
        self.assertEqual(self._calls('net_event'), ['MD1IN', 'MD1OUT'])


class SplitPurgeTest(unittest.TestCase):
    """ Dict form end to end, only with DEV-DB's split purge (feature/db 8aa19f28, _PURGE_SPLIT) """

    def setUp(self):
        import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
        from db_fixtures import make_memory_db
        if not isinstance(getattr(db_net_inventory, '_PURGE_SPLIT', None), dict):
            self.skipTest('DB without the split purge (DEV-DB 8aa19f28 not merged yet)')
        self.db = make_memory_db(with_data=False)

    def test_ais_and_mobile_go_earlier(self):
        cut = ret.purge_cutoffs({}, NOW)
        self.assertIsInstance(cut['net_seen_day'], dict)
        c_ais, c_all = cut['net_seen_day']['AIS'], cut['net_seen_day']['*']
        rows = []
        for src, ts, call in (('AIS', c_ais, 'MD1AIN'), ('AIS', c_ais - DAY, 'MD1AOUT'),
                              ('MH', c_ais - DAY, 'MD1MIN'), ('MH', c_all - DAY, 'MD1MOUT')):
            rows.append(dict(day=utc_day(ts), callsign=call, src=src, port_id=1, n=1, first_ts=ts, last_ts=ts))
        self.db.net_seen_day_add(rows)
        m_cut, f_cut = cut['net_pos_hist']['mobile'], cut['net_pos_hist']['*']
        self.db.net_pos_hist_add([
            dict(callsign='MD2MIN', ts=m_cut, lat=50.0, lon=8.0, src='ARF', accepted=1, mobile=1),
            dict(callsign='MD2MOUT', ts=m_cut - 1, lat=50.0, lon=8.0, src='ARF', accepted=1, mobile=1),
            dict(callsign='MD2FIN', ts=m_cut - 1, lat=50.0, lon=8.0, src='ARF', accepted=1, mobile=0),
            dict(callsign='MD2FOUT', ts=f_cut - 1, lat=50.0, lon=8.0, src='ARF', accepted=1, mobile=0)])
        self.db.net_inventory_purge({t: cut[t] for t in ('net_seen_day', 'net_pos_hist')}, pause=0)
        self.assertEqual(sorted(r[0] for r in self.db._run("SELECT callsign FROM net_seen_day;")),
                         ['MD1AIN', 'MD1MIN'])
        self.assertEqual(sorted(r[0] for r in self.db._run("SELECT callsign FROM net_pos_hist;")),
                         ['MD2FIN', 'MD2MIN'])


if __name__ == '__main__':
    unittest.main()
