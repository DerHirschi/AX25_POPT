""" MH list (ax25MHList): damaged files do not stop the start and are kept; sorting keeps every entry and sorts
numbers as numbers; the short MH keeps entries with equal times. All calls invented (MD<n>xxx). """
import glob
import pickle
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
from ax25.ax25_util import ax25MHList, ax25Statistics
from ax25.ax25_util.ax25MHList import MyHeard
from cfg.cfg_fnc import cleanup_obj_dict
from cfg.logger_config import logger

T0 = datetime(2026, 12, 1, 12, 0, 0)


def _ent(call, seen, port=0, **kw):
    ent = MyHeard()
    ent.own_call, ent.port_id, ent.last_seen, ent.first_seen = call, port, seen, seen
    for k, v in kw.items():
        setattr(ent, k, v)
    return ent


class _FakeUserDB:
    def get_entry(self, call, add_new=True):
        return SimpleNamespace(LOC='', Distance=-1)

    def set_typ(self, **kwargs):
        pass

    def get_AXIP(self, call):
        return '', 0


class _Case(unittest.TestCase):
    RAW = None          # bytes of the MH file before the start, None = no file

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.mh_file = self._tmp.name + '/mh.popt'
        if self.RAW is not None:
            with open(self.mh_file, 'wb') as f:
                f.write(self.RAW)
        for target, name, value in ((ax25MHList, 'CFG_mh_data_file', self.mh_file),
                                    (ax25MHList, 'USER_DB', _FakeUserDB())):
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)

    def start(self):
        mh = ax25Statistics.MH(SimpleNamespace(api=SimpleNamespace(set_dxAlarm=lambda: None)))
        mh._own_bases = (time.monotonic() + 3600, frozenset({'MD1OWN'}))
        return mh

    def copies(self):
        return glob.glob(self.mh_file + '.corrupt-*')


def _good_raw():
    data = {0: cleanup_obj_dict({'MD2AAA': _ent('MD2AAA', T0)})}
    return pickle.dumps(data, pickle.HIGHEST_PROTOCOL)


class TestDamagedFile(_Case):
    def _check_broken(self, raw):
        with open(self.mh_file, 'wb') as f:
            f.write(raw)
        with self.assertLogs(logger, level='ERROR') as logs:
            mh = self.start()
        self.assertEqual({}, mh._MH_db)
        self.assertEqual(1, len(self.copies()), logs.output)
        with open(self.copies()[0], 'rb') as f:
            self.assertEqual(raw, f.read())
        self.assertTrue(any('unreadable' in r.getMessage() for r in logs.records))

    def test_unicode_decode_error(self):
        self._check_broken(b'\x80\x04X\x02\x00\x00\x00\xff\xfe.')     # BINUNICODE with invalid UTF-8

    def test_garbage_type_error(self):
        self._check_broken(b'\x80\x04K\x01K\x02\x86\x94R.')             # REDUCE on an int

    def test_cut_off_file_is_broken_not_missing(self):
        raw = _good_raw()
        self._check_broken(raw[:len(raw) // 2])

    def test_not_a_dict(self):
        self._check_broken(pickle.dumps([1, 2, 3]))

    def test_port_without_dict_skipped(self):
        data = {0: cleanup_obj_dict({'MD2AAA': _ent('MD2AAA', T0)}), 1: 'x'}
        with open(self.mh_file, 'wb') as f:
            pickle.dump(data, f)
        with self.assertLogs(logger, level='WARNING') as logs:
            mh = self.start()
        self.assertEqual(['MD2AAA'], list(mh._MH_db[0]))
        self.assertNotIn(1, mh._MH_db)
        self.assertEqual([], self.copies())
        self.assertTrue(any('port 1' in r.getMessage() for r in logs.records))

    def test_empty_file_is_new_mh_without_copy(self):
        open(self.mh_file, 'wb').close()
        mh = self.start()
        self.assertEqual({}, mh._MH_db)
        self.assertEqual([], self.copies())

    def test_missing_file_no_copy(self):
        mh = self.start()
        self.assertEqual({}, mh._MH_db)
        self.assertEqual([], self.copies())

    def test_good_file_loads(self):
        with open(self.mh_file, 'wb') as f:
            f.write(_good_raw())
        mh = self.start()
        self.assertEqual(['MD2AAA'], list(mh._MH_db[0]))
        self.assertEqual([], self.copies())


class TestSort(_Case):
    def setUp(self):
        super().setUp()
        self.mh = self.start()
        db0 = self.mh._MH_db.setdefault(0, {})
        db1 = self.mh._MH_db.setdefault(1, {})
        rows = [('MD2AAA', 0, 9, 1, 2.5), ('MD2BBB', 0, 10, 1, 100.0), ('MD2CCC', 0, 100, 0, 20.0),
                ('MD2DDD', 1, 10, 0, -1), ('MD2EEE', 1, 10, 0, -1)]
        for i, (call, port, pac, rej, dist) in enumerate(rows):
            (db0 if port == 0 else db1)[call] = _ent(call, T0 + timedelta(minutes=i % 2), port, pac_n=pac,
                                                     rej_n=rej, distance=dist)
        db1['MD2AAA'] = _ent('MD2AAA', T0, 1, pac_n=1, distance=-1)     # same call on another port

    def calls(self, flag, reverse):
        return [(e.port_id, e.own_call) for e in self.mh.get_sort_mh_entry(flag, reverse).values()]

    def test_every_entry_kept(self):
        for flag in ('last', 'first', 'port', 'call', 'loc', 'dist', 'pack', 'rej', 'proto', 'route', 'axip',
                     'axipfail'):
            for rev in (False, True):
                self.assertEqual(6, len(self.calls(flag, rev)), flag)

    def test_numbers_sort_as_numbers(self):
        asc = [c for _p, c in self.calls('pack', True)]
        self.assertEqual(['MD2AAA', 'MD2AAA', 'MD2BBB', 'MD2DDD', 'MD2EEE', 'MD2CCC'], asc)
        dist_desc = [c for _p, c in self.calls('dist', False)]
        self.assertEqual(['MD2BBB', 'MD2CCC', 'MD2AAA'], dist_desc[:3])

    def test_last_newest_first(self):
        out = self.calls('last', False)
        self.assertEqual({'MD2BBB', 'MD2DDD'}, {c for _p, c in out[:2]})

    def test_bad_values_do_not_break(self):
        self.mh._MH_db[0]['MD2AAA'].distance = None
        self.mh._MH_db[0]['MD2BBB'].last_seen = None
        self.assertEqual(6, len(self.calls('dist', True)))
        self.assertEqual((0, 'MD2BBB'), self.calls('last', True)[0])


class TestShortMH(_Case):
    def test_equal_times_all_kept(self):
        data = {0: cleanup_obj_dict({f'MD2X{i:02d}': _ent(f'MD2X{i:02d}', T0) for i in range(5)})}
        with open(self.mh_file, 'wb') as f:
            pickle.dump(data, f)
        mh = self.start()
        self.assertEqual(5, len(mh.output_sort_entr(40)))

    def test_newest_kept_and_order(self):
        n = ax25MHList.SHORT_MH_LEN + 5
        data = {0: cleanup_obj_dict({f'MD2X{i:02d}': _ent(f'MD2X{i:02d}', T0 + timedelta(minutes=i))
                                     for i in range(n)})}
        with open(self.mh_file, 'wb') as f:
            pickle.dump(data, f)
        mh = self.start()
        out = [e.own_call for e in mh.output_sort_entr(100)]
        self.assertEqual(ax25MHList.SHORT_MH_LEN, len(out))
        self.assertEqual(f'MD2X{n - 1:02d}', out[0])
        self.assertNotIn('MD2X00', out)


class TestTimedeltaFuture(unittest.TestCase):
    """ get_timedelta_CLIstr (MH/CLI 'heard ... ago'): a time in the future (DST end, clock set back) """

    def test_future_is_zero_not_minus_one_day(self):
        from fnc.str_fnc import get_timedelta_CLIstr
        future = datetime.now() + timedelta(minutes=59)
        self.assertEqual('0s', get_timedelta_CLIstr(future, r_just=False))
        self.assertEqual('      0s', get_timedelta_CLIstr(future))

    def test_past_unchanged(self):
        from fnc.str_fnc import get_timedelta_CLIstr
        self.assertEqual('2d,3h', get_timedelta_CLIstr(datetime.now() - timedelta(days=2, hours=3, minutes=1),
                                                       r_just=False))


if __name__ == '__main__':
    unittest.main()
