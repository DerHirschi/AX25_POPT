"""
N131 M4 b (gui/module_activity.py): what runs in the core while its GUI module is hidden - read only from the alarm
bar's icons and the planner table; nothing is switched, bell / popups / sounds are never part of it.
"""
import unittest
from unittest import mock

from gui import gui_modules as gm
from gui import module_activity as ma

TERM = gm.make_cfg(gm.PROFILES['term'])
ALL = gm.make_cfg(gm.PROFILES['all'])


class TestActivity(unittest.TestCase):
    def test_nothing_hidden_nothing_said(self):
        states = {'new_mail': (True, True), 'web': (True, False)}
        self.assertEqual(ma.activity(states, [{'kind': 'BEACON', 'enabled': True}], ALL), [])

    def test_hidden_and_running(self):
        states = {'new_mail': (True, True), 'bbs_fwd': (True, False), 'web': (True, False),
                  'router': (False, False), 'new_aprs_mail': (True, False)}
        plan = [{'kind': 'BEACON', 'enabled': True}, {'kind': 'MAIL', 'enabled': True},
                {'kind': 'FWD', 'enabled': False}, {'kind': 'CMD', 'enabled': True},
                {'kind': 'APRS-BEACON', 'enabled': True, 'suspended_until': 1e12}]
        self.assertEqual(ma.activity(states, plan, TERM),
                         [('bbs', 'act_new_mail', ()), ('bbs', 'act_bbs_fwd', ()), ('auto', 'act_plan_tx', (2,)),
                          ('web', 'act_web', ())])
        self.assertEqual(ma.modules_active(ma.activity(states, plan, TERM)), ['bbs', 'auto', 'web'])

    def test_counter_checks(self):
        # icon off, APRS mail without alarm, planner unknown, module shown: nothing
        self.assertEqual(ma.activity({'web': (False, False), 'new_aprs_mail': (True, False)}, None, TERM), [])
        custom = gm.make_cfg({'term', 'web'})
        self.assertEqual(ma.activity({'web': (True, False)}, [], custom), [])

    def test_only_hidden_modules_of_the_alarm_table(self):
        for icon in ma.ICON_ACTIVITY:
            self.assertIn(icon, gm.OWNER['alarm'], icon)
            self.assertNotEqual(gm.module_of('alarm', icon), 'term', icon)   # bell, beacon, DX: always on
        self.assertNotIn('bell', ma.ICON_ACTIVITY)

    def test_sending_kinds_match_the_planner(self):
        from schedule import planner
        self.assertEqual(ma.SENDING_KINDS, {planner.KIND_BEACON, planner.KIND_APRS, planner.KIND_FWD,
                                            planner.KIND_MAIL})

    def test_texts(self):
        from cfg.string_tab_modules import STR_TABLE_MODULES
        keys = {k for pair in ma.ICON_ACTIVITY.values() for k in pair if k} | {ma.PLAN_KEY} | \
            {'act_sign_tip', 'act_list_title', 'act_list_none', 'mod_show'}
        for key in keys:
            self.assertEqual(len(STR_TABLE_MODULES[key]), 11, key)
            self.assertTrue(all(STR_TABLE_MODULES[key]), key)
        for lang in range(11):
            self.assertIn('{}', STR_TABLE_MODULES['act_sign_tip'][lang])


class TestReadOnly(unittest.TestCase):
    def test_icon_states_only_read(self):
        """ the alarm bar is only read: no setter of the StatusFrame is called (nothing switched) """
        frame = mock.Mock(spec=['get_icon_state', 'get_icon_alarm_state'])
        frame.get_icon_state.side_effect = lambda n: {'web': True, 'new_mail': False}.get(n)
        frame.get_icon_alarm_state.side_effect = lambda n: {'web': False, 'new_mail': True}.get(n)
        self.assertEqual(ma.icon_states_of(frame), {'web': (True, False), 'new_mail': (False, True)})
        self.assertEqual({c[0] for c in frame.mock_calls}, {'get_icon_state', 'get_icon_alarm_state'})

    def test_broken_bar_says_nothing(self):
        frame = mock.Mock(spec=['get_icon_state', 'get_icon_alarm_state'])
        frame.get_icon_state.side_effect = RuntimeError('rebuilt')
        self.assertEqual(ma.icon_states_of(frame), {})


if __name__ == '__main__':
    unittest.main()
