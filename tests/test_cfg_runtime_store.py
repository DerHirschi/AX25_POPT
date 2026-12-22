import cli  # noqa: F401  (import order: avoids circular imports)
"""
Autosave V2 S1 (KOORDINATION>CONFIG-26, plan DEV-Config/berichte/BAUPLAN_V2_LAUFZEITDATEN.md):
runtime data files with their own lock, saved only when changed, and the move of keys out of an
old popt_cfg.popt (new file first, idempotent, merge).
"""
import datetime
import os
import pickle
import threading
import unittest
from collections import deque
from unittest import mock

from cfg import cfg_backup, popt_config, runtime_store
from cfg.cfg_writer import BackgroundFileWriter
from cfg.constant import CFG_data_path, CFG_MAIN_data_file
from cfg.popt_config import Main_CFG
from cfg.runtime_store import RuntimeFile, RuntimeSpec, move_keys
from cfg_tmpdir import TmpDataDirMixin

WAIT = 30


class FakeWriter:
    def __init__(self, producer=False):
        self.submits = []
        self.producers = []
        if producer:
            self.submit_producer = lambda path, fn: self.producers.append((path, fn))

    def submit(self, path, data, priority=False):
        self.submits.append((path, data))


def read_pickle(path):
    with open(path, 'rb') as file:
        return pickle.load(file)


class RuntimeFileTest(TmpDataDirMixin, unittest.TestCase):
    def test_missing_file_default(self):
        store = RuntimeFile('t', 't.popt', lambda: {'a': 1})
        self.assertFalse(store.load())
        with store.locked() as data:
            self.assertEqual(data, {'a': 1})
        self.assertFalse(store.save_now())                  # unchanged: nothing written
        self.assertFalse(os.path.exists(store.path))

    def test_roundtrip_and_new_default_keys(self):
        store = RuntimeFile('t', 't.popt')
        store.load()
        with store.locked() as data:
            data['nodes'] = {'MD1ABC': 1}
            store.mark_changed()
        self.assertTrue(store.save_now())
        again = RuntimeFile('t', 't.popt', lambda: {'nodes': {}, 'new': 0})
        self.assertTrue(again.load())
        with again.locked() as data:
            self.assertEqual(data, {'nodes': {'MD1ABC': 1}, 'new': 0})

    def test_unreadable_file_starts_empty_and_stays(self):
        with open(CFG_data_path + 't.popt', 'wb') as file:
            file.write(b'no pickle')
        store = RuntimeFile('t', 't.popt')
        with self.assertLogs('PoPT', 'ERROR'):
            self.assertFalse(store.load())
        self.assertEqual(self.read_bytes(store.path), b'no pickle')

    def test_unreadable_file_kept_as_bad_copy_after_save(self):
        with open(CFG_data_path + 't.popt', 'wb') as file:
            file.write(b'no pickle')
        store = RuntimeFile('t', 't.popt')
        with self.assertLogs('PoPT', 'ERROR') as logs:
            store.load()
        bad = [f for f in os.listdir(CFG_data_path) if f.startswith('t.popt.bad-')]
        self.assertEqual(len(bad), 1)
        self.assertIn(bad[0], logs.output[0])
        store.replace({'x': 1})
        store.save_now()                                    # replaces the unreadable file ...
        self.assertEqual(read_pickle(store.path), {'x': 1})
        self.assertEqual(self.read_bytes(CFG_data_path + bad[0]), b'no pickle')    # ... copy stays

    def test_request_save_only_when_changed(self):
        store = RuntimeFile('t', 't.popt')
        writer = FakeWriter()
        self.assertFalse(store.request_save(writer))
        store.replace({'x': 1})
        self.assertTrue(store.request_save(writer))
        self.assertEqual(len(writer.submits), 1)
        self.assertEqual(pickle.loads(writer.submits[0][1]), {'x': 1})
        store.written()                                     # the writer confirms the file
        self.assertFalse(store.request_save(writer))
        self.assertEqual(len(writer.submits), 1)

    def test_request_save_with_producer_pickles_later(self):
        store = RuntimeFile('t', 't.popt')
        writer = FakeWriter(producer=True)
        store.replace({'x': 1})
        self.assertTrue(store.request_save(writer))
        self.assertEqual(writer.submits, [])
        with store.locked() as data:
            data['x'] = 2                                   # change before the writer runs
        path, produce = writer.producers[0]
        self.assertEqual(path, store.path)
        self.assertEqual(pickle.loads(produce()), {'x': 2})
        store.written()
        self.assertIsNone(produce())                        # nothing changed since

    def test_producer_holds_the_owner_lock(self):
        store = RuntimeFile('t', 't.popt')
        store.replace({'x': 1})
        writer = FakeWriter(producer=True)
        store.request_save(writer)
        result = []
        with store.locked():
            t = threading.Thread(target=lambda: result.append(writer.producers[0][1]()))
            t.start()
            t.join(0.2)
            self.assertTrue(t.is_alive())                   # waits for the owner
        t.join(WAIT)
        self.assertEqual(pickle.loads(result[0]), {'x': 1})

    def test_failed_background_write_is_repeated(self):
        # N1: real writer, first write fails -> the next request writes again
        fails = [OSError('disk')]

        def write_fn(path, write):
            if fails:
                raise fails.pop()
            popt_config.write_file_atomic(path, write)
            store.written()

        writer = BackgroundFileWriter('T-Writer', write_fn=write_fn)
        self.addCleanup(writer.stop, WAIT)
        store = RuntimeFile('t', 't.popt')
        store.replace({'x': 1})
        with self.assertLogs('PoPT', 'ERROR'):
            store.request_save(writer)
            self.assertTrue(writer.flush(WAIT))
        self.assertFalse(os.path.exists(store.path))
        self.assertTrue(store.changed)                      # still to be saved
        self.assertTrue(store.request_save(writer))
        self.assertTrue(writer.flush(WAIT))
        self.assertEqual(read_pickle(store.path), {'x': 1})
        self.assertFalse(store.changed)

    def test_change_while_writing_stays_changed(self):
        store = RuntimeFile('t', 't.popt')
        store.replace({'x': 1})
        raw = store._produce()
        store.replace({'x': 2})                             # after the bytes were made
        store.written()
        self.assertTrue(store.changed)
        self.assertEqual(pickle.loads(raw), {'x': 1})

    def test_older_writer_bytes_never_replace_newer_sync_save(self):
        # G1 (review R17): the writer made bytes of state 1, then a shutdown timeout and a
        # synchronous save of state 2; the late writer must not put state 1 back
        store = RuntimeFile('t', 't.popt')
        store.replace({'x': 1})
        result = {}

        def writer_produces():
            result['raw'] = store._produce()
            result['gen'] = store.take_thread_gen()

        t = threading.Thread(target=writer_produces)
        t.start()
        t.join(WAIT)
        store.replace({'x': 2})
        self.assertTrue(store.save_now())
        raw = result['raw']
        self.assertFalse(store.write_file(
            lambda: runtime_store.write_file_atomic(store.path, lambda f: f.write(raw)), result['gen']))
        self.assertEqual(read_pickle(store.path), {'x': 2})
        self.assertFalse(store.changed)

    def test_writer_waits_for_running_sync_write(self):
        # writes of one file never overlap: the second waits for the first
        store = RuntimeFile('t', 't.popt')
        inside, release, order = threading.Event(), threading.Event(), []

        def slow_write():
            inside.set()
            release.wait(WAIT)
            order.append('first')

        t = threading.Thread(target=store.write_file, args=(slow_write, 1))
        t.start()
        self.assertTrue(inside.wait(WAIT))
        t2 = threading.Thread(target=store.write_file, args=(lambda: order.append('second'), 2))
        t2.start()
        t2.join(0.2)
        self.assertEqual(order, [])
        release.set()
        t.join(WAIT)
        t2.join(WAIT)
        self.assertEqual(order, ['first', 'second'])

    def test_failed_save_counts_as_changed(self):
        store = RuntimeFile('t', 't.popt')
        store.replace({'x': 1})
        with mock.patch.object(runtime_store, 'write_file_atomic', side_effect=OSError('disk')):
            with self.assertRaises(OSError):
                store.save_now()
        self.assertTrue(store.changed)
        self.assertTrue(store.save_now())


class MoveKeysTest(TmpDataDirMixin, unittest.TestCase):
    KEYS = (('aprs_node_tab',), ('aprs_ais', 'aprs_msg_pool'))

    def old_config(self):
        return {'aprs_node_tab': {'MD1ABC': 1, 'MD2ABC': 2},
                'aprs_ais': {'ais_active': True, 'aprs_msg_pool': {'message': [1]}},
                'other': 1}

    def test_move_new_file_first(self):
        config = self.old_config()
        store = RuntimeFile('aprs', 'aprs_runtime.popt')
        store.load()
        backups = []
        order = []
        real = runtime_store.write_file_atomic

        def spy(path, fn, **kw):
            order.append(('write', 'aprs_node_tab' in config))   # keys still in the main config
            return real(path, fn, **kw)

        with mock.patch.object(runtime_store, 'write_file_atomic', spy):
            with self.assertLogs('PoPT', 'INFO') as logs:
                self.assertEqual(move_keys(config, store, self.KEYS, backup=lambda: backups.append(1)), 2)
        self.assertEqual(order, [('write', True)])
        self.assertEqual(backups, [1])
        self.assertEqual(config, {'aprs_ais': {'ais_active': True}, 'other': 1})
        self.assertEqual(read_pickle(store.path), {'aprs_node_tab': {'MD1ABC': 1, 'MD2ABC': 2},
                                                   'aprs_msg_pool': {'message': [1]}})
        self.assertTrue(any('aprs_node_tab moved to aprs_runtime.popt (2 entries)' in line
                            for line in logs.output))

    def test_nothing_to_move(self):
        backups = []
        store = RuntimeFile('aprs', 'aprs_runtime.popt')
        self.assertEqual(move_keys({'other': 1}, store, self.KEYS, backup=lambda: backups.append(1)), 0)
        self.assertEqual(backups, [])
        self.assertFalse(os.path.exists(store.path))

    def test_empty_values_dropped_without_backup(self):
        config = {'aprs_node_tab': {}, 'aprs_ais': {'aprs_msg_pool': {}}, 'other': 1}
        backups = []
        store = RuntimeFile('aprs', 'aprs_runtime.popt')
        self.assertEqual(move_keys(config, store, self.KEYS, backup=lambda: backups.append(1)), 0)
        self.assertEqual(config, {'aprs_ais': {}, 'other': 1})
        self.assertEqual(backups, [])
        self.assertFalse(os.path.exists(store.path))

    def test_v2_old_version_v2_keeps_newer_data(self):
        # M1: V2 -> older PoPT version (learns in the main config) -> V2 again
        day = datetime.datetime(2026, 12, 1)
        store = RuntimeFile('aprs', 'aprs_runtime.popt')
        store.replace({
            'aprs_node_tab': {'MD1ABC': {'rx_time': day, 'v': 'runtime'},
                              'MD2ABC': {'rx_time': day + datetime.timedelta(days=5), 'v': 'runtime'},
                              'MD3ABC': {'rx_time': day, 'v': 'runtime'}},
            'aprs_IGate_tab': {'MD5ABC': {'last': {'rx_time': day}, 'v': 'runtime'}},
            'aprs_msg_pool': {'message': [{'id': 1}, {'id': 2}], 'bulletin': []},
            'aprs_msg_ack_c': 7,
            'be_tracer_traced_packets': {'k': deque([{'rx_time': day}], maxlen=3),
                                         'm': deque([{'rx_time': day}])},
            'be_tracer_alarm_hist': {'a': {'v': 'runtime', 'x': 1}},
        })
        store.save_now()
        store.load()
        config = {
            'aprs_node_tab': {'MD1ABC': {'rx_time': day + datetime.timedelta(days=40), 'v': 'old'},
                              'MD2ABC': {'rx_time': day, 'v': 'old'},
                              'MD4ABC': {'rx_time': day, 'v': 'old'}},
            'aprs_IGate_tab': {'MD5ABC': {'last': {'rx_time': day + datetime.timedelta(days=1)}, 'v': 'old'}},
            'aprs_ais': {'aprs_msg_pool': {'message': [{'id': 2}, {'id': 3}], 'bulletin': [{'id': 9}]},
                         'aprs_msg_ack_c': 12,
                         'be_tracer_traced_packets': {
                             'k': deque([{'rx_time': day + datetime.timedelta(days=2)}], maxlen=3),
                             'm': deque([{'rx_time': day - datetime.timedelta(days=2)}]),
                             'n': deque([{'rx_time': day}])},
                         'be_tracer_alarm_hist': {'a': {'v': 'old', 'y': 2}, 'b': {'v': 'old'}}},
        }
        keys = (('aprs_node_tab',), ('aprs_IGate_tab',), ('aprs_ais', 'aprs_msg_pool'),
                ('aprs_ais', 'aprs_msg_ack_c'), ('aprs_ais', 'be_tracer_traced_packets'),
                ('aprs_ais', 'be_tracer_alarm_hist'))
        move_keys(config, store, keys)
        data = read_pickle(store.path)
        nodes = data['aprs_node_tab']
        self.assertEqual({call: e['v'] for call, e in nodes.items()},
                         {'MD1ABC': 'old', 'MD2ABC': 'runtime', 'MD3ABC': 'runtime', 'MD4ABC': 'old'})
        self.assertEqual(data['aprs_IGate_tab']['MD5ABC']['v'], 'old')
        self.assertEqual(data['aprs_msg_pool'], {'message': [{'id': 1}, {'id': 2}, {'id': 3}],
                                                 'bulletin': [{'id': 9}]})
        self.assertEqual(data['aprs_msg_ack_c'], 12)
        tracer = data['be_tracer_traced_packets']
        self.assertEqual(tracer['k'][-1]['rx_time'], day + datetime.timedelta(days=2))   # old newer
        self.assertEqual(tracer['k'].maxlen, 3)
        self.assertEqual(tracer['m'][-1]['rx_time'], day)                                # runtime newer
        self.assertIn('n', tracer)
        self.assertEqual(data['be_tracer_alarm_hist'], {'a': {'v': 'runtime', 'x': 1}, 'b': {'v': 'old'}})

    def test_merge_without_time_runtime_wins(self):
        merge = runtime_store.MERGE_RULES['aprs_node_tab']
        now = datetime.datetime(2026, 12, 1)
        self.assertEqual(merge({'A': {'v': 1}}, {'A': {'v': 2, 'rx_time': now}, 'B': {'v': 3}}),
                         {'A': {'v': 1}, 'B': {'v': 3}})        # runtime without time: runtime wins
        self.assertEqual(merge({'A': {'rx_time': 'x'}}, {'A': {'rx_time': 5}}), {'A': {'rx_time': 'x'}})

    def test_crash_before_main_saved_is_idempotent(self):
        store = RuntimeFile('aprs', 'aprs_runtime.popt')
        store.load()
        move_keys(self.old_config(), store, self.KEYS)      # main config never saved afterwards
        again = RuntimeFile('aprs', 'aprs_runtime.popt')
        again.load()
        config = self.old_config()
        move_keys(config, again, self.KEYS)
        self.assertEqual(read_pickle(again.path)['aprs_node_tab'], {'MD1ABC': 1, 'MD2ABC': 2})
        self.assertNotIn('aprs_node_tab', config)

    def test_both_exist_merged_runtime_wins(self):
        store = RuntimeFile('aprs', 'aprs_runtime.popt')
        store.replace({'aprs_node_tab': {'MD1ABC': 'new', 'MD3ABC': 3}})
        store.save_now()
        store.load()
        move_keys(self.old_config(), store, self.KEYS)
        self.assertEqual(read_pickle(store.path)['aprs_node_tab'],
                         {'MD1ABC': 'new', 'MD2ABC': 2, 'MD3ABC': 3})

    def test_write_fails_keys_stay(self):
        config = self.old_config()
        store = RuntimeFile('aprs', 'aprs_runtime.popt')
        with mock.patch.object(runtime_store, 'write_file_atomic', side_effect=OSError('disk')):
            with self.assertRaises(OSError):
                move_keys(config, store, self.KEYS)
        self.assertEqual(config, self.old_config())


class MainCfgRuntimeTest(TmpDataDirMixin, unittest.TestCase):
    SPEC = {'t': RuntimeSpec('t_runtime.popt', dict, (('t_old',),))}

    def test_backup_contains_runtime_files(self):
        with open(CFG_data_path + 't_runtime.popt', 'wb') as file:
            file.write(b'runtime')
        with mock.patch.object(runtime_store, 'RUNTIME_FILES', self.SPEC):
            target = cfg_backup.make_backup(tag='t')
        self.assertEqual(self.read_bytes(os.path.join(target, 't_runtime.popt')), b'runtime')

    def test_start_after_move_saves_main_once(self):
        # N7: the first start writes the main config without the moved key; the next start
        # moves nothing and makes no new backup
        with open(CFG_data_path + CFG_MAIN_data_file, 'wb') as file:
            pickle.dump({'t_old': {'k': 1}}, file, 2)
        with mock.patch.object(popt_config, 'RUNTIME_FILES', self.SPEC), \
                mock.patch.object(runtime_store, 'RUNTIME_FILES', self.SPEC):
            cfg = self.new_cfg()
            self.assertNotIn('t_old', read_pickle(CFG_data_path + CFG_MAIN_data_file))
            cfg2 = self.new_cfg()
            with cfg2.runtime_file('t').locked() as data:
                self.assertEqual(data, {'t_old': {'k': 1}})
        backups = [d for d in os.listdir(CFG_data_path + 'backup') if d.endswith('-runtime')]
        self.assertEqual(len(backups), 1)
        self.assertTrue(os.path.isfile(os.path.join(CFG_data_path, 'backup', backups[0], 't_runtime.popt'))
                        is False)                       # backup taken before the file existed

    def new_cfg(self):
        cfg = Main_CFG()
        self.addCleanup(cfg.close_saves, WAIT)
        return cfg

    def test_registered_runtime_files(self):
        self.assertEqual(set(runtime_store.RUNTIME_FILES), {'aprs'})    # S2 (DEV-APRS); S3 adds more

    def test_init_moves_and_main_save_drops_key(self):
        cfg = self.new_cfg()
        cfg._config['t_old'] = {'k': 1}
        with self.assertLogs('PoPT', 'INFO'):
            cfg._init_runtime_files(self.SPEC)
        self.assertNotIn('t_old', cfg._config)
        with cfg.runtime_file('t').locked() as data:
            self.assertEqual(data, {'t_old': {'k': 1}})
        self.assertTrue(os.path.isdir(CFG_data_path + 'backup'))
        cfg.save_MAIN_CFG_to_file()
        self.assertNotIn('t_old', read_pickle(CFG_data_path + CFG_MAIN_data_file))

    def test_request_save_writes_changed_runtime_file(self):
        cfg = self.new_cfg()
        cfg._init_runtime_files(self.SPEC)
        store = cfg.runtime_file('t')
        cfg.request_save()
        self.assertTrue(cfg.flush_saves(WAIT))
        self.assertFalse(os.path.exists(store.path))        # unchanged: not written
        with store.locked() as data:
            data['n'] = 1
            store.mark_changed()
        cfg.request_save()
        self.assertTrue(cfg.flush_saves(WAIT))
        self.assertEqual(read_pickle(store.path), {'n': 1})
        self.assertFalse(store.changed)                     # confirmed by the writer

    def test_close_saves_writes_late_change(self):
        cfg = self.new_cfg()
        cfg._init_runtime_files(self.SPEC)
        store = cfg.runtime_file('t')
        cfg.request_save()
        store.replace({'late': 1})                          # after the last request
        self.assertTrue(cfg.close_saves(timeout=WAIT))
        self.assertEqual(read_pickle(store.path), {'late': 1})
        store.replace({'after_close': 1})
        cfg.request_save()                                  # synchronous after close
        self.assertEqual(read_pickle(store.path), {'after_close': 1})

    def test_conn_hist_cap(self):
        cfg = self.new_cfg()
        with mock.patch.object(popt_config, 'CONN_HIST_KEEP', 3):
            cfg.set_conn_hist([1, 2, 3, 4, 5])
        self.assertEqual(cfg.get_conn_hist(), [3, 4, 5])
        cfg.set_conn_hist([1, 2, 3, 4, 5])                  # 0 = all (S1 default)
        self.assertEqual(cfg.get_conn_hist(), [1, 2, 3, 4, 5])


if __name__ == '__main__':
    unittest.main()
