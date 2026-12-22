""" ext_process: get_log_since() and the level of each output line (Direwolf monitor, R40) """
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.ext_process import manager as m
from core.ext_process.manager import ExtProcessInstance, ExtProcessManager, ExtProcessSpec, line_level

FAKE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'ext_process_fake.py')


def _inst(lines=5):
    return ExtProcessInstance(ExtProcessSpec(name='dw1', argv=['x'], profile='direwolf'), log_lines=lines)


def _wait(cond, timeout=10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.02)
    return cond()


class TestLineLevel(unittest.TestCase):
    def test_levels(self):
        for line, level in (('[PoPT] started, PID 12', m.LEVEL_POPT),
                            ('[PoPT] start failed: error 2', m.LEVEL_POPT),
                            ('Could not open audio device', m.LEVEL_ERR),
                            ('FATAL: something', m.LEVEL_ERR),
                            ('open failed', m.LEVEL_ERR),
                            ("Can't bind", m.LEVEL_ERR),
                            ('Warning: no PTT', m.LEVEL_WARN),
                            ('Ready to accept KISS TCP client', m.LEVEL_INFO),
                            ('', m.LEVEL_INFO)):
            self.assertEqual(line_level(line), level, line)

    def test_error_beats_warning(self):
        self.assertEqual(line_level('warning: error in line 3'), m.LEVEL_ERR)


class TestLogSince(unittest.TestCase):
    def test_all_then_only_new(self):
        inst = _inst()
        for i in range(3):
            inst._add_log(f'l{i}')
        sl = inst.get_log_since(0)
        self.assertEqual([e.text for e in sl.entries], ['l0', 'l1', 'l2'])
        self.assertEqual([e.seq for e in sl.entries], [1, 2, 3])
        self.assertEqual((sl.next_seq, sl.skipped, sl.reset), (3, 0, False))
        inst._add_log('l3')
        sl = inst.get_log_since(sl.next_seq)
        self.assertEqual([e.text for e in sl.entries], ['l3'])
        sl2 = inst.get_log_since(sl.next_seq)
        self.assertEqual((sl2.entries, sl2.next_seq, sl2.skipped), ((), 4, 0))

    def test_ring_overrun_reports_skipped(self):
        inst = _inst(lines=5)
        for i in range(12):
            inst._add_log(f'l{i}')
        sl = inst.get_log_since(2)
        self.assertEqual(sl.skipped, 5)            # l2..l6 (seq 3..7) left the ring unread
        self.assertEqual([e.text for e in sl.entries], ['l7', 'l8', 'l9', 'l10', 'l11'])
        self.assertEqual(inst.get_log_since(0).skipped, 7)

    def test_limit(self):
        inst = _inst(lines=50)
        for i in range(10):
            inst._add_log(f'l{i}')
        sl = inst.get_log_since(0, limit=4)
        self.assertEqual((len(sl.entries), sl.next_seq), (4, 4))
        sl = inst.get_log_since(sl.next_seq, limit=100)
        self.assertEqual((sl.entries[0].text, sl.next_seq), ('l4', 10))
        self.assertEqual(inst.get_log_since(0, limit=0).next_seq, 0)

    def test_unknown_number_reads_from_start(self):
        inst = _inst()
        inst._add_log('a')
        sl = inst.get_log_since(99)
        self.assertTrue(sl.reset)
        self.assertEqual([e.text for e in sl.entries], ['a'])
        self.assertTrue(inst.get_log_since(-1).reset)

    def test_empty(self):
        sl = _inst().get_log_since(0)
        self.assertEqual(sl, m.LogSlice(0, (), 0, False))

    def test_level_and_generation_kept(self):
        inst = _inst()
        inst._add_log('[PoPT] x')
        inst._add_log('warning y', gen=3)
        e1, e2 = inst.get_log_since(0).entries
        self.assertEqual((e1.level, e1.gen), (m.LEVEL_POPT, 0))
        self.assertEqual((e2.level, e2.gen), (m.LEVEL_WARN, 3))

    def test_get_log_unchanged(self):
        inst = _inst(lines=3)
        for i in range(5):
            inst._add_log(f'l{i}')
        self.assertEqual(inst.get_log(), ['l2', 'l3', 'l4'])
        self.assertEqual(inst.get_log(2), ['l3', 'l4'])

    def test_manager_unknown_instance(self):
        mgr = ExtProcessManager()
        try:
            self.assertIsNone(mgr.get_log_since('nope', 0))
        finally:
            mgr.shutdown(timeout=1)


class TestLogSinceRealProcess(unittest.TestCase):
    """ Real fake program: lines carry the generation of their process """
    def test_generation_per_start(self):
        mgr = ExtProcessManager()
        try:
            inst = mgr.add_instance(ExtProcessSpec(name='g', argv=[sys.executable, FAKE, '--lines', '2',
                                                                   '--exit-after', '0.2'], restart=False))
            inst.start()
            self.assertTrue(_wait(lambda: mgr.tick() or any(t.startswith('[PoPT] process ended')
                                                             for t in inst.get_log())),
                            inst.get_log())
            inst.start()
            self.assertTrue(_wait(lambda: mgr.tick() or sum(t.startswith('[PoPT] process ended')
                                                             for t in inst.get_log()) == 2),
                            inst.get_log())
            sl = mgr.get_log_since('g', 0)
            gens = {e.gen for e in sl.entries if e.text == 'line 1'}
            self.assertEqual(gens, {1, 2})
            started = [e for e in sl.entries if e.text.startswith('[PoPT] started')]
            self.assertEqual([e.gen for e in started], [1, 2])
            self.assertTrue(all(e.level == m.LEVEL_POPT for e in started))
        finally:
            mgr.shutdown(timeout=3)


if __name__ == '__main__':
    unittest.main()
