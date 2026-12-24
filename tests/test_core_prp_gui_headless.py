"""
R34 (P3 pair test DEV-PRP): a headless client must not log an ERROR for every remote monitor
frame / PRP response - without GUI the data is dropped quietly (throttled DEBUG, no exception).
"""
import logging
import unittest
from unittest import mock

from cfg.log_helpers import Throttle


class TestPrpGuiCallsHeadless(unittest.TestCase):

    def _core(self, gui):
        from core.popt_core import PoPTCore
        from core.ui_port import UiEvents
        core = PoPTCore.__new__(PoPTCore)       # no init: only the PRP display path is tested
        core._gui = gui
        core.ui_events = UiEvents()             # S1 U3: the window gets the data as UI event 'prp'
        if gui is not None:
            from ui_tk_fakes import attach_window
            attach_window(core, gui)
        return core

    def _run(self, core, n=20):
        thr = Throttle(interval=60.0)

        def _lt(lg, level, key, msg, *a, **kw):
            from cfg.log_helpers import log_throttled
            return log_throttled(lg, level, key, msg, *a, throttle=thr, **kw)

        with mock.patch('core.popt_core.log_throttled', side_effect=_lt, create=True), \
                mock.patch('core.popt_core.logger') as lg:
            for i in range(n):
                core.handle_remote_monitor_rx({'nr': i}, 'MD1ABC')
                core.handle_prp_response('ok', 'MD1ABC')
        return lg

    def test_no_gui_drops_quietly(self):
        lg = self._run(self._core(None))
        levels = [c.args[0] for c in lg.log.call_args_list]
        self.assertNotIn(logging.ERROR, levels)
        lg.error.assert_not_called()
        # throttled: one DEBUG line per call type, not one per frame
        self.assertEqual(levels, [logging.DEBUG, logging.DEBUG])

    def test_gui_gets_the_data(self):
        gui = mock.Mock()
        lg = self._run(self._core(gui), n=3)
        self.assertEqual(gui.remote_monitor_update_gui.call_count, 3)
        gui.remote_monitor_update_gui.assert_called_with({'nr': 2}, 'MD1ABC')
        self.assertEqual(gui.prp_response_update.call_count, 3)
        lg.log.assert_not_called()

    def test_gui_without_method_is_a_throttled_error(self):
        lg = self._run(self._core(object()))
        levels = [c.args[0] for c in lg.log.call_args_list]
        self.assertEqual(levels, [logging.ERROR, logging.ERROR])


if __name__ == '__main__':
    unittest.main()
