import cli  # noqa: F401  (import order: avoids circular imports)
"""Autosave V2 S2 (DEV-APRS): APRS runtime data in data/aprs_runtime.popt, retention.

Main_CFG tests run in an empty temporary working directory (cfg_tmpdir); the APRS core tests use
the in-memory store of the fakes (never written).
"""
import gc
import os
import pickle
import threading
import unittest
from collections import OrderedDict, deque
from datetime import datetime, timedelta

from aprs_fakes import CfgStore, FakeHandler, aprs_cfg_patch, ax25_conf, make_aprs_main
from cfg import runtime_store
from cfg.constant import CFG_data_path, CFG_MAIN_data_file
from cfg.default_config import getNew_APRS_ais_cfg, getNew_aprs_runtime
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin

WAIT = 30
POS = '!5130.00N/00730.00E-test'


def _mark_saved(rt):
    """ as if the writer had just saved the runtime file (cfg/runtime_store change counters) """
    with rt.locked():
        rt._saved_gen = rt._produced_gen = rt._change_gen
RUNTIME_KEYS = ('aprs_node_tab', 'aprs_IGate_tab', 'be_tracer_traced_packets', 'be_tracer_alarm_hist',
                'aprs_msg_pool', 'aprs_msg_ack_c')


def read_pickle(path):
    with open(path, 'rb') as file:
        return pickle.load(file)


class TestSpec(unittest.TestCase):

    def test_registered(self):
        spec = runtime_store.RUNTIME_FILES['aprs']
        self.assertEqual(spec.filename, 'aprs_runtime.popt')
        self.assertEqual(tuple(path[-1] for path in spec.keys), RUNTIME_KEYS)
        # moved keys plus the retention state, which only exists in the runtime file
        # (and the telemetry definitions, PRIO 37, and the tracer model, tracer T1)
        self.assertEqual(set(spec.factory()),
                         set(RUNTIME_KEYS) | {'aprs_retention', 'aprs_telem_defs', 'be_tracer_model',
                                             'aprs_bln_tx_state'})     # N128 user bulletin lines

    def test_settings_only_in_aprs_ais(self):
        ais = getNew_APRS_ais_cfg()
        for key in RUNTIME_KEYS:
            self.assertNotIn(key, ais)
        self.assertEqual(ais['aprs_node_keep_days'], 30)


class TestMigration(TmpDataDirMixin, unittest.TestCase):
    """ Old popt_cfg.popt with APRS runtime data -> data/aprs_runtime.popt (S1 move_keys) """

    def _old_main_file(self):
        now = datetime.now()
        ais = getNew_APRS_ais_cfg()
        ais.update(be_tracer_traced_packets={'k': deque([1], maxlen=100)}, be_tracer_alarm_hist={'1': {}},
                   aprs_msg_pool={'message': [{'from': 'MD1AAA'}], 'bulletin': []}, aprs_msg_ack_c=42,
                   ais_call='MD9DIG')
        data = {
            'aprs_node_tab': {'MD1AAA': {'node_id': 'MD1AAA', 'rx_time': now},
                              'MD2OLD': {'node_id': 'MD2OLD', 'rx_time': now - timedelta(days=40)}},
            'aprs_IGate_tab': {'MD3IGT': {'last': {'rx_time': now}, 'history': []}},
            'aprs_ais': ais,
        }
        with open(os.path.join('data', CFG_MAIN_data_file), 'wb') as file:
            pickle.dump(data, file, 2)

    def test_old_keys_move_to_runtime_file(self):
        self._old_main_file()
        cfg = Main_CFG()
        self.addCleanup(cfg.close_saves, WAIT)
        self.assertTrue(os.path.exists(CFG_data_path + 'aprs_runtime.popt'))     # written first
        moved = read_pickle(CFG_data_path + 'aprs_runtime.popt')
        self.assertEqual(set(moved['aprs_node_tab']), {'MD1AAA', 'MD2OLD'})       # nothing lost on move
        self.assertEqual(moved['aprs_msg_ack_c'], 42)
        self.assertEqual(moved['aprs_msg_pool']['message'], [{'from': 'MD1AAA'}])
        self.assertNotIn('aprs_node_tab', cfg._config)
        self.assertNotIn('aprs_IGate_tab', cfg._config)
        ais = cfg.get_CFG_aprs_ais()
        for key in RUNTIME_KEYS:
            self.assertNotIn(key, ais)
        self.assertEqual(ais['ais_call'], 'MD9DIG')                               # settings stay
        cfg.save_MAIN_CFG_to_file()
        main = read_pickle(CFG_data_path + CFG_MAIN_data_file)
        self.assertNotIn('aprs_node_tab', main)
        self.assertNotIn('aprs_msg_pool', main['aprs_ais'])

    def test_second_start_keeps_runtime_file(self):
        self._old_main_file()
        cfg = Main_CFG()
        cfg.save_MAIN_CFG_to_file()
        cfg.close_saves(WAIT)
        again = Main_CFG()
        self.addCleanup(again.close_saves, WAIT)
        with again.runtime_file('aprs').locked() as data:
            self.assertEqual(set(data['aprs_node_tab']), {'MD1AAA', 'MD2OLD'})

    def test_fresh_start_default(self):
        cfg = Main_CFG()
        self.addCleanup(cfg.close_saves, WAIT)
        with cfg.runtime_file('aprs').locked() as data:
            self.assertEqual(data, getNew_aprs_runtime())


class _CoreBase(unittest.TestCase):

    def setUp(self):
        self.store = CfgStore()
        self._p = aprs_cfg_patch(self.store)
        self._p.__enter__()
        self.addCleanup(self._p.__exit__, None, None, None)

    def main(self):
        self.handler = FakeHandler(stat_calls={0: ['MD9OWN']})
        main, _ = make_aprs_main(self.handler)
        return main


class TestCoreUsesStore(_CoreBase):

    def test_rx_updates_store_and_marks_changed(self):
        main = self.main()
        rt = self.store.runtime
        _mark_saved(rt)
        main.aprs_ax25frame_rx(0, ax25_conf('MD1AAA', 'APDR16', ['WIDE1-1'], POS))
        self.assertTrue(rt.changed)
        with rt.locked() as data:
            self.assertIn('MD1AAA', data['aprs_node_tab'])
            self.assertIsInstance(data['aprs_node_tab'], OrderedDict)

    def test_getters_are_copies(self):
        main = self.main()
        main.aprs_ax25frame_rx(0, ax25_conf('MD1AAA', 'APDR16', ['WIDE1-1'], POS))
        snap = main.get_node_tab()
        snap.clear()
        self.assertEqual(main.get_node('MD1AAA')['node_id'], 'MD1AAA')
        node = main.get_node('MD1AAA')
        node['node_id'] = 'X'
        self.assertEqual(main.get_node('MD1AAA')['node_id'], 'MD1AAA')
        self.assertEqual(main.get_node('MD0NIX'), {})

    def test_pickle_while_rx(self):
        """ the writer pickles under the store lock while the RX thread adds stations """
        main = self.main()
        rt = self.store.runtime
        errors = []

        def rx():
            for n in range(300):
                main.aprs_ax25frame_rx(0, ax25_conf(f'MD{n % 10}A{n:03d}'[:6], 'APDR16', ['WIDE1-1'], POS))

        def writer():
            try:
                for _ in range(50):
                    rt.mark_changed()
                    rt._produce()
            except Exception as ex:     # pragma: no cover - the failure case
                errors.append(ex)
        threads = [threading.Thread(target=rx), threading.Thread(target=writer)]
        # Tk objects left by earlier GUI tests must die here, in the main thread: collected in a worker
        # thread they abort the whole run (Tcl_AsyncDelete, rc 134 on vps in R41)
        gc.collect()
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])

    def test_tracer_and_messages_synced(self):
        self.store.ais['aprs_msg_ack_c'] = 7
        main = self.main()
        rt = self.store.runtime
        self.assertEqual(main.aprs_sms._ack_counter, 7)
        _mark_saved(rt)
        main._runtime_tasks(now=0)                      # timers not due: nothing
        self.assertFalse(rt.changed)
        main._runtime_tasks(now=10 ** 12)               # unchanged data: not marked
        self.assertFalse(rt.changed)
        main.aprs_sms.aprs_msg_pool['bulletin'].append({'from': 'MD1AAA', 'message_text': 'x'})
        main._aprs_tracer.be_tracer_alarm_hist['k'] = {'call': 'MD2BBB'}
        main._runtime_sync_timer = 0
        main._runtime_tasks(now=10 ** 12 + 1)
        self.assertTrue(rt.changed)
        with rt.locked() as data:
            self.assertEqual(data['aprs_msg_pool']['bulletin'], [{'from': 'MD1AAA', 'message_text': 'x'}])
            self.assertEqual(data['be_tracer_alarm_hist'], {'k': {'call': 'MD2BBB'}})
            # copies, not the live objects
            self.assertIsNot(data['aprs_msg_pool']['bulletin'], main.aprs_sms.aprs_msg_pool['bulletin'])

    def test_close_saves_runtime(self):
        main = self.main()
        main.aprs_sms._ack_counter = 99
        main.save_conf_to_file()
        with self.store.runtime.locked() as data:
            self.assertEqual(data['aprs_msg_ack_c'], 99)


class TestTracerThreads(_CoreBase):
    """ Review S5: RX threads add traced packets while the tasker syncs and the GUI reads """

    def _rx_traces(self, tracer, n, key_mod=5):
        tracer._tracer_get_rtt_fm_pack = lambda pack: 1.0
        for i in range(n):
            tracer._tracer_add_traced_packet({'from': 'MD9OWN', 'via': f'MD{i % key_mod}DIG',
                                              'path': [f'MD{i % key_mod}DIG*'], 'port_id': '0', 'comment': 'x',
                                              'rx_time': datetime.now()})

    def test_sync_and_read_while_rx(self):
        main = self.main()
        tracer = main._aprs_tracer
        tracer._ais_cfg['be_tracer_alarm_active'] = True
        tracer._ais_cfg['be_tracer_alarm_range'] = 0         # every packet also goes to the alarm history
        self._rx_traces(tracer, 300)                         # full deques: iteration takes long
        errors = []
        stop = threading.Event()

        def rx():
            try:
                while not stop.is_set():
                    self._rx_traces(tracer, 50)
            except Exception as ex:     # pragma: no cover - the failure case
                errors.append(ex)

        def sync():
            try:
                for _ in range(200):
                    tracer.save_runtime()
                    traces = main.tracer_traces_get()
                    for deq in traces.values():
                        list(deq)
                    dict(main.get_be_tracer_alarm_hist())
            except Exception as ex:     # pragma: no cover - the failure case
                errors.append(ex)
        t_rx = threading.Thread(target=rx)
        t_rx.start()
        try:
            sync()
        finally:
            stop.set()
            t_rx.join()
        self.assertEqual(errors, [])

    def test_getters_are_copies(self):
        main = self.main()
        self._rx_traces(main._aprs_tracer, 3, key_mod=1)
        key = str(['MD0DIG*'])                               # traces are keyed by path
        traces = main.tracer_traces_get()
        traces[key].append('x')
        traces['NEW'] = deque()
        self.assertEqual(len(main.tracer_traces_get()[key]), 3)
        self.assertNotIn('NEW', main.tracer_traces_get())
        self.assertEqual(main.tracer_traces_get()[key].maxlen, 100)

    def test_close_continues_after_error(self):
        """ one failing part does not stop the others or the caller (popt_core._close_aprs_ais) """
        main = self.main()
        main.aprs_sms._ack_counter = 77

        def broken():
            raise RuntimeError('deque mutated during iteration')
        main._aprs_tracer.save_param = broken
        with self.assertLogs('PoPT', level='ERROR'):
            main.save_conf_to_file()
        with self.store.runtime.locked() as data:
            self.assertEqual(data['aprs_msg_ack_c'], 77)


class TestRetention(_CoreBase):

    def _fill(self, now):
        self.store.node_tab = {
            'MD0NOW': {'node_id': 'MD0NOW', 'rx_time': now},
            'MD1NEW': {'node_id': 'MD1NEW', 'rx_time': now - timedelta(days=29)},
            'MD2OLD': {'node_id': 'MD2OLD', 'rx_time': now - timedelta(days=31)},
            'MD3NOT': {'node_id': 'MD3NOT'},                                    # no time: kept
        }
        self.store.igate_tab = {
            'MD4IGN': {'last': {'rx_time': now - timedelta(days=1)}, 'history': []},
            'MD5IGO': {'last': {'rx_time': now - timedelta(days=60)}, 'history': []},
        }

    def test_purge_at_load(self):
        self._fill(datetime.now())
        main = self.main()
        self.assertEqual(set(main.get_node_tab()), {'MD0NOW', 'MD1NEW', 'MD3NOT'})
        self.assertEqual(set(main.get_igates_tab()), {'MD4IGN'})

    def test_keep_days_zero_keeps_all(self):
        self._fill(datetime.now())
        self.store.ais['aprs_node_keep_days'] = 0
        main = self.main()
        self.assertEqual(set(main.get_node_tab()), {'MD0NOW', 'MD1NEW', 'MD2OLD', 'MD3NOT'})

    def test_hourly_purge(self):
        main = self.main()
        rt = self.store.runtime
        with rt.locked() as data:
            data['aprs_node_tab']['MD0NOW'] = {'node_id': 'MD0NOW', 'rx_time': datetime.now()}
            data['aprs_node_tab']['MD6OLD'] = {'node_id': 'MD6OLD',
                                              'rx_time': datetime.now() - timedelta(days=45)}
        main._runtime_tasks(now=0)
        self.assertIn('MD6OLD', main.get_node_tab())
        main._runtime_purge_timer = 0
        main._runtime_tasks(now=1)
        self.assertNotIn('MD6OLD', main.get_node_tab())

    def test_purge_before_save_on_close(self):
        main = self.main()
        with self.store.runtime.locked() as data:
            data['aprs_node_tab']['MD0NOW'] = {'node_id': 'MD0NOW', 'rx_time': datetime.now()}
            data['aprs_node_tab']['MD7OLD'] = {'node_id': 'MD7OLD',
                                              'rx_time': datetime.now() - timedelta(days=31)}
        main.save_conf_to_file()
        self.assertNotIn('MD7OLD', main.get_node_tab())

    def test_long_pause_keeps_last_heard(self):
        """ Review S1: PoPT off for 5 weeks: the stations of the last 30 days before the pause stay """
        pause = datetime.now() - timedelta(days=35)
        self.store.node_tab = {
            'MD1LST': {'node_id': 'MD1LST', 'rx_time': pause},
            'MD2MID': {'node_id': 'MD2MID', 'rx_time': pause - timedelta(days=20)},
            'MD3OLD': {'node_id': 'MD3OLD', 'rx_time': pause - timedelta(days=31)},
        }
        self.store.igate_tab = {'MD4IGL': {'last': {'rx_time': pause}, 'history': []}}
        main = self.main()
        self.assertEqual(set(main.get_node_tab()), {'MD1LST', 'MD2MID'})
        self.assertEqual(set(main.get_igates_tab()), {'MD4IGL'})

    def test_long_pause_not_undone_by_new_packets(self):
        """ Review R17 A1: after the pause new packets come in; the hourly retention still
        credits the pause to the old entries; they go only after enough running time """
        from ax25aprs import aprs_runtime
        pause = datetime.now() - timedelta(days=35)
        self.store.node_tab = {
            'MD1LST': {'node_id': 'MD1LST', 'rx_time': pause},
            'MD2MID': {'node_id': 'MD2MID', 'rx_time': pause - timedelta(days=20)},
        }
        main = self.main()
        main.aprs_ax25frame_rx(0, ax25_conf('MD5NEW', 'APDR16', ['WIDE1-1'], POS))
        aprs_runtime.purge_runtime(now=datetime.now() + timedelta(hours=1))
        self.assertEqual(set(main.get_node_tab()), {'MD1LST', 'MD2MID', 'MD5NEW'})
        aprs_runtime.purge_runtime(now=datetime.now() + timedelta(days=11))   # 20 + 11 days running
        self.assertEqual(set(main.get_node_tab()), {'MD1LST', 'MD5NEW'})
        aprs_runtime.purge_runtime(now=datetime.now() + timedelta(days=31))
        self.assertEqual(set(main.get_node_tab()), set())

    def test_pause_credit_survives_restarts(self):
        """ Review R17b A1b: the credit is in the runtime file; two later restarts with new
        packets in between do not drop the stations from before the pause """
        from ax25aprs import aprs_runtime
        t0 = datetime.now()
        pause = t0 - timedelta(days=35)
        self.store.node_tab = {'MD1LST': {'node_id': 'MD1LST', 'rx_time': pause},
                               'MD2MID': {'node_id': 'MD2MID', 'rx_time': pause - timedelta(days=20)}}
        main = self.main()                                              # start 1: 35 days off
        main.aprs_ax25frame_rx(0, ax25_conf('MD5NEW', 'APDR16', ['WIDE1-1'], POS))
        main.save_conf_to_file()                                        # close 1
        rt = self.store.runtime
        on_disk = pickle.loads(rt._produce())
        self.assertEqual(len(on_disk['aprs_retention']['pauses']), 1)
        for n in (2, 3):                                                # restarts 2 and 3
            main = self.main()
            main.aprs_ax25frame_rx(0, ax25_conf(f'MD{n}NXT', 'APDR16', ['WIDE1-1'], POS))
            aprs_runtime.purge_runtime(now=datetime.now() + timedelta(hours=1))
            self.assertTrue({'MD1LST', 'MD2MID'} <= set(main.get_node_tab()))
            main.save_conf_to_file()
        aprs_runtime.purge_runtime(now=datetime.now() + timedelta(days=11))
        self.assertNotIn('MD2MID', main.get_node_tab())
        self.assertIn('MD1LST', main.get_node_tab())

    def test_later_pause_adds_up(self):
        """ two pauses: an entry heard before both gets both credited """
        from ax25aprs.aprs_runtime import purge_old_entries
        now = datetime(2026, 6, 1)
        pauses = [(now - timedelta(days=50), timedelta(days=20).total_seconds()),
                  (now - timedelta(days=10), timedelta(days=15).total_seconds())]
        tab = {'MD1A': {'rx_time': now - timedelta(days=60)},     # 60 - 35 credit = 25 running days
               'MD2B': {'rx_time': now - timedelta(days=40)},     # 40 - 15 = 25
               'MD3C': {'rx_time': now - timedelta(days=75)}}     # 75 - 35 = 40: too old
        self.assertEqual(purge_old_entries(tab, 30, now, pauses), 1)
        self.assertEqual(set(tab), {'MD1A', 'MD2B'})

    def test_no_pause_counts_from_now(self):
        from ax25aprs.aprs_runtime import start_retention
        self.store.node_tab = {'MD1NOW': {'node_id': 'MD1NOW', 'rx_time': datetime.now()}}
        main = self.main()
        self.assertLess(start_retention(), timedelta(seconds=5))
        self.assertIn('MD1NOW', main.get_node_tab())

    def test_reference_never_in_future(self):
        """ A wrong future rx_time (clock jump) does not drop the stations of the last 30 days """
        from ax25aprs.aprs_runtime import purge_old_entries
        now = datetime(2026, 1, 31, 12, 0)
        tab = {'MD1FUT': {'rx_time': now + timedelta(days=100)},
               'MD2OK': {'rx_time': now - timedelta(days=10)},
               'MD3OLD': {'rx_time': now - timedelta(days=31)}}
        self.assertEqual(purge_old_entries(tab, 30, now), 1)
        self.assertEqual(set(tab), {'MD1FUT', 'MD2OK'})

    def test_reset_node_tabs_in_place(self):
        """ Review S3: PRP admin reset empties the tables the running node tab uses """
        from ax25aprs.aprs_runtime import reset_node_tabs
        main = self.main()
        main.aprs_ax25frame_rx(0, ax25_conf('MD1AAA', 'APDR16', ['WIDE1-1'], POS))
        self.assertIn('MD1AAA', main.get_node_tab())
        _mark_saved(self.store.runtime)
        self.assertGreaterEqual(reset_node_tabs(), 1)
        self.assertTrue(self.store.runtime.changed)
        self.assertEqual(main.get_node_tab(), {})
        self.assertEqual(main.get_igates_tab(), {})
        main.aprs_ax25frame_rx(0, ax25_conf('MD2BBB', 'APDR16', ['WIDE1-1'], POS))
        with self.store.runtime.locked() as data:           # still the same objects
            self.assertEqual(set(data['aprs_node_tab']), {'MD2BBB'})

    def test_bad_setting_falls_back(self):
        from ax25aprs.aprs_runtime import node_keep_days
        self.store.ais['aprs_node_keep_days'] = 'x'
        self.assertEqual(node_keep_days(), 30)
        self.store.ais['aprs_node_keep_days'] = -5
        self.assertEqual(node_keep_days(), 0)


if __name__ == '__main__':
    unittest.main()
