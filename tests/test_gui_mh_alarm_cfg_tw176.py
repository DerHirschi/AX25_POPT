"""TW-176/2 (R82, KOORDINATION>GUI-2-155, a data-loss path): the MH window asked mh.alarm_cfg once in the facade's
__init__. A busy control connection (CtlBusy) left the stand-in defaults as if they were the stored values, without a
second try; a save in the MH window then overwrote the real alarm settings (P176 test_mh: spin box local 30,
remote 1).

  * facade: without an answer alarm_loaded stays False, set_alarm_cfg refuses (no mh.set_alarm_cfg goes out),
    alarm_cfg_ready() asks again after the growing wait (gui/guiMain/ask_again, R73); the answer ends it
  * counter-check: CtlBusy at the first ask, the real values on the second - a save then carries the real values
    plus the change, never a default; a frozen answer (Mapping, not dict) counts as loaded
  * window (Tk-free, __new__ with stand-ins): no stand-in shown (fields empty), the fields locked with the hint,
    _apply_alarm_cfg refused before the answer; after it the fields are filled and unlocked
Calls MD<n>xxx.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from types import SimpleNamespace
from unittest import mock

from core.ui_port.net.client import CtlBusy
from core.ui_port.plain import freeze
from fake_ui_client import FakeUiClient
from gui.guiMH import mh_facade as fm

STORED = {'parm_lastseen_alarm': 30, 'parm_alarm_ports': [0, 1], 'parm_new_call_alarm': True,
          'parm_distance_alarm': 120}


class Clock:
    t = 100.0

    def __call__(self):
        return self.t


class TestFacadeAlarmCfg(unittest.TestCase):
    def setUp(self):
        self.answers = []
        self.ui = FakeUiClient(queries={'mh.alarm_cfg': self._alarm_cfg})
        self.clock = Clock()

    def _alarm_cfg(self):
        answer = self.answers.pop(0) if self.answers else dict(STORED)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def facade(self):
        return fm.FacadeMH(self.ui, clock=self.clock)

    def sets(self):
        return [c for c in self.ui.calls if c[0] == 'mh.set_alarm_cfg']

    def test_busy_first_then_real_values_never_overwritten(self):
        self.answers = [CtlBusy('control connection busy')]
        with self.assertLogs('PoPT', 'WARNING'):
            mh = self.facade()
            self.assertFalse(mh.alarm_loaded)
            self.assertFalse(mh.set_alarm_cfg({'parm_distance_alarm': 50}))      # refused: no stand-in saved
        self.assertEqual(self.sets(), [])
        self.assertFalse(mh.alarm_cfg_ready())                                  # the wait is not over
        self.clock.t += 2.5
        self.assertTrue(mh.alarm_cfg_ready())                                   # asked again: the real values
        self.assertEqual(mh.parm_lastseen_alarm, 30)
        self.assertTrue(mh.set_alarm_cfg({'parm_distance_alarm': 50}))
        self.assertEqual(len(self.sets()), 1)
        self.assertEqual(mh.parm_lastseen_alarm, 30)                            # the real value stays
        self.assertEqual(mh.parm_distance_alarm, 50)

    def test_wait_grows_while_unanswered(self):
        self.answers = [CtlBusy('busy')] * 4
        with self.assertLogs('PoPT', 'WARNING'):
            mh = self.facade()
            self.clock.t += 2.5
            self.assertFalse(mh.alarm_cfg_ready())                             # second miss: wait 4 s now
        self.clock.t += 2.5
        self.assertFalse(mh.alarm_cfg_ready())                                  # not due: not asked
        self.assertEqual(len(self.answers), 2)
        self.clock.t += 2.0
        mh.alarm_cfg_ready()
        self.assertEqual(len(self.answers), 1)

    def test_frozen_answer_counts(self):
        self.answers = [freeze(dict(STORED))]
        mh = self.facade()
        self.assertTrue(mh.alarm_loaded)
        self.assertEqual(list(mh.parm_alarm_ports), [0, 1])

    def test_counter_check_answer_at_once(self):
        mh = self.facade()
        self.assertTrue(mh.alarm_loaded)
        self.assertTrue(mh.alarm_cfg_ready())
        self.assertTrue(mh.set_alarm_cfg({'parm_new_call_alarm': False}))


class Var:
    def __init__(self, value=None):
        self.value = value

    def set(self, value):
        self.value = value

    def get(self):
        return self.value


class BoolVar(Var):
    pass


class TestWindow(unittest.TestCase):
    """ guiMH.MHWin by __new__: the alarm part only """

    def window(self, mh):
        from gui.guiMH import guiMH
        win = guiMH.MHWin.__new__(guiMH.MHWin)
        win.get_mh = lambda: mh
        win._getTabStr = lambda key: key
        for name in ('_alarm_newCall_var', '_alarm_seenSince_var', '_alarm_distance_var', '_tracer_duration_var',
                     '_alarm_autoReset_var', '_alarm_directOnly_var'):
            setattr(win, name, Var('x'))
        win._alarm_ports = {0: Var(True), 1: Var(True)}
        win._alarm_cfg_hint = SimpleNamespace(text=None, configure=lambda **k: setattr(win._alarm_cfg_hint, 'text',
                                                                                       k['text']))
        win._alarm_lock = ['frame']
        win._station_alarm = SimpleNamespace(load=mock.Mock())
        self.locks = []
        patches = (mock.patch.object(guiMH, '_set_inputs_state', side_effect=lambda f, on: self.locks.append(on)),
                   mock.patch.object(guiMH, '_cfg', return_value=SimpleNamespace(get_CFG_aprs_ais=lambda: {})),
                   mock.patch.object(guiMH, 'to_display_distance', side_effect=lambda km: km))
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        return win

    def test_locked_with_hint_until_loaded(self):
        ui = FakeUiClient(queries={'mh.alarm_cfg': lambda: dict(STORED)})
        clock = Clock()
        with mock.patch.object(ui, 'query', side_effect=CtlBusy('busy')), self.assertLogs('PoPT', 'WARNING'):
            mh = fm.FacadeMH(ui, clock=clock)
        win = self.window(mh)
        win._show_alarm_loaded()
        self.assertEqual(win._alarm_cfg_hint.text, 'dxa_cfg_unknown')
        self.assertEqual(self.locks, [False])
        win._get_vars()
        self.assertEqual(win._alarm_seenSince_var.get(), '')                   # no stand-in as a real value
        self.assertEqual(win._alarm_distance_var.get(), '')
        self.assertFalse(win._alarm_ports[0].get())
        self.assertFalse(win._apply_alarm_cfg({'parm_lastseen_alarm': 1}))     # never saved over the stored
        self.assertEqual([c for c in ui.calls if c[0] == 'mh.set_alarm_cfg'], [])
        clock.t += 2.5
        win._show_alarm_loaded()                                                # the tasker: asked again
        self.assertEqual(win._alarm_cfg_hint.text, '')
        self.assertEqual(self.locks, [False, True])
        self.assertEqual(win._alarm_seenSince_var.get(), '30')
        self.assertTrue(win._alarm_ports[1].get())
        win._show_alarm_loaded()
        self.assertEqual(self.locks, [False, True])                             # once

    def test_station_fields_empty_until_loaded(self):
        from gui.guiMH.station_alarm_fields import StationAlarmFields
        fields = StationAlarmFields.__new__(StationAlarmFields)
        fields.supported = True
        fields.vars = {'parm_rare_alarm': BoolVar(True), 'parm_rare_days': Var('2')}
        fields._get_mh = lambda: SimpleNamespace(alarm_loaded=False, parm_rare_alarm=True, parm_rare_days=2)
        with mock.patch('gui.guiMH.station_alarm_fields.tk.BooleanVar', BoolVar):
            fields.load()
        self.assertEqual(fields.vars['parm_rare_days'].get(), '')
        self.assertFalse(fields.vars['parm_rare_alarm'].get())


if __name__ == '__main__':
    unittest.main()
