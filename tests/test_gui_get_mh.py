import cli  # noqa: F401  (import order: avoids circular imports)
""" DEV-Core 22.12.: PoPTCore.get_MH is a property, get_mh() the method. The DAMA window called get_MH() on the
core (TypeError, swallowed: never a DAMA master); guiMain gets get_mh() too, one name on both roots. No display. """
import inspect
import unittest
from types import SimpleNamespace

from gui.dama.window import mh_list


class _Core:
    """ like PoPTCore: get_MH a property, get_mh() a method """
    def __init__(self, mh):
        self._mh = mh

    @property
    def get_MH(self):
        return self._mh

    def get_mh(self):
        return self._mh


class TestMhList(unittest.TestCase):
    def test_core_with_get_mh(self):
        mh = object()
        self.assertIs(mh_list(_Core(mh)), mh)

    def test_old_core_property_only(self):
        mh = object()
        self.assertIs(mh_list(SimpleNamespace(get_MH=mh)), mh)

    def test_gui_root_method(self):
        mh = object()
        self.assertIs(mh_list(SimpleNamespace(get_MH=lambda: mh)), mh)

    def test_window_uses_it(self):
        from gui.dama import window
        self.assertNotIn('self._ph.get_MH()', inspect.getsource(window))

    def test_main_window_has_get_mh(self):
        from gui.guiMain import guiMain
        src = inspect.getsource(guiMain)
        self.assertIn('    def get_mh(self):', src)


if __name__ == '__main__':
    unittest.main()
