"""
PRIO 176 (user 29.12., KOORDINATION>TESTWACHE-125/129/132): "it only needs a comparison of the windows of both
stations (remote and local)". The STANDARD group (< 2 min): the five frame windows, the remote GUI over a 100 ms
line - each window once in the local GUI of a test core (process A) and once in the real remote GUI as admin
(process B), contents compared (gui_compare/snap.py, times masked), per window Tk callback errors, WARNING/ERROR
lines and Tk rounds over 0.5 s; one test method per window. The full run (every window and settings page, before
each candidate): test_gui_compare_full_win_p176 and test_gui_compare_full_sett_p176, without line delay.
Classes and the exception list (only shrinks): gui_compare/cases.py; wanted masks: gui_compare/masks.py.
Needs a display (xvfb-run, suite.sh).
"""
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from gui_compare import masks, snap  # noqa: E402
from gui_compare.cases import CompareCase, add_methods, classify  # noqa: E402
from gui_compare.windows import FRAME  # noqa: E402


class TestClassify(unittest.TestCase):
    def test_address_in_a_fixed_help_text_is_no_leak(self):
        from gui_compare import masks
        hint = next(t for t in masks.static_texts() if '192.0.2.0/24' in t)
        self.assertEqual('', masks._address_verdict(['label', hint], ['label', hint]))
        self.assertEqual('leak', masks._address_verdict(['label', 'ban 203.0.113.7'], ['label', 'ban 203.0.113.7']))

    """ counter-check of the comparer without Tk: an empty remote list is a difference, masked times are not """

    def test_empty_remote_side_differs(self):
        local = {'rows': [['.!tree', 'tree', {'heads': ['Call'], 'rows': [[0, '', ['MD2AAA']]]}]]}
        remote = {'rows': [['.!tree', 'tree', {'heads': ['Call'], 'rows': []}]]}
        got = classify('converse', local, remote)
        self.assertEqual(['diff'], list(got))
        self.assertIn("only local [[0, '', ['MD2AAA']]] (1)", got['diff'][0])

    def test_masked_times_are_equal(self):
        self.assertEqual(snap.mask('seen 12:01:07, 3 min'), snap.mask('seen 12:02:59, 7 min'))
        self.assertEqual(snap.mask('2026-12-29 01:02'), snap.mask('2026-12-30 23:59'))
        self.assertNotEqual(snap.mask('MD2AAA'), snap.mask('MD2BBB'))
        self.assertEqual('127.0.0.1', snap.mask('127.0.0.1'))         # an address is no date
        self.assertEqual('UDP 127.0.0.1:10093', snap.mask('UDP 127.0.0.1:10093'))     # nor a time
        self.assertEqual(snap.mask('CPU 66.0 °C'), snap.mask('CPU 65.0 °C'))

    def test_masked_and_leak(self):
        with mock.patch.dict(masks.WINDOW_MASKS, {('w', '.!pw'): 'test'}):
            local = {'rows': [['.!pw', 'entry', 'geheim-1'], ['.!x', 'entry', 'a']]}
            self.assertEqual({'masked'}, set(classify('w', local, {'rows': [['.!pw', 'entry', '***'],
                                                                             ['.!x', 'entry', 'a']]})))
            self.assertEqual({'leak'}, set(classify('w', local, local)))
            # a mask outside the list is a difference
            self.assertEqual({'diff'}, set(classify('w', {'rows': [['.!y', 'entry', 'x']]},
                                                    {'rows': [['.!y', 'entry', '***']]})))

    def test_errors_logs_slow_and_missing(self):
        took = {'rows': [['.!e', 'entry', 'x']]}
        got = classify('w', dict(took, errors=['Traceback'], slow=[0.8]), dict(took, logs=['ERROR x: y']))
        self.assertEqual({'error', 'log', 'slow'}, set(got))
        self.assertIn('error', classify('w', took, {'rows': [], 'missing': True}))


@add_methods
class TestFrame(CompareCase):
    """ the five frame windows, remote over the 100 ms line (the sample of TESTWACHE-132) """
    KEYS = FRAME
    LINE_S = 0.1


if __name__ == '__main__':
    unittest.main()
