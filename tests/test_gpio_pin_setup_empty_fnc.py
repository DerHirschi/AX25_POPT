""" GPIO_pinSetup._save_cfg: with no pin function chosen it showed an error box, but the return was missing:
the pin was saved with task_name='' (direction 'in') and the window closed. It must stop instead. """
import types
import unittest
from unittest import mock

from gui.settings import guiGPIO_PinSetup as mod


class _Var:
    def __init__(self, value):
        self._value = value

    def get(self):
        return self._value


def _win(pin_fnc):
    win = object.__new__(mod.GPIO_pinSetup)
    win._is_pin_init = True
    win._blink_var = _Var('1')
    win._pin_fnc_var = _Var(pin_fnc)
    win._hold_var = _Var('0')
    win._hold_off_var = _Var(False)
    win._pol_var = _Var('normal')
    win._pin_cfg = ('gpio_17', {})
    win._output_task_names = ['out_task']
    win._getTabStr = lambda key: key
    return win


class TestGpioEmptyFnc(unittest.TestCase):
    def test_empty_function_is_not_saved(self):
        cfg = types.SimpleNamespace(get_gpio_cfg=mock.Mock(return_value={}), set_gpio_cfg=mock.Mock())
        with mock.patch.object(mod, 'POPT_CFG', cfg), mock.patch.object(mod.messagebox, 'showerror') as err:
            self.assertFalse(_win('')._save_cfg())
        err.assert_called_once()
        cfg.set_gpio_cfg.assert_not_called()

    def test_chosen_function_is_saved(self):
        cfg = types.SimpleNamespace(get_gpio_cfg=mock.Mock(return_value={}), set_gpio_cfg=mock.Mock())
        block = mock.MagicMock()            # Fern-GUI S2: the pins go into the config transaction (cfg.set)
        block.__enter__.return_value = cfg
        with mock.patch.object(mod, 'POPT_CFG', cfg), mock.patch.object(mod.messagebox, 'showerror') as err, \
                mock.patch.object(mod, 'cfg_tx', return_value=block):
            self.assertTrue(_win('out_task')._save_cfg())
        err.assert_not_called()
        saved = cfg.set_gpio_cfg.call_args[0][0]['gpio_17']
        self.assertEqual((saved['task_name'], saved['pin_dir_in']), ('out_task', False))


if __name__ == '__main__':
    unittest.main()
