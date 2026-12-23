"""Lücken-Audit R42 U10: a wait for the forward window longer than OLD_WARN_H (24 h) was only an English line in
the BBS log. routing_model.window_wait_state gives the routing tab the state line ('bbs_window_old')."""
import cli  # noqa: F401  (import order)
import importlib.util
import os
import unittest

from bbs import bbs_fwd_window as fwd_window

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location(
    'routing_model_u10', os.path.join(_ROOT, 'gui', 'bbs_gui', 'bbs_settings', 'routing_model.py'))
rm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rm)            # by path: gui/__init__ loads matplotlib/Tk

NOW = 1_800_000_000.0
H = 3600


class WindowWaitState(unittest.TestCase):

    def test_no_wait(self):
        for st in (None, {}, {'window_wait': None}, {'window_wait': 0}, {'window_wait': True}, 'x'):
            self.assertEqual(rm.window_wait_state(st, NOW), ('', '', None), st)

    def test_short_wait_shows_next_opening(self):
        st = {'window_wait': NOW - 60, 'window': {'conn_window': None, 'pn_window': NOW + 5 * H, 'bl_window': NOW + H}}
        self.assertEqual(rm.window_wait_state(st, NOW), ('wait', 'bbs_window_wait', NOW + H))

    def test_old_wait(self):
        old = NOW - fwd_window.OLD_WARN_H * H
        self.assertEqual(rm.window_wait_state({'window_wait': old, 'window': {}}, NOW)[:2], ('down', 'bbs_window_old'))
        just = NOW - fwd_window.OLD_WARN_H * H + 1
        self.assertEqual(rm.window_wait_state({'window_wait': just}, NOW)[:2], ('wait', 'bbs_window_wait'))

    def test_text_in_all_languages(self):
        from cfg import string_tab_bbs as st
        self.assertEqual(len(st._DE_EN['bbs_window_old']), 2)
        self.assertEqual(len(st._TR_BBS['bbs_window_old']), 9)
        for text in st._DE_EN['bbs_window_old'] + st._TR_BBS['bbs_window_old']:
            self.assertEqual(text.count('{}'), 1, text)


if __name__ == '__main__':
    unittest.main()
