"""R83 user wish (31.12., KOORDINATION>BBS-302): NETX interval 'daily' beside weekly / monthly, factory weekly.
Slot every day 03:30 local + the partner's fixed offset (summer time, month change), no change update with daily
(the next run is always within 24 h - on purpose), 'send now' stays once a UTC day, an unknown value and an older
core fall back to weekly, the receiver's 3 runs a UTC day are never reached (BBS-596), x10 partners.
Invented calls (MD<n>xxx) only."""
import cli  # noqa: F401  (import order)
import os
import shutil
import tempfile
import time
import unittest
from unittest import mock

from bbs import bbs_netx as nx
from bbs import bbs_netx_send as ns
from bbs.bbs_cfg_compat import NEW_KEYS, new_key
from tests.test_bbs_netx_send_r82 import MIN, OWN, _route

DAILY = {'netx': True, 'netx_routes': True, 'netx_links': True, 'netx_interval': 'daily'}
WEEKLY = dict(DAILY, netx_interval='weekly')


def _local(y, m, d, hh=3, mm=30):
    return time.mktime((y, m, d, hh, mm, 0, 0, 0, -1))


class _Tz(unittest.TestCase):
    """ a fixed zone with summer time for the slot rules (the process zone back afterwards) """

    def setUp(self):
        self._tz = os.environ.get('TZ')
        os.environ['TZ'] = 'Europe/Berlin'
        time.tzset()
        self.addCleanup(self._back)

    def _back(self):
        if self._tz is None:
            os.environ.pop('TZ', None)
        else:
            os.environ['TZ'] = self._tz
        time.tzset()


class TestCfg(unittest.TestCase):
    def test_values_and_factory(self):
        spec = NEW_KEYS['netx_interval']
        self.assertEqual((spec['values'], spec['factory'], spec['old']), (('daily', 'weekly', 'monthly'), 'weekly',
                                                                          'weekly'))
        self.assertEqual(new_key({'netx_interval': 'daily'}, 'netx_interval'), 'daily')

    def test_unknown_and_missing_fall_back_to_weekly(self):
        for cfg in ({}, {'netx_interval': 'hourly'}, {'netx_interval': None}, {'netx_interval': 1}, None):
            with self.subTest(cfg=cfg):
                self.assertEqual(new_key(cfg, 'netx_interval'), 'weekly')

    def test_an_older_core_reads_daily_as_weekly(self):
        """ the rule of a core before R83 (values weekly / monthly): a new config with daily keeps it running """
        old = dict(NEW_KEYS['netx_interval'], values=('weekly', 'monthly'))
        with mock.patch.dict(NEW_KEYS, {'netx_interval': old}):
            self.assertEqual(new_key({'netx_interval': 'daily'}, 'netx_interval'), 'weekly')
            self.assertEqual(ns.last_slot(new_key({'netx_interval': 'daily'}, 'netx_interval'),
                                          _local(2027, 3, 3, 12), 0), _local(2027, 3, 1))       # Monday

    def test_model_and_dialog_default(self):
        from gui.bbs_gui.bbs_settings import netx_model as nm
        self.assertEqual(nm.NETX_INTERVALS, ('daily', 'weekly', 'monthly'))
        self.assertEqual(nm.NETX_INTERVAL_FACTORY, 'weekly')           # not the first of the list
        self.assertEqual(nm.form_from_entry({})['netx_interval'], 'weekly')
        self.assertEqual(nm.check_form(dict(nm.form_from_entry({}), netx_interval='daily')), [])


class TestSlots(_Tz):
    def test_every_day_with_the_offset(self):
        for day in range(1, 8):
            at = _local(2027, 1, day)
            with self.subTest(day=day):
                self.assertEqual(ns.last_slot('daily', at + 1000, 900), at + 900)
                self.assertEqual(ns.next_slot('daily', at + 1000, 900), _local(2027, 1, day + 1) + 900)

    def test_summer_time_both_ways(self):
        # 2027-03-28 02:00 -> 03:00 and 2027-10-31 03:00 -> 02:00 (Europe/Berlin): 03:30 local each day
        for y, m, d in ((2027, 3, 27), (2027, 3, 28), (2027, 3, 29), (2027, 10, 30), (2027, 10, 31), (2027, 11, 1)):
            nxt = ns.next_slot('daily', _local(y, m, d, 0, 0), 0)
            tm = time.localtime(nxt)
            with self.subTest(day=(y, m, d)):
                self.assertEqual((tm.tm_mday, tm.tm_hour, tm.tm_min), (d, 3, 30))

    def test_month_and_year_change(self):
        for (y, m, d), (y2, m2, d2) in (((2027, 1, 31), (2027, 2, 1)), ((2027, 2, 28), (2027, 3, 1)),
                                        ((2027, 12, 31), (2028, 1, 1))):
            with self.subTest(day=(y, m, d)):
                self.assertEqual(ns.next_slot('daily', _local(y, m, d, 4), 60), _local(y2, m2, d2) + 60)

    def test_weekly_and_monthly_unchanged(self):
        mon = _local(2027, 1, 4)
        self.assertEqual(ns.next_slot('weekly', mon - 60, 0), mon)
        self.assertEqual(ns.next_slot('weekly', mon + 60, 0), _local(2027, 1, 11))
        self.assertEqual(ns.next_slot('monthly', mon + 60, 0), _local(2027, 2, 1))


class _Send(_Tz):
    def setUp(self):
        super().setUp()
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.now = _local(2027, 1, 4) - 2 * 86400
        self.seq = nx.SeqStore(self.dir, clock=lambda: self.now, persist=False)
        self.state = ns.SendState(self.dir, persist=False)
        self.sender = ns.Sender(self.state, self.seq, OWN, clock=lambda: self.now)
        self.rows = {'routes': ([_route('MD3BBS'), _route('MD4BBS')], False), 'links': ([], False)}
        self.out = []

    def send(self, call, kind, seq, part, n, text):
        self.out.append((call, kind, seq, part, n, text))
        return True

    def step(self, at, partners=(('MD9BBS', DAILY),)):
        self.now = at
        for call, _p in partners:
            self.state.partner(call)['offset'] = 0
        return self.sender.step(list(partners), lambda k: self.rows[k], lambda c: None, self.send, change_on=True,
                                quiet_min=30, now=at)


class TestDailyRuns(_Send):
    def test_one_whole_run_a_day(self):
        self.step(self.now)
        for day in range(4, 11):
            at = _local(2027, 1, day)
            with self.subTest(day=day):
                self.assertEqual(self.step(at + 60), 2)                 # routes and links
                self.assertEqual(self.step(at + 3600), 0)               # once per slot
        self.assertTrue(all('delta' not in nx.parse(t)[1]['head'] for *_x, t in self.out))

    def _changed_after_the_run(self, pcfg):
        self.step(self.now, (('MD9BBS', pcfg),))
        base = ns.last_slot(new_key(pcfg, 'netx_interval'), _local(2027, 1, 4) + 60, 0)
        self.step(base + 60, (('MD9BBS', pcfg),))
        self.out.clear()
        self.rows['routes'] = ([_route('MD3BBS', hops=2), _route('MD4BBS')], False)
        self.step(base + 120, (('MD9BBS', pcfg),))
        return self.step(base + 120 + 31 * MIN, (('MD9BBS', pcfg),))

    def test_no_change_update_with_daily(self):
        self.assertEqual(self._changed_after_the_run(DAILY), 0)
        self.assertEqual(self.out, [])
        self.assertEqual(self.step(_local(2027, 1, 5) + 60), 2)            # the next daily run carries it
        routes = [nx.parse(t)[1] for _c, k, *_x, t in self.out if k == 'routes'][0]
        self.assertIn('MD3BBS,B,MD3BBS,2,0,5', [v for _k, v in routes['rows']])

    def test_counter_check_weekly_sends_the_change_update(self):
        self.assertEqual(self._changed_after_the_run(WEEKLY), 1)

    def test_send_now_stays_once_a_utc_day(self):
        self.step(self.now)
        at = _local(2027, 1, 4) + 6 * 3600
        self.now = at
        first = self.sender.send_now('MD9BBS', DAILY, lambda k: self.rows[k], lambda c: None, self.send, now=at)
        self.assertEqual(first, 2)
        self.assertEqual(self.sender.send_now('MD9BBS', DAILY, lambda k: self.rows[k], lambda c: None, self.send,
                                              now=at + 3600), 0)

    def test_ten_times_the_partners(self):
        partners = tuple((f'MD{n % 9 + 1}X{n:02d}', DAILY) for n in range(10))
        self.step(self.now, partners)
        for day in (4, 5, 6):
            at = _local(2027, 1, day)
            self.out.clear()
            with self.subTest(day=day):
                self.assertEqual(self.step(at + 60, partners), 20)
                self.assertEqual(sorted({o[0] for o in self.out}), sorted(c for c, _p in partners))


class TestReceiver(_Tz):
    def test_daily_plus_send_now_never_hits_the_rate(self):
        """ BBS-596: 1 interval run + 1 'send now' a UTC day against RUNS_A_DAY = 3 - never 'rate' over 10 days """
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        clock = [0.0]
        store = nx.SeqStore(d, clock=lambda: clock[0], persist=False)
        seq = 0
        for day in range(10):
            for hour in (3, 15):
                seq += 1
                clock[0] = _local(2027, 1, 4 + day, hour)
                gen = time.strftime('%Y-%m-%dT%H:%MZ', time.gmtime(clock[0]))
                block = {'head': dict(OWN, kind='routes', seq=nx.seq36(seq), gen=gen, part='1/1'), 'crc': f'{seq:04x}',
                         'rows': []}
                with self.subTest(day=day, hour=hour):
                    self.assertEqual(store.take(block, signed=False, now=clock[0])[0], 'ok')
        self.assertEqual(nx.RUNS_A_DAY, 3)                     # the limit this check is about


if __name__ == '__main__':
    unittest.main()
