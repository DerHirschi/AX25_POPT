"""GUI-190 (R58): _kanal_switch_sprech_th used 'conn' (the live connection before S2), unset since the channel
comes as a row of the query 'channel' - a channel switch with a connection and t2speech off (or an empty buffer)
raised NameError. The call comes from the row now. Also: no undefined global names in gui/guiMain."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import builtins
import os
import symtable
import unittest
from types import SimpleNamespace
from unittest import mock

from gui.guiMain import guiMain as gm


def _fake(row, t2speech=False, buf=''):
    ch_vars = SimpleNamespace(t2speech=t2speech, t2speech_buf=buf)
    fake = SimpleNamespace(channel_index=3, get_ch_var=lambda ch_index=None: ch_vars,
                           _getTabStr=lambda key: {'channel': 'Kanal'}.get(key, key))
    return fake, ch_vars, row


class TestSwitchSpeech(unittest.TestCase):
    def run_switch(self, row, **kw):
        fake, ch_vars, row = _fake(row, **kw)
        with mock.patch.object(gm, 'channel_row', return_value=row), \
                mock.patch.object(gm, 'SOUND') as sound:
            sound.sprech.return_value = True
            gm.PoPT_GUI_Main._kanal_switch_sprech_th(fake)
        return sound.sprech, ch_vars

    def test_connected_t2speech_off_says_channel_and_call(self):
        sprech, ch_vars = self.run_switch({'ch': 3, 'to_call': 'MD2AAA-7'}, t2speech=False, buf='old')
        sprech.assert_called_once_with('Kanal 3 . MD2AAA-7 .', wait=False)
        self.assertEqual(ch_vars.t2speech_buf, '')

    def test_connected_empty_buffer_says_channel_and_call(self):
        sprech, _ch_vars = self.run_switch({'ch': 3, 'to_call': 'MD2AAA'}, t2speech=True, buf='')
        sprech.assert_called_once_with('Kanal 3 . MD2AAA .', wait=False)

    def test_connected_buffer_is_spoken(self):
        sprech, ch_vars = self.run_switch({'ch': 3, 'to_call': 'MD2AAA'}, t2speech=True, buf='hallo')
        sprech.assert_called_once_with('hallo')
        self.assertEqual(ch_vars.t2speech_buf, '')

    def test_not_connected_says_channel(self):
        sprech, _ch_vars = self.run_switch(None)
        sprech.assert_called_once_with('Kanal 3 .', wait=False)


class TestNoUndefinedNames(unittest.TestCase):
    """ a global name read in a function of gui/guiMain that the module neither binds nor imports (pyflakes is
        not installed on every test host: symtable) """

    def test_gui_main_package(self):
        root = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'gui', 'guiMain')
        found = []
        for folder, _dirs, files in os.walk(root):
            for name in sorted(f for f in files if f.endswith('.py')):
                path = os.path.join(folder, name)
                with open(path, encoding='utf-8') as f:
                    table = symtable.symtable(f.read(), path, 'exec')
                bound = {s.get_name() for s in table.get_symbols()
                         if s.is_assigned() or s.is_imported() or s.is_namespace()} | {'__file__', '__name__'}
                found += [f'{os.path.relpath(path, root)}: {scope}: {sym}' for scope, sym in _free(table, bound)]
        self.assertEqual(found, [])


def _free(table, bound):
    for child in table.get_children():
        for sym in child.get_symbols():
            name = sym.get_name()
            if sym.is_referenced() and sym.is_global() and not sym.is_declared_global() and name not in bound \
                    and not hasattr(builtins, name):
                yield child.get_name(), name
        yield from _free(child, bound)


if __name__ == '__main__':
    unittest.main()
