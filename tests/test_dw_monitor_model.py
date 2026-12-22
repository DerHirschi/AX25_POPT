""" Direwolf monitor, Tk-free model (sketch planung/DW_MONITOR_SKIZZE.md, R40) """
import inspect
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.ext_process import manager as m
from core.ext_process.manager import ExtProcessInstance, ExtProcessSpec
from gui.guiMain import dw_monitor_model as dm
from gui.guiMain.dw_monitor_model import DwMonitorModel, build_choices, default_choice


class FakeMgr:
    """ get_log_since of real instances, without processes """
    def __init__(self, lines=500):
        self.inst = {}
        self.lines = lines

    def add(self, name):
        self.inst[name] = ExtProcessInstance(ExtProcessSpec(name=name, argv=['x'], profile='direwolf'),
                                             log_lines=self.lines)
        return self.inst[name]

    def get_log_since(self, name, seq=0, limit=None):
        inst = self.inst.get(name)
        return inst.get_log_since(seq, limit) if inst is not None else None


def _model(**kw):
    return DwMonitorModel(clock=lambda: 0.0, **kw)


class TestChoices(unittest.TestCase):
    PORTS = {1: dict(parm_PortName='HF', parm_ext_instance=''),
             3: dict(parm_PortName='DW-2m', parm_ext_instance='dw1'),
             4: dict(parm_PortName='DW-70', parm_ext_instance='dw2'),
             5: dict(parm_PortName='DW-70b', parm_ext_instance='dw2'),
             6: dict(parm_PortName='SM', parm_ext_instance='sm1'),
             7: dict(parm_PortName='Gone', parm_ext_instance='old')}
    SNAPS = [dict(name='dw1', profile='direwolf', state=m.STATE_RUNNING),
             dict(name='dw2', profile='direwolf', state=m.STATE_CRASHED),
             dict(name='sm1', profile='soundmodem', state=m.STATE_RUNNING)]

    def test_one_entry_per_instance_dw_only(self):
        ch = build_choices(self.PORTS, self.SNAPS)
        self.assertEqual([(c.key, c.label, c.ports, c.dot) for c in ch],
                         [('dw1', 'P3 DW-2m', (3,), dm.DOT_OK),
                          ('dw2', 'dw2: P4, P5', (4, 5), dm.DOT_BAD)])

    def test_model_general(self):
        ch = build_choices(self.PORTS, self.SNAPS, profiles=('direwolf', 'soundmodem'))
        self.assertEqual([c.key for c in ch], ['dw1', 'dw2', 'sm1'])

    def test_default(self):
        ch = build_choices(self.PORTS, self.SNAPS)
        self.assertEqual(default_choice(ch, current_port=5), 'dw2')
        self.assertEqual(default_choice(ch, current_port=1, last_key='dw2'), 'dw2')
        self.assertEqual(default_choice(ch, current_port=1, last_key='gone'), 'dw1')
        self.assertEqual(default_choice([], 3), '')

    def test_bad_input(self):
        self.assertEqual(build_choices(None, None), [])
        self.assertEqual(build_choices({1: 'x'}, ['y']), [])


class TestPoll(unittest.TestCase):
    def setUp(self):
        self.mgr = FakeMgr()
        self.inst = self.mgr.add('dw1')
        self.mod = _model()
        self.mod.select('dw1')

    def test_only_new_lines_with_signs(self):
        self.inst._add_log('Dire Wolf version 1.7')
        self.inst._add_log('Warning: x')
        self.inst._add_log('Could not open y')
        out = self.mod.poll(self.mgr)
        self.assertEqual([(l.kind, l.level, l.text) for l in out],
                         [(dm.KIND_LINE, m.LEVEL_INFO, 'Dire Wolf version 1.7'),
                          (dm.KIND_LINE, m.LEVEL_WARN, '⚠ Warning: x'),
                          (dm.KIND_LINE, m.LEVEL_ERR, '✖ Could not open y')])
        self.assertEqual((self.mod.warn, self.mod.err), (1, 1))
        self.assertEqual(self.mod.poll(self.mgr), [])
        self.inst._add_log('next')
        self.assertEqual([l.text for l in self.mod.poll(self.mgr)], ['next'])

    def test_restart_separators_and_counters(self):
        self.inst._add_log('[PoPT] started, PID 10', gen=1)
        self.inst._add_log('warning a', gen=1)
        self.inst._add_log('[PoPT] process ended, exit code 1', gen=1)
        self.inst._add_log('[PoPT] restart in 5 s', gen=1)
        self.inst._add_log('[PoPT] started, PID 11', gen=2)
        out = self.mod.poll(self.mgr)
        kinds = [l.kind for l in out]
        self.assertEqual(kinds, [dm.KIND_START, dm.KIND_LINE, dm.KIND_LINE, dm.KIND_END, dm.KIND_LINE,
                                 dm.KIND_START, dm.KIND_LINE])
        self.assertIn('start 2', out[5].text)
        self.assertEqual(self.mod.warn, 0)          # counted again since the last start
        self.assertEqual(out[2].text, '⚠ warning a')   # old lines stay

    def test_fetch_limit_and_skipped(self):
        mgr = FakeMgr(lines=50)
        inst = mgr.add('dw1')
        for i in range(450):
            inst._add_log(f'l{i}')
        mod = _model()
        mod.select('dw1')
        out = mod.poll(mgr)
        self.assertEqual(out[0], dm.MonLine(dm.KIND_SKIPPED, m.LEVEL_POPT, '… 400 lines skipped'))
        self.assertEqual(len(out), 51)
        big = FakeMgr(lines=10000)
        binst = big.add('dw1')
        for i in range(450):
            binst._add_log(f'l{i}')
        mod2 = _model()
        mod2.select('dw1')
        self.assertEqual(len(mod2.poll(big)), dm.FETCH_MAX)
        self.assertEqual(len(mod2.poll(big)), dm.FETCH_MAX)
        self.assertEqual(len(mod2.poll(big)), 50)

    def test_pause_and_clear(self):
        self.inst._add_log('a')
        self.mod.paused = True
        self.assertEqual(self.mod.poll(self.mgr), [])
        self.mod.paused = False
        self.assertEqual(len(self.mod.poll(self.mgr)), 1)
        self.mod.clear()
        self.assertEqual(self.mod.shown, 0)
        self.assertEqual(self.mod.poll(self.mgr), [])       # clear does not fetch again
        self.inst._add_log('b')
        self.assertEqual([l.text for l in self.mod.poll(self.mgr)], ['b'])

    def test_select_resets(self):
        self.inst._add_log('a')
        self.mod.poll(self.mgr)
        self.assertFalse(self.mod.select('dw1'))
        self.mgr.add('dw2')._add_log('other')
        self.assertTrue(self.mod.select('dw2'))
        self.assertEqual([l.text for l in self.mod.poll(self.mgr)], ['other'])

    def test_nothing_chosen_or_unknown(self):
        mod = _model()
        self.assertEqual(mod.poll(self.mgr), [])
        mod.select('gone')
        self.assertEqual([l.kind for l in mod.poll(self.mgr)], [dm.KIND_NOTE])
        self.assertEqual(mod.poll(self.mgr), [])

    def test_foreign_note_once(self):
        snap = dict(state=m.STATE_FOREIGN)
        self.assertEqual([l.kind for l in self.mod.poll(self.mgr, snap)], [dm.KIND_NOTE])
        self.assertEqual(self.mod.poll(self.mgr, snap), [])

    def test_new_instance_object_same_name(self):
        for i in range(3):
            self.inst._add_log(f'l{i}')
        self.mod.poll(self.mgr)
        self.mgr.add('dw1')._add_log('fresh')        # relink: new object, numbers start again
        self.assertEqual([l.text for l in self.mod.poll(self.mgr)], ['fresh'])


class TestTrimAndProblem(unittest.TestCase):
    def test_trim_in_blocks(self):
        mgr = FakeMgr(lines=5000)
        inst = mgr.add('dw1')
        mod = _model(max_lines=dm.LINES_MIN)
        mod.select('dw1')
        for i in range(dm.LINES_MIN + 1):
            inst._add_log('warning' if i == 5 else f'l{i}')
        while mod.poll(mgr):
            pass
        self.assertEqual(mod.problem_line(), 6)
        self.assertEqual(mod.trim(), dm.TRIM_BLOCK)
        self.assertEqual(mod.shown, dm.LINES_MIN + 1 - dm.TRIM_BLOCK)
        self.assertEqual(mod.trim(), 0)
        self.assertIsNone(mod.problem_line())       # the warning was deleted at the top

    def test_clamp(self):
        self.assertEqual(dm.clamp_lines('x'), dm.LINES_DEFAULT)
        self.assertEqual(dm.clamp_lines(5), dm.LINES_MIN)
        self.assertEqual(dm.clamp_lines(10 ** 9), dm.LINES_MAX)
        self.assertEqual(_model().max_lines, 1000)


class TestHeader(unittest.TestCase):
    def test_items_and_fit_order(self):
        mod = _model()
        items = mod.header(dict(state=m.STATE_RUNNING, pid=4711, uptime=7980))
        self.assertEqual([(i.key, i.text) for i in items],
                         [('dot', dm.DOT_OK), ('state', 'running'), ('pid', 'PID 4711'), ('uptime', '2 h 13 m')])
        drop_order = [i.key for i in sorted(items, key=lambda i: -i.drop) if i.drop]
        self.assertEqual(drop_order, ['state', 'pid', 'uptime'])

    def test_crashed_and_problems(self):
        mod = _model()
        mod.err, mod.warn = 2, 1
        items = {i.key: i for i in mod.header(dict(state=m.STATE_CRASHED, next_restart_in=4.6))}
        self.assertEqual(items['dot'].text, dm.DOT_BAD)
        self.assertEqual(items['restart'].text, 'restart in 4 s')
        self.assertEqual((items['problems'].text, items['problems'].drop), ('✖2 ⚠1', 0))
        self.assertEqual(mod.header(None)[0].text, dm.DOT_OFF)

    def test_uptime_format(self):
        self.assertEqual([dm.fmt_uptime(s) for s in (0, 59, 61, 3600)], ['0 s', '59 s', '1 m 1 s', '1 h 0 m'])


class TestSavedState(unittest.TestCase):
    def test_load_save(self):
        mod = _model()
        self.assertEqual(mod.load({dm.CFG_KEY: 'dw1', dm.CFG_LINES: 3000}), 'dw1')
        self.assertEqual(mod.max_lines, 3000)
        self.assertEqual(mod.load(None), '')
        self.assertEqual(mod.max_lines, dm.LINES_DEFAULT)
        mod.select('dw2')
        self.assertEqual(mod.save({}), {'gui_parm_dwmon_instance': 'dw2', 'gui_parm_dwmon_lines': 1000})

    def test_grip_text(self):
        mod = _model()
        self.assertEqual(mod.grip_text('P3 DW-2m', dict(state=m.STATE_RUNNING)), 'P3 DW-2m running')
        mod.err, mod.warn = 1, 2
        self.assertEqual(mod.grip_text('P3 DW-2m', None), 'P3 DW-2m \u27161 \u26a02')
        self.assertEqual(_model().grip_text('', None), '')


class TestCoreLines(unittest.TestCase):
    def test_prefixes_match_the_core(self):
        src = inspect.getsource(m.ExtProcessInstance)
        self.assertIn('f"' + dm.POPT_START, src)
        self.assertIn('f"' + dm.POPT_END, src)
        self.assertEqual(m.line_level(dm.POPT_START), m.LEVEL_POPT)

    def test_model_tk_free(self):
        self.assertNotIn('tkinter', inspect.getsource(dm))


if __name__ == '__main__':
    unittest.main()
