""" PRIO 162 S2 (KOORDINATION>CORE-183, skizze DEV-Direwolf P162 1 + 4): the Dire Wolf receive quality kept with the
MH entry - MyHeard.rxq, MHList.put_rxq (lock, never raises, only Dire Wolf ports, no new entry, limit), load of old
and new files and the downgrade, parm_rxq_days, the MH query fields and mh.rxq. Calls MD<n>xxx. """
import copy
import pickle
import threading
import time
import unittest
from datetime import date
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  import order of PoPT
import ax25.ax25_util.mh_ui_port as mp
from ax25.ax25_util.ax25MHList import MHList, MyHeard
from cfg.cfg_fnc import cleanup_obj_dict
from cfg.obj_attr import set_obj_att_fm_dict

TODAY = date.today().toordinal()
NOW = time.time()
DW_PORTS = {1: {'parm_ext_instance': 'dw1', 'parm_PortTyp': 'KISSTCP'}, 2: {'parm_PortTyp': 'AXIP'}}


def part(sid='run1', n=10, med=50, tag=TODAY, ts=None, last=52, dec=80):
    return {'ts': NOW if ts is None else ts, 'last': last, 'fec': 1, 'dec': dec, 'sid': sid,
            'days': [[tag, med, med - 5, med + 5, n, 2, 0]]}


def mh_with(*calls_ports):
    mh = MHList.__new__(MHList)
    mh._lock = threading.Lock()
    mh._MH_db = {}
    for call, port in calls_ports:
        e = MyHeard()
        e.own_call, e.port_id = call, port
        mh._MH_db.setdefault(port, {})[call] = e
    return mh


class CfgMixin:
    mh_cfg = {}

    def setUp(self):
        p1 = mock.patch('ax25.ax25_util.ax25MHList.POPT_CFG.get_port_CFG_fm_id',
                        side_effect=lambda pid: dict(DW_PORTS.get(pid, {})))
        p2 = mock.patch('ax25.ax25_util.ax25MHList.POPT_CFG.get_CFG_MH', side_effect=lambda: dict(self.mh_cfg))
        for p in (p1, p2):
            p.start()
            self.addCleanup(p.stop)


class TestPutRxq(CfgMixin, unittest.TestCase):
    def test_stored_on_a_dire_wolf_port(self):
        mh = mh_with(('MD1ABC', 1))
        self.assertTrue(mh.put_rxq(1, 'MD1ABC', part()))
        rxq = mh._MH_db[1]['MD1ABC'].rxq
        self.assertEqual((rxq['last'], rxq['fec'], rxq['dec']), (52, 1, 80))
        self.assertEqual(rxq['days'], [[TODAY, 50, 45, 55, 10, 2, 0]])

    def test_not_on_other_ports(self):
        mh = mh_with(('MD1ABC', 2))
        self.assertFalse(mh.put_rxq(2, 'MD1ABC', part()))
        self.assertIsNone(mh._MH_db[2]['MD1ABC'].rxq)

    def test_no_new_entry(self):
        mh = mh_with(('MD1ABC', 1))
        self.assertFalse(mh.put_rxq(1, 'MD2ABC', part()))
        self.assertNotIn('MD2ABC', mh._MH_db[1])
        self.assertFalse(mh.put_rxq(3, 'MD1ABC', part()))
        self.assertNotIn(3, mh._MH_db)

    def test_same_run_replaces_the_day(self):
        mh = mh_with(('MD1ABC', 1))
        mh.put_rxq(1, 'MD1ABC', part(n=10, med=50))
        mh.put_rxq(1, 'MD1ABC', part(n=30, med=60))
        self.assertEqual(mh._MH_db[1]['MD1ABC'].rxq['days'][0][1:5], [60, 55, 65, 30])

    def test_new_run_same_day_merged_by_frames(self):
        """ PoPT restarted on the same day: the stored day and the new run's day, weighted by n """
        mh = mh_with(('MD1ABC', 1))
        mh.put_rxq(1, 'MD1ABC', part(sid='run1', n=10, med=40))
        mh.put_rxq(1, 'MD1ABC', part(sid='run2', n=30, med=60))
        day = mh._MH_db[1]['MD1ABC'].rxq['days'][0]
        self.assertEqual((day[1], day[4], day[5]), (55, 40, 4))
        mh.put_rxq(1, 'MD1ABC', part(sid='run2', n=40, med=60))     # the second run goes on: base stays
        self.assertEqual(mh._MH_db[1]['MD1ABC'].rxq['days'][0][4], 50)

    def test_broken_part_keeps_the_value(self):
        mh = mh_with(('MD1ABC', 1))
        mh.put_rxq(1, 'MD1ABC', part())
        before = copy.deepcopy(mh._MH_db[1]['MD1ABC'].rxq)
        for bad in (None, 'x', {'days': 'no'}, {'days': [[1, 2]]}, {**part(), 'sid': ''}):
            mh.put_rxq(1, 'MD1ABC', bad)
            self.assertEqual(mh._MH_db[1]['MD1ABC'].rxq, before)

    def test_never_raises(self):
        mh = mh_with(('MD1ABC', 1))
        for args in ((None, 'MD1ABC', part()), (1, None, part()), ('1', 'MD1ABC', part()), (True, 'MD1ABC', part())):
            self.assertFalse(mh.put_rxq(*args))
        with mock.patch('core.ext_process.rx_quality.apply_rxq', side_effect=RuntimeError('x')), \
                self.assertLogs('PoPT', level='ERROR'):
            self.assertFalse(mh.put_rxq(1, 'MD1ABC', part()))
        self.assertFalse(mh._lock.locked())

    def test_limit_drops_the_oldest(self):
        mh = mh_with(*[(f'MD{i}ABC', 1) for i in range(1, 6)])
        with mock.patch('core.ext_process.rx_quality.RXQ_MAX_CALLS', 3), self.assertLogs('PoPT', level='INFO'):
            for i in range(1, 6):
                mh.put_rxq(1, f'MD{i}ABC', part(ts=NOW - 100 + i))
        kept = sorted(c for c, e in mh._MH_db[1].items() if e.rxq)
        self.assertEqual(kept, ['MD3ABC', 'MD4ABC', 'MD5ABC'])

    def test_removed_entry_takes_it_along(self):
        mh = mh_with(('MD1ABC', 1))
        mh.put_rxq(1, 'MD1ABC', part())
        mh._MH_db[1].pop('MD1ABC')
        self.assertIsNone(mh.get_rxq('MD1ABC', 1))


class TestDays(CfgMixin, unittest.TestCase):
    mh_cfg = {'parm_rxq_days': 7}

    def test_days_setting(self):
        mh = mh_with(('MD1ABC', 1))
        mh.put_rxq(1, 'MD1ABC', {**part(), 'days': [[TODAY - 10, 40, 35, 45, 5, 0, 0], [TODAY - 6, 41, 36, 46, 5, 0, 0],
                                                    [TODAY, 50, 45, 55, 10, 2, 0]]})
        self.assertEqual([d[0] for d in mh._MH_db[1]['MD1ABC'].rxq['days']], [TODAY - 6, TODAY])

    def test_bad_setting_factory_value(self):
        self.mh_cfg = {'parm_rxq_days': 3}          # below 7: 90
        mh = mh_with(('MD1ABC', 1))
        mh.put_rxq(1, 'MD1ABC', {**part(), 'days': [[TODAY - 60, 40, 35, 45, 5, 0, 0]]})
        self.assertEqual(len(mh._MH_db[1]['MD1ABC'].rxq['days']), 1)


class TestLoad(CfgMixin, unittest.TestCase):
    def saved(self, mh):
        """ the MH file as save_mh_data writes it (dicts of the entries), pickled and read again """
        tmp = copy.deepcopy(mh._MH_db)
        return pickle.loads(pickle.dumps({k: cleanup_obj_dict(v) for k, v in tmp.items()}))

    def load(self, data):
        mh = MHList.__new__(MHList)
        mh._MH_db = {}
        mh._load_MH_new(data)
        mh._load_MH_update_ent()
        return mh

    def test_new_file_round_trip(self):
        mh = mh_with(('MD1ABC', 1), ('MD2ABC', 2))
        mh.put_rxq(1, 'MD1ABC', part())
        back = self.load(self.saved(mh))
        self.assertEqual(back._MH_db[1]['MD1ABC'].rxq, mh._MH_db[1]['MD1ABC'].rxq)
        self.assertIsNone(back._MH_db[2]['MD2ABC'].rxq)

    def test_old_file_without_rxq(self):
        data = self.saved(mh_with(('MD1ABC', 1)))
        del data[1]['MD1ABC']['rxq']
        self.assertIsNone(self.load(data)._MH_db[1]['MD1ABC'].rxq)

    def test_damaged_value_starts_anew(self):
        data = self.saved(mh_with(('MD1ABC', 1)))
        data[1]['MD1ABC']['rxq'] = 'garbage'
        mh = self.load(data)
        self.assertIsNone(mh._MH_db[1]['MD1ABC'].rxq)
        mh._lock = threading.Lock()
        self.assertTrue(mh.put_rxq(1, 'MD1ABC', part()))

    def test_downgrade_drops_it(self):
        """ an older PoPT (MyHeard without rxq) loads the new file: the value is dropped, no error """
        class OldHeard:
            own_call = ''
            port_id = 0
        mh = mh_with(('MD1ABC', 1))
        mh.put_rxq(1, 'MD1ABC', part())
        old = set_obj_att_fm_dict(new_obj=OldHeard(), input_obj=self.saved(mh)[1]['MD1ABC'])
        self.assertEqual(old.own_call, 'MD1ABC')
        self.assertFalse(hasattr(old, 'rxq'))


class TestQuery(CfgMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.mh = mh_with(('MD1ABC', 1), ('MD2ABC', 2))
        self.mh.put_rxq(1, 'MD1ABC', part())
        self.core = SimpleNamespace(get_mh=lambda: self.mh, get_userDB=lambda: None, get_aprs_ais=lambda: None)
        p = mock.patch('core.ext_process.core_setup.get_rx_quality', return_value=None)
        p.start()
        self.addCleanup(p.stop)

    def test_row_fields_stored(self):
        self.mh.is_dx_alarm_f_call = lambda call: False
        row = mp.row(self.core, self.mh, self.mh._MH_db[1]['MD1ABC'])
        self.assertEqual((row['rxq_cell'], row['rxq_sort'], row['rxq_old']), ('▆ 52 FX', [3, 52], False))
        empty = mp.row(self.core, self.mh, self.mh._MH_db[2]['MD2ABC'])
        self.assertEqual((empty['rxq_cell'], empty['rxq_sort'], empty['rxq_old']), ('', None, False))

    def test_row_live_cell_first(self):
        self.mh.is_dx_alarm_f_call = lambda call: False
        live = {('MD1ABC', 1): {'last_level': 30, 'last_fec': 0, 'dec': 10}}
        row = mp.row(self.core, self.mh, self.mh._MH_db[1]['MD1ABC'], live=live)
        self.assertEqual(row['rxq_cell'], '▂ 30')

    def test_old_value_grey(self):
        self.mh._MH_db[1]['MD1ABC'].rxq['ts'] = NOW - 2 * 86400
        self.assertTrue(mp._rxq_fields(self.mh._MH_db[1]['MD1ABC'], {})['rxq_old'])

    def test_column(self):
        with mock.patch('cfg.popt_config.POPT_CFG.get_port_CFGs', return_value=DW_PORTS):
            ents = list(self.mh._MH_db[2].values())
            self.assertTrue(mp.rxq_column(ents, {}, mp.ANY_PORT))     # a Dire Wolf port exists
            self.assertFalse(mp.rxq_column(ents, {}, 2))              # filtered to a port that is none
            self.assertTrue(mp.rxq_column(ents, {}, 1))
        with mock.patch('cfg.popt_config.POPT_CFG.get_port_CFGs', return_value={2: DW_PORTS[2]}):
            self.assertFalse(mp.rxq_column(ents, {}, mp.ANY_PORT))
            self.assertTrue(mp.rxq_column(list(self.mh._MH_db[1].values()), {}, mp.ANY_PORT))   # a value

    def test_mh_rxq_query(self):
        got = mp._rxq(self.core, 'md1abc', 1)
        self.assertEqual(set(got), {'ts', 'last', 'fec', 'dec', 'days'})       # no sid / base
        self.assertEqual(got['days'], [[TODAY, 50, 45, 55, 10, 2, 0]])
        self.assertIsNone(mp._rxq(self.core, 'MD2ABC', 2))
        for call, port in (('', 1), ('MD1ABCDEFGHIJ', 1), ('MD1ABC', -1)):
            with self.assertRaises(ValueError):
                mp._rxq(self.core, call, port)

    def test_live_service_unreadable(self):
        broken = SimpleNamespace(aggregate=SimpleNamespace(cells=mock.Mock(side_effect=OSError)))
        with mock.patch('core.ext_process.core_setup.get_rx_quality', return_value=broken), \
                self.assertLogs('PoPT', level='WARNING'):
            self.assertEqual(mp._rx_live(self.core), {})


if __name__ == '__main__':
    unittest.main()
