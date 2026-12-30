"""PRIO 184 (rest e): the timed plot export - cfg/plot_export_cfg (normalize), core/plot_export (data copy in the
core thread, the worker, files and the limit of own files, matplotlib missing) and the scheduler task type PLOT
(schedule/popt_sched_tasker, DEV-Core CORE>GUI-62). Invented calls MD<n>xxx only; files in a temp folder."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import tempfile
import threading
import time
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest import mock

from cfg.constant import TASK_TYP_PLOT
from cfg.plot_export_cfg import (KEEP_DEFAULT, TASKS_MAX, getNew_plot_task, normalize_plot_export_cfg,
                                 normalize_plot_task)
from core import plot_export as pe
from core.statistics.types import Series, SeriesSet

NOW = time.mktime((2026, 12, 30, 12, 0, 0, 0, 0, -1))


def task(**kw):
    out = getNew_plot_task('ports')
    out.update(kw)
    return out


class TestCfg(unittest.TestCase):
    def test_factory_is_empty_and_a_new_task_daily(self):
        self.assertEqual(normalize_plot_export_cfg(None), {'tasks': []})
        new = getNew_plot_task('x')
        self.assertEqual((new['task_typ'], new['keep'], new['scheduler_cfg']['repeat_min']),
                         (TASK_TYP_PLOT, KEEP_DEFAULT, 1440))

    def test_names_never_a_path(self):
        for bad in ('', '../x', 'a/b', 'a b', 'x' * 25, None, 5, 'ä'):
            self.assertIsNone(normalize_plot_task({'name': bad}), bad)
        self.assertEqual(normalize_plot_task({'name': 'MD1ABC_ports-1'})['name'], 'MD1ABC_ports-1')

    def test_values_clamped(self):
        got = normalize_plot_task({'name': 'p', 'kind': 'x', 'period': 'year', 'fmt': 'gif', 'keep': 999,
                                   'port_id': 'x', 'on': 0, 'scheduler_cfg': 'bad'})
        self.assertEqual((got['kind'], got['period'], got['fmt'], got['keep'], got['port_id'], got['on']),
                         ('port_stat', 'day', 'png', 100, -1, True))
        self.assertEqual(got['scheduler_cfg']['repeat_min'], 1440)
        # CORE>GUI-63: never every minute in an hour or day window (repeat_min 0), at most once an hour
        sched = normalize_plot_task({'name': 'p', 'scheduler_cfg': {'repeat_min': 0}})['scheduler_cfg']
        self.assertEqual(sched['repeat_min'], 60)
        self.assertEqual(normalize_plot_task({'name': 'p', 'keep': 0, 'on': False})['keep'], 1)
        self.assertFalse(normalize_plot_task({'name': 'p', 'on': False})['on'])

    def test_each_name_once_and_at_most(self):
        raw = {'tasks': [{'name': 'a'}, {'name': 'A', 'kind': 'mh_paths'}, {'name': 'b'}]}
        self.assertEqual([t['name'] for t in normalize_plot_export_cfg(raw)['tasks']], ['a', 'b'])
        many = {'tasks': [{'name': f'p{i}'} for i in range(TASKS_MAX + 5)]}
        self.assertEqual(len(normalize_plot_export_cfg(many)['tasks']), TASKS_MAX)

    def test_config_area(self):
        from cfg.cfg_mirror import AREA_SETTERS as SETTERS, READER_AREAS as GETTERS
        from cfg.popt_config import POPT_CFG
        self.assertEqual(GETTERS['get_plot_export_cfg'], 'plot_export_cfg')
        self.assertEqual(SETTERS['plot_export_cfg'], 'set_plot_export_cfg')
        with mock.patch.dict(POPT_CFG._config, {}, clear=False):
            POPT_CFG.set_plot_export_cfg({'tasks': [{'name': 'ok'}, {'name': '../no'}]})
            self.assertEqual([t['name'] for t in POPT_CFG.get_plot_export_cfg()['tasks']], ['ok'])


class TestFiles(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__('shutil').rmtree(self.root, ignore_errors=True))

    def test_prune_with_a_file_gone_meanwhile(self):
        """ CORE>GUI-63: a file removed between listdir and getmtime does not end the run """
        folder = os.path.join(self.root, 'ports')
        os.makedirs(folder)
        for n in range(3):
            open(os.path.join(folder, f'ports_2026123{n}-1200.png'), 'w').close()
        real = os.path.getmtime

        def gone(path):
            if path.endswith('ports_20261230-1200.png'):
                raise FileNotFoundError(path)
            return real(path)
        with mock.patch('core.plot_export.os.path.getmtime', gone):
            self.assertEqual(len(pe.prune(folder, 'ports', 1)), 2)

    def test_private_names_of_the_sources_exist(self):
        """ CORE>GUI-63: _mh_paths reads MHList._MH_db, _fwd_paths BbsRoutesProvider._source """
        import inspect
        from ax25.ax25_util.ax25MHList import MHList
        from core.statistics.bbs_routes_provider import BbsRoutesProvider
        from core.popt_core import PoPTCore
        self.assertTrue(callable(getattr(PoPTCore, 'get_mh', None)))
        self.assertTrue(callable(getattr(MHList, 'get_mh_db_by_port', None)))
        self.assertIn('self._MH_db = ', inspect.getsource(MHList))
        self.assertTrue(callable(getattr(BbsRoutesProvider, '_source', None)))

    def test_target_path_inside_with_date(self):
        path = pe.target_path(task(), NOW, self.root)
        self.assertEqual(path, os.path.join(self.root, 'ports', 'ports_20261230-1200.png'))
        os.makedirs(os.path.dirname(path))
        open(path, 'w').close()
        self.assertTrue(pe.target_path(task(), NOW, self.root).endswith('ports_20261230-1200-2.png'))
        with self.assertRaises(ValueError):
            pe.target_path(task(name='..'), NOW, self.root)

    def test_prune_only_own_files(self):
        folder = os.path.join(self.root, 'ports')
        os.makedirs(folder)
        names = [f'ports_202612{d:02d}-1200.png' for d in range(1, 6)] + ['notes.txt', 'other_20261201-1200.png',
                                                                           'ports_x.png']
        for i, name in enumerate(names):
            path = os.path.join(folder, name)
            open(path, 'w').close()
            os.utime(path, (NOW + i, NOW + i))
        gone = pe.prune(folder, 'ports', 2)
        self.assertEqual(sorted(gone), [f'ports_202612{d:02d}-1200.png' for d in range(1, 4)])
        self.assertEqual(sorted(os.listdir(folder)), sorted(names[3:]))


class FakeHub:
    def __init__(self, result=None, source=None):
        self.result, self.queries = result, []
        self._prov = SimpleNamespace(_source=lambda: source)

    def series(self, provider_id, query):
        self.queries.append((provider_id, query))
        return self.result

    def get_provider(self, provider_id):
        return self._prov if provider_id == 'bbs_routes' else None


def mh_entry(own, route, seen):
    return SimpleNamespace(own_call=own, route=route, last_seen=datetime.fromtimestamp(seen))


class TestCollect(unittest.TestCase):
    def test_port_stat(self):
        res = SeriesSet('hour', [NOW - 7200, NOW - 3600], [Series('bytes', [10.0, None], '1'),
                                                          Series('bytes', [None, None], '2')])
        hub = FakeHub(res)
        data = pe.collect(SimpleNamespace(get_statistics=lambda: hub), task(port_id=1), NOW)
        self.assertEqual(data['series'], [{'port': '1', 'values': [10.0, 0.0]}])
        self.assertFalse(data['empty'])
        prov, query = hub.queries[0]
        self.assertEqual((prov, query.metric_ids, query.entity_ids, query.end - query.start),
                         ('ports', ['bytes'], ['1'], 86400.0))
        self.assertTrue(pe.collect(SimpleNamespace(), task(), NOW)['empty'])

    def test_mh_paths_in_the_period(self):
        mh = SimpleNamespace(_MH_db={1: {}}, get_mh_db_by_port=lambda port: {
            'MD2AAA': mh_entry('MD2AAA', ['MD3BBB'], NOW - 60),
            'MD4CCC': mh_entry('MD4CCC', [], NOW - 3 * 86400)})
        data = pe.collect(SimpleNamespace(get_mh=lambda: mh), task(kind='mh_paths', port_id=1), NOW)
        self.assertEqual((data['nodes'], data['edges']), (['MD2AAA', 'MD3BBB'], [('MD2AAA', 'MD3BBB')]))
        week = pe.collect(SimpleNamespace(get_mh=lambda: mh), task(kind='mh_paths', period='week'), NOW)
        self.assertIn('MD4CCC', week['nodes'])

    def test_fwd_paths_without_loops(self):
        src = {'own': 'MD1BBS', 'paths': [{'path': ['MD2BBS', 'MD3BBS'], 'seen': NOW - 10},
                                          {'path': ['MD5BBS'], 'seen': NOW - 10, 'loop': True},
                                          {'path': ['MD7BBS', 'MD1BBS'], 'seen': NOW - 10},
                                          {'path': ['MD6BBS'], 'seen': NOW - 40 * 86400}]}
        core = SimpleNamespace(get_statistics=lambda: FakeHub(source=src))
        data = pe.collect(core, task(kind='fwd_paths'), NOW)
        self.assertEqual(data['edges'], [('MD1BBS', 'MD2BBS'), ('MD2BBS', 'MD3BBS')])
        off = SimpleNamespace(get_statistics=lambda: FakeHub(source=None))
        self.assertTrue(pe.collect(off, task(kind='fwd_paths'), NOW)['empty'])


class TestRunJob(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__('shutil').rmtree(self.root, ignore_errors=True))

    def data(self, **kw):
        out = {'kind': 'port_stat', 'name': 'ports', 'start': NOW - 86400, 'end': NOW, 'period': 'day',
               'buckets': [NOW - 7200, NOW - 3600], 'series': [{'port': '1', 'values': [1.0, 2.0]}], 'empty': False}
        out.update(kw)
        return out

    def test_png_svg_and_graph_written(self):
        for fmt, data in (('png', self.data()), ('svg', self.data()),
                          ('png', self.data(kind='mh_paths', nodes=['MD1A', 'MD2B'], edges=[('MD1A', 'MD2B')],
                                            own=['MD1A'], port=1))):
            with self.subTest(fmt=fmt, kind=data['kind']):
                t = task(name=data['kind'].replace('_', ''), fmt=fmt)
                eid, ok, reason, path = pe.run_job({'task': t, 'data': data, 'eid': 'plot:x'}, self.root)
                self.assertEqual((eid, ok, reason), ('plot:x', True, ''))
                self.assertTrue(path.endswith('.' + fmt))
                self.assertGreater(os.path.getsize(path), 500)
                self.assertFalse(any(f.endswith('.tmp') for f in os.listdir(os.path.dirname(path))))

    def test_keep_limits_the_folder(self):
        for i in range(4):
            pe.run_job({'task': task(keep=2), 'data': self.data(end=NOW + 60 * i)}, self.root)
        self.assertEqual(len(os.listdir(os.path.join(self.root, 'ports'))), 2)

    def test_matplotlib_missing(self):
        with mock.patch.object(pe, '_mpl', side_effect=pe.PlotUnavailable('No module named matplotlib')), \
                self.assertLogs(pe.logger, 'WARNING') as logs:
            got = pe.run_job({'task': task(), 'data': self.data(), 'eid': 'plot:ports'}, self.root)
        self.assertEqual(got, ('plot:ports', False, pe.REASON_NO_MPL, ''))
        self.assertIn('matplotlib fehlt', logs.output[0])
        self.assertFalse(os.path.exists(os.path.join(self.root, 'ports')) and
                         os.listdir(os.path.join(self.root, 'ports')))

    def test_errors_are_results(self):
        self.assertEqual(pe.run_job({'task': task(), 'data': {'empty': True}})[1:3], (False, pe.REASON_NO_DATA))
        with mock.patch.object(pe, 'figure', side_effect=RuntimeError('layout')), self.assertLogs(pe.logger, 'ERROR'):
            self.assertEqual(pe.run_job({'task': task(), 'data': self.data()}, self.root)[2], pe.REASON_DRAW)
        with mock.patch.object(pe.os, 'replace', side_effect=PermissionError('ro')), \
                self.assertLogs(pe.logger, 'WARNING'):
            self.assertEqual(pe.run_job({'task': task(), 'data': self.data()}, self.root)[2], pe.REASON_WRITE)

    def test_core_import_loads_no_matplotlib(self):
        import subprocess
        import sys
        code = ('import sys; import core.plot_export, cfg.plot_export_cfg; '
                'print(any(m.startswith("matplotlib") for m in sys.modules))')
        out = subprocess.run([sys.executable, '-c', code], cwd=os.path.dirname(os.path.dirname(__file__)) or '.',
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(out.stdout.strip(), 'False', out.stderr)


class TestWorker(unittest.TestCase):
    def test_one_job_at_a_time_results_and_stop(self):
        gate, ran = threading.Event(), []

        def runner(job):
            gate.wait(5)
            ran.append(job['eid'])
            if job['eid'] == 'boom':
                raise RuntimeError('x')
            return job['eid'], True, '', 'p'
        worker = pe.PlotWorker(runner)
        self.assertTrue(worker.submit({'eid': 'a'}))
        self.assertFalse(worker.submit({'eid': 'b'}))          # busy
        gate.set()
        end = time.monotonic() + 5
        while worker.busy() and time.monotonic() < end:
            time.sleep(0.01)
        self.assertEqual(worker.take_results(), [('a', True, '', 'p')])
        with self.assertLogs(pe.logger, 'ERROR'):
            self.assertTrue(worker.submit({'eid': 'boom'}))
            while worker.busy() and time.monotonic() < end + 5:
                time.sleep(0.01)
        self.assertEqual(worker.take_results(), [('boom', False, pe.REASON_DRAW, '')])
        self.assertTrue(worker.stop(2.0))
        self.assertFalse(worker.submit({'eid': 'c'}))
        self.assertEqual(ran, ['a', 'boom'])


class TestSchedulerTask(unittest.TestCase):
    """ the type PLOT in schedule/popt_sched_tasker (needs aprslib, as every tasker test) """

    def setUp(self):
        from schedule.popt_sched_tasker import PoPTSchedule_Tasker
        self.tasker = PoPTSchedule_Tasker.__new__(PoPTSchedule_Tasker)
        self.tasker._plot_worker = None
        self.tasker._port_handler = SimpleNamespace()
        self.tasker.planner = mock.Mock()

    def test_kinds_ids_and_texts(self):
        from schedule import plan_ids, plan_view
        from schedule.planner import ALLOWED_KINDS, KIND_PLOT
        from schedule.popt_sched_tasker import PoPTSchedule_Tasker as Tasker
        self.assertIn(KIND_PLOT, ALLOWED_KINDS)
        self.assertIn('PLOT', plan_view.KINDS)
        self.assertEqual(Tasker._eid_of(TASK_TYP_PLOT, task()), plan_ids.plot_eid('ports'))
        self.assertEqual(Tasker._task_name(task()), 'PLOT ports (port_stat, day)')
        from cfg.string_tab import STR_TABLE
        for key in ['pl_kind_PLOT'] + [f'pl_rs_{r}' for r in ('no_matplotlib', 'plot_busy', 'no_data', 'write',
                                                              'draw')]:
            self.assertEqual(len(STR_TABLE[key]), 11, key)

    def test_start_collects_and_hands_over(self):
        jobs = []
        worker = SimpleNamespace(busy=lambda: False, submit=lambda job: jobs.append(job) or True,
                                 take_results=lambda: [('plot:ports', False, 'no_matplotlib', '')])
        self.tasker._plot_worker = worker
        with mock.patch.object(pe, 'collect', return_value={'empty': False, 'end': NOW}) as collect:
            self.assertEqual(self.tasker._start_plot_task(task()), '')
        collect.assert_called_once()
        self.assertEqual(jobs[0]['eid'], 'plot:ports')
        self.tasker._plot_results()
        self.tasker.planner.report.assert_called_once_with('plot:ports', 'error', 'no_matplotlib')

    def test_busy_empty_and_not_due(self):
        self.tasker._plot_worker = SimpleNamespace(busy=lambda: True)
        self.assertEqual(self.tasker._start_plot_task(task()), pe.REASON_BUSY)
        self.tasker._plot_worker = SimpleNamespace(busy=lambda: False)
        with mock.patch.object(pe, 'collect', return_value={'empty': True}):
            self.assertEqual(self.tasker._start_plot_task(task()), pe.REASON_NO_DATA)
        self.assertIsNone(self.tasker._start_plot_task(task(), SimpleNamespace(is_schedule=lambda: False)))
        self.assertEqual(self.tasker._manual_result(TASK_TYP_PLOT, pe.REASON_BUSY, 'gate'), ('skipped', 'plot_busy'))

    def test_only_tasks_that_are_on(self):
        inserted = []
        self.tasker.insert_scheduler_Task = lambda sched, conf: inserted.append(conf['name'])
        cfg = {'tasks': [task(name='a'), task(name='b', on=False)]}
        with mock.patch('cfg.popt_config.POPT_CFG.get_plot_export_cfg', return_value=cfg):
            self.tasker.init_plot_tasks()
        self.assertEqual(inserted, ['a'])

    def test_stop_joins_and_detaches(self):
        detached = []
        self.tasker._plot_detach = lambda: detached.append(1)
        self.tasker._plot_worker = SimpleNamespace(stop=lambda timeout: timeout == 10.0)
        self.assertTrue(self.tasker.stop_plot_export())
        self.assertEqual(detached, [1])
        self.assertIsNone(self.tasker._plot_detach)


if __name__ == '__main__':
    unittest.main()
