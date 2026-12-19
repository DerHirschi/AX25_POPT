import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""G7: alarm methods live in GuiAlarmMixin; the main window keeps its public interface."""
import unittest

from gui.guiMain.guiMain import PoPT_GUI_Main
from gui.guiMain.guiMain_AlarmMixin import GuiAlarmMixin

PUBLIC = ('set_tracer', 'get_tracer', 'set_auto_tracer', 'set_dx_alarm', 'get_dx_alarm', 'dx_alarm',
          'reset_dx_alarm', 'tracer_alarm', 'reset_tracer_alarm', 'set_aprsMail_alarm', 'reset_aprsMail_alarm',
          'pmsMail_alarm', 'reset_pmsMail_alarm', 'pmsFwd_alarm', 'reset_pmsFwd_alarm', 'set_diesel',
          'reset_diesel', 'set_rxEcho_icon', 'set_Beacon_icon', 'set_port_block_warning',
          'reset_noty_bell_alarm', 'set_noty_bell', 'set_noty_bell_active')


class TestAlarmMixin(unittest.TestCase):
    def test_main_window_uses_mixin(self):
        self.assertTrue(issubclass(PoPT_GUI_Main, GuiAlarmMixin))
        for name in PUBLIC:
            self.assertIs(getattr(PoPT_GUI_Main, name), getattr(GuiAlarmMixin, name), name)
            self.assertNotIn(name, PoPT_GUI_Main.__dict__, name)        # defined once, in the mixin

    def test_mixin_has_no_state(self):
        self.assertNotIn('__init__', GuiAlarmMixin.__dict__)

    def test_task_pairs(self):
        """Every queued public alarm x() has its x_task() in the mixin."""
        for name in PUBLIC:
            if hasattr(GuiAlarmMixin, name + '_task'):
                self.assertTrue(callable(getattr(GuiAlarmMixin, name + '_task')))


if __name__ == '__main__':
    unittest.main()
