"""
R75 P99 (2) step 2: timing proposals applied automatically (core/ext_process/timing_auto.py) - factory off, limits
are a must, at most one change per value and hour, every change logged and undoable, never over a value changed by
hand. Fake config and fake rows only; nothing on the air, no file written.
"""
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg.default_config import getNew_port_cfg
from core.ext_process import timing_advice as ta
from core.ext_process import timing_auto as tauto


def row(key, current, proposed, state=ta.STATE_PROPOSE, auto=False):
    return {'key': key, 'field': ta.ROW_FIELD[key], 'cfg_key': ta.ROW_CFG[key], 'current': current,
            'proposed': proposed, 'state': state, 'why': 'adv_why_txd', 'basis': {'n': 40}, 'auto': auto}


class FakeCfg:
    def __init__(self, **port):
        base = getNew_port_cfg()
        base.update(parm_PortTyp='KISSTCP', parm_TXD=400, parm_T1_min=3000, parm_MaxFrame=3)
        base.update(port)
        self.ports = {1: base}
        self.saved = 0

    def get_port_CFGs(self):
        return {k: dict(v) for k, v in self.ports.items()}

    def get_port_CFG_fm_id(self, port_id):
        return dict(self.ports.get(port_id, {}))

    def set_port_CFG_fm_id(self, port_id, cfg):
        self.ports[port_id] = dict(cfg)
        return True

    def save_PORT_CFG_to_file(self):
        self.saved += 1


ON = dict(parm_timing_auto=True, parm_timing_auto_txd_min=200, parm_timing_auto_txd_max=800,
          parm_timing_auto_t1_min_min=2000, parm_timing_auto_t1_min_max=8000)


class Defaults(unittest.TestCase):
    def test_factory_off_and_no_limits(self):
        cfg = getNew_port_cfg()
        self.assertIs(cfg['parm_timing_auto'], False)
        self.assertEqual(tauto.limits_of(cfg), {})
        self.assertEqual(tauto.plan(cfg, [row('txd', 400, 600)], {}, 0.0), [])

    def test_schema_and_limits_know_the_keys(self):
        from ax25.ax25_ports.port_limits import PORT_LIMITS
        from cfg.schema import ax25 as schema
        paths = {e['path'] for e in schema.ENTRIES}
        for key in ('txd', 't1_min', 'maxframe'):
            for end in ('min', 'max'):
                name = f'parm_timing_auto_{key}_{end}'
                self.assertIn(name, PORT_LIMITS)
                self.assertTrue(any(p.endswith(name) for p in paths), name)
                self.assertEqual(PORT_LIMITS[name][1], tauto.HARD[key][1])


class Import(unittest.TestCase):
    """ SECURITY>DIREWOLF-24: a config import never switches the automatic on (the file may switch it off) """
    def test_never_switched_on(self):
        from cfg import cfg_transfer as T
        self.assertIn(('*', 'parm_timing_auto'), T.IMPORT_NEVER_SWITCHED_ON['port_cfgs'])
        old = {0: {'parm_timing_auto': True}, 1: {'parm_timing_auto': False}}
        new = {0: {'parm_timing_auto': True, 'parm_timing_auto_txd_min': 200},
               1: {'parm_timing_auto': True, 'parm_timing_auto_txd_min': 200},
               2: {'parm_timing_auto': True}}
        for path in T.IMPORT_NEVER_SWITCHED_ON['port_cfgs']:
            T._never_switched_on(old, new, path)
        self.assertEqual({k: v['parm_timing_auto'] for k, v in new.items()}, {0: True, 1: False, 2: False})
        self.assertEqual(new[1]['parm_timing_auto_txd_min'], 200)       # the limits come with the file


class Limits(unittest.TestCase):
    def test_only_both_limits_count(self):
        cfg = dict(ON, parm_timing_auto_maxframe_min=1, parm_timing_auto_maxframe_max=-1)
        self.assertEqual(tauto.limits_of(cfg), {'txd': (200, 800), 't1_min': (2000, 8000)})
        self.assertEqual(tauto.limits_of(dict(ON, parm_timing_auto_txd_min=900)), {'t1_min': (2000, 8000)})
        self.assertEqual(tauto.limits_of(dict(ON, parm_timing_auto_txd_min=True)), {'t1_min': (2000, 8000)})
        self.assertEqual(tauto.limits_of(dict(parm_timing_auto_t1_min_min=0, parm_timing_auto_t1_min_max=99999)),
                         {'t1_min': (500, 60000)})                    # cut to the hard range

    def test_plan_clamps_and_skips(self):
        rows = [row('txd', 400, 1200), row('t1_min', 3000, 3000), row('maxframe', 3, 2),
                row('persist', 80, 51), row('kiss_txd', 30, 105, ta.STATE_HINT)]
        out = tauto.plan(dict(ON), rows, {}, 0.0)
        self.assertEqual([(c['key'], c['old'], c['new']) for c in out], [('txd', 400, 800)])   # clamped
        self.assertEqual(tauto.plan(dict(ON), [row('t1_min', 3000, 1000)], {}, 0.0)[0]['new'], 2000)
        self.assertEqual(tauto.plan(dict(ON, parm_timing_auto=False), rows, {}, 0.0), [])
        self.assertEqual(tauto.plan(dict(ON, parm_timing_auto_maxframe_min=1, parm_timing_auto_maxframe_max=7),
                                    [row('maxframe', 3, 2, auto=True)], {}, 0.0), [])         # its own automatic

    def test_once_per_hour(self):
        rows = [row('txd', 400, 600)]
        self.assertEqual(tauto.plan(dict(ON), rows, {'txd': 100.0}, 100.0 + tauto.MIN_GAP_S - 1), [])
        self.assertEqual(len(tauto.plan(dict(ON), rows, {'txd': 100.0}, 100.0 + tauto.MIN_GAP_S)), 1)


class Service(unittest.TestCase):
    def setUp(self):
        self.now = 10000.0
        self.cfg = FakeCfg(**ON)
        self.rows = [row('txd', 400, 600), row('t1_min', 3000, 4500)]
        self.auto = tauto.TimingAuto(self.cfg, lambda port_id: self.rows, clock=lambda: self.now)

    def test_round_writes_logs_and_saves(self):
        with self.assertLogs('PoPT', level='INFO') as logs:
            self.assertEqual(self.auto.step(), 2)
        self.assertEqual((self.cfg.ports[1]['parm_TXD'], self.cfg.ports[1]['parm_T1_min']), (600, 4500))
        self.assertEqual(self.cfg.saved, 2)
        self.assertTrue(any('parm_TXD 400 -> 600' in line for line in logs.output))
        self.assertEqual([(c['key'], c['old'], c['new']) for c in self.auto.changes(1)],
                         [('txd', 400, 600), ('t1_min', 3000, 4500)])

    def test_next_round_within_the_hour_changes_nothing(self):
        self.auto.step()
        self.rows = [row('txd', 600, 700)]
        self.now += 600
        self.assertEqual(self.auto.step(), 0)
        self.now += tauto.MIN_GAP_S
        self.assertEqual(self.auto.step(), 1)

    def test_value_changed_by_hand_is_never_overwritten(self):
        self.cfg.ports[1]['parm_TXD'] = 450          # the sysop saved another value since the rows were made
        self.rows = [row('txd', 400, 600)]
        self.assertEqual(self.auto.step(), 0)
        self.assertEqual(self.cfg.ports[1]['parm_TXD'], 450)

    def test_undo(self):
        self.auto.step()
        self.assertTrue(self.auto.undo(1, 0))
        self.assertEqual(self.cfg.ports[1]['parm_TXD'], 400)
        self.assertFalse(self.auto.undo(1, 0))         # once
        changes = self.auto.changes(1)
        self.assertTrue(changes[0]['undone'])
        self.assertTrue(changes[-1]['undo'])
        self.assertFalse(self.auto.undo(1, len(changes) - 1))      # an undo entry is not undone again
        self.assertFalse(self.auto.undo(1, 99))
        self.cfg.ports[1]['parm_T1_min'] = 5000        # changed by hand after the automatic
        self.assertFalse(self.auto.undo(1, 1))
        self.assertEqual(self.cfg.ports[1]['parm_T1_min'], 5000)
        self.rows = [row('txd', 400, 600)]
        self.now += 60
        self.assertEqual(self.auto.step(), 0)          # an undo counts as a change: not again within the hour

    def test_failing_port_costs_only_its_round(self):
        def boom(port_id):
            raise RuntimeError('port gone')
        auto = tauto.TimingAuto(self.cfg, boom, clock=lambda: self.now)
        self.assertEqual(auto.step(), 0)

    def test_changes_log_bounded(self):
        for i in range(tauto.CHANGES_MAX + 20):
            self.auto._note(1, {'key': 'txd', 'cfg_key': 'parm_TXD', 'old': i, 'new': i + 1}, float(i), False)
        self.assertEqual(len(self.auto.changes(1)), tauto.CHANGES_MAX)

    def test_thread_starts_and_stops(self):
        with mock.patch.object(tauto, 'ROUND_S', 0.01):
            self.auto.start()
            self.auto.stop(1.0)
        self.assertIsNone(self.auto._thread)


class Facade(unittest.TestCase):
    def test_log_and_undo(self):
        from core.ext_process import core_setup, ext_ui_port
        from core.ui_port.jobs import JobFailed
        cfg = FakeCfg(**ON)
        auto = tauto.TimingAuto(cfg, lambda p: [row('txd', 400, 600)], clock=lambda: 1.0)
        auto.step()
        core = SimpleNamespace()
        with mock.patch.object(core_setup, '_timing_auto', auto):
            self.assertEqual(ext_ui_port._timing_auto_log(core, 1)[0]['new'], 600)
            self.assertTrue(ext_ui_port._timing_auto_undo(core, 1, 0))
            with self.assertRaises(JobFailed):
                ext_ui_port._timing_auto_undo(core, 1, 0)
        with mock.patch.object(core_setup, '_timing_auto', None):
            self.assertEqual(ext_ui_port._timing_auto_log(core, 1), [])
            with self.assertRaises(JobFailed):
                ext_ui_port._timing_auto_undo(core, 1, 0)


if __name__ == '__main__':
    unittest.main()
