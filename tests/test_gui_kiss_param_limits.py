"""
G3 (PRIO 39): KISS settings window keeps TXD/Pers/Slot/Tail within one byte (PORT_LIMITS).
No Tk window: the method is called on a bare object with a stand-in variable.
"""
import unittest

import cli  # noqa: F401  (import order: avoids circular imports)
from gui.settings.guiKISS_Settings import GuiKissSettings


class _Var:
    def __init__(self, value):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


class TestKissParamValue(unittest.TestCase):
    def setUp(self):
        self.win = object.__new__(GuiKissSettings)
        self.win.port_setting = {'parm_kiss_TXD': 35}

    def test_in_range(self):
        var = _Var(' 192 ')
        self.assertEqual(self.win._kiss_param_value('parm_kiss_Pers', var), 192)
        self.assertEqual(var.get(), '192')

    def test_clamped(self):
        var = _Var('300')
        self.assertEqual(self.win._kiss_param_value('parm_kiss_TXD', var), 255)
        self.assertEqual(var.get(), '255')
        self.assertEqual(self.win._kiss_param_value('parm_kiss_Slot', _Var('-1')), 0)

    def test_not_a_number_keeps_old(self):
        var = _Var('abc')
        with self.assertLogs('PoPT', 'WARNING'):
            self.assertEqual(self.win._kiss_param_value('parm_kiss_TXD', var), 35)
        self.assertEqual(var.get(), '35')


if __name__ == '__main__':
    unittest.main()
